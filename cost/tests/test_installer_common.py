"""Functions of installer/common.sh that decide something on their own.

  pick_os_script, detect_os     which OS script installs Docker
  prometheus_retention_size     the size cap on Prometheus data
  set_scrape_block              the marked blocks of scrape jobs
  pushgateway_choice, set_pushgateway, remove_pushgateway_container
                                the Pushgateway, off by default
  detect_slurm_metrics_source   native Slurm metrics or the Slurm exporter
  compose_up_compute, installing_component
                                the component that a kept failure names
  stack_images, remove_replaced_images
                                the images that an upgrade replaces
  remove_legacy_cost_collector  the edit of root's crontab
  release_web_ports_from_apache2, release_prometheus_port_from_cockpit
                                the services that the installer disables
  install_slurm_exporter        the checksum of the download that root runs
  download                      a download that fails first, or keeps failing
  xtrace_suspend, xtrace_restore
                                what keeps secrets out of the install trace

Each test sources installer/common.sh with bash and calls one function, with
stub commands first on PATH. Where the function names an absolute path, it
comes from a copy whose paths point into a temp root (shell_sandbox.py). The
functions that only place files and call systemctl are left to the installer
harness (tests/installer), which runs them as root in an OS container.
"""
import hashlib
import io
import os
import re
import stat
import tarfile
import unittest

from . import test_queries as q
from .shell_sandbox import Sandbox

COMMON_SH = os.path.join(q.REPO, "installer", "common.sh")
CI_YML = os.path.join(q.REPO, ".github", "workflows", "ci.yml")
OS_DIR = os.path.join(q.REPO, "installer", "os")
SOURCE = '. "$1/installer/common.sh"\n'


def pinned(name):
    """The value of a `readonly NAME="value"` line of installer/common.sh."""
    m = re.search(r'^readonly %s="([^"]*)"$' % name, q.read(COMMON_SH), re.M)
    if m is None:
        raise AssertionError("installer/common.sh has no readonly %s" % name)
    return m.group(1)


def function_text(rel, name):
    """The definition of a shell function in a file of the repository: from
    its "name() {" line to the "}" line that closes it."""
    m = re.search(r"^%s\(\) \{\n.*?^\}\n" % re.escape(name), q.read(os.path.join(q.REPO, rel)), re.M | re.S)
    if m is None:
        raise AssertionError("%s has no function %s" % (rel, name))
    return m.group(0)


class CommonCase(unittest.TestCase):

    def setUp(self):
        self.box = Sandbox(self)

    def state(self, name, text):
        return self.box.write(os.path.join(self.box.state, name), text)

    def forget(self, *names):
        """Remove what the stubs recorded, between two runs of one test."""
        for name in names:
            if os.path.exists(os.path.join(self.box.state, name)):
                os.remove(os.path.join(self.box.state, name))

    def bash(self, script, *args, **kwargs):
        """Source installer/common.sh from tree, then run script. tree: the
        repository (default) or the sandbox's relocated copy."""
        tree = kwargs.pop("tree", q.REPO)
        options = kwargs.pop("options", [])
        return self.box.run(["bash"] + options + ["-c", SOURCE + script, "_", tree] + list(args), **kwargs)


class OsScriptTest(CommonCase):
    """pick_os_script: the script for OS_ID and OS_VERSION_ID, or nothing."""

    def pick(self, os_id, version):
        result = self.bash('OS_ID="$2" OS_VERSION_ID="$3"\npick_os_script "$1/installer/os"\n', os_id, version)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return result.stdout

    def test_supported(self):
        cases = (("amzn", "2", "alinux2.sh"), ("amzn", "2023", "alinux2023.sh"),
                 ("ubuntu", "22.04", "ubuntu22.sh"), ("ubuntu", "24.04", "ubuntu24.sh"),
                 ("ubuntu", "26.04", "ubuntu26.sh"),
                 ("rhel", "9.4", "rhel9.sh"), ("rhel", "9.9", "rhel9.sh"), ("rocky", "9.6", "rhel9.sh"),
                 ("almalinux", "9.5", "rhel9.sh"), ("centos", "9", "rhel9.sh"),
                 ("rhel", "10.0", "rhel10.sh"), ("rhel", "10.3", "rhel10.sh"), ("rocky", "10.1", "rhel10.sh"),
                 ("almalinux", "10.0", "rhel10.sh"), ("centos", "10", "rhel10.sh"))
        for os_id, version, script in cases:
            with self.subTest(os="%s %s" % (os_id, version)):
                self.assertEqual(self.pick(os_id, version), os.path.join(OS_DIR, script) + "\n")
                self.assertTrue(os.path.isfile(os.path.join(OS_DIR, script)))

    def test_every_os_script_is_picked_for_some_os(self):
        picked = {os.path.basename(self.pick(os_id, version).strip()) for os_id, version in (
            ("amzn", "2"), ("amzn", "2023"), ("ubuntu", "22.04"), ("ubuntu", "24.04"), ("ubuntu", "26.04"),
            ("rhel", "9.4"), ("rhel", "10.0"))}
        self.assertEqual(picked, set(os.listdir(OS_DIR)))

    def test_not_supported(self):
        for os_id, version in (("rhel", "8.10"), ("rocky", "8.9"), ("ubuntu", "20.04"), ("ubuntu", "22.10"),
                               ("ubuntu", "24.10"), ("ubuntu", "25.04"), ("ubuntu", "26.10"), ("debian", "12"),
                               ("amzn", "2022"), ("amzn", "2018.03"), ("sles", "15.5"), ("fedora", "41"),
                               ("unknown", "unknown")):
            with self.subTest(os="%s %s" % (os_id, version)):
                self.assertEqual(self.pick(os_id, version), "\n")


# /etc/os-release, as the operating systems write it.
OS_RELEASE = {
    "Amazon Linux 2": ('NAME="Amazon Linux"\nVERSION="2"\nID="amzn"\nID_LIKE="centos rhel fedora"\n'
                       'VERSION_ID="2"\nPRETTY_NAME="Amazon Linux 2"\n', "amzn 2", "alinux2.sh"),
    "Amazon Linux 2023": ('NAME="Amazon Linux"\nVERSION="2023"\nID="amzn"\nID_LIKE="fedora"\n'
                          'VERSION_ID="2023"\nPLATFORM_ID="platform:al2023"\n', "amzn 2023", "alinux2023.sh"),
    "Ubuntu 24.04": ('PRETTY_NAME="Ubuntu 24.04.1 LTS"\nNAME="Ubuntu"\nVERSION_ID="24.04"\n'
                     'VERSION="24.04.1 LTS (Noble Numbat)"\nVERSION_CODENAME=noble\nID=ubuntu\nID_LIKE=debian\n',
                     "ubuntu 24.04", "ubuntu24.sh"),
    "RHEL 9.4": ('NAME="Red Hat Enterprise Linux"\nVERSION="9.4 (Plow)"\nID="rhel"\nID_LIKE="fedora"\n'
                 'VERSION_ID="9.4"\nPLATFORM_ID="platform:el9"\n', "rhel 9.4", "rhel9.sh"),
    "Rocky Linux 10.0": ('NAME="Rocky Linux"\nVERSION="10.0 (Red Quartz)"\nID="rocky"\n'
                         'ID_LIKE="rhel centos fedora"\nVERSION_ID="10.0"\n', "rocky 10.0", "rhel10.sh"),
    "Debian 12": ('PRETTY_NAME="Debian GNU/Linux 12 (bookworm)"\nNAME="Debian GNU/Linux"\nVERSION_ID="12"\n'
                  'ID=debian\n', "debian 12", ""),
}


class DetectOsTest(CommonCase):
    """detect_os on a temp /etc/os-release, then pick_os_script."""

    def setUp(self):
        super().setUp()
        self.box.relocate(["installer/common.sh"], ["/etc/os-release"])
        self.os_release = self.box.path("/etc/os-release")

    def detect(self):
        return self.bash('detect_os\npick_os_script os\n'
                         'bash -c \'echo "exported: ${OS_ID} ${OS_VERSION_ID}"\'\n', tree=self.box.tree)

    def test_os_release(self):
        for name, (text, detected, script) in OS_RELEASE.items():
            with self.subTest(os=name):
                self.box.write(self.os_release, text)
                result = self.detect()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "[monitoring-install] Detected OS: %s\n%s\nexported: %s\n"
                                 % (detected, "os/" + script if script else "", detected))

    def test_without_id_and_version(self):
        self.box.write(self.os_release, 'NAME="Some Linux"\n')
        result = self.detect()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "[monitoring-install] Detected OS: unknown unknown\n\n"
                                        "exported: unknown unknown\n")

    def test_no_os_release_dies(self):
        result = self.detect()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "[monitoring-install][ERROR] %s not found, cannot detect OS\n"
                         % self.os_release)
        self.assertEqual(result.stdout, "")


# docker info --format '{{.DockerRootDir}}' prints $STUB/docker-root, or
# fails when that file is missing. Any other call fails.
DOCKER_INFO = r'''#!/bin/bash
echo "docker $*" >> "${STUB}/docker.log"
[[ "$*" == "info --format {{.DockerRootDir}}" && -e "${STUB}/docker-root" ]] || exit 1
cat "${STUB}/docker-root"
'''
# df -P -B1 <directory> prints $STUB/df-output, or fails without that file.
DF = r'''#!/bin/bash
echo "df $*" >> "${STUB}/df.log"
[[ -e "${STUB}/df-output" ]] || { echo "df: $3: No such file or directory" >&2; exit 1; }
cat "${STUB}/df-output"
'''
DF_50_GIB = ("Filesystem     1-blocks        Used   Available Capacity Mounted on\n"
             "/dev/nvme0n1p1 53687091200 9000000000 44687091200      17%% %s\n")
INVALID_SIZE = ("[monitoring-install][ERROR] Invalid Prometheus retention size '%s': use a whole number followed by "
                "B, KB, MB, GB, TB, PB or EB, for example 20GB\n")


