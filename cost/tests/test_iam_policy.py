"""The least-privilege IAM policies that the docs tell users to render with
iam/render-policy.sh: a ParallelCluster head node's
(iam/monitoring-head-node-policy.json) and, with --platform pcs, an AWS PCS
login node's (iam/monitoring-login-node-policy.json).

The script fills a template's placeholders for one cluster and takes the
partition from the Region. These tests run it with bash, for both platforms
and for a Region of each partition, and check what comes out: JSON, with no
placeholder left, whose ARNs all name the Region's partition, the Region and
the account, and with the S3 statement only when a bucket is given. A stub
aws stands in for STS.

They also check what the two policies allow on the Grafana parameters. The
role may read the cluster's two parameters and create the admin password,
which the first install does. It may not overwrite either, so a process
that can use the role (on an AWS PCS login node, every local account) can't
replace the password or the Cognito settings. No statement names AWS KMS:
the parameters are under the account's default key, which needs none. And
the log groups, on ParallelCluster, and the AWS PCS actions are those of
the cluster alone.

And they check that the policies allow the calls that the stack's
components make: up to v3.6.1 AWS refused two of them, whenever they were
made, and CloudTrail recorded each refusal. Prometheus's EC2 service
discovery reads the Region's Availability Zones, and asked again at every
refresh after a refusal. Grafana's CloudWatch data source asks before each
CloudWatch Logs query whether the account is a monitoring account of
CloudWatch cross-account observability, and has no setting that leaves the
question out. The Logs queries are those of the Cluster Logs dashboard, on
ParallelCluster only.
"""
import collections
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from . import test_iam_policies as policies
from . import test_queries as q

SCRIPT = os.path.join(q.REPO, "iam", "render-policy.sh")
IAM_README = os.path.join(q.REPO, "iam", "README.md")
ACCOUNT = "123456789012"
PARTITIONS = (("us-east-1", "aws"), ("eu-central-1", "aws"), ("us-gov-west-1", "aws-us-gov"),
              ("us-gov-east-1", "aws-us-gov"), ("cn-north-1", "aws-cn"), ("cn-northwest-1", "aws-cn"))
S3_SID = "S3ReadPostInstallBucketOnly"
# Logs its arguments to $STUB/aws.log. With $STUB/account it answers
# `sts get-caller-identity --query Account --output text`; any other call,
# and every call without that file, fails.
AWS = r'''#!/bin/sh
printf '%s\n' "$*" >> "$STUB/aws.log"
[ -e "$STUB/account" ] && [ "$*" = "sts get-caller-identity --query Account --output text" ] || exit 255
cat "$STUB/account"
'''
# What differs between the two policies: the option that selects the
# template, the template, its placeholder for the cluster, a cluster as the
# platform names it, and the path of the cluster's Grafana parameters.
Platform = collections.namedtuple("Platform", "name options template placeholder cluster parameters sids")
PLATFORMS = (
    Platform("parallelcluster", (), os.path.join(q.REPO, "iam", "monitoring-head-node-policy.json"),
             "ClusterName", "mycluster", "/parallelcluster/mycluster/grafana/",
             ["EC2DescribeForPrometheusSdAndCostMetrics", "PricingReadForCostMetrics", S3_SID,
              "SSMReadTheGrafanaParametersOfThisCluster", "SSMCreateTheGrafanaAdminPasswordOnce",
              "SSMNeverOverwriteTheGrafanaParameters", "CloudWatchMetricsReadForStorageDashboard",
              "CloudWatchLogsReadForClusterLogs", "CloudWatchLogsQueryAndListForClusterLogs",
              "OamListSinksForClusterLogs"]),
    Platform("pcs", ("--platform", "pcs"), os.path.join(q.REPO, "iam", "monitoring-login-node-policy.json"),
             "ClusterId", "pcs_abc123def4", "/pcs/pcs_abc123def4/grafana/",
             ["PcsReadThisCluster", "PcsListNodeGroupsOfThisCluster", "PcsRegisterLoginNodeOfThisCluster",
              "EC2DescribeForPrometheusSdAndCostMetrics",
              "PricingReadForCostMetrics", S3_SID, "SSMReadTheGrafanaParametersOfThisCluster",
              "SSMCreateTheGrafanaAdminPasswordOnce", "SSMNeverOverwriteTheGrafanaParameters",
              "CloudWatchMetricsReadForStorageDashboard", "SsmAgentSessionManagerAndRunCommand"]),
)
HEAD, LOGIN = PLATFORMS
NOT_AN_ID = "AWS PCS needs the cluster ID (pcs_...), not its name: '%s' is not an ID."


