"""Functions of installer/common.sh that decide something on their own.

  pick_os_script, detect_os     which OS script installs Docker
  kernel_has_ipv6_family        whether nginx can listen on IPv6
  prometheus_retention_size     the size cap on Prometheus data
  prometheus_memory_limit       the memory limit of the prometheus container
  set_scrape_block              the marked blocks of scrape jobs
  pushgateway_choice, set_pushgateway, remove_pushgateway_container
                                the Pushgateway, off by default
  detect_slurm_metrics_source   native Slurm metrics or the Slurm exporter
  compose_up_compute, installing_component
                                the component that a kept failure names
  pull_missing_images, image_registry
                                image pulls that fail first, or keep failing
  containers_stay_up            a container that Docker starts again and again
  wait_for_prometheus           a Prometheus that doesn't get ready, with and
                                without a memory limit
  stack_images, remove_replaced_images
                                the images that an upgrade replaces
  remove_legacy_cost_collector  the edit of root's crontab
  release_web_ports_from_apache2, release_prometheus_port_from_cockpit
                                the services that the installer disables
  install_slurm_exporter        the checksum of the download that root runs
  install_compose_plugin_binary, compose_plugin_sha256
                                the same for the Docker Compose plugin
  installer/os/rhel9.sh         the key of Docker's repository
  download                      a download that fails first, or keeps failing
  apt_get                       apt-get while another process holds a lock
  install_nvidia_container_toolkit
                                the toolkit of a GPU node, once
  add_user_to_docker_group      a step that must not stop the install
  monitoring_proxy              the proxy of a cluster whose only way out is
                                one: its sources, the saved file, NO_PROXY
  docker_proxy_fallback         the Docker daemon gets the proxy when a pull
                                fails without it
  installed_ref, write_version_metric
                                the version that a node installed, for
                                Prometheus
  dcgm_exporter_settings        the image and the counters of dcgm-exporter
                                on a GPU node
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
import subprocess
import sys
import tarfile
import unittest

from . import test_queries as q
from .shell_sandbox import Sandbox

COMMON_SH = os.path.join(q.REPO, "installer", "common.sh")
INSTALL_SH = os.path.join(q.REPO, "installer", "install.sh")
POST_INSTALL = os.path.join(q.REPO, "post-install.sh")
HEAD_YML = os.path.join(q.REPO, "compose", "head.yml")
SYSTEMD_DIR = os.path.join(q.REPO, "systemd")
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
                 ("ubuntu", "22.04", "ubuntu.sh"), ("ubuntu", "24.04", "ubuntu.sh"),
                 ("ubuntu", "26.04", "ubuntu.sh"),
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

    def test_no_os_script_changes_a_user(self):
        # installer/install.sh adds the user to the docker group, in one
        # place, where a failure is a warning. In an OS script it ended the
        # install: "usermod: user 'ec2-user' does not exist", exit status 6.
        for name in sorted(os.listdir(OS_DIR)):
            with self.subTest(script=name):
                self.assertNotIn("usermod", q.read(os.path.join(OS_DIR, name)))

    def test_no_os_script_installs_bc_or_curl(self):
        # No script uses bc, and Amazon Linux 2023 has no package for it.
        # Every node has curl before these scripts run: post-install.sh
        # downloads the tree with it. On Enterprise Linux 9 images that
        # have curl-minimal, the package curl conflicts with it, and dnf
        # then installs nothing.
        install = re.compile(r"\b(dnf|yum|apt_get|apt-get|amazon-linux-extras)\b.*\binstall\b")
        for name in sorted(os.listdir(OS_DIR)):
            text = q.read(os.path.join(OS_DIR, name)).replace("\\\n", " ")
            commands = [line for line in text.split("\n")
                        if install.search(line) and not line.lstrip().startswith("#")]
            with self.subTest(script=name):
                self.assertNotEqual(commands, [])
                for command in commands:
                    self.assertEqual([word for word in command.split() if word in ("bc", "curl")], [], command)

    def test_no_os_script_silences_shellcheck_for_the_whole_file(self):
        # Line 2 states what the script needs from the installer.
        for name in sorted(os.listdir(OS_DIR)):
            with self.subTest(script=name):
                lines = q.read(os.path.join(OS_DIR, name)).split("\n")
                self.assertRegex(lines[1], r'^: "\$\{[A-Z_]+:\?\}"')
                self.assertEqual([line for line in lines[:8] if "shellcheck disable" in line], [])

    def test_one_script_for_every_ubuntu(self):
        # Three copies had diverged: a fix for the apt locks reached one.
        self.assertEqual([name for name in sorted(os.listdir(OS_DIR)) if name.startswith("ubuntu")], ["ubuntu.sh"])

    def test_not_supported(self):
        for os_id, version in (("rhel", "8.10"), ("rocky", "8.9"), ("ubuntu", "20.04"), ("ubuntu", "22.10"),
                               ("ubuntu", "24.10"), ("ubuntu", "25.04"), ("ubuntu", "26.10"), ("debian", "12"),
                               ("amzn", "2022"), ("amzn", "2018.03"), ("sles", "15.5"), ("fedora", "41"),
                               ("unknown", "unknown")):
            with self.subTest(os="%s %s" % (os_id, version)):
                self.assertEqual(self.pick(os_id, version), "\n")


# A stub of /usr/bin/python3: writes its arguments to $STUB/python3.args,
# each followed by a NUL, and exits with the status in $STUB/python3.rc.
PYTHON3_PROBE = r'''#!/bin/bash
printf '%s\0' "$@" > "${STUB}/python3.args"
exit "$(cat "${STUB}/python3.rc")"
'''
IPV6_FAMILY_UNKNOWN = ("[monitoring-install][WARN] Could not tell whether this node's kernel has the IPv6 address "
                       "family (python3 exited with %d): nginx keeps its IPv6 listeners, and doesn't start on a kernel "
                       "without that family\n")
# Code that comes before the probe, when this Python runs it: socket.socket
# gives a socket, or raises OSError with an errno, as the kernel would.
FAKE_SOCKET = '''import errno, socket, sys
def fake(family, kind, *args, **kwargs):
    if (family, kind) != (socket.AF_INET6, socket.SOCK_STREAM):
        sys.exit(2)
    if %s:
        raise OSError(%s, "stub")
    class Socket:
        def close(self):
            pass
    return Socket()
socket.socket = fake
'''


class Ipv6FamilyTest(CommonCase):
    """kernel_has_ipv6_family: whether the kernel has the IPv6 address family,
    from a socket of that family that /usr/bin/python3 asks for. A kernel
    booted with ipv6.disable=1 has none, and nginx can't open its IPv6
    listeners there. The probe exits 0 with the family, and 97 for
    EAFNOSUPPORT alone; any other status is not known: one warning, and the
    listeners stay."""

    def setUp(self):
        super().setUp()
        self.box.relocate(["installer/common.sh"], ["/usr/bin/python3"])
        self.box.write(self.box.path("/usr/bin/python3"), PYTHON3_PROBE, 0o755)

    def probe(self, status):
        self.state("python3.rc", "%d\n" % status)
        return self.bash("if kernel_has_ipv6_family; then echo has; else echo has not; fi\n", tree=self.box.tree)

    def test_the_family_is_there(self):
        result = self.probe(0)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "has\n", ""))

    def test_the_family_is_not_there(self):
        result = self.probe(97)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "has not\n", ""))

    def test_any_other_status_warns_and_keeps_the_listeners(self):
        for status in (1, 3, 126, 127):
            with self.subTest(status=status):
                result = self.probe(status)
                self.assertEqual((result.returncode, result.stdout), (0, "has\n"), result.stderr)
                self.assertEqual(result.stderr, IPV6_FAMILY_UNKNOWN % status)

    def test_the_probe(self):
        # The code that the function gives python3, run by this Python with
        # a socket call that answers as the kernel does.
        self.probe(0)
        argv = q.read(os.path.join(self.box.state, "python3.args")).split("\0")[:-1]
        self.assertEqual(len(argv), 2)
        self.assertEqual(argv[0], "-c")
        for label, raises, errno_name, status in (("a kernel with the family", "False", "0", 0),
                                                  ("ipv6.disable=1", "True", "errno.EAFNOSUPPORT", 97),
                                                  ("another error", "True", "errno.EPERM", 1)):
            with self.subTest(case=label):
                result = subprocess.run([sys.executable, "-c", FAKE_SOCKET % (raises, errno_name) + argv[1]],
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
                self.assertEqual(result.returncode, status, result.stderr)
                self.assertEqual(result.stdout, "")


# /etc/os-release, as the operating systems write it.
OS_RELEASE = {
    "Amazon Linux 2": ('NAME="Amazon Linux"\nVERSION="2"\nID="amzn"\nID_LIKE="centos rhel fedora"\n'
                       'VERSION_ID="2"\nPRETTY_NAME="Amazon Linux 2"\n', "amzn 2", "alinux2.sh"),
    "Amazon Linux 2023": ('NAME="Amazon Linux"\nVERSION="2023"\nID="amzn"\nID_LIKE="fedora"\n'
                          'VERSION_ID="2023"\nPLATFORM_ID="platform:al2023"\n', "amzn 2023", "alinux2023.sh"),
    "Ubuntu 24.04": ('PRETTY_NAME="Ubuntu 24.04.1 LTS"\nNAME="Ubuntu"\nVERSION_ID="24.04"\n'
                     'VERSION="24.04.1 LTS (Noble Numbat)"\nVERSION_CODENAME=noble\nID=ubuntu\nID_LIKE=debian\n',
                     "ubuntu 24.04", "ubuntu.sh"),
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


# docker inspect -f '{{.HostConfig.Memory}}' prometheus prints
# $STUB/prometheus-memory: the memory limit of the running container in
# bytes, 0 for a container without one. Without that file it fails, as for a
# container that doesn't exist. Any other call fails too.
DOCKER_MEMORY = r'''#!/bin/bash
echo "docker $*" >> "${STUB}/docker.log"
if [[ "$*" != "inspect -f {{.HostConfig.Memory}} prometheus" || ! -e "${STUB}/prometheus-memory" ]]; then
    echo "Error: No such object: prometheus" >&2
    exit 1
fi
cat "${STUB}/prometheus-memory"
'''
# Prometheus's own metrics: curl prints $STUB/metrics for
# http://127.0.0.1:9090/metrics. Without that file, exit 7: nothing listens.
CURL_METRICS = r'''#!/bin/bash
echo "curl $*" >> "${STUB}/curl.log"
[[ "${*: -1}" == http://127.0.0.1:9090/metrics && -e "${STUB}/metrics" ]] || exit 7
cat "${STUB}/metrics"
'''
METRICS_CALL = "curl -fsS --max-time 5 http://127.0.0.1:9090/metrics"
MEMORY_CALL = "docker inspect -f {{.HostConfig.Memory}} prometheus"
# /proc/meminfo. An instance with 8 GiB has 8007680 kB: half of it is
# 3910 MiB, the whole 7820 MiB, and 80% of the half 3279945728 bytes.
MEMINFO = ("MemTotal:        %s kB\nMemFree:          412344 kB\nMemAvailable:    6021120 kB\n"
           "Buffers:            2088 kB\nSwapTotal:             0 kB\n")
EIGHT_GIB_KB = 8007680
# What Prometheus serves about itself. It prints a large number as Go does:
# 3.5e+09.
METRICS = ("# HELP process_open_fds Number of open file descriptors.\n# TYPE process_open_fds gauge\n"
           "process_open_fds 57\n"
           "# HELP process_resident_memory_bytes Resident memory size in bytes.\n"
           "# TYPE process_resident_memory_bytes gauge\nprocess_resident_memory_bytes %s\n"
           "# HELP process_virtual_memory_bytes Virtual memory size in bytes.\n"
           "# TYPE process_virtual_memory_bytes gauge\nprocess_virtual_memory_bytes 9.9e+10\n")
MEMORY_RE = "^[1-9][0-9]{0,8}(MB|GB)$"
INVALID_LIMIT = ("[monitoring-install][ERROR] Invalid Prometheus memory limit '%s': use a whole number followed by "
                 "MB or GB, for example 6GB\n")
# The warning of an upgrade that finds a Prometheus without a limit that
# uses more than 80% of the default one: resident, default and whole memory
# in MiB, and the file.
WITHOUT_A_LIMIT = (
    "[monitoring-install][WARN] Prometheus has run without a memory limit and uses %d MiB, more than 80%% of the "
    "default limit of %d MiB (half of this node's memory). So that this run doesn't put it under a limit that "
    "stops it, its limit is this node's whole memory, %d MiB, saved in %s: for Prometheus, nothing changes. To set "
    "another limit, run post-install.sh with --prometheus-memory-limit=SIZE or install.sh with "
    "PROMETHEUS_MEMORY_LIMIT=SIZE: see 'Prometheus memory use' in README.md\n")


class MemoryLimitTest(CommonCase):
    """prometheus_memory_limit, with MONITORING_ETC_DIR and /proc/meminfo in
    the sandbox, and stubs of docker and curl."""

    def setUp(self):
        super().setUp()
        self.box.relocate(["installer/common.sh"], ["/proc/meminfo"])
        self.box.stub("docker", DOCKER_MEMORY)
        self.box.stub("curl", CURL_METRICS)
        self.etc = os.path.join(self.box.dir, "etc")
        self.env_file = os.path.join(self.etc, "prometheus-memory.env")
        self.meminfo = self.box.path("/proc/meminfo")
        self.box.write(self.meminfo, MEMINFO % EIGHT_GIB_KB)

    def limit(self, options=(), **env):
        return self.bash('MONITORING_ETC_DIR="$2"\nprometheus_memory_limit\n', self.etc, env=env,
                         tree=self.box.tree, options=list(options))

    def assert_limit(self, result, limit):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, limit + "\n")

    def running(self, memory, resident=None):
        """The prometheus container: its memory limit in bytes, and what
        Prometheus reports as its resident memory (None: no answer)."""
        self.state("prometheus-memory", "%s\n" % memory)
        self.forget("metrics", "docker.log", "curl.log")
        if resident is not None:
            self.state("metrics", METRICS % resident)

    def test_a_given_limit_is_printed_in_mib_and_saved(self):
        # Neither the node's memory, Docker nor Prometheus is asked.
        os.remove(self.meminfo)
        self.running(0, "7e+09")
        for given, limit in (("6GB", "6144m"), ("512MB", "512m"), ("1GB", "1024m"), ("3910MB", "3910m"),
                             ("1MB", "1m"), ("999999999GB", "1023999998976m")):
            with self.subTest(given=given):
                result = self.limit(PROMETHEUS_MEMORY_LIMIT=given)
                self.assert_limit(result, limit)
                self.assertEqual(result.stderr, "")
                self.assertEqual(q.read(self.env_file), "PROMETHEUS_MEMORY_LIMIT=%s\n" % given)
                self.assertEqual(stat.S_IMODE(os.stat(self.env_file).st_mode), 0o644)
                self.assertEqual(os.listdir(self.etc), ["prometheus-memory.env"])
        self.assertEqual(stat.S_IMODE(os.stat(self.etc).st_mode), 0o755)
        self.assertEqual(self.box.calls("docker") + self.box.calls("curl"), [])

    def test_an_invalid_limit_dies_and_keeps_the_saved_one(self):
        self.box.write(self.env_file, "PROMETHEUS_MEMORY_LIMIT=6GB\n")
        for given in ("6G", "0GB", "1.5GB", "6gb", "GB", "6 GB", "-1GB", "6GB ", "06GB", "6TB", "6KB", "6B", "6GiB",
                      "6144", "6144m", "1234567890MB", "6GB;id"):
            with self.subTest(given=given):
                result = self.limit(PROMETHEUS_MEMORY_LIMIT=given)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr, INVALID_LIMIT % given)
                self.assertEqual(result.stdout, "")
                self.assertEqual(q.read(self.env_file), "PROMETHEUS_MEMORY_LIMIT=6GB\n")

    def test_post_install_has_the_same_pattern(self):
        # post-install.sh checks the option before it downloads the tree.
        self.assertIn("    local re='%s'\n" % MEMORY_RE, function_text("installer/common.sh", "prometheus_memory_limit"))
        self.assertEqual(q.read(POST_INSTALL).count("\nmemory_re='%s'\n" % MEMORY_RE), 1)

    def test_the_saved_limit_is_used(self):
        self.box.write(self.env_file, "PROMETHEUS_MEMORY_LIMIT=6GB\n")
        os.remove(self.meminfo)
        self.running(0, "7e+09")
        result = self.limit()
        self.assert_limit(result, "6144m")
        self.assertEqual(result.stderr, "")
        self.assertEqual(self.box.calls("docker") + self.box.calls("curl"), [])

    def test_a_given_limit_replaces_the_saved_one(self):
        self.box.write(self.env_file, "PROMETHEUS_MEMORY_LIMIT=6GB\n")
        self.assert_limit(self.limit(PROMETHEUS_MEMORY_LIMIT="4096MB"), "4096m")
        self.assertEqual(q.read(self.env_file), "PROMETHEUS_MEMORY_LIMIT=4096MB\n")
        self.assert_limit(self.limit(), "4096m")

    def test_an_invalid_saved_line_warns_and_falls_back_to_the_default(self):
        for text in ("PROMETHEUS_MEMORY_LIMIT=6G\n", "PROMETHEUS_MEMORY_LIMIT=\n", "# no limit\n", "",
                     "PROMETHEUS_MEMORY_LIMIT=6144m\n", "PROMETHEUS_MEMORY_LIMIT=6GB\nPROMETHEUS_MEMORY_LIMIT=oops\n"):
            with self.subTest(saved=text):
                self.box.write(self.env_file, text)
                result = self.limit()
                self.assert_limit(result, "3910m")
                self.assertEqual(result.stderr, "[monitoring-install][WARN] Ignoring %s: no valid "
                                                "PROMETHEUS_MEMORY_LIMIT line\n" % self.env_file)
                self.assertEqual(q.read(self.env_file), text)

    def test_the_default_is_half_of_the_nodes_memory_in_whole_mib(self):
        # A new node has no prometheus container: Prometheus is not asked.
        for kb, limit in ((EIGHT_GIB_KB, "3910m"), (3924480, "1916m"), (16000000, "7812m"), (129108548, "63041m"),
                          (4096, "2m"), (2047999, "999m")):
            with self.subTest(kb=kb):
                self.forget("docker.log")
                self.box.write(self.meminfo, MEMINFO % kb)
                result = self.limit()
                self.assert_limit(result, limit)
                self.assertEqual(result.stderr, "")
                self.assertEqual(self.box.calls("docker"), [MEMORY_CALL])
                self.assertEqual(self.box.calls("curl"), [])
                # The default is computed at every run, and not saved.
                self.assertFalse(os.path.exists(self.etc))

    def test_memory_that_cannot_be_read_dies(self):
        for label, text in (("no file", None), ("no MemTotal line", "MemFree:  412344 kB\n"),
                            ("not a number", "MemTotal:  unknown kB\n"), ("zero", "MemTotal:  0 kB\n")):
            with self.subTest(meminfo=label):
                if text is None:
                    os.remove(self.meminfo)
                else:
                    self.box.write(self.meminfo, text)
                result = self.limit()
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr, "[monitoring-install][ERROR] Could not read this node's memory "
                                                "(MemTotal) from %s\n" % self.meminfo)
                self.assertEqual(result.stdout, "")

    def test_a_prometheus_without_a_limit_that_uses_most_of_the_default_gets_the_whole_memory(self):
        # An upgrade from a release that set no limit: half of the memory
        # would stop a Prometheus that already uses that much.
        self.running(0, "3.5e+09")
        result = self.limit()
        self.assert_limit(result, "7820m")
        self.assertEqual(result.stderr, WITHOUT_A_LIMIT % (3337, 3910, 7820, self.env_file))
        self.assertEqual(q.read(self.env_file), "PROMETHEUS_MEMORY_LIMIT=7820MB\n")
        self.assertEqual(stat.S_IMODE(os.stat(self.env_file).st_mode), 0o644)
        self.assertEqual(os.listdir(self.etc), ["prometheus-memory.env"])
        self.assertEqual(self.box.calls("docker"), [MEMORY_CALL])
        self.assertEqual(self.box.calls("curl"), [METRICS_CALL])

    def test_later_runs_keep_that_limit(self):
        self.running(0, "3.5e+09")
        self.assert_limit(self.limit(), "7820m")
        # The container that this run made has the limit, and Prometheus
        # still uses as much.
        self.running(7820 * 1048576, "3.5e+09")
        result = self.limit()
        self.assert_limit(result, "7820m")
        self.assertEqual(result.stderr, "")
        self.assertEqual(self.box.calls("docker") + self.box.calls("curl"), [])

    def test_above_80_percent_of_the_default_and_not_at_it(self):
        # 80% of 3910 MiB is 3279945728 bytes.
        for resident, limit in (("3279945729", "7820m"), ("3.279945729e+09", "7820m"), ("3279945728", "3910m"),
                                ("3.279945728e+09", "3910m"), ("4.2e+09", "7820m"), ("9e+10", "7820m"),
                                ("1.31072e+08", "3910m"), ("0", "3910m")):
            with self.subTest(resident=resident):
                if os.path.exists(self.env_file):
                    os.remove(self.env_file)
                self.running(0, resident)
                result = self.limit()
                self.assert_limit(result, limit)
                self.assertEqual(os.path.exists(self.env_file), limit == "7820m")
                self.assertEqual(result.stderr == "", limit == "3910m")
                self.assertEqual(self.box.calls("curl"), [METRICS_CALL])

    def test_a_container_with_a_limit_is_not_asked_for_its_memory(self):
        # This release made it: the default applies, whatever it uses.
        for memory in (3910 * 1048576, 7820 * 1048576, 1):
            with self.subTest(memory=memory):
                self.running(memory, "7e+09")
                result = self.limit()
                self.assert_limit(result, "3910m")
                self.assertEqual(result.stderr, "")
                self.assertEqual(self.box.calls("curl"), [])
                self.assertFalse(os.path.exists(self.etc))

    def test_a_prometheus_that_does_not_say_what_it_uses_gets_the_default(self):
        cases = (("no answer", None), ("no such series", METRICS.replace("process_resident_memory_bytes", "other")),
                 ("not a number", METRICS % "NaN"), ("a negative number", METRICS % "-3.5e+09"),
                 ("no value", METRICS % ""), ("an empty answer", ""))
        for label, metrics in cases:
            with self.subTest(prometheus=label):
                self.running(0)
                if metrics is not None:
                    self.state("metrics", metrics)
                result = self.limit()
                self.assert_limit(result, "3910m")
                self.assertEqual(result.stderr, "")
                self.assertEqual(self.box.calls("curl"), [METRICS_CALL])
                self.assertFalse(os.path.exists(self.etc))

    def test_only_the_answer_0_is_a_container_without_a_limit(self):
        for answer in ("", "<no value>", "00", "0 0", "unlimited"):
            with self.subTest(answer=answer):
                self.running(answer, "7e+09")
                result = self.limit()
                self.assert_limit(result, "3910m")
                self.assertEqual(result.stderr, "")
                self.assertEqual(self.box.calls("curl"), [])
                self.assertFalse(os.path.exists(self.etc))

    def test_a_given_and_a_saved_limit_win_over_the_running_prometheus(self):
        self.running(0, "7e+09")
        self.assert_limit(self.limit(PROMETHEUS_MEMORY_LIMIT="2GB"), "2048m")
        self.assert_limit(self.limit(), "2048m")
        self.assertEqual(self.box.calls("docker") + self.box.calls("curl"), [])

    def test_a_limit_that_cannot_be_saved_dies(self):
        # A file where the directory would be.
        self.box.write(self.etc, "")
        self.running(0, "3.5e+09")
        for label, env in (("given", {"PROMETHEUS_MEMORY_LIMIT": "6GB"}), ("the whole memory", {})):
            with self.subTest(limit=label):
                result = self.limit(**env)
                self.assertEqual(result.returncode, 1)
                self.assertIn("[monitoring-install][ERROR] Could not save the Prometheus memory limit to %s\n"
                              % self.env_file, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertNotIn("[WARN]", result.stderr)

    def test_under_bash_x_the_metrics_are_not_in_the_trace(self):
        # post-install.sh runs the installer under bash -x, and Prometheus
        # serves thousands of lines about itself.
        self.running(0, "3.5e+09")
        result = self.limit(options=["-x"])
        self.assert_limit(result, "7820m")
        self.assertIn("[monitoring-install][WARN] Prometheus has run without a memory limit", result.stderr)
        self.assertNotIn("process_open_fds", result.stderr)
        self.assertNotIn("process_virtual_memory_bytes", result.stderr)

    def test_compose_has_one_memory_limit_which_the_installer_sets(self):
        # installer/install.sh finds the line by its key, so that a re-run
        # in place sets the limit again: no other service may have one.
        text = q.read(HEAD_YML)
        self.assertEqual(re.findall(r"^ *mem_limit:.*$", text, re.M), ["    mem_limit: __PROMETHEUS_MEMORY_LIMIT__"])
        service = re.search(r"^  prometheus:\n(?:    .*\n|\n)+", text, re.M).group(0)
        self.assertIn("    mem_limit: __PROMETHEUS_MEMORY_LIMIT__\n", service)
        self.assertNotIn("memswap_limit", text)
        install = q.read(INSTALL_SH)
        self.assertEqual(install.count('prometheus_memory="$(prometheus_memory_limit)"\n'), 1)
        self.assertEqual(install.count("sed -i -E \"s|^( *mem_limit: ).*$|\\1${prometheus_memory}|\" "), 1)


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

    def test_the_images_and_the_check_of_the_containers_follow_the_choice(self):
        # COMPOSE_PROFILES, which set_pushgateway exports, decides which
        # images Compose lists and which containers it starts. The installer
        # pulls the missing images and checks the containers after it, and
        # the check leaves out the Pushgateway's container where it is off:
        # Compose doesn't touch that one, and the installer removes it last.
        set_files = self.index('set_pushgateway "${pushgateway}"')
        pull = self.index('pull_missing_images -f "${MONITORING_HOME}/compose/head.yml" -p monitoring-head \\')
        check = self.index('containers_stay_up monitoring-head 10 "${not_checked}" \\')
        self.assertLess(set_files, pull)
        self.assertLess(pull, check)
        self.assertEqual(self.lines[check - 2:check],
                         ['not_checked=""', 'if [[ "${pushgateway}" != on ]]; then not_checked=pushgateway; fi'])
        self.assertLess(check, self.index("remove_pushgateway_container"))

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


# compose ... up exits with the status in $STUB/compose-status (default 0),
# and so does compose ... config --images, which lists no image: this
# Compose has every image, or can't list them.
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
# After an up that succeeded, compose_up_compute asks Docker for the
# project's containers (containers_stay_up). The stub above lists none.
COMPUTE_PS = "docker ps -a --filter label=com.docker.compose.project=monitoring-compute --format {{.Names}}"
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
        # The images are listed first (pull_missing_images), then those of
        # the containers (stack_images): this node has none, so nothing is
        # removed afterwards. Then up.
        for compose_file in (COMPUTE_YML, COMPUTE_GPU_YML):
            with self.subTest(file=os.path.basename(compose_file)):
                self.assertEqual(self.up(compose_file), (0, ["exporters"], [
                    "docker compose -f %s -p monitoring-compute config --images" % compose_file, PS_COMPUTE,
                    "docker compose -f %s -p monitoring-compute up -d" % compose_file, COMPUTE_PS]))

    def test_offline_never_pulls(self):
        # Neither Compose nor the installer: the images aren't even listed,
        # and in offline mode nothing is replaced.
        self.assertEqual(self.up(COMPUTE_YML, MONITORING_OFFLINE="1"), (0, ["exporters"], [
            "docker compose -f %s -p monitoring-compute up -d --pull never" % COMPUTE_YML, COMPUTE_PS]))
        for value in ("0", ""):
            with self.subTest(MONITORING_OFFLINE=value):
                self.assertEqual(self.up(COMPUTE_YML, MONITORING_OFFLINE=value)[2], [
                    "docker compose -f %s -p monitoring-compute config --images" % COMPUTE_YML, PS_COMPUTE,
                    "docker compose -f %s -p monitoring-compute up -d" % COMPUTE_YML, COMPUTE_PS])

    def test_a_failure_names_the_containers_that_do_not_run(self):
        up = ["docker compose -f %s -p monitoring-compute config --images" % COMPUTE_GPU_YML, PS_COMPUTE,
              "docker compose -f %s -p monitoring-compute up -d" % COMPUTE_GPU_YML]
        inspects = ["docker inspect -f {{.State.Running}} node-exporter",
                    "docker inspect -f {{.State.Running}} nvidia-dcgm"]
        # dcgm-exporter can fail at start while node_exporter runs.
        self.assertEqual(self.up(COMPUTE_GPU_YML, 1, ["node-exporter"]), (1, ["dcgm-exporter"], up + inspects))
        self.assertEqual(self.up(COMPUTE_GPU_YML, 1, ["nvidia-dcgm"]), (1, ["node-exporter"], up + inspects))
        self.assertEqual(self.up(COMPUTE_GPU_YML, 1, []), (1, ["node-exporter", "dcgm-exporter"], up + inspects))
        self.assertEqual(self.up(COMPUTE_YML, 1, [])[:2], (1, ["node-exporter"]))

    def test_an_image_that_cannot_be_pulled_fails_without_up(self):
        # Compose is not asked to start anything, and the failure names the
        # exporters whose containers don't run, as when Compose fails.
        self.box.stub("docker", DOCKER_PULL)
        self.box.record("sleep")
        self.state("images", "".join(image + "\n" for image in IMAGES[:2]))
        self.state("pull-failures", "3\n")
        status, components, calls = self.up(COMPUTE_GPU_YML)
        self.assertEqual((status, components), (1, ["node-exporter", "dcgm-exporter"]))
        self.assertEqual(calls, [
            "docker compose -f %s -p monitoring-compute config --images" % COMPUTE_GPU_YML,
            "docker image inspect " + IMAGES[0]] + ["docker pull -q " + IMAGES[0]] * 3 + [
            "docker inspect -f {{.State.Running}} node-exporter",
            "docker inspect -f {{.State.Running}} nvidia-dcgm"])

    def test_missing_images_are_pulled_before_up(self):
        self.box.stub("docker", DOCKER_PULL)
        self.state("images", IMAGES[0] + "\n")
        self.assertEqual(self.up(COMPUTE_YML), (0, ["exporters"], [
            "docker compose -f %s -p monitoring-compute config --images" % COMPUTE_YML,
            "docker image inspect " + IMAGES[0], "docker pull -q " + IMAGES[0], PS_COMPUTE,
            "docker compose -f %s -p monitoring-compute up -d" % COMPUTE_YML, COMPUTE_PS]))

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


# docker for pull_missing_images. Records its arguments in $STUB/docker.log.
#   compose ... config --images   prints $STUB/images; without that file it
#                                 fails, as a Compose without that flag
#   compose ... (anything else)   exits with the status in
#                                 $STUB/compose-status (default 0)
#   image inspect <image>         0 when $STUB/present lists the image
#   pull -q <image>               the first N pulls of an image fail, N being
#                                 the number in $STUB/pull-failures, with
#                                 Docker's message on stderr. Then the image
#                                 is printed and added to $STUB/present.
#   inspect ...                   fails: no container runs
DOCKER_PULL = r'''#!/bin/bash
echo "docker $*" >> "${STUB}/docker.log"
case "$1 ${2:-}" in
    "image inspect")
        grep -qxF -- "$3" "${STUB}/present" 2>/dev/null \
            || { echo "Error response from daemon: No such image: $3" >&2; exit 1; }
        echo "[]" ;;
    "pull -q")
        pulls="$(grep -c -xF -- "docker pull -q $3" "${STUB}/docker.log")"
        if [[ "${pulls}" -le "$(cat "${STUB}/pull-failures" 2>/dev/null || echo 0)" ]]; then
            echo "Error response from daemon: Get \"https://registry.example.com/v2/\": context deadline exceeded" >&2
            exit 1
        fi
        echo "$3" >> "${STUB}/present"
        echo "$3" ;;
    compose\ *)
        if [[ " $* " == *" config --images "* ]]; then
            [[ -e "${STUB}/images" ]] || { echo "unknown flag: --images" >&2; exit 1; }
            cat "${STUB}/images"
        else
            exit "$(cat "${STUB}/compose-status" 2>/dev/null || echo 0)"
        fi ;;
    *) exit 1 ;;
esac
'''
PULL_ERROR = 'Error response from daemon: Get "https://registry.example.com/v2/": context deadline exceeded'
IMAGES = ("quay.io/prometheus/node-exporter:v1.13.1",
          "nvcr.io/nvidia/k8s/dcgm-exporter:4.7.0-4.9.0@sha256:" + "ab" * 32,
          "prom/prometheus:v3.16.0", "nginx:1.30.9-alpine@sha256:" + "cd" * 32)


class PullMissingImagesTest(CommonCase):
    """pull_missing_images <compose arguments...>, with stubs of docker and
    sleep, and image_registry."""

    ARGS = ["-f", "/opt/x/compose/head.yml", "-p", "monitoring-head"]
    LIST = "docker compose -f /opt/x/compose/head.yml -p monitoring-head config --images"

    def setUp(self):
        super().setUp()
        self.box.stub("docker", DOCKER_PULL)
        self.box.record("sleep")
        self.state("images", "".join(image + "\n" for image in IMAGES))

    def pull(self, failures=0, present=()):
        """Returns (exit status, PULL_FAILED_IMAGE, stdout lines without
        the last, stderr, docker calls, sleeps)."""
        self.forget("docker.log", "sleep.log", "present")
        self.state("pull-failures", "%d\n" % failures)
        self.state("present", "".join(image + "\n" for image in present))
        result = self.bash('shift\nstatus=0\npull_missing_images "$@" || status=$?\n'
                           'echo "status=${status} failed=${PULL_FAILED_IMAGE:-}"\n', *self.ARGS)
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.split("\n")[:-1]
        m = re.match(r"^status=(\d+) failed=(.*)$", lines[-1])
        self.assertIsNotNone(m, result.stdout)
        return (int(m.group(1)), m.group(2), lines[:-1], result.stderr, self.box.calls("docker"),
                self.box.calls("sleep"))

    def test_only_the_missing_images_are_pulled(self):
        status, failed, out, err, calls, sleeps = self.pull(present=IMAGES[1:3])
        self.assertEqual((status, failed, err, sleeps), (0, "", "", []))
        self.assertEqual(calls, [
            self.LIST,
            "docker image inspect " + IMAGES[0], "docker pull -q " + IMAGES[0],
            "docker image inspect " + IMAGES[1], "docker image inspect " + IMAGES[2],
            "docker image inspect " + IMAGES[3], "docker pull -q " + IMAGES[3]])
        self.assertEqual(out, ["[monitoring-install] Pulling %s" % image for image in (IMAGES[0], IMAGES[3])])

    def test_a_node_that_has_every_image_pulls_nothing(self):
        status, _, out, err, calls, _ = self.pull(present=IMAGES)
        self.assertEqual((status, out, err), (0, [], ""))
        self.assertEqual(calls, [self.LIST] + ["docker image inspect " + image for image in IMAGES])

    def test_a_pull_that_fails_is_tried_again(self):
        status, _, out, err, calls, sleeps = self.pull(1, present=IMAGES[1:])
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(out, [
            "[monitoring-install] Pulling " + IMAGES[0],
            "[monitoring-install] Could not pull %s (%s): attempt 2 of 3 in 15 s" % (IMAGES[0], PULL_ERROR)])
        self.assertEqual([call for call in calls if call.startswith("docker pull")],
                         ["docker pull -q " + IMAGES[0]] * 2)
        self.assertEqual(sleeps, ["sleep 15"])

    def test_the_waits_are_15_and_45_seconds(self):
        status, _, out, err, calls, sleeps = self.pull(2, present=IMAGES[1:])
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(out[1:], [
            "[monitoring-install] Could not pull %s (%s): attempt 2 of 3 in 15 s" % (IMAGES[0], PULL_ERROR),
            "[monitoring-install] Could not pull %s (%s): attempt 3 of 3 in 45 s" % (IMAGES[0], PULL_ERROR)])
        self.assertEqual([call for call in calls if call.startswith("docker pull")],
                         ["docker pull -q " + IMAGES[0]] * 3)
        self.assertEqual(sleeps, ["sleep 15", "sleep 45"])

    def test_three_failures_warn_and_return_1(self):
        status, failed, _, err, calls, sleeps = self.pull(3, present=IMAGES[:1])
        self.assertEqual((status, failed), (1, IMAGES[1]))
        self.assertEqual(err, "[monitoring-install][WARN] Could not pull %s from nvcr.io after 3 attempts: %s. This "
                              "node needs HTTPS access to that registry: see 'Network requirements' in README.md\n"
                         % (IMAGES[1], PULL_ERROR))
        # It stops at the first image that can't be pulled.
        self.assertEqual(calls, [self.LIST, "docker image inspect " + IMAGES[0], "docker image inspect " + IMAGES[1]]
                         + ["docker pull -q " + IMAGES[1]] * 3)
        self.assertEqual(sleeps, ["sleep 15", "sleep 45"])

    def test_a_compose_that_cannot_list_the_images_pulls_them_itself(self):
        # An older Compose plugin on a custom AMI has no --images.
        self.forget("images")
        status, _, out, err, calls, _ = self.pull()
        self.assertEqual((status, err, calls), (0, "", [self.LIST]))
        self.assertEqual(out, ["[monitoring-install] This Docker Compose can't list the images of the Compose "
                               "file: it pulls the missing ones itself when it starts the containers"])

    def test_empty_lines_are_not_images(self):
        self.state("images", "\n%s\n\n" % IMAGES[0])
        status, _, _, _, calls, _ = self.pull()
        self.assertEqual((status, calls), (0, [self.LIST, "docker image inspect " + IMAGES[0],
                                               "docker pull -q " + IMAGES[0]]))

    def test_image_registry(self):
        cases = ((IMAGES[0], "quay.io"), (IMAGES[1], "nvcr.io"),
                 ("public.ecr.aws/docker/library/nginx:1.30", "public.ecr.aws"),
                 ("localhost:5000/tools/exporter:v1", "localhost:5000"), ("localhost/exporter", "localhost"),
                 (IMAGES[2], "Docker Hub (registry-1.docker.io)"), (IMAGES[3], "Docker Hub (registry-1.docker.io)"),
                 ("grafana/grafana:13.3.2", "Docker Hub (registry-1.docker.io)"),
                 ("nginx", "Docker Hub (registry-1.docker.io)"))
        for image, registry in cases:
            with self.subTest(image=image):
                result = self.bash('image_registry "$2"\n', image)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, registry + "\n", ""))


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
#   ps -a ... --format {{.Names}}
#                             prints nothing: the check of the containers
#                             (containers_stay_up) finds none to read
#   image inspect <image>     succeeds: the node has every image, so the
#                             installer pulls none
# Records its arguments in $STUB/docker.log. Anything else fails.
DOCKER_IMAGES = r'''#!/bin/bash
echo "docker $*" >> "${STUB}/docker.log"
case "$1" in
    ps) if [[ " $* " == *" --format {{.Names}} "* ]]; then exit 0; fi
        [[ -e "${STUB}/old-images" ]] || exit 1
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
        if [[ "$2" == inspect ]]; then exit 0; fi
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
        # The installer lists the file's images and finds them on the node
        # (pull_missing_images), lists the containers' images, starts
        # Compose, removes what the up replaced, and checks the containers
        # (containers_stay_up), of which this Docker lists none.
        have = "docker image inspect quay.io/prometheus/node-exporter:v1.13.1@" + DIGEST_A
        self.assertEqual(calls, [config, have, PS_COMPUTE, up, config,
                                 "docker image rm quay.io/prometheus/node-exporter:v1.12.0", COMPUTE_PS])
        self.assertEqual(stdout, IMAGE_REMOVED % "quay.io/prometheus/node-exporter:v1.12.0")
        # Not after an up that failed.
        self.state("compose-status", "1\n")
        stdout, calls = self.up_compute()
        self.assertEqual(calls[:4], [config, have, PS_COMPUTE, up])
        self.assertEqual([call for call in calls[4:] if "config --images" in call or "image rm" in call], [])
        self.assertEqual(stdout, "status=1\n")

    def test_offline_mode_lists_and_removes_nothing(self):
        self.lines("old-images", ["quay.io/prometheus/node-exporter:v1.12.0"])
        self.lines("new-images", ["quay.io/prometheus/node-exporter:v1.13.1@" + DIGEST_A])
        stdout, calls = self.up_compute(MONITORING_OFFLINE="1")
        self.assertEqual(calls, ["docker compose -f %s -p monitoring-compute up -d --pull never" % COMPUTE_YML,
                                 COMPUTE_PS])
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


# docker for wait_for_prometheus. Records its arguments in $STUB/docker.log.
#   inspect -f {{.RestartCount}} prometheus
#       prints a line of $STUB/restarts: the first line at the first call,
#       and the last one from then on. It fails without that file, as for
#       a container that doesn't exist.
#   inspect -f {{.State.Status}} prometheus
#       prints $STUB/status, or fails without that file
#   inspect -f {{.HostConfig.Memory}} prometheus
#       prints $STUB/memory, the container's memory limit in bytes, or
#       fails without that file
#   logs --tail 20 prometheus
#       prints $STUB/logs on stderr, where Docker writes what the container
#       wrote there
DOCKER_PROMETHEUS = r'''#!/bin/bash
echo "docker $*" >> "${STUB}/docker.log"
answer() { [[ -e "${STUB}/$1" ]] || { echo "Error: No such object: prometheus" >&2; exit 1; }; }
case "$*" in
    "inspect -f {{.RestartCount}} prometheus")
        answer restarts
        calls="$(grep -c -xF -- "docker $*" "${STUB}/docker.log")"
        line="$(sed -n "${calls}p" "${STUB}/restarts")"
        [[ -n "${line}" ]] || line="$(tail -n 1 "${STUB}/restarts")"
        echo "${line}" ;;
    "inspect -f {{.State.Status}} prometheus") answer status; cat "${STUB}/status" ;;
    "inspect -f {{.HostConfig.Memory}} prometheus") answer memory; cat "${STUB}/memory" ;;
    "logs --tail 20 prometheus") cat "${STUB}/logs" >&2 ;;
    *) exit 1 ;;
esac
'''
# Prometheus's readiness: curl prints its answer while $STUB/ready exists.
# Without that file, exit 7: nothing listens.
CURL_READY = r'''#!/bin/bash
echo "curl $*" >> "${STUB}/curl.log"
[[ "${*: -1}" == http://127.0.0.1:9090/-/ready && -e "${STUB}/ready" ]] || exit 7
echo "Prometheus Server is Ready."
'''
NOT_SERVING = ("[monitoring-install][ERROR] Prometheus is not serving on 127.0.0.1:9090 (container %s, %d restarts in "
               "60 s); another process may hold port 9090")
# What a message says of a prometheus container that has a memory limit and
# doesn't stay up: the limit in MiB, and the README section. At that limit
# the kernel stops Prometheus, and Prometheus logs nothing.
AT_THE_LIMIT = ("the kernel may have stopped Prometheus at the memory limit of its container, %d MiB: see "
                "'Prometheus memory use' in README.md")
# 64 MiB, and the default limit of a node with 8 GiB, as Docker gives them.
LIMITS = ((67108864, 64), (4099932160, 3910))


class WaitForPrometheusTest(CommonCase):
    """wait_for_prometheus, with stubs of docker, curl, ss and sleep. docker
    compose up succeeds once it has started the container: this waits until
    Prometheus is ready, and fails for a container that doesn't run, or that
    Docker started again meanwhile."""

    LOG = "the last log lines of prometheus\n"

    def setUp(self):
        super().setUp()
        self.box.stub("docker", DOCKER_PROMETHEUS)
        self.box.stub("curl", CURL_READY)
        self.box.stub("ss", SS)
        self.box.record("sleep")
        self.state("logs", self.LOG)

    def wait(self, status, restarts, memory=None, ready=False):
        """The prometheus container: its status after the wait, its restart
        count before and after it, and its memory limit in bytes (None:
        Docker gives none)."""
        self.forget("docker.log", "curl.log", "ss.log", "sleep.log", "memory", "ready")
        self.state("status", status + "\n")
        self.state("restarts", "".join("%d\n" % count for count in restarts))
        if memory is not None:
            self.state("memory", "%d\n" % memory)
        if ready:
            self.state("ready", "")
        return self.bash("wait_for_prometheus\n")

    def test_a_prometheus_that_is_ready(self):
        result = self.wait("running", [0], ready=True)
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (0, "[monitoring-install] Prometheus is ready on 127.0.0.1:9090\n", ""))
        self.assertEqual(self.box.calls("curl"), ["curl -fs --max-time 5 http://127.0.0.1:9090/-/ready"])
        self.assertEqual(self.box.calls("sleep"), [])

    def test_a_prometheus_that_runs_and_is_not_ready_is_a_warning(self):
        # It may replay a large write-ahead log for minutes: that must not
        # fail an upgrade, with or without a limit.
        for memory in (None, 0, 4099932160):
            with self.subTest(memory=memory):
                result = self.wait("running", [2, 2], memory)
                self.assertEqual((result.returncode, result.stdout), (0, ""))
                self.assertEqual(result.stderr, "[monitoring-install][WARN] Prometheus is running but not ready "
                                                "after 60 s; it may still be replaying its write-ahead log\n")
                self.assertEqual(self.box.calls("sleep"), ["sleep 2"] * 30)
                self.assertNotIn(MEMORY_CALL, self.box.calls("docker"))

    def test_the_listeners_and_the_log_come_before_the_message(self):
        self.state("listeners", listener(9090, "cockpit-ws"))
        result = self.wait("restarting", [0, 3])
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertEqual(result.stderr, "[monitoring-install][WARN] listeners on port 9090:\n"
                         + listener(9090, "cockpit-ws") + self.LOG + NOT_SERVING % ("restarting", 3) + "\n")
        self.assertEqual(self.box.calls("ss"), ["ss -Hltnp ( sport = :9090 )"])

    def test_a_container_without_a_limit_keeps_the_message(self):
        # As a container that an earlier release started, for which Docker
        # gives 0, and when Docker gives no answer.
        for memory in (0, None):
            with self.subTest(memory=memory):
                result = self.wait("restarting", [1, 4], memory)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr.split("\n")[-2:], [NOT_SERVING % ("restarting", 3), ""])

    def test_a_container_under_a_limit_that_restarted_names_the_limit(self):
        # Docker started it again: another process on its port, or the
        # kernel, which stopped Prometheus at the limit. Prometheus logs
        # nothing then, so the message names both.
        for memory, mib in LIMITS:
            with self.subTest(memory=memory):
                result = self.wait("running", [0, 2], memory)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr.split("\n")[-2:],
                                 [NOT_SERVING % ("running", 2) + ", or " + AT_THE_LIMIT % mib, ""])
                self.assertEqual(self.box.calls("docker").count(MEMORY_CALL), 1)

    def test_a_container_under_a_limit_that_does_not_run_names_the_limit(self):
        for status in ("restarting", "exited"):
            with self.subTest(status=status):
                result = self.wait(status, [1, 1], 67108864)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr.split("\n")[-2:],
                                 [NOT_SERVING % (status, 0) + ", or " + AT_THE_LIMIT % 64, ""])

    def test_the_message_names_a_section_of_the_readme(self):
        self.assertRegex(q.read(os.path.join(q.REPO, "README.md")), r"(?m)^### Prometheus memory use$")


# docker for containers_stay_up. Records its arguments in $STUB/docker.log.
#   ps -a --filter label=com.docker.compose.project=<project> --format {{.Names}}
#       prints $STUB/containers-<project>. Without that file it fails, as
#       without a daemon.
#   inspect -f {{.State.Status}}/{{.RestartCount}} <name>
#       prints a line of $STUB/state-<name>: the first line at the first
#       call for that container, the second at the second, and the last one
#       from then on. It fails without that file, or when the line is
#       "gone", as for a container that doesn't exist.
#   inspect -f {{.HostConfig.Memory}} prometheus
#       prints $STUB/memory-prometheus, the container's memory limit in
#       bytes, or fails without that file
#   logs --tail 20 <name>
#       prints $STUB/logs-<name> on stderr, where Docker writes what the
#       container wrote there
#   compose ...
#       exits with the status in $STUB/compose-status (default 0); for
#       config --images that lists no image
DOCKER_PS = r'''#!/bin/bash
echo "docker $*" >> "${STUB}/docker.log"
case "$1" in
    ps)
        project="${4#label=com.docker.compose.project=}"
        [[ "$2 $3" == "-a --filter" && "$5 $6" == "--format {{.Names}}" && -e "${STUB}/containers-${project}" ]] \
            || exit 1
        cat "${STUB}/containers-${project}" ;;
    inspect)
        if [[ "$2 $3 $4" == "-f {{.HostConfig.Memory}} prometheus" && -e "${STUB}/memory-prometheus" ]]; then
            cat "${STUB}/memory-prometheus"
            exit 0
        fi
        [[ "$2 $3" == "-f {{.State.Status}}/{{.RestartCount}}" && -e "${STUB}/state-$4" ]] \
            || { echo "Error: No such object: $4" >&2; exit 1; }
        calls="$(grep -c -xF -- "docker $*" "${STUB}/docker.log")"
        line="$(sed -n "${calls}p" "${STUB}/state-$4")"
        [[ -n "${line}" ]] || line="$(tail -n 1 "${STUB}/state-$4")"
        [[ "${line}" != gone ]] || { echo "Error: No such object: $4" >&2; exit 1; }
        echo "${line}" ;;
    logs)
        [[ "$2 $3" == "--tail 20" ]] || exit 1
        cat "${STUB}/logs-$4" >&2 ;;
    compose) exit "$(cat "${STUB}/compose-status" 2>/dev/null || echo 0)" ;;
    *) exit 1 ;;
esac
'''
BIND_ERROR = 'level=error msg="listen tcp :9100: bind: address already in use"\n'


def not_up(name, status, restarts, seconds=10):
    """The first line that containers_stay_up prints for a container."""
    return "[monitoring-install] The container %s does not stay up: status %s, %d restart%s in %d s\n" % (
        name, status, restarts, "" if restarts == 1 else "s", seconds)


class ContainersStayUpTest(CommonCase):
    """containers_stay_up <compose project> <seconds>, with stubs of docker,
    ss and sleep. docker compose up succeeds once it has started the
    containers: one whose process then ends is started again by Docker, in
    a loop."""

    PS = "docker ps -a --filter label=com.docker.compose.project=%s --format {{.Names}}"
    INSPECT = "docker inspect -f {{.State.Status}}/{{.RestartCount}} "

    def setUp(self):
        super().setUp()
        self.box.stub("docker", DOCKER_PS)
        self.box.stub("ss", SS)
        self.box.record("sleep")

    def containers(self, states, project="monitoring-head"):
        """The project's containers: {name: the lines of its state file},
        one "<status>/<restart count>" line per read."""
        self.state("containers-" + project, "".join(name + "\n" for name in states))
        for name, lines in states.items():
            self.state("state-" + name, "".join(line + "\n" for line in lines))
            self.state("logs-" + name, "the last log lines of %s\n" % name)

    def stay_up(self, project="monitoring-head", seconds=10):
        """Returns (exit status, CONTAINERS_NOT_UP, stdout without the
        last line, stderr)."""
        self.forget("docker.log", "ss.log", "sleep.log")
        result = self.bash('status=0\ncontainers_stay_up "$2" "$3" || status=$?\n'
                           'echo "status=${status} not_up=${CONTAINERS_NOT_UP}"\n', project, str(seconds))
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.split("\n")[:-1]
        m = re.match(r"^status=(\d+) not_up=(.*)$", lines[-1])
        self.assertIsNotNone(m, result.stdout)
        return int(m.group(1)), m.group(2), lines[:-1], result.stderr

    def test_containers_that_run_and_did_not_restart(self):
        self.containers({"node-exporter": ["running/0"], "prometheus": ["running/3"], "grafana": ["running/0"]})
        self.assertEqual(self.stay_up(), (0, "", [], ""))
        inspects = [self.INSPECT + name for name in ("node-exporter", "prometheus", "grafana")]
        # Two reads of each container, the given time apart.
        self.assertEqual(self.box.calls("docker"), [self.PS % "monitoring-head"] + inspects + inspects)
        self.assertEqual(self.box.calls("sleep"), ["sleep 10"])
        self.assertEqual(self.box.calls("ss"), [])

    def test_a_container_that_is_left_out_is_not_read(self):
        # The Pushgateway's container of an earlier release, on a node
        # where the Pushgateway is off: whatever its state, the installer
        # removes it at its end.
        self.containers({"nginx": ["running/0"], "pushgateway": ["exited/0"]})
        result = self.bash('status=0\ncontainers_stay_up monitoring-head 10 pushgateway || status=$?\n'
                           'echo "status=${status} not_up=${CONTAINERS_NOT_UP}"\n')
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "status=0 not_up=\n", ""))
        self.assertEqual(self.box.calls("docker"), [self.PS % "monitoring-head", self.INSPECT + "nginx",
                                                    self.INSPECT + "nginx"])
        # Without the argument it is read, and reported.
        self.assertEqual(self.stay_up()[:2], (1, "pushgateway (status exited, 0 restarts in 10 s; nothing listens "
                                                 "on port 9091)"))

    def test_the_project_and_the_seconds(self):
        self.containers({"node-exporter": ["running/0"]}, project="monitoring-compute")
        self.assertEqual(self.stay_up("monitoring-compute", 3)[:2], (0, ""))
        self.assertEqual(self.box.calls("docker")[0], self.PS % "monitoring-compute")
        self.assertEqual(self.box.calls("sleep"), ["sleep 3"])

    def test_a_container_that_restarted_between_the_reads(self):
        # It runs at both reads: Docker had just started it again.
        self.containers({"node-exporter": ["running/3", "running/5"], "pushgateway": ["running/0"]})
        self.state("listeners", listener(9100, "node_exporter"))
        self.state("logs-node-exporter", BIND_ERROR)
        status, summary, out, err = self.stay_up()
        self.assertEqual((status, out), (1, []))
        self.assertEqual(summary, "node-exporter (status running, 2 restarts in 10 s; port 9100 is held by "
                                  "node_exporter[1234])")
        self.assertEqual(err, not_up("node-exporter", "running", 2)
                         + "[monitoring-install] Listeners on port 9100, which node-exporter needs:\n"
                         + listener(9100, "node_exporter")
                         + "[monitoring-install] The last 20 log lines of node-exporter:\n" + BIND_ERROR)
        self.assertEqual(self.box.calls("ss"), ["ss -Hltnp ( sport = :9100 )"])
        self.assertEqual([call for call in self.box.calls("docker") if call.startswith("docker logs")],
                         ["docker logs --tail 20 node-exporter"])

    def test_a_container_that_does_not_run(self):
        for state in ("exited/0", "created/0", "paused/0", "dead/1"):
            with self.subTest(state=state):
                status_text, count = state.split("/")
                self.containers({"node-exporter": ["running/" + count, state]})
                self.state("listeners", "")
                status, summary, _, err = self.stay_up()
                self.assertEqual(status, 1)
                self.assertEqual(summary, "node-exporter (status %s, 0 restarts in 10 s; nothing listens on port "
                                          "9100)" % status_text)
                self.assertEqual(err, not_up("node-exporter", status_text, 0)
                                 + "[monitoring-install] Nothing listens on port 9100, which node-exporter needs\n"
                                 + "[monitoring-install] The last 20 log lines of node-exporter:\n"
                                 + "the last log lines of node-exporter\n")

    def test_a_container_in_dockers_wait_whose_port_is_free_gets_the_time_of_that_wait(self):
        # After a start that failed, Docker waits before the next one, up
        # to 60 s, and the container has the status restarting meanwhile.
        # The process that held port 9100 is gone: the count doesn't move
        # between the two reads, and nothing listens on the port. Docker
        # starts the container 10 s later, and it stays up.
        self.containers({"node-exporter": ["restarting/12", "restarting/12", "restarting/12", "running/12"],
                         "pushgateway": ["running/0"]})
        self.state("listeners", "")
        status, summary, out, err = self.stay_up()
        self.assertEqual((status, summary, err), (0, "", ""))
        self.assertEqual(out, [
            "[monitoring-install] The container node-exporter is not running yet: Docker waits up to 60 s before it "
            "starts a container again whose earlier starts failed, and nothing listens on port 9100. Waiting for "
            "Docker to start it, up to 65 s",
            "[monitoring-install] Docker started the container node-exporter again, after 10 s"])
        # The two reads, 10 s apart; two reads of the wait, 5 s apart; and
        # the container that Docker started is read again 10 s later, as
        # any other.
        self.assertEqual(self.box.calls("sleep"), ["sleep 10", "sleep 5", "sleep 5", "sleep 10"])
        self.assertEqual(self.box.calls("docker").count(self.INSPECT + "node-exporter"), 5)
        self.assertEqual(self.box.calls("docker").count(self.INSPECT + "pushgateway"), 2)
        self.assertEqual(self.box.calls("ss"), ["ss -Hltnp ( sport = :9100 )"])
        self.assertEqual([call for call in self.box.calls("docker") if call.startswith("docker logs")], [])

    def test_a_container_without_a_port_gets_that_time_too(self):
        self.containers({"grafana": ["restarting/3", "restarting/3", "running/3"]})
        status, summary, out, err = self.stay_up(seconds=3)
        self.assertEqual((status, summary, err), (0, "", ""))
        self.assertEqual(out, [
            "[monitoring-install] The container grafana is not running yet: Docker waits up to 60 s before it "
            "starts a container again whose earlier starts failed. Waiting for Docker to start it, up to 65 s",
            "[monitoring-install] Docker started the container grafana again, after 5 s"])
        self.assertEqual(self.box.calls("sleep"), ["sleep 3", "sleep 5", "sleep 3"])
        self.assertEqual(self.box.calls("ss"), [])

    def test_a_container_that_fails_again_after_dockers_wait_is_reported(self):
        # Docker started it during the wait, and the start failed again:
        # the count has grown. One restart since the first read, 25 s ago.
        self.containers({"node-exporter": ["restarting/12", "restarting/12", "restarting/13"]})
        self.state("listeners", "")
        self.state("logs-node-exporter", BIND_ERROR)
        status, summary, out, err = self.stay_up()
        self.assertEqual(status, 1)
        self.assertEqual(summary, "node-exporter (status restarting, 1 restart in 25 s; nothing listens on port 9100)")
        self.assertEqual(len(out), 1, out)
        self.assertIn("Waiting for Docker to start it, up to 65 s", out[0])
        self.assertEqual(err, not_up("node-exporter", "restarting", 1, 25)
                         + "[monitoring-install] Nothing listens on port 9100, which node-exporter needs\n"
                         + "[monitoring-install] The last 20 log lines of node-exporter:\n" + BIND_ERROR)
        self.assertEqual(self.box.calls("sleep"), ["sleep 10", "sleep 5", "sleep 10"])

    def test_a_container_that_stops_after_dockers_start_is_reported(self):
        self.containers({"node-exporter": ["restarting/12", "restarting/12", "running/12", "restarting/13"]})
        self.state("listeners", "")
        status, summary, out, _ = self.stay_up()
        self.assertEqual(status, 1)
        self.assertEqual(summary, "node-exporter (status restarting, 1 restart in 25 s; nothing listens on port 9100)")
        self.assertEqual(out[1:], ["[monitoring-install] Docker started the container node-exporter again, after 5 s"])

    def test_a_container_in_dockers_wait_whose_port_is_held_is_reported_at_once(self):
        # Another process holds the port: the next start fails as the last
        # one did, so there is nothing to wait for.
        self.containers({"node-exporter": ["restarting/12", "restarting/12"]})
        self.state("listeners", listener(9100, "node_exporter"))
        status, summary, out, _ = self.stay_up()
        self.assertEqual((status, out), (1, []))
        self.assertEqual(summary, "node-exporter (status restarting, 0 restarts in 10 s; port 9100 is held by "
                                  "node_exporter[1234])")
        self.assertEqual(self.box.calls("sleep"), ["sleep 10"])

    def test_a_container_that_docker_does_not_start_again_is_reported(self):
        # Not what Docker does. If it happens, the message says that the
        # port is free and how long the installer waited.
        self.containers({"node-exporter": ["restarting/12"]})
        self.state("listeners", "")
        status, summary, out, err = self.stay_up()
        self.assertEqual(status, 1)
        self.assertEqual(summary, "node-exporter (status restarting, 0 restarts in 75 s; nothing listens on port "
                                  "9100, and Docker did not start the container again in 65 s)")
        self.assertEqual(len(out), 1, out)
        self.assertEqual(self.box.calls("sleep"), ["sleep 10"] + ["sleep 5"] * 13)
        self.assertEqual(self.box.calls("docker").count(self.INSPECT + "node-exporter"), 15)
        self.assertTrue(err.startswith(not_up("node-exporter", "restarting", 0, 75)), err)

    def test_one_container_waits_and_another_does_not_stay_up(self):
        # The one that restarts between the reads is reported, and the one
        # in Docker's wait still gets its time.
        self.containers({"node-exporter": ["restarting/12", "restarting/12", "running/12"],
                         "pushgateway": ["running/1", "running/3"]})
        self.state("listeners", "")
        status, summary, out, _ = self.stay_up()
        self.assertEqual(status, 1)
        self.assertEqual(summary, "pushgateway (status running, 2 restarts in 10 s; nothing listens on port 9091)")
        self.assertEqual(len(out), 2, out)
        self.assertEqual(self.box.calls("sleep"), ["sleep 10", "sleep 5", "sleep 10"])

    def test_one_restart(self):
        self.containers({"node-exporter": ["restarting/1", "restarting/2"]})
        self.state("listeners", "")
        _, summary, _, err = self.stay_up(seconds=3)
        self.assertEqual(summary, "node-exporter (status restarting, 1 restart in 3 s; nothing listens on port 9100)")
        self.assertIn(not_up("node-exporter", "restarting", 1, 3), err)

    def test_a_container_that_is_gone(self):
        for label, lines in (("at the second read", ["running/0", "gone"]), ("at both", ["gone"])):
            with self.subTest(gone=label):
                self.containers({"node-exporter": lines})
                self.state("listeners", "")
                status, summary, _, err = self.stay_up()
                self.assertEqual(status, 1)
                self.assertEqual(summary, "node-exporter (status missing, 0 restarts in 10 s; nothing listens on "
                                          "port 9100)")

    def test_the_port_of_each_container(self):
        ports = (("node-exporter", "( sport = :9100 )", "port 9100"), ("pushgateway", "( sport = :9091 )", "port 9091"),
                 ("cloudwatch-exporter", "( sport = :9106 )", "port 9106"),
                 ("nvidia-dcgm", "( sport = :9400 )", "port 9400"), ("prometheus", "( sport = :9090 )", "port 9090"),
                 ("nginx", "( sport = :80 or sport = :443 )", "ports 80 and 443"))
        for name, ss_filter, text in ports:
            with self.subTest(container=name):
                self.containers({name: ["exited/0"]})
                self.state("listeners", "")
                _, summary, _, err = self.stay_up()
                self.assertEqual(self.box.calls("ss"), ["ss -Hltnp " + ss_filter])
                self.assertEqual(summary, "%s (status exited, 0 restarts in 10 s; nothing listens on %s)"
                                 % (name, text))
                self.assertIn("[monitoring-install] Nothing listens on %s, which %s needs\n" % (text, name), err)

    def test_the_processes_that_hold_the_ports_of_nginx(self):
        self.containers({"nginx": ["restarting/2", "restarting/4"]})
        self.state("listeners", listener(80, "apache2") + listener(443, "apache2")
                   + 'LISTEN 0 511 [::]:80 [::]:* users:(("apache2",pid=1234,fd=6),("apache2",pid=77,fd=6))\n')
        _, summary, _, err = self.stay_up()
        self.assertEqual(summary, "nginx (status restarting, 2 restarts in 10 s; ports 80 and 443 are held by "
                                  "apache2[1234], apache2[77])")
        self.assertIn("[monitoring-install] Listeners on ports 80 and 443, which nginx needs:\n", err)

    def test_a_listener_that_names_no_process(self):
        self.containers({"node-exporter": ["restarting/1", "restarting/2"]})
        self.state("listeners", "LISTEN 0      4096               *:9100            *:*\n")
        self.assertEqual(self.stay_up()[1], "node-exporter (status restarting, 1 restart in 10 s; port 9100 is in "
                                            "use)")

    def test_a_container_without_a_port(self):
        # Grafana listens on a Unix socket.
        self.containers({"grafana": ["restarting/1", "restarting/3"]})
        status, summary, _, err = self.stay_up()
        self.assertEqual((status, summary), (1, "grafana (status restarting, 2 restarts in 10 s)"))
        self.assertEqual(err, not_up("grafana", "restarting", 2)
                         + "[monitoring-install] The last 20 log lines of grafana:\nthe last log lines of grafana\n")
        self.assertEqual(self.box.calls("ss"), [])

    def test_prometheus_under_a_memory_limit_names_the_limit(self):
        # At its limit the kernel stops Prometheus and Docker starts it
        # again, as when another process holds port 9090, and Prometheus
        # logs nothing: the entry names the limit too.
        for memory, mib in LIMITS:
            with self.subTest(memory=memory):
                self.containers({"prometheus": ["running/0", "restarting/2"], "nginx": ["running/0"]})
                self.state("memory-prometheus", "%d\n" % memory)
                self.state("listeners", "")
                status, summary, _, err = self.stay_up()
                self.assertEqual(status, 1)
                self.assertEqual(summary, "prometheus (status restarting, 2 restarts in 10 s; nothing listens on "
                                          "port 9090; %s)" % (AT_THE_LIMIT % mib))
                self.assertEqual(err, not_up("prometheus", "restarting", 2)
                                 + "[monitoring-install] Nothing listens on port 9090, which prometheus needs\n"
                                 + "[monitoring-install] The last 20 log lines of prometheus:\n"
                                 + "the last log lines of prometheus\n")
                self.assertEqual(self.box.calls("docker").count(MEMORY_CALL), 1)

    def test_prometheus_under_a_limit_next_to_a_listener_on_its_port(self):
        self.containers({"prometheus": ["restarting/1", "restarting/2"]})
        self.state("memory-prometheus", "67108864\n")
        self.state("listeners", listener(9090, "cockpit-ws"))
        self.assertEqual(self.stay_up()[1], "prometheus (status restarting, 1 restart in 10 s; port 9090 is held by "
                                            "cockpit-ws[1234]; %s)" % (AT_THE_LIMIT % 64))

    def test_prometheus_without_a_limit_keeps_its_entry(self):
        # A container without a limit, for which Docker gives 0, and a
        # Docker that gives no answer.
        for memory in ("0\n", None):
            with self.subTest(memory=memory):
                self.forget("memory-prometheus")
                if memory is not None:
                    self.state("memory-prometheus", memory)
                self.containers({"prometheus": ["restarting/1", "restarting/3"]})
                self.state("listeners", "")
                self.assertEqual(self.stay_up()[1], "prometheus (status restarting, 2 restarts in 10 s; nothing "
                                                    "listens on port 9090)")

    def test_only_prometheus_is_asked_for_its_limit(self):
        self.containers({"node-exporter": ["restarting/1", "restarting/2"], "prometheus": ["running/0"]})
        self.state("memory-prometheus", "67108864\n")
        self.state("listeners", "")
        self.assertEqual(self.stay_up()[1], "node-exporter (status restarting, 1 restart in 10 s; nothing listens on "
                                            "port 9100)")
        self.assertNotIn(MEMORY_CALL, self.box.calls("docker"))

    def test_every_container_that_does_not_stay_up_is_named(self):
        self.containers({"nginx": ["running/0"], "node-exporter": ["restarting/1", "restarting/2"],
                         "prometheus": ["running/0"], "pushgateway": ["running/0", "exited/0"]})
        self.state("listeners", "")
        status, summary, _, err = self.stay_up()
        self.assertEqual(status, 1)
        self.assertEqual(summary, "node-exporter (status restarting, 1 restart in 10 s; nothing listens on port "
                                  "9100), pushgateway (status exited, 0 restarts in 10 s; nothing listens on port "
                                  "9091)")
        self.assertNotIn("nginx", err)
        self.assertNotIn("prometheus", err)

    def test_ss_that_fails_is_no_listener(self):
        self.containers({"node-exporter": ["exited/0"]})
        self.assertEqual(self.stay_up()[1], "node-exporter (status exited, 0 restarts in 10 s; nothing listens on "
                                            "port 9100)")

    def test_a_project_without_containers(self):
        # Nothing to wait for.
        for label, listed in (("none listed", ""), ("empty lines", "\n\n"), ("docker ps fails", None)):
            with self.subTest(containers=label):
                self.forget("containers-monitoring-head")
                if listed is not None:
                    self.state("containers-monitoring-head", listed)
                self.assertEqual(self.stay_up(), (0, "", [], ""))
                self.assertEqual(self.box.calls("docker"), [self.PS % "monitoring-head"])
                self.assertEqual(self.box.calls("sleep"), [])

    def test_an_earlier_result_is_forgotten(self):
        self.containers({"node-exporter": ["running/0"]})
        result = self.bash('CONTAINERS_NOT_UP="left over"\ncontainers_stay_up monitoring-head 10\n'
                           'echo "not_up=${CONTAINERS_NOT_UP}"\n')
        self.assertEqual((result.returncode, result.stdout), (0, "not_up=\n"))


class ComposeUpComputeStayUpTest(CommonCase):
    """compose_up_compute after an up that succeeded: a container that
    doesn't stay up is a warning, in the output and in syslog, and the
    install of a compute node goes on."""

    WARN = ("These containers of the monitoring stack don't stay up: %s. The install goes on. Until they run, this "
            "node's metrics are missing, or come from the process that holds the port")
    UP = ["docker compose -f %s -p monitoring-compute config --images" % COMPUTE_YML, PS_COMPUTE,
          "docker compose -f %s -p monitoring-compute up -d" % COMPUTE_YML, COMPUTE_PS]
    INSPECT = "docker inspect -f {{.State.Status}}/{{.RestartCount}} node-exporter"

    def setUp(self):
        super().setUp()
        self.box.stub("docker", DOCKER_PS)
        self.box.stub("ss", SS)
        self.box.record("sleep", "logger")
        self.component_file = os.path.join(self.box.dir, "component")

    def up(self, states, compose_file=COMPUTE_YML, **env):
        self.state("containers-monitoring-compute", "".join(name + "\n" for name in states))
        for name, lines in states.items():
            self.state("state-" + name, "".join(line + "\n" for line in lines))
            self.state("logs-" + name, BIND_ERROR)
        env["MONITORING_COMPONENT_FILE"] = self.component_file
        result = self.bash('status=0\ncompose_up_compute "$2" || status=$?\necho "status=${status}"\n', compose_file,
                           env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_containers_that_stay_up(self):
        result = self.up({"node-exporter": ["running/0"]})
        self.assertEqual((result.stdout, result.stderr), ("status=0\n", ""))
        self.assertEqual(self.box.calls("docker"), self.UP + [self.INSPECT, self.INSPECT])
        self.assertEqual(self.box.calls("sleep"), ["sleep 3"])
        self.assertEqual(self.box.calls("logger"), [])

    def test_a_container_that_does_not_stay_up_is_a_warning(self):
        # An image that ships its own node_exporter holds port 9100.
        self.state("listeners", listener(9100, "node_exporter"))
        result = self.up({"node-exporter": ["restarting/1", "restarting/2"]})
        text = self.WARN % ("node-exporter (status restarting, 1 restart in 3 s; port 9100 is held by "
                            "node_exporter[1234])")
        # The exit status of the install doesn't change.
        self.assertEqual(result.stdout, "status=0\n")
        self.assertEqual(result.stderr, not_up("node-exporter", "restarting", 1, 3)
                         + "[monitoring-install] Listeners on port 9100, which node-exporter needs:\n"
                         + listener(9100, "node_exporter")
                         + "[monitoring-install] The last 20 log lines of node-exporter:\n" + BIND_ERROR
                         + "[monitoring-install][WARN] %s\n" % text)
        self.assertEqual(self.box.calls("logger"),
                         ["logger -t aws-parallelcluster-monitoring -p user.warning -- " + text])
        # No component failed: post-install.sh keeps no failure.
        self.assertEqual(q.read(self.component_file), "exporters\n")

    def test_the_gpu_exporter(self):
        self.state("listeners", "")
        result = self.up({"node-exporter": ["running/0"], "nvidia-dcgm": ["running/0", "exited/0"]}, COMPUTE_GPU_YML)
        text = self.WARN % "nvidia-dcgm (status exited, 0 restarts in 3 s; nothing listens on port 9400)"
        self.assertEqual(result.stdout, "status=0\n")
        self.assertIn("[monitoring-install][WARN] %s\n" % text, result.stderr)
        self.assertEqual(self.box.calls("logger"),
                         ["logger -t aws-parallelcluster-monitoring -p user.warning -- " + text])

    def test_offline_checks_the_containers_too(self):
        result = self.up({"node-exporter": ["restarting/1", "restarting/2"]}, MONITORING_OFFLINE="1")
        self.assertEqual(result.stdout, "status=0\n")
        self.assertEqual(self.box.calls("docker")[:2], [
            "docker compose -f %s -p monitoring-compute up -d --pull never" % COMPUTE_YML, COMPUTE_PS])
        self.assertEqual(len(self.box.calls("logger")), 1)

    def test_a_failing_logger_changes_nothing(self):
        self.box.stub("logger", FAILING)
        result = self.up({"node-exporter": ["restarting/1", "restarting/2"]})
        self.assertEqual(result.stdout, "status=0\n")
        self.assertIn("[monitoring-install][WARN] These containers of the monitoring stack don't stay up: ",
                      result.stderr)

    def test_no_check_after_an_up_that_failed(self):
        # The stub fails every compose call: the images can't be listed
        # either, which is one line, and Compose is then run.
        self.state("compose-status", "1\n")
        result = self.up({"node-exporter": ["restarting/1", "restarting/2"]})
        self.assertEqual(result.stdout.split("\n")[-2], "status=1")
        self.assertNotIn(COMPUTE_PS, self.box.calls("docker"))
        self.assertEqual(self.box.calls("sleep"), [])
        self.assertEqual(self.box.calls("logger"), [])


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
# body in the -o file, as when a transfer breaks off. With a fourth word in
# that file, an HTTP status, a proxy answers those requests itself, to the
# CONNECT that asks it for the connection: curl reports that as exit status
# 22, with the proxy's status in its message and in %{http_connect}, and
# 000 for the server's. Then the -o file gets $STUB/download. -w prints its
# format with %{http_code} and %{http_connect} expanded.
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
finish() { # finish <exit status> <HTTP status> [<the proxy's HTTP status>]
    wfmt="${wfmt//%\{http_code\}/$2}"
    printf '%s' "${wfmt//%\{http_connect\}/${3:-000}}"
    echo "${url} rc=$1" >> "${STUB}/curl.log"
    exit "$1"
}
n=0 status=7 code=000 connect=""
if [[ -e "${STUB}/failing" ]]; then read -r n status code connect < "${STUB}/failing"; fi
if [[ "$(grep -c . "${STUB}/curl.log" 2>/dev/null)" -lt "${n}" ]]; then
    if [[ "${status}" == 22 ]]; then
        echo "curl: (22) The requested URL returned error: ${connect:-${code}}" >&2
    else
        echo "curl: (${status}) no answer from the server (stub)" >&2
    fi
    if [[ -e "${STUB}/partial" ]]; then printf 'half of the fi' > "${out}"; fi
    finish "${status}" "${code}" "${connect}"
fi
cat "${STUB}/download" > "${out}"
finish 0 200
'''
NO_ANSWER = "curl: (%d) no answer from the server (stub)"
HTTP_ERROR = "curl: (22) The requested URL returned error: %d"
# What download makes of a status that a proxy answered itself.
PROXY_ERROR = "the proxy answered with HTTP status %d (" + HTTP_ERROR + ")"
# The end of its line for a status of a proxy that it doesn't try again.
NOT_AGAIN = ". Not tried again. The hosts that a proxy must allow are in 'Network requirements' of README.md"
# The scripts that install packages on Ubuntu.
APT_FILES = ("installer/common.sh", "installer/os/ubuntu.sh", "installer/install.sh",
             "parallelcluster-setup/build-custom-ami-component.sh")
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

    def download(self, failures=0, status=7, code="000", proxy_status=""):
        """The first requests fail with curl's exit status and, for 22, the
        HTTP status. With proxy_status, a proxy answers them itself, with
        that status. Returns (exit status, DOWNLOAD_ERROR, stderr)."""
        self.forget("curl.log", "curl-args.log", "sleep.log", "failing")
        if failures:
            self.state("failing", "%d %d %s %s\n" % (failures, status, code, proxy_status))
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
            "curl -fsSL --connect-timeout 15 --max-time 300 -o %s.part "
            "-w http_code=%%{http_code} http_connect=%%{http_connect} %s" % (self.file, self.URL)])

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

    def test_a_status_of_the_proxy_is_tried_again(self):
        # A proxy answers the CONNECT itself: curl exits 22 with no status
        # of the server (http_code=000) and the proxy's in http_connect.
        # Its 408, 429 and 5xx are what a later request can change, as a
        # server's are.
        for proxy_status in (408, 429, 500, 502, 503, 504):
            with self.subTest(proxy_status=proxy_status):
                error = PROXY_ERROR % (proxy_status, proxy_status)
                self.assertEqual(self.download(1, 22, "000", proxy_status),
                                 (0, error, retry_line(self.URL, error, 2, 5)))
                self.assertEqual(self.requests(), [self.URL + " rc=22", self.URL + " rc=0"])
                self.assertEqual(self.box.calls("sleep"), ["sleep 5"])
                self.assertEqual(q.read(self.file), "the file\n")

    def test_another_status_of_the_proxy_returns_1_at_once_with_the_address_and_the_status(self):
        # 403 from a proxy whose rules don't allow the host, 407 from one
        # that wants credentials. Not 2: the proxy's answer is not the
        # server's "no such address", which sends a caller to another one.
        for proxy_status in (400, 403, 407):
            with self.subTest(proxy_status=proxy_status):
                error = PROXY_ERROR % (proxy_status, proxy_status)
                self.assertEqual(self.download(9, 22, "000", proxy_status), (
                    1, error, "ERROR: could not download %s after 1 attempt: %s%s\n" % (self.URL, error, NOT_AGAIN)))
                self.assertEqual(self.requests(), [self.URL + " rc=22"])
                self.assertEqual(self.box.calls("sleep"), [])
                self.assertEqual(os.listdir(self.folder), [])

    def test_a_proxy_that_refuses_after_a_failure_names_both_attempts(self):
        # The first attempt gets no answer, and the proxy refuses the
        # second: the line counts both.
        self.state("failing", "9 22 000 403\n")
        self.box.stub("curl", CURL_SERVER.replace(
            'if [[ -e "${STUB}/failing" ]]; then read -r n status code connect < "${STUB}/failing"; fi',
            'if [[ -e "${STUB}/failing" ]]; then read -r n status code connect < "${STUB}/failing"; fi\n'
            'if [[ ! -s "${STUB}/curl.log" ]]; then status=7 code=000 connect=""; fi'))
        result = self.bash('status=0\ndownload "$2" "$3" || status=$?\necho "status=${status}"\n',
                           self.URL, self.file)
        error = PROXY_ERROR % (403, 403)
        self.assertEqual(result.stdout, "status=1\n")
        self.assertEqual(result.stderr, retry_line(self.URL, NO_ANSWER % 7, 2, 5)
                         + "ERROR: could not download %s after 2 attempts: %s%s\n" % (self.URL, error, NOT_AGAIN))
        self.assertEqual(self.requests(), [self.URL + " rc=7", self.URL + " rc=22"])

    def test_four_failures_return_1_with_the_error(self):
        for failures, status, code, proxy_status, error in (
                (4, 7, "000", "", NO_ANSWER % 7), (9, 28, "000", "", NO_ANSWER % 28),
                (9, 22, "503", "", HTTP_ERROR % 503), (9, 22, "000", 503, PROXY_ERROR % (503, 503))):
            with self.subTest(status=status, code=code, proxy_status=proxy_status):
                self.assertEqual(self.download(failures, status, code, proxy_status), (1, error, "".join(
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


# apt-get: records its arguments and DEBIAN_FRONTEND in $STUB/apt-get.log.
# The first N calls print $STUB/apt-error on stderr and exit with the
# status E, when $STUB/apt-failures holds "<N> <E>". Then it exits 0.
APT_GET = r'''#!/bin/bash
echo "apt-get $* [DEBIAN_FRONTEND=${DEBIAN_FRONTEND:-}]" >> "${STUB}/apt-get.log"
n=0 status=100
if [[ -e "${STUB}/apt-failures" ]]; then read -r n status < "${STUB}/apt-failures"; fi
echo "Reading package lists..."
if [[ "$(wc -l < "${STUB}/apt-get.log")" -le "${n}" ]]; then
    cat "${STUB}/apt-error" >&2
    exit "${status}"
fi
echo "Building dependency tree..."
'''
# What apt-get prints when another process holds the lock of the package
# lists, which apt-get update needs, and the lock of dpkg.
LISTS_LOCK = ("E: Could not get lock /var/lib/apt/lists/lock. It is held by process 1174 (apt-get)\n"
              "E: Unable to lock directory /var/lib/apt/lists/\n")
DPKG_LOCK = ("E: Could not get lock /var/lib/dpkg/lock-frontend. It is held by process 1611 (unattended-upgr)\n"
             "E: Unable to acquire the dpkg frontend lock (/var/lib/dpkg/lock-frontend), is another process using "
             "it?\n")
APT_OUT = "Reading package lists...\n"
APT_DONE = APT_OUT + "Building dependency tree...\n"


def apt_wait_line(command, lock):
    """What apt_get logs before it waits and tries again."""
    return ("[monitoring-install] apt-get %s: another apt or dpkg process holds a lock (%s); trying again in 10 s\n"
            % (command, lock.split("\n")[0][len("E: "):]))


class AptGetTest(CommonCase):
    """apt_get <arguments...>, with stubs of apt-get and sleep."""

    def setUp(self):
        super().setUp()
        self.box.stub("apt-get", APT_GET)
        self.box.record("sleep")

    def apt_get(self, *args, **failing):
        """failing: failures, error and status of the first apt-get calls.
        Returns (exit status, stdout without the status line, stderr)."""
        self.forget("apt-get.log", "sleep.log", "apt-failures", "apt-error")
        if failing:
            self.state("apt-failures", "%d %d\n" % (failing["failures"], failing.get("status", 100)))
            self.state("apt-error", failing["error"])
        result = self.bash('shift\nstatus=0\napt_get "$@" || status=$?\necho "status=${status}"\n', *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        m = re.search(r"^status=(\d+)\n\Z", result.stdout, re.M)
        self.assertIsNotNone(m, result.stdout)
        # The file that held apt-get's messages is gone.
        self.assertEqual(os.listdir(self.box.tmp), [])
        return int(m.group(1)), result.stdout[:m.start()], result.stderr

    def calls(self):
        return self.box.calls("apt-get")

    def test_it_waits_for_the_dpkg_lock_and_asks_nothing(self):
        # DPkg::Lock::Timeout makes apt-get install wait for dpkg's lock.
        self.assertEqual(self.apt_get("install", "-y", "docker-ce", "jq"), (0, APT_DONE, ""))
        self.assertEqual(self.calls(), ["apt-get -o DPkg::Lock::Timeout=600 install -y docker-ce jq "
                                        "[DEBIAN_FRONTEND=noninteractive]"])
        self.assertEqual(self.box.calls("sleep"), [])

    def test_update_waits_for_the_lock_of_the_package_lists(self):
        # apt-get update doesn't wait for it, whatever the timeout: it fails
        # at once, twice here, and the third call gets the lock.
        status, out, err = self.apt_get("update", failures=2, error=LISTS_LOCK)
        self.assertEqual(status, 0)
        self.assertEqual(out, (APT_OUT + apt_wait_line("update", LISTS_LOCK)) * 2 + APT_DONE)
        self.assertEqual(err, LISTS_LOCK * 2)
        self.assertEqual(self.calls(), ["apt-get -o DPkg::Lock::Timeout=600 update "
                                        "[DEBIAN_FRONTEND=noninteractive]"] * 3)
        self.assertEqual(self.box.calls("sleep"), ["sleep 10", "sleep 10"])

    def test_install_is_tried_again_when_its_own_wait_ended(self):
        status, out, err = self.apt_get("install", "-y", "jq", failures=1, error=DPKG_LOCK)
        self.assertEqual((status, err), (0, DPKG_LOCK))
        self.assertEqual(out, APT_OUT + apt_wait_line("install", DPKG_LOCK) + APT_DONE)
        self.assertEqual(len(self.calls()), 2)
        self.assertEqual(self.box.calls("sleep"), ["sleep 10"])

    def test_another_error_returns_at_once(self):
        for error, status in (("E: Unable to locate package nosuchpackage\n", 100),
                              ("E: Failed to fetch http://archive.ubuntu.com/ubuntu/dists/noble/InRelease\n", 100),
                              ("E: Sub-process /usr/bin/dpkg returned an error code (1)\n", 1)):
            with self.subTest(error=error):
                self.assertEqual(self.apt_get("install", "-y", "nosuchpackage", failures=9, error=error, status=status),
                                 (status, APT_OUT, error))
                self.assertEqual(len(self.calls()), 1)
                self.assertEqual(self.box.calls("sleep"), [])

    def test_a_lock_that_is_held_for_10_minutes_returns_the_error(self):
        status, out, err = self.apt_get("update", failures=999, error=LISTS_LOCK)
        self.assertEqual(status, 100)
        # 60 waits of 10 s, then one last call.
        self.assertEqual(len(self.calls()), 61)
        self.assertEqual(self.box.calls("sleep"), ["sleep 10"] * 60)
        self.assertEqual(out, (APT_OUT + apt_wait_line("update", LISTS_LOCK)) * 60 + APT_OUT)
        self.assertEqual(err, LISTS_LOCK * 61 + "[monitoring-install][WARN] apt-get update: another apt or dpkg "
                                                "process still holds a lock after 10 minutes\n")

    def test_no_script_of_the_installer_calls_apt_get_itself(self):
        # Each call that did was a boot that failed while another apt
        # process ran. apt_get's own call is the one in the function.
        for rel in APT_FILES:
            with self.subTest(file=rel):
                text = q.read(os.path.join(q.REPO, rel))
                if rel == "installer/common.sh":
                    text = text.replace(function_text(rel, "apt_get"), "")
                code = [line for line in text.split("\n") if not line.lstrip().startswith("#")]
                self.assertEqual([line for line in code if re.search(r"(^|[^\w-])apt-get\b", line)], [])
                if rel.startswith("installer/os/ubuntu"):
                    self.assertEqual(len([line for line in code if re.match(r"apt_get (update|install) ", line + " ")]),
                                     4)


# nvidia-ctk, on a node that has the NVIDIA Container Toolkit.
NVIDIA_CTK = '#!/bin/bash\necho "NVIDIA Container Toolkit CLI version 1.18.2"\necho "commit: stub"\n'
# A package manager that fails: records its arguments, and exits 1.
FAILING = '#!/bin/bash\necho "${0##*/} $*" >> "${STUB}/${0##*/}.log"\nexit 1\n'
NVIDIA = "https://nvidia.github.io/libnvidia-container"
TOOLKIT_INSTALL = "[monitoring-install] Installing nvidia-container-toolkit\n"


class NvidiaToolkitTest(CommonCase):
    """install_nvidia_container_toolkit, with stubs of curl, the package
    managers and sleep. Its repository files go to a temp root."""

    def setUp(self):
        super().setUp()
        self.box.relocate(["installer/common.sh"], ["/etc/yum.repos.d", "/usr/share/keyrings",
                                                    "/etc/apt/sources.list.d"])
        self.box.stub("curl", CURL_SERVER)
        self.box.stub("apt-get", APT_GET)
        self.box.record("sleep", "dnf", "yum")
        self.state("download", "deb https://nvidia.github.io/libnvidia-container/stable/deb/$(ARCH) /\n")
        self.repo = self.box.path("/etc/yum.repos.d/nvidia-container-toolkit.repo")
        self.keyring = self.box.path("/usr/share/keyrings/nvidia-container-toolkit-keyring.asc")
        self.list = self.box.path("/etc/apt/sources.list.d/nvidia-container-toolkit.list")
        for path in (self.repo, self.keyring, self.list):
            os.makedirs(os.path.dirname(path))

    def install(self, os_id):
        result = self.bash('OS_ID="$2"\ninstall_nvidia_container_toolkit\n', os_id, tree=self.box.tree)
        self.assertEqual(os.listdir(self.box.tmp), [])
        return result

    def package_calls(self):
        return self.box.calls("dnf") + self.box.calls("yum") + self.box.calls("apt-get")

    def needs_a_node_without_the_toolkit(self):
        result = self.box.run(["bash", "-c", "command -v nvidia-ctk"])
        if result.returncode == 0:
            self.skipTest("this machine has nvidia-ctk: %s" % result.stdout.strip())

    def test_a_node_that_has_the_toolkit_installs_nothing(self):
        # A GPU AMI, or an earlier boot: no download and no package manager,
        # on any operating system, and the node keeps the version it has.
        self.box.stub("nvidia-ctk", NVIDIA_CTK)
        for os_id in ("amzn", "rhel", "rocky", "ubuntu"):
            with self.subTest(os=os_id):
                result = self.install(os_id)
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                self.assertEqual(result.stdout, "[monitoring-install] nvidia-container-toolkit is already installed "
                                                "(NVIDIA Container Toolkit CLI version 1.18.2): not installing it "
                                                "again\n")
                self.assertEqual(self.box.calls("curl") + self.package_calls(), [])

    def test_enterprise_linux_and_amazon_linux(self):
        self.needs_a_node_without_the_toolkit()
        for os_id in ("amzn", "rhel", "rocky", "almalinux", "centos"):
            with self.subTest(os=os_id):
                self.forget("curl.log", "dnf.log")
                result = self.install(os_id)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, TOOLKIT_INSTALL, ""))
                self.assertEqual(self.box.calls("curl"), [NVIDIA + "/stable/rpm/nvidia-container-toolkit.repo rc=0"])
                self.assertEqual(q.read(self.repo), q.read(os.path.join(self.box.state, "download")))
                self.assertEqual(self.package_calls(), ["dnf -y install nvidia-container-toolkit"])

    def test_yum_where_dnf_fails(self):
        # Amazon Linux 2 has no dnf.
        self.needs_a_node_without_the_toolkit()
        self.box.stub("dnf", FAILING)
        result = self.install("amzn")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.package_calls(), ["dnf -y install nvidia-container-toolkit",
                                                "yum -y install nvidia-container-toolkit"])

    def test_ubuntu(self):
        self.needs_a_node_without_the_toolkit()
        result = self.install("ubuntu")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(self.box.calls("curl"), [NVIDIA + "/gpgkey rc=0",
                                                  NVIDIA + "/stable/deb/nvidia-container-toolkit.list rc=0"])
        self.assertEqual(q.read(self.keyring), q.read(os.path.join(self.box.state, "download")))
        # NVIDIA's list, with the key that signs it.
        self.assertEqual(q.read(self.list), "deb [signed-by=%s] https://nvidia.github.io/libnvidia-container/stable/"
                                            "deb/$(ARCH) /\n" % self.keyring)
        # Both calls wait for the apt and dpkg locks (apt_get).
        self.assertEqual(self.package_calls(), [
            "apt-get -o DPkg::Lock::Timeout=600 update [DEBIAN_FRONTEND=noninteractive]",
            "apt-get -o DPkg::Lock::Timeout=600 install -y nvidia-container-toolkit [DEBIAN_FRONTEND=noninteractive]"])

    def test_ubuntu_waits_for_the_lock_of_the_package_lists(self):
        self.needs_a_node_without_the_toolkit()
        self.state("apt-failures", "1 100\n")
        self.state("apt-error", LISTS_LOCK)
        result = self.install("ubuntu")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(apt_wait_line("update", LISTS_LOCK), result.stdout)
        self.assertEqual(self.box.calls("sleep"), ["sleep 10"])
        self.assertEqual(len(self.package_calls()), 3)

    def test_a_download_that_keeps_failing_dies_before_any_package_manager(self):
        self.needs_a_node_without_the_toolkit()
        self.state("failing", "99 7 000\n")
        for os_id, url in (("amzn", NVIDIA + "/stable/rpm/nvidia-container-toolkit.repo"),
                           ("ubuntu", NVIDIA + "/gpgkey")):
            with self.subTest(os=os_id):
                self.forget("curl.log")
                result = self.install(os_id)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr.split("\n")[-3:], [
                    "ERROR: could not download %s after 4 attempts: %s" % (url, NO_ANSWER % 7),
                    "[monitoring-install][ERROR] Could not download %s for the NVIDIA Container Toolkit: %s"
                    % (url, NO_ANSWER % 7), ""])
                self.assertEqual(self.package_calls(), [])
                self.assertEqual([path for path in (self.repo, self.keyring, self.list) if os.path.exists(path)], [])

    def test_another_operating_system_is_skipped_with_a_warning(self):
        self.needs_a_node_without_the_toolkit()
        result = self.install("sles")
        self.assertEqual((result.returncode, result.stdout), (0, ""))
        self.assertEqual(result.stderr, "[monitoring-install][WARN] No NVIDIA toolkit install path for OS 'sles', "
                                        "skipping\n")
        self.assertEqual(self.box.calls("curl") + self.package_calls(), [])


# usermod: records its arguments. With $STUB/usermod-error it prints that
# file on stderr and exits 6, as for a user that doesn't exist.
USERMOD = r'''#!/bin/bash
echo "usermod $*" >> "${STUB}/usermod.log"
[[ -e "${STUB}/usermod-error" ]] || exit 0
cat "${STUB}/usermod-error" >&2
exit 6
'''


class DockerGroupTest(CommonCase):
    """add_user_to_docker_group, with a stub usermod."""

    def setUp(self):
        super().setUp()
        self.box.stub("usermod", USERMOD)

    def add(self, user):
        return self.bash('PLATFORM_USER="$2"\nadd_user_to_docker_group\necho "went on"\n', user,
                         options=["-e"])

    def test_the_user_is_added(self):
        result = self.add("rocky")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "went on\n", ""))
        self.assertEqual(self.box.calls("usermod"), ["usermod -a -G docker rocky"])

    def test_a_failure_warns_and_the_install_goes_on(self):
        for error in ("usermod: user 'ec2-user' does not exist\n", "usermod: group 'docker' does not exist\n"):
            with self.subTest(error=error):
                self.state("usermod-error", error)
                result = self.add("ec2-user")
                self.assertEqual((result.returncode, result.stdout), (0, "went on\n"))
                self.assertEqual(result.stderr, "[monitoring-install][WARN] Could not add ec2-user to the docker "
                                                "group (%s): that user needs sudo to run docker. The monitoring "
                                                "stack doesn't need it\n" % error.strip())


PROXY = "http://proxy.example.com:3128"
OTHER_PROXY = "http://other.example.com:8080"
THREE_HOSTS = "localhost,127.0.0.1,169.254.169.254"
PROXY_NAMES = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "NO_PROXY", "no_proxy")
# A proxy that needs credentials, which the installer neither saves nor
# passes on, and its password.
PROXY_PASSWORD = "secret"
PROXY_WITH_PASSWORD = "http://user:%s@proxy.example.com:3128" % PROXY_PASSWORD
# After monitoring_proxy: the proxy that the installer knows, then the proxy
# variables that its commands get, and two that the saved file must not set.
SHOW_PROXY = ('MONITORING_ETC_DIR="$2"\nmonitoring_proxy\n{ set +x; } 2>/dev/null\n'
              'echo "known=${MONITORING_PROXY:-}"\n'
              "{ env | grep -E '^(HTTPS?_PROXY|https?_proxy|NO_PROXY|no_proxy|EXTRA|INJECTED)=' || true; }"
              " | LC_ALL=C sort\n")
QUIET_PROXY = 'MONITORING_ETC_DIR="$2"\nmonitoring_proxy\necho after\n'
WITH_CREDENTIALS = ("[monitoring-install][WARN] %s holds a proxy address with a user name or a password. Such an "
                    "address is not saved in %s and not given to the Docker daemon or to the monitoring stack, where "
                    "local accounts could read it. The environment stays as it is, so this install uses it for its "
                    "own downloads\n")
ANOTHER_FORM = ("[monitoring-install][WARN] %s is not a proxy address of the form http://<host>[:<port>] or "
                "https://<host>[:<port>]. It is not saved in %s and not given to the Docker daemon or to the "
                "monitoring stack. The environment stays as it is, so this install uses it for its own downloads\n")


def proxy_values(proxy=PROXY, no_proxy=THREE_HOSTS, http=None):
    """The six proxy variables, by name. http: the proxy for http://
    addresses, when it is another one."""
    return dict(zip(PROXY_NAMES, (proxy, proxy, http or proxy, http or proxy, no_proxy, no_proxy)))


def proxy_env(proxy=PROXY, no_proxy=THREE_HOSTS, http=None):
    """proxy.env as monitoring_proxy saves it."""
    values = proxy_values(proxy, no_proxy, http)
    return "".join("%s=%s\n" % (name, values[name]) for name in PROXY_NAMES)


class ProxyTest(CommonCase):
    """monitoring_proxy, with MONITORING_ETC_DIR in the sandbox."""

    def setUp(self):
        super().setUp()
        self.etc = os.path.join(self.box.dir, "etc")
        self.file = os.path.join(self.etc, "proxy.env")

    def proxy(self, **env):
        """Returns (the result, the installer's lines on stdout, the proxy
        that it knows, the proxy variables that its commands get)."""
        result = self.bash(SHOW_PROXY, self.etc, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.split("\n")[:-1]
        at = [i for i, line in enumerate(lines) if line.startswith("known=")]
        self.assertEqual(len(at), 1, result.stdout)
        exported = dict(line.split("=", 1) for line in lines[at[0] + 1:])
        return result, lines[:at[0]], lines[at[0]][len("known="):], exported

    def line(self, source, proxy=PROXY, no_proxy=THREE_HOSTS, http=None):
        """The line that names the proxy and where it comes from."""
        also = ", and %s for http:// addresses" % http if http else ""
        return "[monitoring-install] Proxy: %s%s (%s). No proxy for: %s" % (proxy, also, source, no_proxy)

    def from_environment(self, name="HTTPS_PROXY"):
        return "from %s in the environment, saved in %s" % (name, self.file)

    def saved(self):
        return "saved by an earlier run in %s" % self.file

    def test_the_proxy_of_the_environment_is_exported_and_saved(self):
        result, log, known, env = self.proxy(HTTPS_PROXY=PROXY)
        self.assertEqual(result.stderr, "")
        self.assertEqual(log, [self.line(self.from_environment())])
        self.assertEqual((known, env), (PROXY, proxy_values()))
        self.assertEqual(q.read(self.file), proxy_env())
        # Compose and systemd read it for containers and units, and it
        # holds no secret.
        self.assertEqual(stat.S_IMODE(os.stat(self.file).st_mode), 0o644)
        self.assertEqual(os.listdir(self.etc), ["proxy.env"])
        self.assertEqual(stat.S_IMODE(os.stat(self.etc).st_mode), 0o755)

    def test_the_environment_wins_over_the_saved_proxy_and_replaces_it(self):
        self.box.write(self.file, proxy_env(OTHER_PROXY, "10.0.0.12," + THREE_HOSTS))
        _, log, known, env = self.proxy(HTTPS_PROXY=PROXY)
        self.assertEqual((log, known, env), ([self.line(self.from_environment())], PROXY, proxy_values()))
        self.assertEqual(q.read(self.file), proxy_env())

    def test_a_later_run_without_it_uses_the_saved_one(self):
        # sudo and Systems Manager drop the environment of the first boot.
        no_proxy = "10.0.0.11," + THREE_HOSTS
        self.proxy(HTTPS_PROXY=PROXY, NO_PROXY="10.0.0.11")
        first = os.stat(self.file)
        result, log, known, env = self.proxy()
        self.assertEqual(result.stderr, "")
        self.assertEqual(log, [self.line(self.saved(), no_proxy=no_proxy)])
        self.assertEqual((known, env), (PROXY, proxy_values(no_proxy=no_proxy)))
        # The file is as the first run left it, and not written again.
        self.assertEqual(q.read(self.file), proxy_env(no_proxy=no_proxy))
        again = os.stat(self.file)
        self.assertEqual((again.st_ino, again.st_mtime_ns), (first.st_ino, first.st_mtime_ns))

    def test_the_file_is_written_only_when_it_changed(self):
        self.proxy(HTTPS_PROXY=PROXY)
        first = os.stat(self.file)
        self.proxy(HTTPS_PROXY=PROXY)
        again = os.stat(self.file)
        self.assertEqual((again.st_ino, again.st_mtime_ns), (first.st_ino, first.st_mtime_ns))
        # Another value: a new file takes its place, through a temporary
        # file, which is gone.
        self.proxy(HTTPS_PROXY=PROXY, NO_PROXY="10.0.0.11")
        self.assertNotEqual(os.stat(self.file).st_ino, first.st_ino)
        self.assertEqual(q.read(self.file), proxy_env(no_proxy="10.0.0.11," + THREE_HOSTS))
        self.assertEqual(os.listdir(self.etc), ["proxy.env"])
        # Another mode: the containers' and the units' file is 0644 again.
        os.chmod(self.file, 0o600)
        self.proxy(HTTPS_PROXY=PROXY, NO_PROXY="10.0.0.11")
        self.assertEqual(stat.S_IMODE(os.stat(self.file).st_mode), 0o644)

    def test_no_proxy_gets_the_three_hosts_once(self):
        # The installer's own requests to the stack and to the instance
        # metadata service must stay direct.
        cases = (
            (None, THREE_HOSTS),
            ("", THREE_HOSTS),
            ("10.0.0.11", "10.0.0.11," + THREE_HOSTS),
            # What ParallelCluster sets for a cluster with a proxy.
            (THREE_HOSTS, THREE_HOSTS),
            ("169.254.169.254,.example.com", "169.254.169.254,.example.com,localhost,127.0.0.1"),
            ("127.0.0.1,192.0.2.0/24,localhost", "127.0.0.1,192.0.2.0/24,localhost,169.254.169.254"),
            # Spaces, empty entries and an entry that is there twice.
            ("localhost, 10.0.0.11 ,,10.0.0.11", "localhost,10.0.0.11,127.0.0.1,169.254.169.254"),
            ("*.example.com,[2001:db8::10],example.com:8443",
             "*.example.com,[2001:db8::10],example.com:8443," + THREE_HOSTS),
        )
        for given, want in cases:
            with self.subTest(NO_PROXY=given):
                env = {"HTTPS_PROXY": PROXY}
                if given is not None:
                    env["NO_PROXY"] = given
                result, log, _, got = self.proxy(**env)
                self.assertEqual(result.stderr, "")
                self.assertEqual(got, proxy_values(no_proxy=want))
                self.assertEqual(q.read(self.file), proxy_env(no_proxy=want))
                self.assertEqual(log, [self.line(self.from_environment(), no_proxy=want)])

    def test_entries_of_no_proxy_that_are_no_hosts_are_left_out(self):
        # The file is an environment file of Compose and of systemd: a
        # quote, a space or a $ in it would change what they read.
        result, log, _, env = self.proxy(HTTPS_PROXY=PROXY,
                                         NO_PROXY='10.0.0.11,"quoted",$(id),10.0.0.12;10.0.0.13,ok.example.com')
        want = "10.0.0.11,ok.example.com," + THREE_HOSTS
        self.assertEqual(result.stderr, "[monitoring-install][WARN] NO_PROXY: left out 3 of its entries, which hold "
                                        "characters other than letters, digits and . : * / _ - [ ]\n")
        self.assertEqual((log, env), ([self.line(self.from_environment(), no_proxy=want)],
                                      proxy_values(no_proxy=want)))
        self.assertEqual(q.read(self.file), proxy_env(no_proxy=want))

    def test_the_lowercase_names_are_read_too(self):
        no_proxy = "10.0.0.11," + THREE_HOSTS
        _, log, known, env = self.proxy(https_proxy=PROXY, http_proxy=OTHER_PROXY, no_proxy="10.0.0.11")
        self.assertEqual(log, [self.line(self.from_environment("https_proxy"), no_proxy=no_proxy, http=OTHER_PROXY)])
        self.assertEqual((known, env), (PROXY, proxy_values(no_proxy=no_proxy, http=OTHER_PROXY)))
        self.assertEqual(q.read(self.file), proxy_env(no_proxy=no_proxy, http=OTHER_PROXY))

    def test_the_uppercase_names_win(self):
        _, _, known, env = self.proxy(HTTPS_PROXY=PROXY, https_proxy=OTHER_PROXY, NO_PROXY="10.0.0.11",
                                      no_proxy="10.0.0.12")
        self.assertEqual((known, env), (PROXY, proxy_values(no_proxy="10.0.0.11," + THREE_HOSTS)))

    def test_http_proxy_is_the_environments_own_or_the_https_proxy(self):
        # cloudwatch-exporter reads HTTP_PROXY for its calls to AWS.
        _, log, _, env = self.proxy(HTTPS_PROXY=PROXY, HTTP_PROXY=OTHER_PROXY)
        self.assertEqual(env, proxy_values(http=OTHER_PROXY))
        self.assertEqual(q.read(self.file), proxy_env(http=OTHER_PROXY))
        self.assertEqual(log, [self.line(self.from_environment(), http=OTHER_PROXY)])
        # The same proxy for both: the line names it once.
        _, log, _, env = self.proxy(HTTPS_PROXY=PROXY, HTTP_PROXY=PROXY)
        self.assertEqual((log, env), ([self.line(self.from_environment())], proxy_values()))
        self.assertEqual(q.read(self.file), proxy_env())

    def test_an_http_proxy_with_credentials_is_not_saved_either(self):
        for name in ("HTTP_PROXY", "http_proxy"):
            with self.subTest(variable=name):
                result, log, known, env = self.proxy(**{"HTTPS_PROXY": PROXY, name: PROXY_WITH_PASSWORD})
                self.assertEqual(result.stderr, (
                    "[monitoring-install][WARN] %s is not an address that can be saved: it holds a user name or a "
                    "password, or has another form than http://<host>[:<port>]. The monitoring stack gets %s for "
                    "http:// addresses too. The environment's %s stays as it is\n" % (name, PROXY, name)))
                self.assertEqual((log, known), ([self.line(self.from_environment())], PROXY))
                self.assertEqual(q.read(self.file), proxy_env())
                # The installer's own commands keep what the environment has.
                want = dict(proxy_values(), **{name: PROXY_WITH_PASSWORD})
                del want["http_proxy" if name == "HTTP_PROXY" else "HTTP_PROXY"]
                self.assertEqual(env, want)
                self.assertNotIn(PROXY_PASSWORD, "\n".join(log) + result.stderr)

    def test_what_is_accepted(self):
        for given, proxy in ((PROXY, PROXY), ("https://proxy.example.com", "https://proxy.example.com"),
                             ("http://10.0.0.10:3128", "http://10.0.0.10:3128"),
                             ("http://[2001:db8::10]:3128", "http://[2001:db8::10]:3128"),
                             ("http://proxy:8080", "http://proxy:8080"), ("http://p", "http://p"),
                             # A slash at the end is not part of the address.
                             (PROXY + "/", PROXY)):
            with self.subTest(HTTPS_PROXY=given):
                result, log, known, env = self.proxy(HTTPS_PROXY=given)
                self.assertEqual(result.stderr, "")
                self.assertEqual((log, known, env), ([self.line(self.from_environment(), proxy=proxy)], proxy,
                                                     proxy_values(proxy)))
                self.assertEqual(q.read(self.file), proxy_env(proxy))

    def test_an_address_with_a_user_name_or_a_password_warns_and_saves_nothing(self):
        # Every place it would go is readable by local accounts: the saved
        # file, the Docker daemon's unit and the containers' environment.
        for value in (PROXY_WITH_PASSWORD, "http://user@proxy.example.com:3128",
                      "https://user:%s@proxy.example.com" % PROXY_PASSWORD,
                      "http://:%s@proxy.example.com:3128" % PROXY_PASSWORD):
            for name in ("HTTPS_PROXY", "https_proxy"):
                with self.subTest(variable=name, value=value):
                    result, log, known, env = self.proxy(**{name: value, "NO_PROXY": "10.0.0.11"})
                    self.assertEqual(result.stderr, WITH_CREDENTIALS % (name, self.file))
                    self.assertEqual((log, known), ([], ""))
                    # The environment is as it was.
                    self.assertEqual(env, {name: value, "NO_PROXY": "10.0.0.11"})
                    self.assertFalse(os.path.exists(self.etc))

    def test_an_address_with_credentials_leaves_the_saved_proxy_as_it_is(self):
        self.box.write(self.file, proxy_env(OTHER_PROXY))
        before = os.stat(self.file)
        result, log, known, env = self.proxy(HTTPS_PROXY=PROXY_WITH_PASSWORD)
        self.assertEqual(result.stderr, WITH_CREDENTIALS % ("HTTPS_PROXY", self.file))
        self.assertEqual((log, known, env), ([], "", {"HTTPS_PROXY": PROXY_WITH_PASSWORD}))
        self.assertEqual(q.read(self.file), proxy_env(OTHER_PROXY))
        self.assertEqual(os.stat(self.file).st_ino, before.st_ino)

    def test_the_address_stays_out_of_the_shell_trace(self):
        # post-install.sh runs the installer under bash -x. The trace goes
        # to the install log and, on ParallelCluster, to CloudWatch Logs.
        result = self.bash(QUIET_PROXY, self.etc, env={"HTTPS_PROXY": PROXY_WITH_PASSWORD}, options=["-x"])
        self.assertEqual((result.returncode, result.stdout), (0, "after\n"))
        self.assertNotIn(PROXY_PASSWORD, result.stderr)
        self.assertIn("\n+ monitoring_proxy\n", result.stderr)
        self.assertIn(WITH_CREDENTIALS % ("HTTPS_PROXY", self.file), result.stderr)
        # The trace is on again after the function.
        self.assertTrue(result.stderr.endswith("\n+ echo after\n"), result.stderr[-300:])

    def test_without_the_suspension_the_trace_would_hold_the_address(self):
        # The control: bash -x does print the address of a function that
        # runs traced.
        result = self.bash("xtrace_suspend() { :; }\n" + QUIET_PROXY, self.etc,
                           env={"HTTPS_PROXY": PROXY_WITH_PASSWORD}, options=["-x"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(PROXY_WITH_PASSWORD, result.stderr)

    def test_an_address_of_another_form_warns_and_saves_nothing(self):
        for value in ("proxy.example.com:3128", "socks5://proxy.example.com:1080", "ftp://proxy.example.com",
                      "HTTP://proxy.example.com:3128", "http://proxy.example.com:3128/path",
                      "http://proxy.example.com:3128//", "http://proxy.example.com:3128?x=1", "http://",
                      "http://:3128", "http://-proxy.example.com", "http://proxy example.com:3128",
                      "http://proxy.example.com:port", "http://proxy.example.com:3128;id", "http://$(id):3128",
                      " " + PROXY, PROXY + "\nHTTP_PROXY=http://other.example.com:8080"):
            with self.subTest(HTTPS_PROXY=value):
                result, log, known, env = self.proxy(HTTPS_PROXY=value)
                self.assertEqual(result.stderr, ANOTHER_FORM % ("HTTPS_PROXY", self.file))
                self.assertEqual((log, known), ([], ""))
                self.assertFalse(os.path.exists(self.etc))

    def test_a_saved_file_with_another_line_is_read_for_its_six_names_only(self):
        # The file is never sourced: no other variable, and no command.
        marker = os.path.join(self.box.dir, "marker")
        no_proxy = "10.0.0.11," + THREE_HOSTS
        self.box.write(self.file, "# the proxy of this cluster\n" + proxy_env(no_proxy=no_proxy)
                       + "EXTRA=1\nexport INJECTED=1\nPATH=/nonexistent\n"
                       "$(touch %s)\n`touch %s`\ntouch %s\n" % (marker, marker, marker))
        result, log, known, env = self.proxy()
        self.assertEqual(result.stderr, "")
        self.assertEqual((log, known, env), ([self.line(self.saved(), no_proxy=no_proxy)], PROXY,
                                             proxy_values(no_proxy=no_proxy)))
        self.assertFalse(os.path.exists(marker))
        # A run with a proxy leaves the six lines, and nothing else.
        self.assertEqual(q.read(self.file), proxy_env(no_proxy=no_proxy))

    def test_a_saved_file_is_completed(self):
        # A file that someone shortened: the hosts that must stay direct
        # are back, for this run and for the containers and the units.
        cases = (("HTTPS_PROXY=%s\n" % PROXY, proxy_values()),
                 ("https_proxy=%s\nno_proxy=10.0.0.11\n" % PROXY, proxy_values(no_proxy="10.0.0.11," + THREE_HOSTS)),
                 ("https_proxy=%s\nHTTPS_PROXY=%s\nHTTP_PROXY=%s" % (OTHER_PROXY, PROXY, OTHER_PROXY),
                  proxy_values(http=OTHER_PROXY)),
                 # An HTTP proxy that is no address of the form: the HTTPS
                 # proxy takes its place.
                 ("HTTPS_PROXY=%s\nHTTP_PROXY=%s\n" % (PROXY, PROXY_WITH_PASSWORD), proxy_values()))
        for text, want in cases:
            with self.subTest(saved=text):
                self.box.write(self.file, text)
                result, _, known, env = self.proxy()
                self.assertEqual((result.stderr, known, env), ("", PROXY, want))
                self.assertEqual(q.read(self.file), "".join("%s=%s\n" % (name, want[name]) for name in PROXY_NAMES))
                self.assertNotIn(PROXY_PASSWORD, result.stdout)

    def test_a_saved_file_without_a_valid_https_proxy_is_ignored(self):
        for text in ("HTTPS_PROXY=%s\n" % PROXY_WITH_PASSWORD, "HTTPS_PROXY=proxy.example.com:3128\n",
                     "HTTP_PROXY=%s\nNO_PROXY=10.0.0.11\n" % PROXY, "HTTPS_PROXY=\n", "no proxy\n"):
            with self.subTest(saved=text):
                self.box.write(self.file, text)
                result, log, known, env = self.proxy()
                self.assertEqual(result.stderr, "[monitoring-install][WARN] Ignoring %s: no valid HTTPS_PROXY "
                                                "line\n" % self.file)
                self.assertEqual((log, known, env), ([], "", {}))
                self.assertEqual(q.read(self.file), text)
                self.assertNotIn(PROXY_PASSWORD, result.stdout + result.stderr)

    def test_an_empty_saved_file_is_no_proxy(self):
        # What a head or login node without a proxy has: Compose refuses an
        # env_file that doesn't exist. Also a file that someone emptied to
        # stop using a proxy, with or without a comment.
        for text in ("", "\n", "# no proxy\n\n  # since the NAT gateway\n"):
            with self.subTest(saved=text):
                self.box.write(self.file, text)
                result, log, known, env = self.proxy()
                self.assertEqual((result.stderr, log, known, env), ("", [], "", {}))
                self.assertEqual(q.read(self.file), text)

    def test_without_a_proxy_nothing_changes(self):
        for env in ({}, {"NO_PROXY": "10.0.0.11"}, {"HTTP_PROXY": PROXY, "no_proxy": "10.0.0.11"},
                    {"HTTPS_PROXY": "", "https_proxy": ""}):
            with self.subTest(environment=env):
                result, log, known, got = self.proxy(**env)
                self.assertEqual((result.stderr, log, known, got), ("", [], "", env))
                self.assertFalse(os.path.exists(self.etc))

    def test_the_source_that_post_install_names(self):
        # post-install.sh sets the same variables for --proxy=URL and for
        # the proxy that it read from the saved file, and says which.
        _, log, _, _ = self.proxy(HTTPS_PROXY=PROXY, MONITORING_PROXY_SOURCE="option")
        self.assertEqual(log, [self.line("from --proxy, saved in %s" % self.file)])
        _, log, _, _ = self.proxy(HTTPS_PROXY=PROXY, MONITORING_PROXY_SOURCE="saved")
        self.assertEqual(log, [self.line(self.saved())])
        _, log, _, _ = self.proxy(HTTPS_PROXY=PROXY, MONITORING_PROXY_SOURCE="anything else")
        self.assertEqual(log, [self.line(self.from_environment())])

    def test_a_proxy_that_cannot_be_saved_warns_and_is_used_for_this_run(self):
        # A file where the directory would be.
        self.box.write(self.etc, "")
        result, log, known, env = self.proxy(HTTPS_PROXY=PROXY)
        self.assertIn("[monitoring-install][WARN] Could not save the proxy to %s: later runs of the installer and "
                      "the monitoring stack don't have it\n" % self.file, result.stderr)
        self.assertEqual(log, [self.line("from HTTPS_PROXY in the environment")])
        self.assertEqual((known, env), (PROXY, proxy_values()))

    def test_post_install_has_the_same_patterns(self):
        # post-install.sh checks --proxy=URL and the saved file before the
        # tree, and installer/common.sh with it, is there.
        common, post_install = q.read(COMMON_SH), q.read(POST_INSTALL)
        for name, variable in (("MONITORING_PROXY_RE", "proxy_re"), ("MONITORING_NO_PROXY_RE", "no_proxy_re")):
            with self.subTest(pattern=name):
                here = re.findall(r"^readonly %s='([^']+)'$" % name, common, re.M)
                there = re.findall(r"^%s='([^']+)'$" % variable, post_install, re.M)
                self.assertEqual(len(here), 1)
                self.assertEqual(there, here)

    def test_install_sh_calls_it_before_its_first_request(self):
        # detect_platform asks the instance metadata service, with curl:
        # NO_PROXY must hold its address by then.
        lines = [line.strip() for line in q.read(INSTALL_SH).split("\n")]
        call = lines.index("monitoring_proxy")
        self.assertLess(lines.index('. "${SCRIPT_DIR}/common.sh"'), call)
        self.assertLess(call, lines.index('. "${SCRIPT_DIR}/platform/platform.sh"'))
        self.assertLess(call, lines.index("detect_platform"))

    def test_a_head_or_login_node_has_the_file_before_the_first_compose_call(self):
        # compose/head.yml names it as an env_file, and Compose refuses a
        # file that doesn't exist: without a proxy, an empty one.
        lines = [line.strip() for line in q.read(INSTALL_SH).split("\n")]
        create = [i for i, line in enumerate(lines)
                  if line.startswith('install -m 0644 /dev/null "${MONITORING_ETC_DIR}/proxy.env"')]
        compose = [i for i, line in enumerate(lines) if line.startswith(("docker compose", "pull_missing_images"))]
        self.assertEqual(len(create), 1)
        self.assertLess(lines.index("head|login)"), create[0])
        self.assertLess(create[0], compose[0])


# docker on a node whose daemon has no way out without the proxy. Records
# its arguments in $STUB/docker.log.
#   info --format {{.HTTPSProxy}}  prints the daemon's proxy: $STUB/docker-proxy,
#                                  or an empty line without that file. It
#                                  fails when $STUB/docker-down exists.
#   info                           the first N calls fail, N being the number
#                                  in $STUB/info-failures: the daemon starts
#   compose ... config --images    prints $STUB/images
#   image inspect <image>          fails: the node has no image
#   pull -q <image>                fails with Docker's message until the file
#                                  that $STUB/dropin names exists, and always
#                                  when $STUB/pull-down exists
DOCKER_BEHIND_PROXY = r'''#!/bin/bash
echo "docker $*" >> "${STUB}/docker.log"
case "$*" in
    "info --format {{.HTTPSProxy}}")
        [[ ! -e "${STUB}/docker-down" ]] || { echo "Cannot connect to the Docker daemon" >&2; exit 1; }
        cat "${STUB}/docker-proxy" 2>/dev/null || echo ;;
    info)
        calls="$(grep -c -x "docker info" "${STUB}/docker.log")"
        [[ "${calls}" -gt "$(cat "${STUB}/info-failures" 2>/dev/null || echo 0)" ]] || exit 1
        echo "Server Version: 25.0.14" ;;
    *" config --images") cat "${STUB}/images" ;;
    "image inspect "*) exit 1 ;;
    "pull -q "*)
        if [[ -e "${STUB}/pull-down" || ! -e "$(cat "${STUB}/dropin")" ]]; then
            echo "Error response from daemon: Get \"https://registry.example.com/v2/\": context deadline exceeded" >&2
            exit 1
        fi
        echo "$3" ;;
esac
'''
# systemctl that can't restart a unit: every other command succeeds. Records
# its arguments.
SYSTEMCTL_NO_RESTART = '#!/bin/bash\necho "systemctl $*" >> "${STUB}/systemctl.log"\n[[ "$1" != restart ]]\n'
DROPIN = "/etc/systemd/system/docker.service.d/aws-parallelcluster-monitoring-proxy.conf"
DROPIN_TEXT = ("# Written by the aws-parallelcluster-monitoring installer: the proxy of the\n"
               "# Docker daemon, after an image pull that failed without one.\n"
               "[Service]\n"
               'Environment="HTTP_PROXY=%s"\n'
               'Environment="HTTPS_PROXY=%s"\n'
               'Environment="NO_PROXY=%s"\n')


class DockerProxyFallbackTest(CommonCase):
    """docker_proxy_fallback, and pull_missing_images with it, with stubs of
    docker, systemctl and sleep, and /etc/systemd/system in the sandbox."""

    NO_PROXY = "10.0.0.11," + THREE_HOSTS
    KNOWN = 'MONITORING_PROXY="$2" MONITORING_HTTP_PROXY="$3" MONITORING_NO_PROXY="$4"\n'
    FALLBACK = 'status=0\ndocker_proxy_fallback || status=$?\necho "status=${status}"\n'
    PULL = ('status=0\npull_missing_images -f /opt/x/compose/compute.yml -p monitoring-compute || status=$?\n'
            'echo "status=${status}"\n')
    LIST = "docker compose -f /opt/x/compose/compute.yml -p monitoring-compute config --images"
    ASK = "docker info --format {{.HTTPSProxy}}"
    RESTART = ["systemctl daemon-reload", "systemctl restart docker"]

    def setUp(self):
        super().setUp()
        self.box.relocate(["installer/common.sh"], ["/etc/systemd/system"])
        self.box.stub("docker", DOCKER_BEHIND_PROXY)
        self.box.record("systemctl", "sleep")
        self.dropin = self.box.path(DROPIN)
        self.state("dropin", self.dropin + "\n")
        self.state("images", "".join(image + "\n" for image in IMAGES[:2]))
        self.given = "[monitoring-install] The Docker daemon had no proxy: it now has %s (%s), and was restarted" % (
            PROXY, self.dropin)

    def run_it(self, script, proxy=PROXY, http=None):
        """Returns (the exit status of the last call, the lines on stdout
        before it, stderr)."""
        result = self.bash(self.KNOWN + script, proxy, http or proxy, self.NO_PROXY, tree=self.box.tree)
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.split("\n")[:-1]
        m = re.match(r"^status=(\d+)$", lines[-1])
        self.assertIsNotNone(m, result.stdout)
        return int(m.group(1)), lines[:-1], result.stderr

    def test_the_daemon_gets_the_proxy_and_is_restarted(self):
        self.assertEqual(self.run_it(self.FALLBACK), (0, [self.given], ""))
        self.assertEqual(q.read(self.dropin), DROPIN_TEXT % (PROXY, PROXY, self.NO_PROXY))
        # systemd reads it, and it holds no secret.
        self.assertEqual(stat.S_IMODE(os.stat(self.dropin).st_mode), 0o644)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.dropin)).st_mode), 0o755)
        self.assertEqual(os.listdir(os.path.dirname(self.dropin)), [os.path.basename(self.dropin)])
        self.assertEqual(self.box.calls("docker"), [self.ASK, "docker info"])
        self.assertEqual(self.box.calls("systemctl"), self.RESTART)
        self.assertEqual(self.box.calls("sleep"), [])

    def test_the_proxy_for_http_addresses_is_its_own_line(self):
        self.assertEqual(self.run_it(self.FALLBACK, http=OTHER_PROXY)[0], 0)
        self.assertEqual(q.read(self.dropin), DROPIN_TEXT % (OTHER_PROXY, PROXY, self.NO_PROXY))

    def test_it_waits_until_docker_answers_again(self):
        self.state("info-failures", "3\n")
        self.assertEqual(self.run_it(self.FALLBACK), (0, [self.given], ""))
        self.assertEqual(self.box.calls("docker"), [self.ASK] + ["docker info"] * 4)
        self.assertEqual(self.box.calls("sleep"), ["sleep 1"] * 3)

    def test_a_docker_that_does_not_answer_after_60_s_is_a_warning(self):
        self.state("info-failures", "999\n")
        status, out, err = self.run_it(self.FALLBACK)
        self.assertEqual((status, out), (0, [self.given]))
        self.assertEqual(err, "[monitoring-install][WARN] Docker does not answer 60 s after its restart with the "
                              "proxy of %s\n" % self.dropin)
        self.assertEqual(self.box.calls("sleep"), ["sleep 1"] * 60)

    def test_a_restart_that_fails_gives_the_daemon_no_proxy(self):
        # systemd can't read the drop-in again, or can't start Docker again:
        # the daemon didn't get the proxy. A warning says so, and no line
        # says that it has it now.
        for label, stub, calls in (("daemon-reload fails", FAILING, self.RESTART[:1]),
                                   ("restart fails", SYSTEMCTL_NO_RESTART, self.RESTART)):
            with self.subTest(systemctl=label):
                self.forget("docker.log", "systemctl.log")
                self.box.stub("systemctl", stub)
                status, out, err = self.run_it(self.FALLBACK)
                self.assertEqual((status, out), (1, []))
                self.assertEqual(err, "[monitoring-install][WARN] Could not restart Docker with the proxy of %s\n"
                                 % self.dropin)
                self.assertEqual(self.box.calls("systemctl"), calls)
                # Docker is not waited for.
                self.assertEqual(self.box.calls("docker"), [self.ASK])
                self.assertEqual(self.box.calls("sleep"), [])

    def test_after_a_restart_that_failed_the_pulls_go_on_without_the_proxy(self):
        self.box.stub("systemctl", SYSTEMCTL_NO_RESTART)
        self.state("pull-down", "")
        status, out, err = self.run_it(self.PULL)
        self.assertEqual(status, 1)
        # No line says that the daemon has the proxy, or that a pull goes
        # through it: the three attempts of every pull go on.
        self.assertEqual(out, [
            "[monitoring-install] Pulling " + IMAGES[0],
            "[monitoring-install] Could not pull %s (%s): attempt 2 of 3 in 15 s" % (IMAGES[0], PULL_ERROR),
            "[monitoring-install] Could not pull %s (%s): attempt 3 of 3 in 45 s" % (IMAGES[0], PULL_ERROR)])
        self.assertEqual(err, "[monitoring-install][WARN] Could not restart Docker with the proxy of %s\n"
                              "[monitoring-install][WARN] Could not pull %s from quay.io after 3 attempts: %s. This "
                              "node needs HTTPS access to that registry: see 'Network requirements' in README.md\n"
                         % (self.dropin, IMAGES[0], PULL_ERROR))
        self.assertEqual([call for call in self.box.calls("docker") if call.startswith("docker pull")],
                         ["docker pull -q " + IMAGES[0]] * 3)
        self.assertEqual(self.box.calls("systemctl"), self.RESTART)
        self.assertEqual(self.box.calls("sleep"), ["sleep 15", "sleep 45"])

    def test_it_tries_once_per_run(self):
        status, out, err = self.run_it(self.FALLBACK + self.FALLBACK.replace("status=0\n", ""))
        # The first call succeeded, the second returns 1 and asks nothing.
        self.assertEqual((status, out, err), (1, [self.given, "status=0"], ""))
        self.assertEqual(self.box.calls("docker"), [self.ASK, "docker info"])
        self.assertEqual(self.box.calls("systemctl"), self.RESTART)

    def test_without_a_known_proxy_docker_is_not_asked(self):
        self.assertEqual(self.run_it(self.FALLBACK, proxy=""), (1, [], ""))
        self.assertEqual(self.box.calls("docker") + self.box.calls("systemctl"), [])
        self.assertFalse(os.path.exists(os.path.dirname(self.dropin)))

    def test_a_daemon_that_has_a_proxy_is_left_as_it_is(self):
        # From its image or from the operator: the pull failed for another
        # reason.
        self.state("docker-proxy", OTHER_PROXY + "\n")
        status, out, err = self.run_it(self.FALLBACK + self.FALLBACK.replace("status=0\n", ""))
        self.assertEqual((status, out, err), (1, ["status=1"], ""))
        # Asked once.
        self.assertEqual(self.box.calls("docker"), [self.ASK])
        self.assertEqual(self.box.calls("systemctl"), [])
        self.assertFalse(os.path.exists(os.path.dirname(self.dropin)))

    def test_a_daemon_that_does_not_answer_is_left_as_it_is(self):
        self.state("docker-down", "")
        self.assertEqual(self.run_it(self.FALLBACK), (1, [], ""))
        self.assertEqual(self.box.calls("systemctl"), [])
        self.assertFalse(os.path.exists(os.path.dirname(self.dropin)))

    def test_a_drop_in_that_cannot_be_written_restarts_nothing(self):
        # A file where the drop-in's directory would be.
        self.box.write(os.path.dirname(self.dropin), "")
        status, out, err = self.run_it(self.FALLBACK)
        self.assertEqual((status, out), (1, []))
        self.assertIn("[monitoring-install][WARN] Could not write %s: the Docker daemon has no proxy\n" % self.dropin,
                      err)
        self.assertEqual(self.box.calls("systemctl"), [])

    def test_a_pull_that_fails_without_the_proxy_is_tried_again_through_it(self):
        status, out, err = self.run_it(self.PULL)
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(out, [
            "[monitoring-install] Pulling " + IMAGES[0], self.given,
            "[monitoring-install] Could not pull %s (%s): trying again, through the proxy" % (IMAGES[0], PULL_ERROR),
            "[monitoring-install] Pulling " + IMAGES[1]])
        # One pull without the proxy. The second image is pulled through it
        # at once, and Docker is restarted once.
        self.assertEqual(self.box.calls("docker"), [
            self.LIST, "docker image inspect " + IMAGES[0], "docker pull -q " + IMAGES[0], self.ASK, "docker info",
            "docker pull -q " + IMAGES[0], "docker image inspect " + IMAGES[1], "docker pull -q " + IMAGES[1]])
        self.assertEqual(self.box.calls("systemctl"), self.RESTART)
        # No wait between the two pulls of the first image.
        self.assertEqual(self.box.calls("sleep"), [])
        self.assertEqual(q.read(self.dropin), DROPIN_TEXT % (PROXY, PROXY, self.NO_PROXY))

    def test_a_pull_that_still_fails_gets_its_three_attempts(self):
        self.state("pull-down", "")
        status, out, err = self.run_it(self.PULL)
        self.assertEqual(status, 1)
        self.assertEqual(out, [
            "[monitoring-install] Pulling " + IMAGES[0], self.given,
            "[monitoring-install] Could not pull %s (%s): trying again, through the proxy" % (IMAGES[0], PULL_ERROR),
            "[monitoring-install] Could not pull %s (%s): attempt 2 of 3 in 15 s" % (IMAGES[0], PULL_ERROR),
            "[monitoring-install] Could not pull %s (%s): attempt 3 of 3 in 45 s" % (IMAGES[0], PULL_ERROR)])
        self.assertEqual(err, "[monitoring-install][WARN] Could not pull %s from quay.io after 3 attempts: %s. This "
                              "node needs HTTPS access to that registry: see 'Network requirements' in README.md\n"
                         % (IMAGES[0], PULL_ERROR))
        self.assertEqual([call for call in self.box.calls("docker") if call.startswith("docker pull")],
                         ["docker pull -q " + IMAGES[0]] * 4)
        self.assertEqual(self.box.calls("docker").count(self.ASK), 1)
        self.assertEqual(self.box.calls("systemctl"), self.RESTART)
        self.assertEqual(self.box.calls("sleep"), ["sleep 15", "sleep 45"])

    def test_without_a_known_proxy_a_pull_is_tried_as_before(self):
        status, out, _ = self.run_it(self.PULL, proxy="")
        self.assertEqual(status, 1)
        self.assertEqual(out, [
            "[monitoring-install] Pulling " + IMAGES[0],
            "[monitoring-install] Could not pull %s (%s): attempt 2 of 3 in 15 s" % (IMAGES[0], PULL_ERROR),
            "[monitoring-install] Could not pull %s (%s): attempt 3 of 3 in 45 s" % (IMAGES[0], PULL_ERROR)])
        self.assertEqual(self.box.calls("docker"), [self.LIST, "docker image inspect " + IMAGES[0]]
                         + ["docker pull -q " + IMAGES[0]] * 3)
        self.assertEqual(self.box.calls("systemctl"), [])
        self.assertEqual(self.box.calls("sleep"), ["sleep 15", "sleep 45"])
        self.assertFalse(os.path.exists(os.path.dirname(self.dropin)))


class ProxyConsumersTest(unittest.TestCase):
    """What reads the proxy that the installer saved, apart from the
    installer: three systemd units, three services of compose/head.yml, and
    post-install.sh."""

    UNITS = ["cluster-cost.service", "grafana-cognito-refresh.service", "grafana-password-refresh.service"]

    def setUp(self):
        etc = re.search(r"^MONITORING_ETC_DIR=(\S+)$", q.read(COMMON_SH), re.M).group(1)
        self.file = etc + "/proxy.env"

    def test_the_units_that_call_aws_read_it_and_no_other_does(self):
        # The cost collector and Grafana's two refresh scripts run the AWS
        # CLI. The credentials timer and the Slurm snapshot ask only the
        # instance metadata service and Slurm. "-": a node whose file is
        # gone still runs them.
        line = "EnvironmentFile=-" + self.file
        reading = []
        for name in sorted(os.listdir(SYSTEMD_DIR)):
            lines = q.read(os.path.join(SYSTEMD_DIR, name)).split("\n")
            named = [text for text in lines if "proxy.env" in text and not text.startswith("#")]
            if named:
                reading.append(name)
                self.assertEqual(named, [line], name)
                self.assertLess(lines.index("[Service]"), lines.index(line), name)
        self.assertEqual(reading, self.UNITS)

    def test_compose_names_the_same_file_for_three_services(self):
        # .github/ci/check-configs.sh says which three, with Compose itself.
        self.assertEqual(q.read(HEAD_YML).count("      - '%s'\n" % self.file), 3)

    def test_post_install_reads_the_same_file(self):
        self.assertEqual(q.read(POST_INSTALL).count("    load_saved_proxy %s\n" % self.file), 1)


VERSION_METRIC = "aws_parallelcluster_monitoring_info"
VERSION_HEAD = ("# HELP aws_parallelcluster_monitoring_info The version of aws-parallelcluster-monitoring that this "
                "node installed: a release tag, or the branch of an install from a branch.\n"
                "# TYPE aws_parallelcluster_monitoring_info gauge\n")
NO_VERSION = ("[monitoring-install][WARN] %s names no version (letters, digits and . _ / @ + -, 128 characters at "
              "most): this node reports the version unknown\n")
SLUG = "aws-samples/aws-parallelcluster-monitoring"


class VersionMetricTest(CommonCase):
    """installed_ref and write_version_metric, with MONITORING_HOME and
    node_exporter's textfile directory in the sandbox."""

    def setUp(self):
        super().setUp()
        self.box.relocate(["installer/common.sh"], ["/var/lib/prometheus"])
        self.home = os.path.join(self.box.dir, "home")
        os.mkdir(self.home)
        self.recorded = os.path.join(self.home, ".installed-ref")
        self.marker = os.path.join(self.home, ".ami-bake")
        self.textfiles = self.box.path("/var/lib/prometheus/node-exporter")
        self.prom = os.path.join(self.textfiles, "monitoring_version.prom")

    def ref(self):
        return self.bash('MONITORING_HOME="$2"\ninstalled_ref\n', self.home, tree=self.box.tree)

    def write(self):
        return self.bash('MONITORING_HOME="$2"\nwrite_version_metric\necho "rc=$?"\n', self.home,
                         tree=self.box.tree)

    def bake(self, ref="v9.9"):
        self.box.write(self.marker, "MONITORING_REF=%s\nMONITORING_REPO_SLUG=%s\n" % (ref, SLUG))

    def sample(self, version):
        return VERSION_HEAD + '%s{version="%s"} 1\n' % (VERSION_METRIC, version)

    def test_the_ref_that_post_install_recorded(self):
        for ref in ("v9.9", "main", "feature/gpu-options", "v9.9-rc.1", "release_9.9+build.7", "user@fix", "a",
                    "x" * 128):
            with self.subTest(ref=ref):
                self.box.write(self.recorded, ref + "\n")
                result = self.ref()
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, ref + "\n", ""))

    def test_without_it_the_bake_marker_names_the_version(self):
        # A node that boots from a custom AMI with --offline.
        self.bake("v9.9")
        result = self.ref()
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "v9.9\n", ""))

    def test_the_recorded_ref_wins_over_the_marker(self):
        self.bake("v9.9")
        self.box.write(self.recorded, "v10.0\n")
        self.assertEqual(self.ref().stdout, "v10.0\n")

    def test_a_tree_that_post_install_did_not_install_is_unknown(self):
        result = self.ref()
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "unknown\n", ""))

    def test_a_value_that_is_no_version_is_unknown_with_a_warning(self):
        cases = ((self.recorded, ""), (self.recorded, "\n"), (self.recorded, "v1 beta\n"),
                 (self.recorded, 'v1"} 1\n'), (self.recorded, "v1\\\n"), (self.recorded, "x" * 129 + "\n"),
                 (self.recorded, "v1;id\n"), (self.recorded, "$(id)\n"), (self.recorded, "\nv1\n"),
                 (self.marker, "MONITORING_REF=\n"), (self.marker, "MONITORING_REF=a b\n"),
                 (self.marker, "MONITORING_REPO_SLUG=%s\n" % SLUG), (self.marker, ""))
        for path, text in cases:
            with self.subTest(file=os.path.basename(path), text=text):
                for other in (self.recorded, self.marker):
                    if os.path.exists(other):
                        os.remove(other)
                self.box.write(path, text)
                result = self.ref()
                self.assertEqual((result.returncode, result.stdout), (0, "unknown\n"))
                self.assertEqual(result.stderr, NO_VERSION % path)

    def test_only_the_first_line_of_each_file_counts(self):
        self.box.write(self.recorded, "v1\nv2\n")
        self.assertEqual(self.ref().stdout, "v1\n")
        os.remove(self.recorded)
        self.box.write(self.marker, "MONITORING_REPO_SLUG=%s\nMONITORING_REF=v3\nMONITORING_REF=v4\n" % SLUG)
        self.assertEqual(self.ref().stdout, "v3\n")

    def test_the_metric_is_written_for_node_exporter(self):
        self.box.write(self.recorded, "v9.9\n")
        result = self.write()
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout, "[monitoring-install] Monitoring version of this node: v9.9 (%s, for "
                                        "Prometheus)\nrc=0\n" % self.prom)
        self.assertEqual(q.read(self.prom), self.sample("v9.9"))
        # node_exporter runs as nobody, and reads only *.prom files.
        self.assertEqual(stat.S_IMODE(os.stat(self.prom).st_mode), 0o644)
        self.assertEqual(os.listdir(self.textfiles), ["monitoring_version.prom"])

    def test_it_replaces_the_file_of_an_earlier_install_and_no_other(self):
        self.box.write(self.prom, self.sample("v9.8"), 0o600)
        other = self.box.write(os.path.join(self.textfiles, "efa.prom"), "node_amazonefa_rx_bytes 1\n")
        self.box.write(self.recorded, "v9.9\n")
        self.assertEqual(self.write().returncode, 0)
        self.assertEqual(q.read(self.prom), self.sample("v9.9"))
        self.assertEqual(stat.S_IMODE(os.stat(self.prom).st_mode), 0o644)
        self.assertEqual(q.read(other), "node_amazonefa_rx_bytes 1\n")
        self.assertEqual(sorted(os.listdir(self.textfiles)), ["efa.prom", "monitoring_version.prom"])

    def test_the_version_of_the_bake_marker_and_unknown_are_written_too(self):
        self.assertEqual(self.write().stdout.split("\n")[-2], "rc=0")
        self.assertEqual(q.read(self.prom), self.sample("unknown"))
        self.bake("v9.9")
        self.write()
        self.assertEqual(q.read(self.prom), self.sample("v9.9"))

    def test_a_value_that_is_no_version_never_reaches_the_file(self):
        # A quote would end the label, and a newline would start a series.
        self.box.write(self.recorded, 'v1"} 1\nup{job="ec2_instances\n')
        result = self.write()
        self.assertEqual(result.stderr, NO_VERSION % self.recorded)
        self.assertEqual(q.read(self.prom), self.sample("unknown"))

    def test_a_file_that_cannot_be_written_is_a_warning(self):
        # The stack works without it. A file where the directory would be.
        self.box.write(self.recorded, "v9.9\n")
        self.box.write(self.textfiles, "")
        result = self.write()
        self.assertEqual(result.stdout, "rc=0\n")
        self.assertIn("[monitoring-install][WARN] Could not write %s: Prometheus doesn't get the monitoring version "
                      "of this node, and the MonitoringVersionSkew alert lists a compute node without one\n"
                      % self.prom, result.stderr)

    def test_the_file_is_in_the_directory_of_the_other_textfiles(self):
        common = q.read(COMMON_SH)
        files = dict(re.findall(r"^readonly (VERSION_TEXTFILE|INSTALL_FAILURE_TEXTFILE)=(\S+)$", common, re.M))
        self.assertEqual(files["VERSION_TEXTFILE"], "/var/lib/prometheus/node-exporter/monitoring_version.prom")
        self.assertEqual(os.path.dirname(files["VERSION_TEXTFILE"]),
                         os.path.dirname(files["INSTALL_FAILURE_TEXTFILE"]))

    def test_install_sh_writes_it_last_on_every_node(self):
        # After the case of the node types, right before Done.
        self.assertTrue(q.read(INSTALL_SH).endswith('\nwrite_version_metric\nlog "Done."\n'))
        self.assertEqual(q.read(INSTALL_SH).count("write_version_metric"), 1)