class RetentionSizeTest(CommonCase):
    """prometheus_retention_size, with MONITORING_ETC_DIR in the sandbox and
    stubs of docker and df."""

    def setUp(self):
        super().setUp()
        self.box.stub("docker", DOCKER_INFO)
        self.box.stub("df", DF)
        self.etc = os.path.join(self.box.dir, "etc")
        self.env_file = os.path.join(self.etc, "prometheus.env")
        self.docker_root = os.path.join(self.box.dir, "docker-root")
        os.mkdir(self.docker_root)
        self.state("docker-root", self.docker_root + "\n")
        self.state("df-output", DF_50_GIB % self.docker_root)

    def size(self, **env):
        return self.bash('MONITORING_ETC_DIR="$2"\nprometheus_retention_size\n', self.etc, env=env)

    def assert_size(self, result, size):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, size + "\n")

    def test_a_given_size_is_printed_and_saved(self):
        for size in ("20GB", "1B", "512MB", "100KB", "2TB", "1PB", "1EB"):
            with self.subTest(size=size):
                result = self.size(PROMETHEUS_RETENTION_SIZE=size)
                self.assert_size(result, size)
                self.assertEqual(result.stderr, "")
                self.assertEqual(q.read(self.env_file), "PROMETHEUS_RETENTION_SIZE=%s\n" % size)
                self.assertEqual(stat.S_IMODE(os.stat(self.env_file).st_mode), 0o644)
                self.assertEqual(os.listdir(self.etc), ["prometheus.env"])
        self.assertEqual(stat.S_IMODE(os.stat(self.etc).st_mode), 0o755)
        # Neither the disk nor Docker is asked.
        self.assertEqual(self.box.calls("docker") + self.box.calls("df"), [])

    def test_an_invalid_size_dies_and_keeps_the_saved_one(self):
        self.box.write(self.env_file, "PROMETHEUS_RETENTION_SIZE=16GB\n")
        for size in ("20G", "0GB", "1.5GB", "20gb", "GB", "20 GB", "-1GB", "20GB ", "020GB;id"):
            with self.subTest(size=size):
                result = self.size(PROMETHEUS_RETENTION_SIZE=size)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr, INVALID_SIZE % size)
                self.assertEqual(result.stdout, "")
                self.assertEqual(q.read(self.env_file), "PROMETHEUS_RETENTION_SIZE=16GB\n")

    def test_a_leading_zero_is_not_a_size(self):
        result = self.size(PROMETHEUS_RETENTION_SIZE="020GB")
        self.assertEqual((result.returncode, result.stderr), (1, INVALID_SIZE % "020GB"))

    def test_the_saved_size_is_used(self):
        self.box.write(self.env_file, "PROMETHEUS_RETENTION_SIZE=16GB\n")
        result = self.size()
        self.assert_size(result, "16GB")
        self.assertEqual(result.stderr, "")
        self.assertEqual(self.box.calls("docker") + self.box.calls("df"), [])

    def test_a_given_size_replaces_the_saved_one(self):
        self.box.write(self.env_file, "PROMETHEUS_RETENTION_SIZE=16GB\n")
        self.assert_size(self.size(PROMETHEUS_RETENTION_SIZE="20GB"), "20GB")
        self.assertEqual(q.read(self.env_file), "PROMETHEUS_RETENTION_SIZE=20GB\n")
        self.assert_size(self.size(), "20GB")

    def test_an_invalid_saved_line_warns_and_falls_back_to_the_default(self):
        for text in ("PROMETHEUS_RETENTION_SIZE=20G\n", "PROMETHEUS_RETENTION_SIZE=\n", "# no size\n", "",
                     "PROMETHEUS_RETENTION_SIZE=16GB\nPROMETHEUS_RETENTION_SIZE=oops\n"):
            with self.subTest(saved=text):
                self.box.write(self.env_file, text)
                result = self.size()
                self.assert_size(result, "12800MB")
                self.assertEqual(result.stderr, "[monitoring-install][WARN] Ignoring %s: no valid "
                                                "PROMETHEUS_RETENTION_SIZE line\n" % self.env_file)
                self.assertEqual(q.read(self.env_file), text)

    def test_the_default_is_a_quarter_of_the_docker_roots_file_system(self):
        result = self.size()
        self.assert_size(result, "12800MB")
        self.assertEqual(result.stderr, "")
        self.assertEqual(self.box.calls("docker"), ["docker info --format {{.DockerRootDir}}"])
        self.assertEqual(self.box.calls("df"), ["df -P -B1 " + self.docker_root])
        # The default is computed at every run, and not saved.
        self.assertFalse(os.path.exists(self.etc))

    def test_the_default_in_whole_mib(self):
        for total, size in ((8 * 1024 ** 3, "2048MB"), (10 ** 12, "238418MB"), (8 * 1048576 - 1, "1MB")):
            with self.subTest(bytes=total):
                self.state("df-output", "Filesystem 1-blocks Used Available Capacity Mounted on\n"
                                        "/dev/x %d 1 1 1%% /\n" % total)
                self.assert_size(self.size(), size)

    def test_without_docker_the_default_is_from_the_root_file_system(self):
        for label, docker_root in (("docker info fails", None), ("a directory that doesn't exist",
                                                                 os.path.join(self.box.dir, "nowhere") + "\n"),
                                   ("an empty answer", "\n")):
            with self.subTest(docker=label):
                self.forget("docker-root", "df.log")
                if docker_root is not None:
                    self.state("docker-root", docker_root)
                self.assert_size(self.size(), "12800MB")
                self.assertEqual(self.box.calls("df"), ["df -P -B1 /"])

    def test_an_unreadable_size_dies(self):
        for label, output in (("df fails", None), ("no data line", "Filesystem 1-blocks\n"),
                              ("not a number", "Filesystem 1-blocks\n/dev/x - - -\n")):
            with self.subTest(df=label):
                self.forget("df-output")
                if output is not None:
                    self.state("df-output", output)
                result = self.size()
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr, "[monitoring-install][ERROR] Could not read the size of the file "
                                                "system that holds %s\n" % self.docker_root)
                self.assertEqual(result.stdout, "")

    def test_a_size_that_cannot_be_saved_dies(self):
        # A file where the directory would be.
        self.box.write(self.etc, "")
        result = self.size(PROMETHEUS_RETENTION_SIZE="20GB")
        self.assertEqual(result.returncode, 1)
        self.assertIn("[monitoring-install][ERROR] Could not save the Prometheus retention size to %s\n"
                      % self.env_file, result.stderr)
        self.assertEqual(result.stdout, "")


# A prometheus.yml with two marked blocks, and a snippet in the form of
# prometheus/scrape-*.yml: a header comment, then unindented jobs.
BLOCK_CONFIG = ("scrape_configs:\n"
                "  # BEGIN alpha\n"
                "  - job_name: 'old_alpha'\n"
                "  # END alpha\n"
                "\n"
                "  # BEGIN beta\n"
                "  # END beta\n"
                "\n"
                "  - job_name: 'other'\n")
SNIPPET = ("#\n# A header comment.\n#\n\n# More of the header.\n"
           "- job_name: 'new'\n"
           "  static_configs:\n"
           "    - targets: ['127.0.0.1:1']\n"
           "\n"
           "# A comment between two jobs.\n"
           "- job_name: 'second'\n")
SNIPPET_JOBS = ("  - job_name: 'new'\n"
                "    static_configs:\n"
                "      - targets: ['127.0.0.1:1']\n"
                "\n"
                "  # A comment between two jobs.\n"
                "  - job_name: 'second'\n")
PROMETHEUS_DIR = os.path.join(q.REPO, "prometheus")
PUSHGATEWAY_SNIPPET = os.path.join(PROMETHEUS_DIR, "scrape-pushgateway.yml")
PUSHGATEWAY_LOCATION = os.path.join(q.REPO, "nginx", "pushgateway.location")
EMPTY_PUSHGATEWAY_BLOCK = "  # BEGIN pushgateway\n  # END pushgateway\n"


class ScrapeBlockTest(CommonCase):
    """set_scrape_block: the lines between two marker lines of a
    prometheus.yml become the jobs of a snippet, or nothing."""

    def setUp(self):
        super().setUp()
        self.config = self.box.write(os.path.join(self.box.dir, "prometheus.yml"), BLOCK_CONFIG, 0o640)
        self.snippet = self.box.write(os.path.join(self.box.dir, "snippet.yml"), SNIPPET)

    def block(self, *args):
        result = self.bash('set_scrape_block "${@:2}"\n', self.config, *args)
        self.assertEqual((result.stdout, result.stderr), ("", ""))
        return result.returncode

    def test_fill(self):
        self.assertEqual(self.block("beta", self.snippet), 0)
        self.assertEqual(q.read(self.config), BLOCK_CONFIG.replace(
            "  # BEGIN beta\n", "  # BEGIN beta\n" + SNIPPET_JOBS))

    def test_replace(self):
        self.assertEqual(self.block("alpha", self.snippet), 0)
        self.assertEqual(q.read(self.config), BLOCK_CONFIG.replace("  - job_name: 'old_alpha'\n", SNIPPET_JOBS))

    def test_empty(self):
        for args in (("alpha",), ("alpha", "")):
            with self.subTest(args=args):
                self.box.write(self.config, BLOCK_CONFIG, 0o640)
                self.assertEqual(self.block(*args), 0)
                self.assertEqual(q.read(self.config), BLOCK_CONFIG.replace("  - job_name: 'old_alpha'\n", ""))

    def test_a_second_run_changes_nothing(self):
        self.assertEqual(self.block("beta", self.snippet), 0)
        filled = q.read(self.config)
        self.assertEqual(self.block("beta", self.snippet), 0)
        self.assertEqual(q.read(self.config), filled)
        self.assertEqual(self.block("beta"), 0)
        self.assertEqual(q.read(self.config), BLOCK_CONFIG)
        self.assertEqual(self.block("beta"), 0)
        self.assertEqual(q.read(self.config), BLOCK_CONFIG)

    def test_the_file_is_rewritten_in_place(self):
        # Prometheus's container mounts the directory, and reads the file as
        # nobody: the mode and the inode stay.
        before = os.stat(self.config)
        self.assertEqual(self.block("beta", self.snippet), 0)
        after = os.stat(self.config)
        self.assertEqual((after.st_ino, stat.S_IMODE(after.st_mode)), (before.st_ino, 0o640))
        self.assertEqual(os.listdir(self.box.tmp), [])

    def test_without_both_marker_lines_the_file_stays_as_it_is(self):
        for label, text in (("no BEGIN line", BLOCK_CONFIG.replace("  # BEGIN beta\n", "")),
                            ("no END line", BLOCK_CONFIG.replace("  # END beta\n", "")),
                            ("neither", "scrape_configs:\n  - job_name: 'mine'\n"),
                            ("other indentation", BLOCK_CONFIG.replace("  # BEGIN beta", "# BEGIN beta")),
                            ("a longer name", BLOCK_CONFIG.replace("# BEGIN beta", "# BEGIN beta2"))):
            with self.subTest(config=label):
                self.box.write(self.config, text, 0o640)
                self.assertEqual(self.block("beta", self.snippet), 1)
                self.assertEqual(q.read(self.config), text)
        # The name is not a pattern.
        self.box.write(self.config, BLOCK_CONFIG, 0o640)
        self.assertEqual(self.block("b.ta", self.snippet), 1)
        self.assertEqual(q.read(self.config), BLOCK_CONFIG)

    def test_the_slurm_jobs_go_through_it(self):
        # set_slurm_scrape_jobs, which install.sh calls, fills the block
        # slurm_metrics.
        native = os.path.join(PROMETHEUS_DIR, "scrape-slurm-native.yml")
        results = []
        for call in ('set_slurm_scrape_jobs "$2" "$3"\n', 'set_scrape_block "$2" slurm_metrics "$3"\n'):
            self.box.write(self.config, q.read(os.path.join(PROMETHEUS_DIR, "prometheus.yml")))
            result = self.bash(call, self.config, native)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
            results.append(q.read(self.config))
        self.assertEqual(results[0], results[1])
        self.assertIn("  - job_name: 'slurm_openmetrics_jobs_users_accts'\n", results[0])
        self.assertNotIn("job_name: 'slurm_exporter'", results[0])

    def test_the_pushgateway_block_of_both_configurations(self):
        for name in ("prometheus.yml", "prometheus-pcs.yml"):
            with self.subTest(config=name):
                original = q.read(os.path.join(PROMETHEUS_DIR, name))
                # As shipped, the block is there once, and empty.
                self.assertEqual(original.count(EMPTY_PUSHGATEWAY_BLOCK), 1)
                self.assertEqual(original.count("# BEGIN pushgateway"), 1)
                self.box.write(self.config, original)
                self.assertEqual(self.block("pushgateway", PUSHGATEWAY_SNIPPET), 0)
                filled = q.read(self.config)
                self.assertIn("  # BEGIN pushgateway\n  - job_name: 'pushgateway'\n    honor_labels: true\n", filled)
                self.assertIn("        action: drop\n  # END pushgateway\n", filled)
                self.assertEqual(self.block("pushgateway"), 0)
                self.assertEqual(q.read(self.config), original)


