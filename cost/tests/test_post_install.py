"""post-install.sh, the script that every node runs at boot.

It parses the arguments, resolves "latest", downloads and extracts the tree,
or with --offline takes the tree baked into the AMI, hands off to
installer/install.sh, and applies --compute-failure when the install fails.
A defect here fails every new node, and on ParallelCluster repeated failures
put the cluster in protected mode.

These tests run the whole script with bash, as an ordinary user, from a copy
whose absolute paths point into a temp root (shell_sandbox.py). Stubs stand
in for curl (GitHub: the releases/latest redirect and the tag and branch
tarballs, with requests that fail first, and the proxy that each request
would go through), sleep, logger, chown and id. The tree that the stub curl
serves holds a stand-in installer/install.sh, which prints what
post-install.sh hands it, writes the node-type and component files when told
to, and exits with the status it is given.
"""
import io
import os
import re
import stat
import tarfile
import unittest

from . import test_queries as q
from .shell_sandbox import Sandbox

SLUG = "aws-samples/aws-parallelcluster-monitoring"
# The absolute paths of post-install.sh that the sandbox moves.
ROOTS = ("/etc/parallelcluster", "/etc/aws-parallelcluster-monitoring", "/var/log", "/var/lib/prometheus", "/opt",
         "/home/ubuntu")
OPTIONS = ("Options: --role login|compute, --compute-failure=continue, --prometheus-retention-size=SIZE, "
           "--offline, --pushgateway=on|off, --imds-root-only, --proxy=URL, --prometheus-memory-limit=SIZE, "
           "--dcgm-exporter-image=IMAGE, --no-gpu-profiling")
USAGE = "Usage: post-install.sh [ref] [repo_slug] [options]. " + OPTIONS
RULE = "============================================================="
# The line above the tail that a failed install prints.
TAIL = "last 80 lines of the installer's output (the full trace is in %s):"
LOGGER = "logger -t aws-parallelcluster-monitoring -p user.warning -- "
RECORD_HEAD = ("# HELP aws_parallelcluster_monitoring_install_failed The monitoring install failed in this "
               "component, and post-install.sh --compute-failure=continue kept the node.\n"
               "# TYPE aws_parallelcluster_monitoring_install_failed gauge\n")

# GitHub. Records "<url> rc=<exit status>" in $STUB/curl.log, and in
# $STUB/curl-proxy.log "<url> proxy=<address>": the proxy that curl takes
# from its environment for an https:// address (https_proxy, then
# HTTPS_PROXY), or none.
#   .../releases/latest   the first N calls exit 7, N being the number in
#                         $STUB/latest-failures. Then -w prints the redirect:
#                         the URL in $STUB/redirect, or the release page of
#                         the tag in $STUB/latest.
#   .../archive/refs/tags/<ref>.tar.gz, .../archive/refs/heads/<ref>.tar.gz
#                         The first N requests for an address fail, when
#                         $STUB/failures has the line "<address> <N> <exit
#                         status> <HTTP status>". Then $STUB/tree.tar.gz when
#                         $STUB/tags or $STUB/branches lists the ref, else 404
#                         (exit 22). A request that fails prints curl's
#                         message on stderr, as curl -S does.
#                         With a fifth word in that line, an HTTP status, a
#                         proxy answers those requests itself, to the
#                         CONNECT that asks it for the connection. curl
#                         reports that as exit status 22, with the proxy's
#                         status in its message and in %{http_connect}, and
#                         000 for the server's.
#   anything else         exit 22
# -w prints its format after the request, with %{http_code},
# %{http_connect} and %{redirect_url} expanded.
CURL = r'''#!/bin/bash
out="" url="" wfmt="" redirect=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        -o) out="$2"; shift 2 ;;
        -w) wfmt="$2"; shift 2 ;;
        --max-time|--connect-timeout) shift 2 ;;
        http*) url="$1"; shift ;;
        *) shift ;;
    esac
done
finish() { # finish <exit status> [<HTTP status> [<the proxy's HTTP status>]]
    wfmt="${wfmt//%\{http_code\}/${2:-200}}"
    wfmt="${wfmt//%\{http_connect\}/${3:-000}}"
    printf '%s' "${wfmt//%\{redirect_url\}/${redirect}}"
    echo "${url} rc=$1" >> "${STUB}/curl.log"
    echo "${url} proxy=${https_proxy:-${HTTPS_PROXY:-none}}" >> "${STUB}/curl-proxy.log"
    exit "$1"
}
fail() { # fail <exit status> <HTTP status> [<the proxy's HTTP status>]
    if [[ "$1" == 22 ]]; then
        echo "curl: (22) The requested URL returned error: ${3:-$2}" >&2
    else
        echo "curl: ($1) no answer from github.com (stub)" >&2
    fi
    finish "$1" "$2" "${3:-}"
}
tarball() { # tarball <list file> <ref>
    local n="" status code connect
    read -r n status code connect \
        < <(awk -v url="${url}" '$1 == url { print $2, $3, $4, $5 }' "${STUB}/failures" 2>/dev/null)
    if [[ -n "${n}" && "$(grep -c -F -- "${url} rc=" "${STUB}/curl.log" 2>/dev/null)" -lt "${n}" ]]; then
        fail "${status}" "${code}" "${connect}"
    fi
    grep -qxF -- "$2" "${STUB}/$1" 2>/dev/null || fail 22 404
    cat "${STUB}/tree.tar.gz" > "${out}"
    finish 0
}
case "${url}" in
    https://github.com/*/releases/latest)
        calls="$(cat "${STUB}/latest-calls" 2>/dev/null || echo 0)"
        echo "$((calls + 1))" > "${STUB}/latest-calls"
        if [[ "${calls}" -lt "$(cat "${STUB}/latest-failures" 2>/dev/null || echo 0)" ]]; then finish 7; fi
        slug="${url#https://github.com/}"
        redirect="https://github.com/${slug%/releases/latest}/releases/tag/$(cat "${STUB}/latest")"
        if [[ -e "${STUB}/redirect" ]]; then redirect="$(cat "${STUB}/redirect")"; fi
        finish 0 302 ;;
    https://github.com/*/archive/refs/tags/*.tar.gz)
        ref="${url##*/refs/tags/}"
        tarball tags "${ref%.tar.gz}" ;;
    https://github.com/*/archive/refs/heads/*.tar.gz)
        ref="${url##*/refs/heads/}"
        tarball branches "${ref%.tar.gz}" ;;
    *) finish 22 ;;
esac
'''
# What the stub curl prints for a request that fails.
NO_ANSWER = "curl: (%d) no answer from github.com (stub)"
HTTP_ERROR = "curl: (22) The requested URL returned error: %d"
# What download makes of a status that a proxy answered itself.
PROXY_ERROR = "the proxy answered with HTTP status %d (" + HTTP_ERROR + ")"
# The end of its line for a status of a proxy that it doesn't try again.
NOT_AGAIN = ". Not tried again. The hosts that a proxy must allow are in 'Network requirements' of README.md"
# id <user>: 0 when $STUB/users lists the user.
ID = '#!/bin/bash\ngrep -qxF -- "${1:-}" "${STUB}/users" 2>/dev/null\n'
# The stand-in for installer/install.sh.
INSTALLER = r'''#!/bin/bash
offline="${MONITORING_OFFLINE:-0}" role="${MONITORING_ROLE:-}" size="${PROMETHEUS_RETENTION_SIZE:-}"
echo "stand-in installer: offline=${offline} role=${role} size=${size} pushgateway=${PUSHGATEWAY:-}"
echo "imds-root-only: ${MONITORING_IMDS_ROOT_ONLY:-not set}"
echo "memory: ${PROMETHEUS_MEMORY_LIMIT:-not set}"
echo "dcgm: image=${DCGM_EXPORTER_IMAGE:-not set} profiling=${MONITORING_GPU_PROFILING:-not set}"
echo "proxy: HTTPS_PROXY=${HTTPS_PROXY-} https_proxy=${https_proxy-} HTTP_PROXY=${HTTP_PROXY-} http_proxy=${http_proxy-}"
echo "no proxy: NO_PROXY=${NO_PROXY-} no_proxy=${no_proxy-} source=${MONITORING_PROXY_SOURCE-}"
echo "other: EXTRA=${EXTRA-} INJECTED=${INJECTED-}"
echo "files: ${MONITORING_NODE_TYPE_FILE:-none} ${MONITORING_COMPONENT_FILE:-none}"
for ((i = 1; i <= ${FAKE_LINES:-0}; i++)); do echo "line ${i}"; done
if [[ -n "${FAKE_NODE_TYPE:-}" ]]; then printf '%s\n' "${FAKE_NODE_TYPE}" > "${MONITORING_NODE_TYPE_FILE}"; fi
# FAKE_COMPONENTS: one component per word.
if [[ -n "${FAKE_COMPONENTS:-}" ]]; then printf '%s\n' ${FAKE_COMPONENTS} > "${MONITORING_COMPONENT_FILE}"; fi
if [[ -n "${FAKE_EMPTY_COMPONENT_FILE:-}" ]]; then : > "${MONITORING_COMPONENT_FILE}"; fi
exit "${FAKE_RC:-0}"
'''


# An installer that starts other processes. A child tells whether
# BASH_XTRACEFD is in its environment: one keeps descriptor 3, and one loses
# it, as the shell that rpm starts for a package's scriptlet.
CHILDREN = r'''#!/bin/bash
echo "its own environment: $(env | grep -c '^BASH_XTRACEFD=')"
child='echo "$0: BASH_XTRACEFD ${BASH_XTRACEFD-is not in its environment}"'
bash -c "${child}" kept-descriptor-3
bash -c "${child}" lost-descriptor-3 3>&-
( echo "in a subshell" )
x="$(echo "in a command substitution")"
echo "${x}"
'''


