"""Which platform and which role a node has (installer/platform/).

detect_platform decides between AWS ParallelCluster, AWS PCS and Amazon RES,
and on PCS between a login node, which gets the monitoring stack, and a
compute node, which gets the exporters. It reads cfnconfig, the PCS agent's
environment, the instance tags in IMDS and the identity that an earlier
install saved, in an order that the README documents. A wrong answer leaves
a cluster without its monitoring node, or starts the stack on a compute
node.

These tests source relocated copies of installer/common.sh and the four
files of installer/platform/ (shell_sandbox.py) with bash, call
detect_platform, and read the variables that it exports. Stubs stand in for
curl (IMDSv2, answering from files), aws (the PCS API) and id.
"""
import os
import stat
import unittest

from . import test_queries as q
from .shell_sandbox import Sandbox

FILES = ("installer/common.sh", "installer/platform/platform.sh", "installer/platform/parallelcluster.sh",
         "installer/platform/pcs.sh", "installer/platform/res.sh")
# The absolute paths of those files that the sandbox moves.
ROOTS = ("/etc/parallelcluster", "/etc/aws-parallelcluster-monitoring", "/home/ubuntu")
EXPORTED = ("PLATFORM", "PLATFORM_NODE_TYPE", "PLATFORM_CLUSTER_NAME", "PLATFORM_REGION", "PLATFORM_USER",
            "PCS_CLUSTER_ID", "PCS_NODE_GROUP_ID", "PCS_SLURMCTLD_IP", "PCS_INSTANCE_ID", "CFN_POSTINSTALL")
INSTANCE = "i-0123456789abcdef0"
OTHER_INSTANCE = "i-0fedcba9876543210"
SLURMCTLD = "10.0.0.10"
SLURMCTLD_IPV6 = "2001:db8::10"

# IMDSv2 from files. Records "<METHOD> <path>" in $STUB/curl.log.
#   PUT /latest/api/token   the token in $STUB/imds/api/token, when the
#                           request has the TTL header. Without that file
#                           IMDS doesn't answer: every request exits 7.
#   GET /latest/<path>      needs the token in its header, else 401 (exit
#                           22). The answer is $STUB/imds/<path>; for a
#                           directory, the names in it, as IMDS lists the
#                           instance tags. Nothing there: 404 (exit 22).
CURL = r'''#!/bin/bash
url="" method=GET token="" ttl=0
while [[ $# -gt 0 ]]; do
    case "$1" in
        -X) method="$2"; shift 2 ;;
        -H)
            case "$2" in
                "X-aws-ec2-metadata-token: "*) token="${2#*: }" ;;
                "X-aws-ec2-metadata-token-ttl-seconds: "*) ttl=1 ;;
            esac
            shift 2 ;;
        http://169.254.169.254/latest/*) url="$1"; shift ;;
        *) shift ;;
    esac
done
path="${url#http://169.254.169.254/latest/}"
echo "${method} ${path}" >> "${STUB}/curl.log"
[[ -n "${url}" ]] || exit 22
[[ -f "${STUB}/imds/api/token" ]] || exit 7
if [[ "${path}" == api/token ]]; then
    [[ "${method}" == PUT && "${ttl}" == 1 ]] || exit 22
    cat "${STUB}/imds/api/token"
    exit 0
fi
[[ "${method}" == GET && "${token}" == "$(cat "${STUB}/imds/api/token")" ]] || exit 22
if [[ -d "${STUB}/imds/${path}" ]]; then
    ls "${STUB}/imds/${path}"
elif [[ -f "${STUB}/imds/${path}" ]]; then
    cat "${STUB}/imds/${path}"
else
    exit 22
fi
'''
# The PCS API: prints what the cluster has for the field that --query names,
# $STUB/slurmctld for privateIpAddress and $STUB/slurmctld-ipv6 for
# ipv6Address, or fails as the AWS CLI does when that file isn't there.
AWS = r'''#!/bin/bash
echo "aws $*" >> "${STUB}/aws.log"
answer="${STUB}/slurmctld"
[[ "$*" == *.ipv6Address* ]] && answer="${STUB}/slurmctld-ipv6"
[[ -e "${answer}" ]] || exit 255
cat "${answer}"
'''
# The call that asks the PCS API for one field of the controller's endpoint.
GET_CLUSTER = ("aws pcs get-cluster --region eu-west-1 --cluster-identifier pcs_env --query "
               "cluster.endpoints[?type==`SLURMCTLD`].%s | [0] --output text")
NO_ADDRESS = ("The PCS API gave no address for the Slurm controller of cluster pcs_env: privateIpAddress is '%s' "
              "and ipv6Address is '%s'. Prometheus on this login node scrapes Slurm's metrics at that address. "
              "Check that the cluster is ACTIVE and that this node's role allows pcs:GetCluster")
# id <user>: 0 when $STUB/users lists the user.
ID = '#!/bin/bash\ngrep -qxF -- "${1:-}" "${STUB}/users" 2>/dev/null\n'
# Nothing but what a test sets: neither cfnconfig's variables nor an earlier
# result come from the environment of whoever runs the tests.
SOURCE = ('unset cfn_node_type cfn_cluster_user cfn_region stack_name cfn_postinstall\n'
          'unset PLATFORM PLATFORM_NODE_TYPE PLATFORM_CLUSTER_NAME PLATFORM_REGION PLATFORM_USER\n'
          'unset PCS_NODE_GROUP_ID PCS_SLURMCTLD_IP PCS_INSTANCE_ID CFN_POSTINSTALL\n'
          '. "$1/installer/common.sh"\n. "$1/installer/platform/platform.sh"\n')
