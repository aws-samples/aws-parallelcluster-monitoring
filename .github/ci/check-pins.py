#!/usr/bin/env python3
#
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
"""Check the pinned versions that Dependabot can't read.

The stack pins its container images in compose/*.yml, by tag and digest, and
its downloads and CI tools by version in installer/common.sh and
.github/workflows/ci.yml. Dependabot reads neither: its Compose updater only
opens files whose names contain "compose", and versions in shell and in a
workflow's env block are text to it. So nothing would say when a pin goes
stale, or when a registry withdraws a pinned image.

  check-pins.py images    Every image of compose/*.yml names a tag and a
                          digest, the tag still resolves to that digest in
                          its registry, and the image exists for linux/amd64
                          and linux/arm64. Needs docker with buildx.
  check-pins.py upstream  Every pin against the newest stable version of its
                          upstream project. nginx and Grafana are compared
                          within their pinned minor version, and a newer
                          minor is printed as information. Needs git, and
                          access to github.com and hub.docker.com.

The upstream versions are the projects' git tags, read with git ls-remote:
one request per project, without a token. A project's "latest release" on
GitHub can name an older version than its newest tag and image.

Prints one line per pin. Exits 1 when a pin doesn't match its registry or is
behind upstream, and 2 when a pin or an upstream can't be read.
"""
import collections
import glob
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PLATFORMS = ("linux/amd64", "linux/arm64")

IMAGE_LINE = re.compile(r"^\s*image:\s*(\S+)\s*$", re.M)
# ${DCGM_EXPORTER_IMAGE:-<image>}: the image when the variable is not set.
WITH_DEFAULT = re.compile(r"^\$\{[A-Za-z_][A-Za-z0-9_]*:-(.+)\}$")
PINNED_IMAGE = re.compile(r"^([a-z0-9][a-z0-9./-]*):([A-Za-z0-9][A-Za-z0-9._-]*)@(sha256:[0-9a-f]{64})$")

# How a pin is compared with its upstream project:
#   repository  the GitHub repository whose tags are the released versions,
#               or None when the pin itself names it (SLURM_EXPORTER_REPO)
#   pin         the version inside the pinned text: its numbers are the groups
#   tag         the same for an upstream tag; tags that don't match are not
#               stable releases
#   minor       True when the pin stays within its minor version
# A version is the tuple of its numbers. A group that didn't take part counts
# as 0, so Grafana's 13.3.3+security-01 is newer than 13.3.3.
Upstream = collections.namedtuple("Upstream", "repository pin tag minor")
SEMVER = r"v?(\d+)\.(\d+)\.(\d+)"
UPSTREAMS = collections.OrderedDict([
    ("Prometheus", Upstream("prometheus/prometheus", SEMVER, SEMVER, False)),
    ("Pushgateway", Upstream("prometheus/pushgateway", SEMVER, SEMVER, False)),
    ("node_exporter", Upstream("prometheus/node_exporter", SEMVER, SEMVER, False)),
    ("cloudwatch-exporter", Upstream("prometheus/cloudwatch_exporter", SEMVER, SEMVER, False)),
    # The image's tag is <DCGM version>-<exporter version>, and the
    # project's tag the exporter version.
    ("dcgm-exporter", Upstream("NVIDIA/dcgm-exporter", r"\d+\.\d+\.\d+-(\d+)\.(\d+)\.(\d+)", SEMVER, False)),
    # nginx's stable branches have even minor numbers; the odd ones are
    # mainline, which the stack doesn't run.
    ("nginx", Upstream("nginx/nginx", r"(\d+)\.(\d+)\.(\d+)-alpine", r"release-(\d+)\.(\d*[02468])\.(\d+)", True)),
    ("Grafana", Upstream("grafana/grafana", r"(\d+)\.(\d+)\.(\d+)(?:-security-(\d+))?",
                         r"v(\d+)\.(\d+)\.(\d+)(?:\+security-(\d+))?", True)),
    ("Metrics Drilldown", Upstream("grafana/metrics-drilldown", SEMVER, SEMVER, False)),
    ("Docker Compose", Upstream("docker/compose", SEMVER, SEMVER, False)),
    ("Slurm exporter", Upstream(None, SEMVER, SEMVER, False)),
    ("shellcheck", Upstream("koalaman/shellcheck", SEMVER, SEMVER, False)),
    ("actionlint", Upstream("rhysd/actionlint", SEMVER, SEMVER, False)),
])


class CheckError(Exception):
    """A pin or an upstream that can't be read."""


def read(relative, repo=REPO):
    with open(os.path.join(repo, relative), encoding="utf-8") as f:
        return f.read()


def compose_images(repo=REPO):
    """[(file, image)] for every image: line of compose/*.yml, in the files'
    order. For ${VARIABLE:-default}, the image is the default."""
    found = []
    for path in sorted(glob.glob(os.path.join(repo, "compose", "*.yml"))):
        relative = os.path.relpath(path, repo)
        for value in IMAGE_LINE.findall(read(relative, repo)):
            value = value.strip("'\"")
            default = WITH_DEFAULT.match(value)
            found.append((relative, default.group(1) if default else value))
    return found


