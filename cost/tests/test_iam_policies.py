"""The IAM policy for compute nodes, iam/monitoring-compute-node-policy.json
(iam/README.md, "Compute nodes").

Every job on a compute node can use the node's role: the instance metadata
service answers every process there. AmazonSSMManagedInstanceCore, which
the docs gave queues for SSM access up to v3.4.3, allows ssm:GetParameter
on every parameter, so a job could read the Grafana admin password and the
Cognito settings. The policy file gives a queue or an AWS PCS compute node
group Session Manager and Run Command without any parameter action, and
denies the Grafana parameters of every cluster, so that the denial also
holds on a role that keeps the managed policy.

These tests check the file's three statements, match its Deny against the
parameters that the installer names, and check that the test harness gives
compute nodes this policy and not the managed one.
"""
import json
import os
import re
import unittest

from . import test_queries as q

IAM = os.path.join(q.REPO, "iam")
COMPUTE_POLICY = os.path.join(IAM, "monitoring-compute-node-policy.json")
HEAD_POLICY = os.path.join(IAM, "monitoring-head-node-policy.json")
LOGIN_POLICY = os.path.join(IAM, "monitoring-login-node-policy.json")
INSTALL_SH = os.path.join(q.REPO, "installer", "install.sh")
TEST_CLUSTERS = os.path.join(q.REPO, "test-clusters")
MANAGED_POLICY = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"

# What the SSM agent needs for Session Manager and Run Command.
AGENT_ACTIONS = [
    "ssm:UpdateInstanceInformation",
    "ssmmessages:CreateControlChannel", "ssmmessages:CreateDataChannel",
    "ssmmessages:OpenControlChannel", "ssmmessages:OpenDataChannel",
    "ec2messages:AcknowledgeMessage", "ec2messages:DeleteMessage", "ec2messages:FailMessage",
    "ec2messages:GetEndpoint", "ec2messages:GetMessages", "ec2messages:SendReply"]
# The actions of AmazonSSMManagedInstanceCore, version 2, all on "*". The
# policy file must allow nothing beyond them: it adds no permission to what
# the docs gave queues before.
MANAGED_ACTIONS = AGENT_ACTIONS + [
    "ssm:DescribeAssociation", "ssm:GetDeployablePatchSnapshotForInstance", "ssm:GetDocument",
    "ssm:DescribeDocument", "ssm:GetManifest", "ssm:GetParameter", "ssm:GetParameters", "ssm:ListAssociations",
    "ssm:ListInstanceAssociations", "ssm:PutInventory", "ssm:PutComplianceItems",
    "ssm:PutConfigurePackageResult", "ssm:UpdateAssociationStatus", "ssm:UpdateInstanceAssociationStatus"]
GRAFANA_PARAMETERS = ["arn:*:ssm:*:*:parameter/parallelcluster/*/grafana/*",
                      "arn:*:ssm:*:*:parameter/pcs/*/grafana/*"]
# Parameter Store authorizes GetParametersByPath against the path that the
# call names, not against the parameters below it, so the Deny names every
# path above the Grafana parameters.
PATHS_ABOVE = ["arn:*:ssm:*:*:parameter/",
               "arn:*:ssm:*:*:parameter/parallelcluster", "arn:*:ssm:*:*:parameter/parallelcluster/*",
               "arn:*:ssm:*:*:parameter/pcs", "arn:*:ssm:*:*:parameter/pcs/*"]
# (partition, Region) of the ARNs that the Deny is matched against.
PARTITIONS = (("aws", "us-east-1"), ("aws-us-gov", "us-gov-west-1"), ("aws-cn", "cn-north-1"))
# (platform, cluster) as the installer names them in the parameters' paths.
CLUSTERS = (("parallelcluster", "demo"), ("pcs", "pcs_abc123def4"))


def load(path):
    with open(path) as f:
        return json.load(f)


def as_list(value):
    return value if isinstance(value, list) else [value]


def matches(pattern, value):
    """IAM's matching of a resource or an action: * is any run of characters, ? any one."""
    regex = "".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in pattern)
    return re.fullmatch(regex, value, re.S) is not None


def denied(policy, action, resource):
    """Whether a Deny statement of the policy matches the action on the resource."""
    return any(statement["Effect"] == "Deny"
               and any(matches(a.lower(), action.lower()) for a in as_list(statement["Action"]))
               and any(matches(r, resource) for r in as_list(statement["Resource"]))
               for statement in policy["Statement"])


def parameter_arn(partition, region, path):
    return "arn:%s:ssm:%s:123456789012:parameter%s" % (partition, region, path)


