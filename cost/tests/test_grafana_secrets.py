"""The two scripts that give Grafana its secrets on head and login nodes.

custom-metrics/refresh-grafana-cognito.sh reads the optional Cognito SSO
parameter from SSM Parameter Store, validates each field, and writes the
environment file that compose/head.yml loads for Grafana, and the app client
secret. A field that got through unchecked would add a line to that file,
and with it any setting of Grafana.

custom-metrics/refresh-grafana-password.sh reads the Grafana admin password
from SSM Parameter Store, writes it where the container reads it, and
applies a changed password to Grafana's database.

These tests run each script with bash, as an ordinary user, from a copy
whose absolute paths point into a temp root (shell_sandbox.py). Stubs stand
in for aws (SSM), curl (IMDS), docker and chown. The Cognito script needs
jq. Without jq its tests are skipped, unless MONITORING_TESTS_REQUIRE_JQ=1,
as in CI's configs job, makes them fail.
"""
import json
import os
import re
import shutil
import stat
import unittest

from . import test_queries as q
from .shell_sandbox import Sandbox
from .test_installer_platform import CURL as IMDS

COGNITO_SH = "custom-metrics/refresh-grafana-cognito.sh"
PASSWORD_SH = "custom-metrics/refresh-grafana-password.sh"
PARAM = "/parallelcluster/c1/grafana/cognito"
SECRET = "canary-client-secret"
DEFAULT_ROOT_URL = "https://localhost:8443/grafana/"
NOT_FOUND = ("\nAn error occurred (ParameterNotFound) when calling the GetParameter operation: \n")
ACCESS_DENIED = ("\nAn error occurred (AccessDeniedException) when calling the GetParameter operation: User is not "
                 "authorized to perform: ssm:GetParameter\n")

# aws ssm get-parameter prints $STUB/parameter. With $STUB/aws-error, it
# prints that file on stderr and exits 254, as the AWS CLI does. Records its
# arguments.
AWS = r'''#!/bin/bash
echo "aws $*" >> "${STUB}/aws.log"
if [[ -e "${STUB}/aws-error" ]]; then
    cat "${STUB}/aws-error" >&2
    exit 254
fi
[[ -e "${STUB}/parameter" ]] || exit 255
cat "${STUB}/parameter"
'''
# docker inspect -f <format> grafana prints $STUB/grafana, or fails when
# there is no such container. docker ps prints the names in
# $STUB/containers. docker exec reads stdin into $STUB/exec-stdin and exits
# with the status in $STUB/exec-status-<the command it runs in the
# container> (default 0). Records its arguments.
DOCKER = r'''#!/bin/bash
echo "docker $*" >> "${STUB}/docker.log"
case "$1" in
    inspect)
        [[ -e "${STUB}/grafana" ]] || { echo "Error: No such object: grafana" >&2; exit 1; }
        cat "${STUB}/grafana" ;;
    ps) cat "${STUB}/containers" 2>/dev/null ;;
    exec)
        cat >> "${STUB}/exec-stdin"
        echo >> "${STUB}/exec-stdin"
        exit "$(cat "${STUB}/exec-status-$4" 2>/dev/null || echo 0)" ;;
    restart) ;;
    *) exit 1 ;;
esac
exit 0
'''


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


class SecretsCase(unittest.TestCase):

    def state(self, name, text):
        return self.box.write(os.path.join(self.box.state, name), text)

    def forget(self, *names):
        """Remove what the stubs recorded, between two runs of one test."""
        for name in names:
            if os.path.exists(os.path.join(self.box.state, name)):
                os.remove(os.path.join(self.box.state, name))

    def docker(self, verb):
        return [call for call in self.box.calls("docker") if call.split()[1] == verb]