class PushgatewayChoiceTest(CommonCase):
    """pushgateway_choice, with MONITORING_ETC_DIR in the sandbox: off unless
    the operator turns the Pushgateway on, and the choice is kept."""

    def setUp(self):
        super().setUp()
        self.etc = os.path.join(self.box.dir, "etc")
        self.env_file = os.path.join(self.etc, "pushgateway.env")

    def choice(self, **env):
        return self.bash('MONITORING_ETC_DIR="$2"\npushgateway_choice\n', self.etc, env=env)

    def assert_choice(self, result, value):
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, value + "\n", ""))

    def test_off_by_default_and_nothing_is_saved(self):
        for env in ({}, {"PUSHGATEWAY": ""}):
            with self.subTest(environment=env):
                self.assert_choice(self.choice(**env), "off")
                self.assertFalse(os.path.exists(self.etc))

    def test_a_given_value_is_printed_and_saved(self):
        for value in ("on", "off", "on"):
            with self.subTest(value=value):
                self.assert_choice(self.choice(PUSHGATEWAY=value), value)
                self.assertEqual(q.read(self.env_file), "PUSHGATEWAY=%s\n" % value)
                self.assertEqual(stat.S_IMODE(os.stat(self.env_file).st_mode), 0o644)
                self.assertEqual(os.listdir(self.etc), ["pushgateway.env"])
                # Later runs keep it, without the variable.
                self.assert_choice(self.choice(), value)
        self.assertEqual(stat.S_IMODE(os.stat(self.etc).st_mode), 0o755)

    def test_another_value_dies_and_keeps_the_saved_one(self):
        self.box.write(self.env_file, "PUSHGATEWAY=on\n")
        for value in ("maybe", "ON", "1", "true", "on ", " off", "off;id"):
            with self.subTest(value=value):
                result = self.choice(PUSHGATEWAY=value)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr, "[monitoring-install][ERROR] Invalid PUSHGATEWAY value '%s': use on "
                                                "or off\n" % value)
                self.assertEqual(result.stdout, "")
                self.assertEqual(q.read(self.env_file), "PUSHGATEWAY=on\n")

    def test_a_saved_file_without_a_valid_line_warns_and_gives_off(self):
        for text in ("PUSHGATEWAY=maybe\n", "PUSHGATEWAY=\n", "# no choice\n", "",
                     "PUSHGATEWAY=on\nPUSHGATEWAY=oops\n"):
            with self.subTest(saved=text):
                self.box.write(self.env_file, text)
                result = self.choice()
                self.assertEqual((result.returncode, result.stdout), (0, "off\n"))
                self.assertEqual(result.stderr, "[monitoring-install][WARN] Ignoring %s: no valid PUSHGATEWAY line\n"
                                 % self.env_file)
                self.assertEqual(q.read(self.env_file), text)

    def test_the_last_saved_line_counts(self):
        self.box.write(self.env_file, "PUSHGATEWAY=off\nPUSHGATEWAY=on\n")
        self.assert_choice(self.choice(), "on")

    def test_a_value_that_cannot_be_saved_dies(self):
        # A file where the directory would be.
        self.box.write(self.etc, "")
        result = self.choice(PUSHGATEWAY="on")
        self.assertEqual(result.returncode, 1)
        self.assertIn("[monitoring-install][ERROR] Could not save the Pushgateway choice to %s\n" % self.env_file,
                      result.stderr)
        self.assertEqual(result.stdout, "")