def tag_url(ref, slug=SLUG):
    return "https://github.com/%s/archive/refs/tags/%s.tar.gz" % (slug, ref)


def branch_url(ref, slug=SLUG):
    return "https://github.com/%s/archive/refs/heads/%s.tar.gz" % (slug, ref)


def latest_url(slug=SLUG):
    return "https://github.com/%s/releases/latest" % slug


def retry_line(url, error, attempt, wait):
    """What download prints before it waits and tries again."""
    return "WARN: could not download %s (%s): attempt %d of 4 in %d s" % (url, error, attempt, wait)


PROXY = "http://proxy.example.com:3128"
OTHER_PROXY = "http://other.example.com:8080"
THREE_HOSTS = "localhost,127.0.0.1,169.254.169.254"
# A proxy that needs credentials. The installer never saves one, and a saved
# file that holds one is not used.
PROXY_PASSWORD = "secret"
PROXY_WITH_PASSWORD = "http://user:%s@proxy.example.com:3128" % PROXY_PASSWORD


def proxy_env(proxy=PROXY, no_proxy=THREE_HOSTS, http=None):
    """proxy.env as installer/install.sh saves it (monitoring_proxy)."""
    http = http or proxy
    return ("HTTPS_PROXY=%s\nhttps_proxy=%s\nHTTP_PROXY=%s\nhttp_proxy=%s\nNO_PROXY=%s\nno_proxy=%s\n"
            % (proxy, proxy, http, http, no_proxy, no_proxy))


class PostInstallCase(unittest.TestCase):
    """The sandbox: GitHub has the tags v9.9 (the latest release) and
    localtest and the branch main, and the node has the user ec2-user."""

    def setUp(self):
        self.box = Sandbox(self)
        self.box.relocate(["post-install.sh"], ROOTS)
        self.script = os.path.join(self.box.tree, "post-install.sh")
        self.box.stub("curl", CURL)
        self.box.stub("id", ID)
        self.box.record("sleep", "logger", "chown")
        self.state("users", "ec2-user\n")
        self.state("latest", "v9.9\n")
        self.state("tags", "v9.9\nlocaltest\n")
        self.state("branches", "main\n")
        self.tarball({"installer/install.sh": INSTALLER, "from": "the tarball\n"})
        for d in ("/var/log", "/opt"):
            os.makedirs(self.box.path(d))
        self.home = self.box.path("/opt/aws-parallelcluster-monitoring")
        self.log = self.box.path("/var/log/parallelcluster-monitoring-install.log")
        self.record = self.box.path("/var/lib/prometheus/node-exporter/monitoring_install.prom")
        self.cfnconfig = self.box.path("/etc/parallelcluster/cfnconfig")
        # Where installer/install.sh saves the proxy of an install.
        self.file = self.box.path("/etc/aws-parallelcluster-monitoring/proxy.env")

    def state(self, name, text):
        return self.box.write(os.path.join(self.box.state, name), text)

    def tarball(self, files):
        """What the stub curl serves: a tarball with one top directory, as
        GitHub's are."""
        with tarfile.open(os.path.join(self.box.state, "tree.tar.gz"), "w:gz") as tar:
            for name, text in files.items():
                data = text.encode()
                info = tarfile.TarInfo("aws-parallelcluster-monitoring-9.9/" + name)
                info.size = len(data)
                info.mode = 0o755
                # Older tar versions warn about a time stamp of 0.
                info.mtime = 1700000000
                tar.addfile(info, io.BytesIO(data))

    def run_script(self, *args, **env):
        return self.box.run(["bash", self.script] + list(args), env=env)

    def forget(self, *names):
        """Remove what the stubs recorded, between two runs of one test."""
        for name in names:
            if os.path.exists(os.path.join(self.box.state, name)):
                os.remove(os.path.join(self.box.state, name))

    def urls(self):
        """The curl calls, as "<url> rc=<exit status>"."""
        return self.box.calls("curl")

    def proxies(self):
        """The proxy of each request, in the order of the requests."""
        return [call.rpartition(" proxy=")[2] for call in self.box.calls("curl-proxy")]

    def handed(self, result):
        """The proxy that the installer got: HTTPS_PROXY, https_proxy,
        HTTP_PROXY, http_proxy, NO_PROXY, no_proxy and
        MONITORING_PROXY_SOURCE."""
        # The installer's trace is between its two lines.
        proxy = re.search(r"^proxy: HTTPS_PROXY=(.*) https_proxy=(.*) HTTP_PROXY=(.*) http_proxy=(.*)$",
                          result.stdout, re.M)
        no_proxy = re.search(r"^no proxy: NO_PROXY=(.*) no_proxy=(.*) source=(.*)$", result.stdout, re.M)
        self.assertIsNotNone(proxy, result.stdout)
        self.assertIsNotNone(no_proxy, result.stdout)
        return proxy.groups() + no_proxy.groups()

    def fail_first(self, url, count, status=7, code="000", proxy_status=""):
        """The first count requests for the address fail: with curl's exit
        status and, for 22, the HTTP status. With proxy_status, a proxy
        answers them itself, with that status."""
        self.state("failures", "%s %d %d %s %s\n" % (url, count, status, code, proxy_status))

    def refused_by_the_proxy(self, url, count, proxy_status):
        """As curl reports a proxy that answers the CONNECT itself: exit
        status 22, no status of the server."""
        self.fail_first(url, count, 22, "000", proxy_status)

    def assert_refused(self, result, stderr):
        """Exit 2 with exactly this message, before anything else happens."""
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr, stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(self.urls(), [])
        self.assertEqual(os.listdir(self.box.tmp), [])
        self.assertFalse(os.path.exists(self.home))
        self.assertFalse(os.path.exists(self.log))

    def handoff_trace(self):
        """The first two lines of the trace: what the bash that runs the
        installer does before the installer's first command."""
        return ["+ export -n BASH_XTRACEFD", "+ . %s" % os.path.join(self.home, "installer", "install.sh")]

    def assert_installed(self, result, handed="offline=0 role= size=", pushgateway=""):
        """The install succeeded, and the installer got these values."""
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("stand-in installer: %s pushgateway=%s\n" % (handed, pushgateway), result.stdout)
        self.assertEqual(q.read(os.path.join(self.home, "from")), "the tarball\n")
        self.assertEqual(os.listdir(self.box.tmp), [])


