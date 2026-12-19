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
  - The release notes of the release that made these changes print the
    same commands, and what they say the commands print follows from the
    configuration.
  - Every option that post-install.sh lists has a row in the README's
    table, and every README section that a message of the installer names
    exists.
  - The README's paragraph on several AWS PCS login nodes names the two
    roles that post-install.sh accepts, and docs/slurm-metrics.md gives the
    two time limits of the Slurm snapshot as the code has them.
  - The README's proxy section names the file and the Docker drop-in that
    the installer writes.
  - The commands that check and change the memory limit, the proxy, the
    metadata rule, the GPU exporter and the versions are the same blocks
    wherever the docs print them, and the release notes that print the
    verify commands name their own release in the upgrade command.
  - The downloads that the README and the release notes say are tried
    again are the files that the installer fetches with download.
  - The README says what each component of a kept failure stands for: an
    exporter also for an image that couldn't be pulled, and dcgm-exporter
    also for its settings.
  - The release notes count the processes of the EFA collector of earlier
    releases as its script and its test do, and their upgrade note on
    Docker's key names the Enterprise Linux release whose installs went on
    without it.
  - The README lists the sources of the proxy in the order in which
    post-install.sh takes them, and says that any failed pull gives the
    Docker daemon the proxy.
  - The README and the upgrade note quote what the installer prints when
    Prometheus's memory limit stops it during an install, and say what to
    do.
  - The README says when to run the check of the metadata rule again.
  - Every fix of the release notes names its affected releases, the fix and
    a check, and the checks quote what the installer logs.
  - The times after which a node that can't reach GitHub fails follow from
    post-install.sh, for a pinned version and for latest.
  - The upgrade note on the check of the containers says what an upgrade
    that fails there has replaced, by the order of installer/install.sh.
"""
import glob
import os
import re
import unittest
from urllib.parse import urlsplit

from . import test_queries as q
from .test_efa_metrics import COUNTERS as EFA_COUNTERS
from .test_manual_reload import OPEN_FENCE, docs_in_scope, fenced_blocks, read
from .test_units import shell_function

README = os.path.join(q.REPO, "README.md")
CHANGELOG = os.path.join(q.REPO, "CHANGELOG.md")
IAM_README = os.path.join(q.REPO, "iam", "README.md")
INSTALL_SH = os.path.join(q.REPO, "installer", "install.sh")
POST_INSTALL = os.path.join(q.REPO, "post-install.sh")
PASSWORD_REFRESH = os.path.join(q.REPO, "custom-metrics", "refresh-grafana-password.sh")
EXAMPLE_CONFIG = os.path.join(q.REPO, "parallelcluster-setup", "pcluster.yaml")
COMMON_SH = os.path.join(q.REPO, "installer", "common.sh")
HEAD_YML = os.path.join(q.REPO, "compose", "head.yml")
COMPUTE_POLICY_FILE = os.path.join(q.REPO, "iam", "monitoring-compute-node-policy.json")
SLURM_METRICS_DOC = os.path.join(q.REPO, "docs", "slurm-metrics.md")
SNAPSHOT = os.path.join(q.REPO, "cost", "slurm_snapshot.py")
SNAPSHOT_UNIT = os.path.join(q.REPO, "systemd", "slurm-snapshot.service")
AMI_COMPONENT = os.path.join(q.REPO, "parallelcluster-setup", "build-custom-ami-component.sh")
OS_SCRIPTS = os.path.join(q.REPO, "installer", "os")
COMPOSE_DIR = os.path.join(q.REPO, "compose")
COGNITO_REFRESH = os.path.join(q.REPO, "custom-metrics", "refresh-grafana-cognito.sh")
IAM_DIR = os.path.join(q.REPO, "iam")
EFA_SCRIPT = os.path.join(q.REPO, "custom-metrics", "efa-metrics.sh")
EFA_TIMER = os.path.join(q.REPO, "systemd", "efa-metrics.timer")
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
# The commands of the sections on the memory limit, the proxy, the metadata
# rule of AWS PCS login nodes, the GPU exporter and the installed versions.
MEMORY_SET = "sudo PROMETHEUS_MEMORY_LIMIT=6GB bash /opt/aws-parallelcluster-monitoring/installer/install.sh"
MEMORY_CHECK = "sudo docker inspect -f '{{.State.OOMKilled}} {{.RestartCount}}' prometheus"
PROXY_CHECK = """cat /etc/aws-parallelcluster-monitoring/proxy.env
sudo docker info --format '{{.HTTPSProxy}}'
curl -s http://127.0.0.1:9090/api/v1/targets | grep -o '"health":"[a-z]*"' | sort | uniq -c"""
PROXY_SET = "sudo HTTPS_PROXY=http://<proxy>:<port> bash /opt/aws-parallelcluster-monitoring/installer/install.sh"
PROXY_OFF = """sudo rm -f /etc/aws-parallelcluster-monitoring/proxy.env
sudo bash /opt/aws-parallelcluster-monitoring/installer/install.sh"""
IMDS_CHECK = r"""curl -s -o /dev/null -w '%{http_code}\n' --max-time 5 -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' http://169.254.169.254/latest/api/token
sudo curl -s -o /dev/null -w '%{http_code}\n' --max-time 5 -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' http://169.254.169.254/latest/api/token"""
IMDS_OFF = "sudo systemctl disable --now aws-parallelcluster-monitoring-imds.service"
GPU_CHECK = """sudo docker inspect -f '{{.Config.Image}}' nvidia-dcgm
curl -s http://127.0.0.1:9400/metrics | grep -c '^DCGM_FI_PROF_'"""
VERSIONS = ("curl -s 'http://127.0.0.1:9090/api/v1/query?query="
            "count%20by%20(version,instance_name)(aws_parallelcluster_monitoring_info)'")