COUNTERS_CSV = os.path.join(q.REPO, "dcgm", "counters.csv")
COMPUTE_GPU = os.path.join(q.REPO, "compose", "compute.gpu.yml")
GPU_IMAGE = "registry.example.com/monitoring/dcgm-exporter:4.7.0-4.9.0"
OTHER_GPU_IMAGE = "registry.example.com/monitoring/dcgm-exporter:4.8.0-4.10.0"
DCGM_IMAGE_RE = "^[A-Za-z0-9][A-Za-z0-9_./:@-]{0,254}$"
# What a child process gets: Compose reads both variables.
SHOW_DCGM = ('MONITORING_ETC_DIR="$2" MONITORING_HOME="$3"\ndcgm_exporter_settings\n'
             'bash -c \'echo "exported: image=${DCGM_EXPORTER_IMAGE-unset} counters=${DCGM_COUNTERS_FILE-unset}"\'\n')
INVALID_IMAGE = ("[monitoring-install][ERROR] Invalid dcgm-exporter image '%s': use an image name of letters, digits "
                 "and . _ / : @ -, 255 characters at most, for example "
                 "nvcr.io/nvidia/k8s/dcgm-exporter:4.7.0-4.9.0\n")
INVALID_PROFILING = "[monitoring-install][ERROR] MONITORING_GPU_PROFILING must be on or off, not '%s'\n"
IMAGE_LINE = "[monitoring-install] dcgm-exporter image: %s (%s)\n"
PROFILING_OFF_LINE = ("[monitoring-install] dcgm-exporter doesn't collect the profiling metrics (DCGM_FI_PROF_*), so "
                      "that NVIDIA's profilers can use the GPUs' performance counters (%s)\n")