class SetPushgatewayTest(CommonCase):
    """set_pushgateway on a tree with the repository's files: the scrape job,
    the nginx route and the Compose profile, all three or none. With the
    Pushgateway off, nothing of the stack listens on 127.0.0.1:9091, so
    neither a scrape job nor a route may name that port."""

    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.box.dir, "home")
        self.config = os.path.join(self.home, "prometheus", "prometheus.yml")
        self.location = os.path.join(self.home, "nginx", "conf.d", "pushgateway.location")
        self.box.write(os.path.join(self.home, "prometheus", "scrape-pushgateway.yml"), q.read(PUSHGATEWAY_SNIPPET))
        self.box.write(os.path.join(self.home, "nginx", "pushgateway.location"), q.read(PUSHGATEWAY_LOCATION))
        self.box.write(os.path.join(self.home, "nginx", "conf.d", "nginx.conf"), "server {}\n")
        self.use("prometheus.yml")

    def use(self, name):
        """The tree's prometheus.yml is a copy of the repository's file."""
        self.original = q.read(os.path.join(PROMETHEUS_DIR, name))
        self.box.write(self.config, self.original)

    def set(self, state, **env):
        """Returns (the result, COMPOSE_PROFILES as a child process sees it:
        None when it isn't exported)."""
        result = self.bash('MONITORING_HOME="$2"\nset_pushgateway "$3"\n'
                           'bash -c \'echo "profiles=${COMPOSE_PROFILES-not exported}"\'\n', self.home, state, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.split("\n")
        self.assertEqual(lines[-1], "")
        self.assertTrue(lines[-2].startswith("profiles="), result.stdout)
        result.stdout = "\n".join(lines[:-2] + [""])
        profiles = lines[-2][len("profiles="):]
        return result, None if profiles == "not exported" else profiles

    def test_on(self):
        for name in ("prometheus.yml", "prometheus-pcs.yml"):
            with self.subTest(config=name):
                self.use(name)
                result, profiles = self.set("on")
                self.assertEqual((result.stdout, result.stderr), ("[monitoring-install] Pushgateway: on\n", ""))
                self.assertEqual(profiles, "pushgateway")
                self.assertEqual(q.read(self.location), q.read(PUSHGATEWAY_LOCATION))
                self.assertEqual(stat.S_IMODE(os.stat(self.location).st_mode), 0o644)
                job = q.jobs(q.read(self.config))["pushgateway"]
                self.assertIn("      - targets: ['127.0.0.1:9091']\n", job)
                self.assertEqual(job.count("action: drop\n"), 2)
                self.assertEqual(q.read(self.config).count("- job_name: 'pushgateway'"), 1)

    def test_off(self):
        for name in ("prometheus.yml", "prometheus-pcs.yml"):
            with self.subTest(config=name):
                self.use(name)
                result, profiles = self.set("off")
                self.assertEqual((result.stdout, result.stderr), (
                    "[monitoring-install] Pushgateway: off (post-install.sh --pushgateway=on turns it on)\n", ""))
                # Exported and empty: a profile in the caller's environment
                # can't start the container.
                self.assertEqual(profiles, "")
                self.assertFalse(os.path.exists(self.location))
                self.assertEqual(q.read(self.config), self.original)
                self.assertNotIn("9091", q.without_comments(q.read(self.config)))

    def test_off_after_on_removes_all_three(self):
        _, profiles = self.set("on")
        self.assertEqual(profiles, "pushgateway")
        _, profiles = self.set("off", COMPOSE_PROFILES="pushgateway")
        self.assertEqual(profiles, "")
        self.assertFalse(os.path.exists(self.location))
        self.assertEqual(q.read(self.config), self.original)
        self.assertEqual(os.listdir(os.path.dirname(self.location)), ["nginx.conf"])

    def test_on_twice_keeps_one_job(self):
        self.set("on")
        once = q.read(self.config)
        self.set("on")
        self.assertEqual(q.read(self.config), once)

    def test_a_configuration_without_the_block_is_left_alone_with_a_warning(self):
        # A prometheus.yml that the operator maintains.
        own = "scrape_configs:\n  - job_name: 'mine'\n"
        block = "(the lines '  # BEGIN pushgateway' and '  # END pushgateway'): keeping its scrape jobs as they are."
        for state, advice in (("on", "To scrape the Pushgateway, add the job of %s to it"
                               % os.path.join(self.home, "prometheus", "scrape-pushgateway.yml")),
                              ("off", "The Pushgateway is off, so nothing of the stack listens on 127.0.0.1:9091: "
                                      "remove a job that scrapes that port")):
            with self.subTest(state=state):
                self.box.write(self.config, own)
                result, profiles = self.set(state)
                self.assertEqual(result.stderr, "[monitoring-install][WARN] %s has no pushgateway block %s %s\n"
                                 % (self.config, block, advice))
                self.assertEqual(q.read(self.config), own)
                # The route and the profile still follow the choice.
                self.assertEqual((profiles, os.path.exists(self.location)),
                                 ("pushgateway", True) if state == "on" else ("", False))


# Records its arguments in $STUB/docker.log, and exits with the status in
# $STUB/docker-rc (default 0).
DOCKER_RC = r'''#!/bin/bash
echo "docker $*" >> "${STUB}/docker.log"
exit "$(cat "${STUB}/docker-rc" 2>/dev/null || echo 0)"
'''


class RemovePushgatewayContainerTest(CommonCase):
    """remove_pushgateway_container: Compose leaves a container alone when
    its service's profile isn't active, so the installer removes it."""

    def setUp(self):
        super().setUp()
        self.box.stub("docker", DOCKER_RC)

    def remove(self):
        return self.bash('MONITORING_HOME="$2"\nremove_pushgateway_container\n', "/opt/tree")

    def test_the_container_of_the_installers_project_is_stopped_and_removed(self):
        result = self.remove()
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual(self.box.calls("docker"), [
            "docker compose -f /opt/tree/compose/head.yml -p monitoring-head rm --stop --force pushgateway"])

    def test_a_failure_only_warns(self):
        self.state("docker-rc", "1\n")
        result = self.remove()
        self.assertEqual((result.returncode, result.stdout), (0, ""))
        self.assertEqual(result.stderr, "[monitoring-install][WARN] Could not remove the Pushgateway's container: "
                                        "it may still run, without a route in nginx or a scrape job in Prometheus. "
                                        "See 'docker ps -a'\n")


class PushgatewayInstallOrderTest(unittest.TestCase):
    """Where install.sh calls the four functions."""

    def setUp(self):
        self.lines = [line.strip() for line in q.read(os.path.join(q.REPO, "installer", "install.sh")).split("\n")]

    def index(self, line):
        self.assertEqual(self.lines.count(line), 1, line)
        return self.lines.index(line)

    def test_the_choice_is_read_before_anything_changes(self):
        # An invalid value stops the install with prometheus.yml and the
        # stack as the last good run left them.
        choice = self.index('pushgateway="$(pushgateway_choice)"')
        changes = [i for i, line in enumerate(self.lines)
                   if line.startswith(("sed -i ", "cp ", "set_", "add_res_scrape_job ", "docker compose"))]
        self.assertLess(choice, min(i for i in changes if "prometheus" in self.lines[i] or "docker" in self.lines[i]))

    def test_the_files_are_set_before_the_stack_starts(self):
        set_files = self.index('set_pushgateway "${pushgateway}"')
        first_compose = next(i for i, line in enumerate(self.lines) if line.startswith("docker compose"))
        self.assertLess(set_files, first_compose)
        # After the platform's configuration is in place, and before the RES
        # job is appended to the end of the file.
        self.assertLess(self.index('cp "${MONITORING_HOME}/prometheus/prometheus-pcs.yml" \\'), set_files)
        self.assertLess(set_files, self.index('add_res_scrape_job "${MONITORING_HOME}/prometheus/prometheus.yml" \\'))

    def test_the_container_is_removed_last_and_only_when_off(self):
        remove = self.index("remove_pushgateway_container")
        self.assertEqual(self.lines[remove - 1:remove + 2],
                         ['if [[ "${pushgateway}" != on ]]; then', "remove_pushgateway_container", "fi"])
        # After nginx and Prometheus have loaded a configuration without
        # the route and the scrape job.
        self.assertLess(self.index("reload_nginx"), remove)
        self.assertLess(self.index("reload_prometheus_load_rules"), remove)

    def test_the_legacy_push_group_is_deleted_only_when_on(self):
        delete = self.index("delete_legacy_cost_push_group")
        self.assertEqual(self.lines[delete - 1:delete + 2],
                         ['if [[ "${pushgateway}" == on ]]; then', "delete_legacy_cost_push_group", "fi"])


# slurmctld's metrics endpoint. Records the URL in $STUB/curl.log. The first
# N calls get no response (exit 7), N being the number in
# $STUB/no-response. Then the HTTP status is $STUB/status and the body
# $STUB/body.
CURL_SLURMCTLD = r'''#!/bin/bash
out="" url="" wfmt=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        -o) out="$2"; shift 2 ;;
        -w) wfmt="$2"; shift 2 ;;
        --max-time) shift 2 ;;
        http*) url="$1"; shift ;;
        *) shift ;;
    esac
done
echo "${url}" >> "${STUB}/curl.log"
calls="$(wc -l < "${STUB}/curl.log")"
if [[ "${calls}" -le "$(cat "${STUB}/no-response" 2>/dev/null || echo 0)" ]]; then
    printf '%s' "${wfmt//%\{http_code\}/000}"
    exit 7
fi
cat "${STUB}/body" > "${out}"
printf '%s' "${wfmt//%\{http_code\}/$(cat "${STUB}/status")}"
'''
METRICS_URL = "http://127.0.0.1:6820/metrics/jobs"
NATIVE_BODY = "# HELP slurm_jobs Total number of jobs\n# TYPE slurm_jobs gauge\nslurm_jobs 3\nslurm_jobs_pending 1\n"
NO_RESPONSE = ("no HTTP response on 127.0.0.1:6820: Slurm older than 25.11, CommunicationParameters=disable_http, "
               "the http-parser library missing, or another SlurmctldPort")


class SlurmMetricsSourceTest(CommonCase):
    """detect_slurm_metrics_source, with stubs of curl and sleep."""

    def setUp(self):
        super().setUp()
        self.box.stub("curl", CURL_SLURMCTLD)
        self.box.record("sleep")

    def source(self, status=None, body="", no_response=0):
        """Returns (source, reason, requests, sleeps). status None: slurmctld
        never answers."""
        self.forget("curl.log", "sleep.log", "status", "body", "no-response")
        if status is None:
            no_response = 99
        else:
            self.state("status", "%d\n" % status)
            self.state("body", body)
        self.state("no-response", "%d\n" % no_response)
        result = self.bash('detect_slurm_metrics_source\necho "source=${SLURM_METRICS_SOURCE}"\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        m = re.match(r"^\[monitoring-install\] Slurm metrics source: (\w+) \((.*)\)\nsource=(\w+)\n$", result.stdout)
        self.assertIsNotNone(m, result.stdout)
        self.assertEqual(m.group(1), m.group(3))
        # The body goes to a temp file, which is removed.
        self.assertEqual(os.listdir(self.box.tmp), [])
        return m.group(1), m.group(2), self.box.calls("curl"), self.box.calls("sleep")

    def test_native(self):
        self.assertEqual(self.source(200, NATIVE_BODY),
                         ("native", "slurmctld serves them on 127.0.0.1:6820", [METRICS_URL], []))

    def test_the_series_must_be_there(self):
        reason = "HTTP 200 without the slurm_jobs series: MetricsType is not metrics/openmetrics"
        for label, body in (("an empty body", ""), ("another exporter", "# HELP up 1\nup 1\n"),
                            ("only the HELP line", "# HELP slurm_jobs Total number of jobs\n"),
                            ("only a longer name", "slurm_jobs_pending 1\n"),
                            ("not at the start of a line", " slurm_jobs 3\n")):
            with self.subTest(body=label):
                self.assertEqual(self.source(200, body), ("exporter", reason, [METRICS_URL], []))

    def test_an_http_error(self):
        self.assertEqual(self.source(401, "Unauthorized\n"), (
            "exporter", "HTTP 401: PrivateData is set, and slurmctld then refuses the metrics", [METRICS_URL], []))
        for status in (403, 404, 500, 503):
            with self.subTest(status=status):
                # The series in the body of an error doesn't count.
                self.assertEqual(self.source(status, NATIVE_BODY), (
                    "exporter", "HTTP %d from %s" % (status, METRICS_URL), [METRICS_URL], []))

    def test_no_response_is_tried_six_times(self):
        self.assertEqual(self.source(None), ("exporter", NO_RESPONSE, [METRICS_URL] * 6, ["sleep 5"] * 5))

    def test_a_response_on_a_later_attempt_ends_the_loop(self):
        self.assertEqual(self.source(200, NATIVE_BODY, no_response=2), (
            "native", "slurmctld serves them on 127.0.0.1:6820", [METRICS_URL] * 3, ["sleep 5"] * 2))
        self.assertEqual(self.source(200, NATIVE_BODY, no_response=5), (
            "native", "slurmctld serves them on 127.0.0.1:6820", [METRICS_URL] * 6, ["sleep 5"] * 5))
        self.assertEqual(self.source(401, "", no_response=1)[2:], ([METRICS_URL] * 2, ["sleep 5"]))


# compose ... up exits with the status in $STUB/compose-status (default 0).
# inspect -f '{{.State.Running}}' <name> prints true for the names in
# $STUB/running, and fails for any other, as for a container that doesn't
# exist. Records its arguments in $STUB/docker.log.
DOCKER_COMPOSE = r'''#!/bin/bash
echo "docker $*" >> "${STUB}/docker.log"
case "$1" in
    compose) exit "$(cat "${STUB}/compose-status" 2>/dev/null || echo 0)" ;;
    inspect)
        [[ "$2 $3" == "-f {{.State.Running}}" ]] || exit 1
        grep -qxF -- "$4" "${STUB}/running" 2>/dev/null || { echo "Error: No such object: $4" >&2; exit 1; }
        echo true ;;
    *) exit 1 ;;
esac
'''
COMPUTE_YML = os.path.join(q.REPO, "compose", "compute.yml")
COMPUTE_GPU_YML = os.path.join(q.REPO, "compose", "compute.gpu.yml")
# How stack_images lists the images of a project's containers.
PS = "docker ps -a --no-trunc --filter label=com.docker.compose.project=%s --format {{.Image}}"
PS_COMPUTE = PS % "monitoring-compute"


class ComposeUpComputeTest(CommonCase):
    """compose_up_compute on the repo's compose files, with a stub docker."""

    def setUp(self):
        super().setUp()
        self.box.stub("docker", DOCKER_COMPOSE)
        self.component_file = os.path.join(self.box.dir, "component")

    def up(self, compose_file, status=0, running=(), **env):
        """Returns (exit status, components, docker calls). components is
        None when there is no component file."""
        self.forget("docker.log")
        self.state("compose-status", "%d\n" % status)
        self.state("running", "".join(name + "\n" for name in running))
        if env.pop("component_file", True):
            env["MONITORING_COMPONENT_FILE"] = self.component_file
        result = self.bash('status=0\ncompose_up_compute "$2" || status=$?\necho "status=${status}"\n', compose_file,
                           env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        m = re.search(r"^status=(\d+)$", result.stdout, re.M)
        self.assertIsNotNone(m, result.stdout)
        components = q.read(self.component_file).split("\n")[:-1] if os.path.exists(self.component_file) else None
        return int(m.group(1)), components, self.box.calls("docker")

    def test_success(self):
        # The containers' images are listed first (stack_images). This node
        # has none, so nothing is removed afterwards.
        for compose_file in (COMPUTE_YML, COMPUTE_GPU_YML):
            with self.subTest(file=os.path.basename(compose_file)):
                self.assertEqual(self.up(compose_file), (0, ["exporters"], [
                    PS_COMPUTE, "docker compose -f %s -p monitoring-compute up -d" % compose_file]))

    def test_offline_never_pulls(self):
        # And lists no image: in offline mode nothing is replaced.
        self.assertEqual(self.up(COMPUTE_YML, MONITORING_OFFLINE="1"), (0, ["exporters"], [
            "docker compose -f %s -p monitoring-compute up -d --pull never" % COMPUTE_YML]))
        for value in ("0", ""):
            with self.subTest(MONITORING_OFFLINE=value):
                self.assertEqual(self.up(COMPUTE_YML, MONITORING_OFFLINE=value)[2], [
                    PS_COMPUTE, "docker compose -f %s -p monitoring-compute up -d" % COMPUTE_YML])

    def test_a_failure_names_the_containers_that_do_not_run(self):
        up = [PS_COMPUTE, "docker compose -f %s -p monitoring-compute up -d" % COMPUTE_GPU_YML]
        inspects = ["docker inspect -f {{.State.Running}} node-exporter",
                    "docker inspect -f {{.State.Running}} nvidia-dcgm"]
        # dcgm-exporter can fail at start while node_exporter runs.
        self.assertEqual(self.up(COMPUTE_GPU_YML, 1, ["node-exporter"]), (1, ["dcgm-exporter"], up + inspects))
        self.assertEqual(self.up(COMPUTE_GPU_YML, 1, ["nvidia-dcgm"]), (1, ["node-exporter"], up + inspects))
        self.assertEqual(self.up(COMPUTE_GPU_YML, 1, []), (1, ["node-exporter", "dcgm-exporter"], up + inspects))
        self.assertEqual(self.up(COMPUTE_YML, 1, [])[:2], (1, ["node-exporter"]))

    def test_a_failure_with_every_container_running_stays_exporters(self):
        self.assertEqual(self.up(COMPUTE_GPU_YML, 1, ["node-exporter", "nvidia-dcgm"])[:2], (1, ["exporters"]))

    def test_the_exit_status_is_composes(self):
        for status in (1, 17, 125):
            with self.subTest(status=status):
                self.assertEqual(self.up(COMPUTE_YML, status, [])[0], status)

    def test_nothing_is_written_without_a_component_file(self):
        # A re-run of install.sh by hand: post-install.sh doesn't set it.
        for label, env in (("not set", {}), ("empty", {"MONITORING_COMPONENT_FILE": ""})):
            with self.subTest(MONITORING_COMPONENT_FILE=label):
                self.assertEqual(self.up(COMPUTE_GPU_YML, 1, [], component_file=False, **env)[:2], (1, None))
                self.assertEqual(self.up(COMPUTE_GPU_YML, 0, [], component_file=False, **env)[:2], (0, None))

    def test_installing_component(self):
        result = self.bash('installing_component container-runtime\ncat "${MONITORING_COMPONENT_FILE}"\n'
                           'installing_component node-exporter dcgm-exporter\ncat "${MONITORING_COMPONENT_FILE}"\n',
                           env={"MONITORING_COMPONENT_FILE": self.component_file})
        self.assertEqual((result.returncode, result.stdout), (0, "container-runtime\nnode-exporter\ndcgm-exporter\n"))


# A Docker with images and containers:
#   ps -a ...                 prints $STUB/old-images, the images of the
#                             project's containers; fails without that file.
#                             As the Docker CLI does, it leaves the digest
#                             out of every reference unless it gets
#                             --no-trunc
#   compose ... up ...        exits with the status in $STUB/compose-status
#   compose ... config --images
#                             prints $STUB/new-images; fails without it
#   image rm <reference>      refuses a reference listed in $STUB/in-use, as
#                             Docker does while a container uses the image;
#                             fails with "No such image" for one listed in
#                             $STUB/missing; removes any other
# Records its arguments in $STUB/docker.log. Anything else fails.
DOCKER_IMAGES = r'''#!/bin/bash
echo "docker $*" >> "${STUB}/docker.log"
case "$1" in
    ps) [[ -e "${STUB}/old-images" ]] || exit 1
        if [[ " $* " == *" --no-trunc "* ]]; then
            cat "${STUB}/old-images"
        else
            sed -E 's/@sha256:[0-9a-f]{64}$//' "${STUB}/old-images"
        fi ;;
    compose)
        if [[ " $* " == *" config --images "* ]]; then
            [[ -e "${STUB}/new-images" ]] || exit 1
            cat "${STUB}/new-images"
        elif [[ " $* " == *" up "* ]]; then
            exit "$(cat "${STUB}/compose-status" 2>/dev/null || echo 0)"
        else
            exit 1
        fi ;;
    image)
        [[ "$2" == rm && $# -eq 3 ]] || exit 1
        if grep -qxF -- "$3" "${STUB}/in-use" 2>/dev/null; then
            echo "Error response from daemon: conflict: unable to remove repository reference \"$3\" (must force) - container 0123456789ab is using its referenced image fedcba987654" >&2
            exit 1
        fi
        if grep -qxF -- "$3" "${STUB}/missing" 2>/dev/null; then
            echo "Error response from daemon: No such image: $3" >&2
            exit 1
        fi
        echo "Untagged: $3" ;;
    *) exit 1 ;;
esac
'''
DIGEST_A, DIGEST_B, DIGEST_C = ("sha256:" + c * 64 for c in "abc")
# What a head node ran before an upgrade.
OLD_IMAGES = ["prom/prometheus:v3.16.0",                                    # replaced; pulled by tag
              "nginx:1.30.8-alpine@%s" % DIGEST_A,                          # replaced; pulled by tag and digest
              "quay.io/prometheus/node-exporter:v1.13.1",                   # the same version, now with a digest
              "prom/cloudwatch-exporter:v0.19.0@%s" % DIGEST_C]             # unchanged
# What the new compose file names.
NEW_IMAGES = ["prom/prometheus:v3.17.0@%s" % DIGEST_B, "nginx:1.30.9-alpine@%s" % DIGEST_B,
              "quay.io/prometheus/node-exporter:v1.13.1@%s" % DIGEST_A,
              "prom/cloudwatch-exporter:v0.19.0@%s" % DIGEST_C]
IMAGE_REMOVED = "[monitoring-install] Removed image %s, which this release no longer runs\n"
IMAGE_KEPT = "[monitoring-install] Kept image %s: in use or already removed\n"


class ReplacedImagesTest(CommonCase):
    """stack_images and remove_replaced_images: an upgrade that brings a new
    image version left the old image on the disk, and nothing removed it."""

    def setUp(self):
        super().setUp()
        self.box.stub("docker", DOCKER_IMAGES)
        self.compose_file = "/opt/tree/compose/head.yml"
        self.config = "docker compose -f %s -p monitoring-head config --images" % self.compose_file

    def lines(self, name, values):
        self.state(name, "".join(value + "\n" for value in values))

    def remove(self, old):
        self.forget("docker.log")
        result = self.bash('remove_replaced_images "$2" monitoring-head "$3"\n', self.compose_file,
                           "\n".join(old))
        self.assertEqual(result.returncode, 0, result.stderr)
        return result, self.box.calls("docker")

    def test_stack_images(self):
        # The references in full: `docker ps` prints a:1 for a container
        # created with a:1@sha256:..., unless it gets --no-trunc.
        self.lines("old-images", ["b:2", "a:1@" + DIGEST_A, "b:2", "c:3", "d@" + DIGEST_B])
        result = self.bash('stack_images monitoring-head\n')
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (0, "a:1@%s\nb:2\nc:3\nd@%s\n" % (DIGEST_A, DIGEST_B), ""))
        self.assertEqual(self.box.calls("docker"), [PS % "monitoring-head"])

    def test_a_run_that_changes_no_image_removes_nothing(self):
        # Both functions, as install.sh calls them, on a node that already
        # runs this release's images. Without the full references, every
        # image would look replaced: at each run the installer would ask
        # Docker to remove the images that it runs, and log each refusal.
        self.lines("old-images", NEW_IMAGES)
        self.lines("new-images", NEW_IMAGES)
        result = self.bash('old="$(stack_images monitoring-head)"\n'
                           'remove_replaced_images "$2" monitoring-head "${old}"\n', self.compose_file)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual(self.box.calls("docker"), [PS % "monitoring-head", self.config])

    def test_stack_images_without_containers_or_without_docker(self):
        for label, old in (("no container", []), ("docker ps fails", None)):
            with self.subTest(docker=label):
                self.forget("old-images")
                if old is not None:
                    self.lines("old-images", old)
                result = self.bash('stack_images monitoring-head\necho "status=$?"\n')
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "status=0\n", ""))

    def test_the_replaced_images_are_removed(self):
        self.lines("new-images", NEW_IMAGES)
        # node_exporter's new container uses the image that the old tag
        # names; no image has nginx's old tag on its own.
        self.lines("in-use", ["quay.io/prometheus/node-exporter:v1.13.1"])
        self.lines("missing", ["nginx:1.30.8-alpine"])
        result, calls = self.remove(OLD_IMAGES)
        self.assertEqual(calls, [self.config,
                                 "docker image rm prom/prometheus:v3.16.0",
                                 "docker image rm nginx:1.30.8-alpine@%s" % DIGEST_A,
                                 "docker image rm nginx:1.30.8-alpine",
                                 "docker image rm quay.io/prometheus/node-exporter:v1.13.1"])
        self.assertEqual(result.stdout, IMAGE_REMOVED % "prom/prometheus:v3.16.0"
                         + IMAGE_REMOVED % ("nginx:1.30.8-alpine@%s" % DIGEST_A)
                         + IMAGE_KEPT % "quay.io/prometheus/node-exporter:v1.13.1")
        self.assertEqual(result.stderr, "")

    def test_an_image_first_pulled_by_tag_loses_its_tag_too(self):
        # Up to v3.4.4 the images were pulled by tag: such an image has the
        # tag as a second reference, and stays until that is removed.
        self.lines("new-images", ["nginx:1.30.9-alpine@" + DIGEST_B])
        result, calls = self.remove(["nginx:1.30.8-alpine@" + DIGEST_A])
        self.assertEqual(calls, [self.config, "docker image rm nginx:1.30.8-alpine@" + DIGEST_A,
                                 "docker image rm nginx:1.30.8-alpine"])
        self.assertEqual(result.stdout, IMAGE_REMOVED % ("nginx:1.30.8-alpine@" + DIGEST_A)
                         + IMAGE_REMOVED % "nginx:1.30.8-alpine")

    def test_nothing_is_forced_or_pruned(self):
        self.lines("new-images", NEW_IMAGES)
        self.lines("in-use", OLD_IMAGES + ["nginx:1.30.8-alpine"])
        result, calls = self.remove(OLD_IMAGES)
        removals = [call for call in calls if call.startswith("docker image ")]
        self.assertEqual(len(removals), 4)
        for call in removals:
            self.assertNotRegex(call, r" (-f|--force)( |$)")
        self.assertEqual([call for call in calls if re.search(r"\b(prune|rmi)\b", call)], [])
        # Docker's refusals are logged, and nothing fails.
        self.assertEqual(result.stdout, IMAGE_KEPT % "prom/prometheus:v3.16.0"
                         + IMAGE_KEPT % ("nginx:1.30.8-alpine@%s" % DIGEST_A) + IMAGE_KEPT % "nginx:1.30.8-alpine"
                         + IMAGE_KEPT % "quay.io/prometheus/node-exporter:v1.13.1")

    def test_the_images_that_the_compose_file_still_names_are_not_touched(self):
        self.lines("new-images", NEW_IMAGES)
        result, calls = self.remove(NEW_IMAGES)
        self.assertEqual((calls, result.stdout, result.stderr), ([self.config], "", ""))

    def test_a_first_install_asks_docker_nothing(self):
        result, calls = self.remove([])
        self.assertEqual((calls, result.stdout, result.stderr), ([], "", ""))

    def test_nothing_is_removed_when_the_new_images_cannot_be_listed(self):
        # An empty list would make every old image a replaced one.
        for label, new in (("compose config fails", None), ("an empty list", [])):
            with self.subTest(compose=label):
                self.forget("new-images")
                if new is not None:
                    self.lines("new-images", new)
                result, calls = self.remove(OLD_IMAGES)
                self.assertEqual(calls, [self.config])
                self.assertEqual(result.stdout, "")
                self.assertEqual(result.stderr, "[monitoring-install][WARN] Could not list the images of %s: no "
                                                "replaced image is removed\n" % self.compose_file)

    def up_compute(self, **env):
        self.forget("docker.log")
        result = self.bash('compose_up_compute "$2" || echo "status=$?"\n', COMPUTE_YML, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout, self.box.calls("docker")

    def test_a_compute_node_removes_what_its_up_replaced(self):
        up = "docker compose -f %s -p monitoring-compute up -d" % COMPUTE_YML
        config = "docker compose -f %s -p monitoring-compute config --images" % COMPUTE_YML
        self.lines("old-images", ["quay.io/prometheus/node-exporter:v1.12.0"])
        self.lines("new-images", ["quay.io/prometheus/node-exporter:v1.13.1@" + DIGEST_A])
        stdout, calls = self.up_compute()
        self.assertEqual(calls, [PS_COMPUTE, up, config, "docker image rm quay.io/prometheus/node-exporter:v1.12.0"])
        self.assertEqual(stdout, IMAGE_REMOVED % "quay.io/prometheus/node-exporter:v1.12.0")
        # Not after an up that failed.
        self.state("compose-status", "1\n")
        stdout, calls = self.up_compute()
        self.assertEqual(calls[:2], [PS_COMPUTE, up])
        self.assertEqual([call for call in calls if "config --images" in call or "image rm" in call], [])
        self.assertEqual(stdout, "status=1\n")

    def test_offline_mode_lists_and_removes_nothing(self):
        self.lines("old-images", ["quay.io/prometheus/node-exporter:v1.12.0"])
        self.lines("new-images", ["quay.io/prometheus/node-exporter:v1.13.1@" + DIGEST_A])
        stdout, calls = self.up_compute(MONITORING_OFFLINE="1")
        self.assertEqual(calls, ["docker compose -f %s -p monitoring-compute up -d --pull never" % COMPUTE_YML])
        self.assertEqual(stdout, "")

    def test_install_sh_lists_before_the_first_up_and_removes_last(self):
        lines = [line.strip() for line in q.read(os.path.join(q.REPO, "installer", "install.sh")).split("\n")]
        listed = lines.index('old_images="$(stack_images monitoring-head)"')
        removed = lines.index('remove_replaced_images "${MONITORING_HOME}/compose/head.yml" monitoring-head '
                              '"${old_images}"')
        composes = [i for i, line in enumerate(lines) if line.startswith("docker compose")]
        self.assertLess(listed, composes[0])
        # After the Pushgateway's container is gone, so that its image goes too.
        self.assertLess(lines.index("remove_pushgateway_container"), removed)
        self.assertEqual(lines[removed + 1], ";;")


# crontab -l prints $STUB/crontab, or fails when root has none. crontab -
# replaces it with stdin, and crontab -r removes it. Records its arguments.
CRONTAB = r'''#!/bin/bash
echo "crontab $*" >> "${STUB}/crontab.log"
case "$1" in
    -l) [[ -e "${STUB}/crontab" ]] || { echo "no crontab for root" >&2; exit 1; }
        cat "${STUB}/crontab" ;;
    -)  cat > "${STUB}/crontab.new" && mv -f "${STUB}/crontab.new" "${STUB}/crontab" ;;
    -r) rm -f "${STUB}/crontab" ;;
    *)  exit 1 ;;
esac
'''
COST_LINE = "* * * * * /usr/local/bin/cost-metrics.sh\n"
REMOVED = "[monitoring-install] Removed the legacy cost-metrics cron entry\n"


class LegacyCostCollectorTest(CommonCase):
    """remove_legacy_cost_collector, with a stub crontab and the old files
    under a temp root."""

    def setUp(self):
        super().setUp()
        self.box.relocate(["installer/common.sh"], ["/usr/local/bin", "/var/lib/prometheus"])
        self.box.stub("crontab", CRONTAB)
        self.home = os.path.join(self.box.dir, "home")
        self.old = (self.box.path("/usr/local/bin/cost-metrics.sh"),
                    os.path.join(self.home, "custom-metrics", "cost-metrics.sh"),
                    os.path.join(self.box.path("/var/lib/prometheus/cost-cache"), "prices.json"))
        self.kept = (self.box.path("/usr/local/bin/efa-metrics.sh"),
                     os.path.join(self.home, "custom-metrics", "efa-metrics.sh"),
                     os.path.join(self.box.path("/var/lib/prometheus/node-exporter"), "efa.prom"))
        for path in self.old + self.kept:
            self.box.write(path, "x\n")

    def remove(self, crontab, options=()):
        """Returns the result, the crontab left (None: none) and the
        crontab calls."""
        self.forget("crontab", "crontab.log")
        if crontab is not None:
            self.state("crontab", crontab)
        result = self.bash('MONITORING_HOME="$2"\nremove_legacy_cost_collector\n', self.home, tree=self.box.tree,
                           options=list(options))
        self.assertEqual(result.returncode, 0, result.stderr)
        path = os.path.join(self.box.state, "crontab")
        return result, q.read(path) if os.path.exists(path) else None, self.box.calls("crontab")

    def test_the_old_script_and_its_cache_are_removed(self):
        result, _, _ = self.remove(None)
        self.assertEqual(result.stdout, "")
        self.assertEqual([path for path in self.old if os.path.exists(path)], [])
        self.assertFalse(os.path.exists(self.box.path("/var/lib/prometheus/cost-cache")))
        self.assertEqual([path for path in self.kept if not os.path.exists(path)], [])

    def test_no_crontab(self):
        result, crontab, calls = self.remove(None)
        self.assertEqual((result.stdout, crontab, calls), ("", None, ["crontab -l"]))

    def test_a_crontab_without_the_entry_is_not_written(self):
        text = 'MAILTO=""\n0 3 * * * /usr/local/bin/backup.sh\n'
        result, crontab, calls = self.remove(text)
        self.assertEqual((result.stdout, crontab, calls), ("", text, ["crontab -l"]))

    def test_only_the_entry(self):
        for label, text in (("the entry", COST_LINE), ("MAILTO and the entry", 'MAILTO=""\n' + COST_LINE),
                            ("with empty lines", '\nMAILTO=""  \n\n' + COST_LINE + "  \n"),
                            ("two entries", COST_LINE + "*/5 * * * * bash /opt/x/custom-metrics/cost-metrics.sh\n")):
            with self.subTest(crontab=label):
                result, crontab, calls = self.remove(text)
                self.assertEqual((result.stdout, crontab, calls), (REMOVED, None, ["crontab -l", "crontab -r"]))

    def test_other_lines_stay_in_order(self):
        # Among them, lines that look like the entry and aren't it.
        text = ('MAILTO=""\n'
                "# backups\n"
                "0 3 * * * /usr/local/bin/backup.sh --target 's3://bucket/a b'\n"
                "*/5 * * * * /usr/local/bin/push-metrics.sh\n"
                + COST_LINE +
                "0 1 * * * /usr/local/bin/cost-report.sh\n"
                "\n"
                "*/10 * * * * echo \"50% done\" | logger\n")
        result, crontab, calls = self.remove(text)
        self.assertEqual(result.stdout, REMOVED)
        self.assertEqual(crontab, text.replace(COST_LINE, ""))
        self.assertEqual(calls, ["crontab -l", "crontab -"])

    def test_a_second_run_changes_nothing(self):
        result, crontab, calls = self.remove("0 3 * * * /usr/local/bin/backup.sh\n" + COST_LINE)
        self.assertEqual((result.stdout, crontab, calls),
                         (REMOVED, "0 3 * * * /usr/local/bin/backup.sh\n", ["crontab -l", "crontab -"]))
        result, crontab, calls = self.remove(crontab)
        self.assertEqual((result.stdout, crontab, calls), ("", "0 3 * * * /usr/local/bin/backup.sh\n", ["crontab -l"]))

    def test_the_crontab_is_not_in_the_trace(self):
        # post-install.sh runs the installer under bash -x, and root's
        # crontab can hold an operator's secrets.
        text = "0 3 * * * /usr/local/bin/backup.sh --password canary-in-the-crontab\n" + COST_LINE
        result, crontab, _ = self.remove(text, options=["-x"])
        self.assertEqual(crontab, text.replace(COST_LINE, ""))
        self.assertNotIn("canary-in-the-crontab", result.stderr)
        self.assertNotIn("canary-in-the-crontab", result.stdout)
        # Tracing is on before and after.
        self.assertIn("+ command -v crontab\n", result.stderr)
        self.assertIn("+ rm -rf %s\n" % self.box.path("/var/lib/prometheus/cost-cache"), result.stderr)


# ss prints $STUB/listeners, or fails without that file. Records its
# arguments.
SS = r'''#!/bin/bash
echo "ss $*" >> "${STUB}/ss.log"
[[ -e "${STUB}/listeners" ]] || exit 1
cat "${STUB}/listeners"
'''
# cockpit.socket: show prints $STUB/cockpit-listen; is-active and is-enabled
# succeed when $STUB/cockpit-active and $STUB/cockpit-enabled exist. Records
# its arguments.
SYSTEMCTL = r'''#!/bin/bash
echo "systemctl $*" >> "${STUB}/systemctl.log"
case "$1" in
    show) cat "${STUB}/cockpit-listen" 2>/dev/null ;;
    is-active) [[ -e "${STUB}/cockpit-active" ]] || exit 3 ;;
    is-enabled) [[ -e "${STUB}/cockpit-enabled" ]] || exit 1 ;;
esac
exit 0
'''
APACHE_LINE = "[monitoring-install] apache2 holds port 80 or 443, which the monitoring nginx needs: stopping and " \
              "disabling apache2\n"
COCKPIT_LINE = "[monitoring-install] cockpit.socket listens on port 9090, which Prometheus needs: stopping and " \
               "disabling cockpit.socket\n"


def listener(port, process):
    """A line of `ss -Hltnp`."""
    return 'LISTEN 0      511                *:%d               *:*    users:(("%s",pid=1234,fd=4))\n' % (
        port, process)


class ReleasePortsTest(CommonCase):
    """The two functions that free the ports of nginx and Prometheus, with
    stubs of ss and systemctl."""

    def setUp(self):
        super().setUp()
        self.box.stub("ss", SS)
        self.box.stub("systemctl", SYSTEMCTL)

    def release(self, function):
        self.forget("ss.log", "systemctl.log")
        result = self.bash(function + "\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return result.stdout, self.box.calls("systemctl")

    def apache2(self, listeners):
        self.forget("listeners")
        if listeners is not None:
            self.state("listeners", listeners)
        return self.release("release_web_ports_from_apache2")

    def test_apache2_on_a_web_port_is_disabled(self):
        # The official ParallelCluster Ubuntu 24.04 AMIs run apache2 on 80.
        for label, listeners in (("port 80", listener(80, "apache2")), ("port 443", listener(443, "apache2")),
                                 ("both", listener(80, "apache2") + listener(443, "apache2")),
                                 ("apache2 and another", listener(80, "apache2") + listener(443, "haproxy"))):
            with self.subTest(listeners=label):
                self.assertEqual(self.apache2(listeners), (APACHE_LINE, ["systemctl disable --now apache2"]))
        self.assertEqual(self.box.calls("ss"), ["ss -Hltnp ( sport = :80 or sport = :443 )"])

    def test_another_listener_or_none_is_left_alone(self):
        for label, listeners in (("none", ""), ("nginx", listener(80, "nginx") + listener(443, "nginx")),
                                 ("a longer name", listener(80, "apache2-proxy")), ("ss fails", None)):
            with self.subTest(listeners=label):
                self.assertEqual(self.apache2(listeners), ("", []))

    def cockpit(self, listen, active=False, enabled=False):
        self.forget("cockpit-listen", "cockpit-active", "cockpit-enabled")
        if listen is not None:
            self.state("cockpit-listen", listen)
        if active:
            self.state("cockpit-active", "")
        if enabled:
            self.state("cockpit-enabled", "")
        stdout, calls = self.release("release_prometheus_port_from_cockpit")
        return stdout, [call for call in calls if call.split()[1] not in ("show", "is-active", "is-enabled")]

    def test_cockpit_on_port_9090_is_disabled(self):
        # Rocky Linux EC2 images enable cockpit.socket.
        disabled = (COCKPIT_LINE, ["systemctl disable --now cockpit.socket"])
        for listen in ("[::]:9090 (Stream)\n", "9090 (Stream)\n", "0.0.0.0:9090 (Stream)\n",
                       "[::]:443 (Stream)\n[::]:9090 (Stream)\n"):
            for active, enabled in ((True, True), (True, False), (False, True)):
                with self.subTest(listen=listen, active=active, enabled=enabled):
                    self.assertEqual(self.cockpit(listen, active, enabled), disabled)

    def test_cockpit_elsewhere_or_off_is_left_alone(self):
        for label, listen, active, enabled in (("another port", "[::]:9091 (Stream)\n", True, True),
                                               ("a longer port", "[::]:19090 (Stream)\n", True, True),
                                               ("port 90900", "[::]:90900 (Stream)\n", True, True),
                                               ("neither active nor enabled", "[::]:9090 (Stream)\n", False, False),
                                               ("no such unit", "", True, True), ("no answer", None, True, True)):
            with self.subTest(cockpit=label):
                self.assertEqual(self.cockpit(listen, active, enabled), ("", []))

    def test_the_unit_is_asked_about(self):
        self.state("cockpit-listen", "[::]:9090 (Stream)\n")
        self.release("release_prometheus_port_from_cockpit")
        self.assertEqual(self.box.calls("systemctl")[0], "systemctl show -p Listen --value cockpit.socket")


# A download: writes $STUB/download to the -o file. Records the URL.
CURL_DOWNLOAD = r'''#!/bin/bash
out="" url=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        -o) out="$2"; shift 2 ;;
        http*) url="$1"; shift ;;
        *) shift ;;
    esac
done
echo "${url}" >> "${STUB}/curl.log"
cat "${STUB}/download" > "${out}"
'''


class SlurmExporterChecksumTest(CommonCase):
    """install_slurm_exporter with a download that isn't the pinned one: the
    only integrity check on a file that the installer downloads and root
    then runs."""

    def setUp(self):
        super().setUp()
        self.box.relocate(["installer/common.sh"], ["/usr/bin", "/etc/systemd/system"])
        self.box.stub("curl", CURL_DOWNLOAD)
        self.box.stub("uname", "#!/bin/bash\necho x86_64\n")
        self.box.record("systemctl")
        for d in ("/usr/bin", "/etc/systemd/system"):
            os.makedirs(self.box.path(d))

    def tarball(self, content):
        """A tarball in the form of the release's, with another binary."""
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w:gz") as tar:
            info = tarfile.TarInfo("prometheus-slurm-exporter")
            info.size = len(content)
            info.mode = 0o755
            tar.addfile(info, io.BytesIO(content))
        return data.getvalue()

    def install(self, download):
        with open(os.path.join(self.box.state, "download"), "wb") as f:
            f.write(download)
        return self.bash('MONITORING_HOME="$1"\ninstall_slurm_exporter\n', tree=self.box.tree)

    def test_another_file_is_refused(self):
        for label, download in (("another binary", self.tarball(b"#!/bin/sh\necho not the exporter\n")),
                                ("an empty file", b""), ("an error page", b"<html>404</html>\n")):
            with self.subTest(download=label):
                self.forget("curl.log")
                result = self.install(download)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr, "[monitoring-install][ERROR] prometheus-slurm-exporter_linux_amd64"
                                                ".tar.gz: SHA-256 mismatch with the published checksum, refusing "
                                                "to install\n")
                self.assertEqual(result.stdout, "[monitoring-install] Downloading prometheus-slurm-exporter %s "
                                                "(amd64)\n" % pinned("SLURM_EXPORTER_VERSION"))
                self.assertEqual(self.box.calls("curl"), [
                    "https://github.com/%s/releases/download/v%s/prometheus-slurm-exporter_linux_amd64.tar.gz"
                    % (pinned("SLURM_EXPORTER_REPO"), pinned("SLURM_EXPORTER_VERSION"))])
                # Nothing is installed or started, and the download is gone.
                self.assertEqual(os.listdir(self.box.path("/usr/bin")), [])
                self.assertEqual(os.listdir(self.box.path("/etc/systemd/system")), [])
                self.assertEqual(self.box.calls("systemctl"), [])
                self.assertEqual(os.listdir(self.box.tmp), [])

    def test_a_download_that_keeps_failing_dies_with_the_address_and_the_error(self):
        url = ("https://github.com/%s/releases/download/v%s/prometheus-slurm-exporter_linux_amd64.tar.gz"
               % (pinned("SLURM_EXPORTER_REPO"), pinned("SLURM_EXPORTER_VERSION")))
        self.box.stub("curl", CURL_SERVER)
        self.box.record("sleep")
        self.state("failing", "9 7 000\n")
        result = self.bash('MONITORING_HOME="$1"\ninstall_slurm_exporter\n', tree=self.box.tree)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.split("\n")[-3:], [
            "ERROR: could not download %s after 4 attempts: %s" % (url, NO_ANSWER % 7),
            "[monitoring-install][ERROR] Could not download the Slurm exporter from %s: %s" % (url, NO_ANSWER % 7),
            ""])
        self.assertEqual(self.box.calls("curl"), [url + " rc=7"] * 4)
        # Nothing is installed or started, and the temp directory is gone.
        self.assertEqual(os.listdir(self.box.path("/usr/bin")), [])
        self.assertEqual(self.box.calls("systemctl"), [])
        self.assertEqual(os.listdir(self.box.tmp), [])

    def test_the_pinned_checksums_are_sha256(self):
        for arch in ("AMD64", "ARM64"):
            self.assertRegex(pinned("SLURM_EXPORTER_SHA256_" + arch), r"^[0-9a-f]{64}$")
        self.assertNotEqual(pinned("SLURM_EXPORTER_SHA256_AMD64"), pinned("SLURM_EXPORTER_SHA256_ARM64"))