# The verify commands of the release notes that brought these sections.
VERIFY_INSTALLER = """sudo docker inspect -f '{{.HostConfig.Memory}}' prometheus
curl -s http://127.0.0.1:9090/metrics | grep '^go_gc_gomemlimit_bytes'
curl -s http://127.0.0.1:9090/api/v1/status/config | grep -o 'refresh_interval: [0-9a-z]*' | sort | uniq -c
grep -v '^#' /var/lib/prometheus/node-exporter/monitoring_version.prom"""
# A block of the docs that holds one of these words is one of these blocks.
NAMED_BLOCKS = (
    ("PROMETHEUS_MEMORY_LIMIT=", (MEMORY_SET,)),
    (".State.OOMKilled", (MEMORY_CHECK,)),
    ("proxy.env", (PROXY_CHECK, PROXY_OFF)),
    ("sudo HTTPS_PROXY=", (PROXY_SET,)),
    ("169.254.169.254/latest/api/token", (IMDS_CHECK,)),
    ("aws-parallelcluster-monitoring-imds.service", (IMDS_OFF,)),
    ("DCGM_FI_PROF_", (GPU_CHECK,)),
    ("aws_parallelcluster_monitoring_info", (VERSIONS,)),
    ("monitoring_version.prom", (VERIFY_INSTALLER,)),
)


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


def installer_release():
    """(version, text) of the CHANGELOG section of the release that brought
    the memory limit, the proxy and the installed version: the one section
    that prints their verify commands."""
    lines = read(CHANGELOG).split("\n")
    starts = [i for i, line in enumerate(lines) if line.startswith("## ")] + [len(lines)]
    found = []
    for start, end in zip(starts, starts[1:]):
        text = "\n".join(lines[start:end])
        if VERIFY_INSTALLER in fenced_blocks(text):
            found.append((re.match(r"## (\S+)", lines[start]).group(1), text))
    if len(found) != 1:
        raise AssertionError("%d sections of CHANGELOG.md print the verify commands" % len(found))
    return found[0]


def release_notes():
    """The text of that section."""
    return installer_release()[1]


def blocks_with(marker):
    """(doc, block) for every fenced block of the docs that holds marker."""
    return [(name, block) for name, text in docs_in_scope() for block in fenced_blocks(text) if marker in block]


def headings(text):
    """(line number, level, title) of every heading of a Markdown text. A
    line that starts with # inside a fenced block is a comment of the
    block's code, not a heading."""
    found = []
    fence = None
    for i, line in enumerate(text.split("\n")):
        m = OPEN_FENCE.match(line)
        if m and fence is None:
            fence = m.group(2)[0]
        elif m and m.group(2)[0] == fence:
            fence = None
        elif fence is None:
            h = re.match(r"(#{1,6}) +(.*?) *$", line)
            if h:
                found.append((i, len(h.group(1)), h.group(2)))
    return found


def section(text, title):
    """The section of a Markdown text with that title: from its heading to
    the next heading of the same level or of a higher one."""
    found = headings(text)
    starts = [n for n, (_, _, name) in enumerate(found) if name == title]
    if len(starts) != 1:
        raise AssertionError("%d sections named %r" % (len(starts), title))
    line, level, _ = found[starts[0]]
    ends = [i for i, other, _ in found[starts[0] + 1:] if other <= level]
    lines = text.split("\n")
    return "\n".join(lines[line:ends[0] if ends else len(lines)])


def list_item(text, lead):
    """The item of a Markdown list that starts with '- **<lead>**', up to
    the next item of that list."""
    lines = text.split("\n")
    starts = [i for i, line in enumerate(lines) if line.startswith("- **%s**" % lead)]
    if len(starts) != 1:
        raise AssertionError("%d list items start with %r" % (len(starts), lead))
    end = starts[0] + 1
    while end < len(lines) and (lines[end].startswith(" ") or not lines[end]):
        end += 1
    return "\n".join(lines[starts[0]:end])


def paragraph(text, start):
    """The paragraph of a Markdown text that starts with these words, on
    one line."""
    found = [part for part in text.split("\n\n") if part.startswith(start)]
    if len(found) != 1:
        raise AssertionError("%d paragraphs start with %r" % (len(found), start))
    return " ".join(found[0].split())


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
        self.assertIn("9090, 9091 and 9106 everywhere, 6820 (5 targets) or 9092 on ParallelCluster, and 9100 on "
                      "AWS PCS", self.prose)
        ports = {}
        for name in ("prometheus.yml", "prometheus-pcs.yml", "scrape-slurm-native.yml", "scrape-slurm-exporter.yml"):
            ports[name] = sorted(re.findall(r"- targets: \['127\.0\.0\.1:(\d+)'\]",
                                            read(os.path.join(q.PROMETHEUS, name))))
        self.assertEqual(ports, {"prometheus.yml": ["9090", "9091", "9092", "9106"],
                                 "prometheus-pcs.yml": ["9090", "9091", "9100", "9106"],
                                 "scrape-slurm-native.yml": ["6820"] * 5,
                                 "scrape-slurm-exporter.yml": ["9092"]})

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


class InstallerOptionsDocsTest(unittest.TestCase):

    def test_every_option_has_a_row_in_the_readme(self):
        # The options as post-install.sh lists them for an unknown one.
        messages = re.findall(r"Options: (--role login\|compute, [^\"]*)\"", read(POST_INSTALL))
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[0], messages[1])
        options = messages[0].split(", ")
        self.assertEqual(options[:4], ["--role login|compute", "--compute-failure=continue",
                                       "--prometheus-retention-size=SIZE", "--offline"])
        self.assertEqual(len(options), 9)
        # The first cell of each row of the table, in the order of the message.
        rows = [line for line in section(read(README), "Installer options").split("\n")
                if re.match(r"\| `--", line)]
        cells = [re.match(r"\| `([^`]+)` \|", row).group(1).replace("\\|", "|") for row in rows]
        self.assertEqual(cells, options)
        for row in rows:
            # Option, nodes, effect and default: none is empty.
            columns = [cell.strip() for cell in re.split(r"(?<!\\)\|", row)[1:-1]]
            with self.subTest(row=columns[0]):
                self.assertEqual(len(columns), 4)
                self.assertNotIn("", columns)

    def test_the_messages_name_sections_of_the_readme(self):
        # "see 'Network requirements' in README.md", in a message of the
        # installer: the README has a section with that title.
        titles = [title for _, _, title in headings(read(README))]
        named = set()
        for path in (POST_INSTALL, INSTALL_SH, COMMON_SH):
            named.update(re.findall(r"see '([^']+)' in README\.md", read(path)))
        self.assertEqual(sorted(named), ["Network requirements", "Prometheus memory use"])
        for title in sorted(named):
            with self.subTest(section=title):
                self.assertEqual(titles.count(title), 1)