def split_image(image):
    """(name, tag, digest) of name:tag@sha256:<digest>, or None for an image
    that is not pinned that way."""
    m = PINNED_IMAGE.match(image)
    return m.groups() if m else None


def one(pattern, text, what):
    found = re.findall(pattern, text, re.M)
    if len(found) != 1:
        raise CheckError("%s: found %d times, expected once" % (what, len(found)))
    return found[0]


def pins(repo=REPO):
    """{name: pinned text} of every pin that the upstream check compares, and
    of Python, in the order of UPSTREAMS. The repository of the Slurm
    exporter is under the name "Slurm exporter repository"."""
    tags = {}
    for relative, image in compose_images(repo):
        parts = split_image(image)
        if parts is None:
            raise CheckError("%s: %s is not name:tag@sha256:<digest>" % (relative, image))
        if tags.setdefault(parts[0], parts[1]) != parts[1]:
            raise CheckError("%s is pinned at %s and at %s" % (parts[0], tags[parts[0]], parts[1]))
    common = read("installer/common.sh", repo)
    workflow = read(".github/workflows/ci.yml", repo)
    head = read("compose/head.yml", repo)
    try:
        found = collections.OrderedDict([
            ("Prometheus", tags["prom/prometheus"]),
            ("Pushgateway", tags["prom/pushgateway"]),
            ("node_exporter", tags["quay.io/prometheus/node-exporter"]),
            ("cloudwatch-exporter", tags["prom/cloudwatch-exporter"]),
            ("dcgm-exporter", tags["nvcr.io/nvidia/k8s/dcgm-exporter"]),
            ("nginx", tags["nginx"]),
            ("Grafana", tags["grafana/grafana"]),
        ])
    except KeyError as e:
        raise CheckError("compose/*.yml has no image %s" % e)
    found["Metrics Drilldown"] = one(r"GF_PLUGINS_PREINSTALL=grafana-metricsdrilldown-app@([^\s'\",]+)", head,
                                     "the Metrics Drilldown version in compose/head.yml")
    found["Docker Compose"] = one(r'^readonly COMPOSE_PLUGIN_VERSION="([^"]+)"$', common,
                                  "COMPOSE_PLUGIN_VERSION in installer/common.sh")
    found["Slurm exporter"] = one(r'^readonly SLURM_EXPORTER_VERSION="([^"]+)"$', common,
                                  "SLURM_EXPORTER_VERSION in installer/common.sh")
    found["Slurm exporter repository"] = one(r'^readonly SLURM_EXPORTER_REPO="([^"]+)"$', common,
                                             "SLURM_EXPORTER_REPO in installer/common.sh")
    found["shellcheck"] = one(r"^  SHELLCHECK_VERSION: (\S+)$", workflow, "SHELLCHECK_VERSION in ci.yml")
    found["actionlint"] = one(r"^  ACTIONLINT_VERSION: (\S+)$", workflow, "ACTIONLINT_VERSION in ci.yml")
    pythons = re.findall(r"^\s+- python: '(\d+)\.(\d+)'$", workflow, re.M)
    if not pythons:
        raise CheckError("ci.yml's matrix names no Python version")
    found["Python"] = "%d.%d" % max((int(major), int(minor)) for major, minor in pythons)
    return found


def version(pattern, text):
    """The numbers of the version in text, or None when text is not a version
    in that format."""
    m = re.match("^(?:%s)$" % pattern, text)
    return tuple(int(group or 0) for group in m.groups()) if m else None


def show(numbers):
    """1.30.9 for (1, 30, 9), and 13.3.3+security-01 for (13, 3, 3, 1)."""
    text = ".".join(str(n) for n in numbers[:3])
    return text + ("+security-%02d" % numbers[3] if len(numbers) > 3 and numbers[3] else "")


def compare(name, pinned, tags):
    """(status, message) for one pin against its project's tags: "ok", or
    "behind" when upstream has a newer stable version, in the pinned minor
    for a pin that stays there. A newer minor is then part of the message
    only. "unknown" when the pin is not a version, or not among the tags:
    the project then names its releases in another way than this script
    reads them."""
    upstream = UPSTREAMS[name]
    mine = version(upstream.pin, pinned)
    if mine is None:
        return "unknown", "%s is not a version as this check reads it" % pinned
    released = sorted(set(v for v in (version(upstream.tag, tag) for tag in tags) if v is not None))
    width = max([len(mine)] + [len(v) for v in released])
    mine = mine + (0,) * (width - len(mine))
    released = [v + (0,) * (width - len(v)) for v in released]
    if mine not in released:
        return "unknown", "%s is not among the project's %d stable tags" % (show(mine), len(released))
    same = [v for v in released if v[:2] == mine[:2]] if upstream.minor else released
    newest = max(same)
    later = [v for v in released if v[:2] > mine[:2]] if upstream.minor else []
    note = "; newer minor versions exist, up to %s" % show(max(later)) if later else ""
    if newest > mine:
        return "behind", "upstream has %s%s" % (show(newest), note)
    return "ok", "the newest%s%s" % (" %d.%d" % mine[:2] if upstream.minor else "", note)