# Runs detect_platform, then writes the environment that a child gets.
DETECT = SOURCE + 'detect_platform\nenv > "${STUB}/exported"\n'
NOTHING = ("[monitoring-install][ERROR] Cannot detect platform: no ParallelCluster, PCS, or RES markers found\n")


class PlatformCase(unittest.TestCase):
    """The sandbox: a node with the user ec2-user, and an IMDS that knows
    the instance ID and the Region, and no instance tag."""

    def setUp(self):
        self.box = Sandbox(self)
        self.box.relocate(FILES, ROOTS)
        self.box.stub("curl", CURL)
        self.box.stub("aws", AWS)
        self.box.stub("id", ID)
        self.users("ec2-user")
        self.imds({"api/token": "stub-token", "meta-data/instance-id": INSTANCE,
                   "meta-data/placement/region": "eu-west-1"})
        self.saved = self.box.path("/etc/aws-parallelcluster-monitoring/pcs-node.env")

    def users(self, *names):
        self.box.write(os.path.join(self.box.state, "users"), "".join(name + "\n" for name in names))

    def imds(self, answers):
        """Add answers: {path under /latest/: text}."""
        for path, text in answers.items():
            self.box.write(os.path.join(self.box.state, "imds", path), text)

    def tags(self, **tags):
        """Add instance tags: name=value."""
        self.imds({"meta-data/tags/instance/" + name: value for name, value in tags.items()})

    def clear_tags(self):
        tag_dir = os.path.join(self.box.state, "imds", "meta-data", "tags", "instance")
        if os.path.exists(tag_dir):
            for name in os.listdir(tag_dir):
                os.remove(os.path.join(tag_dir, name))
            os.rmdir(tag_dir)

    def imds_down(self):
        os.remove(os.path.join(self.box.state, "imds", "api", "token"))

    def cfnconfig(self, **changes):
        fields = {"stack_name": "c1", "cfn_node_type": "HeadNode", "cfn_cluster_user": "ec2-user",
                  "cfn_region": "us-east-2"}
        fields.update(changes)
        self.box.write(self.box.path("/etc/parallelcluster/cfnconfig"),
                       "".join("%s=%s\n" % (k, v) for k, v in fields.items() if v is not None))

    def save_identity(self, instance=INSTANCE, cluster="pcs_saved", group="pcs_ng_saved", role="login"):
        self.box.write(self.saved, "INSTANCE_ID=%s\nPCS_CLUSTER_ID=%s\nPCS_COMPUTE_NODE_GROUP_ID=%s\n"
                                   "MONITORING_ROLE=%s\n" % (instance, cluster, group, role))

    def slurmctld(self, address=SLURMCTLD, ipv6=None):
        """What the PCS API answers for the controller's privateIpAddress
        and, with ipv6, for its ipv6Address."""
        self.box.write(os.path.join(self.box.state, "slurmctld"), address + "\n")
        if ipv6 is not None:
            self.box.write(os.path.join(self.box.state, "slurmctld-ipv6"), ipv6 + "\n")

    def forget(self, *names):
        """Remove what the stubs recorded, between two runs of one test."""
        for name in names:
            if os.path.exists(os.path.join(self.box.state, name)):
                os.remove(os.path.join(self.box.state, name))

    def detect(self, **env):
        return self.box.run(["bash", "-c", DETECT, "_", self.box.tree], env=env)

    def detected(self, result):
        """What detect_platform exported, after a run that succeeded."""
        self.assertEqual(result.returncode, 0, result.stderr)
        exported = {}
        for line in q.read(os.path.join(self.box.state, "exported")).split("\n"):
            name, _, value = line.partition("=")
            if name in EXPORTED:
                exported[name] = value
        return exported

    def assert_dies(self, result, message):
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "[monitoring-install][ERROR] %s\n" % message)
        self.assertFalse(os.path.exists(os.path.join(self.box.state, "exported")))

    def requests(self):
        return self.box.calls("curl")