def installer_parameters():
    """The paths of the two Grafana parameters, as install.sh names them, for each platform and cluster."""
    templates = re.findall(r'^\s*(?:GRAFANA|COGNITO)_SSM_PARAM="(/\$\{PLATFORM\}/\$\{PLATFORM_CLUSTER_NAME\}/[^"]+)"$',
                           q.read(INSTALL_SH), re.M)
    return [template.replace("${PLATFORM}", platform).replace("${PLATFORM_CLUSTER_NAME}", cluster)
            for template in templates for platform, cluster in CLUSTERS]


def heredoc(text):
    """The cluster configuration that pc-create.sh writes."""
    m = re.search(r'^cat > "\$\{CONFIG\}" <<EOF\n(.*?)^EOF$', text, re.M | re.S)
    if m is None:
        raise AssertionError("no cluster configuration in pc-create.sh")
    return m.group(1)


class ComputeNodePolicyTest(unittest.TestCase):

    def setUp(self):
        self.policy = load(COMPUTE_POLICY)
        self.statements = self.policy["Statement"]

    def test_three_statements(self):
        self.assertEqual(self.policy["Version"], "2012-10-17")
        self.assertEqual([(s["Sid"], s["Effect"]) for s in self.statements], [
            ("SsmAgentSessionManagerAndRunCommand", "Allow"),
            ("DenyTheGrafanaParametersOfEveryCluster", "Deny"),
            ("DenyReadsByPathAboveThem", "Deny")])
        for statement in self.statements:
            self.assertEqual(sorted(statement), ["Action", "Effect", "Resource", "Sid"])

    def test_the_allow_is_the_agents_actions_and_no_parameter_action(self):
        allow = self.statements[0]
        self.assertEqual(allow["Action"], AGENT_ACTIONS)
        self.assertEqual(allow["Resource"], "*")
        for action in allow["Action"]:
            with self.subTest(action=action):
                # No wildcard, nothing about parameters, and nothing that
                # the managed policy doesn't allow.
                self.assertRegex(action, r"^[a-z0-9]+:[A-Za-z]+$")
                self.assertNotIn("parameter", action.lower())
                self.assertIn(action, MANAGED_ACTIONS)

    def test_the_denies(self):
        self.assertEqual((self.statements[1]["Action"], self.statements[1]["Resource"]), ("ssm:*", GRAFANA_PARAMETERS))
        self.assertEqual((self.statements[2]["Action"], self.statements[2]["Resource"]),
                         ("ssm:GetParametersByPath", PATHS_ABOVE))

    def test_the_installers_parameters_are_denied(self):
        paths = installer_parameters()
        self.assertEqual(paths, ["/parallelcluster/demo/grafana/admin-password",
                                 "/pcs/pcs_abc123def4/grafana/admin-password",
                                 "/parallelcluster/demo/grafana/cognito", "/pcs/pcs_abc123def4/grafana/cognito"])
        for partition, region in PARTITIONS:
            for path in paths:
                for action in ("ssm:GetParameter", "ssm:GetParameters", "ssm:GetParameterHistory",
                               "ssm:GetParametersByPath", "ssm:PutParameter", "ssm:DeleteParameter"):
                    with self.subTest(partition=partition, path=path, action=action):
                        self.assertTrue(denied(self.policy, action, parameter_arn(partition, region, path)))

    def test_reads_by_path_above_them_are_denied(self):
        for partition, region in PARTITIONS:
            for path in ("/", "/parallelcluster", "/parallelcluster/", "/parallelcluster/demo",
                         "/parallelcluster/demo/grafana", "/parallelcluster/demo/grafana/", "/pcs",
                         "/pcs/pcs_abc123def4", "/pcs/pcs_abc123def4/grafana"):
                with self.subTest(partition=partition, path=path):
                    self.assertTrue(denied(self.policy, "ssm:GetParametersByPath",
                                           parameter_arn(partition, region, path)))

    def test_other_parameters_and_other_actions_are_not_denied(self):
        for action, path in (("ssm:GetParameter", "/my/app/setting"),
                             ("ssm:GetParametersByPath", "/my/app"),
                             ("ssm:GetParameter", "/parallelcluster/demo/other/setting"),
                             ("ssm:GetParameter", "/pcs/pcs_abc123def4/other"),
                             ("ssm:GetParameter", "/parallelclusters"),
                             ("ssm:GetParameter", "/grafana/admin-password")):
            with self.subTest(action=action, path=path):
                self.assertFalse(denied(self.policy, action, parameter_arn("aws", "us-east-1", path)))
        for action in AGENT_ACTIONS:
            with self.subTest(action=action):
                self.assertFalse(denied(self.policy, action, "*"))

    def test_it_cannot_go_on_the_head_or_login_nodes_role(self):
        # A reminder in code: the head node's and the login node's policies
        # allow what this one denies, and a Deny wins. On one role, the
        # installer and the password refresh could no longer read their own
        # parameters.
        for path, placeholder, cluster, parameters in (
                (HEAD_POLICY, "ClusterName", "demo", "/parallelcluster/demo/grafana/"),
                (LOGIN_POLICY, "ClusterId", "pcs_abc123def4", "/pcs/pcs_abc123def4/grafana/")):
            statements = dict((s["Sid"], s) for s in load(path)["Statement"])
            for sid, name in (("SSMReadTheGrafanaParametersOfThisCluster", "*"),
                              ("SSMCreateTheGrafanaAdminPasswordOnce", "admin-password")):
                statement = statements[sid]
                self.assertEqual(statement["Effect"], "Allow")
                resource = statement["Resource"]
                for key, value in (("Partition", "aws"), ("Region", "us-east-1"), ("AccountId", "123456789012"),
                                   (placeholder, cluster)):
                    resource = resource.replace("${%s}" % key, value)
                self.assertEqual(resource, parameter_arn("aws", "us-east-1", parameters + name))
                for action in statement["Action"]:
                    with self.subTest(policy=os.path.basename(path), action=action):
                        self.assertTrue(denied(self.policy, action, resource.replace("*", "admin-password")))