# A server, for download. Records "<url> rc=<exit status>" in $STUB/curl.log
# and its arguments in $STUB/curl-args.log. The first N requests fail, when
# $STUB/failing holds "<N> <exit status> <HTTP status>": with that exit
# status, curl's message on stderr and, with $STUB/partial, a part of the
# body in the -o file, as when a transfer breaks off. Then the -o file gets
# $STUB/download. -w prints its format with %{http_code} expanded.
CURL_SERVER = r'''#!/bin/bash
echo "curl $*" >> "${STUB}/curl-args.log"
out="" url="" wfmt=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        -o) out="$2"; shift 2 ;;
        -w) wfmt="$2"; shift 2 ;;
        --max-time|--connect-timeout) shift 2 ;;
        http*) url="$1"; shift ;;
        *) shift ;;
    esac
done
finish() { # finish <exit status> <HTTP status>
    printf '%s' "${wfmt//%\{http_code\}/$2}"
    echo "${url} rc=$1" >> "${STUB}/curl.log"
    exit "$1"
}
n=0 status=7 code=000
if [[ -e "${STUB}/failing" ]]; then read -r n status code < "${STUB}/failing"; fi
if [[ "$(grep -c . "${STUB}/curl.log" 2>/dev/null)" -lt "${n}" ]]; then
    if [[ "${status}" == 22 ]]; then
        echo "curl: (22) The requested URL returned error: ${code}" >&2
    else
        echo "curl: (${status}) no answer from the server (stub)" >&2
    fi
    if [[ -e "${STUB}/partial" ]]; then printf 'half of the fi' > "${out}"; fi
    finish "${status}" "${code}"
fi
cat "${STUB}/download" > "${out}"
finish 0 200
'''
NO_ANSWER = "curl: (%d) no answer from the server (stub)"
HTTP_ERROR = "curl: (22) The requested URL returned error: %d"
# The files that hold a copy of download: post-install.sh and the AMI build
# component run before the tree, and with it installer/common.sh, exists.
DOWNLOAD_COPIES = ("installer/common.sh", "post-install.sh", "parallelcluster-setup/build-custom-ami-component.sh")