PROFILING_ON_LINE = "[monitoring-install] dcgm-exporter collects the profiling metrics (DCGM_FI_PROF_*) again (%s)\n"


class DcgmExporterSettingsTest(CommonCase):
    """dcgm_exporter_settings, with MONITORING_ETC_DIR and a copy of the
    tree's dcgm directory in the sandbox."""

    def setUp(self):
        super().setUp()
        self.etc = os.path.join(self.box.dir, "etc")
        self.env_file = os.path.join(self.etc, "dcgm-exporter.env")
        self.home = os.path.join(self.box.dir, "home")
        self.counters = self.box.write(os.path.join(self.home, "dcgm", "counters.csv"), q.read(COUNTERS_CSV))
        self.without = os.path.join(self.home, "dcgm", "counters-no-profiling.csv")
        self.given = "given to this run, saved in %s" % self.env_file
        self.saved = "saved by an earlier run in %s" % self.env_file

    def settings(self, **env):
        return self.bash(SHOW_DCGM, self.etc, self.home, env=env)

    def assert_settings(self, result, image, counters, log=""):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, log + "exported: image=%s counters=%s\n" % (image, counters))
        self.assertEqual(result.stderr, "")

    def test_without_a_setting_the_pinned_image_and_every_counter(self):
        # Both variables are exported: Compose takes its default for an
        # empty image.
        self.assert_settings(self.settings(), "", "counters.csv")
        self.assertFalse(os.path.exists(self.etc))
        self.assertEqual(os.listdir(os.path.dirname(self.counters)), ["counters.csv"])

    def test_a_given_image_is_exported_and_saved(self):
        for image in (GPU_IMAGE, "nvcr.io/nvidia/k8s/dcgm-exporter:4.7.0-4.9.0@sha256:" + "a" * 64,
                      "localhost:5000/dcgm-exporter:test", "registry.example.com/team_a/dcgm_exporter:4.9.0",
                      "dcgm-exporter", "A" * 255):
            with self.subTest(image=image):
                result = self.settings(DCGM_EXPORTER_IMAGE=image)
                self.assert_settings(result, image, "counters.csv", IMAGE_LINE % (image, self.given))
                self.assertEqual(q.read(self.env_file), "DCGM_EXPORTER_IMAGE=%s\n" % image)
                self.assertEqual(stat.S_IMODE(os.stat(self.env_file).st_mode), 0o644)
                self.assertEqual(os.listdir(self.etc), ["dcgm-exporter.env"])
        self.assertEqual(stat.S_IMODE(os.stat(self.etc).st_mode), 0o755)

    def test_the_saved_image_is_used(self):
        self.box.write(self.env_file, "DCGM_EXPORTER_IMAGE=%s\n" % GPU_IMAGE)
        self.assert_settings(self.settings(), GPU_IMAGE, "counters.csv", IMAGE_LINE % (GPU_IMAGE, self.saved))
        self.assertEqual(q.read(self.env_file), "DCGM_EXPORTER_IMAGE=%s\n" % GPU_IMAGE)
        # An empty variable is no image, as before.
        self.assert_settings(self.settings(DCGM_EXPORTER_IMAGE=""), GPU_IMAGE, "counters.csv",
                             IMAGE_LINE % (GPU_IMAGE, self.saved))

    def test_a_given_image_replaces_the_saved_one_and_keeps_the_saved_switch(self):
        self.box.write(self.env_file, "DCGM_EXPORTER_IMAGE=%s\nMONITORING_GPU_PROFILING=off\n" % GPU_IMAGE)
        result = self.settings(DCGM_EXPORTER_IMAGE=OTHER_GPU_IMAGE)
        self.assert_settings(result, OTHER_GPU_IMAGE, "counters-no-profiling.csv",
                             IMAGE_LINE % (OTHER_GPU_IMAGE, self.given) + PROFILING_OFF_LINE % self.saved)
        self.assertEqual(q.read(self.env_file),
                         "DCGM_EXPORTER_IMAGE=%s\nMONITORING_GPU_PROFILING=off\n" % OTHER_GPU_IMAGE)

    def test_profiling_off_leaves_the_profiling_counters_out(self):
        result = self.settings(MONITORING_GPU_PROFILING="off")
        self.assert_settings(result, "", "counters-no-profiling.csv", PROFILING_OFF_LINE % self.given)
        self.assertEqual(q.read(self.env_file), "MONITORING_GPU_PROFILING=off\n")
        self.assertEqual(stat.S_IMODE(os.stat(self.env_file).st_mode), 0o644)
        every = q.read(self.counters).split("\n")
        kept = q.read(self.without).split("\n")
        # No profiling line, and every other line, in the file's order.
        self.assertEqual(kept, [line for line in every if not line.startswith("DCGM_FI_PROF_")])
        self.assertEqual(len([line for line in every if line.startswith("DCGM_")]), 49)
        self.assertEqual(len([line for line in kept if line.startswith("DCGM_")]), 39)
        self.assertEqual(len(every) - len(kept), 10)
        self.assertNotIn("DCGM_FI_PROF_", "\n".join(line for line in kept if not line.startswith("#")))
        # dcgm-exporter reads it through a bind mount, as another user.
        self.assertEqual(stat.S_IMODE(os.stat(self.without).st_mode), 0o644)
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.counters))),
                         ["counters-no-profiling.csv", "counters.csv"])

    def test_the_saved_switch_is_used(self):
        self.box.write(self.env_file, "MONITORING_GPU_PROFILING=off\n")
        self.assert_settings(self.settings(), "", "counters-no-profiling.csv", PROFILING_OFF_LINE % self.saved)
        self.assertTrue(os.path.exists(self.without))
        self.assertEqual(q.read(self.env_file), "MONITORING_GPU_PROFILING=off\n")

    def test_profiling_on_collects_them_again_and_keeps_the_saved_image(self):
        self.box.write(self.env_file, "DCGM_EXPORTER_IMAGE=%s\nMONITORING_GPU_PROFILING=off\n" % GPU_IMAGE)
        result = self.settings(MONITORING_GPU_PROFILING="on")
        self.assert_settings(result, GPU_IMAGE, "counters.csv",
                             IMAGE_LINE % (GPU_IMAGE, self.saved) + PROFILING_ON_LINE % self.given)
        self.assertEqual(q.read(self.env_file), "DCGM_EXPORTER_IMAGE=%s\nMONITORING_GPU_PROFILING=on\n" % GPU_IMAGE)
        # A later run says nothing about counters: they are the default.
        self.assert_settings(self.settings(), GPU_IMAGE, "counters.csv", IMAGE_LINE % (GPU_IMAGE, self.saved))

    def test_both_given(self):
        result = self.settings(DCGM_EXPORTER_IMAGE=GPU_IMAGE, MONITORING_GPU_PROFILING="off")
        self.assert_settings(result, GPU_IMAGE, "counters-no-profiling.csv",
                             IMAGE_LINE % (GPU_IMAGE, self.given) + PROFILING_OFF_LINE % self.given)
        self.assertEqual(q.read(self.env_file), "DCGM_EXPORTER_IMAGE=%s\nMONITORING_GPU_PROFILING=off\n" % GPU_IMAGE)

    def test_the_file_without_profiling_follows_counters_csv(self):
        # A later release changes dcgm/counters.csv, and a node's own tree
        # may hold an older copy of the generated file.
        self.box.write(self.env_file, "MONITORING_GPU_PROFILING=off\n")
        self.box.write(self.without, "DCGM_FI_DEV_OLD, gauge, a field that the release dropped.\n")
        self.box.write(self.counters, q.read(COUNTERS_CSV) + "DCGM_FI_DEV_NEW, gauge, a new field.\n"
                       "DCGM_FI_PROF_NEW, gauge, a new profiling field.\n")
        self.assertEqual(self.settings().returncode, 0)
        kept = q.read(self.without).split("\n")[:-1]
        self.assertEqual(kept[-1], "DCGM_FI_DEV_NEW, gauge, a new field.")
        self.assertEqual([line for line in kept if "DCGM_FI_PROF_NEW" in line or "DCGM_FI_DEV_OLD" in line], [])

    def test_the_same_file_is_not_written_again(self):
        # The container holds the file through a bind mount.
        self.box.write(self.env_file, "MONITORING_GPU_PROFILING=off\n")
        self.assertEqual(self.settings().returncode, 0)
        before = os.stat(self.without)
        self.assertEqual(self.settings().returncode, 0)
        after = os.stat(self.without)
        self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.counters))),
                         ["counters-no-profiling.csv", "counters.csv"])

    def test_a_value_that_is_no_image_name_dies_and_saves_nothing(self):
        self.box.write(self.env_file, "DCGM_EXPORTER_IMAGE=%s\n" % GPU_IMAGE)
        for image in ("bad image", "image;id", "$(id)", "-image", ".image", "image\ttab", "image'quote",
                      'image"quote', "registry.example.com/image:tag?x", "A" * 256, "image\nDCGM_EXPORTER_IMAGE=x"):
            with self.subTest(image=image):
                result = self.settings(DCGM_EXPORTER_IMAGE=image, MONITORING_GPU_PROFILING="off")
                self.assertEqual((result.returncode, result.stdout), (1, ""))
                self.assertEqual(result.stderr, INVALID_IMAGE % image)
                self.assertEqual(q.read(self.env_file), "DCGM_EXPORTER_IMAGE=%s\n" % GPU_IMAGE)
                self.assertFalse(os.path.exists(self.without))

    def test_a_switch_that_is_neither_on_nor_off_dies_and_saves_nothing(self):
        for value in ("of", "OFF", "On", "0", "1", "false", "no", "off ", "off;id"):
            with self.subTest(value=value):
                result = self.settings(DCGM_EXPORTER_IMAGE=GPU_IMAGE, MONITORING_GPU_PROFILING=value)
                self.assertEqual((result.returncode, result.stdout), (1, ""))
                self.assertEqual(result.stderr, INVALID_PROFILING % value)
                self.assertFalse(os.path.exists(self.etc))

    def test_saved_lines_that_are_no_settings_warn_and_are_not_used(self):
        text = "DCGM_EXPORTER_IMAGE=bad image\nMONITORING_GPU_PROFILING=maybe\n"
        self.box.write(self.env_file, text)
        result = self.settings()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "exported: image= counters=counters.csv\n")
        self.assertEqual(result.stderr,
                         "[monitoring-install][WARN] Ignoring the DCGM_EXPORTER_IMAGE line of %s: it names no image\n"
                         "[monitoring-install][WARN] Ignoring the MONITORING_GPU_PROFILING line of %s: it is neither "
                         "on nor off\n" % (self.env_file, self.env_file))
        self.assertEqual(q.read(self.env_file), text)

    def test_the_file_is_read_for_its_two_names_and_never_sourced(self):
        marker = os.path.join(self.box.dir, "marker")
        self.box.write(self.env_file, "# the settings of this node\nDCGM_EXPORTER_IMAGE=%s\nEXTRA=1\n"
                       "export MONITORING_HOME=/nonexistent\nPATH=/nonexistent\n$(touch %s)\n`touch %s`\n"
                       "MONITORING_GPU_PROFILING=off" % (GPU_IMAGE, marker, marker))
        result = self.settings()
        self.assert_settings(result, GPU_IMAGE, "counters-no-profiling.csv",
                             IMAGE_LINE % (GPU_IMAGE, self.saved) + PROFILING_OFF_LINE % self.saved)
        self.assertFalse(os.path.exists(marker))
        self.assertTrue(os.path.exists(self.without))

    def test_settings_that_cannot_be_saved_die(self):
        # A file where the directory would be.
        self.box.write(self.etc, "")
        for env in ({"DCGM_EXPORTER_IMAGE": GPU_IMAGE}, {"MONITORING_GPU_PROFILING": "off"}):
            with self.subTest(given=sorted(env)):
                result = self.settings(**env)
                self.assertEqual((result.returncode, result.stdout), (1, ""))
                self.assertIn("[monitoring-install][ERROR] Could not save the dcgm-exporter settings to %s\n"
                              % self.env_file, result.stderr)

    def test_without_counters_csv_profiling_off_dies(self):
        os.remove(self.counters)
        result = self.settings(MONITORING_GPU_PROFILING="off")
        self.assertEqual(result.returncode, 1)
        self.assertIn("[monitoring-install][ERROR] Could not write %s from %s\n" % (self.without, self.counters),
                      result.stderr)
        self.assertFalse(os.path.exists(self.without))
        self.assertEqual(os.listdir(os.path.dirname(self.counters)), [])

    def test_compose_reads_the_two_variables(self):
        # The container mounts the dcgm directory, and its command names
        # the file in it: a node that turns the switch on or off gets
        # another command, so Compose recreates the container.
        text = q.read(COMPUTE_GPU)
        self.assertEqual(text.count('      - "/etc/aws-parallelcluster-monitoring/dcgm/'
                                    '${DCGM_COUNTERS_FILE:-counters.csv}"\n'), 1)
        self.assertEqual(text.count('      - "__MONITORING_HOME__/dcgm:/etc/aws-parallelcluster-monitoring/dcgm:ro"\n'),
                         1)
        self.assertNotIn("/etc/dcgm-exporter/counters.csv", text)
        self.assertEqual(len(re.findall(r"^    image: \$\{DCGM_EXPORTER_IMAGE:-[^}]+\}$", text, re.M)), 1)
        self.assertNotIn("counters-no-profiling.csv", os.listdir(os.path.dirname(COUNTERS_CSV)))

    def test_install_sh_calls_it_and_exports_nothing_itself(self):
        install = q.read(INSTALL_SH)
        self.assertEqual(install.count("            dcgm_exporter_settings\n"), 1)
        self.assertNotIn("export DCGM_EXPORTER_IMAGE", install)
        self.assertLess(install.index("            dcgm_exporter_settings\n"),
                        install.index('compose_up_compute "${MONITORING_HOME}/compose/compute.gpu.yml"'))

    def test_post_install_has_the_same_pattern(self):
        # post-install.sh checks the option before it downloads the tree.
        self.assertIn("    local image_re='%s'\n" % DCGM_IMAGE_RE,
                      function_text("installer/common.sh", "dcgm_exporter_settings"))
        self.assertEqual(q.read(POST_INSTALL).count("\ndcgm_image_re='%s'\n" % DCGM_IMAGE_RE), 1)