class ArgumentsTest(PostInstallCase):

    def test_no_argument_and_an_empty_one_resolve_latest(self):
        for args in ((), ("",), ("latest",)):
            with self.subTest(args=args):
                self.forget("curl.log")
                result = self.run_script(*args)
                self.assert_installed(result)
                self.assertEqual(self.urls(), [latest_url() + " rc=0", tag_url("v9.9") + " rc=0"])

    def test_a_ref_skips_the_lookup(self):
        result = self.run_script("localtest")
        self.assert_installed(result)
        self.assertEqual(self.urls(), [tag_url("localtest") + " rc=0"])
        self.assertEqual(result.stderr, "")
        self.assertNotIn("Resolved", result.stdout)

    def test_the_second_argument_is_the_repository(self):
        result = self.run_script("localtest", "example/fork")
        self.assert_installed(result)
        self.assertEqual(self.urls(), [tag_url("localtest", "example/fork") + " rc=0"])
        self.assertIn("fetched tag: %s\n" % tag_url("localtest", "example/fork"), result.stdout)

    def test_latest_is_looked_up_in_the_repository_given(self):
        result = self.run_script("latest", "example/fork")
        self.assert_installed(result)
        self.assertEqual(self.urls(), [latest_url("example/fork") + " rc=0",
                                       tag_url("v9.9", "example/fork") + " rc=0"])

    def test_an_empty_repository_is_the_default_and_a_third_argument_is_ignored(self):
        result = self.run_script("localtest", "", "extra")
        self.assert_installed(result)
        self.assertEqual(result.stderr, "WARN: ignoring extra argument 'extra'\n")
        self.assertEqual(self.urls(), [tag_url("localtest") + " rc=0"])

    def test_options_before_between_and_after_the_positionals(self):
        cases = (
            (("--compute-failure=continue", "localtest", "example/fork"), "offline=0 role= size="),
            (("localtest", "--prometheus-retention-size=20GB", "example/fork"), "offline=0 role= size=20GB"),
            (("localtest", "example/fork", "--role", "login"), "offline=0 role=login size="),
            (("--role=compute", "--compute-failure=fail", "localtest", "example/fork"), "offline=0 role=compute size="),
        )
        for args, handed in cases:
            with self.subTest(args=args):
                self.forget("curl.log")
                result = self.run_script(*args)
                self.assert_installed(result, handed)
                self.assertEqual(result.stderr, "")
                self.assertEqual(self.urls(), [tag_url("localtest", "example/fork") + " rc=0"])

    def test_role(self):
        # The value of --role is not a positional argument.
        for args, role in ((("--role", "login", "localtest"), "login"), (("localtest", "--role=compute"), "compute"),
                           (("--role", "compute"), "compute")):
            with self.subTest(args=args):
                result = self.run_script(*args)
                self.assert_installed(result, "offline=0 role=%s size=" % role)
                self.assertEqual(result.stderr, "")

    def test_a_bad_or_missing_role_is_refused(self):
        cases = ((("localtest", "--role"), ""), (("--role", "head", "localtest"), "head"),
                 (("localtest", "--role=admin"), "admin"), (("--role=",), ""),
                 (("--role", "--offline"), "--offline"), (("--role", "Login"), "Login"))
        for args, value in cases:
            with self.subTest(args=args):
                self.assert_refused(self.run_script(*args),
                                    "ERROR: --role must be login or compute, not '%s'\n%s\n" % (value, USAGE))

    def test_imds_root_only_reaches_the_installer(self):
        # installer/install.sh applies it, on AWS PCS login nodes.
        for args in (("localtest", "--imds-root-only"), ("--imds-root-only", "localtest"),
                     ("--role", "login", "--imds-root-only", "localtest", "example/fork"),
                     ("localtest", "--compute-failure=continue", "--imds-root-only")):
            with self.subTest(args=args):
                result = self.run_script(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("imds-root-only: 1\n", result.stdout)
                self.assertEqual(result.stderr, "")

    def test_imds_root_only_is_off_by_default(self):
        result = self.run_script("localtest")
        self.assert_installed(result)
        self.assertIn("imds-root-only: not set\n", result.stdout)

    def test_imds_root_only_takes_no_value(self):
        for option in ("--imds-root-only=yes", "--imds-root-only=1", "--imds-root-only="):
            with self.subTest(option=option):
                self.assert_refused(self.run_script("localtest", option),
                                    "ERROR: unknown option '%s'. %s\n" % (option, OPTIONS))

    def test_unknown_options_are_refused(self):
        for option in ("--bogus", "--compute-failure=maybe", "--compute-failure", "--prometheus-retention-size=",
                       "--prometheus-retention-size", "--offline=yes", "--pushgateway", "--pushgateway=", "-x",
                       "--prometheus-memory-limit=", "--prometheus-memory-limit", "--prometheus-memory=6GB",
                       "--dcgm-exporter-image=", "--dcgm-exporter-image", "--no-gpu-profiling=yes",
                       "--no-gpu-profiling=", "--gpu-profiling"):
            for args in ((option, "localtest"), ("localtest", option)):
                with self.subTest(args=args):
                    self.assert_refused(self.run_script(*args),
                                        "ERROR: unknown option '%s'. %s\n" % (option, OPTIONS))

    def test_a_valid_size_reaches_the_installer(self):
        for size in ("20GB", "1B", "512MB", "3TB"):
            with self.subTest(option=size):
                self.assert_installed(self.run_script("localtest", "--prometheus-retention-size=" + size),
                                      "offline=0 role= size=" + size)
            with self.subTest(environment=size):
                self.assert_installed(self.run_script("localtest", PROMETHEUS_RETENTION_SIZE=size),
                                      "offline=0 role= size=" + size)

    def test_the_option_wins_over_the_environment(self):
        result = self.run_script("localtest", "--prometheus-retention-size=16GB", PROMETHEUS_RETENTION_SIZE="20GB")
        self.assert_installed(result, "offline=0 role= size=16GB")

    def test_an_invalid_size_is_refused_before_any_download(self):
        for size in ("20G", "0GB", "1.5GB", "20gb", "GB", "20 GB", "-1GB"):
            message = ("ERROR: Invalid Prometheus retention size '%s': use a whole number followed by B, KB, MB, GB, "
                       "TB, PB or EB, for example 20GB\n" % size)
            with self.subTest(option=size):
                self.assert_refused(self.run_script("localtest", "--prometheus-retention-size=" + size), message)
            with self.subTest(environment=size):
                self.assert_refused(self.run_script("localtest", PROMETHEUS_RETENTION_SIZE=size), message)

    def test_an_empty_size_in_the_environment_is_no_size(self):
        self.assert_installed(self.run_script("localtest", PROMETHEUS_RETENTION_SIZE=""))

    def test_the_pushgateway_choice_reaches_the_installer(self):
        for value in ("on", "off"):
            with self.subTest(option=value):
                result = self.run_script("localtest", "--pushgateway=" + value)
                self.assert_installed(result, pushgateway=value)
                self.assertEqual(result.stderr, "")
            with self.subTest(environment=value):
                self.assert_installed(self.run_script("localtest", PUSHGATEWAY=value), pushgateway=value)
        # Anywhere among the arguments, as every option.
        self.assert_installed(self.run_script("--pushgateway=on", "localtest", "example/fork", "--role", "login"),
                              "offline=0 role=login size=", pushgateway="on")

    def test_without_the_option_the_installer_decides(self):
        # No choice is handed on: the installer keeps a saved one, or off.
        for env in ({}, {"PUSHGATEWAY": ""}):
            with self.subTest(environment=env):
                self.assert_installed(self.run_script("localtest", **env), pushgateway="")

    def test_the_pushgateway_option_wins_over_the_environment(self):
        self.assert_installed(self.run_script("localtest", "--pushgateway=off", PUSHGATEWAY="on"), pushgateway="off")
        self.assert_installed(self.run_script("localtest", "--pushgateway=on", PUSHGATEWAY="maybe"), pushgateway="on")

    def test_another_pushgateway_value_is_refused_before_any_download(self):
        for value in ("maybe", "ON", "On", "1", "true", "on ", "off;id"):
            message = "ERROR: --pushgateway must be on or off, not '%s'\n" % value
            with self.subTest(option=value):
                self.assert_refused(self.run_script("localtest", "--pushgateway=" + value), message)
            with self.subTest(environment=value):
                self.assert_refused(self.run_script("localtest", PUSHGATEWAY=value), message)

    def test_a_valid_memory_limit_reaches_the_installer(self):
        # installer/install.sh saves it, on head and login nodes.
        for limit in ("6GB", "512MB", "1GB", "999999999MB"):
            for label, result in (("option", self.run_script("localtest", "--prometheus-memory-limit=" + limit)),
                                  ("environment", self.run_script("localtest", PROMETHEUS_MEMORY_LIMIT=limit))):
                with self.subTest(limit=limit, given=label):
                    self.assert_installed(result)
                    self.assertIn("memory: %s\n" % limit, result.stdout)
                    self.assertEqual(result.stderr, "")

    def test_no_memory_limit_by_default(self):
        result = self.run_script("localtest")
        self.assert_installed(result)
        self.assertIn("memory: not set\n", result.stdout)

    def test_the_memory_option_wins_over_the_environment(self):
        result = self.run_script("--prometheus-memory-limit=4GB", "localtest", PROMETHEUS_MEMORY_LIMIT="6GB")
        self.assert_installed(result)
        self.assertIn("memory: 4GB\n", result.stdout)

    def test_an_invalid_memory_limit_is_refused_before_any_download(self):
        for limit in ("6G", "0GB", "1.5GB", "6gb", "GB", "6 GB", "-1GB", "06GB", "6TB", "6KB", "6144m", "6144",
                      "1234567890MB", "6GB;id"):
            message = ("ERROR: Invalid Prometheus memory limit '%s': use a whole number followed by MB or GB, for "
                       "example 6GB\n" % limit)
            with self.subTest(option=limit):
                self.assert_refused(self.run_script("localtest", "--prometheus-memory-limit=" + limit), message)
            with self.subTest(environment=limit):
                self.assert_refused(self.run_script("localtest", PROMETHEUS_MEMORY_LIMIT=limit), message)

    def test_an_empty_memory_limit_in_the_environment_is_no_limit(self):
        result = self.run_script("localtest", PROMETHEUS_MEMORY_LIMIT="")
        self.assert_installed(result)
        self.assertIn("memory: not set\n", result.stdout)

    def test_the_gpu_options_reach_the_installer(self):
        # installer/install.sh saves them, on GPU compute nodes.
        image = "registry.example.com/monitoring/dcgm-exporter:4.7.0-4.9.0"
        cases = (
            (("localtest", "--dcgm-exporter-image=" + image), {}, "image=%s profiling=not set" % image),
            (("--no-gpu-profiling", "localtest"), {}, "image=not set profiling=off"),
            (("--no-gpu-profiling", "localtest", "example/fork", "--dcgm-exporter-image=" + image), {},
             "image=%s profiling=off" % image),
            (("localtest",), {"DCGM_EXPORTER_IMAGE": image}, "image=%s profiling=not set" % image),
            (("localtest",), {"MONITORING_GPU_PROFILING": "off"}, "image=not set profiling=off"),
            (("localtest",), {"MONITORING_GPU_PROFILING": "on"}, "image=not set profiling=on"),
            (("localtest",), {"DCGM_EXPORTER_IMAGE": "", "MONITORING_GPU_PROFILING": ""},
             "image=not set profiling=not set"),
            (("localtest",), {}, "image=not set profiling=not set"),
            # The options win over the environment.
            (("localtest", "--dcgm-exporter-image=" + image, "--no-gpu-profiling"),
             {"DCGM_EXPORTER_IMAGE": "other.example.com/dcgm-exporter:1", "MONITORING_GPU_PROFILING": "on"},
             "image=%s profiling=off" % image),
        )
        for args, env, handed in cases:
            with self.subTest(args=args, env=env):
                result = self.run_script(*args, **env)
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                self.assertIn("dcgm: %s\n" % handed, result.stdout)

    def test_a_value_that_is_no_image_name_is_refused_before_any_download(self):
        for image in ("bad image", "image;id", "$(id)", "-image", "image'quote", "A" * 256):
            message = ("ERROR: Invalid dcgm-exporter image '%s': use an image name of letters, digits and . _ / : @ "
                       "-, 255 characters at most, for example nvcr.io/nvidia/k8s/dcgm-exporter:4.7.0-4.9.0\n"
                       % image)
            with self.subTest(option=image):
                self.assert_refused(self.run_script("localtest", "--dcgm-exporter-image=" + image), message)
            with self.subTest(environment=image):
                self.assert_refused(self.run_script("localtest", DCGM_EXPORTER_IMAGE=image), message)

    def test_a_profiling_value_that_is_neither_on_nor_off_is_refused_before_any_download(self):
        for value in ("of", "OFF", "0", "false", "off;id"):
            with self.subTest(value=value):
                self.assert_refused(self.run_script("localtest", MONITORING_GPU_PROFILING=value),
                                    "ERROR: MONITORING_GPU_PROFILING must be on or off, not '%s'\n" % value)


class ResolveLatestTest(PostInstallCase):

    def test_the_resolved_line(self):
        result = self.run_script()
        self.assert_installed(result)
        self.assertEqual(result.stdout.split("\n")[0], "Resolved 'latest' → v9.9 (%s)" % latest_url())

    def test_three_attempts_then_the_error(self):
        self.state("latest-failures", "3\n")
        result = self.run_script("latest")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.urls(), [latest_url() + " rc=7"] * 3)
        self.assertEqual(self.box.calls("sleep"), ["sleep 5", "sleep 10"])
        self.assertEqual(result.stderr, "\n".join((
            "ERROR: could not resolve latest from %s (redirect: none); not falling back to another version. "
            "Pass a release tag instead of latest to skip this lookup" % latest_url(),
            RULE, "monitoring install FAILED with exit 1", RULE, "")))
        self.assertEqual(result.stdout, "")
        self.assertFalse(os.path.exists(self.home))
        self.assertFalse(os.path.exists(self.log))
        self.assertEqual(os.listdir(self.box.tmp), [])

    def test_it_succeeds_on_a_later_attempt(self):
        for failures, sleeps in ((1, ["sleep 5"]), (2, ["sleep 5", "sleep 10"])):
            with self.subTest(failures=failures):
                self.forget("curl.log", "sleep.log", "latest-calls")
                self.state("latest-failures", "%d\n" % failures)
                result = self.run_script("latest")
                self.assert_installed(result)
                self.assertEqual(self.urls(), [latest_url() + " rc=7"] * failures
                                 + [latest_url() + " rc=0", tag_url("v9.9") + " rc=0"])
                self.assertEqual(self.box.calls("sleep"), sleeps)

    def test_a_redirect_that_names_no_release_tag_is_refused(self):
        # A repository without a release redirects to its releases page.
        cases = (("no release", "https://github.com/%s/releases" % SLUG),
                 ("a tag with a space", "https://github.com/%s/releases/tag/v1 x" % SLUG),
                 ("a tag with a quote and a semicolon", "https://github.com/%s/releases/tag/v1';id" % SLUG),
                 ("a tag with a slash", "https://github.com/%s/releases/tag/v1/x" % SLUG),
                 ("an empty tag", "https://github.com/%s/releases/tag/" % SLUG))
        for label, redirect in cases:
            with self.subTest(redirect=label):
                self.forget("curl.log", "sleep.log")
                self.state("redirect", redirect)
                result = self.run_script()
                self.assertEqual(result.returncode, 1)
                self.assertEqual(self.urls(), [latest_url() + " rc=0"] * 3)
                self.assertEqual(self.box.calls("sleep"), ["sleep 5", "sleep 10"])
                self.assertIn("ERROR: could not resolve latest from %s (redirect: %s); not falling back to another "
                              "version." % (latest_url(), redirect), result.stderr)
                self.assertFalse(os.path.exists(self.home))


