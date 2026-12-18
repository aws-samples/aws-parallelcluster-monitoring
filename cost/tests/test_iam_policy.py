"""The least-privilege IAM policy that the docs tell users to render
(iam/render-policy.sh on iam/monitoring-head-node-policy.json).

The script fills the template's placeholders for one cluster and takes the
partition from the Region. These tests run it with bash for a Region of each
partition and check what comes out: JSON, with no placeholder left, whose
ARNs all name the Region's partition, the Region and the account, and with
the S3 statement only when a bucket is given. A stub aws stands in for STS.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from . import test_queries as q

SCRIPT = os.path.join(q.REPO, "iam", "render-policy.sh")
TEMPLATE = os.path.join(q.REPO, "iam", "monitoring-head-node-policy.json")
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


class RenderPolicyTest(unittest.TestCase):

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

    def aws_calls(self):
        path = os.path.join(self.dir, "aws.log")
        return q.read(path).split("\n")[:-1] if os.path.exists(path) else []

    def test_every_arn_names_the_partition_the_region_and_the_account(self):
        for region, partition in PARTITIONS:
            with self.subTest(region=region):
                policy = self.policy("c1", region, ACCOUNT, "my-bucket")
                arns = [s for s in strings(policy) if s.startswith("arn:")]
                self.assertGreaterEqual(len(arns), 4)
                for arn in arns:
                    fields = arn.split(":", 5)
                    self.assertEqual(len(fields), 6, arn)
                    self.assertEqual(fields[1], partition, arn)
                    self.assertIn(fields[3], ("", region), arn)
                    self.assertIn(fields[4], ("", ACCOUNT), arn)
        # The account was given: STS is not asked.
        self.assertEqual(self.aws_calls(), [])

    def test_the_cluster_name_scopes_the_grafana_parameters(self):
        policy = self.policy("hpc-prod", "us-east-1", ACCOUNT)
        self.assertIn("arn:aws:ssm:us-east-1:%s:parameter/parallelcluster/hpc-prod/grafana/*" % ACCOUNT,
                      list(strings(policy)))
        self.assertNotIn("ClusterName", json.dumps(policy))

    def test_the_s3_statement_is_there_only_with_a_bucket(self):
        template = json.loads(q.read(TEMPLATE))
        sids = [statement["Sid"] for statement in template["Statement"]]
        self.assertIn(S3_SID, sids)
        without = self.policy("c1", "us-east-1", ACCOUNT)
        self.assertEqual([statement["Sid"] for statement in without["Statement"]],
                         [sid for sid in sids if sid != S3_SID])
        self.assertNotIn("PLACEHOLDER", json.dumps(without))
        for region, partition in (("us-east-1", "aws"), ("cn-north-1", "aws-cn")):
            with self.subTest(region=region):
                with_bucket = self.policy("c1", region, ACCOUNT, "my-bucket")
                self.assertEqual([statement["Sid"] for statement in with_bucket["Statement"]], sids)
                s3 = [s for s in with_bucket["Statement"] if s["Sid"] == S3_SID][0]
                self.assertEqual(s3["Resource"], ["arn:%s:s3:::my-bucket" % partition,
                                                  "arn:%s:s3:::my-bucket/*" % partition])

    def test_only_the_placeholders_change(self):
        # Rendering with the placeholders' own names gives the template back.
        template = json.loads(q.read(TEMPLATE))
        result = self.render("${ClusterName}", "us-east-1", "${AccountId}", "${PostInstallBucket}")
        self.assertEqual(result.returncode, 0, result.stderr)
        text = result.stdout.replace("us-east-1", "${Region}").replace("arn:aws:", "arn:${Partition}:")
        self.assertEqual(json.loads(text), template)

    def test_without_the_account_argument_sts_is_asked(self):
        with open(os.path.join(self.dir, "account"), "w") as f:
            f.write(ACCOUNT + "\n")
        policy = self.policy("c1", "us-east-1")
        self.assertEqual(self.aws_calls(), ["sts get-caller-identity --query Account --output text"])
        self.assertIn("arn:aws:ssm:us-east-1:%s:parameter/parallelcluster/c1/grafana/*" % ACCOUNT,
                      list(strings(policy)))

    def test_a_cluster_and_a_region_are_required(self):
        for args in ((), ("c1",)):
            with self.subTest(args=args):
                result = self.render(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("<cluster> <region> [account] [s3-bucket]", result.stderr)
                self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
