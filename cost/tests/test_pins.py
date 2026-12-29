"""The check of the pinned versions, .github/ci/check-pins.py, which
.github/workflows/pins.yml runs every week.

Dependabot can't read the stack's pins: the images of compose/*.yml, and the
versions in installer/common.sh and in ci.yml. The script compares each with
its registry and with its upstream project's tags. A check that misreads a
pin or a tag would call a stale pin current, and nobody would look.

These tests use no network and no Docker. They check that the script reads
every pin of the repository, and run its comparisons on fixed lists of tags
and on fixed manifests: a "v" before the version, nginx's release- tags and
its stable branches, dcgm-exporter's two-part tag, Grafana's security
releases, and a pin that stays within its minor version. And they check
that the pinned Grafana is not below the release of its minor version that
has the fixes of the CVEs that Grafana published on 2026-12-22.
"""
import contextlib
import importlib.util
import io
import os
import re
import unittest

from . import test_queries as q
from .test_release_docs import pinned_in_common_sh, pinned_tags

SCRIPT = os.path.join(q.REPO, ".github", "ci", "check-pins.py")
WORKFLOWS = os.path.join(q.REPO, ".github", "workflows")
DEPENDABOT = os.path.join(q.REPO, ".github", "dependabot.yml")
IMAGES = ["grafana/grafana", "nginx", "nvcr.io/nvidia/k8s/dcgm-exporter", "prom/cloudwatch-exporter",
          "prom/prometheus", "prom/pushgateway", "quay.io/prometheus/node-exporter"]
DIGEST = "sha256:" + "a" * 64
OTHER_DIGEST = "sha256:" + "b" * 64
# The first release of each minor version of Grafana whose release notes
# list the fixes of the CVEs that Grafana published on 2026-12-22: v13.0.16,
# v13.1.13, v13.2.9 and v13.3.4 list the eight, v13.4.1 seven of them. A
# later minor version came out after them.
GRAFANA_FIXED = {(13, 0): (13, 0, 16), (13, 1): (13, 1, 13), (13, 2): (13, 2, 9), (13, 3): (13, 3, 4),
                 (13, 4): (13, 4, 1)}