# A download, as CURL_DOWNLOAD, that fails with the exit status in
# $STUB/curl-rc when that file exists, after it wrote a part of the file.
CURL_DOWNLOAD_OR_FAIL = r'''#!/bin/bash
out="" url=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        -o) out="$2"; shift 2 ;;
        http*) url="$1"; shift ;;
        *) shift ;;
    esac
done
echo "${url}" >> "${STUB}/curl.log"
if [[ -e "${STUB}/curl-rc" ]]; then
    printf 'a part' > "${out}"
    exit "$(cat "${STUB}/curl-rc")"
fi
cat "${STUB}/download" > "${out}"
'''
# docker compose version --short prints $STUB/compose-version, or fails
# without that file, as when the plugin is missing.
DOCKER_COMPOSE_VERSION = r'''#!/bin/bash
echo "docker $*" >> "${STUB}/docker.log"
[[ "$*" == "compose version --short" && -e "${STUB}/compose-version" ]] || exit 1
cat "${STUB}/compose-version"
'''
# The installer's function with a checksum that the test chooses for x86_64.
INSTALL_COMPOSE = ('expected_sum="$2"\n'
                   'compose_plugin_sha256() { if [[ "$1" == x86_64 ]]; then echo "${expected_sum}"; else return 1; fi; }\n'
                   'install_compose_plugin_binary\n')
