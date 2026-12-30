"""The operating system images of the installer harness, and what the
harness does when a registry refuses a pull (tests/installer/images and
tests/installer/lib.sh).

The harness builds one prepared image per operating system, from a container
image that tests/installer/images pins by digest. A registry can refuse an
anonymous pull. Amazon ECR Public answered CI's runners with "429 Too Many
Requests - Server message: toomanyrequests: Data limit exceeded" for more
than ten minutes: each time, the harness's three tries, 20 s apart, all got
it, and the job failed without a fault in the repository. So each line of
the file also names a second repository, in another registry, that holds the
same image under the same digest, and the harness pulls from it as soon as
the first registry refuses. The digest is the image, so a run tests the same
files whichever registry served them.

These tests use no network and no Docker. They check the file, and run
lib.sh's functions with a stand-in for docker that refuses the pulls from
the registries a test names, with the registry's message, and with a sleep
that records its calls and returns at once.
"""
import os
import re
import unittest

from . import test_queries as q
from .shell_sandbox import Sandbox, read

HARNESS = os.path.join(q.REPO, "tests", "installer")
IMAGES = os.path.join(HARNESS, "images")
LIB = os.path.join(HARNESS, "lib.sh")

# <registry>/<repository>:<tag>@sha256:<digest>
PINNED = re.compile(r"^([a-z0-9.-]+)/([a-z0-9][a-z0-9./-]*):([A-Za-z0-9][A-Za-z0-9._-]*)@(sha256:[0-9a-f]{64})$")
# <registry>/<repository>, without a tag and without a digest
REPOSITORY = re.compile(r"^([a-z0-9.-]+)/([a-z0-9][a-z0-9./-]*)$")
PREPARED_TAG = r"monitoring-installer-test:%s-%s-[0-9a-f]{12}"

# What Docker printed for the pull that Amazon ECR Public refused, and what
# BuildKit printed when a build had to pull the image itself.
REFUSAL = "toomanyrequests: Data limit exceeded"

# Images are the lines of $STUB/present. A pull from a registry that is a
# line of $STUB/refused fails as the refused one did, and so does a build
# whose base image is absent and comes from such a registry: BuildKit then
# pulls it itself. The registry of an image is what stands before its first
# slash. Every call is a line of $STUB/docker.log.
DOCKER = r'''#!/bin/bash
echo "$*" >> "${STUB}/docker.log"
present() { grep -qxF -- "$1" "${STUB}/present" 2>/dev/null; }
refused() { grep -qxF -- "${1%%/*}" "${STUB}/refused" 2>/dev/null; }
case "$1 ${2:-}" in
    "image inspect")
        present "$3" && exit 0
        echo "Error response from daemon: No such image: $3" >&2
        exit 1 ;;
    "pull -q")
        if refused "$3"; then
            echo "Error response from daemon: toomanyrequests: Data limit exceeded" >&2
            exit 1
        fi
        echo "$3" >> "${STUB}/present"
        echo "$3" ;;
    build\ *)
        base="" tag=""
        while [[ $# -gt 0 ]]; do
            case "$1" in
                --build-arg) base="${2#BASE=}"; shift ;;
                -t) tag="$2"; shift ;;
            esac
            shift
        done
        if ! present "${base}" && refused "${base}"; then
            echo "ERROR: failed to solve: ${base}: failed to resolve source metadata for ${base}: unexpected status code: 429 Too Many Requests - Server message: toomanyrequests: Data limit exceeded"
            exit 1
        fi
        echo "${tag}" >> "${STUB}/present" ;;
    *)
        echo "the stand-in for docker has no: docker $*" >&2
        exit 64 ;;
esac
'''


def image_lines():
    """[(os, image, second repository or None)] of tests/installer/images."""
    lines = []
    for line in read(IMAGES).split("\n"):
        if line and not line.startswith("#"):
            fields = line.split()
            lines.append((fields[0], fields[1], fields[2] if len(fields) > 2 else None))
    return lines


def registry(image):
    return image.split("/", 1)[0]


def in_second_registry(image, second):
    """The image by its digest in its second repository."""
    return "%s@%s" % (second, image.split("@", 1)[1])


class ImagesFileTest(unittest.TestCase):
    def test_every_operating_system_is_pinned_by_digest_in_two_registries(self):
        lines = image_lines()
        self.assertEqual(len(lines), 9)
        self.assertEqual(len(set(name for name, _, _ in lines)), len(lines))
        for name, image, second in lines:
            with self.subTest(os=name):
                self.assertRegex(image, PINNED)
                self.assertIsNotNone(second, "%s names one registry only: a refusal of it fails the run" % name)
                self.assertRegex(second, REPOSITORY)
                self.assertNotEqual(registry(second), registry(image),
                                    "the second repository of %s is in the registry of the first" % name)

    def test_the_file_has_nothing_but_comments_and_image_lines(self):
        for line in read(IMAGES).split("\n")[:-1]:
            self.assertTrue(line.startswith("#") or re.match(r"^[a-z0-9]+ \S+ \S+$", line), line)