class LimitsOfScaleDocsTest(unittest.TestCase):

    def test_several_login_nodes_names_both_roles(self):
        # The two roles that post-install.sh takes.
        self.assertIn("        login|compute) export MONITORING_ROLE=\"${role}\" ;;", read(POST_INSTALL))
        item = " ".join(list_item(read(README), "Several login nodes.").split())
        for role in ("login", "compute"):
            with self.subTest(role=role):
                self.assertIn("`--role %s`" % role, item)
        # One node runs the stack, in a node group of its own.
        self.assertIn("one login node", item)
        self.assertIn("node group", item)

    def test_the_snapshot_time_limits_are_the_codes(self):
        call = re.search(r"^CALL_TIMEOUT = (\d+)\.0$", read(SNAPSHOT), re.M)
        unit = re.search(r"^TimeoutStartSec=(\d+)$", read(SNAPSHOT_UNIT), re.M)
        self.assertIsNotNone(call)
        self.assertIsNotNone(unit)
        text = " ".join(section(read(SLURM_METRICS_DOC), "Clusters with many jobs").split())
        self.assertIn("`MaxJobCount`", text)
        self.assertIn("more than %s s" % call.group(1), text)
        self.assertIn("after %s s" % unit.group(1), text)


class ProxyDocsTest(unittest.TestCase):

    def test_the_proxy_section_names_the_saved_file_and_the_drop_in(self):
        common = read(COMMON_SH)
        etc_dir = re.search(r"^MONITORING_ETC_DIR=(\S+)$", common, re.M).group(1)
        self.assertIn('local file="${MONITORING_ETC_DIR}/proxy.env"', shell_function(common, "_monitoring_proxy"))
        fallback = shell_function(common, "docker_proxy_fallback")
        directory = re.search(r"^    local dir=(/etc/systemd/system/docker\.service\.d)$", fallback, re.M)
        name = re.search(r'^    local dropin="\$\{dir\}/([a-z.-]+\.conf)"', fallback, re.M)
        self.assertIsNotNone(directory)
        self.assertIsNotNone(name)
        text = section(read(README), "Clusters behind a proxy")
        self.assertIn("`%s/proxy.env`" % etc_dir, text)
        self.assertIn("`%s/%s`" % (directory.group(1), name.group(1)), text)
        # The check reads the file, and the way back deletes it.
        self.assertTrue(PROXY_CHECK.startswith("cat %s/proxy.env\n" % etc_dir))
        self.assertTrue(PROXY_OFF.startswith("sudo rm -f %s/proxy.env\n" % etc_dir))
        # The option that sets it, and the hosts that a proxy must allow.
        self.assertIn("`--proxy=URL`", text)
        self.assertIn("(#network-requirements)", text)

    def test_the_sources_are_listed_in_the_order_of_the_code(self):
        # --proxy=URL sets the proxy variables, over those that the
        # environment has, and the saved file is read only when no variable
        # names a proxy by then: the option, the environment, the file.
        # test_post_install.py runs it, in ProxyOptionTest and SavedProxyTest.
        post_install = read(POST_INSTALL)
        option = post_install.index('    export HTTPS_PROXY="${proxy_arg}" https_proxy="${proxy_arg}" '
                                    'HTTP_PROXY="${proxy_arg}" http_proxy="${proxy_arg}"\n')
        saved = post_install.index('    if [[ -z "${HTTPS_PROXY:-}${https_proxy:-}" ]]; then\n'
                                   '        load_saved_proxy ')
        self.assertLess(option, saved)
        lines = section(read(README), "Clusters behind a proxy").split("\n")
        start = lines.index("**Where the proxy comes from.** The first of these that names one:")
        items = [line for line in lines[start:] if re.match(r"\d\. ", line)][:3]
        expected = ("1. `--proxy=URL` among the arguments of `post-install.sh`",
                    "2. `HTTPS_PROXY`, or `https_proxy`, in the installer's environment.",
                    "3. The address that an earlier run saved in")
        self.assertEqual(len(items), 3)
        for item, first_words in zip(items, expected):
            with self.subTest(source=first_words):
                self.assertTrue(item.startswith(first_words), item)
        # The option's row of "Installer options" says the same: its
        # default is the environment, and else the saved proxy.
        row = [line for line in section(read(README), "Installer options").split("\n")
               if line.startswith("| `--proxy=URL` |")][0]
        self.assertTrue(row.endswith("| `HTTPS_PROXY` in the installer's environment, which ParallelCluster sets "
                                     "from the cluster's `Proxy` setting; else the proxy that an earlier run "
                                     "saved; else none |"), row)

    def test_any_failed_pull_gives_the_docker_daemon_the_proxy(self):
        # pull_missing_images asks for the fallback after a pull that
        # failed, whatever Docker's error says, and the fallback acts when
        # a proxy is known and the daemon has none.
        pull = shell_function(read(COMMON_SH), "pull_missing_images")
        self.assertIn("            read -r error <<<\"${error//$'\\n'/ }\" || true\n"
                      "            if docker_proxy_fallback; then\n", pull)
        self.assertEqual(pull.count("docker_proxy_fallback"), 1)
        rows = [line for line in section(read(README), "Clusters behind a proxy").split("\n")
                if line.startswith("| The Docker daemon |")]
        self.assertEqual(len(rows), 1)
        self.assertIn("| Only after an image pull that failed without it, whatever the reason, and only when Docker "
                      "has no proxy of its own.", rows[0])
        self.assertIn("A node that also has a direct route pulls directly until a pull fails: from then on its "
                      "Docker daemon pulls through the proxy", rows[0])
        self.assertNotIn("keeps pulling directly", rows[0])

    def test_grafana_as_a_whole_gets_the_proxy(self):
        # compose/head.yml gives the grafana service the saved file as an
        # environment file. So the proxy is in the environment of the whole
        # Grafana process: of its CloudWatch data source, of its sign-in
        # with Cognito SSO, and of its own requests to grafana.com.
        head = read(HEAD_YML)
        service = head[head.index("\n  grafana:\n"):head.index("\n  prometheus-node-exporter:\n")]
        self.assertIn("\n      - '/etc/aws-parallelcluster-monitoring/proxy.env'\n", service)
        comment = " ".join(line.strip().lstrip("# ") for line in service.split("\n") if line.strip().startswith("#"))
        self.assertIn("It is in the environment of the whole Grafana process, so everything that Grafana sends out "
                      "takes it", comment)
        rows = [line for line in section(read(README), "Clusters behind a proxy").split("\n")
                if line.startswith("| Grafana |")]
        self.assertEqual(len(rows), 1)
        for words in ("For everything that it sends out", "its CloudWatch data source (Cluster Logs)",
                      "the sign-in's requests to the user pool's domain", "`grafana.com`",
                      "Its queries to Prometheus stay direct"):
            with self.subTest(words=words):
                self.assertIn(words, rows[0])
        self.assertEqual([line for line in section(read(README), "Clusters behind a proxy").split("\n")
                          if line.startswith("| cloudwatch-exporter") and "Grafana" in line], [])
        # With Cognito SSO, Grafana exchanges the sign-in's code and reads
        # the user's profile at the user pool's domain.
        cognito = read(COGNITO_REFRESH)
        for setting in ('"GF_AUTH_GENERIC_OAUTH_TOKEN_URL=https://${auth_host}/oauth2/token"',
                        '"GF_AUTH_GENERIC_OAUTH_API_URL=https://${auth_host}/oauth2/userInfo"'):
            with self.subTest(setting=setting):
                self.assertIn(setting, cognito)

    def test_the_network_requirements_name_what_grafana_asks(self):
        text = section(read(README), "Network requirements")
        rows = [line for line in text.split("\n") if line.startswith("| Sign-in with [Cognito SSO]")]
        self.assertEqual(len(rows), 1)
        self.assertIn("`<prefix>.auth.<region>.amazoncognito.com`", rows[0])
        self.assertIn("Head and login nodes with Cognito SSO", rows[0])
        guide = " ".join(section(read(os.path.join(q.REPO, "cognito", "README.md")), "Prerequisites").split())
        self.assertIn("- HTTPS access from the head or login node to that domain: Grafana exchanges the code of every "
                      "sign-in there. On a cluster behind a proxy, the proxy must allow the domain: see "
                      "[Network requirements](../README.md#network-requirements).", guide)
        # Two hosts that Grafana asks and that the stack doesn't need: the
        # sentence after the table names them, so that a host in a proxy's
        # log is either in the table or here.
        words = paragraph(text, "Grafana also asks two hosts")
        self.assertIn("an allow list can leave them out", words)
        self.assertIn("`grafana.com`", words)
        self.assertIn("`oam.<region>.amazonaws.com`", words)
        # The node's role, as the docs give it, has no action of that
        # service: the data source's question gets no yes on any node.
        policies = [name for name in sorted(os.listdir(IAM_DIR)) if name.endswith(".json")]
        self.assertGreater(len(policies), 0)
        for name in policies:
            with self.subTest(policy=name):
                self.assertNotIn('"oam:', read(os.path.join(IAM_DIR, name)))

    def test_the_upgrade_note_on_a_proxy_in_the_environment_names_grafana(self):
        lines = release_notes().split("\n")
        start = [i for i, line in enumerate(lines)
                 if line.startswith("- **A node whose install environment names a proxy now saves it and uses")]
        self.assertEqual(len(start), 1)
        end = start[0] + 1
        while end < len(lines) and (lines[end].startswith(" ") or not lines[end]):
            end += 1
        note = " ".join(" ".join(lines[start[0]:end]).split())
        self.assertIn("Grafana takes the proxy for everything that it sends out", note)
        self.assertIn("with Cognito SSO, the user pool's domain", note)


