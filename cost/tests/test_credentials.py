"""How the containers that call AWS on head and login nodes get credentials.

custom-metrics/refresh-ec2-credentials.sh, run as root every 5 minutes by
prometheus-creds-refresh.timer, writes the instance role's credentials from
IMDS to /run/prometheus-ec2-creds: process.json, which the AWS SDKs of
prometheus, grafana and cloudwatch-exporter read through credential_process
(compose/aws-config). Each SDK reads process.json again when its
credentials expire, so the script restarts no container. A restart left the
container's port free for a moment, about once an hour. Up to v3.4.4 the
script also wrote the static credentials file of earlier releases, a second
copy of the key that nothing read: it now deletes that file.

RefreshScriptTest runs the script with bash and stubs of curl (IMDS),
getent, chown and docker. It needs jq. Without jq it is skipped, unless
MONITORING_TESTS_REQUIRE_JQ=1, as in CI's configs job, makes it fail.
"""
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest

from . import test_queries as q
from .test_units import shell_function

SCRIPT = os.path.join(q.REPO, "custom-metrics", "refresh-ec2-credentials.sh")
AWS_CONFIG = os.path.join(q.REPO, "compose", "aws-config")
HEAD_YML = os.path.join(q.REPO, "compose", "head.yml")
COMMON_SH = os.path.join(q.REPO, "installer", "common.sh")
INSTALL_SH = os.path.join(q.REPO, "installer", "install.sh")
CONFIG_DIR = "/etc/aws-parallelcluster-monitoring/aws"
GROUP = "monitoring-creds"


def code_lines(text):
    """The lines of a shell script, without comments."""
    lines = []
    for line in text.split("\n"):
        line = re.sub(r"(^|\s)#.*$", "", line)
        if line.strip():
            lines.append(line)
    return lines


def default_creds_dir():
    """The directory that the script writes to when no test sets another."""
    m = re.search(r'^CREDS_DIR="\$\{REFRESH_CREDS_TEST_DIR:-([^}]+)\}"$', q.read(SCRIPT), re.M)
    if m is None:
        raise AssertionError("no CREDS_DIR line in %s" % SCRIPT)
    return m.group(1)


class RefreshScriptStaticTest(unittest.TestCase):

    def test_no_docker_command(self):
        hits = [line for line in code_lines(q.read(SCRIPT)) if re.search(r"\bdocker\b", line)]
        self.assertEqual(hits, [])

    def test_default_directory(self):
        self.assertEqual(default_creds_dir(), "/run/prometheus-ec2-creds")


class AwsConfigTest(unittest.TestCase):

    def test_only_a_credential_process(self):
        lines = [line.strip() for line in q.read(AWS_CONFIG).split("\n")
                 if line.strip() and not line.lstrip().startswith(("#", ";"))]
        self.assertEqual(lines, ["[default]",
                                 "credential_process = /bin/cat /run/prometheus-ec2-creds/process.json"])
        self.assertEqual(lines[1].split()[-1], default_creds_dir() + "/process.json")

    def test_installed_where_compose_points(self):
        common = q.read(COMMON_SH)
        etc_dir = re.search(r"^MONITORING_ETC_DIR=(\S+)$", common, re.M).group(1)
        m = re.search(r'^\s*install -m 0644 -o root -g root "\$\{MONITORING_HOME\}/compose/aws-config" (\S+)$',
                      shell_function(common, "install_aws_config"), re.M)
        self.assertIsNotNone(m)
        installed = m.group(1).strip('"').replace("${MONITORING_ETC_DIR}", etc_dir)
        self.assertEqual(set(re.findall(r"'AWS_CONFIG_FILE=([^']*)'", q.read(HEAD_YML))), {installed})
        self.assertEqual(os.path.dirname(installed), CONFIG_DIR)
        # Before the containers start: an AWS SDK that starts without the
        # configuration falls back to IMDS, which Imds.Secured closes.
        lines = [line.strip() for line in q.read(INSTALL_SH).split("\n")]
        first_compose = next(i for i, line in enumerate(lines) if line.startswith("docker compose"))
        self.assertLess(lines.index("install_aws_config"), first_compose)

    def test_compose_head(self):
        head = q.read(HEAD_YML)
        self.assertEqual(head.count("'AWS_CONFIG_FILE=%s/config'" % CONFIG_DIR), 3)
        self.assertEqual(head.count("'AWS_SHARED_CREDENTIALS_FILE=/nonexistent'"), 3)
        self.assertEqual(head.count("'%s:%s:ro'" % (CONFIG_DIR, CONFIG_DIR)), 3)
        self.assertNotIn("/run/prometheus-ec2-creds/credentials", head)