class ParallelClusterTest(PlatformCase):

    def test_head_node(self):
        self.cfnconfig()
        self.assertEqual(self.detected(self.detect()), {
            "PLATFORM": "parallelcluster", "PLATFORM_NODE_TYPE": "head", "PLATFORM_CLUSTER_NAME": "c1",
            "PLATFORM_REGION": "us-east-2", "PLATFORM_USER": "ec2-user", "CFN_POSTINSTALL": ""})
        # cfnconfig is enough: no IMDS request and no AWS call.
        self.assertEqual(self.requests(), [])
        self.assertEqual(self.box.calls("aws"), [])

    def test_compute_node(self):
        self.cfnconfig(cfn_node_type="ComputeFleet", cfn_cluster_user="ubuntu", stack_name="hpc-2",
                       cfn_region="us-gov-west-1", cfn_postinstall="s3://bucket/post-install.sh")
        self.assertEqual(self.detected(self.detect()), {
            "PLATFORM": "parallelcluster", "PLATFORM_NODE_TYPE": "compute", "PLATFORM_CLUSTER_NAME": "hpc-2",
            "PLATFORM_REGION": "us-gov-west-1", "PLATFORM_USER": "ubuntu",
            "CFN_POSTINSTALL": "s3://bucket/post-install.sh"})

    def test_another_node_type_dies(self):
        self.cfnconfig(cfn_node_type="LoginNode")
        self.assert_dies(self.detect(), "Unknown cfn_node_type: LoginNode")

    def test_a_missing_field_dies(self):
        for field in ("cfn_node_type", "cfn_cluster_user", "cfn_region", "stack_name"):
            with self.subTest(field=field):
                self.cfnconfig(**{field: None})
                result = self.detect()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("%s: %s not set" % (field, field), result.stderr)
                self.assertFalse(os.path.exists(os.path.join(self.box.state, "exported")))

    def test_cfnconfig_wins_over_pcs_and_res(self):
        self.cfnconfig()
        self.tags(**{"aws:pcs:cluster-id": "pcs_tagged", "res:EnvironmentName": "res-a"})
        self.save_identity()
        exported = self.detected(self.detect(PCS_CLUSTER_ID="pcs_env", RES_ENVIRONMENT_NAME="res-b",
                                             MONITORING_ROLE="login"))
        self.assertEqual((exported["PLATFORM"], exported["PLATFORM_NODE_TYPE"], exported["PLATFORM_CLUSTER_NAME"]),
                         ("parallelcluster", "head", "c1"))
        self.assertEqual(self.requests(), [])