class DownloadTest(PostInstallCase):

    def test_the_tag_first(self):
        # localtest is a tag and a branch: the tag wins.
        self.state("branches", "main\nlocaltest\n")
        result = self.run_script("localtest")
        self.assert_installed(result)
        self.assertEqual(self.urls(), [tag_url("localtest") + " rc=0"])
        self.assertEqual(result.stdout.split("\n")[0], "fetched tag: " + tag_url("localtest"))

    def test_then_the_branch(self):
        # GitHub answers 404 for the tag: it is asked once, without a wait
        # or a message.
        result = self.run_script("main")
        self.assert_installed(result)
        self.assertEqual(self.urls(), [tag_url("main") + " rc=22", branch_url("main") + " rc=0"])
        self.assertEqual(result.stdout.split("\n")[0], "fetched branch: " + branch_url("main"))
        self.assertEqual(self.box.calls("sleep"), [])
        self.assertEqual(result.stderr, "")

    def test_neither_a_tag_nor_a_branch(self):
        result = self.run_script("nosuchref")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.urls(), [tag_url("nosuchref") + " rc=22", branch_url("nosuchref") + " rc=22"])
        # The two addresses, each asked once, with GitHub's answer. No log
        # tail: the installer didn't run.
        self.assertEqual(result.stderr, "\n".join((
            "ERROR: no tag and no branch nosuchref: %s (%s) and %s (%s) were each asked once"
            % (tag_url("nosuchref"), HTTP_ERROR % 404, branch_url("nosuchref"), HTTP_ERROR % 404),
            "ERROR: could not fetch nosuchref from %s" % SLUG, RULE, "monitoring install FAILED with exit 1", RULE,
            "")))
        self.assertEqual(self.box.calls("sleep"), [])
        self.assertFalse(os.path.exists(self.log))
        self.assertEqual(self.box.calls("chown"), [])
        self.assertEqual(os.listdir(self.box.tmp), [])

    def test_a_download_that_fails_once_is_tried_again(self):
        url = tag_url("localtest")
        self.fail_first(url, 1)
        result = self.run_script("localtest")
        self.assert_installed(result)
        self.assertEqual(self.urls(), [url + " rc=7", url + " rc=0"])
        self.assertEqual(self.box.calls("sleep"), ["sleep 5"])
        self.assertEqual(result.stderr, retry_line(url, NO_ANSWER % 7, 2, 5) + "\n")
        self.assertEqual(result.stdout.split("\n")[0], "fetched tag: " + url)

    def test_what_is_tried_again(self):
        # No answer, a timeout, and the HTTP statuses that a later request
        # can change.
        url = tag_url("localtest")
        for status, code, error in ((6, "000", NO_ANSWER % 6), (28, "000", NO_ANSWER % 28),
                                    (22, "408", HTTP_ERROR % 408), (22, "429", HTTP_ERROR % 429),
                                    (22, "500", HTTP_ERROR % 500), (22, "503", HTTP_ERROR % 503)):
            with self.subTest(status=status, code=code):
                self.forget("curl.log", "sleep.log")
                self.fail_first(url, 1, status, code)
                result = self.run_script("localtest")
                self.assert_installed(result)
                self.assertEqual(self.urls(), ["%s rc=%d" % (url, status), url + " rc=0"])
                self.assertEqual(result.stderr, retry_line(url, error, 2, 5) + "\n")

    def test_the_waits_are_5_15_and_30_seconds(self):
        url = tag_url("localtest")
        self.fail_first(url, 3)
        result = self.run_script("localtest")
        self.assert_installed(result)
        self.assertEqual(self.urls(), [url + " rc=7"] * 3 + [url + " rc=0"])
        self.assertEqual(self.box.calls("sleep"), ["sleep 5", "sleep 15", "sleep 30"])
        self.assertEqual(result.stderr, "".join(retry_line(url, NO_ANSWER % 7, attempt, wait) + "\n"
                                                for attempt, wait in ((2, 5), (3, 15), (4, 30))))

    def test_a_branch_is_tried_again_too(self):
        self.fail_first(branch_url("main"), 2, 22, "502")
        result = self.run_script("main")
        self.assert_installed(result)
        self.assertEqual(self.urls(), [tag_url("main") + " rc=22"] + [branch_url("main") + " rc=22"] * 2
                         + [branch_url("main") + " rc=0"])
        self.assertEqual(self.box.calls("sleep"), ["sleep 5", "sleep 15"])

    def test_four_failures_end_the_install_without_trying_the_branch(self):
        # main is a branch: a tag that can't be reached is not "no such tag".
        url = tag_url("main")
        self.fail_first(url, 4)
        result = self.run_script("main")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.urls(), [url + " rc=7"] * 4)
        self.assertEqual(self.box.calls("sleep"), ["sleep 5", "sleep 15", "sleep 30"])
        self.assertEqual(result.stderr, "\n".join((
            retry_line(url, NO_ANSWER % 7, 2, 5), retry_line(url, NO_ANSWER % 7, 3, 15),
            retry_line(url, NO_ANSWER % 7, 4, 30),
            "ERROR: could not download %s after 4 attempts: %s" % (url, NO_ANSWER % 7),
            "ERROR: could not fetch main from %s" % SLUG, RULE, "monitoring install FAILED with exit 1", RULE, "")))
        self.assertEqual(result.stdout, "")
        self.assertEqual(os.listdir(self.home), [])
        self.assertFalse(os.path.exists(self.log))
        self.assertEqual(os.listdir(self.box.tmp), [])

    def test_a_server_that_keeps_failing_ends_the_install_too(self):
        url = tag_url("localtest")
        self.fail_first(url, 9, 22, "503")
        result = self.run_script("localtest")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.urls(), [url + " rc=22"] * 4)
        self.assertIn("ERROR: could not download %s after 4 attempts: %s\n" % (url, HTTP_ERROR % 503), result.stderr)

    def test_a_status_of_the_proxy_is_tried_again(self):
        # Behind a proxy, a network error on the way to GitHub arrives as
        # the proxy's own 5xx, to the CONNECT: curl exits 22 without a
        # status of the server.
        url = tag_url("localtest")
        for proxy_status in (408, 429, 500, 502, 503, 504):
            with self.subTest(proxy_status=proxy_status):
                self.forget("curl.log", "sleep.log")
                self.refused_by_the_proxy(url, 1, proxy_status)
                result = self.run_script("localtest")
                self.assert_installed(result)
                self.assertEqual(self.urls(), [url + " rc=22", url + " rc=0"])
                self.assertEqual(self.box.calls("sleep"), ["sleep 5"])
                self.assertEqual(result.stderr,
                                 retry_line(url, PROXY_ERROR % (proxy_status, proxy_status), 2, 5) + "\n")

    def test_a_proxy_that_keeps_failing_ends_the_install_without_trying_the_branch(self):
        # main is a branch. The proxy's 503 for the tag's address is not
        # GitHub's "no such tag": the branch is not asked.
        url = tag_url("main")
        error = PROXY_ERROR % (503, 503)
        self.refused_by_the_proxy(url, 9, 503)
        result = self.run_script("main")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.urls(), [url + " rc=22"] * 4)
        self.assertEqual(self.box.calls("sleep"), ["sleep 5", "sleep 15", "sleep 30"])
        self.assertEqual(result.stderr, "\n".join((
            retry_line(url, error, 2, 5), retry_line(url, error, 3, 15), retry_line(url, error, 4, 30),
            "ERROR: could not download %s after 4 attempts: %s" % (url, error),
            "ERROR: could not fetch main from %s" % SLUG, RULE, "monitoring install FAILED with exit 1", RULE, "")))
        self.assertEqual(result.stdout, "")
        self.assertFalse(os.path.exists(self.log))

    def test_a_proxy_that_refuses_the_address_ends_the_install_at_once(self):
        # A proxy whose rules don't allow the host answers 403, and one
        # that wants credentials 407. Neither changes at the next attempt,
        # and neither says that GitHub has no such tag: one request, the
        # address and the status, and no request for the branch.
        url = tag_url("main")
        for proxy_status in (403, 407):
            with self.subTest(proxy_status=proxy_status):
                self.forget("curl.log", "sleep.log")
                self.refused_by_the_proxy(url, 9, proxy_status)
                result = self.run_script("main")
                self.assertEqual(result.returncode, 1)
                self.assertEqual(self.urls(), [url + " rc=22"])
                self.assertEqual(self.box.calls("sleep"), [])
                self.assertEqual(result.stderr, "\n".join((
                    "ERROR: could not download %s after 1 attempt: %s%s"
                    % (url, PROXY_ERROR % (proxy_status, proxy_status), NOT_AGAIN),
                    "ERROR: could not fetch main from %s" % SLUG, RULE, "monitoring install FAILED with exit 1",
                    RULE, "")))
                self.assertEqual(result.stdout, "")
                self.assertFalse(os.path.exists(self.log))

    def test_a_proxy_that_refuses_the_branch_names_its_address(self):
        # GitHub has no such tag, and the proxy refuses the branch's
        # address: the message names that address and the proxy's status.
        url = branch_url("main")
        self.refused_by_the_proxy(url, 9, 403)
        result = self.run_script("main")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.urls(), [tag_url("main") + " rc=22", url + " rc=22"])
        self.assertEqual(result.stderr, "\n".join((
            "ERROR: could not download %s after 1 attempt: %s%s" % (url, PROXY_ERROR % (403, 403), NOT_AGAIN),
            "ERROR: could not fetch main from %s" % SLUG, RULE, "monitoring install FAILED with exit 1", RULE, "")))

    def test_a_download_that_keeps_failing_is_kept_on_a_parallelcluster_compute_node(self):
        self.box.write(self.cfnconfig, "cfn_node_type=ComputeFleet\ncfn_cluster_user=ec2-user\n")
        url = tag_url("localtest")
        self.fail_first(url, 4)
        result = self.run_script("localtest", "--compute-failure=continue")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.urls(), [url + " rc=7"] * 4)
        self.assertIn("ERROR: could not download %s after 4 attempts: %s\n" % (url, NO_ANSWER % 7), result.stderr)
        self.assertIn("(component: download)", result.stderr)
        self.assertEqual(q.read(self.record), RECORD_HEAD
                         + 'aws_parallelcluster_monitoring_install_failed{component="download"} 1\n')
        self.assertFalse(os.path.exists(self.log))

    def test_the_download_replaces_the_tree_and_removes_the_bake_marker(self):
        self.box.write(os.path.join(self.home, "from"), "an earlier install\n")
        self.box.write(os.path.join(self.home, "installer", "install.sh"), "#!/bin/bash\nexit 9\n", 0o755)
        self.box.write(os.path.join(self.home, ".ami-bake"), "MONITORING_REF=v1.0\n")
        result = self.run_script("localtest")
        self.assert_installed(result)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".ami-bake")))
        # The tarball's one top directory is not part of the installed tree.
        self.assertEqual(sorted(os.listdir(self.home)), [".installed-ref", "from", "installer"])

    def test_the_tree_goes_to_the_cluster_user(self):
        result = self.run_script("localtest")
        self.assert_installed(result)
        self.assertEqual(self.box.calls("chown"), ["chown -R ec2-user:ec2-user " + self.home])

    def test_nginxs_key_and_certificate_go_back_to_root(self):
        # On a head or login node that an earlier run set up: the installer
        # keeps the key, and it is root's.
        key = os.path.join(self.home, "nginx", "ssl", "nginx.key")
        self.box.write(key, "the key of an earlier run\n", 0o600)
        result = self.run_script("localtest")
        self.assert_installed(result)
        self.assertEqual(self.box.calls("chown"), ["chown -R ec2-user:ec2-user " + self.home,
                                                   "chown -R root:root " + os.path.dirname(key)])
        # The download doesn't touch it.
        self.assertEqual(q.read(key), "the key of an earlier run\n")
        self.assertEqual(stat.S_IMODE(os.stat(key).st_mode), 0o600)