def strings(value):
    """Every string in a JSON value."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            for s in strings(item):
                yield s
    elif isinstance(value, list):
        for item in value:
            for s in strings(item):
                yield s


def actions(statement):
    return policies.as_list(statement["Action"])


def resources(statement):
    return policies.as_list(statement["Resource"])


class RenderCase(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.bin = os.path.join(self.dir, "bin")
        os.mkdir(self.bin)
        with open(os.path.join(self.bin, "aws"), "w") as f:
            f.write(AWS)
        os.chmod(os.path.join(self.bin, "aws"), 0o755)

    def render(self, *args):
        env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"], STUB=self.dir)
        return subprocess.run(["bash", SCRIPT] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, env=env)

    def policy(self, *args):
        result = self.render(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("${", result.stdout)
        return json.loads(result.stdout)

    def rendered(self, platform, region="us-east-1"):
        """The platform's policy for its cluster, without the S3 statement."""
        return self.policy(*(platform.options + (platform.cluster, region, ACCOUNT)))

    def aws_calls(self):
        path = os.path.join(self.dir, "aws.log")
        return q.read(path).split("\n")[:-1] if os.path.exists(path) else []

    def parameter(self, platform, name, partition="aws", region="us-east-1"):
        return policies.parameter_arn(partition, region, platform.parameters + name)