class CommandBlocksTest(unittest.TestCase):
    """The commands of the sections on the memory limit, the proxy, the
    metadata rule, the GPU exporter and the versions."""

    def test_the_readme_prints_each_block_once(self):
        blocks = fenced_blocks(read(README))
        for block in (MEMORY_SET, MEMORY_CHECK, PROXY_CHECK, PROXY_SET, PROXY_OFF, IMDS_CHECK, IMDS_OFF, GPU_CHECK,
                      VERSIONS):
            with self.subTest(block=block.split("\n")[0]):
                self.assertEqual(blocks.count(block), 1)

    def test_a_block_with_one_of_their_words_is_one_of_them(self):
        for marker, expected in NAMED_BLOCKS:
            for name, block in blocks_with(marker):
                with self.subTest(doc=name, marker=marker):
                    self.assertIn(block, expected)

    def test_the_blocks_name_what_the_installer_writes(self):
        common = read(COMMON_SH)
        self.assertIn('local env_file="${MONITORING_ETC_DIR}/prometheus-memory.env"',
                      shell_function(common, "prometheus_memory_limit"))
        self.assertIn('[[ -n "${PROMETHEUS_MEMORY_LIMIT:-}" ]]', shell_function(common, "prometheus_memory_limit"))
        self.assertIn("readonly VERSION_TEXTFILE=/var/lib/prometheus/node-exporter/monitoring_version.prom", common)
        self.assertIn(" /var/lib/prometheus/node-exporter/monitoring_version.prom", VERIFY_INSTALLER)
        self.assertIn("systemctl enable --now aws-parallelcluster-monitoring-imds.service", read(INSTALL_SH))
        self.assertTrue(os.path.isfile(os.path.join(q.REPO, "systemd", "aws-parallelcluster-monitoring-imds.service")))
        self.assertIn("container_name: nvidia-dcgm", read(os.path.join(q.REPO, "compose", "compute.gpu.yml")))

    def test_the_release_notes_upgrade_to_their_own_release(self):
        version, text = installer_release()
        blocks = fenced_blocks(text)
        # The upgrade command names the release in the URL and in the
        # argument, and comes before the verify commands.
        self.assertEqual(blocks[:2], [UPGRADE % {"version": version}, VERIFY_INSTALLER])
        # Every other command of the section is a block of the README.
        readme = fenced_blocks(read(README))
        for block in blocks[2:]:
            with self.subTest(block=block.split("\n")[0]):
                self.assertIn(block, readme)

    def test_the_third_verify_command_counts_two_discoveries(self):
        prose = " ".join(release_notes().split())
        self.assertIn("`2 refresh_interval: 1m`, or `4` with Amazon RES discovery on", prose)
        for name in ("prometheus.yml", "prometheus-pcs.yml", "prometheus-res.yml"):
            with self.subTest(config=name):
                config = q.without_comments(read(os.path.join(q.PROMETHEUS, name)))
                self.assertEqual(config.count("refresh_interval: 60s"), 2)
                self.assertEqual(config.count("refresh_interval:"), 2)