PLUGIN_DIR = "/usr/libexec/docker/cli-plugins"


class ComposePluginTest(CommonCase):
    """install_compose_plugin_binary: root runs the binary that it downloads
    on Amazon Linux, so the download is installed only when its SHA-256 is
    the pinned one. Up to v3.4.4 it was installed unchecked."""

    def setUp(self):
        super().setUp()
        self.box.relocate(["installer/common.sh"], ["/usr/libexec"])
        self.box.stub("curl", CURL_DOWNLOAD_OR_FAIL)
        self.box.stub("docker", DOCKER_COMPOSE_VERSION)
        self.state("arch", "x86_64\n")
        self.box.stub("uname", '#!/bin/bash\n[[ "$*" == "-m" ]] || exit 1\ncat "${STUB}/arch"\n')
        self.plugin_dir = self.box.path(PLUGIN_DIR)
        self.plugin = os.path.join(self.plugin_dir, "docker-compose")
        self.version = pinned("COMPOSE_PLUGIN_VERSION")
        self.url = "https://github.com/docker/compose/releases/download/%s/docker-compose-linux-x86_64" % self.version

    def install(self, download, expected=None):
        """Run the function on a download. expected: the checksum that the
        function is given for x86_64 (default: the download's own)."""
        with open(os.path.join(self.box.state, "download"), "wb") as f:
            f.write(download)
        return self.bash(INSTALL_COMPOSE, expected or hashlib.sha256(download).hexdigest(), tree=self.box.tree)

    def test_a_download_with_the_pinned_checksum_is_installed(self):
        binary = b"#!/bin/sh\necho the pinned compose\n"
        result = self.install(binary)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(result.stdout, "[monitoring-install] Installing Docker Compose plugin %s\n"
                                        "[monitoring-install] Verified SHA-256 of docker-compose-linux-x86_64\n"
                         % self.version)
        with open(self.plugin, "rb") as f:
            self.assertEqual(f.read(), binary)
        self.assertEqual(stat.S_IMODE(os.stat(self.plugin).st_mode), 0o755)
        self.assertEqual(stat.S_IMODE(os.stat(self.plugin_dir).st_mode), 0o755)
        # The temporary file got the plugin's name: nothing else is left.
        self.assertEqual(os.listdir(self.plugin_dir), ["docker-compose"])
        self.assertEqual(self.box.calls("curl"), [self.url])

    def test_another_file_is_refused_and_removed(self):
        for label, download in (("another binary", b"#!/bin/sh\necho not compose\n"), ("an empty file", b""),
                                ("an error page", b"<html>404</html>\n")):
            with self.subTest(download=label):
                self.forget("curl.log")
                result = self.install(download, expected=hashlib.sha256(b"the pinned binary").hexdigest())
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr, "[monitoring-install][ERROR] docker-compose-linux-x86_64: SHA-256 "
                                                "mismatch with the published checksum, refusing to install\n")
                self.assertEqual(result.stdout, "[monitoring-install] Installing Docker Compose plugin %s\n"
                                 % self.version)
                self.assertEqual(self.box.calls("curl"), [self.url])
                # No file has the plugin's name, and the download is gone.
                self.assertEqual(os.listdir(self.plugin_dir), [])

    def test_a_refused_download_leaves_an_older_plugin_as_it_is(self):
        self.box.write(self.plugin, "#!/bin/sh\necho an older compose\n", 0o755)
        self.state("compose-version", "5.7.0\n")
        result = self.install(b"not compose\n", expected="0" * 64)
        self.assertEqual(result.returncode, 1)
        self.assertIn("SHA-256 mismatch", result.stderr)
        self.assertEqual(q.read(self.plugin), "#!/bin/sh\necho an older compose\n")
        self.assertEqual(os.listdir(self.plugin_dir), ["docker-compose"])

    def test_a_failed_download_is_removed(self):
        # The server refuses the address: asked once (download returns 2).
        self.state("curl-rc", "22\n")
        result = self.install(b"unused")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "[monitoring-install][ERROR] Could not download the Docker Compose plugin "
                                        "%s from %s: curl exit status 22\n" % (self.version, self.url))
        self.assertEqual(self.box.calls("curl"), [self.url])
        self.assertEqual(os.listdir(self.plugin_dir), [])

    def test_another_architecture_dies_before_any_download(self):
        self.state("arch", "riscv64\n")
        result = self.install(b"unused")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "[monitoring-install][ERROR] No pinned SHA-256 for docker-compose-linux-"
                                        "riscv64: the Docker Compose plugin binary is installed on x86_64 and "
                                        "aarch64 only\n")
        self.assertEqual(result.stdout, "")
        self.assertEqual(self.box.calls("curl"), [])
        self.assertFalse(os.path.exists(self.plugin_dir))

    def test_the_pinned_version_already_present_is_not_downloaded(self):
        self.box.write(self.plugin, "#!/bin/sh\necho baked into the AMI\n", 0o755)
        for answer in (self.version[1:], self.version):
            with self.subTest(version=answer):
                self.state("compose-version", answer + "\n")
                result = self.install(b"unused", expected="0" * 64)
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                self.assertEqual(result.stdout, "[monitoring-install] Docker Compose plugin v%s already present "
                                                "— skipping download\n" % self.version[1:])
                self.assertEqual(self.box.calls("curl"), [])
                self.assertEqual(q.read(self.plugin), "#!/bin/sh\necho baked into the AMI\n")

    def test_the_pinned_checksums(self):
        sums = {arch: pinned("COMPOSE_PLUGIN_SHA256_" + arch.upper()) for arch in ("x86_64", "aarch64")}
        for arch, value in sums.items():
            self.assertRegex(value, r"^[0-9a-f]{64}$")
            result = self.bash('compose_plugin_sha256 "$2"\n', arch)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, value + "\n", ""))
        self.assertNotEqual(sums["x86_64"], sums["aarch64"])
        for arch in ("riscv64", "amd64", "arm64", ""):
            with self.subTest(arch=arch):
                result = self.bash('compose_plugin_sha256 "$2" || echo "status=$?"\n', arch)
                self.assertEqual((result.returncode, result.stdout), (0, "status=1\n"))

    def test_ci_pins_the_same_version_and_checksum(self):
        # CI's configs job and the installer harness download the binary
        # with the version and the checksum of ci.yml's env block.
        ci = dict(re.findall(r"^  (COMPOSE_VERSION|COMPOSE_SHA256): (\S+)$", q.read(CI_YML), re.M))
        self.assertEqual(ci, {"COMPOSE_VERSION": pinned("COMPOSE_PLUGIN_VERSION"),
                              "COMPOSE_SHA256": pinned("COMPOSE_PLUGIN_SHA256_X86_64")})