class CognitoTest(SecretsCase):
    """refresh-grafana-cognito.sh, with stubs of aws, docker and chown."""

    @classmethod
    def setUpClass(cls):
        if shutil.which("jq") is None:
            if os.environ.get("MONITORING_TESTS_REQUIRE_JQ") == "1":
                raise AssertionError("jq is not on PATH, and MONITORING_TESTS_REQUIRE_JQ=1 requires these tests")
            raise unittest.SkipTest("needs jq, which is not on PATH")

    def setUp(self):
        self.box = Sandbox(self)
        self.box.relocate([COGNITO_SH], ["/run/grafana-secrets"])
        self.box.stub("aws", AWS)
        self.box.stub("docker", DOCKER)
        self.box.record("chown")
        self.dir = self.box.path("/run/grafana-secrets")
        self.env_file = os.path.join(self.dir, "cognito.env")
        self.secret_file = os.path.join(self.dir, "cognito-client-secret")

    def refresh(self, parameter=None, error=None, **env):
        """Run the script. parameter: the parameter's value, as text or as
        an object that is written as JSON; error: what aws prints when it
        fails."""
        self.forget("parameter", "aws-error", "aws.log", "docker.log", "chown.log")
        if error is not None:
            self.state("aws-error", error)
        elif parameter is not None:
            self.state("parameter", parameter if isinstance(parameter, str) else json.dumps(parameter))
        environ = {"COGNITO_SSM_PARAM": PARAM, "REGION": "us-east-1"}
        environ.update(env)
        return self.box.run(["bash", os.path.join(self.box.tree, COGNITO_SH)], env=environ)

    def config(self, **changes):
        """A valid parameter, with changes; a change to None removes the
        field."""
        config = {"user_pool_id": "us-east-1_abcDEF123", "client_id": "1a2b3c4d5e6f7g8h9i0j", "client_secret": SECRET,
                  "domain": "hpc-grafana"}
        config.update(changes)
        return {k: v for k, v in config.items() if v is not None}

    def env_lines(self):
        return q.read(self.env_file).split("\n")[:-1]

    def env(self):
        """The variables of the env file."""
        return dict(line.split("=", 1) for line in self.env_lines()[1:])

    def assert_local_login_only(self):
        """The env file has the default root URL and nothing of Cognito,
        and there is no client secret."""
        self.assertEqual(self.env_lines(), [
            "# Written by refresh-grafana-cognito.sh from %s; compose/head.yml loads it." % PARAM,
            "GF_SERVER_ROOT_URL=" + DEFAULT_ROOT_URL])
        self.assertEqual(mode(self.env_file), 0o640)
        self.assertEqual(sorted(os.listdir(self.dir)), ["cognito.env"])

    def assert_refused(self, result, reason):
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.split("\n")[-2:], ["ERROR: %s: %s" % (PARAM, reason), ""])
        self.assertNotIn(SECRET, result.stdout + result.stderr)
        self.assert_local_login_only()
        self.assertEqual(self.docker("restart"), [])

    def test_no_parameter(self):
        result = self.refresh(error=NOT_FOUND)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(result.stdout, "No Cognito config in %s; using local admin login only\n" % PARAM)
        self.assert_local_login_only()
        self.assertEqual(self.box.calls("aws"), [
            "aws ssm get-parameter --region us-east-1 --name %s --with-decryption --query Parameter.Value "
            "--output text" % PARAM])
        self.assertEqual(mode(self.dir), 0o750)
        # Root's, with Grafana's group: up to v3.4.4 the directory and its
        # files belonged to Grafana's user, which could replace them.
        self.assertEqual(self.box.calls("chown")[0], "chown 0:472 " + self.dir)
        self.assertEqual({call.split()[1] for call in self.box.calls("chown")}, {"0:472"})

    def test_removing_the_parameter_turns_cognito_off(self):
        self.assertEqual(self.refresh(self.config()).returncode, 0)
        self.assertTrue(os.path.exists(self.secret_file))
        self.assertEqual(self.refresh(error=NOT_FOUND).returncode, 0)
        self.assert_local_login_only()

    def test_a_parameter_that_cannot_be_read(self):
        self.assertEqual(self.refresh(self.config()).returncode, 0)
        result = self.refresh(error=ACCESS_DENIED)
        self.assert_refused(result, "could not read the parameter")
        self.assertIn("AccessDeniedException", result.stderr)

    def test_a_valid_parameter(self):
        result = self.refresh(self.config(allowed_domains="example.com, example.org"))
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        host = "hpc-grafana.auth.us-east-1.amazoncognito.com"
        self.assertEqual(self.env_lines(), [
            "# Written by refresh-grafana-cognito.sh from %s; compose/head.yml loads it." % PARAM,
            "GF_SERVER_ROOT_URL=" + DEFAULT_ROOT_URL,
            "GF_AUTH_GENERIC_OAUTH_ENABLED=true",
            "GF_AUTH_GENERIC_OAUTH_NAME=Cognito",
            "GF_AUTH_GENERIC_OAUTH_ALLOW_SIGN_UP=true",
            "GF_AUTH_GENERIC_OAUTH_CLIENT_ID=1a2b3c4d5e6f7g8h9i0j",
            "GF_AUTH_GENERIC_OAUTH_CLIENT_SECRET__FILE=" + self.secret_file,
            "GF_AUTH_GENERIC_OAUTH_SCOPES=openid email profile",
            "GF_AUTH_GENERIC_OAUTH_AUTH_URL=https://%s/oauth2/authorize" % host,
            "GF_AUTH_GENERIC_OAUTH_TOKEN_URL=https://%s/oauth2/token" % host,
            "GF_AUTH_GENERIC_OAUTH_API_URL=https://%s/oauth2/userInfo" % host,
            "GF_AUTH_GENERIC_OAUTH_ALLOWED_DOMAINS=example.com, example.org",
            "GF_AUTH_SIGNOUT_REDIRECT_URL=https://%s/logout?client_id=1a2b3c4d5e6f7g8h9i0j&logout_uri="
            "https%%3A%%2F%%2Flocalhost%%3A8443%%2Fgrafana%%2F" % host])
        self.assertEqual(q.read(self.secret_file), SECRET)
        self.assertEqual((mode(self.env_file), mode(self.secret_file), mode(self.dir)), (0o640, 0o640, 0o750))
        self.assertEqual(sorted(os.listdir(self.dir)), ["cognito-client-secret", "cognito.env"])
        self.assertEqual(result.stdout, "Cognito SSO config found in %s; enabling OAuth2\n"
                                        "Cognito env file written to %s\n"
                                        "Grafana root URL %s, Cognito domain %s\n"
                         % (PARAM, self.env_file, DEFAULT_ROOT_URL, host))
        # Root owns the directory and both files, each written through a
        # temporary file that mktemp names.
        chowns = self.box.calls("chown")
        self.assertEqual(chowns[0], "chown 0:472 " + self.dir)
        self.assertEqual(len(chowns), 3)
        for call, path in zip(chowns[1:], (self.secret_file, self.env_file)):
            self.assertRegex(call, r"^chown 0:472 %s\.[A-Za-z0-9]{6}$" % re.escape(path))
        # The secret is in its file only.
        self.assertNotIn(SECRET, result.stdout + result.stderr + q.read(self.env_file))
        self.assertNotIn(SECRET, "\n".join(self.box.calls("aws") + self.box.calls("docker")
                                           + self.box.calls("chown")))

    def test_the_domain(self):
        cases = (("a prefix", {"domain": "hpc-grafana"}, "hpc-grafana.auth.us-east-1.amazoncognito.com"),
                 ("a prefix and the user pool's Region", {"domain": "hpc-grafana", "region": "eu-central-1"},
                  "hpc-grafana.auth.eu-central-1.amazoncognito.com"),
                 ("a prefix domain's host name", {"domain": "hpc-grafana.auth.eu-west-1.amazoncognito.com"},
                  "hpc-grafana.auth.eu-west-1.amazoncognito.com"),
                 ("a custom domain", {"domain": "login.example.com"}, "login.example.com"),
                 ("a URL", {"domain": "https://login.example.com/"}, "login.example.com"),
                 ("a prefix with a slash", {"domain": "hpc-grafana/"}, "hpc-grafana.auth.us-east-1.amazoncognito.com"))
        for label, changes, host in cases:
            with self.subTest(domain=label):
                result = self.refresh(self.config(**changes))
                self.assertEqual(result.returncode, 0, result.stderr)
                env = self.env()
                self.assertEqual(env["GF_AUTH_GENERIC_OAUTH_AUTH_URL"], "https://%s/oauth2/authorize" % host)
                self.assertEqual(env["GF_AUTH_GENERIC_OAUTH_TOKEN_URL"], "https://%s/oauth2/token" % host)
                self.assertEqual(env["GF_AUTH_GENERIC_OAUTH_API_URL"], "https://%s/oauth2/userInfo" % host)
                self.assertTrue(env["GF_AUTH_SIGNOUT_REDIRECT_URL"].startswith("https://%s/logout?" % host))

    def test_the_root_url(self):
        cases = (("https://grafana.example.com/grafana/", "https://grafana.example.com/grafana/",
                  "https%3A%2F%2Fgrafana.example.com%2Fgrafana%2F"),
                 ("https://grafana.example.com/grafana", "https://grafana.example.com/grafana/",
                  "https%3A%2F%2Fgrafana.example.com%2Fgrafana%2F"),
                 ("https://10.0.0.10:8443/grafana", "https://10.0.0.10:8443/grafana/",
                  "https%3A%2F%2F10.0.0.10%3A8443%2Fgrafana%2F"))
        for given, root_url, encoded in cases:
            with self.subTest(root_url=given):
                result = self.refresh(self.config(root_url=given))
                self.assertEqual(result.returncode, 0, result.stderr)
                env = self.env()
                self.assertEqual(env["GF_SERVER_ROOT_URL"], root_url)
                self.assertTrue(env["GF_AUTH_SIGNOUT_REDIRECT_URL"].endswith("&logout_uri=" + encoded))

    def test_allowed_domains_are_optional(self):
        self.assertEqual(self.refresh(self.config()).returncode, 0)
        self.assertEqual(self.env()["GF_AUTH_GENERIC_OAUTH_ALLOWED_DOMAINS"], "")

    def test_not_a_json_object(self):
        for label, value in (("an array", "[1, 2]"), ("a string", '"client_id"'), ("a number", "42"),
                             ("not JSON", "client_id=abc"), ("cut short", '{"client_id": "abc"')):
            with self.subTest(value=label):
                self.assert_refused(self.refresh(value), "the value is not a JSON object")

    def test_an_empty_value_is_refused(self):
        # The reason that the script gives depends on the version of jq.
        result = self.refresh("")
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stderr.startswith("ERROR: %s: " % PARAM), result.stderr)
        self.assert_local_login_only()

    def test_a_required_field_is_missing(self):
        for field in ("client_id", "client_secret", "domain"):
            configs = (("missing", self.config(**{field: None})), ("empty", self.config(**{field: ""})),
                       ("null", dict(self.config(), **{field: None})))
            for label, config in configs:
                with self.subTest(field=field, value=label):
                    self.assert_refused(self.refresh(config), "client_id, client_secret and domain are required")

    def test_a_field_that_is_not_what_it_should_be(self):
        injected = "x\nGF_SECURITY_ADMIN_PASSWORD=injected"
        cases = (
            ("client_id", "abc def", "client_id is not an app client ID"),
            ("client_id", "abc&x=1", "client_id is not an app client ID"),
            ("client_id", injected, "client_id is not an app client ID"),
            ("region", "US-EAST-1", "region is not an AWS Region name"),
            ("region", "us east 1", "region is not an AWS Region name"),
            ("region", injected, "region is not an AWS Region name"),
            ("allowed_domains", "example.com;example.org", "allowed_domains must be domain names separated by "
                                                           "commas or spaces"),
            ("allowed_domains", injected, "allowed_domains must be domain names separated by commas or spaces"),
            ("domain", "hpc grafana", "domain must be the user pool domain's prefix or host name"),
            ("domain", "login.example.com/path", "domain must be the user pool domain's prefix or host name"),
            ("domain", "http://login.example.com", "domain must be the user pool domain's prefix or host name"),
            ("domain", injected, "domain must be the user pool domain's prefix or host name"),
            ("root_url", "http://grafana.example.com/grafana/", "root_url must look like https://<host>[:<port>]"
                                                                "/grafana/"),
            ("root_url", "https://grafana.example.com/", "root_url must look like https://<host>[:<port>]/grafana/"),
            ("root_url", "https://grafana.example.com/grafana/d/abc", "root_url must look like "
                                                                      "https://<host>[:<port>]/grafana/"),
            ("root_url", "https://grafana.example.com:port/grafana/", "root_url must look like "
                                                                      "https://<host>[:<port>]/grafana/"),
            ("root_url", "https://x/grafana/\nGF_SECURITY_ADMIN_PASSWORD=injected", "root_url must look like "
                                                                                    "https://<host>[:<port>]/grafana/"),
        )
        for field, value, reason in cases:
            with self.subTest(field=field, value=value):
                # A valid one first: the refusal must take Cognito away.
                self.assertEqual(self.refresh(self.config()).returncode, 0)
                self.assert_refused(self.refresh(self.config(**{field: value})), reason)
                self.assertNotIn("injected", q.read(self.env_file))

    def test_the_two_variables_are_required(self):
        for name in ("COGNITO_SSM_PARAM", "REGION"):
            with self.subTest(variable=name):
                result = self.refresh(self.config(), **{name: ""})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("%s is not set" % name, result.stderr)
                self.assertFalse(os.path.exists(self.dir))

    def test_an_unchanged_secret_is_not_rewritten(self):
        self.assertEqual(self.refresh(self.config()).returncode, 0)
        os.utime(self.secret_file, (1000000000, 1000000000))
        before = os.stat(self.secret_file)
        self.assertEqual(self.refresh(self.config(allowed_domains="example.com")).returncode, 0)
        after = os.stat(self.secret_file)
        self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))
        self.assertEqual(self.env()["GF_AUTH_GENERIC_OAUTH_ALLOWED_DOMAINS"], "example.com")

    def test_an_unchanged_secret_gets_roots_owner_without_a_rewrite(self):
        # As after an upgrade from a release that gave the file to uid 472.
        self.assertEqual(self.refresh(self.config()).returncode, 0)
        os.utime(self.secret_file, (1000000000, 1000000000))
        os.chmod(self.secret_file, 0o600)
        before = os.stat(self.secret_file)
        self.assertEqual(self.refresh(self.config()).returncode, 0)
        after = os.stat(self.secret_file)
        self.assertEqual((after.st_ino, after.st_mtime), (before.st_ino, 1000000000))
        self.assertIn("chown 0:472 " + self.secret_file, self.box.calls("chown"))
        self.assertEqual(mode(self.secret_file), 0o640)

    def test_a_changed_secret_is_rewritten(self):
        self.assertEqual(self.refresh(self.config()).returncode, 0)
        os.utime(self.secret_file, (1000000000, 1000000000))
        self.assertEqual(self.refresh(self.config(client_secret="canary-second-secret")).returncode, 0)
        self.assertEqual(q.read(self.secret_file), "canary-second-secret")
        self.assertGreater(os.stat(self.secret_file).st_mtime, 1000000000)
        self.assertEqual(mode(self.secret_file), 0o640)

    def restarted(self, grafana, secret_mtime=None, **changes):
        """Run with Grafana in this state (None: no container). Returns
        whether the script restarted it."""
        self.forget("grafana")
        if grafana is not None:
            self.state("grafana", grafana + "\n")
        if secret_mtime is not None:
            os.utime(self.secret_file, (secret_mtime, secret_mtime))
        result = self.refresh(self.config(**changes))
        self.assertEqual(result.returncode, 0, result.stderr)
        restarts = self.docker("restart")
        self.assertIn(restarts, ([], ["docker restart grafana"]))
        self.assertEqual("Restarting Grafana: it started before %s last changed\n" % self.secret_file
                         in result.stdout, bool(restarts))
        return bool(restarts)

    def test_grafana_restarts_when_it_started_before_the_secret_changed(self):
        # Grafana reads the secret file only when its container starts.
        self.assertTrue(self.restarted("true 2001-01-01T00:00:00.123456789Z"))
        self.assertEqual(self.docker("inspect"), ["docker inspect -f {{.State.Running}} {{.State.StartedAt}} grafana"])

    def test_grafana_is_left_alone(self):
        self.assertFalse(self.restarted(None))
        self.assertFalse(self.restarted("false 2001-01-01T00:00:00.123456789Z"))
        # It started after the secret file last changed, and the secret is
        # the same: it has it.
        self.assertFalse(self.restarted("true 2099-01-01T00:00:00.123456789Z", secret_mtime=1000000000))
        self.assertFalse(self.restarted("true 2001-09-09T02:00:00Z", secret_mtime=1000000000))
        self.assertTrue(self.restarted("true 2001-09-09T01:00:00Z", secret_mtime=1000000000))