class RetriedDownloadsDocsTest(unittest.TestCase):
    """The downloads that the docs say are tried again, against the calls of
    download."""

    # A word of a call's two arguments, and what the docs call the file.
    CALLS = (("${TARBALL}", "the monitoring tree"),
             ("${COMPOSE_PLUGIN_PATH}", "the Docker Compose plugin"),
             ("${tmpdir}/${asset}", "the Slurm exporter"),
             ("https://download.docker.com/linux/", "the key of Docker's package repository"),
             ("${nvidia}/", "the key and the repository definitions of the NVIDIA Container Toolkit"))
    CALL_RE = re.compile(r'(?:^|[ !;(])download ("[^"]*"|https\S+) ("[^"]*"|\S+)')

    def calls(self):
        """(file, address, destination) of every call of download in the
        scripts that install."""
        paths = [POST_INSTALL, COMMON_SH, INSTALL_SH, AMI_COMPONENT]
        paths += sorted(glob.glob(os.path.join(OS_SCRIPTS, "*.sh")))
        found = []
        for path in paths:
            for line in read(path).split("\n"):
                m = self.CALL_RE.search(line)
                if m and not line.lstrip().startswith("#"):
                    found.append((os.path.relpath(path, q.REPO), m.group(1).strip('"'), m.group(2).strip('"')))
        return found

    def test_the_docs_list_what_download_fetches(self):
        subjects = []
        for name, address, destination in self.calls():
            matches = [subject for word, subject in self.CALLS if word in address + " " + destination]
            with self.subTest(file=name, address=address):
                self.assertEqual(len(matches), 1)
                # Of Docker's repository the installer downloads the key. Its
                # definition is not a download of the installer's: the
                # Ubuntu script writes it, and dnf fetches it.
                if urlsplit(address).hostname == "download.docker.com":
                    self.assertTrue(address.endswith("/gpg"))
            subjects += matches
        # Twelve calls, and each of the five kinds of file is among them.
        self.assertEqual(len(subjects), 12)
        self.assertEqual(set(subjects), {subject for _, subject in self.CALLS})
        definition = "https://download.docker.com/linux/centos/docker-ce.repo"
        for name in ("rhel9.sh", "rhel10.sh"):
            with self.subTest(script=name):
                self.assertIn("\ndnf config-manager --add-repo %s\n" % definition,
                              read(os.path.join(OS_SCRIPTS, name)))
        # The README and the release notes list these five, and no other.
        listed = "%s, %s, %s, %s, and %s" % tuple(subject for _, subject in self.CALLS)
        item = list_item(section(read(README), "Failed installs on compute nodes"), "Downloads:")
        self.assertIn("**Downloads:** %s. Four attempts" % listed, " ".join(item.split()))
        notes = " ".join(read(CHANGELOG).split())
        self.assertEqual(notes.count("300 s per attempt: %s. The installer tries again" % listed), 1)


class FailedComponentsDocsTest(unittest.TestCase):
    """README.md, "Failed installs on compute nodes": what the component of
    a kept failure stands for."""

    def setUp(self):
        self.text = paragraph(section(read(README), "Failed installs on compute nodes"),
                              "The component is the part of the install that failed")
        self.common = read(COMMON_SH)

    def test_every_component_is_named(self):
        # Before the installer runs, post-install.sh names the failure.
        early = set(re.findall(r"(?<![A-Z_])COMPONENT=([a-z-]+)", read(POST_INSTALL)))
        self.assertEqual(early, {"download", "baked-tree"})
        # Then the installer does, step by step.
        steps = set(re.findall(r"^ *installing_component ([a-z-]+)$", self.common + read(INSTALL_SH), re.M))
        self.assertEqual(steps, {"installer", "container-runtime", "efa-collector", "nvidia-container-toolkit",
                                 "dcgm-exporter", "exporters"})
        # And compose_up_compute names the exporters whose containers don't
        # run: node-exporter, and dcgm-exporter for nvidia-dcgm.
        containers = set()
        for name in ("compute.yml", "compute.gpu.yml"):
            containers.update(re.findall(r"^ *container_name: *(\S+)$", read(os.path.join(COMPOSE_DIR, name)), re.M))
        self.assertEqual(containers, {"node-exporter", "nvidia-dcgm"})
        self.assertIn('nvidia-dcgm) down="${down} dcgm-exporter" ;;', shell_function(self.common, "compose_up_compute"))
        for name in sorted(early | steps | {"node-exporter"}):
            with self.subTest(component=name):
                self.assertIn("`%s`" % name, self.text)

    def test_an_exporter_also_stands_for_an_image_that_could_not_be_pulled(self):
        # Compose is not run then, and the exporters whose containers don't
        # run are the components, as when Compose fails.
        self.assertIn('    elif pull_missing_images -f "$1" -p monitoring-compute; then\n',
                      shell_function(self.common, "compose_up_compute"))
        self.assertIn("`node-exporter` or `dcgm-exporter` (an exporter whose container doesn't run, because its "
                      "image couldn't be pulled or Compose couldn't start it;", self.text)

    def test_dcgm_exporter_also_stands_for_its_settings(self):
        # installer/install.sh names dcgm-exporter before it reads, saves
        # and applies the exporter's image and its profiling switch.
        self.assertRegex(read(INSTALL_SH), r"\n +installing_component dcgm-exporter\n +dcgm_exporter_settings\n")
        self.assertIn("`dcgm-exporter` also when its settings couldn't be applied)", self.text)