def retry_line(url, error, attempt, wait):
    """What download prints before it waits and tries again."""
    return "WARN: could not download %s (%s): attempt %d of 4 in %d s\n" % (url, error, attempt, wait)


class DownloadFileTest(CommonCase):
    """download <url> <file>, with stubs of curl and sleep."""

    URL = "https://example.com/files/tool.tar.gz"

    def setUp(self):
        super().setUp()
        self.box.stub("curl", CURL_SERVER)
        self.box.record("sleep")
        self.state("download", "the file\n")
        self.folder = os.path.join(self.box.dir, "downloads")
        os.mkdir(self.folder)
        self.file = os.path.join(self.folder, "tool.tar.gz")

    def download(self, failures=0, status=7, code="000"):
        """The first requests fail with curl's exit status and, for 22, the
        HTTP status. Returns (exit status, DOWNLOAD_ERROR, stderr)."""
        self.forget("curl.log", "curl-args.log", "sleep.log", "failing")
        if failures:
            self.state("failing", "%d %d %s\n" % (failures, status, code))
        result = self.bash('status=0\ndownload "$2" "$3" || status=$?\n'
                           'echo "status=${status} error=${DOWNLOAD_ERROR:-}"\n', self.URL, self.file)
        self.assertEqual(result.returncode, 0, result.stderr)
        m = re.match(r"^status=(\d+) error=(.*)\n$", result.stdout)
        self.assertIsNotNone(m, result.stdout)
        return int(m.group(1)), m.group(2), result.stderr

    def requests(self):
        return self.box.calls("curl")

    def test_the_file_is_downloaded(self):
        self.assertEqual(self.download(), (0, "", ""))
        self.assertEqual(q.read(self.file), "the file\n")
        # No partial file is left next to it.
        self.assertEqual(os.listdir(self.folder), ["tool.tar.gz"])
        self.assertEqual(self.requests(), [self.URL + " rc=0"])
        self.assertEqual(self.box.calls("sleep"), [])

    def test_each_attempt_has_a_time_limit(self):
        # 15 s to connect and 300 s in all: a server that accepts the
        # connection and then says nothing must not hold the install.
        self.download()
        self.assertEqual(self.box.calls("curl-args"), [
            "curl -fsSL --connect-timeout 15 --max-time 300 -o %s.part -w http_code=%%{http_code} %s"
            % (self.file, self.URL)])

    def test_a_failure_then_the_file(self):
        status, _, stderr = self.download(1)
        self.assertEqual((status, stderr), (0, retry_line(self.URL, NO_ANSWER % 7, 2, 5)))
        self.assertEqual(q.read(self.file), "the file\n")
        self.assertEqual(os.listdir(self.folder), ["tool.tar.gz"])
        self.assertEqual(self.requests(), [self.URL + " rc=7", self.URL + " rc=0"])
        self.assertEqual(self.box.calls("sleep"), ["sleep 5"])

    def test_what_is_tried_again(self):
        # No answer, a timeout, a connection that breaks off, and the HTTP
        # statuses that a later request can change.
        cases = [(status, "000", NO_ANSWER % status) for status in (6, 7, 18, 28, 35, 52, 56)]
        cases += [(22, str(code), HTTP_ERROR % code) for code in (408, 429, 500, 502, 503, 504)]
        for status, code, error in cases:
            with self.subTest(status=status, code=code):
                self.assertEqual(self.download(1, status, code), (0, error, retry_line(self.URL, error, 2, 5)))
                self.assertEqual(self.requests(), ["%s rc=%d" % (self.URL, status), self.URL + " rc=0"])

    def test_the_waits_are_5_15_and_30_seconds(self):
        status, _, stderr = self.download(3)
        self.assertEqual(status, 0)
        self.assertEqual(stderr, "".join(retry_line(self.URL, NO_ANSWER % 7, attempt, wait)
                                         for attempt, wait in ((2, 5), (3, 15), (4, 30))))
        self.assertEqual(self.requests(), [self.URL + " rc=7"] * 3 + [self.URL + " rc=0"])
        self.assertEqual(self.box.calls("sleep"), ["sleep 5", "sleep 15", "sleep 30"])

    def test_an_address_that_the_server_refuses_returns_2_at_once(self):
        # Asked once, without a wait or a message: the caller says what it
        # means, and a ref that is a branch costs one request for the tag.
        for code in (400, 401, 403, 404, 410):
            with self.subTest(code=code):
                self.assertEqual(self.download(9, 22, str(code)), (2, HTTP_ERROR % code, ""))
                self.assertEqual(self.requests(), [self.URL + " rc=22"])
                self.assertEqual(self.box.calls("sleep"), [])
                self.assertEqual(os.listdir(self.folder), [])

    def test_four_failures_return_1_with_the_error(self):
        for failures, status, code, error in ((4, 7, "000", NO_ANSWER % 7), (9, 28, "000", NO_ANSWER % 28),
                                              (9, 22, "503", HTTP_ERROR % 503)):
            with self.subTest(status=status, code=code):
                self.assertEqual(self.download(failures, status, code), (1, error, "".join(
                    [retry_line(self.URL, error, attempt, wait) for attempt, wait in ((2, 5), (3, 15), (4, 30))]
                    + ["ERROR: could not download %s after 4 attempts: %s\n" % (self.URL, error)])))
                self.assertEqual(self.requests(), ["%s rc=%d" % (self.URL, status)] * 4)
                self.assertEqual(self.box.calls("sleep"), ["sleep 5", "sleep 15", "sleep 30"])
                self.assertEqual(os.listdir(self.folder), [])

    def test_a_download_that_fails_keeps_the_file_of_an_earlier_one(self):
        # Each attempt leaves a part of the body: it never replaces the
        # file, and it is removed.
        self.state("partial", "")
        self.box.write(self.file, "an earlier download\n")
        for failures, status, code, want in ((9, 7, "000", 1), (9, 22, "404", 2)):
            with self.subTest(status=status, code=code):
                self.assertEqual(self.download(failures, status, code)[0], want)
                self.assertEqual(q.read(self.file), "an earlier download\n")
                self.assertEqual(os.listdir(self.folder), ["tool.tar.gz"])

    def test_a_download_replaces_the_file_of_an_earlier_one(self):
        self.box.write(self.file, "an earlier download\n")
        self.assertEqual(self.download(1)[0], 0)
        self.assertEqual(q.read(self.file), "the file\n")
        self.assertEqual(os.listdir(self.folder), ["tool.tar.gz"])

    def test_a_file_that_cannot_be_written_is_an_error(self):
        # curl got the body, but the file can't take its place.
        os.mkdir(self.file)
        self.box.write(os.path.join(self.file, "in the way"), "")
        status, error, stderr = self.download()
        self.assertEqual(status, 1)
        self.assertIn("mv: ", error)
        self.assertTrue(stderr.endswith("ERROR: could not download %s after 4 attempts: %s\n" % (self.URL, error)))
        self.assertEqual(sorted(os.listdir(self.folder)), ["tool.tar.gz"])

    def test_the_three_copies_are_the_same(self):
        # post-install.sh and the AMI build component can't source
        # installer/common.sh: they download the tree that holds it.
        text = function_text(DOWNLOAD_COPIES[0], "download")
        self.assertIn("curl -fsSL --connect-timeout 15 --max-time 300 ", text)
        for rel in DOWNLOAD_COPIES[1:]:
            with self.subTest(file=rel):
                self.assertEqual(function_text(rel, "download"), text)