class PcsIdentityTest(PlatformCase):
    """The cluster and the node group: the node lifecycle action's
    environment, then the instance tags, then the saved identity."""

    def identity_line(self, source, cluster, group, role, role_source):
        return ("[monitoring-install] PCS identity from %s: cluster %s, node group %s, role %s (%s)\n"
                % (source, cluster, group, role, role_source))

    def test_lifecycle_action(self):
        result = self.detect(PCS_CLUSTER_ID="pcs_env", PCS_COMPUTE_NODE_GROUP_ID="pcs_ng_env")
        self.assertEqual(self.detected(result), {
            "PLATFORM": "pcs", "PLATFORM_NODE_TYPE": "compute", "PLATFORM_CLUSTER_NAME": "pcs_env",
            "PLATFORM_REGION": "eu-west-1", "PLATFORM_USER": "ec2-user", "PCS_CLUSTER_ID": "pcs_env",
            "PCS_NODE_GROUP_ID": "pcs_ng_env", "PCS_SLURMCTLD_IP": "", "PCS_INSTANCE_ID": INSTANCE})
        self.assertIn(self.identity_line("node lifecycle action", "pcs_env", "pcs_ng_env", "compute", "default"),
                      result.stdout)

    def test_lifecycle_action_without_a_node_group(self):
        result = self.detect(PCS_CLUSTER_ID="pcs_env")
        self.assertEqual(self.detected(result)["PCS_NODE_GROUP_ID"], "")
        self.assertIn(self.identity_line("node lifecycle action", "pcs_env", "none", "compute", "default"),
                      result.stdout)

    def test_the_tags_that_pcs_sets(self):
        self.tags(**{"aws:pcs:cluster-id": "pcs_tagged", "aws:pcs:compute-node-group-id": "pcs_ng_tagged"})
        result = self.detect()
        exported = self.detected(result)
        self.assertEqual((exported["PLATFORM"], exported["PCS_CLUSTER_ID"], exported["PCS_NODE_GROUP_ID"]),
                         ("pcs", "pcs_tagged", "pcs_ng_tagged"))
        self.assertIn(self.identity_line("instance tags", "pcs_tagged", "pcs_ng_tagged", "compute", "default"),
                      result.stdout)

    def test_the_tag_of_a_login_node_launched_outside_pcs(self):
        self.tags(**{"pcs-cluster-id": "pcs_mirror", "monitoring-role": "login"})
        self.slurmctld()
        result = self.detect()
        self.assertEqual(self.detected(result), {
            "PLATFORM": "pcs", "PLATFORM_NODE_TYPE": "login", "PLATFORM_CLUSTER_NAME": "pcs_mirror",
            "PLATFORM_REGION": "eu-west-1", "PLATFORM_USER": "ec2-user", "PCS_CLUSTER_ID": "pcs_mirror",
            "PCS_NODE_GROUP_ID": "", "PCS_SLURMCTLD_IP": SLURMCTLD, "PCS_INSTANCE_ID": INSTANCE})
        self.assertIn(self.identity_line("instance tags", "pcs_mirror", "none", "login", "monitoring-role tag"),
                      result.stdout)

    def test_the_pcs_tag_wins_over_the_mirror_tag(self):
        self.tags(**{"aws:pcs:cluster-id": "pcs_tagged", "pcs-cluster-id": "pcs_mirror"})
        self.assertEqual(self.detected(self.detect())["PCS_CLUSTER_ID"], "pcs_tagged")

    def test_the_environment_wins_over_the_tags_and_the_saved_identity(self):
        self.tags(**{"aws:pcs:cluster-id": "pcs_tagged", "aws:pcs:compute-node-group-id": "pcs_ng_tagged"})
        self.save_identity(role="compute")
        result = self.detect(PCS_CLUSTER_ID="pcs_env", PCS_COMPUTE_NODE_GROUP_ID="pcs_ng_env")
        exported = self.detected(result)
        self.assertEqual((exported["PCS_CLUSTER_ID"], exported["PCS_NODE_GROUP_ID"]), ("pcs_env", "pcs_ng_env"))

    def test_the_tags_win_over_the_saved_identity(self):
        self.tags(**{"aws:pcs:cluster-id": "pcs_tagged", "aws:pcs:compute-node-group-id": "pcs_ng_tagged"})
        self.save_identity(role="compute")
        exported = self.detected(self.detect())
        self.assertEqual((exported["PCS_CLUSTER_ID"], exported["PCS_NODE_GROUP_ID"]), ("pcs_tagged", "pcs_ng_tagged"))

    def test_the_saved_identity(self):
        self.save_identity(role="compute")
        result = self.detect()
        exported = self.detected(result)
        self.assertEqual((exported["PLATFORM"], exported["PCS_CLUSTER_ID"], exported["PCS_NODE_GROUP_ID"],
                          exported["PLATFORM_NODE_TYPE"]), ("pcs", "pcs_saved", "pcs_ng_saved", "compute"))
        self.assertIn(self.identity_line("saved identity", "pcs_saved", "pcs_ng_saved", "compute", "saved identity"),
                      result.stdout)

    def test_an_invalid_cluster_id_dies(self):
        long_id = "a" * 129
        cases = (("node lifecycle action", {"PCS_CLUSTER_ID": "pcs_x;id"}, {}, "pcs_x;id"),
                 ("node lifecycle action", {"PCS_CLUSTER_ID": "pcs x"}, {}, "pcs x"),
                 ("node lifecycle action", {"PCS_CLUSTER_ID": long_id}, {}, long_id),
                 ("instance tags", {}, {"aws:pcs:cluster-id": "pcs|x"}, "pcs|x"),
                 ("instance tags", {}, {"pcs-cluster-id": "a/b"}, "a/b"))
        for source, env, tags, value in cases:
            with self.subTest(source=source, value=value[:20]):
                self.clear_tags()
                self.tags(**tags)
                self.assert_dies(self.detect(**env), "Invalid PCS cluster ID from the %s: '%s'" % (source, value))
                self.assertFalse(os.path.exists(self.saved))

    def test_a_cluster_id_of_128_characters_is_valid(self):
        self.assertEqual(self.detected(self.detect(PCS_CLUSTER_ID="a" * 128))["PCS_CLUSTER_ID"], "a" * 128)

    def test_an_invalid_node_group_id_dies(self):
        result = self.detect(PCS_CLUSTER_ID="pcs_env", PCS_COMPUTE_NODE_GROUP_ID="pcs_ng&x")
        self.assert_dies(result, "Invalid PCS compute node group ID from the node lifecycle action: 'pcs_ng&x'")
        self.tags(**{"aws:pcs:cluster-id": "pcs_tagged", "aws:pcs:compute-node-group-id": "ng x"})
        self.assert_dies(self.detect(), "Invalid PCS compute node group ID from the instance tags: 'ng x'")

    def test_a_node_group_tag_without_a_cluster_tag_dies(self):
        self.tags(**{"aws:pcs:compute-node-group-id": "pcs_ng_tagged"})
        self.assert_dies(self.detect(), (
            "Cannot detect the PCS cluster: no PCS_CLUSTER_ID from a node lifecycle action, no aws:pcs:cluster-id or "
            "pcs-cluster-id instance tag in IMDS, and no identity saved on this instance in %s. On node groups "
            "without a launch template, run post-install.sh as a node lifecycle action. With a launch template, "
            "set MetadataOptions.InstanceMetadataTags=enabled, and set pcs-cluster-id on login nodes launched "
            "outside PCS.") % self.saved)

    def test_no_imds_token_dies(self):
        self.imds_down()
        self.assert_dies(self.detect(PCS_CLUSTER_ID="pcs_env"), "Could not get IMDS token")

    def test_no_region_dies(self):
        os.remove(os.path.join(self.box.state, "imds", "meta-data", "placement", "region"))
        self.assert_dies(self.detect(PCS_CLUSTER_ID="pcs_env"), "Could not read region")

    def test_imds_requests_carry_the_token(self):
        # The stub answers 401 without it, as IMDSv2 does.
        self.tags(**{"aws:pcs:cluster-id": "pcs_tagged"})
        self.detected(self.detect())
        self.assertIn("PUT api/token", self.requests())
        self.assertIn("GET meta-data/tags/instance/aws:pcs:cluster-id", self.requests())


