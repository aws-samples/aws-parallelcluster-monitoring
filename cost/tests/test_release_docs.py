"""What the docs tell users to run and to configure, against the code.

  - No example gives a ParallelCluster queue AmazonSSMManagedInstanceCore:
    every job on a compute node can use the queue's role, and that policy
    lets it read the Grafana admin password and the Cognito settings
    (iam/README.md, "Compute nodes").
  - The command that creates the compute nodes' policy is the same block
    wherever the docs print it.
  - The commands that check Amazon RES discovery and turn it off are the
    same blocks wherever the docs print them, and they name the file and
    the marker lines that the installer uses.
  - The README's NGINX row names the version that compose/head.yml pins.
"""
import os
import re
import unittest

from . import test_queries as q
from .test_manual_reload import docs_in_scope, fenced_blocks, read
from .test_units import shell_function

README = os.path.join(q.REPO, "README.md")
IAM_README = os.path.join(q.REPO, "iam", "README.md")
EXAMPLE_CONFIG = os.path.join(q.REPO, "parallelcluster-setup", "pcluster.yaml")
COMMON_SH = os.path.join(q.REPO, "installer", "common.sh")
HEAD_YML = os.path.join(q.REPO, "compose", "head.yml")
COMPUTE_POLICY_FILE = os.path.join(q.REPO, "iam", "monitoring-compute-node-policy.json")
MANAGED_POLICY = "AmazonSSMManagedInstanceCore"
COMPUTE_POLICY_ARN = "arn:aws:iam::<account-id>:policy/pcluster-monitoring-compute-nodes"

# Once per account, at the top of a checkout.
QUEUE_POLICY = """aws iam create-policy --policy-name pcluster-monitoring-compute-nodes \\
    --policy-document file://iam/monitoring-compute-node-policy.json"""
# Prints 1 and RES_ENVIRONMENT_NAME=<name> when RES discovery is on.
RES_CHECK = """grep -c "job_name: 'res_instances'" /opt/aws-parallelcluster-monitoring/prometheus/prometheus.yml
cat /etc/aws-parallelcluster-monitoring/res.env"""
RES_OFF = """sudo rm -f /etc/aws-parallelcluster-monitoring/res.env
sudo sed -i '/^# BEGIN res_instances/,/^# END res_instances/d' /opt/aws-parallelcluster-monitoring/prometheus/prometheus.yml
sudo bash /opt/aws-parallelcluster-monitoring/installer/install.sh"""


def queue_lines(text):
    """The lines of a cluster configuration at SlurmQueues and below it,
    without comments."""
    found = []
    indent = None
    for line in text.split("\n"):
        stripped = line.strip()
        if indent is None:
            m = re.match(r"^(\s*)SlurmQueues:\s*$", line)
            if m:
                indent = len(m.group(1))
            continue
        if stripped and len(line) - len(line.lstrip()) <= indent:
            indent = None
            continue
        if stripped and not stripped.startswith("#"):
            found.append(stripped)
    return found


def blocks_with(marker):
    """(doc, block) for every fenced block of the docs that holds marker."""
    return [(name, block) for name, text in docs_in_scope() for block in fenced_blocks(text) if marker in block]