class InstalledRefTest(PostInstallCase):
    """.installed-ref in the tree: the version that post-install.sh
    installed. installer/install.sh exports it for Prometheus
    (write_version_metric in installer/common.sh)."""

    def setUp(self):
        super().setUp()
        self.recorded = os.path.join(self.home, ".installed-ref")

    def test_a_tag(self):
        self.assert_installed(self.run_script("localtest"))
        self.assertEqual(q.read(self.recorded), "localtest\n")
        self.assertEqual(stat.S_IMODE(os.stat(self.recorded).st_mode), 0o644)

    def test_latest_is_the_release_that_it_resolved_to(self):
        for args in ((), ("latest",)):
            with self.subTest(args=args):
                self.assert_installed(self.run_script(*args))
                self.assertEqual(q.read(self.recorded), "v9.9\n")

    def test_a_branch(self):
        self.assert_installed(self.run_script("main"))
        self.assertEqual(q.read(self.recorded), "main\n")

    def test_a_later_download_replaces_it(self):
        self.assert_installed(self.run_script("main"))
        self.assert_installed(self.run_script("localtest", "example/fork"))
        self.assertEqual(q.read(self.recorded), "localtest\n")

    def test_a_download_that_fails_leaves_it_with_the_tree_that_is_there(self):
        self.assert_installed(self.run_script("localtest"))
        result = self.run_script("nosuchref")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(q.read(self.recorded), "localtest\n")

    def test_offline_writes_none_and_removes_the_one_of_an_earlier_download(self):
        # With --offline the tree is the one that the AMI build baked,
        # whose version its marker names.
        marker = os.path.join(self.home, ".ami-bake")
        self.box.write(marker, "MONITORING_REF=v9.9\nMONITORING_REPO_SLUG=%s\n" % SLUG)
        self.box.write(os.path.join(self.home, "installer", "install.sh"), INSTALLER, 0o755)
        for label, recorded in (("a baked tree", None), ("a tree with the ref of an earlier download", "v1.0\n")):
            with self.subTest(tree=label):
                if recorded is not None:
                    self.box.write(self.recorded, recorded)
                result = self.run_script("--offline")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(os.path.exists(self.recorded))
                self.assertEqual(q.read(marker), "MONITORING_REF=v9.9\nMONITORING_REPO_SLUG=%s\n" % SLUG)
                self.assertEqual(self.urls(), [])

    def test_an_offline_run_that_is_refused_changes_nothing(self):
        # No marker: the tree is the one of a download.
        self.assert_installed(self.run_script("localtest"))
        result = self.run_script("--offline")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(q.read(self.recorded), "localtest\n")