class PcsRoleTest(PlatformCase):
    """login, compute or none: --role (login or compute), then the
    monitoring-role tag, then the saved role, then compute. Any other
    value stops the install."""

    TAG = "The monitoring-role tag of this node is '%s': it must be login, compute or none"

    def role(self, **env):
        self.slurmctld()
        result = self.detect(PCS_CLUSTER_ID=env.pop("PCS_CLUSTER_ID", "pcs_env"), **env)
        return self.detected(result)["PLATFORM_NODE_TYPE"], result.stdout

    def test_the_default_is_compute(self):
        role, stdout = self.role()
        self.assertEqual(role, "compute")
        self.assertIn("role compute (default)\n", stdout)

    def test_role_option(self):
        for value in ("login", "compute"):
            with self.subTest(role=value):
                role, stdout = self.role(MONITORING_ROLE=value)
                self.assertEqual(role, value)
                self.assertIn("role %s (--role)\n" % value, stdout)

    def test_another_role_dies(self):
        # --role has no none: a node that is left out runs no installer.
        for value in ("head", "Login", "login compute", "none"):
            with self.subTest(role=value):
                result = self.detect(PCS_CLUSTER_ID="pcs_env", MONITORING_ROLE=value)
                self.assert_dies(result, "MONITORING_ROLE must be login or compute, not '%s'" % value)

    def test_the_tag(self):
        for value in ("login", "compute", "none"):
            with self.subTest(tag=value):
                self.tags(**{"monitoring-role": value})
                role, stdout = self.role()
                self.assertEqual(role, value)
                self.assertIn("role %s (monitoring-role tag)\n" % value, stdout)

    def test_another_tag_dies(self):
        # In earlier releases such a tag installed nothing, and the install
        # reported success; head ran the stack without a Slurm target.
        for value in ("Login", "head", "login ", " login", "LOGIN", "computes", "None", "login,compute", ""):
            with self.subTest(tag=value):
                self.tags(**{"monitoring-role": value})
                self.slurmctld()
                self.assert_dies(self.detect(PCS_CLUSTER_ID="pcs_env"), self.TAG % value)
                # Nothing is saved, and the PCS API is not asked.
                self.assertFalse(os.path.exists(self.saved))
                self.assertEqual(self.box.calls("aws"), [])

    def test_the_message_holds_64_characters_of_the_tag(self):
        self.tags(**{"monitoring-role": "x" * 100})
        self.assert_dies(self.detect(PCS_CLUSTER_ID="pcs_env"), self.TAG % ("x" * 64))

    def test_the_option_wins_over_a_tag_that_is_no_role(self):
        self.tags(**{"monitoring-role": "Login"})
        role, stdout = self.role(MONITORING_ROLE="login")
        self.assertEqual(role, "login")
        self.assertIn("role login (--role)\n", stdout)

    def test_none_makes_no_aws_call_and_is_saved(self):
        self.tags(**{"monitoring-role": "none"})
        exported = self.detected(self.detect(PCS_CLUSTER_ID="pcs_env"))
        self.assertEqual((exported["PLATFORM_NODE_TYPE"], exported["PCS_SLURMCTLD_IP"]), ("none", ""))
        self.assertEqual(self.box.calls("aws"), [])
        self.assertIn("MONITORING_ROLE=none\n", q.read(self.saved))

    def test_the_option_wins_over_the_tag_and_the_saved_role(self):
        self.tags(**{"monitoring-role": "login"})
        self.save_identity(role="login")
        role, stdout = self.role(MONITORING_ROLE="compute")
        self.assertEqual(role, "compute")
        self.assertIn("role compute (--role)\n", stdout)

    def test_the_tag_wins_over_the_saved_role(self):
        self.tags(**{"monitoring-role": "compute"})
        self.save_identity(role="login")
        role, stdout = self.role()
        self.assertEqual(role, "compute")
        self.assertIn("role compute (monitoring-role tag)\n", stdout)

    def test_the_saved_role(self):
        # A re-run of install.sh outside the lifecycle action: no --role.
        for value in ("login", "compute", "none"):
            with self.subTest(saved=value):
                self.save_identity(cluster="pcs_env", role=value)
                role, stdout = self.role()
                self.assertEqual(role, value)
                self.assertIn("role %s (saved identity)\n" % value, stdout)

    def test_a_saved_role_that_is_no_role_dies(self):
        # An earlier release saved the tag's value as it was.
        for value in ("Login", "head", "computes"):
            with self.subTest(saved=value):
                self.save_identity(cluster="pcs_env", role=value)
                self.slurmctld()
                self.assert_dies(self.detect(), (
                    "The role saved in %s is '%s': it must be login, compute or none. Run post-install.sh with "
                    "--role login or --role compute to replace it") % (self.saved, value))
                self.assertEqual(self.box.calls("aws"), [])

    def test_an_empty_saved_role_is_the_default(self):
        self.save_identity(cluster="pcs_env", role="")
        role, stdout = self.role()
        self.assertEqual(role, "compute")
        self.assertIn("role compute (default)\n", stdout)

    def test_the_option_replaces_a_saved_role_that_is_no_role(self):
        self.save_identity(cluster="pcs_env", role="head")
        role, _ = self.role(MONITORING_ROLE="login")
        self.assertEqual(role, "login")
        self.assertIn("MONITORING_ROLE=login\n", q.read(self.saved))