CFNCONFIG = "stack_name=c1\ncfn_node_type=HeadNode\ncfn_cluster_user=ec2-user\ncfn_region=us-east-2\n"
PASSWORD = "canary-admin-password"


class PasswordTest(SecretsCase):
    """refresh-grafana-password.sh, with stubs of aws, curl (IMDS), docker
    and chown."""

    def setUp(self):
        self.box = Sandbox(self)
        self.box.relocate([PASSWORD_SH], ["/run/grafana-secrets", "/etc/parallelcluster",
                                          "/etc/aws-parallelcluster-monitoring"])
        self.box.stub("aws", AWS)
        self.box.stub("curl", IMDS)
        self.box.stub("docker", DOCKER)
        self.box.record("chown")
        self.dir = self.box.path("/run/grafana-secrets")
        self.password_file = os.path.join(self.dir, "admin-password")
        self.applied = os.path.join(self.dir, ".last-applied")
        self.cfnconfig = self.box.path("/etc/parallelcluster/cfnconfig")
        self.pcs_node_env = self.box.path("/etc/aws-parallelcluster-monitoring/pcs-node.env")

    def imds(self, answers):
        for path, text in answers.items():
            self.box.write(os.path.join(self.box.state, "imds", path), text)

    def refresh(self, password=PASSWORD, grafana=True):
        """Run the script. password None: SSM has no such parameter."""
        self.forget("parameter", "aws.log", "docker.log", "exec-stdin")
        if password is not None:
            self.state("parameter", password + "\n")
        self.state("containers", "prometheus\ngrafana\nnginx\n" if grafana else "prometheus\nnginx\n")
        return self.box.run(["bash", os.path.join(self.box.tree, PASSWORD_SH)])

    def applied_record(self):
        """The record of the last password applied to Grafana: a digest,
        root-only, never the password itself."""
        record = q.read(self.applied)
        self.assertRegex(record, r"^[0-9a-f]{64}$")
        self.assertEqual(mode(self.applied), 0o600)
        return record

    def get_parameter(self, name, region):
        return ["aws ssm get-parameter --region %s --name %s --with-decryption --query Parameter.Value --output text"
                % (region, name)]

    def test_parallelcluster(self):
        self.box.write(self.cfnconfig, CFNCONFIG)
        result = self.refresh(grafana=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.box.calls("aws"), self.get_parameter("/parallelcluster/c1/grafana/admin-password",
                                                                   "us-east-2"))
        # cfnconfig is enough: no IMDS request.
        self.assertEqual(self.box.calls("curl"), [])

    def test_pcs_from_the_saved_identity(self):
        # The only source on node groups without a launch template.
        self.imds({"api/token": "stub-token", "meta-data/placement/region": "eu-west-1"})
        self.box.write(self.pcs_node_env, "INSTANCE_ID=i-0123456789abcdef0\nPCS_CLUSTER_ID=pcs_saved\n"
                                          "PCS_COMPUTE_NODE_GROUP_ID=pcs_ng\nMONITORING_ROLE=login\n")
        result = self.refresh(grafana=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.box.calls("aws"), self.get_parameter("/pcs/pcs_saved/grafana/admin-password",
                                                                   "eu-west-1"))

    def test_pcs_from_the_tags(self):
        cases = (({"aws:pcs:cluster-id": "pcs_tagged"}, "pcs_tagged"), ({"pcs-cluster-id": "pcs_mirror"}, "pcs_mirror"),
                 ({"aws:pcs:cluster-id": "pcs_tagged", "pcs-cluster-id": "pcs_mirror"}, "pcs_tagged"))
        for tags, cluster in cases:
            with self.subTest(tags=sorted(tags)):
                shutil.rmtree(os.path.join(self.box.state, "imds"), ignore_errors=True)
                self.imds({"api/token": "stub-token", "meta-data/placement/region": "eu-west-1"})
                self.imds({"meta-data/tags/instance/" + name: value for name, value in tags.items()})
                result = self.refresh(grafana=False)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.box.calls("aws"), self.get_parameter(
                    "/pcs/%s/grafana/admin-password" % cluster, "eu-west-1"))

    def test_a_saved_identity_that_is_not_a_plain_id_is_not_used(self):
        self.imds({"api/token": "stub-token", "meta-data/placement/region": "eu-west-1",
                   "meta-data/tags/instance/pcs-cluster-id": "pcs_mirror"})
        self.box.write(self.pcs_node_env, "PCS_CLUSTER_ID=pcs_saved; touch %s\n"
                       % os.path.join(self.box.state, "executed"))
        result = self.refresh(grafana=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.box.calls("aws"), self.get_parameter("/pcs/pcs_mirror/grafana/admin-password",
                                                                   "eu-west-1"))
        self.assertFalse(os.path.exists(os.path.join(self.box.state, "executed")))

    def test_no_platform(self):
        # Neither cfnconfig, nor a saved identity, nor a tag: the script
        # fails before it asks SSM for anything or writes a file.
        self.imds({"api/token": "stub-token", "meta-data/placement/region": "eu-west-1"})
        result = self.refresh()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.box.calls("aws"), [])
        self.assertEqual(self.docker("exec"), [])
        self.assertFalse(os.path.exists(self.dir))

    def test_a_parameter_that_cannot_be_read(self):
        self.box.write(self.cfnconfig, CFNCONFIG)
        result = self.refresh(password=None)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "ERROR: cannot read SSM parameter /parallelcluster/c1/grafana/"
                                        "admin-password\n")
        self.assertFalse(os.path.exists(self.password_file))
        self.assertEqual(self.docker("exec"), [])

    def test_the_password_file(self):
        self.box.write(self.cfnconfig, CFNCONFIG)
        result = self.refresh(grafana=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(q.read(self.password_file), PASSWORD)
        self.assertEqual((mode(self.password_file), mode(self.dir)), (0o640, 0o750))
        self.assertEqual(sorted(os.listdir(self.dir)), ["admin-password"])
        # Root's, with Grafana's group, through a temporary file that
        # mktemp names. Up to v3.4.4: uid 472, and admin-password.tmp.
        chowns = self.box.calls("chown")
        self.assertEqual(chowns[0], "chown 0:472 " + self.dir)
        self.assertEqual(len(chowns), 2)
        self.assertRegex(chowns[1], r"^chown 0:472 %s\.[A-Za-z0-9]{6}$" % re.escape(self.password_file))
        self.assertEqual(result.stdout, "Wrote password file from /parallelcluster/c1/grafana/admin-password\n"
                                        "Grafana container not running; skipping DB update (will retry next tick)\n")
        self.assertNotIn(PASSWORD, result.stdout + result.stderr)

    def test_the_file_is_written_only_when_the_password_changed(self):
        self.box.write(self.cfnconfig, CFNCONFIG)
        self.assertEqual(self.refresh(grafana=False).returncode, 0)
        os.utime(self.password_file, (1000000000, 1000000000))
        # As an earlier release left it: another mode, and uid 472's.
        os.chmod(self.password_file, 0o600)
        before = os.stat(self.password_file)
        self.forget("chown.log")
        result = self.refresh(grafana=False)
        after = os.stat(self.password_file)
        self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))
        self.assertNotIn("Wrote password file", result.stdout)
        # The unchanged file still gets root's owner and its mode.
        self.assertEqual(self.box.calls("chown"), ["chown 0:472 " + self.dir, "chown 0:472 " + self.password_file])
        self.assertEqual(mode(self.password_file), 0o640)
        result = self.refresh("canary-second-password", grafana=False)
        self.assertEqual(q.read(self.password_file), "canary-second-password")
        self.assertEqual(mode(self.password_file), 0o640)
        self.assertIn("Wrote password file", result.stdout)

    def test_a_link_in_the_directory_does_not_redirect_the_write(self):
        # Up to v3.4.4 the script wrote through admin-password.tmp, in a
        # directory that Grafana's user could write: a link of that name
        # sent root's write elsewhere.
        self.box.write(self.cfnconfig, CFNCONFIG)
        victim = self.box.write(os.path.join(self.box.dir, "victim"), "untouched\n")
        os.makedirs(self.dir)
        os.symlink(victim, self.password_file + ".tmp")
        result = self.refresh(grafana=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(q.read(victim), "untouched\n")
        self.assertFalse(os.path.islink(self.password_file))
        self.assertEqual(q.read(self.password_file), PASSWORD)

    def test_a_new_password_is_applied_to_grafana_once(self):
        self.box.write(self.cfnconfig, CFNCONFIG)
        result = self.refresh()
        self.assertEqual(result.returncode, 0, result.stderr)
        # On stdin, never in an argument.
        self.assertEqual(self.docker("exec"), [
            "docker exec -i grafana grafana cli admin reset-admin-password --password-from-stdin"])
        self.assertEqual(q.read(os.path.join(self.box.state, "exec-stdin")), PASSWORD + "\n")
        self.assertNotIn(PASSWORD, "\n".join(self.box.calls("docker") + self.box.calls("aws")))
        self.assertNotIn(PASSWORD, result.stdout + result.stderr)
        self.assertEqual(result.stdout.split("\n")[-3:], [
            "Applying password change via grafana-cli", "Admin password updated in Grafana DB", ""])
        first = self.applied_record()
        # The next tick has nothing to do.
        result = self.refresh()
        self.assertEqual((result.returncode, result.stdout, self.docker("exec")), (0, "", []))
        # A changed password is applied again.
        result = self.refresh("canary-second-password")
        self.assertEqual(len(self.docker("exec")), 1)
        self.assertEqual(q.read(os.path.join(self.box.state, "exec-stdin")), "canary-second-password\n")
        self.assertNotEqual(self.applied_record(), first)

    def test_the_older_cli_is_the_fallback(self):
        self.box.write(self.cfnconfig, CFNCONFIG)
        self.state("exec-status-grafana", "1\n")
        result = self.refresh()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.docker("exec"), [
            "docker exec -i grafana grafana cli admin reset-admin-password --password-from-stdin",
            "docker exec -i grafana grafana-cli admin reset-admin-password --password-from-stdin"])
        self.assertEqual(q.read(os.path.join(self.box.state, "exec-stdin")), (PASSWORD + "\n") * 2)
        self.assertIn("Admin password updated in Grafana DB (grafana-cli fallback)\n", result.stdout)
        self.applied_record()

    def test_a_failed_apply_is_tried_again_at_the_next_tick(self):
        self.box.write(self.cfnconfig, CFNCONFIG)
        self.state("exec-status-grafana", "1\n")
        self.state("exec-status-grafana-cli", "1\n")
        result = self.refresh()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "WARN: grafana cli reset failed; will retry next tick\n")
        self.assertFalse(os.path.exists(self.applied))
        self.forget("exec-status-grafana", "exec-status-grafana-cli")
        result = self.refresh()
        self.assertEqual(len(self.docker("exec")), 1)
        self.assertTrue(os.path.exists(self.applied))

    def test_without_grafana_the_apply_waits(self):
        self.box.write(self.cfnconfig, CFNCONFIG)
        result = self.refresh(grafana=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.docker("exec"), [])
        self.assertFalse(os.path.exists(self.applied))
        # Grafana is up at the next tick.
        self.refresh()
        self.assertEqual(len(self.docker("exec")), 1)
        self.assertTrue(os.path.exists(self.applied))


if __name__ == "__main__":
    unittest.main()
