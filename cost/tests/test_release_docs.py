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
  - Every row of the README's Components table names the version that
    compose/*.yml or installer/common.sh pins.
  - The release notes of the release that made these changes print the
    same commands, and what they say the commands print follows from the
    configuration.
"""
import glob
import os
import re
import unittest

from . import test_queries as q
from .test_manual_reload import docs_in_scope, fenced_blocks, read
from .test_nginx import images
from .test_units import shell_function

README = os.path.join(q.REPO, "README.md")
CHANGELOG = os.path.join(q.REPO, "CHANGELOG.md")
IAM_README = os.path.join(q.REPO, "iam", "README.md")
INSTALL_SH = os.path.join(q.REPO, "installer", "install.sh")
POST_INSTALL = os.path.join(q.REPO, "post-install.sh")
PASSWORD_REFRESH = os.path.join(q.REPO, "custom-metrics", "refresh-grafana-password.sh")
EXAMPLE_CONFIG = os.path.join(q.REPO, "parallelcluster-setup", "pcluster.yaml")
COMMON_SH = os.path.join(q.REPO, "installer", "common.sh")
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
# The commands of the release notes, in the order of the section.
UPGRADE = """tmp="$(mktemp)" &&
    curl -fsSL https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/%(version)s/post-install.sh -o "${tmp}" &&
    sudo bash "${tmp}" %(version)s"""
VERIFY = r"""sudo docker exec nginx nginx -v
curl -s http://127.0.0.1:9090/api/v1/status/config | grep -o '__tmp_drop' | wc -l
curl -s http://127.0.0.1:9090/api/v1/targets | grep -oE '"scrapeUrl":"http://(localhost|127\.0\.0\.1):[0-9]+' | sort | uniq -c
sudo stat -c '%a' /opt/aws-parallelcluster-monitoring/nginx/ssl/nginx.key"""
NGINX_FIX = """sudo docker compose -f /opt/aws-parallelcluster-monitoring/compose/head.yml -p monitoring-head pull nginx
sudo docker compose -f /opt/aws-parallelcluster-monitoring/compose/head.yml -p monitoring-head up -d nginx"""
QUEUE_UPDATE = """pcluster update-cluster --region <region> --cluster-name <cluster-name> --cluster-configuration <file>"""
PCS_ATTACH = """aws iam attach-role-policy --role-name <compute-node-group-role> \\
    --policy-arn arn:aws:iam::<account-id>:policy/pcluster-monitoring-compute-nodes
aws iam detach-role-policy --role-name <compute-node-group-role> \\
    --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"""
QUEUE_CHECK_PC = """for role in $(aws iam list-roles --path-prefix /parallelcluster/<cluster-name>/ --query 'Roles[].Arn' --output text); do
    echo "${role}"
    aws iam simulate-principal-policy --policy-source-arn "${role}" \\
        --action-names ssm:GetParameter ssm:GetParameters \\
        --resource-arns \\
            arn:aws:ssm:<region>:<account-id>:parameter/parallelcluster/<cluster-name>/grafana/admin-password \\
            arn:aws:ssm:<region>:<account-id>:parameter/parallelcluster/<cluster-name>/grafana/cognito \\
        --query 'EvaluationResults[].ResourceSpecificResults[].EvalResourceDecision' --output text
done"""
QUEUE_CHECK_PCS = """aws iam simulate-principal-policy --policy-source-arn <compute-node-group-role-arn> \\
    --action-names ssm:GetParameter ssm:GetParameters \\
    --resource-arns \\
        arn:aws:ssm:<region>:<account-id>:parameter/pcs/<cluster-id>/grafana/admin-password \\
        arn:aws:ssm:<region>:<account-id>:parameter/pcs/<cluster-id>/grafana/cognito \\
    --query 'EvaluationResults[].ResourceSpecificResults[].EvalResourceDecision' --output text"""
ROTATE = """aws ssm put-parameter --region <region> --type SecureString --overwrite \\
    --name /<platform>/<cluster>/grafana/admin-password \\
    --value "$(openssl rand -hex 16)" --query Version --output text"""
APPLY_PASSWORD = """sudo systemctl start grafana-password-refresh.service
sudo journalctl -u grafana-password-refresh.service -n 3 --no-pager"""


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


def release_section():
    """(version, text) of the CHANGELOG section of the release after v3.4.3,
    which made these changes: the section right above v3.4.3's."""
    lines = read(CHANGELOG).split("\n")
    end = [i for i, line in enumerate(lines) if re.match(r"## v3\.4\.3 ", line)][0]
    start = max(i for i, line in enumerate(lines[:end]) if line.startswith("## "))
    return re.match(r"## (\S+) ", lines[start]).group(1), "\n".join(lines[start:end])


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


def pinned_tags():
    """{image name: tag} for the images of compose/*.yml, each of which
    names a tag and a digest. An image that several files pin has the same
    tag in each."""
    tags = {}
    for path in sorted(glob.glob(os.path.join(q.REPO, "compose", "*.yml"))):
        for image in images(read(path)):
            m = re.fullmatch(r"(.+):([^:@]+)@sha256:[0-9a-f]{64}", image)
            if m is None:
                raise AssertionError("%s: %s names no tag and digest" % (os.path.basename(path), image))
            if tags.setdefault(m.group(1), m.group(2)) != m.group(2):
                raise AssertionError("%s is pinned at %s and at %s" % (m.group(1), tags[m.group(1)], m.group(2)))
    return tags


def pinned_in_common_sh(name):
    m = re.search(r'^readonly %s="([^"]*)"$' % name, read(COMMON_SH), re.M)
    if m is None:
        raise AssertionError("installer/common.sh has no readonly %s" % name)
    return m.group(1)


def components_table():
    """The rows of the README's Components table, as (component, version)."""
    section = read(README).split("\n## Components\n", 1)[1].split("\n## ", 1)[0]
    rows = [tuple(cell.strip() for cell in line.strip("|").split("|"))
            for line in section.split("\n") if line.startswith("|")]
    if rows[:2] != [("Component", "Version"), ("-----------", "---------")]:
        raise AssertionError("unexpected head of the Components table: %r" % rows[:2])
    return rows[2:]


class ComponentsTest(unittest.TestCase):
    """Nothing else ties the table to the pins: up to v3.4.4 only the NGINX
    row was checked."""

    def test_every_row_names_the_pinned_version(self):
        tags = pinned_tags()
        nginx = tags["nginx"]
        self.assertTrue(nginx.endswith("-alpine"), nginx)
        # dcgm-exporter's tag is <DCGM version>-<exporter version>.
        dcgm, _, exporter = tags["nvcr.io/nvidia/k8s/dcgm-exporter"].partition("-")
        digest = "%s (pinned by digest)"
        self.assertEqual(components_table(), [
            ("Grafana", digest % tags["grafana/grafana"]),
            ("Prometheus", digest % tags["prom/prometheus"]),
            ("Pushgateway", digest % tags["prom/pushgateway"]),
            ("Node Exporter", digest % tags["quay.io/prometheus/node-exporter"]),
            ("NGINX", "%s (`%s`, pinned by digest)" % (nginx[:-len("-alpine")], nginx)),
            ("NVIDIA DCGM Exporter", "%s (`%s-%s`, pinned by digest, DCGM %s)" % (exporter, dcgm, exporter, dcgm)),
            ("prometheus-slurm-exporter", "%s (ParallelCluster without native Slurm metrics, SHA-256 verified)"
             % pinned_in_common_sh("SLURM_EXPORTER_VERSION")),
            ("Docker Compose", "%s (Amazon Linux 2/2023 binary, SHA-256 verified; Ubuntu and RHEL use the "
                               "docker-ce repo's plugin)" % pinned_in_common_sh("COMPOSE_PLUGIN_VERSION")[1:]),
            ("CloudWatch Exporter", digest % tags["prom/cloudwatch-exporter"]),
        ])
        # Every image that the compose files pin has a row.
        self.assertEqual(len(tags), 7)

    def test_the_versions_are_versions(self):
        for name, tag in sorted(pinned_tags().items()):
            with self.subTest(image=name):
                self.assertRegex(tag, r"^v?\d+\.\d+\.\d+(-alpine|-\d+\.\d+\.\d+)?$")
        self.assertRegex(pinned_in_common_sh("COMPOSE_PLUGIN_VERSION"), r"^v\d+\.\d+\.\d+$")
        self.assertRegex(pinned_in_common_sh("SLURM_EXPORTER_VERSION"), r"^\d+\.\d+\.\d+$")


class ReleaseNotesTest(unittest.TestCase):
    """The commands of the release notes that made these changes."""

    def setUp(self):
        self.version, self.text = release_section()
        self.prose = " ".join(self.text.split())

    def test_the_commands_are_the_documented_blocks(self):
        # Every fenced block of the section, in order. The upgrade command
        # names the release in the URL and in the argument, and the three
        # blocks that the README also prints are the same there.
        self.assertEqual(fenced_blocks(self.text), [
            UPGRADE % {"version": self.version}, VERIFY, NGINX_FIX, QUEUE_POLICY, QUEUE_UPDATE, PCS_ATTACH,
            QUEUE_CHECK_PC, QUEUE_CHECK_PCS, ROTATE, APPLY_PASSWORD, RES_CHECK, RES_OFF])

    def test_the_second_verify_command_counts_five_rules_per_discovery_job(self):
        self.assertIn("grep -o '__tmp_drop' | wc -l", VERIFY)
        self.assertIn("The second prints `5`, or `10` with Amazon RES discovery on", self.prose)
        for name, job in (("prometheus.yml", "ec2_instances"), ("prometheus-pcs.yml", "ec2_instances"),
                          ("prometheus-res.yml", "res_instances")):
            text = read(os.path.join(q.PROMETHEUS, name))
            with self.subTest(config=name):
                self.assertEqual(q.jobs(text)[job].count("__tmp_drop"), 5)
                self.assertEqual(q.without_comments(text).count("__tmp_drop"), 5)

    def test_the_third_verify_command_lists_the_same_node_targets(self):
        # The ports that the section names, against the static targets.
        # v3.4.4 always ran the Pushgateway. Since the release after it, the
        # Pushgateway is off by default, and port 9091 is a target only
        # where the installer adds the job of scrape-pushgateway.yml: the
        # section's list holds with the Pushgateway on.
        self.assertIn("9090, 9091 and 9106 everywhere, 6820 (5 targets) or 9092 on ParallelCluster, and 9100 on "
                      "AWS PCS", self.prose)
        ports = {}
        for name in ("prometheus.yml", "prometheus-pcs.yml", "scrape-slurm-native.yml", "scrape-slurm-exporter.yml",
                     q.PUSHGATEWAY_FRAGMENT):
            ports[name] = sorted(re.findall(r"- targets: \['127\.0\.0\.1:(\d+)'\]",
                                            read(os.path.join(q.PROMETHEUS, name))))
        self.assertEqual(ports, {"prometheus.yml": ["9090", "9092", "9106"],
                                 "prometheus-pcs.yml": ["9090", "9100", "9106"],
                                 "scrape-slurm-native.yml": ["6820"] * 5,
                                 "scrape-slurm-exporter.yml": ["9092"],
                                 q.PUSHGATEWAY_FRAGMENT: ["9091"]})

    def test_the_manual_nginx_fix_uses_the_installers_compose_project(self):
        self.assertIn('MONITORING_DIR_NAME="aws-parallelcluster-monitoring"', read(POST_INSTALL))
        self.assertIn('MONITORING_HOME="/opt/${MONITORING_DIR_NAME}"', read(POST_INSTALL))
        self.assertIn('docker compose -f "${MONITORING_HOME}/compose/head.yml" -p monitoring-head up -d nginx',
                      read(INSTALL_SH))
        for line in NGINX_FIX.split("\n"):
            self.assertTrue(line.startswith("sudo docker compose -f /opt/aws-parallelcluster-monitoring/compose/"
                                            "head.yml -p monitoring-head "), line)
        self.assertEqual([line.split()[-2:] for line in NGINX_FIX.split("\n")],
                         [["pull", "nginx"], ["-d", "nginx"]])

    def test_the_password_rotation_names_the_installers_parameter_and_unit(self):
        self.assertIn('GRAFANA_SSM_PARAM="/${PLATFORM}/${PLATFORM_CLUSTER_NAME}/grafana/admin-password"',
                      read(INSTALL_SH))
        self.assertIn("--name /<platform>/<cluster>/grafana/admin-password", ROTATE)
        self.assertTrue(os.path.isfile(os.path.join(q.REPO, "systemd", "grafana-password-refresh.service")))
        self.assertIn('echo "Admin password updated in Grafana DB"', read(PASSWORD_REFRESH))
        self.assertIn("The journal shows `Admin password updated in Grafana DB`", self.prose)

    def test_the_role_checks_name_the_installers_parameters(self):
        for platform, cluster, block in (("parallelcluster", "<cluster-name>", QUEUE_CHECK_PC),
                                         ("pcs", "<cluster-id>", QUEUE_CHECK_PCS)):
            for parameter in ("admin-password", "cognito"):
                with self.subTest(platform=platform, parameter=parameter):
                    self.assertIn("arn:aws:ssm:<region>:<account-id>:parameter/%s/%s/grafana/%s"
                                  % (platform, cluster, parameter), block)


if __name__ == "__main__":
    unittest.main()