class ComposePluginDownloadTest(CommonCase):
    """install_compose_plugin_binary fetches the binary with download, as
    every file that the installer downloads: with a server that fails first,
    or keeps failing (CURL_SERVER)."""

    BINARY = "#!/bin/sh\necho the pinned plugin\n"

    def setUp(self):
        super().setUp()
        self.box.relocate(["installer/common.sh"], ["/usr/libexec"])
        self.box.stub("curl", CURL_SERVER)
        self.box.stub("docker", DOCKER_COMPOSE_VERSION)
        self.box.stub("uname", "#!/bin/bash\necho x86_64\n")
        self.box.record("sleep")
        self.state("download", self.BINARY)
        self.version = pinned("COMPOSE_PLUGIN_VERSION")
        self.plugin = self.box.path(PLUGIN_DIR + "/docker-compose")
        self.url = "https://github.com/docker/compose/releases/download/%s/docker-compose-linux-x86_64" % self.version

    def install(self):
        return self.bash(INSTALL_COMPOSE, hashlib.sha256(self.BINARY.encode()).hexdigest(), tree=self.box.tree)

    def test_it_is_downloaded_checked_and_made_executable(self):
        result = self.install()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(q.read(self.plugin), self.BINARY)
        self.assertEqual(stat.S_IMODE(os.stat(self.plugin).st_mode), 0o755)
        self.assertEqual(os.listdir(os.path.dirname(self.plugin)), ["docker-compose"])
        self.assertEqual(self.box.calls("curl"), [self.url + " rc=0"])
        self.assertEqual(self.box.calls("sleep"), [])

    def test_a_download_that_fails_first_is_tried_again(self):
        self.state("failing", "2 7 000\n")
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, retry_line(self.url, NO_ANSWER % 7, 2, 5)
                         + retry_line(self.url, NO_ANSWER % 7, 3, 15))
        self.assertEqual(self.box.calls("curl"), [self.url + " rc=7"] * 2 + [self.url + " rc=0"])
        self.assertEqual(self.box.calls("sleep"), ["sleep 5", "sleep 15"])
        self.assertEqual(q.read(self.plugin), self.BINARY)
        self.assertEqual(os.listdir(os.path.dirname(self.plugin)), ["docker-compose"])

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
        # Not a truncated binary in the plugin's place, and no file next
        # to it.
        self.assertEqual(q.read(self.plugin), "an older plugin\n")
        self.assertEqual(os.listdir(os.path.dirname(self.plugin)), ["docker-compose"])