class RenderPolicyTest(RenderCase):

    def test_every_arn_names_the_partition_the_region_and_the_account(self):
        for platform in PLATFORMS:
            for region, partition in PARTITIONS:
                with self.subTest(platform=platform.name, region=region):
                    policy = self.policy(*(platform.options + (platform.cluster, region, ACCOUNT, "my-bucket")))
                    arns = [s for s in strings(policy) if s.startswith("arn:")]
                    self.assertGreaterEqual(len(arns), 5)
                    for arn in arns:
                        fields = arn.split(":", 5)
                        self.assertEqual(len(fields), 6, arn)
                        self.assertEqual(fields[1], partition, arn)
                        self.assertIn(fields[3], ("", region), arn)
                        self.assertIn(fields[4], ("", ACCOUNT), arn)
        # The account was given: STS is not asked.
        self.assertEqual(self.aws_calls(), [])

    def test_the_cluster_scopes_the_grafana_parameters(self):
        for platform in PLATFORMS:
            with self.subTest(platform=platform.name):
                policy = self.rendered(platform)
                self.assertIn(self.parameter(platform, "*"), list(strings(policy)))
                self.assertNotIn(platform.placeholder, json.dumps(policy))
                # Every ARN of a parameter is under the cluster's path.
                parameters = [s for s in strings(policy) if ":parameter/" in s]
                self.assertEqual(sorted(set(parameters)),
                                 [self.parameter(platform, "*"), self.parameter(platform, "admin-password")])

    def test_the_statements(self):
        for platform in PLATFORMS:
            with self.subTest(platform=platform.name):
                template = json.loads(q.read(platform.template))
                self.assertEqual(template["Version"], "2012-10-17")
                self.assertEqual([statement["Sid"] for statement in template["Statement"]], platform.sids)

    def test_the_s3_statement_is_there_only_with_a_bucket(self):
        for platform in PLATFORMS:
            sids = platform.sids
            self.assertIn(S3_SID, sids)
            with self.subTest(platform=platform.name):
                without = self.rendered(platform)
                self.assertEqual([statement["Sid"] for statement in without["Statement"]],
                                 [sid for sid in sids if sid != S3_SID])
                self.assertNotIn("PLACEHOLDER", json.dumps(without))
            for region, partition in (("us-east-1", "aws"), ("cn-north-1", "aws-cn")):
                with self.subTest(platform=platform.name, region=region):
                    with_bucket = self.policy(*(platform.options + (platform.cluster, region, ACCOUNT, "my-bucket")))
                    self.assertEqual([statement["Sid"] for statement in with_bucket["Statement"]], sids)
                    s3 = [s for s in with_bucket["Statement"] if s["Sid"] == S3_SID][0]
                    self.assertEqual(s3["Resource"], ["arn:%s:s3:::my-bucket" % partition,
                                                      "arn:%s:s3:::my-bucket/*" % partition])

    def test_only_the_placeholders_change(self):
        # Putting the placeholders back into a rendering gives the template.
        # The values are text that the templates don't hold.
        for platform in PLATFORMS:
            with self.subTest(platform=platform.name):
                template = q.read(platform.template)
                values = (("arn:aws-cn:", "arn:${Partition}:"), ("cn-north-1", "${Region}"),
                          (ACCOUNT, "${AccountId}"), ("bucket-of-the-test", "${PostInstallBucket}"),
                          (platform.cluster, "${%s}" % platform.placeholder))
                for value, _ in values:
                    self.assertNotIn(value, template)
                result = self.render(*(platform.options + (platform.cluster, "cn-north-1", ACCOUNT,
                                                             "bucket-of-the-test")))
                self.assertEqual(result.returncode, 0, result.stderr)
                text = result.stdout
                for value, placeholder in values:
                    text = text.replace(value, placeholder)
                self.assertEqual(json.loads(text), json.loads(template))

    def test_without_the_account_argument_sts_is_asked(self):
        with open(os.path.join(self.dir, "account"), "w") as f:
            f.write(ACCOUNT + "\n")
        for platform in PLATFORMS:
            with self.subTest(platform=platform.name):
                if os.path.exists(os.path.join(self.dir, "aws.log")):
                    os.remove(os.path.join(self.dir, "aws.log"))
                policy = self.policy(*(platform.options + (platform.cluster, "us-east-1")))
                self.assertEqual(self.aws_calls(), ["sts get-caller-identity --query Account --output text"])
                self.assertIn(self.parameter(platform, "*"), list(strings(policy)))

    def test_a_cluster_and_a_region_are_required(self):
        for platform in PLATFORMS:
            for args in ((), (platform.cluster,)):
                with self.subTest(platform=platform.name, args=args):
                    result = self.render(*(platform.options + args))
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("[--platform parallelcluster|pcs] <cluster> <region> [account] [s3-bucket]",
                                  result.stderr)
                    self.assertEqual(result.stdout, "")
        self.assertEqual(self.aws_calls(), [])

    def test_the_default_platform_is_parallelcluster(self):
        default = self.render("mycluster", "us-east-1", ACCOUNT)
        self.assertEqual(default.returncode, 0, default.stderr)
        for options in (("--platform", "parallelcluster"), ("--platform=parallelcluster",)):
            with self.subTest(options=options):
                named = self.render(*(options + ("mycluster", "us-east-1", ACCOUNT)))
                self.assertEqual((named.returncode, named.stdout, named.stderr), (0, default.stdout, ""))
        # Both forms of the option select the login node's policy.
        pcs = self.render("--platform", "pcs", LOGIN.cluster, "us-east-1", ACCOUNT)
        same = self.render("--platform=pcs", LOGIN.cluster, "us-east-1", ACCOUNT)
        self.assertEqual((same.returncode, same.stdout, same.stderr), (0, pcs.stdout, ""))
        self.assertNotEqual(pcs.stdout, default.stdout)

    def test_platform_pcs_refuses_a_name(self):
        # AWS PCS puts the cluster's ID, not its name, in the cluster's ARN,
        # and the installer puts it in the parameters' names. A policy
        # rendered for the name would allow nothing that the node asks for.
        for name in ("mycluster", "my_cluster", "PCS_ABC123", "pcs_", "pcs_abc-1", "pcs_abc123/*", "pcs_abc123 "):
            for options in (("--platform", "pcs"), ("--platform=pcs",)):
                with self.subTest(name=name, options=options):
                    result = self.render(*(options + (name, "us-east-1", ACCOUNT)))
                    self.assertEqual((result.returncode, result.stdout), (1, ""))
                    self.assertTrue(result.stderr.startswith(NOT_AN_ID % name), result.stderr)
                    self.assertIn("aws pcs list-clusters --region us-east-1", result.stderr)
        # Refused before any AWS call, also without the account argument.
        result = self.render("--platform", "pcs", "mycluster", "us-east-1")
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertEqual(self.aws_calls(), [])

    def test_another_platform_is_refused(self):
        cluster = ("mycluster", "us-east-1", ACCOUNT)
        refused = "--platform must be parallelcluster or pcs, not '%s'\n"
        for args, message in ((("--platform", "res") + cluster, refused % "res"),
                              (("--platform=res",) + cluster, refused % "res"),
                              (("--platform", "PCS") + cluster, refused % "PCS"),
                              (("--platform=",) + cluster, refused % ""),
                              # The option without its value.
                              (("--platform",) + cluster, refused % "mycluster"),
                              (("--platform",), "")):
            with self.subTest(args=args):
                result = self.render(*args)
                self.assertEqual((result.returncode, result.stdout), (1, ""))
                self.assertTrue(result.stderr.startswith(message), result.stderr)
                self.assertIn("[--platform parallelcluster|pcs] <cluster> <region> [account] [s3-bucket]",
                              result.stderr)
        self.assertEqual(self.aws_calls(), [])