class SlurmctldTest(PlatformCase):
    """The address of the Slurm controller, which Prometheus on a login node
    scrapes: the endpoint's privateIpAddress, or its ipv6Address on a
    cluster with IPv6 networking."""

    def login(self):
        self.forget("aws.log")
        return self.detect(PCS_CLUSTER_ID="pcs_env", MONITORING_ROLE="login")

    def test_a_login_node_asks_the_pcs_api(self):
        self.slurmctld()
        exported = self.detected(self.login())
        self.assertEqual(exported["PCS_SLURMCTLD_IP"], SLURMCTLD)
        # An IPv4 address is used as it is, after one call.
        self.assertEqual(self.box.calls("aws"), [GET_CLUSTER % "privateIpAddress"])

    def test_an_ipv6_address_goes_in_brackets(self):
        # With IPv6 networking the API gives an empty privateIpAddress, and
        # the address as ipv6Address. A target is written [address]:port.
        for first in ("", "None"):
            with self.subTest(privateIpAddress=first):
                self.slurmctld(first, SLURMCTLD_IPV6)
                exported = self.detected(self.login())
                self.assertEqual(exported["PCS_SLURMCTLD_IP"], "[2001:db8::10]")
                self.assertEqual(self.box.calls("aws"),
                                 [GET_CLUSTER % "privateIpAddress", GET_CLUSTER % "ipv6Address"])

    def test_ipv6_addresses(self):
        for address in ("2001:db8:0:1:1234:5678:9abc:def0", "2001:DB8::A", "fd00:ec2::10",
                        "2001:0db8:0000:0000:0000:0000:0000:0010"):
            with self.subTest(address=address):
                self.slurmctld("", address)
                self.assertEqual(self.detected(self.login())["PCS_SLURMCTLD_IP"], "[%s]" % address)

    def test_no_address_dies(self):
        # Empty: the cluster has no such address. None: the AWS CLI's text
        # for a field that isn't there, as before the cluster has endpoints.
        for first, second in (("", ""), ("None", "None"), ("", "None"), ("None", "")):
            with self.subTest(privateIpAddress=first, ipv6Address=second):
                self.slurmctld(first, second)
                self.assert_dies(self.login(), NO_ADDRESS % (first, second))

    def test_an_answer_that_is_not_an_address_dies(self):
        long_answer = "a" * 100
        cases = (("10.0.0", ""), ("10.0.0.10.1", ""), ("10.0.0.10:6817", ""), ("", "10.0.0.10"),
                 ("", "2001:db8::10/64"), ("", "fe80::1%eth0"), ("", "[2001:db8::10]"), ("", "abcd"), ("", ":"),
                 ("", "2001:db8::10 2001:db8::11"), ("", "2001:db8::10|x"),
                 ("", "2001:0db8:0000:0000:0000:0000:0000:0010:1"))
        for first, second in cases:
            with self.subTest(privateIpAddress=first, ipv6Address=second):
                self.slurmctld(first, second)
                self.assert_dies(self.login(), NO_ADDRESS % (first, second))
        # The message holds 64 characters of an answer at most.
        self.slurmctld(long_answer, long_answer)
        self.assert_dies(self.login(), NO_ADDRESS % ("a" * 64, "a" * 64))

    def test_a_failing_call_dies(self):
        result = self.login()
        self.assert_dies(result, "Could not resolve slurmctld endpoint")
        self.assertEqual(self.box.calls("aws"), [GET_CLUSTER % "privateIpAddress"])

    def test_a_failing_second_call_dies(self):
        self.slurmctld("")
        self.assert_dies(self.login(), "Could not resolve slurmctld endpoint")
        self.assertEqual(self.box.calls("aws"), [GET_CLUSTER % "privateIpAddress", GET_CLUSTER % "ipv6Address"])

    def test_a_compute_node_makes_no_aws_call(self):
        exported = self.detected(self.detect(PCS_CLUSTER_ID="pcs_env"))
        self.assertEqual(exported["PCS_SLURMCTLD_IP"], "")
        self.assertEqual(self.box.calls("aws"), [])


class InstanceIdTest(PlatformCase):
    """This instance's ID: read from IMDS once, saved with the identity, and
    exported for the login node's own scrape target, which
    installer/install.sh renders."""

    ASKED = "GET meta-data/instance-id"
    NOT_SAVED = ("[monitoring-install][WARN] Could not read this instance's ID from IMDS: not saving the PCS identity "
                 "to %s\n")

    def test_exported_and_asked_once(self):
        self.slurmctld()
        for env in ({"MONITORING_ROLE": "login"}, {}):
            with self.subTest(env=env):
                self.forget("curl.log")
                # A first install: no identity is saved yet.
                if os.path.exists(self.saved):
                    os.remove(self.saved)
                exported = self.detected(self.detect(PCS_CLUSTER_ID="pcs_env", **env))
                self.assertEqual(exported["PCS_INSTANCE_ID"], INSTANCE)
                self.assertEqual(self.requests().count(self.ASKED), 1)
                self.assertIn("INSTANCE_ID=%s\n" % INSTANCE, q.read(self.saved))

    def test_one_more_request_compares_a_saved_identity(self):
        # platform.sh asks, before pcs.sh is loaded, whether the saved
        # identity is this instance's.
        self.save_identity(cluster="pcs_env", role="compute")
        self.assertEqual(self.detected(self.detect())["PCS_INSTANCE_ID"], INSTANCE)
        self.assertEqual(self.requests().count(self.ASKED), 2)

    def test_empty_when_imds_gives_none(self):
        os.remove(os.path.join(self.box.state, "imds", "meta-data", "instance-id"))
        self.slurmctld()
        result = self.detect(PCS_CLUSTER_ID="pcs_env", MONITORING_ROLE="login")
        self.assertEqual(self.detected(result)["PCS_INSTANCE_ID"], "")
        self.assertEqual(result.stderr, self.NOT_SAVED % self.saved)
        self.assertEqual(self.requests().count(self.ASKED), 1)
        self.assertFalse(os.path.exists(self.saved))

    def test_an_answer_that_is_no_id_is_not_used(self):
        # The ID goes into a sed expression and into prometheus.yml.
        for answer in ("i-0123456789abcdef0|x", "i-0123 456", "$(id)", "a" * 129, ""):
            with self.subTest(answer=answer[:24]):
                self.imds({"meta-data/instance-id": answer})
                result = self.detect(PCS_CLUSTER_ID="pcs_env")
                self.assertEqual(self.detected(result)["PCS_INSTANCE_ID"], "")
                self.assertEqual(result.stderr, self.NOT_SAVED % self.saved)
                self.assertFalse(os.path.exists(self.saved))

    def test_other_platforms_export_none(self):
        self.cfnconfig()
        self.assertNotIn("PCS_INSTANCE_ID", self.detected(self.detect()))