# rpm --import fails for the first N calls, N being the number in
# $STUB/rpm-failures (default: every call). Records its arguments.
RPM = r'''#!/bin/bash
echo "rpm $*" >> "${STUB}/rpm.log"
calls="$(wc -l < "${STUB}/rpm.log")"
if [[ "${calls}" -le "$(cat "${STUB}/rpm-failures" 2>/dev/null || echo 99)" ]]; then
    echo "error: ${*: -1}: import read failed(2)." >&2
    exit 1
fi
'''
DOCKER_KEY_URL = "https://download.docker.com/linux/centos/gpg"
# The key is downloaded into a directory of its own, and rpm imports the file.
DOCKER_KEY_RE = r"^rpm --import \S+/docker\.gpg$"
RHEL9_SETUP = ["dnf -y install dnf-plugins-core",
               "dnf config-manager --add-repo https://download.docker.com/linux/centos/docker-ce.repo"]
RHEL9_INSTALL = "dnf -y install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin jq tar"
NO_KEY = ("[monitoring-install][ERROR] Could not import the key of Docker's repository; the install stops instead "
          "of installing Docker without signature checks\n")
NO_KEY_FILE = "[monitoring-install][ERROR] Could not download Docker's GPG key from %s: %s\n"


class Rhel9DockerKeyTest(CommonCase):
    """installer/os/rhel9.sh, sourced as install.sh sources it, with stubs
    of curl, rpm, dnf, sed, sleep, systemctl and usermod. Up to v3.4.4, a
    failed import of the key of Docker's repository turned gpgcheck off
    there, and dnf installed Docker without checking the packages'
    signatures. The key is downloaded with download, which tries four
    times, and rpm imports the downloaded file."""

    def setUp(self):
        super().setUp()
        self.box.stub("rpm", RPM)
        self.box.stub("curl", CURL_SERVER)
        self.box.record("dnf", "sed", "sleep", "systemctl", "usermod")
        self.state("download", "-----BEGIN PGP PUBLIC KEY BLOCK-----\n")

    def bootstrap(self, rpm_failures=None, download_failures=0):
        self.forget("rpm.log", "dnf.log", "sed.log", "sleep.log", "systemctl.log", "usermod.log", "rpm-failures",
                    "curl.log", "curl-args.log", "failing")
        if rpm_failures is not None:
            self.state("rpm-failures", "%d\n" % rpm_failures)
        if download_failures:
            self.state("failing", "%d 7 000\n" % download_failures)
        return self.bash('OS_ID=rhel OS_VERSION_ID=9.4 PLATFORM_USER=ec2-user\n. "$1/installer/os/rhel9.sh"\n'
                         'echo "bootstrap done"\n')

    def assert_nothing_installed(self):
        # The repository file is not edited, and nothing is installed from
        # the repository.
        self.assertEqual(self.box.calls("sed"), [])
        self.assertEqual(self.box.calls("dnf"), RHEL9_SETUP)
        self.assertEqual(self.box.calls("systemctl") + self.box.calls("usermod"), [])

    def test_a_key_that_cannot_be_imported_stops_the_install(self):
        result = self.bootstrap()
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stderr.endswith(NO_KEY), result.stderr)
        self.assertEqual(result.stdout, "[monitoring-install] Installing docker on rhel 9.4\n")
        # The file was downloaded at the first attempt, and imported once.
        self.assertEqual(self.box.calls("curl"), [DOCKER_KEY_URL + " rc=0"])
        self.assertEqual(len(self.box.calls("rpm")), 1)
        self.assertRegex(self.box.calls("rpm")[0], DOCKER_KEY_RE)
        self.assertEqual(self.box.calls("sleep"), [])
        self.assert_nothing_installed()

    def test_a_key_that_cannot_be_downloaded_stops_the_install(self):
        result = self.bootstrap(rpm_failures=0, download_failures=9)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stderr.endswith(NO_KEY_FILE % (DOCKER_KEY_URL, NO_ANSWER % 7)), result.stderr)
        self.assertEqual(result.stdout, "[monitoring-install] Installing docker on rhel 9.4\n")
        # Four attempts, 5, 15 and 30 s apart, and nothing to import.
        self.assertEqual(self.box.calls("curl"), [DOCKER_KEY_URL + " rc=7"] * 4)
        self.assertEqual(self.box.calls("sleep"), ["sleep 5", "sleep 15", "sleep 30"])
        self.assertEqual(self.box.calls("rpm"), [])
        self.assert_nothing_installed()

    def test_the_key_is_imported_before_the_packages_are_installed(self):
        result = self.bootstrap(rpm_failures=0)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(result.stdout, "[monitoring-install] Installing docker on rhel 9.4\nbootstrap done\n")
        self.assertEqual(self.box.calls("curl"), [DOCKER_KEY_URL + " rc=0"])
        self.assertEqual(len(self.box.calls("rpm")), 1)
        self.assertRegex(self.box.calls("rpm")[0], DOCKER_KEY_RE)
        self.assertEqual(self.box.calls("sleep"), [])
        self.assertEqual(self.box.calls("dnf"), RHEL9_SETUP + [RHEL9_INSTALL])
        self.assertEqual(self.box.calls("systemctl"), ["systemctl enable docker", "systemctl start docker"])
        # installer/install.sh adds the default user to the docker group
        # after this script (add_user_to_docker_group).
        self.assertEqual(self.box.calls("usermod"), [])
        self.assertEqual(self.box.calls("sed"), [])
        # The downloaded key is not left behind.
        self.assertEqual(os.listdir(self.box.tmp), [])

    def test_a_later_attempt_of_the_download_can_succeed(self):
        for failures, sleeps in ((1, ["sleep 5"]), (3, ["sleep 5", "sleep 15", "sleep 30"])):
            with self.subTest(failures=failures):
                result = self.bootstrap(rpm_failures=0, download_failures=failures)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.box.calls("curl"), [DOCKER_KEY_URL + " rc=7"] * failures
                                 + [DOCKER_KEY_URL + " rc=0"])
                self.assertEqual(self.box.calls("sleep"), sleeps)
                self.assertEqual(len(self.box.calls("rpm")), 1)
                self.assertEqual(self.box.calls("dnf")[-1], RHEL9_INSTALL)

    def test_no_os_script_turns_the_signature_check_off(self):
        for name in sorted(os.listdir(OS_DIR)):
            with self.subTest(script=name):
                text = q.read(os.path.join(OS_DIR, name))
                self.assertNotRegex(text, r"gpgcheck\s*=\s*0|--nogpgcheck|--no-gpg-check|--allow-unauthenticated|"
                                          r"trusted=yes|--force-yes")
        # Enterprise Linux 10 downloads and imports the same key, and stops
        # the same way: under set -e, without a fallback.
        rhel10 = q.read(os.path.join(OS_DIR, "rhel10.sh"))
        self.assertIn('\nif ! download %s "${docker_key_dir}/docker.gpg"; then\n' % DOCKER_KEY_URL, rhel10)
        self.assertIn('\nrpm --import "${docker_key_dir}/docker.gpg"\n', rhel10)
        self.assertNotIn("rpm --import https://", rhel10)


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