# docker compose version --short prints $STUB/compose-version, or fails
# without that file.
DOCKER_COMPOSE_VERSION = r'''#!/bin/bash
[[ "$*" == "compose version --short" && -e "${STUB}/compose-version" ]] || exit 1
cat "${STUB}/compose-version"
'''


class ComposePluginTest(CommonCase):
    """install_compose_plugin_binary, where the operating system has no
    package for the Docker Compose plugin."""

    def setUp(self):
        super().setUp()
        self.box.relocate(["installer/common.sh"], ["/usr/libexec"])
        self.box.stub("curl", CURL_SERVER)
        self.box.stub("docker", DOCKER_COMPOSE_VERSION)
        self.box.stub("uname", "#!/bin/bash\necho x86_64\n")
        self.box.record("sleep")
        self.state("download", "#!/bin/sh\necho the pinned plugin\n")
        self.version = pinned("COMPOSE_PLUGIN_VERSION")
        self.plugin = self.box.path("/usr/libexec/docker/cli-plugins/docker-compose")
        self.url = "https://github.com/docker/compose/releases/download/%s/docker-compose-linux-x86_64" % self.version

    def install(self):
        return self.bash("install_compose_plugin_binary\n", tree=self.box.tree)

    def test_it_is_downloaded_and_made_executable(self):
        result = self.install()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(q.read(self.plugin), "#!/bin/sh\necho the pinned plugin\n")
        self.assertTrue(os.access(self.plugin, os.X_OK))
        self.assertEqual(os.listdir(os.path.dirname(self.plugin)), ["docker-compose"])
        self.assertEqual(self.box.calls("curl"), [self.url + " rc=0"])

    def test_the_pinned_version_is_not_downloaded_again(self):
        self.box.write(self.plugin, "the plugin of the AMI\n", 0o755)
        self.state("compose-version", self.version.lstrip("v") + "\n")
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.box.calls("curl"), [])
        self.assertEqual(q.read(self.plugin), "the plugin of the AMI\n")

    def test_a_download_that_keeps_failing_dies_and_keeps_the_plugin_of_another_version(self):
        self.box.write(self.plugin, "an older plugin\n", 0o755)
        self.state("compose-version", "2.0.0\n")
        self.state("failing", "9 7 000\n")
        self.state("partial", "")
        result = self.install()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.split("\n")[-3:], [
            "ERROR: could not download %s after 4 attempts: %s" % (self.url, NO_ANSWER % 7),
            "[monitoring-install][ERROR] Could not download the Docker Compose plugin %s from %s: %s"
            % (self.version, self.url, NO_ANSWER % 7), ""])
        self.assertEqual(self.box.calls("curl"), [self.url + " rc=7"] * 4)
        # Not a truncated binary in the plugin's place.
        self.assertEqual(q.read(self.plugin), "an older plugin\n")
        self.assertEqual(os.listdir(os.path.dirname(self.plugin)), ["docker-compose"])