def compare_python(pinned, exists):
    """(status, message) for the newest Python of ci.yml's matrix. exists(v)
    says whether the image python:<v>-slim exists."""
    major, minor = (int(n) for n in pinned.split("."))
    newest = minor
    while newest - minor < 5 and exists("%d.%d" % (major, newest + 1)):
        newest += 1
    if newest > minor:
        return "behind", "python:%d.%d-slim exists" % (major, newest)
    return "ok", "the newest with a python:<version>-slim image"


def image_problems(manifest, digest):
    """What is wrong with a tag's manifest, as docker buildx imagetools
    inspect prints it, for an image pinned at digest."""
    problems = []
    if manifest.get("digest") != digest:
        problems.append("the tag now names %s" % manifest.get("digest"))
    platforms = set()
    for entry in manifest.get("manifests") or []:
        platform = entry.get("platform") or {}
        # Any variant counts: nginx lists linux/arm64/v8.
        platforms.add("%s/%s" % (platform.get("os"), platform.get("architecture")))
    for wanted in PLATFORMS:
        if wanted not in platforms:
            problems.append("no image for %s" % wanted)
    return problems


def run(argv, tries=3):
    """The standard output of a command that reads from the network, tried
    again after a failure."""
    error = ""
    for attempt in range(tries):
        if attempt:
            time.sleep(5)
        try:
            result = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                                    timeout=120)
        except (OSError, subprocess.TimeoutExpired) as e:
            error = str(e)
            continue
        if result.returncode == 0:
            return result.stdout
        error = result.stderr.strip() or "exit status %d" % result.returncode
    raise CheckError("%s: %s" % (" ".join(argv[:4]), error.split("\n")[-1]))


def manifest_of(reference):
    return json.loads(run(["docker", "buildx", "imagetools", "inspect", reference, "--format", "{{json .Manifest}}"]))


def tags_of(repository):
    refs = run(["git", "ls-remote", "--tags", "--refs", "https://github.com/%s.git" % repository])
    return [line.split("refs/tags/", 1)[1] for line in refs.split("\n") if "refs/tags/" in line]


def python_image_exists(release):
    url = "https://hub.docker.com/v2/repositories/library/python/tags/%s-slim" % release
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            return response.status == 200
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise CheckError("%s: HTTP %d" % (url, e.code))
    except (urllib.error.URLError, OSError) as e:
        raise CheckError("%s: %s" % (url, e))


def check_images():
    lines = compose_images()
    files = collections.OrderedDict()
    failed = errors = 0
    for relative, image in lines:
        if split_image(image) is None:
            print("FAIL  %s: %s is not name:tag@sha256:<digest>" % (relative, image))
            failed += 1
        else:
            files.setdefault(image, []).append(relative)
    for image, used_in in files.items():
        name, tag, digest = split_image(image)
        where = "%s:%s@%s (%s)" % (name, tag, digest, ", ".join(used_in))
        try:
            problems = image_problems(manifest_of("%s:%s" % (name, tag)), digest)
        except (CheckError, ValueError) as e:
            print("ERROR %s: %s" % (where, e))
            errors += 1
            continue
        failed += bool(problems)
        print("%-5s %s%s" % ("FAIL" if problems else "ok", where, ": " + "; ".join(problems) if problems else ""))
    print("%d image lines in compose/*.yml, %d images, %d failed, %d not checked" % (len(lines), len(files), failed,
                                                                                    errors))
    return 2 if errors or not lines else 1 if failed else 0


def check_upstream():
    pinned = pins()
    failed = errors = 0
    for name in list(UPSTREAMS) + ["Python"]:
        try:
            if name == "Python":
                source = "hub.docker.com/_/python"
                status, message = compare_python(pinned[name], python_image_exists)
            else:
                source = "github.com/%s" % (UPSTREAMS[name].repository or pinned["%s repository" % name])
                status, message = compare(name, pinned[name], tags_of(source.split("/", 1)[1]))
        except CheckError as e:
            print("%-7s %-19s %-13s %s" % ("ERROR", name, pinned[name], e))
            errors += 1
            continue
        failed += status != "ok"
        print("%-7s %-19s %-13s %s (%s)" % (status.upper(), name, pinned[name], message, source))
    print("%d pins, %d not current, %d not checked" % (len(UPSTREAMS) + 1, failed, errors))
    return 2 if errors else 1 if failed else 0


def main(argv):
    checks = {"images": check_images, "upstream": check_upstream}
    if len(argv) != 2 or argv[1] not in checks:
        print("usage: %s images|upstream" % argv[0], file=sys.stderr)
        return 2
    try:
        return checks[argv[1]]()
    except CheckError as e:
        print("ERROR %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