class DockerKeyNoteTest(unittest.TestCase):

    def test_the_upgrade_note_names_the_release_whose_installs_went_on(self):
        # Both Enterprise Linux scripts stop when Docker's key can't be
        # downloaded. Only the script of Enterprise Linux 9 ever went on
        # without checking signatures, as it still does when rpm can't
        # import the key that it has: the change of behavior is that
        # release's, and the note says so.
        scripts = dict((name, read(os.path.join(OS_SCRIPTS, name))) for name in ("rhel9.sh", "rhel10.sh"))
        for name in sorted(scripts):
            with self.subTest(script=name):
                self.assertIn('    die "Could not download Docker\'s GPG key from ', scripts[name])
        self.assertEqual([name for name in sorted(scripts) if "gpgcheck=0" in scripts[name]], ["rhel9.sh"])
        notes = " ".join(read(CHANGELOG).split())
        self.assertEqual(notes.count("**On Enterprise Linux 9, a GPG key of Docker's repository that can't be "
                                     "downloaded fails the install,** after four attempts. Before, the install "
                                     "went on without checking the packages' signatures."), 1)


class FixedEntriesTest(unittest.TestCase):
    """The fixes of the release notes: each says which releases it
    concerns, what the fix is and how to check it, and a check quotes what
    the installer logs."""

    def setUp(self):
        lines = section(release_notes(), "Fixed").split("\n")
        starts = [i for i, line in enumerate(lines) if line.startswith("- **")]
        self.entries = ["\n".join(lines[a:b]) for a, b in zip(starts, starts[1:] + [len(lines)])]
        self.titles = [entry.split("**")[1] for entry in self.entries]

    def entry(self, start):
        found = [entry for entry, title in zip(self.entries, self.titles) if title.startswith(start)]
        self.assertEqual(len(found), 1, start)
        return " ".join(found[0].split())

    def test_every_fix_says_how_to_check_it(self):
        # The upgrade command and the verify commands come first, as in the
        # notes of the release before, then the fixes.
        self.assertEqual(self.titles[:2], ["Upgrade.", "Verify"])
        self.assertEqual(len(self.titles), 10)
        for entry, title in list(zip(self.entries, self.titles))[2:]:
            for item, pattern in (("the affected releases", r"^  - \*\*Affected releases\.\*\*"),
                                  ("the fix", r"^  - \*\*The fix\.\*\*"),
                                  ("a check", r"^  - \*\*Check(:\*\*|\*\*,) ")):
                with self.subTest(fix=title, item=item):
                    self.assertEqual(len(re.findall(pattern, entry, re.M)), 1)

    def test_the_check_of_the_lock_waits_quotes_the_installer(self):
        apt_get = shell_function(read(COMMON_SH), "apt_get")
        self.assertIn('log "apt-get $1: another apt or dpkg process holds a lock (${lock#E: }); trying again in 10 s"',
                      apt_get)
        # With this option apt-get itself waits for the lock of dpkg, and
        # says so.
        self.assertIn("apt-get -o DPkg::Lock::Timeout=600 ", apt_get)
        entry = self.entry("Ubuntu nodes failed at boot")
        self.assertIn("`[monitoring-install] apt-get <command>: another apt or dpkg process holds a lock (<apt's "
                      "message>); trying again in 10 s`", entry)
        self.assertIn("apt's own `Waiting for cache lock` lines", entry)
        self.assertIn("`[monitoring-install] Done.`", entry)

    def test_the_check_of_the_desktop_names_what_runs_there(self):
        self.assertIn("    container_name: node-exporter\n", read(os.path.join(COMPOSE_DIR, "compute.yml")))
        self.assertIn('\nlog "Done."\n', read(INSTALL_SH))
        entry = self.entry("Amazon RES desktops on Rocky Linux 9")
        self.assertIn("**Check**, on a Rocky Linux 9 desktop: the install log ends with `[monitoring-install] "
                      "Done.`, and the `node-exporter` container runs.", entry)

    def test_the_check_of_the_role_tag_quotes_the_installer(self):
        self.assertIn('    log "The monitoring-role tag of this node is none: nothing is installed"\n',
                      read(INSTALL_SH))
        self.assertIn("die \"The monitoring-role tag of this node is '${node_type:0:64}': it must be login, compute "
                      "or none\" ;;", read(os.path.join(q.REPO, "installer", "platform", "pcs.sh")))
        entry = self.entry("A `monitoring-role` tag that named no role")
        self.assertIn("`[monitoring-install] The monitoring-role tag of this node is none: nothing is installed`",
                      entry)
        self.assertIn("`[monitoring-install][ERROR] The monitoring-role tag of this node is 'Login': it must be "
                      "login, compute or none`", entry)

    def test_the_check_of_the_containers_quotes_the_installer(self):
        common = read(COMMON_SH)
        self.assertIn('log "The container ${name} does not stay up: ${entry}" >&2',
                      shell_function(common, "containers_stay_up"))
        self.assertIn("die \"These containers of the monitoring stack don't stay up: ${CONTAINERS_NOT_UP}. ",
                      read(INSTALL_SH))
        self.assertIn('logger -t aws-parallelcluster-monitoring -p user.warning -- "${msg}"',
                      shell_function(common, "compose_up_compute"))
        entry = self.entry("The install didn't check that its containers stay up.")
        self.assertIn("no line with `does not stay up`", entry)
        self.assertIn("`[monitoring-install][ERROR] These containers of the monitoring stack don't stay up: …`", entry)
        self.assertIn("in the journal under the tag `aws-parallelcluster-monitoring`", entry)