class SavedProxyTest(PostInstallCase):
    """load_saved_proxy: the proxy that an earlier install saved. sudo and
    Systems Manager start a re-run or an upgrade without the environment of
    the first boot, and on a cluster whose only way out is a proxy the
    downloads would then reach nothing."""

    USING = "Using the proxy %s, which an earlier install saved in %s"
    NOTHING = ("",) * 7

    def test_a_saved_proxy_is_used_for_the_downloads_and_handed_to_the_installer(self):
        no_proxy = "10.0.0.11," + THREE_HOSTS
        self.box.write(self.file, proxy_env(no_proxy=no_proxy))
        result = self.run_script("latest")
        self.assert_installed(result)
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout.split("\n")[0], self.USING % (PROXY, self.file))
        # The lookup of latest and the tarball both go through it.
        self.assertEqual(self.urls(), [latest_url() + " rc=0", tag_url("v9.9") + " rc=0"])
        self.assertEqual(self.proxies(), [PROXY, PROXY])
        self.assertEqual(self.handed(result), (PROXY, PROXY, PROXY, PROXY, no_proxy, no_proxy, "saved"))
        self.assertEqual(q.read(self.file), proxy_env(no_proxy=no_proxy))

    def test_a_proxy_in_the_environment_wins(self):
        # The file is not read. installer/install.sh completes and saves
        # what the environment has.
        self.box.write(self.file, proxy_env(OTHER_PROXY))
        for name in ("HTTPS_PROXY", "https_proxy"):
            with self.subTest(variable=name):
                self.forget("curl.log", "curl-proxy.log")
                result = self.run_script("localtest", **{name: PROXY})
                self.assert_installed(result)
                self.assertNotIn("Using the proxy", result.stdout)
                self.assertEqual(self.proxies(), [PROXY])
                given = tuple(PROXY if n == name else "" for n in ("HTTPS_PROXY", "https_proxy"))
                self.assertEqual(self.handed(result), given + ("",) * 5)
        self.assertEqual(q.read(self.file), proxy_env(OTHER_PROXY))

    def test_without_a_saved_proxy_nothing_is_set(self):
        # A head or login node without a proxy has the file, empty.
        for label, text in (("no file", None), ("an empty file", ""), ("a comment", "# no proxy\n")):
            with self.subTest(saved=label):
                self.forget("curl.log", "curl-proxy.log")
                if text is not None:
                    self.box.write(self.file, text)
                result = self.run_script("localtest")
                self.assert_installed(result)
                self.assertEqual(result.stderr, "")
                self.assertEqual(result.stdout.split("\n")[0], "fetched tag: " + tag_url("localtest"))
                self.assertEqual(self.proxies(), ["none"])
                self.assertEqual(self.handed(result), self.NOTHING)

    def test_a_file_with_another_line_is_read_for_its_six_names_only(self):
        # The file is never sourced: no other variable, and no command.
        marker = os.path.join(self.box.dir, "marker")
        self.box.write(self.file, "# the proxy of this cluster\n" + proxy_env() + "EXTRA=1\nexport INJECTED=1\n"
                       "MONITORING_ROLE=login\nPROMETHEUS_RETENTION_SIZE=1B\nPATH=/nonexistent\n"
                       "$(touch %s)\n`touch %s`\ntouch %s\n" % (marker, marker, marker))
        result = self.run_script("localtest")
        self.assert_installed(result)
        self.assertEqual(self.handed(result), (PROXY, PROXY, PROXY, PROXY, THREE_HOSTS, THREE_HOSTS, "saved"))
        self.assertIn("\nother: EXTRA= INJECTED=\n", result.stdout)
        self.assertFalse(os.path.exists(marker))

    def test_the_other_values_of_the_file(self):
        no_proxy = "10.0.0.11,.example.com," + THREE_HOSTS
        cases = (
            ("another proxy for http:// addresses", proxy_env(http=OTHER_PROXY, no_proxy=no_proxy),
             (PROXY, PROXY, OTHER_PROXY, OTHER_PROXY, no_proxy, no_proxy)),
            # installer/install.sh completes the hosts.
            ("the HTTPS proxy alone", "HTTPS_PROXY=%s\n" % PROXY, (PROXY,) * 4 + ("", "")),
            ("no newline at the end", "HTTPS_PROXY=%s" % PROXY, (PROXY,) * 4 + ("", "")),
            ("lowercase lines alone", "https_proxy=%s\nhttp_proxy=%s\nno_proxy=%s\n" % (PROXY, OTHER_PROXY, no_proxy),
             (PROXY, PROXY, OTHER_PROXY, OTHER_PROXY, no_proxy, no_proxy)),
            ("the uppercase line wins", "https_proxy=%s\nHTTPS_PROXY=%s\nhttps_proxy=%s\n"
             % (OTHER_PROXY, PROXY, OTHER_PROXY), (PROXY,) * 4 + ("", "")),
            ("an HTTP proxy with credentials, and hosts that are none",
             "HTTPS_PROXY=%s\nHTTP_PROXY=%s\nNO_PROXY=a b;$(id)\n" % (PROXY, PROXY_WITH_PASSWORD),
             (PROXY,) * 4 + ("", "")),
        )
        for label, text, want in cases:
            with self.subTest(saved=label):
                self.forget("curl.log", "curl-proxy.log")
                self.box.write(self.file, text)
                result = self.run_script("localtest")
                self.assert_installed(result)
                self.assertEqual(result.stdout.split("\n")[0], self.USING % (PROXY, self.file))
                self.assertEqual(self.proxies(), [PROXY])
                self.assertEqual(self.handed(result), want + ("saved",))
                self.assertNotIn(PROXY_PASSWORD, result.stdout + result.stderr)

    def test_a_saved_address_that_is_no_proxy_address_is_not_used(self):
        for value in (PROXY_WITH_PASSWORD, "http://user@proxy.example.com:3128", "proxy.example.com:3128",
                      "socks5://proxy.example.com:1080", "http://proxy.example.com:3128/path",
                      "http://proxy.example.com:3128;id", "http://$(id):3128", "http://proxy example.com", ""):
            with self.subTest(saved=value):
                self.forget("curl.log", "curl-proxy.log")
                self.box.write(self.file, proxy_env(value))
                result = self.run_script("localtest")
                self.assert_installed(result)
                self.assertNotIn("Using the proxy", result.stdout)
                self.assertEqual(self.proxies(), ["none"])
                self.assertEqual(self.handed(result), self.NOTHING)
                self.assertNotIn(PROXY_PASSWORD, result.stdout + result.stderr)

    def test_offline_downloads_nothing_and_leaves_the_file_to_the_installer(self):
        self.box.write(os.path.join(self.home, ".ami-bake"), "MONITORING_REF=v9.9\nMONITORING_REPO_SLUG=%s\n" % SLUG)
        self.box.write(os.path.join(self.home, "installer", "install.sh"), INSTALLER, 0o755)
        self.box.write(self.file, proxy_env())
        result = self.run_script("--offline")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.urls(), [])
        self.assertNotIn("Using the proxy", result.stdout)
        self.assertEqual(self.handed(result), self.NOTHING)


class ProxyOptionTest(PostInstallCase):
    """--proxy=URL: the proxy of a node whose environment doesn't name it,
    as on AWS PCS, where a node lifecycle action can't set a variable."""

    OPTION = "--proxy=" + PROXY
    INVALID = ("ERROR: Invalid proxy address '%s': use http://<host>[:<port>] or https://<host>[:<port>], for "
               "example http://proxy.example.com:3128\n")
    WITH_CREDENTIALS = ("ERROR: --proxy takes a proxy address without a user name or a password: a proxy that needs "
                        "credentials is not supported, because the address is saved where local accounts can read "
                        "it\n")

    def test_the_proxy_is_used_for_the_downloads_and_reaches_the_installer(self):
        for args in ((self.OPTION, "latest"), ("latest", self.OPTION),
                     ("--role", "login", self.OPTION, "latest", "example/fork"),
                     ("latest", "--compute-failure=continue", self.OPTION)):
            with self.subTest(args=args):
                self.forget("curl.log", "curl-proxy.log")
                result = self.run_script(*args)
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                # The lookup of latest and the tarball.
                self.assertEqual(self.proxies(), [PROXY, PROXY])
                # installer/install.sh completes NO_PROXY, and saves the six.
                self.assertEqual(self.handed(result), (PROXY,) * 4 + ("", "", "option"))

    def test_the_option_wins_over_the_environment_and_over_the_saved_proxy(self):
        self.box.write(self.file, proxy_env(OTHER_PROXY))
        result = self.run_script("localtest", self.OPTION, HTTPS_PROXY=OTHER_PROXY, https_proxy=OTHER_PROXY,
                                 HTTP_PROXY=OTHER_PROXY, http_proxy=OTHER_PROXY, NO_PROXY="10.0.0.11")
        self.assert_installed(result)
        self.assertNotIn("Using the proxy", result.stdout)
        self.assertEqual(self.proxies(), [PROXY])
        self.assertEqual(self.handed(result), (PROXY,) * 4 + ("10.0.0.11", "", "option"))
        self.assertEqual(q.read(self.file), proxy_env(OTHER_PROXY))

    def test_a_slash_at_the_end_is_not_part_of_the_address(self):
        result = self.run_script("localtest", self.OPTION + "/")
        self.assert_installed(result)
        self.assertEqual(self.handed(result), (PROXY,) * 4 + ("", "", "option"))

    def test_what_is_accepted(self):
        for value in ("https://proxy.example.com", "http://10.0.0.10:3128", "http://[2001:db8::10]:3128",
                      "http://proxy:8080"):
            with self.subTest(value=value):
                self.forget("curl.log", "curl-proxy.log")
                result = self.run_script("localtest", "--proxy=" + value)
                self.assert_installed(result)
                self.assertEqual(self.proxies(), [value])
                self.assertEqual(self.handed(result), (value,) * 4 + ("", "", "option"))

    def test_an_address_of_another_form_is_refused_before_any_download(self):
        for value in ("proxy.example.com:3128", "3128", "socks5://proxy.example.com:1080",
                      "http://proxy.example.com:3128/path", "http://proxy example.com:3128", "http://",
                      "http://proxy.example.com:port", "http://proxy.example.com:3128;id", "http://$(id):3128"):
            for args in (("localtest", "--proxy=" + value), ("--proxy=" + value, "localtest")):
                with self.subTest(args=args):
                    self.assert_refused(self.run_script(*args), self.INVALID % value)

    def test_an_address_with_a_user_name_or_a_password_is_refused_and_not_printed(self):
        for value in (PROXY_WITH_PASSWORD, "http://user@proxy.example.com:3128",
                      "https://user:%s@proxy.example.com" % PROXY_PASSWORD):
            with self.subTest(value=value):
                self.assert_refused(self.run_script("localtest", "--proxy=" + value), self.WITH_CREDENTIALS)

    def test_the_option_needs_a_value(self):
        for args in (("localtest", "--proxy"), ("localtest", "--proxy="), ("--proxy", PROXY, "localtest")):
            with self.subTest(args=args):
                option = [arg for arg in args if arg.startswith("--proxy")][0]
                self.assert_refused(self.run_script(*args), "ERROR: unknown option '%s'. %s\n" % (option, OPTIONS))