class QueuePolicyTest(unittest.TestCase):

    def test_the_scan_reads_the_queues(self):
        text = ("HeadNode:\n  Iam:\n    AdditionalIamPolicies:\n      - Policy: head\n"
                "Scheduling:\n  Scheduler: slurm\n  SlurmQueues:\n    - Name: q\n      # a comment\n"
                "      Iam:\n        AdditionalIamPolicies:\n          - Policy: queue\n"
                "Region: us-east-1\n")
        self.assertEqual(queue_lines(text), ["- Name: q", "Iam:", "AdditionalIamPolicies:", "- Policy: queue"])

    def test_no_example_gives_a_queue_the_managed_policy(self):
        examples = [(name, block) for name, text in docs_in_scope() for block in fenced_blocks(text)
                    if "SlurmQueues:" in block]
        examples.append(("parallelcluster-setup/pcluster.yaml", read(EXAMPLE_CONFIG)))
        # The quickstart, the example configuration, the custom AMI guide
        # and the IAM guide show a queue.
        self.assertEqual(sorted({name for name, _ in examples}),
                         ["README.md", "docs/custom-ami.md", "iam/README.md", "parallelcluster-setup/pcluster.yaml"])
        with_policy = 0
        for name, text in examples:
            lines = queue_lines(text)
            with self.subTest(doc=name):
                self.assertNotEqual(lines, [])
                self.assertEqual([line for line in lines if MANAGED_POLICY in line], [])
            with_policy += any(line == "- Policy: " + COMPUTE_POLICY_ARN for line in lines)
        # Four of them give the queue the compute nodes' policy.
        self.assertEqual(with_policy, 4)

    def test_the_head_node_keeps_the_managed_policy(self):
        # Only the queues changed: the examples' head nodes still get it.
        for path in (README, EXAMPLE_CONFIG):
            with self.subTest(doc=os.path.relpath(path, q.REPO)):
                self.assertIn("- Policy: arn:aws:iam::aws:policy/" + MANAGED_POLICY, read(path))

    def test_the_command_that_creates_the_policy(self):
        blocks = [(name, block) for name, block in blocks_with("iam create-policy") if "compute" in block]
        for name, block in blocks:
            with self.subTest(doc=name):
                self.assertEqual(block, QUEUE_POLICY)
        names = [name for name, _ in blocks]
        self.assertEqual((names.count("README.md"), names.count("iam/README.md")), (1, 1))
        # The file and the name that the examples' ARN ends with.
        self.assertTrue(os.path.isfile(COMPUTE_POLICY_FILE))
        self.assertIn("file://" + os.path.relpath(COMPUTE_POLICY_FILE, q.REPO), QUEUE_POLICY)
        self.assertTrue(COMPUTE_POLICY_ARN.endswith("/" + QUEUE_POLICY.split()[4]))


class ResDiscoveryDocsTest(unittest.TestCase):

    def test_the_check_and_the_way_to_turn_it_off(self):
        for marker, expected in (("res.env", (RES_CHECK, RES_OFF)), ("res_instances", (RES_CHECK, RES_OFF))):
            for name, block in blocks_with(marker):
                with self.subTest(doc=name, marker=marker):
                    self.assertIn(block, expected)
        blocks = fenced_blocks(read(README))
        self.assertEqual((blocks.count(RES_CHECK), blocks.count(RES_OFF)), (1, 1))

    def test_they_name_what_the_installer_uses(self):
        common = read(COMMON_SH)
        etc_dir = re.search(r"^MONITORING_ETC_DIR=(\S+)$", common, re.M).group(1)
        self.assertIn('local env_file="${MONITORING_ETC_DIR}/res.env"', shell_function(common, "res_environment_name"))
        for block in (RES_CHECK, RES_OFF):
            self.assertIn(" %s/res.env" % etc_dir, block)
        # The marker lines that add_res_scrape_job deletes the job between.
        expression = "'/^# BEGIN res_instances/,/^# END res_instances/d'"
        self.assertIn("sed -i %s " % expression, shell_function(common, "add_res_scrape_job"))
        self.assertIn("sed -i %s " % expression, RES_OFF)
        fragment = read(os.path.join(q.PROMETHEUS, "prometheus-res.yml")).split("\n")
        self.assertTrue(fragment[0].startswith("# BEGIN res_instances"))
        self.assertEqual(fragment[-2:], ["# END res_instances", ""])
        self.assertIn("  - job_name: 'res_instances'", fragment)


class ComponentsTest(unittest.TestCase):

    def test_the_nginx_row_names_the_pinned_version(self):
        image = re.search(r"^    image: nginx:(\d+\.\d+\.\d+)-alpine@sha256:[0-9a-f]{64}$", read(HEAD_YML), re.M)
        self.assertIsNotNone(image)
        rows = [line for line in read(README).split("\n") if line.startswith("| NGINX |")]
        self.assertEqual(rows, ["| NGINX | %s (`%s-alpine`, pinned by digest) |" % (image.group(1), image.group(1))])


if __name__ == "__main__":
    unittest.main()