class FailureTimesDocsTest(unittest.TestCase):
    """How long a node that can't reach GitHub takes to fail: the README
    and the upgrade note give the times that follow from post-install.sh,
    for a pinned version and for latest."""

    def times(self, function, attempts_re, waits):
        """(seconds when every connection is refused, seconds when every
        attempt hangs until its limit) of a function of post-install.sh
        that tries several times."""
        text = shell_function(read(POST_INSTALL), function)
        attempts = len(re.search(attempts_re, text).group(1).split())
        limit = re.findall(r" --max-time (\d+) ", text)
        self.assertEqual(len(limit), 1)
        self.assertEqual(len(waits), attempts - 1)
        return sum(waits), attempts * int(limit[0]) + sum(waits)

    def test_the_times_follow_from_the_code(self):
        post_install = read(POST_INSTALL)
        # A pinned version: download, four attempts, 5, 15 and 30 s apart.
        waits = [int(n) for n in re.search(r"local waits=\(([0-9 ]+)\) ", shell_function(post_install, "download"))
                 .group(1).split()]
        refused, hangs = self.times("download", r"for attempt in ([0-9 ]+); do", waits)
        self.assertEqual((refused, hangs), (50, 1250))
        # latest: the lookup of the release comes first and ends the run,
        # after three attempts, 5 and 10 s apart.
        self.assertIn('            sleep "$((attempt * 5))"\n', shell_function(post_install, "resolve_latest"))
        self.assertIn('        RESOLVED="$(resolve_latest)" || exit 1\n', post_install)
        self.assertLess(post_install.index('RESOLVED="$(resolve_latest)"'), post_install.index("\n    fetch_tarball\n"))
        lookup_refused, lookup_hangs = self.times("resolve_latest", r"for attempt in ([0-9 ]+); do", [5, 10])
        self.assertEqual((lookup_refused, lookup_hangs), (15, 105))
        pinned = ("fails, with a pinned version, after %d s when its connections are refused, and after about %d "
                  "minutes when every attempt hangs until its limit" % (refused, round(hangs / 60.0)))
        latest = ("With `latest`, the lookup of the release fails first: after %d s when its connections are "
                  "refused, and after %d s when its attempts hang" % (lookup_refused, lookup_hangs))
        readme = " ".join(list_item(section(read(README), "Failed installs on compute nodes"), "Downloads:").split())
        note = " ".join(list_item(release_notes(), "Downloads and image pulls are tried again.").split())
        for name, text in (("README.md", readme), ("the upgrade note", note)):
            with self.subTest(doc=name):
                self.assertIn(pinned, text)
                self.assertIn(latest, text)


class FailedContainerCheckNoteTest(unittest.TestCase):

    def test_the_upgrade_note_says_what_a_failed_check_leaves(self):
        # installer/install.sh checks the containers right after it started
        # them, and installs the Slurm snapshot and the collectors after
        # that: an upgrade that fails at the check has done the first and
        # not the second.
        lines = [line.strip() for line in read(INSTALL_SH).split("\n")]
        check = lines.index("containers_stay_up monitoring-head 10 \\")
        self.assertLess(lines.index("-p monitoring-head up -d"), check)
        for step in ('install_slurm_snapshot "${snapshot_source}"', "install_efa_collector", "install_slurm_exporter",
                     "install_cost_collector", "reload_prometheus_load_rules"):
            with self.subTest(step=step):
                self.assertLess(check, lines.index(step))
        note = " ".join(list_item(release_notes(), "Three installs fail that ended with `Done.` before,").split())
        self.assertIn("Until that run succeeds, the node is between two releases: its containers and their "
                      "configuration are this release's, and the Slurm snapshot, the collectors and their units "
                      "are still those of the release that it had.", note)


class MetadataRuleDocsTest(unittest.TestCase):
    """README.md, the login node's role with --imds-root-only: when to run
    the check again."""

    def test_the_readme_says_when_to_check_again(self):
        # The rule is added by the installer and by a unit at boot, and
        # nothing puts it back in between. The unit is a oneshot that no
        # other unit requires: when it fails, the boot goes on without the
        # rule, and the unit's state is what shows it.
        name = "aws-parallelcluster-monitoring-imds.service"
        unit = read(os.path.join(q.REPO, "systemd", name))
        for line in ("Type=oneshot", "RemainAfterExit=yes", "WantedBy=multi-user.target"):
            with self.subTest(setting=line):
                self.assertIn("\n%s\n" % line, unit)
        self.assertNotIn("RequiredBy=", unit)
        self.assertIn("systemctl enable --now %s" % name, read(INSTALL_SH))
        text = " ".join(section(read(README), "3. IAM instance profile permissions").split())
        self.assertIn("Run the check again after a change of the AMI's firewall setup, and after an update of the "
                      "kernel or of iptables.", text)
        self.assertIn("`systemctl is-failed %s` prints `failed` for a unit that failed at boot, and `active` for "
                      "one that added the rule." % name, text)