class ClusterUserTest(PostInstallCase):

    def user(self, users, home_ubuntu=False):
        self.state("users", "".join(user + "\n" for user in users))
        if home_ubuntu:
            os.makedirs(self.box.path("/home/ubuntu"), exist_ok=True)
        self.forget("chown.log")
        self.assert_installed(self.run_script("localtest"))
        calls = self.box.calls("chown")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].split()[:2] + calls[0].split()[3:], ["chown", "-R", self.home])
        owner, _, group = calls[0].split()[2].partition(":")
        self.assertEqual(owner, group)
        return owner

    def test_without_cfnconfig(self):
        self.assertEqual(self.user(["ec2-user"]), "ec2-user")
        self.assertEqual(self.user(["ec2-user", "rocky"]), "ec2-user")
        self.assertEqual(self.user(["rocky"]), "rocky")
        # Neither user: the default.
        self.assertEqual(self.user([]), "ec2-user")
        # A user ubuntu without /home/ubuntu doesn't make it an Ubuntu AMI.
        self.assertEqual(self.user(["ec2-user", "ubuntu"]), "ec2-user")
        self.assertEqual(self.user(["ec2-user"], home_ubuntu=True), "ec2-user")
        self.assertEqual(self.user(["ec2-user", "ubuntu"], home_ubuntu=True), "ubuntu")

    def test_cfnconfig_names_the_user(self):
        self.box.write(self.cfnconfig, "cfn_node_type=HeadNode\ncfn_cluster_user=centos\n")
        self.assertEqual(self.user(["ec2-user", "ubuntu"], home_ubuntu=True), "centos")

    def test_the_installer_finds_the_same_user(self):
        # post-install.sh runs before the tree exists, so it has its own
        # lookup, and the installer has default_cluster_user in
        # installer/common.sh, for AWS PCS, Amazon RES and the AMI build.
        # When the two differed, the tree went to one user and the docker
        # group to another, who didn't exist on a Rocky Linux desktop.
        self.box.relocate(["installer/common.sh"], ["/home/ubuntu"])
        cases = ((["ec2-user"], False, "ec2-user"), (["rocky"], False, "rocky"), ([], False, "ec2-user"),
                 (["ec2-user", "rocky"], False, "ec2-user"), (["ec2-user", "ubuntu"], False, "ec2-user"),
                 (["rocky", "ubuntu"], False, "rocky"), (["ubuntu"], False, "ec2-user"),
                 (["ubuntu"], True, "ubuntu"), (["ec2-user", "ubuntu"], True, "ubuntu"),
                 (["rocky", "ubuntu"], True, "ubuntu"), (["ec2-user"], True, "ec2-user"), ([], True, "ec2-user"))
        for users, home_ubuntu, want in cases:
            with self.subTest(users=users, home_ubuntu=home_ubuntu):
                from_post_install = self.user(users, home_ubuntu)
                result = self.box.run(["bash", "-c", '. "$1/installer/common.sh"\ndefault_cluster_user\n', "_",
                                       self.box.tree])
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                self.assertEqual((from_post_install, result.stdout), (want, want + "\n"))


class HandoffTest(PostInstallCase):

    def test_the_install_log(self):
        # A log that an older release left world-readable.
        self.box.write(self.log, "an earlier run\n", 0o644)
        result = self.run_script("localtest", FAKE_LINES="3")
        self.assert_installed(result)
        self.assertEqual(stat.S_IMODE(os.stat(self.log).st_mode), 0o600)
        log = q.read(self.log).split("\n")
        self.assertNotIn("an earlier run", log)
        output = ["stand-in installer: offline=0 role= size= pushgateway=",
                  "imds-root-only: not set", "memory: not set", "dcgm: image=not set profiling=not set",
                  "proxy: HTTPS_PROXY= https_proxy= HTTP_PROXY= http_proxy=", "no proxy: NO_PROXY= no_proxy= source=",
                  "other: EXTRA= INJECTED=",
                  "files: %s" % " ".join(re.search(r"^files: (\S+) (\S+)$", result.stdout, re.M).groups()),
                  "line 1", "line 2", "line 3"]
        # The installer runs under bash -x. Its output goes to standard
        # output and to the log; the trace only to the log, which is
        # root-only. Up to v3.4.4 the trace went to standard output too.
        self.assertEqual(result.stdout.split("\n")[-len(output) - 1:], output + [""])
        self.assertEqual([line for line in result.stdout.split("\n") if line.startswith("+")], [])
        self.assertEqual(result.stderr, "")
        self.assertEqual([line for line in log if line and not line.startswith("+")], output)
        trace = [line for line in log if line.startswith("+")]
        # The bash that runs the installer takes BASH_XTRACEFD out of its
        # environment, then reads install.sh, whose commands are one level
        # down in the trace.
        self.assertEqual(trace[:2], self.handoff_trace())
        self.assertIn("++ echo 'line 3'", trace)
        self.assertEqual(trace[-1], "++ exit 0")
        self.assertGreater(len(trace), 10)

    def test_the_installers_error_output_is_not_traced_either(self):
        # stderr joins stdout: on standard output and in the log, once.
        self.tarball({"installer/install.sh": "#!/bin/bash\necho 'to stderr' >&2\necho 'to stdout'\n",
                      "from": "the tarball\n"})
        result = self.run_script("localtest")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split("\n")[-3:], ["to stderr", "to stdout", ""])
        self.assertEqual(result.stderr, "")
        log = q.read(self.log).split("\n")
        self.assertEqual([line for line in log if line and not line.startswith("+")], ["to stderr", "to stdout"])
        self.assertEqual([line for line in log if line.startswith("+")],
                         self.handoff_trace() + ["++ echo 'to stderr'", "++ echo 'to stdout'"])

    def test_nothing_that_the_installer_starts_finds_the_trace_variable(self):
        # BASH_XTRACEFD stays with the installer's shell. A bash that finds
        # it in its environment and has no descriptor 3 prints an error on
        # its standard error. rpm closes the descriptor before it runs a
        # package's scriptlet, and /bin/sh is bash on Amazon Linux, RHEL and
        # Rocky Linux, so with the variable in the installer's environment
        # each scriptlet of the OS bootstrap printed that line into the
        # installer's output. This installer has no line about the variable,
        # as the installer of every release up to v3.4.4: post-install.sh of
        # the main branch also starts those, on a node whose argument names
        # an earlier release.
        self.tarball({"installer/install.sh": CHILDREN, "from": "the tarball\n"})
        result = self.run_script("localtest")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        output = ["its own environment: 0",
                  "kept-descriptor-3: BASH_XTRACEFD is not in its environment",
                  "lost-descriptor-3: BASH_XTRACEFD is not in its environment",
                  "in a subshell", "in a command substitution"]
        self.assertEqual(result.stdout.split("\n")[-len(output) - 1:], output + [""])
        log = q.read(self.log).split("\n")
        self.assertEqual([line for line in log if line and not line.startswith("+")], output)
        for text in (result.stdout, "\n".join(log)):
            self.assertNotIn("invalid value for trace file descriptor", text)
        # The installer's shell, its subshells and its command substitutions
        # still trace to the log.
        trace = [line for line in log if line.startswith("+")]
        self.assertEqual(trace[:2], self.handoff_trace())
        for line in ("++ echo 'in a subshell'", "+++ echo 'in a command substitution'",
                     "++ echo 'in a command substitution'"):
            self.assertIn(line, trace)

    def test_the_exit_status_is_the_installers(self):
        for status in (1, 3, 42):
            with self.subTest(status=status):
                result = self.run_script("localtest", FAKE_RC=str(status))
                self.assertEqual(result.returncode, status)

    def test_the_installer_gets_the_two_file_names(self):
        result = self.run_script("localtest", FAKE_NODE_TYPE="compute", FAKE_COMPONENTS="exporters")
        self.assert_installed(result)
        # Both are in the work directory, which is private and gone.
        m = re.search(r"^files: (\S+)/node-type (\S+)/component$", result.stdout, re.M)
        self.assertIsNotNone(m, result.stdout)
        self.assertEqual(m.group(1), m.group(2))
        self.assertEqual(os.path.dirname(m.group(1)), self.box.tmp)
        self.assertFalse(os.path.exists(m.group(1)))