TRACED = r'''
echo before
{ xtrace_suspend; } 2>/dev/null
secret="canary-in-the-trace"
printf '%s' "${secret}" > /dev/null
{ xtrace_restore; } 2>/dev/null
echo after
'''


class XtraceTest(CommonCase):
    """xtrace_suspend and xtrace_restore around code that handles a secret."""

    def test_under_bash_x_the_secret_is_not_traced(self):
        result = self.bash(TRACED, options=["-x"])
        self.assertEqual((result.returncode, result.stdout), (0, "before\nafter\n"))
        self.assertNotIn("canary-in-the-trace", result.stderr)
        trace = result.stderr.split("\n")
        self.assertIn("+ echo before", trace)
        self.assertEqual(trace[-2:], ["+ echo after", ""])

    def test_the_secret_is_traced_without_them(self):
        # The control: bash -x does print such a value.
        result = self.bash(TRACED.replace("{ xtrace_suspend; } 2>/dev/null", ":")
                           .replace("{ xtrace_restore; } 2>/dev/null", ":"), options=["-x"])
        self.assertIn("+ secret=canary-in-the-trace\n", result.stderr)

    def test_without_bash_x_tracing_stays_off(self):
        result = self.bash(TRACED)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "before\nafter\n", ""))


if __name__ == "__main__":
    unittest.main()