class MemoryLimitFailureDocsTest(unittest.TestCase):
    """An install that ends because the memory limit stops Prometheus: the
    README and the upgrade note quote what the installer then prints, and
    say what to do."""

    def setUp(self):
        self.common = read(COMMON_SH)
        # What the installer adds to a message when the prometheus container
        # has a limit, with <n> for the limit in MiB.
        m = re.search(r'^        echo "(the kernel may have stopped Prometheus at the memory limit of its container, )'
                      r"\$\(\(bytes / 1048576\)\) (MiB: see 'Prometheus memory use' in README\.md)\"$",
                      shell_function(self.common, "prometheus_memory_hint"), re.M)
        self.assertIsNotNone(m)
        self.hint = m.group(1) + "<n> " + m.group(2)

    def test_the_readme_quotes_the_three_messages_and_says_what_to_do(self):
        text = " ".join(section(read(README), "Prometheus memory use").split())
        # The wait for Prometheus, and the entry of the prometheus container
        # in the check of the containers.
        self.assertIn('another process may hold port 9090${hint:+, or ${hint}}"',
                      shell_function(self.common, "wait_for_prometheus"))
        self.assertIn("`Prometheus is not serving on 127.0.0.1:9090 (container <status>, <n> restarts in 60 s); "
                      "another process may hold port 9090, or %s`" % self.hint, text)
        self.assertIn('entry="${entry}${hint:+; ${hint}}"', shell_function(self.common, "containers_stay_up"))
        self.assertIn("`These containers of the monitoring stack don't stay up: prometheus (status <status>, <n> "
                      "restarts in 10 s; …; %s). …`" % self.hint, text)
        self.assertIn("containers_stay_up monitoring-head 10 \\\n", read(INSTALL_SH))
        # The second wait, before the reload at the end of the install: a
        # Prometheus that runs and isn't ready passes the first one.
        self.assertIn("die \"Prometheus is not up (${state}; RestartCount was ${restarts}); see 'docker logs "
                      "prometheus'${hint:+; ${hint}}\"", shell_function(self.common, "reload_prometheus_load_rules"))
        self.assertIn("`Prometheus is not up (<status>/<n>; RestartCount was <n>); see 'docker logs prometheus'; %s`"
                      % self.hint, text)
        self.assertIn("At the end of the install it waits for Prometheus again, before it reloads its configuration.",
                      text)
        self.assertIn("names the limit, in one of three forms", text)
        # The way out: a higher limit, at the next run of the installer.
        self.assertIn("Prometheus logs nothing when the kernel stops it", text)
        self.assertIn("run the installer again with a higher limit", text)
        self.assertIn("`PROMETHEUS_MEMORY_LIMIT`", text)
        self.assertIn("`--prometheus-memory-limit=SIZE`", text)

    def test_the_installer_waits_for_prometheus_three_times_in_the_order_of_the_readme(self):
        lines = [line.strip() for line in read(INSTALL_SH).split("\n")]
        steps = [lines.index("wait_for_prometheus"), lines.index("containers_stay_up monitoring-head 10 \\"),
                 lines.index("reload_prometheus_load_rules")]
        self.assertEqual(steps, sorted(steps))
        for step in ("wait_for_prometheus", "reload_prometheus_load_rules"):
            with self.subTest(step=step):
                self.assertEqual(lines.count(step), 1)

    def test_every_message_of_the_reload_that_can_follow_a_stop_names_the_limit(self):
        # The README says of the reload at the end: when Docker has started
        # Prometheus again, its line ends with the same words. Each message
        # that ends the reload does, apart from the one for a configuration
        # that Prometheus refused, which a Prometheus that runs on gives.
        messages = re.findall(r'\bdie "([^\n]*)"$', shell_function(self.common, "reload_prometheus_load_rules"), re.M)
        self.assertEqual(len(messages), 6)
        ends = {"not up": "${hint:+; ${hint}}", "rejected": "see 'docker logs prometheus'"}
        for message in messages:
            with self.subTest(message=message[:60]):
                key = "not up" if message.startswith("Prometheus is not up") \
                    else "rejected" if message.startswith("Prometheus rejected the new configuration") else None
                self.assertTrue(message.endswith(ends.get(key, '$(prometheus_restarted_hint "${restarts}")')), message)
        self.assertIn('hint="$(prometheus_memory_hint)"\n        printf \'%s\' "${hint:+; ${hint}}"\n',
                      shell_function(self.common, "prometheus_restarted_hint"))
        text = " ".join(section(read(README), "Prometheus memory use").split())
        self.assertIn("When Docker has started Prometheus again during the reload that follows, the line about the "
                      "reload ends with the same words about the limit.", text)

    def test_the_failed_installs_table_points_to_the_limit(self):
        rows = [line for line in section(read(README), "Failed installs on compute nodes").split("\n")
                if line.startswith("| `These containers of the monitoring stack don't stay up: ")]
        self.assertEqual(len(rows), 1)
        self.assertIn("An entry for `prometheus` also names the memory limit of its container, as the other "
                      "possible cause: see [Prometheus memory use](#prometheus-memory-use)", rows[0])

    def test_the_upgrade_note_says_that_an_upgrade_can_end_this_way(self):
        note = " ".join(list_item(release_notes(), "Prometheus has a memory limit:").split())
        self.assertIn("the upgrade fails, and its last line names the limit", note)
        # The line has three forms, and only two of them name a process on
        # port 9090: the note leaves the forms to the README.
        self.assertNotIn("port 9090", note)
        self.assertIn("[Prometheus memory use](README.md#prometheus-memory-use) has the three forms of that line",
                      note)
        self.assertIn("Run the installer again with a higher limit", note)
        self.assertIn(MEMORY_SET, fenced_blocks(list_item(release_notes(), "Prometheus has a memory limit:")))


class VersionSkewDocsTest(unittest.TestCase):
    """The MonitoringVersionSkew alert lists a compute node that is on
    another version than the head or login node, older or newer: the README
    and the upgrade note say what clears it in each case."""

    def test_a_node_that_installs_latest_runs_each_new_release_from_its_next_boot(self):
        # Why compute nodes get ahead: post-install.sh looks the latest
        # release up at every run, and a node that runs keeps its release.
        self.assertIn('    if [[ "${REF}" == "latest" ]]; then\n        RESOLVED="$(resolve_latest)" || exit 1\n',
                      read(POST_INSTALL))
        text = " ".join(section(read(README), "Quickstart — ParallelCluster").replace("\n> ", "\n").split())
        self.assertIn("Nodes that boot after a new release run that release, while nodes already running keep theirs.",
                      text)
        self.assertIn("the nodes of a queue that installs `latest` run each new release from their next boot",
                      " ".join(section(read(README), "Installed versions").split()))

    def test_the_readme_covers_older_and_newer_compute_nodes(self):
        text = " ".join(section(read(README), "Installed versions").split())
        self.assertIn("for a compute node that has reported another version than the head or login node for 24 "
                      "hours, older or newer, or none", text)
        self.assertIn("- **Compute nodes on an older release, or without a version.**", text)
        self.assertIn("- **Compute nodes on a newer release.**", text)
        self.assertIn("It clears when the head or login node is upgraded to that release", text)
        # Installing latest clears the alert only while latest is the
        # release of the head or login node.
        self.assertNotIn("the version of the head or login node, or `latest`. ", text)
        self.assertIn("or `latest` while that is the release of the head or login node", text)

    def test_the_upgrade_note_says_what_queues_with_latest_get_after_the_next_release(self):
        note = " ".join(list_item(release_notes(), "A new alert, `MonitoringVersionSkew`.").split())
        self.assertIn("on a newer release than the head or login node", note)
        self.assertIn("until the head or login node is upgraded", note)


class EfaCollectorNotesTest(unittest.TestCase):

    def test_the_notes_count_the_processes_as_the_script_and_its_test_do(self):
        # An instance with 32 EFA devices, each with one port and the
        # counters of an EFA device. Earlier releases ran basename for each
        # device, port and counter, and cat for each counter:
        # test_efa_metrics.py counts those calls on such a tree.
        started = 32 * (2 + 2 * len(EFA_COUNTERS))
        self.assertEqual(started, 1536)
        rounded = "{:,}".format(started // 100 * 100)
        comment = " ".join(line.lstrip("# ") for line in read(EFA_SCRIPT).split("\n") if line.startswith("#"))
        self.assertIn("32 EFA devices started some %s processes at every run of the timer" % rounded, comment)
        self.assertIn("\nOnUnitActiveSec=30s\n", read(EFA_TIMER))
        notes = list_item(read(CHANGELOG), "The EFA collector no longer starts a process per counter.")
        self.assertIn("with 32 EFA devices it started about %s processes every 30 seconds" % rounded,
                      " ".join(notes.split()))


if __name__ == "__main__":
    unittest.main()