class TestHarnessTest(unittest.TestCase):
    """test-clusters/: the queues and the AWS PCS compute nodes get the
    policy file, and only the head and login nodes the managed policy."""

    def read(self, name):
        return q.read(os.path.join(TEST_CLUSTERS, name))

    def test_settings_create_the_policy_from_the_file(self):
        text = self.read("settings.sh")
        self.assertIn('\nCOMPUTE_POLICY_NAME="${PREFIX}-compute-nodes"\n', text)
        self.assertIn('--policy-document "file://${TC_DIR}/../iam/monitoring-compute-node-policy.json"', text)
        self.assertTrue(os.path.samefile(os.path.join(TEST_CLUSTERS, os.pardir, "iam",
                                                      "monitoring-compute-node-policy.json"), COMPUTE_POLICY))

    def test_parallelcluster_queues(self):
        text = self.read("pc-create.sh")
        config = heredoc(text)
        head, _, queues = config.partition("\nScheduling:\n")
        policy = "- Policy: %s" % MANAGED_POLICY
        self.assertEqual((head.count(policy), queues.count("AmazonSSMManagedInstanceCore")), (1, 0))
        self.assertEqual(config.count("AmazonSSMManagedInstanceCore"), 1)
        self.assertEqual(len(re.findall(r"^    - Name: \S+$", queues, re.M)), 2)
        self.assertEqual(len(re.findall(r"^          - Policy: \$\{COMPUTE_POLICY_ARN\}", queues, re.M)), 2)
        self.assertEqual(len(re.findall(r"^\s*- Policy: ", queues, re.M)), 2)
        # Set before the configuration is written.
        assignment = '\nCOMPUTE_POLICY_ARN="$(compute_policy_arn)"\n'
        self.assertEqual(text.count(assignment), 1)
        self.assertLess(text.index(assignment), text.index('cat > "${CONFIG}" <<EOF'))

    def test_pcs_compute_nodes(self):
        code = [line.strip() for line in self.read("pcs-create.sh").split("\n")
                if line.strip() and not line.strip().startswith("#")]
        login = code.index('make_role "${ROLE_LOGIN}" %s' % MANAGED_POLICY)
        compute = code.index('make_role "${ROLE_COMPUTE}" "${COMPUTE_POLICY_ARN}"')
        self.assertEqual(code[compute - 1], 'COMPUTE_POLICY_ARN="$(compute_policy_arn)"')
        self.assertLess(login, compute)
        self.assertEqual(len([line for line in code if line.startswith("make_role ")]), 2)
        # make_role attaches the policy it is given, and no other.
        self.assertEqual([line for line in code if "attach-role-policy" in line],
                         ['aws iam attach-role-policy --role-name "$1" --policy-arn "$2"'])
        # A compute role of an earlier run loses the managed policy.
        self.assertEqual(code[compute + 1:compute + 3],
                         ['aws iam detach-role-policy --role-name "${ROLE_COMPUTE}" \\',
                          '--policy-arn %s 2>/dev/null || true' % MANAGED_POLICY])

    def test_teardown_deletes_the_policy(self):
        text = self.read("teardown.sh")
        self.assertIn('\ncompute_policy="$(find_compute_policy)"\n', text)
        delete = text.index('aws iam delete-policy --policy-arn "${compute_policy}"')
        # After the roles that have it are gone.
        self.assertLess(text.index('wait_until 60 30 "ParallelCluster ${PC_CLUSTER} to be deleted" pc_gone'), delete)
        self.assertLess(text.index('aws iam delete-role --role-name "${role}"'), delete)


if __name__ == "__main__":
    unittest.main()