class SavedIdentityTest(PlatformCase):
    """pcs-node.env: written by every PCS install, read by a later one."""

    def test_the_file(self):
        self.slurmctld()
        self.detected(self.detect(PCS_CLUSTER_ID="pcs_env", PCS_COMPUTE_NODE_GROUP_ID="pcs_ng_env",
                                  MONITORING_ROLE="login"))
        self.assertEqual(q.read(self.saved), "INSTANCE_ID=%s\nPCS_CLUSTER_ID=pcs_env\n"
                                             "PCS_COMPUTE_NODE_GROUP_ID=pcs_ng_env\nMONITORING_ROLE=login\n" % INSTANCE)
        self.assertEqual(stat.S_IMODE(os.stat(self.saved).st_mode), 0o644)
        self.assertEqual(os.listdir(os.path.dirname(self.saved)), ["pcs-node.env"])

    def test_a_later_run_finds_what_the_first_one_saved(self):
        self.slurmctld()
        first = self.detected(self.detect(PCS_CLUSTER_ID="pcs_env", PCS_COMPUTE_NODE_GROUP_ID="pcs_ng_env",
                                          MONITORING_ROLE="login"))
        result = self.detect()
        self.assertEqual(self.detected(result), first)
        self.assertIn("PCS identity from saved identity: cluster pcs_env, node group pcs_ng_env, role login "
                      "(saved identity)\n", result.stdout)

    def test_not_written_without_an_instance_id(self):
        os.remove(os.path.join(self.box.state, "imds", "meta-data", "instance-id"))
        result = self.detect(PCS_CLUSTER_ID="pcs_env")
        self.assertEqual(self.detected(result)["PCS_CLUSTER_ID"], "pcs_env")
        self.assertEqual(result.stderr, "[monitoring-install][WARN] Could not read this instance's ID from IMDS: "
                                        "not saving the PCS identity to %s\n" % self.saved)
        self.assertFalse(os.path.exists(self.saved))

    def test_ignored_on_another_instance(self):
        # An AMI baked from a monitored node carries the file.
        for label, instance, shown in (("another instance", OTHER_INSTANCE, OTHER_INSTANCE), ("no ID", "", "none")):
            with self.subTest(saved=label):
                self.save_identity(instance=instance)
                result = self.detect()
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, "[monitoring-install] Ignoring %s: it was saved on another instance "
                                                "(%s)\n" % (self.saved, shown))
                self.assertEqual(result.stderr, NOTHING)

    def test_ignored_when_imds_gives_no_instance_id(self):
        self.save_identity()
        self.imds_down()
        result = self.detect()
        self.assertEqual(result.returncode, 1)
        self.assertIn("it was saved on another instance (%s)\n" % INSTANCE, result.stdout)

    def test_a_line_that_is_not_a_plain_value_is_ignored_and_never_run(self):
        marker = os.path.join(self.box.state, "executed")
        lines = ("PCS_CLUSTER_ID=$(touch %s)" % marker, "PCS_CLUSTER_ID=`touch %s`" % marker,
                 "PCS_CLUSTER_ID=pcs_saved; touch %s" % marker, "PCS_CLUSTER_ID='pcs_saved'",
                 "PCS_CLUSTER_ID=" + "a" * 129, "export PCS_CLUSTER_ID=pcs_saved", " PCS_CLUSTER_ID=pcs_saved")
        for line in lines:
            with self.subTest(line=line[:40]):
                self.box.write(self.saved, "INSTANCE_ID=%s\n%s\nMONITORING_ROLE=login\n" % (INSTANCE, line))
                result = self.detect()
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr, NOTHING)
                self.assertFalse(os.path.exists(marker))

    def test_other_lines_are_skipped(self):
        self.box.write(self.saved, "# saved by the installer\n\nUNKNOWN=x\nINSTANCE_ID=%s\nPCS_CLUSTER_ID=pcs_saved\n"
                                   "PCS_COMPUTE_NODE_GROUP_ID=\nMONITORING_ROLE=compute" % INSTANCE)
        exported = self.detected(self.detect())
        self.assertEqual((exported["PCS_CLUSTER_ID"], exported["PCS_NODE_GROUP_ID"], exported["PLATFORM_NODE_TYPE"]),
                         ("pcs_saved", "", "compute"))