# IMDSv2: the token, the role's name, then the role's credentials.
CURL = r'''#!/bin/sh
[ -z "$STUB_CURL_FAIL" ] || { echo "curl: (28) Connection timed out after 5000 milliseconds" >&2; exit 28; }
url=""
for arg; do
    case "$arg" in http://*) url="$arg" ;; esac
done
case "$url" in
    */latest/api/token) printf 'stub-token' ;;
    */iam/security-credentials/) printf 'stub-role' ;;
    */iam/security-credentials/stub-role) cat "$STUB_CREDS" ;;
    *) exit 22 ;;
esac
'''
GETENT = '#!/bin/sh\n[ -z "$STUB_GETENT_FAIL" ] || exit 2\n[ "$*" = "group %s" ] && echo "%s:x:990:"\n' % (
    GROUP, GROUP)
# Logs its arguments to $STUB_LOGS/NAME.log, then exits with STATUS.
LOGGER = '#!/bin/sh\nprintf \'%%s\\n\' "$*" >> "$STUB_LOGS/%s.log"\nexit %d\n'


def imds_answer(key, **changes):
    """The answer of IMDS's security-credentials/<role>, with changes; a
    change to None removes the field."""
    answer = {"Code": "Success", "LastUpdated": "2026-12-16T14:00:00Z", "Type": "AWS-HMAC",
              "AccessKeyId": key, "SecretAccessKey": "secret-of-" + key, "Token": "token-of-" + key,
              "Expiration": "2026-12-16T20:30:00Z"}
    answer.update(changes)
    return {k: v for k, v in answer.items() if v is not None}