def load():
    """The script as a module: its name is not one that import takes."""
    spec = importlib.util.spec_from_file_location("check_pins", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check = load()


def manifest(digest, *platforms):
    """A tag's manifest as docker buildx imagetools inspect prints it."""
    entries = []
    for platform in platforms:
        parts = platform.split("/")
        entry = {"os": parts[0], "architecture": parts[1]}
        if len(parts) > 2:
            entry["variant"] = parts[2]
        entries.append({"digest": OTHER_DIGEST, "platform": entry})
    return {"schemaVersion": 2, "digest": digest, "manifests": entries}


class RepositoryPinsTest(unittest.TestCase):
    """What the script reads from this repository."""

    def test_every_image_line_of_the_compose_files(self):
        found = check.compose_images()
        # Nine lines in three files, for seven images.
        self.assertEqual([relative for relative, _ in found],
                         ["compose/compute.gpu.yml"] * 2 + ["compose/compute.yml"] + ["compose/head.yml"] * 6)
        parts = [check.split_image(image) for _, image in found]
        self.assertNotIn(None, parts)
        self.assertEqual(sorted(set(name for name, _, _ in parts)), IMAGES)
        self.assertEqual(dict((name, tag) for name, tag, _ in parts), pinned_tags())
        # The lines are counted by another reading of the files.
        lines = sum(len(re.findall(r"^\s*image:", q.read(os.path.join(q.REPO, relative)), re.M))
                    for relative in sorted(set(relative for relative, _ in found)))
        self.assertEqual(lines, len(found))

    def test_the_default_of_a_variable_is_the_image(self):
        # dcgm-exporter's image can be replaced through DCGM_EXPORTER_IMAGE.
        text = q.read(os.path.join(q.REPO, "compose", "compute.gpu.yml"))
        self.assertEqual(len(re.findall(r"^\s*image: \$\{DCGM_EXPORTER_IMAGE:-\S+\}$", text, re.M)), 1)
        dcgm = [image for _, image in check.compose_images() if "dcgm-exporter" in image]
        self.assertEqual(len(dcgm), 1)
        self.assertRegex(dcgm[0], r"^nvcr\.io/nvidia/k8s/dcgm-exporter:[0-9.]+-[0-9.]+@sha256:[0-9a-f]{64}$")

    def test_an_image_without_a_tag_or_without_a_digest_is_not_pinned(self):
        for image in ("nginx", "nginx:1.30.9-alpine", "nginx@" + DIGEST, "nginx:1.30.9-alpine@sha256:abc",
                      "nginx:1.30.9-alpine@sha512:" + "a" * 64, "${IMAGE}", "nginx:1.30.9-alpine@" + DIGEST + "0"):
            with self.subTest(image=image):
                self.assertIsNone(check.split_image(image))
        self.assertEqual(check.split_image("quay.io/prometheus/node-exporter:v1.13.1@" + DIGEST),
                         ("quay.io/prometheus/node-exporter", "v1.13.1", DIGEST))

    def test_the_pins_that_the_upstream_check_compares(self):
        pinned = check.pins()
        self.assertEqual(list(pinned), [
            "Prometheus", "Pushgateway", "node_exporter", "cloudwatch-exporter", "dcgm-exporter", "nginx",
            "Grafana", "Metrics Drilldown", "Docker Compose", "Slurm exporter", "Slurm exporter repository",
            "shellcheck", "actionlint", "Python"])
        # Each has an upstream, but the repository's name and Python, which
        # is compared with the images on Docker Hub.
        self.assertEqual([name for name in pinned if name not in check.UPSTREAMS],
                         ["Slurm exporter repository", "Python"])
        self.assertEqual(sorted(check.UPSTREAMS), sorted(set(pinned) - {"Slurm exporter repository", "Python"}))
        tags = pinned_tags()
        for name, image in (("Prometheus", "prom/prometheus"), ("Pushgateway", "prom/pushgateway"),
                            ("node_exporter", "quay.io/prometheus/node-exporter"),
                            ("cloudwatch-exporter", "prom/cloudwatch-exporter"),
                            ("dcgm-exporter", "nvcr.io/nvidia/k8s/dcgm-exporter"), ("nginx", "nginx"),
                            ("Grafana", "grafana/grafana")):
            with self.subTest(name=name):
                self.assertEqual(pinned[name], tags[image])
        # Every image of the compose files is among them.
        self.assertEqual(len(tags), 7)
        self.assertEqual(pinned["Docker Compose"], pinned_in_common_sh("COMPOSE_PLUGIN_VERSION"))
        self.assertEqual(pinned["Slurm exporter"], pinned_in_common_sh("SLURM_EXPORTER_VERSION"))
        self.assertEqual(pinned["Slurm exporter repository"], pinned_in_common_sh("SLURM_EXPORTER_REPO"))
        head = q.read(os.path.join(q.REPO, "compose", "head.yml"))
        self.assertIn("      - 'GF_PLUGINS_PREINSTALL=grafana-metricsdrilldown-app@%s'\n" % pinned["Metrics Drilldown"],
                      head)
        workflow = q.read(os.path.join(WORKFLOWS, "ci.yml"))
        self.assertIn("\n  SHELLCHECK_VERSION: %s\n" % pinned["shellcheck"], workflow)
        self.assertIn("\n  ACTIONLINT_VERSION: %s\n" % pinned["actionlint"], workflow)
        # The newest Python of the unit tests' matrix, by number: 3.15 is
        # newer than 3.7.
        matrix = re.findall(r"^          - python: '(\d+)\.(\d+)'$", workflow, re.M)
        self.assertGreaterEqual(len(matrix), 3)
        self.assertEqual(pinned["Python"], "%d.%d" % max((int(a), int(b)) for a, b in matrix))
        self.assertIn(("3", "7"), matrix)

    def test_every_pin_is_a_version_as_its_upstream_is_read(self):
        pinned = check.pins()
        for name, upstream in check.UPSTREAMS.items():
            with self.subTest(name=name):
                self.assertIsNotNone(check.version(upstream.pin, pinned[name]), pinned[name])
        # The one repository that the pins name themselves.
        self.assertEqual([name for name, upstream in check.UPSTREAMS.items() if upstream.repository is None],
                         ["Slurm exporter"])
        self.assertRegex(pinned["Slurm exporter repository"], r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
        self.assertRegex(pinned["Python"], r"^3\.\d+$")

    def test_grafana_is_not_below_the_release_with_the_fixes_of_2026_12_22(self):
        # A pin within one of these minor versions is at that release or a
        # later one, and a pin of another minor version is of a later one:
        # no release of a minor version before 13.0 lists the eight.
        pinned = check.version(check.UPSTREAMS["Grafana"].pin, check.pins()["Grafana"])
        self.assertIsNotNone(pinned)
        if pinned[:2] in GRAFANA_FIXED:
            self.assertGreaterEqual(pinned[:3], GRAFANA_FIXED[pinned[:2]])
        else:
            self.assertGreater(pinned[:2], max(GRAFANA_FIXED))


class CompareTest(unittest.TestCase):
    """A pin against a fixed list of its project's tags."""

    def status(self, name, pinned, tags):
        return check.compare(name, pinned, tags)[0]

    def test_a_v_before_the_version_and_tags_that_are_not_releases(self):
        tags = ["v3.16.0", "v3.16.1", "v3.17.0-rc.0", "v3.17.0-rc.1", "v3.17.0", "v3.18.0-rc.0", "v0.300.1",
                "sdk/v9.9.9", "nightly"]
        self.assertEqual(check.compare("Prometheus", "v3.17.0", tags), ("ok", "the newest"))
        self.assertEqual(check.compare("Prometheus", "v3.16.1", tags), ("behind", "upstream has 3.17.0"))
        # The pin and the tag need not agree on the "v": actionlint's
        # version in ci.yml has none, and its tags have one.
        self.assertEqual(self.status("actionlint", "1.7.12", ["v1.7.11", "v1.7.12"]), "ok")
        self.assertEqual(self.status("actionlint", "1.7.12", ["v1.7.12", "v1.7.13"]), "behind")
        self.assertEqual(self.status("Slurm exporter", "1.8.0", ["v1.7.0", "v1.8.0"]), "ok")
        self.assertEqual(self.status("Docker Compose", "v5.8.1", ["v5.8.1", "v5.9.0-rc.1"]), "ok")

    def test_versions_are_compared_as_numbers(self):
        # As text, 1.11.4 is newer than 1.11.10, and 3.9.0 than 3.10.0.
        self.assertEqual(self.status("Pushgateway", "v1.11.4", ["v1.11.4", "v1.11.5"]), "behind")
        self.assertEqual(self.status("Pushgateway", "v1.11.9", ["v1.11.9", "v1.11.10"]), "behind")
        self.assertEqual(self.status("Pushgateway", "v1.11.10", ["v1.11.9", "v1.11.10"]), "ok")
        self.assertEqual(self.status("Prometheus", "v3.9.0", ["v3.9.0", "v3.10.0"]), "behind")
        self.assertEqual(self.status("Prometheus", "v3.17.0", ["v3.17.0", "v4.0.0"]), "behind")

    def test_a_latest_release_that_lags_does_not_hide_a_newer_tag(self):
        # cloudwatch_exporter's v0.19.0 and the Pushgateway's v1.11.5 had a
        # tag and an image while GitHub's "latest release" named the
        # version before. The check reads tags.
        self.assertEqual(check.compare("cloudwatch-exporter", "v0.18.0", ["v0.17.0", "v0.18.0", "v0.19.0"]),
                         ("behind", "upstream has 0.19.0"))

    def test_the_dcgm_exporter_tag_has_two_versions(self):
        # The image: <DCGM version>-<exporter version>. The project's tags:
        # the exporter version, and before that the same pair.
        tags = ["4.5.2-4.8.1", "4.6.0-4.8.3", "4.8.4", "4.9.0", "4.10.0"]
        self.assertEqual(self.status("dcgm-exporter", "4.8.0-4.10.0", tags), "ok")
        self.assertEqual(check.compare("dcgm-exporter", "4.7.0-4.9.0", tags), ("behind", "upstream has 4.10.0"))
        self.assertEqual(self.status("dcgm-exporter", "4.8.0-4.10.0", tags + ["4.10.1"]), "behind")
        # The DCGM version alone decides nothing.
        self.assertEqual(self.status("dcgm-exporter", "4.9.9-4.10.0", tags), "ok")

    def test_nginx_stays_on_its_stable_branch(self):
        tags = ["release-1.28.3", "release-1.30.8", "release-1.30.9", "release-1.31.10", "release-1.31.11"]
        # 1.31 is mainline: its tags are not releases of a stable branch.
        self.assertEqual(check.compare("nginx", "1.30.9-alpine", tags), ("ok", "the newest 1.30"))
        self.assertEqual(check.compare("nginx", "1.30.8-alpine", tags), ("behind", "upstream has 1.30.9"))
        self.assertEqual(self.status("nginx", "1.30.9-alpine", tags + ["release-1.30.10"]), "behind")
        # The next stable branch is information, and the pin stays current.
        self.assertEqual(check.compare("nginx", "1.30.9-alpine", tags + ["release-1.32.0", "release-1.32.1"]),
                         ("ok", "the newest 1.30; newer minor versions exist, up to 1.32.1"))
        self.assertEqual(check.compare("nginx", "1.30.8-alpine", tags + ["release-1.32.0"]),
                         ("behind", "upstream has 1.30.9; newer minor versions exist, up to 1.32.0"))
        # The tag of the image, not the bare version, is what the files pin.
        self.assertEqual(self.status("nginx", "1.30.9", tags), "unknown")

    def test_grafana_stays_within_its_minor_and_sees_security_releases(self):
        tags = ["v13.2.8", "v13.3.0", "v13.3.2", "v13.3.3", "v13.4.0", "v13.0.1+security-01", "@grafana/ui@100.0.0",
                "v13.4.0-pre"]
        self.assertEqual(check.compare("Grafana", "13.3.3", tags),
                         ("ok", "the newest 13.3; newer minor versions exist, up to 13.4.0"))
        self.assertEqual(check.compare("Grafana", "13.3.2", tags),
                         ("behind", "upstream has 13.3.3; newer minor versions exist, up to 13.4.0"))
        # A security release of the pinned version: the tag ends in
        # +security-NN, and the image's tag in -security-NN.
        tags.append("v13.3.3+security-01")
        self.assertEqual(check.compare("Grafana", "13.3.3", tags),
                         ("behind", "upstream has 13.3.3+security-01; newer minor versions exist, up to 13.4.0"))
        self.assertEqual(self.status("Grafana", "13.3.3-security-01", tags), "ok")
        self.assertEqual(self.status("Grafana", "13.3.3-security-01", tags + ["v13.3.3+security-02"]), "behind")
        self.assertEqual(self.status("Grafana", "13.3.3-security-01", tags + ["v13.3.4"]), "behind")

    def test_a_pin_that_is_not_among_the_tags_is_not_called_current(self):
        # The project then names its releases in a way that the check
        # doesn't read, and "the newest" would mean nothing.
        self.assertEqual(check.compare("Prometheus", "v3.17.0", ["v3.16.0", "v3.16.1"]),
                         ("unknown", "3.17.0 is not among the project's 2 stable tags"))
        self.assertEqual(check.compare("Prometheus", "v3.17.0", []),
                         ("unknown", "3.17.0 is not among the project's 0 stable tags"))
        self.assertEqual(check.compare("Prometheus", "3.17", ["v3.17.0"]),
                         ("unknown", "3.17 is not a version as this check reads it"))
        self.assertEqual(self.status("Prometheus", "latest", ["v3.17.0"]), "unknown")

    def test_python_is_compared_with_the_images_that_exist(self):
        def images(*releases):
            return lambda release: release in releases
        self.assertEqual(check.compare_python("3.15", images("3.14", "3.15")),
                         ("ok", "the newest with a python:<version>-slim image"))
        self.assertEqual(check.compare_python("3.15", images("3.15", "3.16")),
                         ("behind", "python:3.16-slim exists"))
        self.assertEqual(check.compare_python("3.15", images("3.16", "3.17")),
                         ("behind", "python:3.17-slim exists"))
        # 3.9 to 3.10: by number.
        self.assertEqual(check.compare_python("3.9", images("3.10")), ("behind", "python:3.10-slim exists"))

    def test_how_a_version_is_shown(self):
        self.assertEqual(check.show((1, 30, 9)), "1.30.9")
        self.assertEqual(check.show((13, 3, 3, 0)), "13.3.3")
        self.assertEqual(check.show((13, 3, 3, 1)), "13.3.3+security-01")


class ImageTest(unittest.TestCase):
    """A pinned digest against a tag's manifest."""

    def test_the_pinned_digest_and_both_platforms(self):
        self.assertEqual(check.image_problems(manifest(DIGEST, "linux/amd64", "linux/arm64"), DIGEST), [])
        # nginx names the variant, and others list more platforms and the
        # attestations of a build.
        self.assertEqual(check.image_problems(manifest(DIGEST, "linux/amd64", "linux/arm64/v8", "linux/arm/v7",
                                                       "linux/s390x", "unknown/unknown"), DIGEST), [])

    def test_a_tag_that_moved(self):
        self.assertEqual(check.image_problems(manifest(OTHER_DIGEST, "linux/amd64", "linux/arm64"), DIGEST),
                         ["the tag now names %s" % OTHER_DIGEST])

    def test_a_missing_platform(self):
        self.assertEqual(check.image_problems(manifest(DIGEST, "linux/amd64"), DIGEST), ["no image for linux/arm64"])
        self.assertEqual(check.image_problems(manifest(DIGEST, "linux/arm64", "windows/amd64"), DIGEST),
                         ["no image for linux/amd64"])
        # arm/v7 is not arm64.
        self.assertEqual(check.image_problems(manifest(DIGEST, "linux/amd64", "linux/arm/v7"), DIGEST),
                         ["no image for linux/arm64"])
        # An image for one platform has no list of manifests.
        self.assertEqual(check.image_problems({"schemaVersion": 2, "digest": DIGEST}, DIGEST),
                         ["no image for linux/amd64", "no image for linux/arm64"])

    def test_the_script_says_how_it_is_called(self):
        for argv in (["check-pins.py"], ["check-pins.py", "all"], ["check-pins.py", "images", "upstream"]):
            with self.subTest(argv=argv):
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    self.assertEqual(check.main(argv), 2)
                self.assertEqual(stderr.getvalue(), "usage: check-pins.py images|upstream\n")


class WorkflowTest(unittest.TestCase):
    """Where the checks run: pins.yml, a weekly ci.yml, and Dependabot for
    what it can read."""

    def test_the_pins_workflow(self):
        text = q.read(os.path.join(WORKFLOWS, "pins.yml"))
        self.assertIn("\nname: Pinned versions\n", text)
        self.assertIn("\n    name: Pinned versions against upstream\n", text)
        self.assertIn("\n  schedule:\n    - cron: '53 4 * * 1'\n  workflow_dispatch:\n  pull_request:\n    paths:\n"
                      "      - 'compose/**'\n      - 'installer/common.sh'\n      - '.github/workflows/*.yml'\n"
                      "      - '.github/ci/check-pins.py'\n", text)
        self.assertIn("\npermissions:\n  contents: read\n", text)
        steps = re.findall(r"^        run: (.*)$", text, re.M)
        self.assertEqual(steps, ["python3 .github/ci/check-pins.py images",
                                 "python3 .github/ci/check-pins.py upstream"])
        # A new upstream release must not fail a pull request that has
        # nothing to do with it: the comparison runs weekly and on demand.
        self.assertIn("        if: github.event_name != 'pull_request'\n"
                      "        run: python3 .github/ci/check-pins.py upstream\n", text)
        # The job needs no secret and no token.
        self.assertNotIn("secrets.", text)
        self.assertNotIn("github.token", text)
        # The checkout is pinned as in ci.yml.
        checkout = re.findall(r"uses: (actions/checkout@[0-9a-f]{40})  # v", q.read(os.path.join(WORKFLOWS, "ci.yml")))
        self.assertEqual(len(set(checkout)), 1)
        self.assertEqual(re.findall(r"uses: (\S+)", text), [checkout[0]])

    def test_ci_runs_every_week_too(self):
        text = q.read(os.path.join(WORKFLOWS, "ci.yml"))
        self.assertIn("\non:\n  push:\n    branches: [main]\n  pull_request:\n  schedule:\n    - cron: '41 4 * * 1'\n",
                      text)
        # The three weekly workflows start at different minutes.
        crons = [re.findall(r"- cron: '([^']+)'", q.read(os.path.join(WORKFLOWS, name)))
                 for name in ("ci.yml", "installer-full.yml", "pins.yml")]
        self.assertEqual(crons, [["41 4 * * 1"], ["23 4 * * 1"], ["53 4 * * 1"]])

    def test_dependabot_watches_the_actions_and_the_ci_packages(self):
        text = q.read(DEPENDABOT)
        code = [line for line in text.split("\n") if line.strip() and not line.lstrip().startswith("#")]
        self.assertEqual(code, [
            "version: 2",
            "updates:",
            "  - package-ecosystem: github-actions",
            "    directory: /",
            "    schedule:",
            "      interval: weekly",
            "  - package-ecosystem: pip",
            "    directory: /.github/ci",
            "    schedule:",
            "      interval: weekly"])
        self.assertTrue(os.path.isfile(os.path.join(q.REPO, ".github", "ci", "requirements.txt")))
        # It says where the pins that it can't read are checked.
        self.assertIn("pins.yml", text)


if __name__ == "__main__":
    unittest.main()
