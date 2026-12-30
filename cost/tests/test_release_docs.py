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
    compose/*.yml or installer/common.sh pins, and the design doc of the
    containers' AWS credentials names the pinned Prometheus,
    cloudwatch-exporter and Grafana, whose AWS SDKs it describes.
  - Every install snippet names one release, in the script's address and
    in its argument, and `latest` is documented once, as the other choice.
  - No doc and no example names one of the five broad AWS-managed policies
    that the README offered up to v3.4.4.
  - The AWS PCS commands name what the code uses: the cluster ID in the
    name of the Grafana password, and a settings update that keeps the
    cluster's other Slurm settings.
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
    Docker's key says how the scripts of Enterprise Linux 9 and 10 fetch
    it, and no script turns the signature check off.
  - The README lists the sources of the proxy in the order in which
    post-install.sh takes them, and says that any failed pull gives the
    Docker daemon the proxy.
  - The README and the upgrade note quote what the installer prints when
    Prometheus's memory limit stops it during an install, and say what to
    do.
  - The README says when to run the check of the metadata rule again, and
    names EC2 Instance Connect among what the rule stops.
  - The README and the upgrade note say what the version unknown means,
    and the README which hosts Grafana asks by itself and that
    cloudwatch-exporter uses the proxy whatever NO_PROXY says.
  - Every fix of the release notes names its affected releases, the fix and
    a check, and the checks quote what the installer logs.
  - The times after which a node that can't reach GitHub fails follow from
    post-install.sh, for a pinned version and for latest.
  - The upgrade note on the check of the containers says what an upgrade
    that fails there has replaced, by the order of installer/install.sh.
  - The release notes say which containers the upgrade recreates, by the
    services of compose/head.yml that get the memory limit and the file
    with the saved proxy.
  - The README gives the two commands that set and remove the saved proxy
    a second time for an Amazon RES desktop, with the name of the
    environment, by which the installer knows a desktop.
  - The README and the upgrade note say where a failed install shows on an
    AWS PCS node with a launch template, which joins the cluster all the
    same, and name the log that has the output of user data on a node of
    a PCS node group.
  - The README says why the check of the proxy counts some targets as
    down, and why Cluster Logs can stay empty behind a proxy. The upgrade
    note says what the role none leaves on a node.
  - The release notes and the README say what the job panels showed on an
    AWS PCS cluster with IPv6 networking before the fix: 0 up to v3.4.5,
    and "No data" on v3.5, as v3.5's notes say of a Slurm stat without a
    Slurm source.
  - The README names the panels of GPU Node Details that stay empty for a
    node with --no-gpu-profiling by their titles in the dashboard: the
    panels whose every query reads only DCGM_FI_PROF_* names. The release
    notes give their number.
  - The Validation subsection of the release notes names what a validation
    round found as corrected, and nothing as still to be corrected:
    published notes stay as they are. They don't list HTTPS over IPv6 among
    what the release doesn't have, as the record of a validation round did
    that ran before the listener came.
  - The newest section of the CHANGELOG, the release that the snippets
    name, prints the commands that the README prints, byte for byte, and
    what it says of its Verify and Check commands follows from the
    configuration and the scripts.
  - nginx answers on port 443 over IPv4 and over IPv6, and the docs say so:
    no doc still gives HTTPS as IPv4 only, a section that warns against
    admitting every IPv4 address warns against every IPv6 address too, and
    the README, the public access guide and the release notes say whom to
    admit over IPv6, how to check it, and what the upgrade does for the
    listener.
  - The notes of the release that moved Grafana to 13.3.4 give each CVE of
    Grafana's release notes an entry, with the setups that it affects, the
    affected releases and the sources, and what they say of the pin, the
    upgrade and the manual fix for SQL expressions follows from the
    configuration. Their Known issues subsection quotes what the installer
    prints when it can't signal Prometheus, and its command is the upgrade
    command with the installer in a transient systemd unit. Their
    Validation subsection gives the times that Security gives.
"""
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from urllib.parse import urlsplit

from . import test_queries as q
from .test_efa_metrics import COUNTERS as EFA_COUNTERS
from .test_manual_reload import OPEN_FENCE, docs_in_scope, fenced_blocks, read
from .test_nginx import NGINX_CONF, images, service_block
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
PUBLIC_ACCESS_DOC = os.path.join(q.REPO, "docs", "public-access.md")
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
# The same two on an Amazon RES desktop, which the installer knows by the
# name of its environment.
RES_NAME = "RES_ENVIRONMENT_NAME=<your-res-env-name>"
PROXY_SET_RES = PROXY_SET.replace("sudo HTTPS_PROXY=", "sudo %s HTTPS_PROXY=" % RES_NAME)
PROXY_OFF_RES = PROXY_OFF.replace("sudo bash ", "sudo %s bash " % RES_NAME)
IMDS_CHECK = r"""curl -s -o /dev/null -w '%{http_code}\n' --max-time 5 -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' http://169.254.169.254/latest/api/token
sudo curl -s -o /dev/null -w '%{http_code}\n' --max-time 5 -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' http://169.254.169.254/latest/api/token"""
IMDS_OFF = "sudo systemctl disable --now aws-parallelcluster-monitoring-imds.service"
GPU_CHECK = """sudo docker inspect -f '{{.Config.Image}}' nvidia-dcgm
curl -s http://127.0.0.1:9400/metrics | grep -c '^DCGM_FI_PROF_'"""
VERSIONS = ("curl -s 'http://127.0.0.1:9090/api/v1/query?query="
            "count%20by%20(version,instance_name)(aws_parallelcluster_monitoring_info)'")
# On the head or login node: nginx answers over IPv6, with the landing page
# and with Grafana's API, which wants a sign-in. --noproxy '*': on a
# ParallelCluster cluster behind a proxy, a login shell has https_proxy, and
# a no_proxy that names localhost and 127.0.0.1 and not ::1. Without the
# option curl hands both requests to the proxy, and prints 000 on a node
# whose listener works.
IPV6_CHECK = r"""curl -sk --noproxy '*' -o /dev/null -w '%{http_code}\n' 'https://[::1]/'
curl -sk --noproxy '*' -o /dev/null -w '%{http_code}\n' 'https://[::1]/grafana/api/dashboards/home'"""
# From outside the VPC: the head node behind a load balancer admits no IPv6
# client on port 443.
IPV6_GATE_CHECK = r"""curl -sk -o /dev/null -w '%{http_code}\n' --max-time 10 'https://[<head-node-ipv6-address>]/'"""
# The verify commands of the release notes that brought these sections.
VERIFY_INSTALLER = """sudo docker inspect -f '{{.HostConfig.Memory}}' prometheus
curl -s http://127.0.0.1:9090/metrics | grep '^go_gc_gomemlimit_bytes'
curl -s http://127.0.0.1:9090/api/v1/status/config | grep -o 'refresh_interval: [0-9a-z]*' | sort | uniq -c
grep -v '^#' /var/lib/prometheus/node-exporter/monitoring_version.prom"""
# A block of the docs that holds one of these words is one of these blocks.
NAMED_BLOCKS = (
    ("PROMETHEUS_MEMORY_LIMIT=", (MEMORY_SET,)),
    (".State.OOMKilled", (MEMORY_CHECK,)),
    ("proxy.env", (PROXY_CHECK, PROXY_OFF, PROXY_OFF_RES)),
    ("sudo HTTPS_PROXY=", (PROXY_SET,)),
    (" HTTPS_PROXY=http://<proxy>:<port> bash ", (PROXY_SET, PROXY_SET_RES)),
    ("169.254.169.254/latest/api/token", (IMDS_CHECK,)),
    ("aws-parallelcluster-monitoring-imds.service", (IMDS_OFF,)),
    ("DCGM_FI_PROF_", (GPU_CHECK,)),
    ("aws_parallelcluster_monitoring_info", (VERSIONS,)),
    ("monitoring_version.prom", (VERIFY_INSTALLER,)),
    ("https://[::1]/", (IPV6_CHECK,)),
    ("<head-node-ipv6-address>", (IPV6_GATE_CHECK,)),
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


def newest_section():
    """(version, text) of the first release section of the CHANGELOG: the
    release that is being built, or the one that was published last."""
    lines = read(CHANGELOG).split("\n")
    starts = [i for i, line in enumerate(lines) if line.startswith("## ")]
    for n, start in enumerate(starts):
        m = re.match(r"## (v\S+) ", lines[start])
        if m:
            return m.group(1), "\n".join(lines[start:starts[n + 1]])
    raise AssertionError("CHANGELOG.md has no release section")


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

    def test_the_design_doc_names_the_pinned_images(self):
        # 12.11.5 is the CloudWatch plugin of Grafana 13.3.3 and 13.3.4,
        # the same files in both images.
        tags = pinned_tags()
        text = " ".join(read(os.path.join(q.REPO, "docs", "imds-secured-design.md")).split())
        self.assertIn("With the pinned images (Prometheus %s, cloudwatch-exporter %s and the CloudWatch plugin "
                      "12.11.5 of Grafana %s), each SDK" % (tags["prom/prometheus"], tags["prom/cloudwatch-exporter"],
                                                             tags["grafana/grafana"]), text)


RAW = "https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/"
RAW_URL = re.compile(re.escape(RAW) + r"([^/\s\"'`]+)/([\w./-]+)")
A_RELEASE = re.compile(r"^v(?:NEXT|\d+\.\d+(?:\.\d+)?)$")
# The five AWS-managed policies of the README's quick start alternative,
# which went with the release after v3.4.4.
BROAD_POLICIES = ("AmazonSSMFullAccess", "CloudWatchFullAccess", "AWSPriceListServiceFullAccess",
                  "AWSCloudFormationReadOnlyAccess", "AmazonEC2ReadOnlyAccess")
# The login node's policy on AWS PCS: rendered, created, attached.
LOGIN_POLICY = """./iam/render-policy.sh --platform pcs <cluster-id> <region> > login-policy.json
aws iam create-policy --policy-name pcs-monitoring-<cluster-name> \\
    --policy-document file://login-policy.json
aws iam attach-role-policy --role-name <login-node-role> \\
    --policy-arn arn:aws:iam::<account-id>:policy/pcs-monitoring-<cluster-name>"""
# The Slurm settings of an AWS PCS cluster: read, changed, written back.
PCS_SETTINGS = r'''settings="$(aws pcs get-cluster --region <region> --cluster-identifier <cluster-id> \
        --query 'cluster.slurmConfiguration.slurmCustomSettings' --output json |
    jq -c '(. // []) as $all
        | ([$all[] | select(.parameterName == "CommunicationParameters") | .parameterValue | split(",")[]]
           + ["enable_http"] | unique | join(",")) as $communication
        | [$all[] | select(.parameterName != "MetricsType" and .parameterName != "CommunicationParameters")]
          + [{parameterName: "MetricsType", parameterValue: "metrics/openmetrics"},
             {parameterName: "CommunicationParameters", parameterValue: $communication}]')"
aws pcs update-cluster --region <region> --cluster-identifier <cluster-id> \
    --slurm-configuration "{\"slurmCustomSettings\": ${settings}}"'''
PASSWORD_PC = """aws ssm get-parameter --region <region> \\
    --name /parallelcluster/<cluster-name>/grafana/admin-password \\
    --with-decryption --query Parameter.Value --output text"""
PASSWORD_PCS = """aws ssm get-parameter --region <region> \\
    --name /pcs/<cluster-id>/grafana/admin-password \\
    --with-decryption --query Parameter.Value --output text"""
PASSWORD_DELETE = "aws ssm delete-parameter --region <region> --name /<platform>/<cluster>/grafana/admin-password"


def snippet_docs():
    """(name, text) of the files that show users how to install: the README,
    docs/*.md, the Cognito and IAM guides, and the example configurations.
    parallelcluster-setup/pcluster-template.config is not among them: it is
    a ParallelCluster 2 configuration, a format that no supported
    ParallelCluster release reads."""
    paths = [README] + sorted(glob.glob(os.path.join(q.REPO, "docs", "*.md")))
    paths += [os.path.join(q.REPO, "cognito", "README.md"), IAM_README]
    paths += sorted(glob.glob(os.path.join(q.REPO, "parallelcluster-setup", "*.yaml")))
    return [(os.path.relpath(path, q.REPO), read(path)) for path in paths]


def example_version():
    """The release that the example configuration installs on its head node."""
    m = re.search(r"^HeadNode:\n(?:(?:  .*)?\n)*?      Script: " + re.escape(RAW) + r"(\S+)/post-install\.sh\n"
                  r"      Args:\n        - (\S+)\n", read(EXAMPLE_CONFIG), re.M)
    if m is None:
        raise AssertionError("the head node of parallelcluster-setup/pcluster.yaml has no Script and Args")
    if m.group(1) != m.group(2):
        raise AssertionError("pcluster.yaml: the Script names %s and Args %s" % m.groups())
    return m.group(1)


class SnippetPinTest(unittest.TestCase):
    """Up to v3.4.4 the snippets named the main branch and `latest`, so what
    a node ran as root at boot changed with every push and every release.
    They name one release now, twice: the script's address and its
    argument. The release's publishing sets the version in every file."""

    def setUp(self):
        self.version = example_version()

    def test_the_snippets_name_the_newest_release_of_the_changelog(self):
        # The release that is being built, whose heading holds a placeholder
        # until it is published, or the one that was published last. So the
        # docs of a release name that release, and a snippet that names an
        # older one fails here.
        self.assertEqual(self.version, newest_section()[0])

    def test_the_example_configuration_names_a_release(self):
        self.assertRegex(self.version, A_RELEASE)
        text = read(EXAMPLE_CONFIG)
        # The head node and the queue, each in the address and in Args.
        self.assertEqual(text.count("Script: %s%s/post-install.sh\n" % (RAW, self.version)), 2)
        self.assertEqual(re.findall(r"^ +Args:\n +- (\S+)$", text, re.M), [self.version] * 2)

    def test_a_release_has_two_numbers_or_three(self):
        # As the repository's tags: v3.4 is a minor release and v3.4.5 a
        # patch release. A branch, the `latest` choice and a major version
        # alone are no release.
        for name in ("v3.4", "v3.4.5"):
            with self.subTest(name=name):
                self.assertRegex(name, A_RELEASE)
        for name in ("main", "latest", "v3"):
            with self.subTest(name=name):
                self.assertNotRegex(name, A_RELEASE)

    def test_every_address_names_that_release(self):
        found = {}
        for name, text in snippet_docs():
            for ref, path in RAW_URL.findall(text):
                found.setdefault(name, []).append((ref, path))
        component = "parallelcluster-setup/build-custom-ami-component.sh"
        self.assertEqual(found, {
            # The sixteen snippets, and the one address of the `latest` choice.
            "README.md": [(self.version, "post-install.sh")] * 2 + [("main", "post-install.sh")]
                         + [(self.version, "post-install.sh")] * 14,
            # The AMI build component, and a placeholder for the release
            # that an AMI holds.
            "docs/custom-ami.md": [(self.version, component)] * 3 + [("<tag>", "post-install.sh")],
            "parallelcluster-setup/build-image-cpu.yaml": [(self.version, component)],
            "parallelcluster-setup/build-image-gpu.yaml": [(self.version, component)],
            "parallelcluster-setup/pcluster.yaml": [(self.version, "post-install.sh")] * 2,
        })

    def versions_in(self, text):
        """The version arguments of the install snippets of a text, each
        form in the text's order: the Args items below a Script, the
        lifecycle action's arguments, what follows bash "${tmp}", and the
        lifecycle table. An option is not a version, and neither is the
        role that follows --role; a snippet may pass no version at all."""
        found = []
        for items in re.findall(r"Script: \S+/post-install\.sh\n +Args:\n((?: +- \S+\n)+)", text):
            found += [item for item in re.findall(r"- (\S+)", items) if not item.startswith("--")][:1]
        for arguments in re.findall(r'"arguments": (\[[^\]]*\])', text):
            items = [item for item in json.loads(arguments) if not item.startswith("--")]
            found += [item for item in items if item not in ("login", "compute")][:1]
        found += re.findall(r'bash "\$\{tmp\}" (\S+)', text)
        row = re.search(r"^\| Arguments \| (.*) \| (.*) \|$", text, re.M)
        if row:
            found += [cell.split(", ")[-1].strip("`") for cell in row.groups()]
        return found

    def test_every_argument_names_that_release(self):
        found = dict((name, self.versions_in(text)) for name, text in snippet_docs())
        found = dict((name, versions) for name, versions in found.items() if versions)
        placeholder = "<tag-or-branch>"
        self.assertEqual(found, {
            # Args: the quickstart's head node and queue and the four option
            # examples. Lifecycle arguments: the two JSON files, "Testing
            # from a fork" and the four option examples. User data: the
            # launch template, "Testing from a fork", the five option
            # examples and the RES launch script. The lifecycle table: both
            # columns.
            "README.md": [self.version] * 6
                         + [self.version] * 2 + [placeholder] + [self.version] * 4
                         + [self.version] + [placeholder] + [self.version] * 6
                         + [self.version] * 2,
            "parallelcluster-setup/pcluster.yaml": [self.version] * 2,
        })

    def test_the_scan_reads_the_three_forms(self):
        text = ('Script: https://example.com/a/post-install.sh\n  Args:\n    - v1.2.3\n    - --offline\n'
                'Script: s3://bucket/post-install.sh\n  Args:\n    - --offline\n'
                '"arguments": ["--role", "login", "v1.2.4", "--pushgateway=on"]\n"arguments": ["v1.2.5"]\n'
                '"arguments": ["--role", "compute"]\n'
                'RES_ENVIRONMENT_NAME=x bash "${tmp}" v1.2.6 --offline\n'
                '| Arguments | `--role`, `login`, `v1.2.7` | `v1.2.8` |\n')
        self.assertEqual(self.versions_in(text), ["v1.2.3", "v1.2.4", "v1.2.5", "v1.2.6", "v1.2.7", "v1.2.8"])

    def test_latest_is_documented_as_the_other_choice(self):
        prose = " ".join(line.lstrip("> ") for line in read(README).split("\n"))
        self.assertIn("**Or follow the newest release, with `latest`.** Use `%smain/post-install.sh` as the script "
                      "and `latest` as its argument." % RAW, prose)
        self.assertIn("**The version in these snippets.** Every snippet of this README names one release, `%s`,"
                      % self.version, prose)
        # No snippet passes `latest` any more.
        for name, text in snippet_docs():
            with self.subTest(doc=name):
                self.assertNotIn("latest", self.versions_in(text))
        # The AMI build component still installs what `latest` names at
        # build time: an Image Builder script component takes no argument.
        self.assertIn('REF="${MONITORING_REF:-latest}"',
                      read(os.path.join(q.REPO, "parallelcluster-setup", "build-custom-ami-component.sh")))

    def test_the_notes_of_the_installer_release_tell_new_clusters_to_take_the_snippets(self):
        # The snippets of a release's README name that release. The notes
        # say so, and give `latest` as the other choice, as the README does.
        version, notes = installer_release()
        self.assertEqual(" ".join(list_item(notes, "New clusters:").split()),
                         "- **New clusters:** use the snippets of this release's README, which name `%s` in both "
                         "the Script URL and Args, or `latest` to follow the newest release." % version)


class BroadPolicyTest(unittest.TestCase):
    """The README's quick start alternative gave the head node five broad
    AWS-managed policies. It is gone, and no doc or example offers them."""

    def texts(self):
        found = [(name, text) for name, text in docs_in_scope() if not name.startswith("CHANGELOG.md")]
        for pattern in (os.path.join("parallelcluster-setup", "*.yaml"), os.path.join("test-clusters", "*.sh"),
                        os.path.join("iam", "*.json")):
            found += [(os.path.relpath(path, q.REPO), read(path))
                      for path in sorted(glob.glob(os.path.join(q.REPO, pattern)))]
        return found

    def test_no_doc_and_no_example_names_them(self):
        texts = self.texts()
        names = [name for name, _ in texts]
        for expected in ("README.md", "iam/README.md", "docs/cost-estimates.md", "test-clusters/README.md",
                         "parallelcluster-setup/pcluster.yaml", "test-clusters/pc-create.sh"):
            self.assertIn(expected, names)
        for name, text in texts:
            for policy in BROAD_POLICIES:
                with self.subTest(doc=name, policy=policy):
                    self.assertNotIn(policy, text)

    def test_the_readme_has_no_quick_start_alternative(self):
        text = read(README)
        self.assertNotIn("Quick start alternative", text)
        self.assertNotIn("overbroad", text)
        # The head node's two policies, in the quickstart and in the example.
        for path in (README, EXAMPLE_CONFIG):
            head = read(path).split("\nScheduling:\n")[0]
            self.assertEqual(re.findall(r"^ +- Policy: (\S+)$", head.split("\nHeadNode:\n")[-1], re.M),
                             ["arn:aws:iam::aws:policy/" + MANAGED_POLICY,
                              "arn:aws:iam::<account-id>:policy/pcluster-monitoring-<cluster-name>"])


class PcsCommandsTest(unittest.TestCase):
    """Two commands of the AWS PCS quickstart that were wrong up to v3.4.4,
    and the login node's policy."""

    def setUp(self):
        self.blocks = fenced_blocks(read(README))

    def settings_block(self):
        blocks = [block for block in self.blocks if "aws pcs update-cluster" in block]
        self.assertEqual(blocks, [PCS_SETTINGS])
        return blocks[0]

    def test_the_settings_update_reads_the_current_settings_first(self):
        # update-cluster replaces the whole list of custom settings. Up to
        # v3.4.4 the command passed two settings, and the cluster lost
        # every other one, such as MinJobAge.
        block = self.settings_block()
        get, update = block.index("aws pcs get-cluster "), block.index("aws pcs update-cluster ")
        self.assertLess(get, update)
        self.assertEqual(block.count("--region <region> --cluster-identifier <cluster-id>"), 2)
        self.assertIn("--query 'cluster.slurmConfiguration.slurmCustomSettings' --output json", block)
        self.assertIn('--slurm-configuration "{\\"slurmCustomSettings\\": ${settings}}"', block)
        self.assertNotIn("slurmCustomSettings=[", block)

    def test_the_password_commands_name_what_the_installer_names(self):
        blocks = [block for block in self.blocks if "grafana/admin-password" in block]
        self.assertEqual(blocks, [PASSWORD_PC, PASSWORD_PCS, PASSWORD_DELETE])
        # On AWS PCS the installer puts the cluster's ID where
        # ParallelCluster has the cluster's name. Up to v3.4.4 the README's
        # one command named the cluster name for both, and answered
        # ParameterNotFound on AWS PCS.
        self.assertIn('    export PLATFORM_CLUSTER_NAME="${cluster_id}"\n',
                      read(os.path.join(q.REPO, "installer", "platform", "pcs.sh")))
        self.assertIn('    export PLATFORM_CLUSTER_NAME="${stack_name}"\n',
                      read(os.path.join(q.REPO, "installer", "platform", "parallelcluster.sh")))
        self.assertIn('GRAFANA_SSM_PARAM="/${PLATFORM}/${PLATFORM_CLUSTER_NAME}/grafana/admin-password"',
                      read(INSTALL_SH))
        for name, text in docs_in_scope():
            if not name.startswith("CHANGELOG.md"):
                with self.subTest(doc=name):
                    self.assertNotIn("/pcs/<cluster-name>/", text)
                    self.assertNotIn("/<platform>/<cluster-name>/", text)

    def test_the_login_nodes_policy_is_the_rendered_one(self):
        # The same block in the README and in the IAM guide. It has no word
        # "compute": test_the_command_that_creates_the_policy compares every
        # such block with the queues' policy command.
        for path in (README, IAM_README):
            with self.subTest(doc=os.path.relpath(path, q.REPO)):
                blocks = [block for block in fenced_blocks(read(path)) if "--platform pcs" in block]
                self.assertEqual(blocks, [LOGIN_POLICY])
        self.assertNotIn("compute", LOGIN_POLICY)
        self.assertTrue(os.path.isfile(os.path.join(q.REPO, "iam", "monitoring-login-node-policy.json")))
        # The README no longer lists the permissions one by one, with the
        # right to change the Grafana parameters and a KMS statement.
        text = read(README)
        for gone in ("ssm:PutParameter", "kms:Decrypt", "kms:ViaService"):
            self.assertNotIn(gone, text)

    def test_the_roadmap_has_no_managed_grafana_line(self):
        roadmap = read(README).split("\n## Roadmap\n", 1)[1].split("\n## ", 1)[0]
        self.assertNotIn("Managed", roadmap)
        self.assertEqual(len(re.findall(r"^- \[[ x]\] ", roadmap, re.M)), 2)


class PcsSettingsProgramTest(unittest.TestCase):
    """The jq program of the README's settings command, on fixed settings.
    It needs jq. Without jq it is skipped, unless
    MONITORING_TESTS_REQUIRE_JQ=1 makes it fail."""

    @classmethod
    def setUpClass(cls):
        if shutil.which("jq") is None:
            if os.environ.get("MONITORING_TESTS_REQUIRE_JQ") == "1":
                raise AssertionError("jq is not on PATH, and MONITORING_TESTS_REQUIRE_JQ=1 requires these tests")
            raise unittest.SkipTest("needs jq, which is not on PATH")

    def run_program(self, settings):
        program = re.search(r"jq -c '(.*?)'\)\"", PCS_SETTINGS, re.S).group(1)
        result = subprocess.run(["jq", "-c", program], input=json.dumps(settings), stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        return [(item["parameterName"], item["parameterValue"]) for item in json.loads(result.stdout)]

    def test_it_adds_the_two_settings_and_keeps_the_others(self):
        metrics = ("MetricsType", "metrics/openmetrics")
        for settings, expected in (
                # A cluster without custom settings: null, or an empty list.
                (None, [metrics, ("CommunicationParameters", "enable_http")]),
                ([], [metrics, ("CommunicationParameters", "enable_http")]),
                ([("MinJobAge", "600")],
                 [("MinJobAge", "600"), metrics, ("CommunicationParameters", "enable_http")]),
                # enable_http joins what CommunicationParameters holds.
                ([("CommunicationParameters", "block_null_hash"), ("MinJobAge", "600"), ("MetricsType", "other")],
                 [("MinJobAge", "600"), metrics, ("CommunicationParameters", "block_null_hash,enable_http")]),
                # A second run changes nothing: each setting once.
                ([("MinJobAge", "600"), metrics, ("CommunicationParameters", "block_null_hash,enable_http")],
                 [("MinJobAge", "600"), metrics, ("CommunicationParameters", "block_null_hash,enable_http")])):
            given = None if settings is None else [{"parameterName": name, "parameterValue": value}
                                                   for name, value in settings]
            with self.subTest(settings=settings):
                self.assertEqual(self.run_program(given), expected)


# The commands of the release after v3.4.4, in the order of its section.
VERIFY_NEXT = r"""sudo docker ps --no-trunc --format '{{.Names}} {{.Image}}' | sort
curl -s http://127.0.0.1:9090/api/v1/status/config | grep -o 'sample_limit: 50000' | wc -l
curl -s -o /dev/null -D - -H 'Origin: https://example.org' http://127.0.0.1:9090/api/v1/status/buildinfo | grep -ci '^access-control-allow-origin'
curl -sk -o /dev/null -w '%{http_code}\n' https://127.0.0.1/pushgateway/
sudo docker exec grafana env | grep -E '^GF_(ANALYTICS_|PLUGINS_PREINSTALL=|PLUGINS_DISABLE_PLUGINS=|SECURITY_COOKIE_SECURE=)' | sort
sudo stat -c '%u:%g %a %n' /opt/aws-parallelcluster-monitoring/nginx/ssl/nginx.key /run/grafana-secrets /run/grafana-secrets/admin-password
sudo ls /run/prometheus-ec2-creds"""
HEAD_POLICY_UPDATE = """./iam/render-policy.sh <cluster-name> <region> > policy.json
aws iam create-policy-version \\
    --policy-arn arn:aws:iam::<account-id>:policy/pcluster-monitoring-<cluster-name> \\
    --policy-document file://policy.json --set-as-default"""
LOGIN_ROLE_CLEANUP = """aws iam delete-role-policy --role-name <login-node-role> --policy-name <old-policy-name>
aws iam detach-role-policy --role-name <login-node-role> \\
    --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"""
ROLE_CHECK = """aws iam simulate-principal-policy --policy-source-arn <node-role-arn> \\
    --action-names ssm:PutParameter \\
    --resource-arns \\
        arn:aws:ssm:<region>:<account-id>:parameter/<platform>/<cluster>/grafana/admin-password \\
        arn:aws:ssm:<region>:<account-id>:parameter/<platform>/<cluster>/grafana/cognito \\
    --context-entries ContextKeyName=ssm:Overwrite,ContextKeyValues=true,ContextKeyType=string \\
    --query 'EvaluationResults[].ResourceSpecificResults[].EvalResourceDecision' --output text"""
PUSHGATEWAY_SWITCH = "sudo PUSHGATEWAY=on bash /opt/aws-parallelcluster-monitoring/installer/install.sh"
GPGCHECK = """grep -c '^gpgcheck=0' /etc/yum.repos.d/docker-ce.repo
sudo sed -i 's/^gpgcheck=0/gpgcheck=1/' /etc/yum.repos.d/docker-ce.repo"""
OLD_IMAGES = ("sudo docker image ls --digests --format '{{.Repository}}:{{.Tag}} {{.Digest}} {{.ID}} {{.Size}}' "
              "| grep -E '^(prom/(prometheus|pushgateway|cloudwatch-exporter)|grafana/grafana|"
              "quay.io/prometheus/node-exporter|nginx|nvcr.io/nvidia/k8s/dcgm-exporter):'")
# The checks of the entries that have no Verify command.
INSTALLED_RELEASE = "grep -m 1 '^## v' /opt/aws-parallelcluster-monitoring/CHANGELOG.md"
REPLACED_IMAGES = (r"sudo grep -E '^\[monitoring-install\] (Removed|Kept) image ' "
                   "/var/log/parallelcluster-monitoring-install.log")
PROVISIONING_ERRORS = "sudo docker logs grafana 2>&1 | grep -c 'provisioning files from directory'"
PCS_SETTINGS_CHECK = """aws pcs get-cluster --region <region> --cluster-identifier <cluster-id> \\
    --query 'cluster.slurmConfiguration.slurmCustomSettings' --output table"""


class NextReleaseNotesTest(unittest.TestCase):
    """The notes of the release after v3.4.4: the section right above
    v3.4.4's. They print the upgrade with the release's own version, and
    the commands that the README also prints are the same there. What they
    say of the pinned versions and of the CHANGELOG's first release heading
    is checked while that release is the newest one: after it, the tree's
    pins and that heading belong to a later release."""

    def setUp(self):
        lines = read(CHANGELOG).split("\n")
        end = [i for i, line in enumerate(lines) if re.match(r"## v3\.4\.4 ", line)][0]
        start = max(i for i, line in enumerate(lines[:end]) if line.startswith("## "))
        self.heading = lines[start]
        self.text = "\n".join(lines[start:end])
        self.prose = " ".join(self.text.split())
        self.blocks = fenced_blocks(self.text)
        self.readme = fenced_blocks(read(README))

    def version(self):
        m = re.match(r"## (v\S+) — \d{4}-\d{2}-\d{2}$", self.heading)
        self.assertIsNotNone(m, self.heading)
        self.assertRegex(m.group(1), A_RELEASE)
        return m.group(1)

    def while_newest(self):
        # By the heading, not by the version: two releases in the making
        # both carry the placeholder, and their headings differ by the date.
        if newest_section()[1].split("\n", 1)[0] != self.heading:
            self.skipTest("the tree is that of a later release than %s" % self.version())

    def test_the_heading(self):
        self.version()
        # A blank line before the heading, and before the next one.
        text = read(CHANGELOG)
        self.assertIn("\n\n%s\n\n" % self.heading, text)
        self.assertRegex(text, r"\n\n## v3\.4\.4 ")

    def test_the_commands_are_the_documented_blocks(self):
        upgrade = UPGRADE % {"version": self.version()}
        self.assertEqual(self.blocks, [
            upgrade, upgrade + " --pushgateway=on", VERIFY_NEXT,
            HEAD_POLICY_UPDATE, LOGIN_POLICY, LOGIN_ROLE_CLEANUP, ROLE_CHECK,
            PUSHGATEWAY_SWITCH, INSTALLED_RELEASE, GPGCHECK, PASSWORD_DELETE,
            REPLACED_IMAGES, PROVISIONING_ERRORS, PCS_SETTINGS, PCS_SETTINGS_CHECK,
            PASSWORD_PC, PASSWORD_PCS, OLD_IMAGES])

    def test_the_blocks_that_the_readme_also_prints_are_the_same(self):
        for block in (LOGIN_POLICY, PUSHGATEWAY_SWITCH, PASSWORD_DELETE, PCS_SETTINGS, PASSWORD_PC, PASSWORD_PCS):
            with self.subTest(block=block.split("\n")[0]):
                self.assertEqual(self.readme.count(block), 1)
                self.assertEqual(self.blocks.count(block), 1)
        # No block holds both `iam create-policy` and the word compute:
        # test_the_command_that_creates_the_policy would take it for the
        # queues' policy command.
        for block in self.blocks:
            self.assertFalse("iam create-policy" in block and "compute" in block, block)

    def test_the_notes_name_the_pinned_versions(self):
        self.while_newest()
        tags = pinned_tags()
        dcgm, _, exporter = tags["nvcr.io/nvidia/k8s/dcgm-exporter"].partition("-")
        compose = pinned_in_common_sh("COMPOSE_PLUGIN_VERSION")
        self.assertIn("Prometheus is %s, Grafana %s, the Pushgateway %s and dcgm-exporter %s."
                      % (tags["prom/prometheus"], tags["grafana/grafana"], tags["prom/pushgateway"], exporter),
                      self.prose)
        self.assertIn("**Component versions.** Prometheus %s (from v3.16.0), Grafana %s (from 13.3.2), the "
                      "Pushgateway %s (from v1.11.4), dcgm-exporter %s with DCGM %s (from 4.9.0 with DCGM 4.7.0), "
                      "and Docker Compose %s on Amazon Linux (from v5.8.0). node_exporter %s, nginx %s and "
                      "cloudwatch-exporter %s are unchanged, and now pinned by digest."
                      % (tags["prom/prometheus"], tags["grafana/grafana"], tags["prom/pushgateway"], exporter, dcgm,
                         compose, tags["quay.io/prometheus/node-exporter"], tags["nginx"][:-len("-alpine")],
                         tags["prom/cloudwatch-exporter"]), self.prose)

    def test_the_first_verify_command_lists_the_containers_and_their_pins(self):
        # The names that the notes give are the container names of
        # compose/head.yml, with the images that it pins.
        self.while_newest()
        head = read(os.path.join(q.REPO, "compose", "head.yml"))
        # Each service's container name with the image of the same service,
        # read line by line. One pattern for both, with the lines between
        # them skipped, could match a line in more than one way.
        containers, name = {}, None
        for line in head.split("\n"):
            m = re.match(r"    (container_name|image): (\S+)$", line)
            if not line.startswith("    "):
                name = None
            elif m and m.group(1) == "container_name":
                name = m.group(2)
            elif m and name:
                containers[name] = m.group(2)
                name = None
        self.assertEqual(sorted(containers), ["cloudwatch-exporter", "grafana", "nginx", "node-exporter",
                                              "prometheus", "pushgateway"])
        for name, image in containers.items():
            with self.subTest(container=name):
                self.assertIn("`%s %s@sha256:…`" % (name, image.split("@")[0]), self.prose)
        self.assertIn("With the Pushgateway on, also `pushgateway ", self.prose)
        # The installer asks Docker in the same way: without --no-trunc,
        # `docker ps` leaves the digests out.
        self.assertIn("docker ps -a --no-trunc --filter", read(COMMON_SH))

    def test_the_second_verify_command_counts_the_jobs_with_a_limit(self):
        self.assertIn("The second prints `1`, or `2` with Amazon RES discovery on", self.prose)
        for name, expected in (("prometheus.yml", 1), ("prometheus-pcs.yml", 1), ("prometheus-res.yml", 1)):
            with self.subTest(config=name):
                text = q.without_comments(read(os.path.join(q.PROMETHEUS, name)))
                self.assertEqual(text.count("sample_limit: 50000"), expected)
                self.assertEqual(text.count("body_size_limit: 10MB"), expected)

    def test_the_fifth_verify_command_prints_six_settings(self):
        self.assertIn("The fifth prints six lines", self.prose)
        pattern = re.search(r"grep -E '(\^GF_[^']+)'", VERIFY_NEXT).group(1)
        head = read(os.path.join(q.REPO, "compose", "head.yml"))
        settings = sorted(line for line in re.findall(r"^      - '(GF_[^']+)'$", head, re.M)
                          if re.search(pattern, line))
        self.assertEqual(settings, [
            "GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES=false", "GF_ANALYTICS_CHECK_FOR_UPDATES=false",
            "GF_ANALYTICS_REPORTING_ENABLED=false",
            "GF_PLUGINS_DISABLE_PLUGINS=grafana-advisor-app,grafana-exploretraces-app,grafana-lokiexplore-app,"
            "grafana-pyroscope-app",
            "GF_PLUGINS_PREINSTALL=grafana-metricsdrilldown-app@3.4.0", "GF_SECURITY_COOKIE_SECURE=true"])
        self.assertIn("`GF_PLUGINS_PREINSTALL=grafana-metricsdrilldown-app@3.4.0` and "
                      "`GF_SECURITY_COOKIE_SECURE=true`", self.prose)

    def test_the_other_verify_commands_name_what_the_scripts_write(self):
        # The sixth and the seventh: the key that install_nginx_tls
        # writes, the secrets directory and the one credentials file.
        self.assertIn('key="$1/ssl/nginx.key"', read(COMMON_SH))
        self.assertIn('SECRET_FILE="${SECRET_DIR}/admin-password"', read(PASSWORD_REFRESH))
        credentials = read(os.path.join(q.REPO, "custom-metrics", "refresh-ec2-credentials.sh"))
        self.assertIn('rm -f "${CREDS_DIR}/credentials"', credentials)
        self.assertIn("The seventh prints `process.json` and nothing else.", self.prose)
        # The third: the flag that takes the CORS header away.
        self.assertIn("      - '--web.cors.origin='\n", read(os.path.join(q.REPO, "compose", "head.yml")))
        # The fourth: nginx has the route only with the Pushgateway on.
        self.assertTrue(os.path.isfile(os.path.join(q.REPO, "nginx", "pushgateway.location")))
        self.assertIn("The fourth prints `404` with the Pushgateway off, and `200` with it on.", self.prose)

    def test_the_role_check_names_the_installers_parameters(self):
        for parameter in ("admin-password", "cognito"):
            self.assertIn("arn:aws:ssm:<region>:<account-id>:parameter/<platform>/<cluster>/grafana/%s" % parameter,
                          ROLE_CHECK)
        self.assertIn("with `parallelcluster/<cluster-name>` or `pcs/<cluster-id>` for `<platform>/<cluster>`",
                      self.prose)
        # The condition key of the Deny in both policies.
        for name in ("monitoring-head-node-policy.json", "monitoring-login-node-policy.json"):
            self.assertIn('"ssm:Overwrite": "true"', read(os.path.join(q.REPO, "iam", name)))

    def test_the_installed_release_is_the_first_release_heading_of_the_changelog(self):
        # post-install.sh unpacks the release's tree, this file included,
        # where the check reads it.
        pattern, path = re.search(r"^grep -m 1 '([^']+)' (\S+)$", INSTALLED_RELEASE).groups()
        post_install = read(POST_INSTALL)
        self.assertIn('MONITORING_DIR_NAME="aws-parallelcluster-monitoring"', post_install)
        self.assertIn('MONITORING_HOME="/opt/${MONITORING_DIR_NAME}"', post_install)
        self.assertIn('tar xzf "${TARBALL}" -C "${MONITORING_HOME}" --strip-components 1', post_install)
        self.assertEqual(path, "/opt/aws-parallelcluster-monitoring/CHANGELOG.md")
        self.assertIn("`## %s` and its date on a node that installed this release" % self.version(), self.prose)
        self.while_newest()
        self.assertEqual([line for line in read(CHANGELOG).split("\n") if re.search(pattern, line)][0], self.heading)

    def test_the_checks_under_fixed_name_what_the_stack_writes(self):
        # The replaced images: the two lines that remove_replaced_image
        # logs, with log's prefix, in the install log. That log also holds
        # the trace of the same calls, whose lines start with +.
        common = read(COMMON_SH)
        pattern, path = re.search(r"^sudo grep -E '([^']+)' (\S+)$", REPLACED_IMAGES).groups()
        self.assertIn('LOG_FILE="%s"' % path, read(POST_INSTALL))
        self.assertIn("log()  { printf '[monitoring-install] %s\\n' \"$*\"; }", common)
        for line in ("Removed image ${ref}, which this release no longer runs",
                     "Kept image ${ref}: in use or already removed"):
            with self.subTest(line=line):
                self.assertIn('log "%s"' % line, common)
                self.assertRegex("[monitoring-install] " + line, pattern)
                self.assertNotRegex("+ log '%s'" % line, pattern)
                self.assertIn("`[monitoring-install] %s`" % line.replace("${ref}", "<reference>"), self.prose)
        # Grafana's two messages: the check counts both, in the log of the
        # container that compose/head.yml names grafana.
        self.assertIn("    container_name: grafana\n", read(os.path.join(q.REPO, "compose", "head.yml")))
        counted = re.search(r"grep -c '([^']+)'$", PROVISIONING_ERRORS).group(1)
        for message in ("Failed to read plugin provisioning files from directory",
                        "can't read alerting provisioning files from directory"):
            with self.subTest(message=message):
                self.assertIn(counted, message)
                self.assertIn("`%s`" % message, self.prose)
        # The settings check reads the list that the settings command
        # reads, of the same cluster.
        for part in ("aws pcs get-cluster --region <region> --cluster-identifier <cluster-id> \\\n",
                     "--query 'cluster.slurmConfiguration.slurmCustomSettings' --output "):
            with self.subTest(part=part):
                self.assertIn(part, PCS_SETTINGS)
                self.assertIn(part, PCS_SETTINGS_CHECK)

    def test_the_section_has_the_subsections_of_a_release(self):
        # "Tests and CI" comes with the tests' own notes, when the section
        # takes them in.
        found = [name for name in re.findall(r"^### (.*)$", self.text, re.M) if name != "Tests and CI"]
        self.assertEqual(found, ["Security", "Fixed", "Changed", "Added", "Documentation", "Upgrade notes",
                                 "Validation"])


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


class InstallerOptionsDocsTest(unittest.TestCase):

    def test_every_option_has_a_row_in_the_readme(self):
        # The options as post-install.sh lists them for an unknown one.
        messages = re.findall(r"Options: (--role login\|compute, [^\"]*)\"", read(POST_INSTALL))
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[0], messages[1])
        options = messages[0].split(", ")
        self.assertEqual(options[:4], ["--role login|compute", "--compute-failure=continue",
                                       "--prometheus-retention-size=SIZE", "--offline"])
        self.assertEqual(len(options), 10)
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

    def test_the_check_says_why_a_down_line_is_there(self):
        # Both platforms' configurations discover port 9400 of every
        # compute node, where only a node with a GPU runs an exporter: the
        # third command of the check counts the others as down.
        for name in q.CONFIGS:
            with self.subTest(config=name):
                self.assertEqual(q.without_comments(read(os.path.join(q.PROMETHEUS, name))).count("port: 9400\n"), 1)
        text = " ".join(section(read(README), "Clusters behind a proxy").split())
        self.assertIn('A `"health":"down"` line is there on every cluster that has a compute node without a GPU: '
                      "port 9400 of each compute node is a target, and only a GPU node answers there.", text)

    def test_the_proxy_section_says_why_cluster_logs_can_stay_empty(self):
        # The dashboard reads CloudWatch Logs, which ParallelCluster's own
        # agent fills. The saved proxy reaches the stack, not that agent.
        dashboard = read(os.path.join(q.REPO, "grafana", "dashboards", "pcluster", "logs.json"))
        self.assertIn('"logGroups": [{ "arn": "__LOG_GROUP_ARN__", "name": "__LOG_GROUP_NAME__" }]', dashboard)
        text = " ".join(section(read(README), "Clusters behind a proxy").split())
        self.assertIn("On ParallelCluster, the Cluster Logs dashboard reads the log groups that ParallelCluster's "
                      "own CloudWatch agent fills. In our tests with ParallelCluster 3.16.3 that agent didn't use "
                      "the cluster's proxy. So behind a proxy the dashboard stays empty unless the VPC has an "
                      "endpoint for CloudWatch Logs, while Grafana's own queries go through the proxy.", text)

    def test_the_two_commands_for_a_running_node_name_the_environment_on_a_desktop(self):
        # installer/install.sh, which both commands run, knows a desktop by
        # RES_ENVIRONMENT_NAME, or by an instance tag that the launch
        # templates of Amazon RES don't give. Nothing is saved for a
        # desktop, as the identity of an AWS PCS node is. Without the
        # variable the installer ends there, after it took the proxy.
        platform = read(os.path.join(q.REPO, "installer", "platform", "platform.sh"))
        detect = shell_function(platform, "detect_platform")
        self.assertIn('if [[ -n "${RES_ENVIRONMENT_NAME:-}" ]] || [[ -n "$(imds_res_environment_name)" ]]; then',
                      detect)
        self.assertIn('die "Cannot detect platform: ', detect)
        install = read(INSTALL_SH)
        self.assertLess(install.index("\nmonitoring_proxy\n"), install.index("\ndetect_platform\n"))
        text = section(read(README), "Clusters behind a proxy")
        blocks = fenced_blocks(text)
        for block in (PROXY_SET, PROXY_OFF, PROXY_SET_RES, PROXY_OFF_RES):
            with self.subTest(block=block.split("\n")[-1]):
                self.assertEqual(blocks.count(block), 1)
        # The desktop's commands come after the node's, with the reason.
        self.assertLess(text.index(PROXY_OFF), text.index(PROXY_SET_RES))
        between = " ".join(text[text.index(PROXY_OFF) + len(PROXY_OFF):text.index(PROXY_SET_RES)].split())
        self.assertIn("On an [Amazon RES desktop](#2-run-the-exporters-on-the-res-desktops), name the environment "
                      "in both", between)
        self.assertIn("end with `Cannot detect platform` and exit status 1", between)
        # The placeholder is the one of the desktop's install command.
        self.assertIn('    %s bash "${tmp}" %s' % (RES_NAME, example_version()),
                      section(read(README), "2. Run the exporters on the RES desktops"))

    def test_the_docs_say_where_a_failed_install_shows_with_a_pcs_launch_template(self):
        # AWS PCS doesn't act on the exit status of a user data script, and
        # its bootstrap sends the script's output to its own log and to the
        # journal. The alert that names such a node is the one for a compute
        # node whose node_exporter doesn't answer.
        rules = read(os.path.join(q.PROMETHEUS, "rules", "monitoring-health.yml"))
        self.assertIn("      - alert: ComputeNodeNotMonitored\n"
                      '        expr: up{job="ec2_instances", instance_name="Compute", instance=~".+:9100"} == 0\n'
                      "        for: 15m\n", rules)
        failed = " ".join(section(read(README), "Failed installs on compute nodes").split())
        note = " ".join(list_item(release_notes(), "Three installs fail that ended with `Done.` before,").split())
        for name, text in (("README.md", failed), ("the upgrade note", note)):
            with self.subTest(doc=name):
                self.assertIn("AWS PCS doesn't act on", text)
                self.assertIn("`cloud-init status --long` names the failed `scripts-user` module", text)
                self.assertIn("`/var/log/amazon/pcs/bootstrap.log` and in `journalctl -t user-data`", text)
                self.assertIn("port 9100 target is down", text)
                self.assertRegex(text, r"`ComputeNodeNotMonitored` names the node after 15 minutes")
        # A node of a PCS node group, and one launched outside PCS.
        check = " ".join(release_notes().split())
        for text in (failed, check):
            self.assertRegex(text, r"[Oo]n a node launched outside PCS (it is )?in `/var/log/cloud-init-output.log`")
        self.assertNotIn("With PCS user data, that output is in the node's `/var/log/cloud-init-output.log`", failed)
        self.assertNotIn("so the platform shows it", failed)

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
                      "the sign-in's requests to the user pool's domain",
                      "the one download of its own, from `grafana.com` and `storage.googleapis.com`",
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

    def test_cloudwatch_exporter_uses_the_proxy_whatever_no_proxy_says(self):
        # Measured with NO_PROXY=.amazonaws.com: the exporter's calls went
        # through the proxy all the same. So a proxy that leaves the AWS
        # endpoints to a VPC endpoint must still allow CloudWatch's.
        rows = [line for line in section(read(README), "Clusters behind a proxy").split("\n")
                if line.startswith("| cloudwatch-exporter |")]
        self.assertEqual(len(rows), 1)
        self.assertIn("It sends them through the proxy whatever `NO_PROXY` says, so the proxy must allow "
                      "`monitoring.<region>.amazonaws.com`", rows[0])
        head = read(HEAD_YML)
        service = head[head.index("\n  cloudwatch-exporter:\n"):]
        comment = " ".join(line.strip().lstrip("# ") for line in service.split("\n") if line.strip().startswith("#"))
        self.assertIn("the proxy must allow monitoring.<region>.amazonaws.com whatever NO_PROXY says", comment)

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
        # Three hosts that Grafana asks and that the stack doesn't need:
        # the sentence after the table names them, so that a host in a
        # proxy's log is either in the table or here. Two are for the one
        # app that Grafana downloads by itself, at its first start.
        words = paragraph(text, "Grafana also asks three hosts")
        self.assertIn("an allow list can leave them out", words)
        self.assertIn("it downloads the Metrics Drilldown app from `grafana.com` and `storage.googleapis.com`", words)
        self.assertIn("`oam.<region>.amazonaws.com`", words)
        head = read(HEAD_YML)
        self.assertIn("\n      - 'GF_PLUGINS_PREINSTALL=grafana-metricsdrilldown-app@", head)
        for setting in ("GF_ANALYTICS_REPORTING_ENABLED=false", "GF_ANALYTICS_CHECK_FOR_UPDATES=false",
                        "GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES=false", "GF_PLUGINS_PREINSTALL_AUTO_UPDATE=false"):
            with self.subTest(setting=setting):
                self.assertIn("\n      - '%s'\n" % setting, head)
        self.assertNotIn("for newer versions", words)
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
        for block in (MEMORY_SET, MEMORY_CHECK, PROXY_CHECK, PROXY_SET, PROXY_OFF, PROXY_SET_RES, PROXY_OFF_RES,
                      IMDS_CHECK, IMDS_OFF, GPU_CHECK, VERSIONS, IPV6_CHECK):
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

    def test_the_third_verify_command_counts_the_discoveries_of_each_platform(self):
        # prometheus.yml, of a ParallelCluster head node, has the two
        # discoveries of the compute fleet and the head node's own. The
        # installer adds the two of prometheus-res.yml with Amazon RES
        # discovery on.
        prose = " ".join(release_notes().split())
        self.assertIn("`3 refresh_interval: 1m` on a ParallelCluster head node and `2 refresh_interval: 1m` on an "
                      "AWS PCS login node, and two more with Amazon RES discovery on", prose)
        for name, count in (("prometheus.yml", 3), ("prometheus-pcs.yml", 2), ("prometheus-res.yml", 2)):
            with self.subTest(config=name):
                config = q.without_comments(read(os.path.join(q.PROMETHEUS, name)))
                self.assertEqual(config.count("refresh_interval: 60s"), count)
                self.assertEqual(config.count("refresh_interval:"), count)


class RetriedDownloadsDocsTest(unittest.TestCase):
    """The downloads that the docs say are tried again, against the calls of
    download."""

    # A word of a call's two arguments, and what the docs call the file. The
    # Compose plugin goes to a temporary file next to its place, which gets
    # the plugin's name once its checksum matches.
    CALLS = (("${TARBALL}", "the monitoring tree"),
             ("${url} ${tmp}", "the Docker Compose plugin"),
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

    def test_the_upgrade_note_says_how_the_key_is_fetched(self):
        # Both Enterprise Linux scripts download Docker's key with download
        # and import the file, and stop when either fails. No script turns
        # the signature check off: v3.4.5 took that out of the script of
        # Enterprise Linux 9, and its notes say so. This release's note
        # says what it changes: who fetches the key, and how often.
        scripts = dict((name, read(os.path.join(OS_SCRIPTS, name))) for name in ("rhel9.sh", "rhel10.sh"))
        for name in sorted(scripts):
            with self.subTest(script=name):
                self.assertIn('    die "Could not download Docker\'s GPG key from ', scripts[name])
                self.assertIn('rpm --import "${docker_key_dir}/docker.gpg"', scripts[name])
                self.assertNotIn("rpm --import https://", scripts[name])
                self.assertNotIn("gpgcheck=0", scripts[name])
        notes = " ".join(read(CHANGELOG).split())
        self.assertEqual(notes.count("**On Enterprise Linux 9 and 10, the key of Docker's repository is downloaded "
                                     "with four attempts,** and imported from the downloaded file. v3.4.5 and v3.5 "
                                     "let `rpm` fetch the key, three times on Enterprise Linux 9 and once on "
                                     "Enterprise Linux 10. A key that can't be downloaded or imported stops the "
                                     "install, as in those two releases, now with"), 1)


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
        self.assertEqual(len(self.titles), 11)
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

    def test_the_upgrade_note_says_what_the_role_none_leaves_on_the_node(self):
        # post-install.sh has unpacked the tree by then, and the platform
        # module has saved the node's identity, with its role.
        self.assertIn('\nMONITORING_DIR_NAME="aws-parallelcluster-monitoring"\n', read(POST_INSTALL))
        self.assertIn('\nMONITORING_HOME="/opt/${MONITORING_DIR_NAME}"\n', read(POST_INSTALL))
        self.assertIn('\nPCS_NODE_ENV_FILE="/etc/aws-parallelcluster-monitoring/pcs-node.env"\n',
                      read(os.path.join(q.REPO, "installer", "platform", "platform.sh")))
        note = " ".join(list_item(release_notes(), "`monitoring-role=none` installs nothing,").split())
        self.assertIn("The node keeps the downloaded tree in `/opt/aws-parallelcluster-monitoring`, and "
                      "`/etc/aws-parallelcluster-monitoring/pcs-node.env`, which records the role.", note)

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

    def test_the_notes_say_what_the_job_panels_read_before_the_fix_for_ipv6_networking(self):
        # Up to v3.4.5 the four job panels filled a 0 whenever their query
        # returned nothing. v3.5 fills it only while a Slurm source answers,
        # as its own notes say: without one, the panels read "No data".
        self.assertIn('without a Slurm source, the Slurm stats read "No data" and not 0.',
                      " ".join(section(read(CHANGELOG), "v3.5 — 2026-12-20").split()))
        with self.subTest(place="the entry of Fixed"):
            entry = self.entry("On AWS PCS with IPv6 networking, Prometheus scraped the wrong host")
            self.assertIn("While jobs ran, Cluster Summary **Jobs Running** and **Jobs Pending** and Slurm Detail "
                          '**Total Running Now** and **Total Pending Now** read 0 up to v3.4.5, and "No data" on '
                          "v3.5, next to the right node counts", entry)
        with self.subTest(place="the upgrade note"):
            note = list_item(release_notes(), "AWS PCS clusters with IPv6 networking get their Slurm panels:")
            self.assertIn('the job panels showed "No data" on v3.5, and 0 up to v3.4.5.', " ".join(note.split()))
        with self.subTest(place="the README's table of the installs that now fail"):
            rows = [line for line in section(read(README), "Failed installs on compute nodes").split("\n")
                    if line.startswith("| `The PCS API gave no address for the Slurm controller of cluster ")]
            self.assertEqual(len(rows), 1)
            self.assertIn('and the job panels read "No data" on v3.5, and 0 up to v3.4.5 |', rows[0])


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
        check = lines.index('containers_stay_up monitoring-head 10 "${not_checked}" \\')
        self.assertLess(lines.index("-p monitoring-head up -d"), check)
        for step in ('install_slurm_snapshot "${snapshot_source}"', "install_efa_collector", "install_slurm_exporter",
                     "install_cost_collector", "reload_prometheus_load_rules"):
            with self.subTest(step=step):
                self.assertLess(check, lines.index(step))
        note = " ".join(list_item(release_notes(), "Three installs fail that ended with `Done.` before,").split())
        self.assertIn("Until that run succeeds, the node is between two releases: its containers and their "
                      "configuration are this release's, and the Slurm snapshot, the collectors and their units "
                      "are still those of the release that it had.", note)


class RecreatedContainersNoteTest(unittest.TestCase):
    """Which containers an upgrade to the installer release recreates.
    Compose recreates a container when the definition of its service
    changes. This release changes compose/head.yml in two ways: Prometheus
    gets a memory limit, and three services read the file with the saved
    proxy, which the installer creates empty on a node without a proxy."""

    def services_with(self, words):
        """The services of compose/head.yml whose definition has these words."""
        text = "\n" + q.without_comments(read(HEAD_YML))
        services = text[text.index("\nservices:\n") + len("\nservices:\n"):text.index("\nvolumes:\n")]
        parts = re.split(r"^  ([A-Za-z0-9_-]+):\n", services, flags=re.M)
        return sorted(name for name, block in zip(parts[1::2], parts[2::2]) if words in block)

    def test_the_notes_say_which_containers_the_upgrade_recreates(self):
        self.assertEqual(self.services_with("\n    mem_limit: __PROMETHEUS_MEMORY_LIMIT__\n"), ["prometheus"])
        self.assertEqual(self.services_with("\n      - '/etc/aws-parallelcluster-monitoring/proxy.env'\n"),
                         ["cloudwatch-exporter", "grafana", "prometheus"])
        self.assertIn('install -m 0644 /dev/null "${MONITORING_ETC_DIR}/proxy.env" \\\n', read(INSTALL_SH))
        notes = release_notes()
        prose = " ".join(notes.split())
        # The summary, the entry of the upgrade command, and the upgrade note.
        self.assertIn("Read the Upgrade notes first: the upgrade recreates the Prometheus container, puts Prometheus "
                      "under its limit,", prose)
        self.assertIn("From v3.5, it recreates the `prometheus` container, once, and no other. A run that saves a "
                      "proxy also recreates `grafana` and `cloudwatch-exporter`: see Upgrade notes for what users "
                      "see meanwhile.", prose)
        note = " ".join(list_item(notes, "The upgrade recreates the `prometheus` container,").split())
        self.assertIn("once, because its definition gets the memory limit.", note)
        self.assertIn("On a node without a proxy, every other container keeps running: the file with the saved "
                      "proxy, which `prometheus`, `grafana` and `cloudwatch-exporter` read from this release on, is "
                      "empty there and changes no container. A run that saves a proxy, or another one than the node "
                      "had, recreates these three: Grafana doesn't answer for some seconds, and `/grafana/` returns "
                      "502 meanwhile.", note)
        self.assertIn("This is the upgrade from v3.5.", note)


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

    def test_the_readme_names_ec2_instance_connect_among_what_stops(self):
        # The rule rejects the requests of every account but root, so also
        # those of the account that EC2 Instance Connect reads a sign-in's
        # key as.
        rule = read(os.path.join(q.REPO, "custom-metrics", "imds-root-only.sh"))
        self.assertIn("-m owner '!' --uid-owner 0 -j REJECT; }", rule)
        text = " ".join(section(read(README), "3. IAM instance profile permissions").split())
        self.assertIn("- **What stops:**", text)
        self.assertIn("A service of the AMI that runs as another user and needs the role or the metadata service "
                      "stops working too. EC2 Instance Connect is such a service: it asks the metadata service for "
                      "the key of a sign-in as the account `ec2-instance-connect`, whose requests then get no "
                      "answer. Before you turn the option on, have another way in: a key in `authorized_keys`, or "
                      "Session Manager.", text)
        # No run made a sign-in with it under the rule.
        self.assertIn("a sign-in with EC2 Instance Connect under it", " ".join(release_notes().split()))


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
        self.assertIn('containers_stay_up monitoring-head 10 "${not_checked}" \\\n', read(INSTALL_SH))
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
        steps = [lines.index("wait_for_prometheus"),
                 lines.index('containers_stay_up monitoring-head 10 "${not_checked}" \\'),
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
        # One of them doesn't end the install: a Prometheus that Docker
        # started again has loaded the new configuration at its start. Its
        # line is a warning, in place of the line about a reload.
        warnings = re.findall(r'^ +warn "(Docker started Prometheus again during the reload: [^\n]*)"$',
                              shell_function(self.common, "reload_prometheus_load_rules"), re.M)
        self.assertEqual(len(warnings), 1)
        said, _, ending = warnings[0].partition("$(")
        self.assertEqual(ending, 'prometheus_restarted_hint "${restarts}")')
        self.assertIn("that line is a warning in place of `Prometheus reloaded its configuration (SIGHUP), without "
                      "a restart`: `%s; %s`" % (said, self.hint), text)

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
        self.assertIn("**Or follow the newest release, with `latest`.**", text)
        self.assertIn("Each node then installs the release that "
                      "<https://github.com/aws-samples/aws-parallelcluster-monitoring/releases/latest> points to when "
                      "the node boots.", text)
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

    def test_the_readme_and_the_upgrade_note_say_what_the_version_unknown_means(self):
        # The installer reports unknown for a tree without the file that
        # this release's post-install.sh writes, and without an AMI's
        # marker: a copy of post-install.sh from an earlier release leaves
        # such a tree, whatever it installs.
        function = shell_function(read(COMMON_SH), "installed_ref")
        self.assertIn('local recorded="${MONITORING_HOME}/.installed-ref" marker="${MONITORING_HOME}/.ami-bake"',
                      function)
        self.assertIn("    else\n        echo unknown\n        return 0\n", function)
        self.assertIn('printf \'%s\\n\' "${REF}" > "${MONITORING_HOME}/.installed-ref"', read(POST_INSTALL))
        text = " ".join(section(read(README), "Installed versions").split())
        self.assertIn("A node reports the version `unknown` when a `post-install.sh` of a release before v3.6 put "
                      "the tree there. Such a copy records no version, also when its argument installs v3.6 or a "
                      "later release.", text)
        self.assertIn("a copy of `post-install.sh` in Amazon S3", text)
        self.assertIn("a `Script` URL of a cluster configuration that names an earlier tag while `Args` name "
                      "`latest` or a later version", text)
        self.assertIn("- **Compute nodes that report `unknown`.**", text)
        self.assertIn("Replacing such a node, or running the same copy of `post-install.sh` on it again, gives "
                      "`unknown` again. It clears when the nodes boot with the `post-install.sh` of the release "
                      "that they install: a new copy in Amazon S3, or a `Script` URL that names that release.", text)
        note = " ".join(list_item(release_notes(), "A new alert, `MonitoringVersionSkew`.").split())
        self.assertIn("Compute nodes that install this release with a copy of `post-install.sh` from an earlier "
                      "one, as a copy in Amazon S3 or a `Script` URL that names an earlier tag, report the version "
                      "`unknown`, and the alert lists them until that copy or URL is this release's "
                      "([Installed versions](README.md#installed-versions)).", note)

    def test_the_upgrade_note_says_what_queues_with_latest_get_after_the_next_release(self):
        note = " ".join(list_item(release_notes(), "A new alert, `MonitoringVersionSkew`.").split())
        self.assertIn("on a newer release than the head or login node", note)
        self.assertIn("until the head or login node is upgraded", note)


class Ipv6AccessDocsTest(unittest.TestCase):
    """nginx answers on port 443 over IPv4 and over IPv6. Up to v3.5 it
    answered there over IPv4 only, and the docs said so. They now say whom
    to admit over IPv6, and the release notes what the upgrade does."""

    def docs(self):
        """The docs without the CHANGELOG, whose Validation subsections keep
        what a validated commit served."""
        return [(name, text) for name, text in docs_in_scope() if not name.startswith("CHANGELOG.md")]

    def test_nginx_listens_on_port_443_of_both_address_families(self):
        self.assertIn("\n  listen 443 ssl;\n  listen [::]:443 ssl;\n", read(NGINX_CONF))

    def test_no_doc_gives_https_as_ipv4_only(self):
        # Up to v3.5 the README said twice that nginx serves HTTPS on IPv4
        # only.
        for name, text in self.docs():
            with self.subTest(doc=name):
                self.assertNotIn("HTTPS on IPv4 only", " ".join(text.split()))
        # The release notes no longer leave it for a later release.
        self.assertNotIn("IPv6", section(release_notes(), "Left for later releases"))

    def test_a_section_that_names_every_ipv4_address_names_every_ipv6_address(self):
        # A warning against 0.0.0.0/0 on a port that nginx serves leaves a
        # node open to IPv6 clients unless it names ::/0 as well.
        found = 0
        for name, text in self.docs():
            lines = text.split("\n")
            marks = [line for line, _, _ in headings(text)] + [len(lines)]
            for start, end in zip(marks, marks[1:]):
                part = "\n".join(lines[start:end])
                if "0.0.0.0/0" in part:
                    found += 1
                    with self.subTest(doc=name, section=lines[start]):
                        self.assertIn("::/0", part)
        self.assertGreaterEqual(found, 4)

    def test_access_grafana_says_whom_to_admit_over_ipv6(self):
        text = " ".join(section(read(README), "Access Grafana").split())
        self.assertIn("add a rule for port 443 from your own IPv6 address range, such as `2001:db8::/48`, and "
                      "put the address in brackets:", text)
        self.assertIn("Never admit every address on port 443 of the node, `0.0.0.0/0` or `::/0`.", text)
        self.assertIn("For access from the internet, follow [docs/public-access.md](docs/public-access.md), which "
                      "puts a gate in front of Grafana first.", text)
        self.assertIn("It prints `200` and `401`: the landing page, and Grafana's API, which answers only after a "
                      "sign-in.", text)

    def test_the_public_access_guide_keeps_ipv6_clients_behind_the_gate(self):
        guide = read(PUBLIC_ACCESS_DOC)
        prose = " ".join(guide.split())
        self.assertIn("and from no other address outside the VPC, over IPv4 or over IPv6.", prose)
        self.assertIn("not from `0.0.0.0/0` and not from `::/0`", prose)
        self.assertEqual(fenced_blocks(guide).count(IPV6_GATE_CHECK), 1)
        self.assertIn("It must print `000`.", prose)

    def test_the_release_notes_print_the_readmes_check(self):
        entry = list_item(section(release_notes(), "Fixed"), "nginx didn't answer HTTPS over IPv6.")
        self.assertEqual(fenced_blocks(entry), [IPV6_CHECK])
        self.assertIn("It prints `200` and `401`", " ".join(entry.split()))

    def test_the_upgrade_note_says_whom_the_listener_admits_and_what_the_upgrade_restarts(self):
        notes = release_notes()
        self.assertIn("It also makes nginx listen on port 443 over IPv6: look at the IPv6 rules of the node's "
                      "security groups before you upgrade.", " ".join(notes.split()))
        note = " ".join(list_item(notes, "nginx listens on port 443 over IPv6,").split())
        self.assertIn("keep port 443 to the address ranges that your users come from, and remove a rule that admits "
                      "`::/0` on it.", note)
        self.assertIn("The upgrade reloads nginx, as every run of the installer does. It recreates and restarts no "
                      "container for the listener,", note)
        # The listener is a line of a file in the directory that the nginx
        # container mounts, which the installer's reload reads. Compose
        # recreates a container when the definition of its service changes,
        # and that definition names no port.
        nginx = service_block(read(HEAD_YML), "nginx")
        self.assertIn("      - '__MONITORING_HOME__/nginx/conf.d:/etc/nginx/conf.d/'\n", nginx)
        self.assertNotIn("443", nginx)
        self.assertNotIn("ports:", nginx)
        self.assertEqual([line.strip() for line in read(INSTALL_SH).split("\n")].count("reload_nginx"), 1)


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


class ProfilingPanelsDocsTest(unittest.TestCase):
    """A GPU node with --no-gpu-profiling serves no DCGM_FI_PROF_* series,
    so the panels of GPU Node Details that read only those names have
    nothing to show for it. The README names them by their titles in the
    dashboard of this tree, and the release notes give their number."""

    NUMBERS = "zero one two three four five six seven eight nine ten eleven twelve".split()

    def profiling_panels(self):
        """(the titles of the panels whose every query reads only profiling
        metrics, the titles of those that read them next to other metrics)."""
        with open(os.path.join(q.REPO, "grafana", "dashboards", "gpu.json"), encoding="utf-8") as f:
            dashboard = json.load(f)
        self.assertEqual(dashboard["title"], "GPU Node Details")
        only, mixed = [], []
        for panel in q.walk_panels(dashboard["panels"]):
            exprs = " ".join(target.get("expr") or "" for target in panel.get("targets") or [])
            names = set(re.findall(r"\bDCGM_[A-Z0-9_]+", exprs))
            profiling = set(name for name in names if name.startswith("DCGM_FI_PROF_"))
            if profiling:
                (only if profiling == names else mixed).append(panel["title"])
        return only, mixed

    def test_the_readme_names_the_panels_that_read_only_the_profiling_metrics(self):
        only, mixed = self.profiling_panels()
        # A panel that read a profiling metric next to another one would
        # lose a part of its series, and the README's sentence would not
        # cover it.
        self.assertEqual(mixed, [])
        self.assertEqual(len(only), len(set(only)))
        text = " ".join(section(read(README), "NVIDIA profilers on GPU nodes").split())
        m = re.search(r"for those nodes, the (\w+) panels of GPU Node Details that show these metrics stay empty: "
                      r"(.+?)\. Every other GPU metric is collected as before\.", text)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), self.NUMBERS[len(only)])
        self.assertEqual(sorted(re.findall(r"\*\*(.+?)\*\*", m.group(2))), sorted(only))
        # The release notes give the number, without the titles.
        note = " ".join(list_item(section(release_notes(), "Added"), "`--no-gpu-profiling`,").split())
        self.assertIn("%s panels of GPU Node Details then stay empty for those nodes."
                      % self.NUMBERS[len(only)].capitalize(), note)


class ValidationNotesTest(unittest.TestCase):
    """Published notes stay as they are. So the Validation subsection of
    the release notes names what a validation round found as corrected, and
    nothing as still to be corrected. And what a round's record says the
    release doesn't have is what the release doesn't have."""

    def test_the_notes_dont_list_https_over_ipv6_among_what_the_release_doesnt_have(self):
        # The second round ran on a build whose nginx answered HTTPS over
        # IPv4 only, and its list of what was not validated live had "HTTPS
        # over IPv6, which this release doesn't have". The release has it
        # since (Ipv6AccessDocsTest). A merge of the two lines of work keeps
        # that item without a conflict.
        self.assertNotIn("HTTPS over IPv6, which this release doesn't have", " ".join(release_notes().split()))

    def test_what_a_round_found_is_corrected(self):
        text = " ".join(section(release_notes(), "Validation").split())
        self.assertNotIn("not corrected", text)
        # A count, in words or in digits: a round that found none has
        # nothing to correct.
        found = re.findall(r"The \w+ round found (?:one (?:defect|error)|(?:two|three|four|five|six|seven|eight|nine|"
                           r"ten|[0-9]+) (?:defects|errors))[^.]*\.", text)
        self.assertGreaterEqual(len(found), 2)
        for sentence in found:
            with self.subTest(sentence=sentence):
                self.assertRegex(sentence, r", which (?:is|are) corrected")


# The CVEs whose fixes Grafana's release notes of 13.3.4 list, each with its
# advisory in the GitHub Advisory Database. CVE-2026-121466 has none: on
# 2026-12-29 no public source described it.
GRAFANA_CVES = (
    ("CVE-2026-110329", "GHSA-45pj-gpcj-x6qv"),
    ("CVE-2026-111023", "GHSA-2pj3-h4cg-px45"),
    ("CVE-2026-119063", "GHSA-52rg-vrgj-r6f8"),
    ("CVE-2026-121466", None),
    ("CVE-2026-130388", "GHSA-wp7m-p368-443c"),
    ("CVE-2026-130389", "GHSA-4vc6-xw6h-99wx"),
    ("CVE-2026-130404", "GHSA-c26m-9q2v-wfc2"),
    ("CVE-2026-142621", "GHSA-cjcv-9hx2-4gv2"),
)
# The Grafana that v3.4.5 to v3.6 install, which the upgrade replaces.
PREVIOUS_GRAFANA = "grafana/grafana:13.3.3@sha256:0446304a3080a17bd1a795e37471547791d04ca3a72f40279013202e04a61e64"
# The SHA-256 of v3.6's compose/head.yml without the line of the grafana
# image: the lines split on \n, every line that starts with
# "    image: grafana/grafana:" dropped, the others joined with \n.
V36_HEAD_WITHOUT_GRAFANA_IMAGE = "0798155e65607a55484e09b591d258e788804e285cb3950be6b9f68b52be1cf6"
# The commands of the notes of that release, in the order of its section.
VERIFY_GRAFANA = "\n".join([
    "sudo docker ps --no-trunc --format '{{.Names}} {{.Image}}' | grep '^grafana '",
    "curl -sk --noproxy '*' https://127.0.0.1/grafana/api/health | grep '\"version\"'",
    REPLACED_IMAGES])
SQL_OFF = r"""grep -q 'GF_FEATURE_TOGGLES_sqlExpressions' /opt/aws-parallelcluster-monitoring/compose/head.yml ||
    sudo sed -i "/^      - 'GF_SECURITY_ADMIN_PASSWORD__FILE=/a\      - 'GF_FEATURE_TOGGLES_sqlExpressions=false'" /opt/aws-parallelcluster-monitoring/compose/head.yml
sudo docker compose -f /opt/aws-parallelcluster-monitoring/compose/head.yml -p monitoring-head up -d grafana"""
SQL_CHECK = "sudo docker logs grafana 2>&1 | grep -o 'sqlExpressions=[a-z]*' | tail -n 1"
# The command of the Known issues entry: UPGRADE with the installer started
# in a transient systemd unit, whose processes don't carry the AppArmor
# label of the SSM agent's snap.
UPGRADE_FROM_A_UNIT = """tmp="$(mktemp)" &&
    curl -fsSL https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/%(version)s/post-install.sh -o "${tmp}" &&
    sudo systemd-run --quiet --wait --pipe --collect bash "${tmp}" %(version)s"""


def grafana_security_release():
    """(version, text) of the CHANGELOG section of the release that moved
    Grafana to 13.3.4: the one section with an entry for CVE-2026-142621
    under Security."""
    lines = read(CHANGELOG).split("\n")
    starts = [i for i, line in enumerate(lines) if line.startswith("## ")] + [len(lines)]
    found = []
    for start, end in zip(starts, starts[1:]):
        text = "\n".join(lines[start:end])
        m = re.match(r"## (v\S+) ", lines[start])
        if m and "Security" in [title for _, level, title in headings(text) if level == 3] \
                and re.search(r"^- \*\*CVE-2026-142621\b", section(text, "Security"), re.M):
            found.append((m.group(1), text))
    if len(found) != 1:
        raise AssertionError("%d sections of CHANGELOG.md have an entry for CVE-2026-142621 under Security"
                             % len(found))
    return found[0]


class GrafanaSecurityNotesTest(unittest.TestCase):
    """The notes of the release that moved Grafana from 13.3.3 to 13.3.4,
    whose release notes list the fixes of eight CVEs. Each CVE has an
    entry: what it is, whether this stack is affected in a default
    install, with Cognito sign-in and behind the load balancer of
    docs/public-access.md, the affected releases and the sources, or that
    no public source describes it. The commands are the notes' blocks, and
    what the notes say of the upgrade and of the manual fix follows from
    the configuration. The notes have a Known issues subsection, for an
    issue of earlier releases that the upgrade meets on Ubuntu, with a
    command of its own, and a Validation subsection. What they say of the
    pin and of the installer is checked while that release is the newest
    one."""

    def setUp(self):
        self.version, self.text = grafana_security_release()
        self.heading = self.text.split("\n", 1)[0]
        self.prose = " ".join(self.text.split())

    def while_newest(self):
        # By the heading, as NextReleaseNotesTest does.
        if newest_section()[1].split("\n", 1)[0] != self.heading:
            self.skipTest("the tree is that of a later release than %s" % self.version)

    def entry(self, cve):
        """The item of the Security subsection that starts with the CVE, up
        to the next item."""
        lines = section(self.text, "Security").split("\n")
        starts = [i for i, line in enumerate(lines) if re.match(r"- \*\*%s\b" % re.escape(cve), line)]
        self.assertEqual(len(starts), 1, cve)
        end = starts[0] + 1
        while end < len(lines) and (lines[end].startswith(" ") or not lines[end]):
            end += 1
        return "\n".join(lines[starts[0]:end])

    def sub_item(self, entry, lead):
        """A sub-item of an entry, on one line."""
        nested = "\n".join(line[2:] if line.startswith("  ") else line for line in entry.split("\n")[1:])
        return " ".join(list_item(nested, lead).split())

    def test_the_heading(self):
        # The date is a placeholder until the release is published.
        m = re.match(r"## (\S+) — (?:\d{4}-\d{2}-\d{2}|YYYY-MM-DD)$", self.heading)
        self.assertIsNotNone(m, self.heading)
        self.assertRegex(m.group(1), A_RELEASE)
        # A blank line before the heading, and before the next one.
        self.assertIn("\n\n%s\n\n" % self.heading, read(CHANGELOG))
        self.assertTrue(self.text.endswith("\n"))

    def subsections(self):
        return [title for _, level, title in headings(self.text) if level == 3]

    def test_the_subsections(self):
        # After the four: Known issues, for an issue of earlier releases that
        # the upgrade meets, and Validation, which ends with what was not
        # validated live.
        self.assertEqual(self.subsections(), ["Security", "Changed", "Tests and CI", "Upgrade notes",
                                              "Known issues", "Validation"])
        validation = section(self.text, "Validation")
        self.assertIn("\n\nNot validated live:", validation)
        self.assertTrue(validation.rstrip("\n").split("\n\n")[-1].startswith("Not validated live:"))

    def test_the_commands_are_the_documented_blocks(self):
        upgrade = UPGRADE % {"version": self.version}
        commands = [upgrade, VERIFY_GRAFANA, SQL_OFF, SQL_CHECK]
        self.assertEqual(fenced_blocks(section(self.text, "Security")), commands)
        self.assertEqual(fenced_blocks(self.entry("CVE-2026-142621")), [SQL_OFF, SQL_CHECK])
        # The known issue prints one command of its own: the upgrade command
        # with the installer in a transient systemd unit. No other
        # subsection prints one.
        unit = UPGRADE_FROM_A_UNIT % {"version": self.version}
        self.assertEqual(unit.split("\n")[:2], upgrade.split("\n")[:2])
        self.assertEqual(unit.split("\n")[2:], [upgrade.split("\n")[2].replace(
            "sudo bash ", "sudo systemd-run --quiet --wait --pipe --collect bash ")])
        self.assertEqual(fenced_blocks(section(self.text, "Known issues")), [unit])
        self.assertEqual(fenced_blocks(self.text), commands + [unit])

    def test_each_cve_has_an_entry_with_its_sources(self):
        security = section(self.text, "Security")
        # In the order of their numbers, and no other.
        self.assertEqual(re.findall(r"^- \*\*(CVE-\d{4}-\d+)\b", security, re.M), [cve for cve, _ in GRAFANA_CVES])
        for cve, ghsa in GRAFANA_CVES:
            with self.subTest(cve=cve):
                entry = self.entry(cve)
                prose = " ".join(entry.split())
                advisory = "https://grafana.com/security/security-advisories/%s" % cve.lower()
                if ghsa is None:
                    self.assertIn("No public source describes it.", prose)
                    self.assertNotIn(advisory, prose)
                    self.assertNotIn("https://github.com/advisories/", prose)
                    self.assertNotIn("**This stack.**", prose)
                    continue
                self.assertEqual(re.findall(r"^  - (\*\*[A-Z][a-z ]+\.\*\*)", entry, re.M)[:4],
                                 ["**What it is.**", "**This stack.**", "**Affected releases.**", "**Sources.**"])
                sources = self.sub_item(entry, "Sources.")
                for url in (advisory, "https://github.com/advisories/%s" % ghsa,
                            "https://www.cve.org/CVERecord?id=%s" % cve):
                    self.assertIn("<%s>" % url, sources)
                verdict = self.sub_item(entry, "This stack.")
                for setup in ("default install", "Cognito sign-in", "`docs/public-access.md`"):
                    self.assertIn(setup, verdict)
                self.assertRegex(verdict, r"^- \*\*This stack\.\*\* (Not affected|Affected) ")

    def test_the_notes_name_the_pinned_grafana_and_the_one_it_replaces(self):
        self.while_newest()
        tag = pinned_tags()["grafana/grafana"]
        image = [found for found in images(read(HEAD_YML)) if found.startswith("grafana/grafana:")]
        self.assertEqual(len(image), 1)
        self.assertNotEqual(image[0], PREVIOUS_GRAFANA)
        self.assertIn("**Component versions.** Grafana %s (from 13.3.3), pinned by digest." % tag, self.prose)
        # What the three Verify commands print: the container and its image
        # (and v3.6's), the version that Grafana reports, and the line that
        # remove_replaced_image logs for the image of v3.6.
        self.assertIn("`grafana %s`" % image[0], self.prose)
        self.assertIn("v3.6 prints `grafana %s`" % PREVIOUS_GRAFANA, self.prose)
        self.assertIn("The second prints `\"version\": \"%s\",`" % tag, self.prose)
        self.assertIn('log "Removed image ${ref}, which this release no longer runs"', read(COMMON_SH))
        self.assertIn("`[monitoring-install] Removed image %s, which this release no longer runs`" % PREVIOUS_GRAFANA,
                      self.prose)
        self.assertIn("    container_name: grafana\n", service_block(read(HEAD_YML), "grafana"))

    def test_the_upgrade_recreates_grafana_and_no_other(self):
        # Compose recreates a container when the definition of its service
        # changes. The grafana service's image is the one line of
        # compose/head.yml that is not v3.6's.
        self.while_newest()
        lines = read(HEAD_YML).split("\n")
        rest = [line for line in lines if not line.startswith("    image: grafana/grafana:")]
        self.assertEqual(len(lines) - len(rest), 1)
        self.assertEqual(hashlib.sha256("\n".join(rest).encode("utf-8")).hexdigest(), V36_HEAD_WITHOUT_GRAFANA_IMAGE)
        self.assertIn("From v3.6, it recreates the `grafana` container, once, and no other.", self.prose)
        note = " ".join(list_item(section(self.text, "Upgrade notes"),
                                  "The upgrade recreates the `grafana` container,").split())
        self.assertIn("the image of the grafana service is the only line of `compose/head.yml` that changes.", note)

    def test_the_manual_fix_names_what_the_stack_uses(self):
        head = read(HEAD_YML)
        anchor, added = re.search(r'sed -i "/\^(.+?)/a\\(.+?)" ', SQL_OFF).groups()
        # The line after which the fix adds its own: one environment item of
        # the grafana service, with the same indentation.
        self.assertEqual([line for line in head.split("\n") if line.startswith(anchor)],
                         [anchor + "/run/grafana-secrets/admin-password'"])
        self.assertIn("\n%s/run/grafana-secrets/admin-password'\n" % anchor, service_block(head, "grafana"))
        self.assertEqual(added, "      - 'GF_FEATURE_TOGGLES_sqlExpressions=false'")
        self.assertTrue(anchor.startswith("      - '"))
        # Grafana reads the toggle under the name that the advisory gives,
        # sqlExpressions, written that way, and the file sets no toggle yet.
        self.assertIn("grep -q 'GF_FEATURE_TOGGLES_sqlExpressions' ", SQL_OFF)
        self.assertNotIn("GF_FEATURE_TOGGLES_", head)
        self.assertIn("Write the name as it is: `GF_FEATURE_TOGGLES_SQLEXPRESSIONS=false` leaves SQL expressions on.",
                      self.prose)
        # The node's copy of the file, which the upgrade replaces, and the
        # installer's Compose project and the container's name.
        post_install = read(POST_INSTALL)
        self.assertIn('MONITORING_DIR_NAME="aws-parallelcluster-monitoring"', post_install)
        self.assertIn('MONITORING_HOME="/opt/${MONITORING_DIR_NAME}"', post_install)
        self.assertIn('tar xzf "${TARBALL}" -C "${MONITORING_HOME}" --strip-components 1', post_install)
        self.assertIn('docker compose -f "${MONITORING_HOME}/compose/head.yml" -p monitoring-head up -d nginx',
                      read(INSTALL_SH))
        self.assertTrue(SQL_OFF.split("\n")[-1].startswith("sudo docker compose -f /opt/aws-parallelcluster-monitoring/"
                                                           "compose/head.yml -p monitoring-head up -d "))
        self.assertIn("    container_name: grafana\n", service_block(head, "grafana"))
        # SQL_CHECK reads the toggle's value from Grafana's FeatureToggles
        # line, true or false.
        pattern = re.search(r"grep -o '([^']+)'", SQL_CHECK).group(1)
        self.assertEqual(re.findall(pattern, "msg=FeatureToggles provisioning=true sqlExpressions=false x=true"),
                         ["sqlExpressions=false"])
        self.assertEqual(re.findall(pattern, "msg=FeatureToggles sqlExpressions=true"), ["sqlExpressions=true"])
        # No dashboard of the stack has an expression query.
        for path in sorted(glob.glob(os.path.join(q.REPO, "grafana", "dashboards", "**", "*.json"), recursive=True)):
            with self.subTest(dashboard=os.path.relpath(path, q.REPO)):
                self.assertNotIn("__expr__", read(path))
        self.assertIn("none has a query of the `__expr__` data source", self.prose)

    def test_the_manual_fix_adds_one_line_once(self):
        # The edit of SQL_OFF, as root runs it, on a copy of the stack's
        # compose/head.yml: the line comes right after the anchor, and a
        # second run changes nothing.
        edit = SQL_OFF.split("\n")[:2]
        self.assertTrue(edit[1].startswith("    sudo sed -i "), edit[1])
        work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, work)
        copy = os.path.join(work, "head.yml")
        head = read(HEAD_YML)
        with open(copy, "w", encoding="utf-8") as f:
            f.write(head)
        script = "\n".join(edit).replace("sudo ", "").replace("/opt/aws-parallelcluster-monitoring/compose/head.yml",
                                                                 copy)
        anchor = "      - 'GF_SECURITY_ADMIN_PASSWORD__FILE=/run/grafana-secrets/admin-password'\n"
        expected = head.replace(anchor, anchor + "      - 'GF_FEATURE_TOGGLES_sqlExpressions=false'\n")
        self.assertEqual(expected.count("GF_FEATURE_TOGGLES_sqlExpressions"), 1)
        for run in (1, 2):
            with self.subTest(run=run):
                result = subprocess.run(["bash", "-c", script], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        universal_newlines=True)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
                self.assertEqual(read(copy), expected)
        self.assertIn("A second run changes nothing.", self.prose)

    def test_the_known_issue_on_ubuntu_quotes_the_installer(self):
        issues = " ".join(section(self.text, "Known issues").split())
        self.assertIn("- **On an Ubuntu head node, an installer run that AWS Systems Manager starts ends with an "
                      "error,**", issues)
        # The upgrade entry sends Ubuntu head nodes here, right after it says
        # what the upgrade recreates.
        self.assertIn("From v3.6, it recreates the `grafana` container, once, and no other. On an Ubuntu head node, "
                      "a run that AWS Systems Manager starts ends with an error: see Known issues.", self.prose)
        # The two lines that such a run prints last: bash's, for the kill
        # that sends the signal, and the installer's.
        self.assertIn("`[monitoring-install][ERROR] Could not send SIGHUP to Prometheus (pid <pid>)`", issues)
        line = re.search(r"`/opt/aws-parallelcluster-monitoring/installer/common\.sh: line (\d+): kill: \(<pid>\) - "
                         r"Permission denied`", issues)
        self.assertIsNotNone(line)
        # The profile and the label that the entry names are quoted whole.
        for name in ("`snap.amazon-ssm-agent.amazon-ssm-agent`", "`docker-default`"):
            self.assertIn(name, issues)
        # The image that such a run leaves is removed with the command of
        # v3.4.5's notes.
        self.assertIn("`sudo docker image rm <ID>`", issues)
        self.assertIn("other line is an older image: `sudo docker image rm <ID>` removes it", " ".join(read(CHANGELOG).split()))
        # While this release's installer is the one that the entry describes.
        self.while_newest()
        common = read(COMMON_SH).split("\n")
        self.assertIn('die()  { printf \'[monitoring-install][ERROR] %s\\n\' "$*" >&2; exit 1; }', common)
        signal = [n for n, text in enumerate(common, 1)
                  if 'kill -s HUP "${pid}" || die "Could not send SIGHUP to Prometheus (pid ${pid})' in text]
        self.assertEqual(signal, [int(line.group(1))])
        # The order that the entry gives: Compose recreates the containers,
        # the installer signals Prometheus, then it removes the replaced
        # images, and it writes the node's version last.
        install = read(INSTALL_SH)
        order = [install.index("            -p monitoring-head up -d\n"),
                 install.index("\n        reload_prometheus_load_rules\n"),
                 install.index('\n        remove_replaced_images "${MONITORING_HOME}/compose/head.yml" monitoring-head'),
                 install.index("\nwrite_version_metric\n")]
        self.assertEqual(order, sorted(order))

    def test_the_validation_gives_the_times_of_security(self):
        # How long Grafana doesn't answer during the upgrade and during the
        # manual fix: the entries of Security give the measured times, and
        # the Validation subsection has each of them.
        validation = " ".join(section(self.text, "Validation").split())
        upgrade = " ".join(list_item(section(self.text, "Security"), "Upgrade.").split())
        fix = self.sub_item(self.entry("CVE-2026-142621"), "Manual fix,")
        times = re.findall(r"\b(\d+(?:\.\d+)?) seconds\b", upgrade)
        self.assertGreaterEqual(len(times), 2, upgrade)
        self.assertEqual(len(re.findall(r"\b(\d+(?:\.\d+)?) seconds\b", fix)), 1, fix)
        for seconds in times + re.findall(r"\b(\d+(?:\.\d+)?) seconds\b", fix):
            with self.subTest(seconds=seconds):
                self.assertRegex(validation, r"(?<![0-9.])%s seconds" % re.escape(seconds))
        self.assertNotIn("some seconds", upgrade + fix)
        self.assertIn("ParallelCluster 3.16.3", validation)

    def test_the_upgrade_notes_on_earlier_releases_and_custom_amis(self):
        notes = " ".join(section(self.text, "Upgrade notes").split())
        self.assertIn("- **Clusters whose queues, node groups or user data name an earlier release** keep it on every "
                      "node that launches", notes)
        self.assertIn("- **A head or login node that installs v3.6 again runs Grafana 13.3.3 again:**", notes)
        # The alert waits 24 hours.
        rules = read(os.path.join(q.PROMETHEUS, "rules", "monitoring-health.yml"))
        alert = rules[rules.index("      - alert: MonitoringVersionSkew\n"):].split("\n      - alert: ")[0]
        self.assertIn("\n        for: 24h\n", alert)
        self.assertIn("A day after the upgrade of the head or login node, `MonitoringVersionSkew` lists the compute "
                      "nodes that report another version", notes)
        # The AMI build pulls the images of compute nodes, and no Grafana.
        component = read(AMI_COMPONENT)
        self.assertNotIn("head.yml", component)
        self.assertNotIn("grafana", component.lower())
        self.assertIn("compose/compute.yml", component)
        self.assertIn("- **Custom AMIs hold no Grafana image:**", notes)


if __name__ == "__main__":
    unittest.main()