class PullTest(unittest.TestCase):
    """ensure_prepared_image, which image.sh, run.sh and matrix.sh call, and
    ensure_image, which pulls the Prometheus image for promtool."""

    def harness(self, function, *arguments, present=(), refused=()):
        """(result, docker's calls, sleep's calls) of a function of lib.sh."""
        sandbox = Sandbox(self)
        sandbox.stub("docker", DOCKER)
        sandbox.record("sleep")
        sandbox.write(os.path.join(sandbox.state, "present"), "".join(line + "\n" for line in present))
        sandbox.write(os.path.join(sandbox.state, "refused"), "".join(line + "\n" for line in refused))
        result = sandbox.run(["bash", "-c", '. "$1"; shift; "$@"', "harness", LIB, function] + list(arguments))
        return result, sandbox.calls("docker"), sandbox.calls("sleep")

    def pulls(self, calls):
        return [call.split()[-1] for call in calls if call.startswith("pull ")]

    def bases(self, calls):
        return [re.search(r"--build-arg BASE=(\S+)", call).group(1) for call in calls if call.startswith("build ")]

    def test_the_first_registry_serves_the_image_when_it_does_not_refuse(self):
        for name, image, _ in image_lines():
            with self.subTest(os=name):
                result, calls, sleeps = self.harness("ensure_prepared_image", name, "base")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertRegex(result.stdout, "^%s\n$" % PREPARED_TAG % (name, "base"))
                self.assertEqual(self.pulls(calls), [image])
                self.assertEqual(self.bases(calls), [image])
                self.assertEqual(sleeps, [])

    def test_a_refusal_of_the_first_registry_goes_to_the_second_at_once(self):
        for name, image, second in image_lines():
            with self.subTest(os=name):
                other = in_second_registry(image, second)
                result, calls, sleeps = self.harness("ensure_prepared_image", name, "head",
                                                     refused=[registry(image)])
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertRegex(result.stdout, "^%s\n$" % PREPARED_TAG % (name, "head"))
                self.assertIn(REFUSAL, result.stderr)
                self.assertEqual(self.pulls(calls), [image, other])
                # The build starts from the image that the pull left, so it
                # needs nothing from the registry that refused.
                self.assertEqual(self.bases(calls), [other])
                self.assertEqual(sleeps, [], "the second registry is tried before any wait")

    def test_the_prepared_image_has_one_tag_whichever_registry_served_it(self):
        name, image, _ = image_lines()[0]
        first, _, _ = self.harness("ensure_prepared_image", name, "base")
        second, _, _ = self.harness("ensure_prepared_image", name, "base", refused=[registry(image)])
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(second.stdout, first.stdout)

    def test_two_registries_that_refuse_are_tried_three_times_and_fail_the_run(self):
        name, image, second = image_lines()[0]
        other = in_second_registry(image, second)
        result, calls, sleeps = self.harness("ensure_prepared_image", name, "base",
                                             refused=[registry(image), registry(other)])
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertEqual(self.pulls(calls), [image, other] * 3)
        self.assertEqual(sleeps, ["sleep 20", "sleep 20"])
        self.assertEqual(self.bases(calls), [])
        self.assertIn("ERROR: could not pull %s, or %s\n" % (image, other), result.stderr)

    def test_an_image_that_is_present_is_not_pulled(self):
        name, image, second = image_lines()[0]
        other = in_second_registry(image, second)
        for present in (image, other):
            with self.subTest(present=present):
                # Neither registry would serve it now.
                result, calls, sleeps = self.harness("ensure_prepared_image", name, "base", present=[present],
                                                     refused=[registry(image), registry(other)])
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.pulls(calls), [])
                self.assertEqual(self.bases(calls), [present])
                self.assertEqual(sleeps, [])

    def test_a_prepared_image_that_is_present_is_neither_pulled_nor_built(self):
        name, image, _ = image_lines()[0]
        built, _, _ = self.harness("ensure_prepared_image", name, "base")
        tag = built.stdout.strip()
        result, calls, _ = self.harness("ensure_prepared_image", name, "base", present=[tag],
                                        refused=[registry(image)])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, tag + "\n")
        self.assertEqual(calls, ["image inspect %s" % tag])

    def test_an_image_with_one_registry_is_tried_three_times(self):
        # The Prometheus image of compose/head.yml, for promtool: the digest
        # that the stack pins is in one registry.
        image = "prom/prometheus:v0.0.0@sha256:" + "a" * 64
        result, calls, sleeps = self.harness("ensure_image", image)
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)
        self.assertEqual((self.pulls(calls), sleeps), ([image], []))
        result, calls, sleeps = self.harness("ensure_image", image, refused=[registry(image)])
        # run.sh's output is the run's checks: nothing but an error is printed.
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertEqual(self.pulls(calls), [image] * 3)
        self.assertEqual(sleeps, ["sleep 20", "sleep 20"])
        self.assertIn("ERROR: could not pull %s\n" % image, result.stderr)


if __name__ == "__main__":
    unittest.main()