class RefreshScriptTest(unittest.TestCase):
    """The script with stubs first on PATH: curl answers as IMDS does, getent
    knows the group, chown logs its arguments, and docker logs them and
    fails. chown changes nothing, so the files keep the test's owner."""

    @classmethod
    def setUpClass(cls):
        if shutil.which("jq") is None:
            if os.environ.get("MONITORING_TESTS_REQUIRE_JQ") == "1":
                raise AssertionError("jq is not on PATH, and MONITORING_TESTS_REQUIRE_JQ=1 requires these tests")
            raise unittest.SkipTest("needs jq, which is not on PATH")

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.bin = os.path.join(self.dir, "bin")
        os.mkdir(self.bin)
        for name, text in (("curl", CURL), ("getent", GETENT), ("chown", LOGGER % ("chown", 0)),
                           ("docker", LOGGER % ("docker", 1))):
            path = os.path.join(self.bin, name)
            with open(path, "w") as f:
                f.write(text)
            os.chmod(path, 0o755)
        self.creds = os.path.join(self.dir, "creds")
        self.answer = os.path.join(self.dir, "imds.json")

    def run_script(self, answer, **env):
        with open(self.answer, "w") as f:
            json.dump(answer, f)
        env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"], STUB_LOGS=self.dir,
                   STUB_CREDS=self.answer, REFRESH_CREDS_TEST_DIR=self.creds, **env)
        return subprocess.run(["bash", SCRIPT], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, env=env)

    def log(self, name):
        path = os.path.join(self.dir, name + ".log")
        return q.read(path).split("\n")[:-1] if os.path.exists(path) else []

    def files(self):
        """{name: (content, inode)} of the files in the directory."""
        found = {}
        for name in sorted(os.listdir(self.creds)):
            path = os.path.join(self.creds, name)
            found[name] = (q.read(path), os.stat(path).st_ino)
        return found

    def test_writes_process_json_and_no_other_file(self):
        result = self.run_script(imds_answer("ASIAKEYONE"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(q.read(os.path.join(self.creds, "process.json"))), {
            "Version": 1, "AccessKeyId": "ASIAKEYONE", "SecretAccessKey": "secret-of-ASIAKEYONE",
            "SessionToken": "token-of-ASIAKEYONE", "Expiration": "2026-12-16T20:30:00Z"})
        # No second copy of the key: up to v3.4.4 the script also wrote the
        # static credentials file, which nothing read.
        self.assertEqual(os.listdir(self.creds), ["process.json"])
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.creds, "process.json")).st_mode), 0o640)
        self.assertEqual(stat.S_IMODE(os.stat(self.creds).st_mode), 0o750)
        owner = "root:" + GROUP
        self.assertEqual(self.log("chown"), ["%s %s" % (owner, self.creds),
                                             "%s %s/process.json.tmp" % (owner, self.creds)])
        self.assertEqual(self.log("docker"), [])

    def test_the_static_credentials_file_of_an_earlier_release_is_deleted(self):
        static = os.path.join(self.creds, "credentials")
        for label, env in (("a run that writes the key", {}), ("a run that IMDS doesn't answer",
                                                               {"STUB_CURL_FAIL": "1"})):
            with self.subTest(run=label):
                os.makedirs(self.creds, exist_ok=True)
                with open(static, "w") as f:
                    f.write("[default]\naws_access_key_id = ASIAKEYONE\naws_secret_access_key = secret-of-ASIAKEYONE\n")
                self.run_script(imds_answer("ASIAKEYTWO"), **env)
                self.assertFalse(os.path.exists(static))
        self.assertEqual(self.log("docker"), [])

    def test_the_script_names_the_static_file_only_to_delete_it(self):
        lines = [line.strip() for line in code_lines(q.read(SCRIPT))
                 if re.search(r"CREDS_DIR\}/credentials|CREDS_FILE|aws_access_key_id", line)]
        self.assertEqual(lines, ['rm -f "${CREDS_DIR}/credentials"'])

    def test_a_new_key_restarts_nothing(self):
        # A new access key ID is what made earlier releases restart the
        # containers.
        self.assertEqual(self.run_script(imds_answer("ASIAKEYONE")).returncode, 0)
        result = self.run_script(imds_answer("ASIAKEYTWO", Expiration="2026-12-16T21:30:00Z"))
        self.assertEqual(result.returncode, 0, result.stderr)
        process = json.loads(q.read(os.path.join(self.creds, "process.json")))
        self.assertEqual((process["AccessKeyId"], process["Expiration"]), ("ASIAKEYTWO", "2026-12-16T21:30:00Z"))
        self.assertEqual(os.listdir(self.creds), ["process.json"])
        self.assertEqual(self.log("docker"), [])

    def test_an_incomplete_answer_keeps_the_last_good_file(self):
        self.assertEqual(self.run_script(imds_answer("ASIAKEYONE")).returncode, 0)
        before = self.files()
        for label, answer in (("no Token", imds_answer("ASIAKEYTWO", Token=None)),
                              ("Code Failed", imds_answer("ASIAKEYTWO", Code="Failed")),
                              ("an empty AccessKeyId", imds_answer("ASIAKEYTWO", AccessKeyId=""))):
            with self.subTest(answer=label):
                result = self.run_script(answer)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("ERROR: IMDS gave no complete credentials", result.stderr)
                self.assertNotIn("secret-of-ASIAKEYTWO", result.stdout + result.stderr)
                self.assertEqual(self.files(), before)
                self.assertEqual(self.log("docker"), [])

    def test_imds_unreachable_keeps_the_last_good_file(self):
        self.assertEqual(self.run_script(imds_answer("ASIAKEYONE")).returncode, 0)
        before = self.files()
        result = self.run_script(imds_answer("ASIAKEYTWO"), STUB_CURL_FAIL="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.files(), before)
        self.assertEqual(self.log("docker"), [])

    def test_missing_group(self):
        result = self.run_script(imds_answer("ASIAKEYONE"), STUB_GETENT_FAIL="1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("ERROR: group monitoring-creds is missing", result.stderr)
        self.assertFalse(os.path.exists(self.creds))


if __name__ == "__main__":
    unittest.main()