class ImdsHasPcsTagTest(PlatformCase):

    def has_tag(self):
        return self.box.run(["bash", "-c", SOURCE + "imds_has_pcs_tag", "_", self.box.tree]).returncode

    def test_tags(self):
        cases = (({"aws:pcs:cluster-id": "pcs_x"}, 0), ({"aws:pcs:compute-node-group-id": "pcs_ng"}, 0),
                 ({"pcs-cluster-id": "pcs_x"}, 0), ({"Name": "n", "aws:autoscaling:groupName": "g"}, 1),
                 ({"my-pcs-cluster-id": "x", "pcs-cluster-id-2": "y"}, 1))
        for tags, status in cases:
            with self.subTest(tags=sorted(tags)):
                self.clear_tags()
                self.tags(**tags)
                self.assertEqual(self.has_tag(), status)

    def test_no_tags_in_imds(self):
        # InstanceMetadataTags is not enabled: the tags path is a 404.
        self.assertEqual(self.has_tag(), 1)

    def test_no_token(self):
        self.tags(**{"aws:pcs:cluster-id": "pcs_x"})
        self.imds_down()
        self.assertEqual(self.has_tag(), 1)


class PcsUserTest(PlatformCase):

    def user(self, users, home_ubuntu=False):
        self.users(*users)
        if home_ubuntu:
            os.makedirs(self.box.path("/home/ubuntu"), exist_ok=True)
        return self.detected(self.detect(PCS_CLUSTER_ID="pcs_env"))["PLATFORM_USER"]

    def test_users(self):
        self.assertEqual(self.user(["ec2-user"]), "ec2-user")
        self.assertEqual(self.user(["ec2-user", "rocky"]), "ec2-user")
        self.assertEqual(self.user(["rocky"]), "rocky")
        self.assertEqual(self.user([]), "ec2-user")
        self.assertEqual(self.user(["ec2-user", "ubuntu"]), "ec2-user")
        self.assertEqual(self.user(["ec2-user", "ubuntu"], home_ubuntu=True), "ubuntu")


class ResTest(PlatformCase):

    def test_from_the_environment(self):
        self.assertEqual(self.detected(self.detect(RES_ENVIRONMENT_NAME="res-a")), {
            "PLATFORM": "res", "PLATFORM_NODE_TYPE": "compute", "PLATFORM_CLUSTER_NAME": "res-a",
            "PLATFORM_REGION": "eu-west-1", "PLATFORM_USER": "ec2-user"})
        self.assertEqual(self.box.calls("aws"), [])

    def test_from_the_tag(self):
        self.tags(**{"res:EnvironmentName": "res-b", "Name": "desktop"})
        self.assertEqual(self.detected(self.detect()), {
            "PLATFORM": "res", "PLATFORM_NODE_TYPE": "compute", "PLATFORM_CLUSTER_NAME": "res-b",
            "PLATFORM_REGION": "eu-west-1", "PLATFORM_USER": "ec2-user"})

    def test_the_environment_wins_over_the_tag(self):
        self.tags(**{"res:EnvironmentName": "res-b"})
        self.assertEqual(self.detected(self.detect(RES_ENVIRONMENT_NAME="res-a"))["PLATFORM_CLUSTER_NAME"], "res-a")

    def test_an_ubuntu_desktop(self):
        self.users("ubuntu")
        os.makedirs(self.box.path("/home/ubuntu"))
        self.assertEqual(self.detected(self.detect(RES_ENVIRONMENT_NAME="res-a"))["PLATFORM_USER"], "ubuntu")

    def test_a_rocky_linux_desktop(self):
        # Rocky Linux images have the user rocky, and no ec2-user: with
        # ec2-user here, the install failed when it added the user to the
        # docker group.
        self.users("rocky")
        self.assertEqual(self.detected(self.detect(RES_ENVIRONMENT_NAME="res-a"))["PLATFORM_USER"], "rocky")

    def test_the_users_of_a_desktop(self):
        # As on AWS PCS (PcsUserTest): one lookup for both platforms.
        for users, user in ((["ec2-user"], "ec2-user"), (["ec2-user", "rocky"], "ec2-user"), ([], "ec2-user"),
                            (["ec2-user", "ubuntu"], "ec2-user")):
            with self.subTest(users=users):
                self.users(*users)
                self.assertEqual(self.detected(self.detect(RES_ENVIRONMENT_NAME="res-a"))["PLATFORM_USER"], user)

    def test_pcs_wins_over_res(self):
        self.tags(**{"aws:pcs:cluster-id": "pcs_tagged", "res:EnvironmentName": "res-b"})
        self.assertEqual(self.detected(self.detect(RES_ENVIRONMENT_NAME="res-a"))["PLATFORM"], "pcs")


class NothingTest(PlatformCase):

    def test_no_marker(self):
        result = self.detect()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, NOTHING)
        self.assertEqual(result.stdout, "")

    def test_other_tags_only(self):
        self.tags(Name="node", Project="x")
        result = self.detect()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, NOTHING)

    def test_imds_down(self):
        self.imds_down()
        result = self.detect()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, NOTHING)


if __name__ == "__main__":
    unittest.main()