class GrafanaParametersTest(RenderCase):
    """What the node's role may do with the cluster's two Grafana
    parameters, admin-password and cognito."""

    def allowed(self, policy, action, resource, overwrite=None):
        """IAM's decision for a PutParameter or another action: a matching
        Allow and no matching Deny. overwrite is the request's ssm:Overwrite
        (None: the request doesn't say)."""
        def applies(statement):
            condition = statement.get("Condition")
            if condition is None:
                return True
            # The one condition that the SSM statements use. A request
            # without the key doesn't meet it.
            self.assertEqual(condition, {"StringEquals": {"ssm:Overwrite": "true"}})
            return overwrite is True

        def match(statement):
            return (any(policies.matches(a.lower(), action.lower()) for a in actions(statement))
                    and any(policies.matches(r, resource) for r in resources(statement)) and applies(statement))

        statements = [s for s in policy["Statement"] if s["Sid"].startswith("SSM")]
        return (any(s["Effect"] == "Allow" and match(s) for s in statements)
                and not any(s["Effect"] == "Deny" and match(s) for s in statements))

    def test_the_three_statements(self):
        for platform in PLATFORMS:
            with self.subTest(platform=platform.name):
                by_sid = dict((s["Sid"], s) for s in self.rendered(platform)["Statement"])
                every, password = self.parameter(platform, "*"), self.parameter(platform, "admin-password")
                self.assertEqual(by_sid["SSMReadTheGrafanaParametersOfThisCluster"], {
                    "Sid": "SSMReadTheGrafanaParametersOfThisCluster", "Effect": "Allow",
                    "Action": ["ssm:GetParameter"], "Resource": every})
                self.assertEqual(by_sid["SSMCreateTheGrafanaAdminPasswordOnce"], {
                    "Sid": "SSMCreateTheGrafanaAdminPasswordOnce", "Effect": "Allow",
                    "Action": ["ssm:PutParameter", "ssm:AddTagsToResource"], "Resource": password})
                self.assertEqual(by_sid["SSMNeverOverwriteTheGrafanaParameters"], {
                    "Sid": "SSMNeverOverwriteTheGrafanaParameters", "Effect": "Deny",
                    "Action": ["ssm:PutParameter"], "Resource": every,
                    "Condition": {"StringEquals": {"ssm:Overwrite": "true"}}})

    def test_the_role_reads_both_and_creates_only_the_password(self):
        for platform in PLATFORMS:
            policy = self.rendered(platform)
            password, cognito = self.parameter(platform, "admin-password"), self.parameter(platform, "cognito")
            for action, resource, overwrite, expected in (
                    ("ssm:GetParameter", password, None, True),
                    ("ssm:GetParameter", cognito, None, True),
                    # The first install: put-parameter --no-overwrite, with tags.
                    ("ssm:PutParameter", password, False, True),
                    ("ssm:PutParameter", password, None, True),
                    ("ssm:AddTagsToResource", password, None, True),
                    # Never a new value for a parameter that exists.
                    ("ssm:PutParameter", password, True, False),
                    ("ssm:PutParameter", cognito, True, False),
                    # The Cognito settings are the administrator's to write.
                    ("ssm:PutParameter", cognito, False, False),
                    ("ssm:PutParameter", cognito, None, False),
                    ("ssm:AddTagsToResource", cognito, None, False),
                    # Deleting the password would let the next install create
                    # a new one.
                    ("ssm:DeleteParameter", password, None, False),
                    ("ssm:DeleteParameters", password, None, False),
                    ("ssm:DeleteParameter", cognito, None, False),
                    ("ssm:RemoveTagsFromResource", password, None, False),
                    ("ssm:LabelParameterVersion", password, None, False)):
                with self.subTest(platform=platform.name, action=action, resource=resource, overwrite=overwrite):
                    self.assertEqual(self.allowed(policy, action, resource, overwrite), expected)

    def test_no_other_parameter_and_no_other_cluster(self):
        others = {"parallelcluster": "/parallelcluster/mycluster-2/grafana/admin-password",
                  "pcs": "/pcs/pcs_abc123def45/grafana/admin-password"}
        for platform in PLATFORMS:
            policy = self.rendered(platform)
            for path in (others[platform.name], "/parallelcluster/other/grafana/admin-password",
                         "/pcs/pcs_other/grafana/cognito", "/my/app/setting",
                         platform.parameters.replace("/grafana/", "/other"),
                         platform.parameters.replace("/grafana/", "/grafana")):
                for action in ("ssm:GetParameter", "ssm:PutParameter", "ssm:AddTagsToResource"):
                    with self.subTest(platform=platform.name, path=path, action=action):
                        self.assertFalse(self.allowed(policy, action,
                                                      policies.parameter_arn("aws", "us-east-1", path), False))

    def test_the_installers_parameters_are_the_ones_that_the_policies_name(self):
        # install.sh names the two parameters; the policies must allow their
        # reads, and the creation of the password, for the same paths.
        paths = policies.installer_parameters()
        self.assertEqual(len(paths), 4)
        for platform in PLATFORMS:
            cluster = dict(policies.CLUSTERS)[platform.name]
            policy = self.policy(*(platform.options + (cluster, "us-east-1", ACCOUNT)))
            mine = [path for path in paths if path.startswith("/%s/%s/" % (platform.name, cluster))]
            self.assertEqual(len(mine), 2)
            for path in mine:
                arn = policies.parameter_arn("aws", "us-east-1", path)
                with self.subTest(platform=platform.name, path=path):
                    self.assertTrue(self.allowed(policy, "ssm:GetParameter", arn))
                    self.assertEqual(self.allowed(policy, "ssm:PutParameter", arn, False),
                                     path.endswith("/admin-password"))

    def test_no_kms_statement_and_no_wildcard_action(self):
        # The parameters are SecureStrings under the account's default key
        # for Parameter Store, whose key policy lets every principal of the
        # account use it through Parameter Store. Up to v3.4.4 the head
        # node's policy allowed kms:Decrypt through Parameter Store on every
        # key of the account.
        for platform in PLATFORMS:
            template = json.loads(q.read(platform.template))
            for statement in template["Statement"]:
                for action in actions(statement):
                    with self.subTest(platform=platform.name, sid=statement["Sid"], action=action):
                        self.assertRegex(action, r"^[a-z0-9]+:[A-Za-z]+$")
                        self.assertFalse(action.lower().startswith("kms:"))
            self.assertNotIn("kms", q.read(platform.template).lower())
            # One Deny, and it is the overwrite.
            self.assertEqual([s["Sid"] for s in template["Statement"] if s["Effect"] != "Allow"],
                             ["SSMNeverOverwriteTheGrafanaParameters"])

    def test_the_ec2_reads_are_those_of_the_discovery_and_the_cost_collector(self):
        # ec2:DescribeAvailabilityZones: Prometheus's EC2 service discovery,
        # once per discovery when Prometheus starts, and not again at a
        # refresh or a reload. AWS refused it up to v3.6.1, and each
        # discovery then asked again at every refresh. That was counted. A
        # ParallelCluster head node has three discoveries: 3 times a minute
        # on v3.6 and v3.6.1, 18 on v3.5. An AWS PCS login node has two:
        # 2 times a minute on v3.6.1.
        for platform in PLATFORMS:
            with self.subTest(platform=platform.name):
                template = json.loads(q.read(platform.template))
                ec2 = [s for s in template["Statement"] if s["Sid"] == "EC2DescribeForPrometheusSdAndCostMetrics"]
                self.assertEqual(len(ec2), 1)
                self.assertEqual(actions(ec2[0]), ["ec2:DescribeAvailabilityZones", "ec2:DescribeInstances",
                                                   "ec2:DescribeSpotPriceHistory", "ec2:DescribeVolumes"])
                self.assertEqual(resources(ec2[0]), ["*"])
                self.assertEqual(ec2[0]["Condition"], {"StringEquals": {"aws:RequestedRegion": "${Region}"}})
                self.assertEqual([a for s in template["Statement"] for a in actions(s) if a.startswith("ec2:")],
                                 actions(ec2[0]))

    def test_the_head_node_answers_grafanas_question_on_cross_account_observability(self):
        # oam:ListSinks, and no other action of that service: only a
        # monitoring account has a sink. Grafana's Logs queries ask it, so
        # the HeadNode's policy, whose Cluster Logs dashboard runs them, has
        # it, in the cluster's Region; the login node runs no Logs query.
        head = json.loads(q.read(HEAD.template))
        oam = [s for s in head["Statement"] if any(a.startswith("oam:") for a in actions(s))]
        self.assertEqual([s["Sid"] for s in oam], ["OamListSinksForClusterLogs"])
        self.assertEqual(oam[0]["Effect"], "Allow")
        self.assertEqual(actions(oam[0]), ["oam:ListSinks"])
        self.assertEqual(resources(oam[0]), ["*"])
        self.assertEqual(oam[0]["Condition"], {"StringEquals": {"aws:RequestedRegion": "${Region}"}})
        login = json.loads(q.read(LOGIN.template))
        self.assertEqual([a for s in login["Statement"] for a in actions(s) if a.startswith(("oam:", "logs:"))], [])
        # The policy renders as the others do.
        rendered = self.rendered(HEAD, "eu-central-1")
        self.assertEqual([s["Condition"] for s in rendered["Statement"] if s["Sid"] == "OamListSinksForClusterLogs"],
                         [{"StringEquals": {"aws:RequestedRegion": "eu-central-1"}}])

    def test_the_guide_names_the_ec2_and_oam_actions(self):
        # In the table of the HeadNode's statements, with what calls each,
        # and in the list of what the policy doesn't grant.
        guide = q.read(IAM_README)
        grants = guide.split("\n## What the policy grants\n", 1)[1].split("\n## ", 1)[0]
        not_granted = " ".join(guide.split("\n## What the policy does NOT grant\n", 1)[1].split("\n## ", 1)[0].split())
        head = json.loads(q.read(HEAD.template))
        named = [a for s in head["Statement"] for a in actions(s) if a.startswith(("ec2:", "oam:"))]
        self.assertEqual(len(named), 5)
        for action in named:
            with self.subTest(action=action):
                self.assertIn("`%s`" % action, grants)
        self.assertIn("- EC2 actions besides DescribeAvailabilityZones, DescribeInstances, DescribeVolumes and "
                      "DescribeSpotPriceHistory", not_granted)
        self.assertIn("- Any action of CloudWatch cross-account observability (`oam:`) besides `oam:ListSinks`",
                      not_granted)
        # The login node's row says since when its policy allows the read of
        # the zones, by the release's place after v3.6.1: every later
        # release ships the guide, where "this release" would be another one.
        self.assertIn("which the login node's policy allows from the release after v3.6.1 on", guide)
        self.assertNotIn("this release", guide)

    def test_the_statements_that_both_policies_have_are_the_same(self):
        head = dict((s["Sid"], s) for s in json.loads(q.read(HEAD.template))["Statement"])
        login = json.loads(q.read(LOGIN.template).replace("parameter/pcs/${ClusterId}/",
                                                           "parameter/parallelcluster/${ClusterName}/"))
        shared = [s for s in login["Statement"] if s["Sid"] in head]
        self.assertEqual([s["Sid"] for s in shared], [
            "EC2DescribeForPrometheusSdAndCostMetrics", "PricingReadForCostMetrics", S3_SID,
            "SSMReadTheGrafanaParametersOfThisCluster", "SSMCreateTheGrafanaAdminPasswordOnce",
            "SSMNeverOverwriteTheGrafanaParameters", "CloudWatchMetricsReadForStorageDashboard"])
        for statement in shared:
            with self.subTest(sid=statement["Sid"]):
                self.assertEqual(statement, head[statement["Sid"]])