class FailureTest(PostInstallCase):

    def warn(self, status, components, ran=True, recorded=True):
        if recorded:
            seen = ("%s records it as aws_parallelcluster_monitoring_install_failed: Prometheus on the head or "
                    "login node raises MonitoringInstallFailed while this node's node_exporter answers, and "
                    "ComputeNodeNotMonitored after 15 minutes when it doesn't. The next install that succeeds "
                    "deletes the file." % self.record)
        else:
            seen = ("Could not write %s, so only ComputeNodeNotMonitored can flag this node, after 15 minutes "
                    "without node_exporter." % self.record)
        if ran:
            see = "See %s." % self.log
        else:
            see = ("The installer didn't run, so %s doesn't cover this run: see the error that post-install.sh "
                   "printed before this line." % self.log)
        return ("WARN: monitoring install failed with exit %d on this compute node (component: %s); continuing "
                "because of --compute-failure=continue. %s %s" % (status, components, seen, see))

    def assert_kept(self, result, status, components, ran=True):
        """Exit 0, with the banner, the WARN line, one logger call and the
        record of the failed components."""
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stderr.split("\n")
        warn = self.warn(status, ", ".join(components), ran)
        self.assertEqual(lines[-2:], [warn, ""])
        self.assertIn("monitoring install FAILED with exit %d" % status, lines)
        self.assertNotIn("applies to compute nodes only", result.stderr)
        self.assertEqual(self.box.calls("logger"), [LOGGER + warn])
        self.assertEqual(q.read(self.record), RECORD_HEAD + "".join(
            'aws_parallelcluster_monitoring_install_failed{component="%s"} 1\n' % c for c in components))
        self.assertEqual(stat.S_IMODE(os.stat(self.record).st_mode), 0o644)
        self.assertEqual(os.listdir(os.path.dirname(self.record)), [os.path.basename(self.record)])
        self.assertEqual(os.listdir(self.box.tmp), [])

    def assert_fatal(self, result, status, who):
        """The failure's exit status and, with --compute-failure=continue,
        the line that names the node; no WARN line, logger call or record."""
        self.assertEqual(result.returncode, status)
        if who is None:
            self.assertNotIn("applies to compute nodes only", result.stderr)
        else:
            self.assertEqual(result.stderr.split("\n")[-2:], [
                "--compute-failure=continue applies to compute nodes only (this node: %s); the failure is fatal"
                % who, ""])
        self.assertNotIn("WARN:", result.stderr)
        self.assertEqual(self.box.calls("logger"), [])
        self.assertFalse(os.path.exists(self.record))
        self.assertEqual(os.listdir(self.box.tmp), [])

    def test_the_banner_and_the_log_tail(self):
        result = self.run_script("localtest", FAKE_RC="3", FAKE_LINES="100")
        self.assertEqual(result.returncode, 3)
        lines = result.stderr.split("\n")
        self.assertEqual(lines[:4], [RULE, "monitoring install FAILED with exit 3", TAIL % self.log, RULE])
        # The last 80 lines of what the installer printed, and no line of
        # its trace, which is in the log only.
        self.assertEqual(lines[4:-1], ["line %d" % i for i in range(21, 101)])
        log = q.read(self.log).split("\n")[:-1]
        self.assertGreater(len(log), 200)
        self.assertIn("++ echo 'line 100'", log)
        self.assertEqual([line for line in lines if line.startswith("+")], [])
        self.assert_fatal(result, 3, None)

    def test_a_failure_is_fatal_by_default_also_on_a_compute_node(self):
        for args in (("localtest",), ("localtest", "--compute-failure=fail")):
            with self.subTest(args=args):
                result = self.run_script(*args, FAKE_RC="3", FAKE_NODE_TYPE="compute")
                self.assert_fatal(result, 3, None)

    def test_kept_on_a_compute_node_that_the_installer_identified(self):
        # No cfnconfig: the role comes from the node-type file, as on PCS.
        result = self.run_script("localtest", "--compute-failure=continue", FAKE_RC="3", FAKE_NODE_TYPE="compute",
                                 FAKE_COMPONENTS="exporters")
        self.assert_kept(result, 3, ["exporters"])
        self.assertIn(TAIL % self.log, result.stderr.split("\n"))

    def test_one_series_per_component(self):
        result = self.run_script("localtest", "--compute-failure=continue", FAKE_RC="1", FAKE_NODE_TYPE="compute",
                                 FAKE_COMPONENTS="node-exporter dcgm-exporter")
        self.assert_kept(result, 1, ["node-exporter", "dcgm-exporter"])

    def test_the_component_is_installer_without_a_component_file(self):
        for label, env in (("no file", {}), ("an empty file", {"FAKE_EMPTY_COMPONENT_FILE": "1"})):
            with self.subTest(component_file=label):
                self.forget("logger.log")
                result = self.run_script("localtest", "--compute-failure=continue", FAKE_RC="5",
                                         FAKE_NODE_TYPE="compute", **env)
                self.assert_kept(result, 5, ["installer"])

    def test_kept_before_the_installer_ran_on_a_parallelcluster_compute_node(self):
        # The download fails: cfnconfig names the node, the component is
        # download, and the WARN line doesn't send to the install log.
        self.box.write(self.cfnconfig, "cfn_node_type=ComputeFleet\ncfn_cluster_user=ec2-user\n")
        result = self.run_script("nosuchref", "--compute-failure=continue")
        self.assert_kept(result, 1, ["download"], ran=False)
        self.assertEqual(result.stderr.split("\n")[:5], [
            "ERROR: no tag and no branch nosuchref: %s (%s) and %s (%s) were each asked once"
            % (tag_url("nosuchref"), HTTP_ERROR % 404, branch_url("nosuchref"), HTTP_ERROR % 404),
            "ERROR: could not fetch nosuchref from %s" % SLUG, RULE, "monitoring install FAILED with exit 1", RULE])
        self.assertNotIn("last 80 lines", result.stderr)
        self.assertFalse(os.path.exists(self.log))

    def test_kept_when_the_installer_failed_before_it_identified_the_node(self):
        self.box.write(self.cfnconfig, "cfn_node_type=ComputeFleet\ncfn_cluster_user=ec2-user\n")
        result = self.run_script("localtest", "--compute-failure=continue", FAKE_RC="4")
        self.assert_kept(result, 4, ["installer"])

    def test_the_node_type_file_wins_over_cfnconfig(self):
        self.box.write(self.cfnconfig, "cfn_node_type=ComputeFleet\ncfn_cluster_user=ec2-user\n")
        result = self.run_script("localtest", "--compute-failure=continue", FAKE_RC="4", FAKE_NODE_TYPE="login")
        self.assert_fatal(result, 4, "login")

    def test_fatal_on_every_other_node(self):
        for who in ("head", "login", "RES desktop"):
            with self.subTest(node_type_file=who):
                result = self.run_script("localtest", "--compute-failure=continue", FAKE_RC="3", FAKE_NODE_TYPE=who)
                self.assert_fatal(result, 3, who)
        with self.subTest(node="not identified"):
            result = self.run_script("localtest", "--compute-failure=continue", FAKE_RC="3")
            self.assert_fatal(result, 3, "not identified")
            result = self.run_script("nosuchref", "--compute-failure=continue")
            self.assert_fatal(result, 1, "not identified")
        for node_type, who in (("HeadNode", "head"), ("LoginNode", "LoginNode")):
            with self.subTest(cfn_node_type=node_type):
                self.box.write(self.cfnconfig, "cfn_node_type=%s\ncfn_cluster_user=ec2-user\n" % node_type)
                result = self.run_script("nosuchref", "--compute-failure=continue")
                self.assert_fatal(result, 1, who)

    def test_a_record_that_cannot_be_written(self):
        # A file where the record's directory would be.
        self.box.write(self.box.path("/var/lib/prometheus"), "")
        result = self.run_script("localtest", "--compute-failure=continue", FAKE_RC="3", FAKE_NODE_TYPE="compute",
                                 FAKE_COMPONENTS="exporters")
        self.assertEqual(result.returncode, 0, result.stderr)
        warn = self.warn(3, "exporters", recorded=False)
        self.assertEqual(result.stderr.split("\n")[-2:], [warn, ""])
        self.assertEqual(self.box.calls("logger"), [LOGGER + warn])

    def test_a_failing_logger_changes_nothing(self):
        self.box.stub("logger", "#!/bin/bash\nexit 1\n")
        result = self.run_script("localtest", "--compute-failure=continue", FAKE_RC="3", FAKE_NODE_TYPE="compute")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(os.path.exists(self.record))


class OfflineTest(PostInstallCase):
    """--offline: the tree that the AMI build baked, with its marker."""

    def bake(self, ref="v9.9", installer=True):
        self.box.write(os.path.join(self.home, ".ami-bake"),
                       "MONITORING_REF=%s\nMONITORING_REPO_SLUG=%s\n" % (ref, SLUG))
        self.box.write(os.path.join(self.home, "from"), "the AMI\n")
        if installer:
            self.box.write(os.path.join(self.home, "installer", "install.sh"), INSTALLER, 0o755)

    def assert_refused_offline(self, result, message):
        """Exit 1 with the message and the banner, and no download."""
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "\n".join((message, RULE, "monitoring install FAILED with exit 1", RULE, "")))
        self.assertEqual(result.stdout, "")
        self.assertEqual(self.urls(), [])
        self.assertFalse(os.path.exists(self.log))
        self.assertEqual(os.listdir(self.box.tmp), [])

    def test_the_baked_tree_is_used_as_it_is(self):
        self.bake()
        for args in (("--offline",), ("v9.9", "--offline"), ("--offline", "v9.9"), ("", "--offline")):
            with self.subTest(args=args):
                result = self.run_script(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.split("\n")[0],
                                 "Offline mode: using v9.9 baked into this AMI (%s); no download" % self.home)
                self.assertIn("\nstand-in installer: offline=1 role= size= pushgateway=\n", result.stdout)
                self.assertEqual(self.urls(), [])
                self.assertEqual(q.read(os.path.join(self.home, "from")), "the AMI\n")
                self.assertTrue(os.path.exists(os.path.join(self.home, ".ami-bake")))
                self.assertEqual(self.box.calls("chown")[-1], "chown -R ec2-user:ec2-user " + self.home)
                self.assertEqual(os.listdir(self.box.tmp), [])

    def test_the_repository_argument_is_not_used(self):
        self.bake()
        result = self.run_script("v9.9", "example/fork", "--offline")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.urls(), [])

    def test_no_marker(self):
        missing = ("ERROR: offline mode needs the monitoring tree that parallelcluster-setup/build-ami.sh bakes into "
                   "the AMI; %s not found")
        with self.subTest(tree="none"):
            self.assert_refused_offline(self.run_script("--offline"), missing % os.path.join(self.home, ".ami-bake"))
        with self.subTest(tree="from a download, without the marker"):
            self.assert_installed(self.run_script("localtest"))
            self.forget("curl.log")
            os.remove(self.log)
            self.assert_refused_offline(self.run_script("--offline"), missing % os.path.join(self.home, ".ami-bake"))

    def test_a_marker_without_the_installer(self):
        self.bake(installer=False)
        self.assert_refused_offline(self.run_script("--offline"), (
            "ERROR: offline mode needs the monitoring tree that parallelcluster-setup/build-ami.sh bakes into the "
            "AMI; %s not found") % os.path.join(self.home, "installer", "install.sh"))

    def test_latest_is_refused(self):
        self.bake()
        for args in (("latest", "--offline"), ("--offline", "latest")):
            with self.subTest(args=args):
                self.assert_refused_offline(self.run_script(*args), (
                    "ERROR: offline mode can't resolve latest (it needs GitHub); this AMI holds v9.9: pass that "
                    "version or none"))

    def test_another_version_is_refused(self):
        self.bake()
        self.assert_refused_offline(self.run_script("v1.0", "--offline"), (
            "ERROR: Args ask for v1.0, but this AMI holds v9.9: rebuild the AMI or change Args"))

    def test_a_failure_before_the_installer_names_the_baked_tree(self):
        self.box.write(self.cfnconfig, "cfn_node_type=ComputeFleet\ncfn_cluster_user=ec2-user\n")
        result = self.run_script("--offline", "--compute-failure=continue")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("(component: baked-tree)", result.stderr)
        self.assertEqual(q.read(self.record), RECORD_HEAD
                         + 'aws_parallelcluster_monitoring_install_failed{component="baked-tree"} 1\n')
        self.assertEqual(self.urls(), [])


if __name__ == "__main__":
    unittest.main()