class ClusterScopeTest(RenderCase):
    """The log groups, on ParallelCluster, and the AWS PCS actions are those
    of the one cluster."""

    def test_the_log_groups_are_the_clusters_own(self):
        policy = self.rendered(HEAD)
        logs = [s for s in policy["Statement"] if s["Sid"] == "CloudWatchLogsReadForClusterLogs"][0]
        arn = "arn:aws:logs:us-east-1:%s:log-group:" % ACCOUNT
        # ParallelCluster names a cluster's log group <cluster>-<12 digits>,
        # the time of its creation.
        self.assertEqual(logs["Resource"], [arn + "/aws/parallelcluster/mycluster-????????????",
                                            arn + "/aws/parallelcluster/mycluster-????????????:*"])
        self.assertEqual(logs["Action"], ["logs:StartQuery", "logs:GetLogGroupFields", "logs:FilterLogEvents",
                                          "logs:GetLogEvents"])

        def matched(name):
            return any(policies.matches(pattern, arn + name) for pattern in logs["Resource"])
        for name in ("/aws/parallelcluster/mycluster-202612181234", "/aws/parallelcluster/mycluster-202612181234:*",
                     "/aws/parallelcluster/mycluster-202612181234:log-stream:"
                     "ip-10-0-0-10.i-0123456789abcdef0.slurmctld"):
            with self.subTest(name=name):
                self.assertTrue(matched(name))
        # Up to v3.4.4 the resource was <cluster>*, which also matched the
        # log groups of every cluster whose name starts with this one's.
        for name in ("/aws/parallelcluster/mycluster-2-202612181234", "/aws/parallelcluster/mycluster-2-202612181234:*",
                     "/aws/parallelcluster/mycluster2-202612181234", "/aws/parallelcluster/myclusters-202612181234",
                     "/aws/parallelcluster/mycluster", "/aws/parallelcluster/mycluster-",
                     "/aws/parallelcluster/mycluster-20261218123", "/aws/parallelcluster/other-202612181234",
                     "/aws/other/mycluster-????????????"):
            with self.subTest(name=name):
                self.assertFalse(matched(name))
        # The log statements that can't name a log group are limited to the
        # Region, and the login node's policy has no log statement: the
        # Cluster Logs dashboard is ParallelCluster's.
        listing = [s for s in policy["Statement"] if s["Sid"] == "CloudWatchLogsQueryAndListForClusterLogs"][0]
        self.assertEqual((listing["Resource"], listing["Condition"]),
                         ("*", {"StringEquals": {"aws:RequestedRegion": "us-east-1"}}))
        self.assertNotIn("logs:", q.read(LOGIN.template))

    def test_the_pcs_actions_name_only_the_cluster_and_its_node_groups(self):
        policy = self.rendered(LOGIN)
        cluster = "arn:aws:pcs:us-east-1:%s:cluster/pcs_abc123def4" % ACCOUNT
        # AWS PCS checks pcs:ListComputeNodeGroups against the cluster's
        # node groups, cluster/<id>/computenodegroup/*, while its reference
        # names the cluster for the action. With the cluster alone the call
        # is denied, as a login node showed whose role had only this policy:
        # the statement names both.
        node_groups = cluster + "/computenodegroup/*"
        pcs = [s for s in policy["Statement"] if any(a.startswith("pcs:") for a in actions(s))]
        self.assertEqual([(s["Sid"], s["Effect"], s["Action"], s["Resource"]) for s in pcs], [
            ("PcsReadThisCluster", "Allow", ["pcs:GetCluster"], cluster),
            ("PcsListNodeGroupsOfThisCluster", "Allow", ["pcs:ListComputeNodeGroups"], [cluster, node_groups]),
            ("PcsRegisterLoginNodeOfThisCluster", "Allow", ["pcs:RegisterComputeNodeGroupInstance"], cluster)])
        mine = (cluster, node_groups, cluster + "/computenodegroup/pcs_ng0login01")
        others = [arn.replace("pcs_abc123def4", other) for arn in mine
                  for other in ("pcs_abc123def45", "pcs_other", "*")]
        for statement in pcs:
            self.assertNotIn("Condition", statement)
            for arn in others:
                with self.subTest(sid=statement["Sid"], other=arn):
                    self.assertFalse(any(policies.matches(r, arn) for r in resources(statement)))
        # The list call is the only one that reaches the node groups, and no
        # statement reaches the cluster's queues.
        listing = resources(pcs[1])
        for arn in mine:
            with self.subTest(allowed=arn):
                self.assertTrue(any(policies.matches(r, arn) for r in listing))
        for statement in (pcs[0], pcs[2]):
            self.assertFalse(any(policies.matches(r, mine[2]) for r in resources(statement)))
        for statement in pcs:
            self.assertFalse(any(policies.matches(r, cluster + "/queue/pcs_q0000cpu1") for r in resources(statement)))
        self.assertNotIn("pcs:", q.read(HEAD.template))

    def test_the_login_node_gets_the_agents_actions_and_the_head_node_does_not(self):
        # For Session Manager and Run Command, the login node's role needs
        # no AmazonSSMManagedInstanceCore, which allows reading every
        # parameter of the account: every account on a login node can use
        # the node's role. The head node's role keeps the managed policy
        # (the README): there, Imds.Secured limits who can use the role.
        login = json.loads(q.read(LOGIN.template))["Statement"][-1]
        self.assertEqual(login, {"Sid": "SsmAgentSessionManagerAndRunCommand", "Effect": "Allow",
                                 "Action": policies.AGENT_ACTIONS, "Resource": "*"})
        self.assertEqual(login, policies.load(policies.COMPUTE_POLICY)["Statement"][0])
        head = q.read(HEAD.template)
        for action in policies.AGENT_ACTIONS:
            self.assertNotIn(action, head)
        # Neither allows a read of several parameters or of a path.
        for platform in PLATFORMS:
            for action in ("ssm:GetParameters", "ssm:GetParametersByPath", "ssm:GetParameterHistory",
                           "ssm:DescribeParameters"):
                self.assertNotIn('"%s"' % action, q.read(platform.template))

    def test_the_guide_names_what_else_the_managed_policy_allows(self):
        # AmazonSSMManagedInstanceCore allows more than the agent's actions
        # for Session Manager and Run Command: the two parameter reads,
        # which the guide keeps off a login node's role, and twelve actions
        # that other Systems Manager features need, such as State Manager,
        # Patch Manager and Inventory. The guide names the twelve for a
        # login node that uses such a feature.
        reads = ["ssm:GetParameter", "ssm:GetParameters"]
        others = [a for a in policies.MANAGED_ACTIONS if a not in policies.AGENT_ACTIONS + reads]
        self.assertEqual((len(policies.MANAGED_ACTIONS), len(policies.AGENT_ACTIONS), len(others)), (25, 11, 12))
        section = q.read(IAM_README).split("\n## AWS PCS login nodes\n", 1)[1].split("\n## ", 1)[0]
        paragraphs = [p for p in section.split("\n\n") if p.startswith("**Other Systems Manager features")]
        self.assertEqual(len(paragraphs), 1)
        self.assertEqual(sorted(re.findall(r"`(ssm:\w+)`", paragraphs[0])), sorted(others + reads))
        self.assertIn("the eleven actions of", paragraphs[0])
        self.assertIn("allows twelve more", paragraphs[0])


if __name__ == "__main__":
    unittest.main()
