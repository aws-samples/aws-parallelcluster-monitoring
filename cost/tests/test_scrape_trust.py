"""Which series Prometheus keeps, and from which target (README.md,
"Security").

The cluster-wide panels, the recording rules and the alerts read the Slurm,
cost and storage series, and most panels don't name a source. So those names
must reach Prometheus only from the monitoring node's own sources:

  - DiscoveryFilterTest: the jobs that scrape compute nodes and RES desktops
    (ec2_instances and res_instances) drop those names, and keep only DCGM_*
    from port 9400, where any process can listen while dcgm-exporter
    doesn't. The five rules are applied here as Prometheus applies them.
  - ScrapeLimitTest: those jobs also bound what one scrape can bring, and
    the ParallelCluster head node's own node_exporter, which serves one
    series per running job and node, is scraped by a config of its own,
    without a limit, under the same job label.
  - ReservedNamesTest: every metric name that a dashboard or a rule file
    reads is one that the filter reserves, a per-node name (node_*, DCGM_*)
    or one of three names listed here, and the pushgateway job, which is
    part of the configuration only when the Pushgateway is on, drops the
    reserved names too.
  - SameNodeTargetsTest: the targets on the monitoring node are written
    127.0.0.1:<port>. Where /etc/hosts maps localhost to ::1 as well,
    Prometheus dials localhost at [::1] first, where the stack's services
    don't listen. Each target keeps the instance label that the name gave
    it, so no series changes.
  - RuleSourceTest: every selector of prometheus/rules/pcs-compat.yml names
    its source, MonitoringInstallFailed reads only a compute node's
    node_exporter, and MonitoringVersionSkew that and the monitoring node's
    own. The README's sentence on what a process on a compute node can
    raise counts the alerts.
  - MonitoringHealthDashboardTest: the Monitoring Health dashboard shows the
    versions that the nodes report, every selector names its job, and its
    list of compute nodes is what MonitoringVersionSkew watches.

The configs and the expressions are ours, so standard-library scans are
enough.
"""
import glob
import json
import os
import re
import unittest

from . import test_queries as q

DASHBOARDS = os.path.join(q.REPO, "grafana", "dashboards")
RULE_FILES = os.path.join(q.PROMETHEUS, "rules", "*.yml")
PCS_COMPAT = os.path.join(q.PROMETHEUS, "rules", "pcs-compat.yml")
HEALTH = os.path.join(q.PROMETHEUS, "rules", "monitoring-health.yml")
# What the MonitoringVersionSkew alert and the dashboard's list say to do,
# for a compute node on either side of the head or login node's version.
VERSION_SKEW_ADVICE = ("For a node on an older release than the head or login node, or one that reports none: "
                       "replace the node, or run post-install.sh on it with the version of the head or login node. "
                       "For a node on a newer release, as the nodes of a queue that installs latest are after a new "
                       "release: upgrade the head or login node to that release.")
HEALTH_DASHBOARD = os.path.join(DASHBOARDS, "monitoring-health.json")
README = os.path.join(q.REPO, "README.md")

# The jobs whose targets run software that the stack doesn't control.
DISCOVERY_JOBS = (("prometheus.yml", "ec2_instances"), ("prometheus-pcs.yml", "ec2_instances"),
                  ("prometheus-res.yml", "res_instances"))
# The names that only sources on the monitoring node may supply.
RESERVED_REGEX = "slurm_.+|cluster_cost_.+|cluster:.+|aws_efs_.+|aws_fsx_.+"
# The filter of the discovery jobs. The rules mark a series to drop with the
# temporary label __tmp_drop and clear the mark where the series may stay;
# the last rule drops what still has it.
FILTER = [
    {"source_labels": ["__name__"], "regex": RESERVED_REGEX, "action": "replace",
     "target_label": "__tmp_drop", "replacement": "monitoring-node-only"},
    {"source_labels": ["instance_name"], "regex": "HeadNode", "action": "replace",
     "target_label": "__tmp_drop", "replacement": ""},
    {"source_labels": ["instance"], "regex": ".+:9400", "action": "replace",
     "target_label": "__tmp_drop", "replacement": "not-dcgm"},
    {"source_labels": ["instance", "__name__"], "regex": ".+:9400;DCGM_.+", "action": "replace",
     "target_label": "__tmp_drop", "replacement": ""},
    {"source_labels": ["__tmp_drop"], "regex": ".+", "action": "drop"},
]
# The scrape config of the ParallelCluster head node's own node_exporter.
HEAD_NODE_CONFIG, HEAD_NODE_JOB = "prometheus.yml", "ec2_instances_head_node"
# What one scrape of a target of the discovery jobs may bring.
LIMITS = {"sample_limit": "50000", "body_size_limit": "10MB"}
LIMIT_RE = re.compile(r"^\s*(sample_limit|body_size_limit|label_limit|label_name_length_limit|"
                      r"label_value_length_limit|target_limit|keep_dropped_targets):\s*(\S+)\s*$", re.M)
# The second drop rule of the pushgateway job. The first is q.DROP_REGEX.
PUSH_DROP_REGEX = "slurm_.+|cluster:.+|aws_efs_.+|aws_fsx_.+|aws_parallelcluster_monitoring_.+|up"

RESERVED = ("slurm_jobs_running", "slurm_node_count_per_state", "slurm_snapshot_nodes", "slurm_job_node",
            "slurm_snapshot:fresh", "cluster_cost_usd_per_hour", "cluster_cost_collector:fresh",
            "cluster:cluster_cost_usd_per_hour:sum", "aws_efs_storage_bytes_average",
            "aws_fsx_cpuutilization_average")
# A node's own series, users' textfile series included, and names next to
# the reserved ones.
OWN = ("node_cpu_seconds_total", "node_textfile_mtime_seconds", "node_amazonefa_tx_bytes", "my_site_metric",
       "slurmx", "slurm_", "aws_parallelcluster_monitoring_install_failed", "aws_parallelcluster_monitoring_info",
       "aws_ebs_x", "up")
DCGM = ("DCGM_FI_DEV_GPU_UTIL_RATIO", "DCGM_EXP_XID_ERRORS_COUNT")
NAMES = RESERVED + OWN + DCGM
# (target, its labels, the names that Prometheus keeps from it).
TARGETS = (
    ("a target named HeadNode, port 9100 (the second rule)",
     {"job": "ec2_instances", "instance_name": "HeadNode", "instance": "10.0.0.10:9100"}, RESERVED + OWN + DCGM),
    ("a compute node, port 9100",
     {"job": "ec2_instances", "instance_name": "Compute", "instance": "10.0.0.11:9100"}, OWN + DCGM),
    ("a compute node, port 9400",
     {"job": "ec2_instances", "instance_name": "Compute", "instance": "10.0.0.11:9400"}, DCGM),
    ("an instance named like the head node, port 9400",
     {"job": "ec2_instances", "instance_name": "HeadNode", "instance": "10.0.0.12:9400"}, DCGM),
    ("a target without the instance_name label, port 9100",
     {"job": "ec2_instances", "instance": "10.0.0.13:9100"}, OWN + DCGM),
    ("a RES desktop, port 9100",
     {"job": "res_instances", "instance_name": "RES", "instance": "10.0.0.14:9100"}, OWN + DCGM),
    ("a RES desktop, port 9400",
     {"job": "res_instances", "instance_name": "RES", "instance": "10.0.0.14:9400"}, DCGM),
)

PER_NODE_RE = re.compile(r"node_.+|DCGM_.+")
# Read by a dashboard or a rule, and neither reserved nor per node:
# Prometheus's own up, the install failure that a compute node's
# node_exporter serves, whose alert names its source, the installed version
# that every node's node_exporter serves, whose alert and panels name their
# sources, and dcgm_nv, a hidden query of the GPU dashboard that no exporter
# serves.
OTHER_NAMES = {"up", "aws_parallelcluster_monitoring_install_failed", "aws_parallelcluster_monitoring_info",
               "dcgm_nv"}

# Every file with static targets, and how many are on the monitoring node.
STATIC_TARGET_FILES = (("prometheus.yml", 3), ("prometheus-pcs.yml", 3), ("prometheus-res.yml", 0),
                       ("scrape-slurm-native.yml", 5), ("scrape-slurm-exporter.yml", 1),
                       (q.PUSHGATEWAY_FRAGMENT, 1))
TARGETS_RE = re.compile(r"^(\s*)- targets: \[([^\]]*)\]\s*$")
# An IPv4 address, or the placeholder that the installer replaces with the
# address of the AWS PCS controller.
ADDRESS_RE = re.compile(r"(\d{1,3}(?:\.\d{1,3}){3}|__SLURMCTLD_IP__):(\d+)")

NATIVE_SOURCE = 'job=~"slurm_openmetrics.*"'
EXPORTER_SOURCE = 'job="slurm_exporter"'
# How many selectors of pcs-compat.yml read Slurm's native series, the Slurm
# exporter's series, and Prometheus's up.
NATIVE_EXPORTER_UP = (67, 7, 1)
INSTALL_FAILED = ('aws_parallelcluster_monitoring_install_failed'
                  '{job="ec2_instances", instance_name="Compute", instance=~".+:9100"} == 1')
# The installed version, and the two sources that MonitoringVersionSkew
# reads it from: a compute node's node_exporter, and the monitoring node's
# own, which the cost rules select the same way (q.S).
VERSION = "aws_parallelcluster_monitoring_info"
COMPUTE_SOURCE = '{job="ec2_instances", instance_name="Compute", instance=~".+:9100"}'
MONITORING_NODE_SOURCE = "{%s}" % q.S

RELABEL_BLOCK_RE = re.compile(r"^    metric_relabel_configs:\n((?:      .*\n)+)", re.M)
RELABEL_RULE_RE = re.compile(r"^      - source_labels: \[([^\]]*)\]\n((?:        \S.*\n)+)", re.M)
RELABEL_KEYS = ("regex", "target_label", "replacement", "action")

# PromQL tokens, with Grafana's variables as tokens of their own.
TOKEN_RE = re.compile(
    r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|`[^`]*`'        # a string
    r'|\{[^}]*\}'                                              # a matcher block
    r'|\[[^\]]*\]'                                             # a range or a subquery
    r'|\$\{[^}]*\}|\$[A-Za-z_][A-Za-z0-9_]*'                   # a Grafana variable
    r'|\d[\w.]*(?:[eE][+-]?\d+)?'                              # a number or a duration
    r'|[a-zA-Z_:][a-zA-Z0-9_:]*'                               # an identifier
    r'|\s+|.', re.S)
LABEL_LISTS = {"by", "without", "on", "ignoring", "group_left", "group_right"}
WORDS = {"and", "or", "unless", "bool", "offset", "inf", "nan", "Inf", "NaN", "atan2", "sum", "min", "max", "avg",
         "group", "stddev", "stdvar", "count", "count_values", "bottomk", "topk", "quantile", "limitk",
         "limit_ratio"}
VARIABLE_QUERY_RES = (re.compile(r"^\s*label_values\((.*),\s*[A-Za-z_][A-Za-z0-9_]*\s*\)\s*$", re.S),
                      re.compile(r"^\s*query_result\((.*)\)\s*$", re.S))


def relabel_rules(job):
    """The metric_relabel_configs of a scrape job (its text from q.jobs), in
    order. Our rules have one key per line, source_labels first; a rule in
    another form fails here."""
    m = RELABEL_BLOCK_RE.search(job)
    if m is None:
        return []
    rules = []
    for found in RELABEL_RULE_RE.finditer(m.group(1)):
        rule = {"source_labels": [s.strip() for s in found.group(1).split(",")], "action": "replace"}
        for line in found.group(2).split("\n")[:-1]:
            key, sep, value = line.strip().partition(": ")
            if not sep or key not in RELABEL_KEYS:
                raise AssertionError("unexpected line in a relabel rule: %r" % line)
            if value[:1] == "'":
                if len(value) < 2 or value[-1] != "'" or "'" in value[1:-1]:
                    raise AssertionError("unexpected quoting in a relabel rule: %r" % line)
                value = value[1:-1]
            rule[key] = value
        rules.append(rule)
    if len(rules) != len(re.findall(r"^      - ", m.group(1), re.M)):
        raise AssertionError("a relabel rule doesn't start with source_labels:\n%s" % m.group(1))
    return rules


def relabel(rules, labels):
    """The labels of a series after the rules, or None when a rule drops it.
    As Prometheus applies them (model/relabel): the values of source_labels
    are joined with ";", a missing label counts as empty, the regex must
    match the whole value, replace sets target_label to the replacement and
    removes the label when the replacement is empty, and drop drops the
    series when the regex matches."""
    labels = dict(labels)
    for rule in rules:
        value = ";".join(labels.get(name, "") for name in rule["source_labels"])
        matched = re.fullmatch(rule["regex"], value, re.S) is not None
        if rule["action"] == "drop":
            if matched:
                return None
        elif rule["action"] == "replace":
            if "$" in rule["replacement"]:
                raise AssertionError("a capture group in a replacement: %r" % rule)
            if matched and rule["replacement"]:
                labels[rule["target_label"]] = rule["replacement"]
            elif matched:
                labels.pop(rule["target_label"], None)
        else:
            raise AssertionError("unexpected action: %r" % rule)
    return labels


def discovery_rules(config, job):
    return relabel_rules(q.jobs(q.read(os.path.join(q.PROMETHEUS, config)))[job])


def kept_names(rules, target):
    """The names of NAMES that the rules keep from a target."""
    return tuple(name for name in NAMES if relabel(rules, dict(target, __name__=name)) is not None)


def metric_selectors(expr):
    """(metric name, matcher block or None) for every vector selector of a
    PromQL expression. Functions, operators and the label lists of by,
    without, on, ignoring, group_left and group_right are not selectors."""
    tokens = [t for t in TOKEN_RE.findall(expr) if not t.isspace()]
    out = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        if tok in LABEL_LISTS and nxt == "(":
            depth = 0
            i += 1
            while i < len(tokens):
                depth += (tokens[i] == "(") - (tokens[i] == ")")
                if depth == 0:
                    break
                i += 1
        elif re.match(r"^[a-zA-Z_:]", tok) and tok not in WORDS and tok not in LABEL_LISTS and nxt != "(":
            out.append((tok, nxt if nxt.startswith("{") else None))
        i += 1
    return out


def dashboard_expressions():
    """(file, expression) for every Prometheus query of the dashboards: the
    panels' targets, and the template variables' label_values and
    query_result queries."""
    found = []
    for path in sorted(glob.glob(os.path.join(DASHBOARDS, "**", "*.json"), recursive=True)):
        with open(path, encoding="utf-8") as f:
            dashboard = json.load(f)
        name = os.path.relpath(path, q.REPO)
        for variable in (dashboard.get("templating") or {}).get("list") or []:
            query = variable.get("query")
            if isinstance(query, dict):
                query = query.get("query")
            if variable.get("type") != "query" or not isinstance(query, str):
                continue
            for pattern in VARIABLE_QUERY_RES:
                m = pattern.match(query)
                if m:
                    found.append((name, m.group(1)))
                    break
        for panel in q.walk_panels(dashboard.get("panels") or []):
            for target in panel.get("targets") or []:
                if target.get("expr"):
                    found.append((name, target["expr"]))
    return found


def rule_file_expressions():
    return [(os.path.relpath(path, q.REPO), expr) for path in sorted(glob.glob(RULE_FILES))
            for expr in q.rule_expressions(q.read(path))]


def names_read():
    """{metric name: the files that read it}, for the dashboards and the rule files."""
    names = {}
    for name, expr in dashboard_expressions() + rule_file_expressions():
        for metric, _ in metric_selectors(expr):
            names.setdefault(metric, set()).add(name)
    return names


def reserved(name):
    return re.fullmatch(RESERVED_REGEX, name) is not None
def alert_rule(text, name):
    """The text of an alerting rule of a rules file, from its "- alert:"
    line to the next rule."""
    m = re.search(r"^      - alert: %s\n(?:(?!      - |      #).*\n)+" % re.escape(name), text, re.M)
    if m is None:
        raise AssertionError("no alert %s" % name)
    return m.group(0)


def static_targets(text):
    """(target, the text of its static config) for every static target of a
    config, and the number of targets lines that hold them."""
    lines = q.without_comments(text).split("\n")
    found, count = [], 0
    for i, line in enumerate(lines):
        m = TARGETS_RE.match(line)
        if not m:
            continue
        count += 1
        indent = len(m.group(1))
        body = [line]
        for following in lines[i + 1:]:
            if following.strip() and len(following) - len(following.lstrip()) <= indent:
                break
            body.append(following)
        for target in m.group(2).split(","):
            found.append((target.strip().strip("'\""), "\n".join(body)))
    return found, count


def static_target_problems(name, text):
    """Static targets written as a name, and targets on 127.0.0.1 without
    the instance label localhost:<port>. Returns (problems, the number of
    targets on 127.0.0.1)."""
    problems, same_node = [], 0
    targets, count = static_targets(text)
    if count != len(re.findall(r"\btargets:", q.without_comments(text))):
        problems.append("%s: a targets line that isn't '- targets: [...]'" % name)
    for target, config in targets:
        m = ADDRESS_RE.fullmatch(target)
        if m is None:
            problems.append("%s: the static target %s names no address" % (name, target))
            continue
        if m.group(1) != "127.0.0.1":
            continue
        same_node += 1
        labels = re.findall(r"(?<![A-Za-z0-9_])instance: '([^']*)'", config)
        if labels != ["localhost:" + m.group(2)]:
            problems.append("%s: the target %s has the instance label %s, not 'localhost:%s'"
                            % (name, target, labels or "of its address", m.group(2)))
    return problems, same_node


def rule_source_problems(exprs):
    """Selectors of pcs-compat.yml that don't name their source: {job=""}
    for a rule output, q.S for the snapshot's series, EXPORTER_SOURCE for
    the Slurm exporter's series, NATIVE_SOURCE for Slurm's native series and
    for Prometheus's up, which each target has. Returns (problems, {kind:
    count})."""
    problems, counts = [], {"rule output": 0, "snapshot": 0, "native": 0, "exporter": 0, "up": 0}
    for expr in exprs:
        for name, block in metric_selectors(expr):
            if ":" in name:
                kind, ok = "rule output", block == q.RULE_SELECTOR
            elif name.startswith(("slurm_snapshot_", "node_textfile_")):
                kind, ok = "snapshot", block is not None and q.S in block
            elif name == "up":
                kind, ok = "up", block is not None and NATIVE_SOURCE in block
            elif block is not None and EXPORTER_SOURCE in block:
                kind, ok = "exporter", True
            else:
                kind, ok = "native", block is not None and NATIVE_SOURCE in block
            counts[kind] += 1
            if not ok:
                problems.append("%s%s (%s) doesn't name its source in: %s" % (name, block or "", kind, expr))
    return problems, counts


class DiscoveryFilterTest(unittest.TestCase):

    def test_the_three_jobs_hold_the_same_five_rules(self):
        for config, job in DISCOVERY_JOBS:
            with self.subTest(config=config, job=job):
                self.assertEqual(discovery_rules(config, job), FILTER)

    def test_what_each_target_may_supply(self):
        for config, job in DISCOVERY_JOBS:
            rules = discovery_rules(config, job)
            for label, target, keep in TARGETS:
                with self.subTest(config=config, target=label):
                    self.assertEqual(kept_names(rules, target), tuple(n for n in NAMES if n in keep))

    def test_no_series_is_stored_with_the_temporary_label(self):
        for config, job in DISCOVERY_JOBS:
            rules = discovery_rules(config, job)
            with self.subTest(config=config, job=job):
                self.assertEqual(rules[-1:], [{"source_labels": ["__tmp_drop"], "regex": ".+", "action": "drop"}])
                for _, target, _ in TARGETS:
                    for name in NAMES:
                        # Also when the target serves the label itself.
                        for served in ({}, {"__tmp_drop": "x"}):
                            out = relabel(rules, dict(target, __name__=name, **served))
                            self.assertEqual([k for k in out or {} if k.startswith("__tmp")], [])

    def test_only_the_parallelcluster_jobs_can_name_a_target_headnode(self):
        # The second rule keeps every name from instance_name="HeadNode".
        # On ParallelCluster the label is the node type that ParallelCluster's
        # parallelcluster:node-type tag gives the instance: in the compute
        # fleet's job, whose targets are tagged as compute nodes, and in the
        # head node's own scrape config, which has no filter. The Name tag
        # is not read: a Name tag in the cluster's Tags replaces the head
        # node's. On AWS PCS and for RES the label is a constant.
        pattern = re.compile(r"^      - (?:source_labels: \[([^\]]*)\]\n        )?target_label: instance_name\n"
                             r"(?:        replacement: (\S+)\n)?", re.M)
        cases = DISCOVERY_JOBS + ((HEAD_NODE_CONFIG, HEAD_NODE_JOB),)
        node_type = ("__meta_ec2_tag_parallelcluster_node_type", "")
        for (config, job), expected in zip(cases, (node_type, ("", "Compute"), ("", "RES"), node_type)):
            with self.subTest(config=config, job=job):
                text = q.jobs(q.read(os.path.join(q.PROMETHEUS, config)))[job]
                self.assertEqual(text.count("target_label: instance_name\n"), 1)
                self.assertEqual([(m.group(1) or "", m.group(2) or "") for m in pattern.finditer(text)], [expected])
                self.assertNotIn("__meta_ec2_tag_Name]\n        target_label: instance_name", text)

    def test_each_rule_is_needed(self):
        # Without any one of the five rules, some target keeps another set
        # of names: the cases above cover every rule.
        expected = [tuple(n for n in NAMES if n in keep) for _, _, keep in TARGETS]
        self.assertEqual([kept_names(FILTER, target) for _, target, _ in TARGETS], expected)
        for i in range(len(FILTER)):
            with self.subTest(without_rule=i + 1):
                rules = FILTER[:i] + FILTER[i + 1:]
                self.assertNotEqual([kept_names(rules, target) for _, target, _ in TARGETS], expected)


def node_type_filters(job):
    """(port, the values of the parallelcluster:node-type filter) for each
    discovery of a scrape job (its text from q.jobs)."""
    return [(int(port), [value.strip() for value in values.split(",")]) for port, values in re.findall(
        r"^      - port: (\d+)\n(?:        .*\n)*?          - name: tag:parallelcluster:node-type\n"
        r"            values: \[([^\]]*)\]\n", job, re.M)]


class ScrapeLimitTest(unittest.TestCase):
    """Up to v3.4.4 no scrape job had a limit: one scrape of a process on a
    compute node could bring any number of series."""

    def test_the_discovery_jobs_bound_one_scrape(self):
        for config, job in DISCOVERY_JOBS:
            with self.subTest(config=config, job=job):
                text = q.jobs(q.read(os.path.join(q.PROMETHEUS, config)))[job]
                self.assertEqual(dict(LIMIT_RE.findall(text)), LIMITS)
                # At the job's own level, not inside a discovery or a rule.
                for name, value in LIMITS.items():
                    self.assertIn("\n    %s: %s\n" % (name, value), text)

    def test_no_other_job_has_a_limit(self):
        # The monitoring node's own targets: the Slurm jobs, the head or
        # login node's node_exporter, cloudwatch-exporter and Prometheus. A
        # limit there would blank the cost and Slurm panels of a busy
        # cluster.
        discovery = dict((config, job) for config, job in DISCOVERY_JOBS)
        for name in sorted(os.path.basename(path) for path in glob.glob(os.path.join(q.PROMETHEUS, "*.yml"))):
            text = q.read(os.path.join(q.PROMETHEUS, name))
            blocks = q.jobs(text)
            with self.subTest(config=name):
                self.assertGreater(len(blocks), 0)
                limited = sorted(job for job, block in blocks.items() if LIMIT_RE.search(block))
                self.assertEqual(limited, [discovery[name]] if name in discovery else [])
                # And none outside a job, such as in the global section.
                self.assertEqual(len(LIMIT_RE.findall(q.without_comments(text))),
                                 sum(len(LIMIT_RE.findall(block)) for block in blocks.values()))

    def test_the_head_node_has_its_own_scrape_config(self):
        blocks = q.jobs(q.read(os.path.join(q.PROMETHEUS, HEAD_NODE_CONFIG)))
        head, fleet = blocks[HEAD_NODE_JOB], blocks["ec2_instances"]
        # Only the head node, on node_exporter's port.
        self.assertEqual(node_type_filters(head), [(9100, ["HeadNode"])])
        # And the compute fleet's job no longer discovers it.
        self.assertEqual(node_type_filters(fleet), [(9100, ["Compute"]), (9400, ["Compute"])])
        # It keeps every name, without a limit.
        self.assertNotIn("metric_relabel_configs", head)
        self.assertIsNone(LIMIT_RE.search(head))
        # Of this cluster, while it runs, at the compute fleet's interval.
        for line in ("    scrape_interval: 5s\n", "            values: ['__PC_CLUSTER_NAME__']\n",
                     "            values: [running]\n"):
            self.assertEqual(head.count(line), 1, line)
            self.assertIn(line, fleet)

    def test_its_series_keep_the_job_label_of_the_compute_fleet(self):
        # The cost rules and panels select job=~"ec2_instances|login_node"
        # (q.S), and the head node's dashboards its other labels: the same
        # relabel rules as the compute fleet's job, then the job label.
        blocks = q.jobs(q.read(os.path.join(q.PROMETHEUS, HEAD_NODE_CONFIG)))
        relabel = re.compile(r"^    relabel_configs:\n((?:      .*\n|        .*\n)+)", re.M)
        head = relabel.search(blocks[HEAD_NODE_JOB]).group(1)
        fleet = relabel.search(blocks["ec2_instances"]).group(1)
        job_rule = "      - target_label: job\n        replacement: ec2_instances\n"
        self.assertEqual(head, fleet + job_rule)
        self.assertIn('job=~"ec2_instances|login_node"', q.S)

    def test_only_the_parallelcluster_config_has_it(self):
        for name in ("prometheus-pcs.yml", "prometheus-res.yml", "scrape-slurm-native.yml",
                     "scrape-slurm-exporter.yml"):
            with self.subTest(config=name):
                text = q.read(os.path.join(q.PROMETHEUS, name))
                self.assertNotIn(HEAD_NODE_JOB, q.jobs(text))
                self.assertNotIn("target_label: job\n", q.without_comments(text))
        # On AWS PCS the login node's node_exporter has a static job.
        self.assertIn("login_node", q.jobs(q.read(os.path.join(q.PROMETHEUS, "prometheus-pcs.yml"))))


class ReservedNamesTest(unittest.TestCase):

    def test_the_scan_finds_the_selectors(self):
        for expr, expected in (
                ('sum by(partition) (slurm_partition_node_count{state=~"idle.*"}) or vector(0)',
                 [("slurm_partition_node_count", '{state=~"idle.*"}')]),
                ('rate(node_cpu_seconds_total{instance_id="$instance_id",mode!="idle"}[$__rate_interval])',
                 [("node_cpu_seconds_total", '{instance_id="$instance_id",mode!="idle"}')]),
                ("a * on(instance_id) group_left(instance_type) b offset 5m", [("a", None), ("b", None)]),
                ('label_replace(up == 0, "x", "$1", "instance", "(.*)")', [("up", None)]),
                ('(time() - max(node_textfile_mtime_seconds{file=~".*/x\\\\.prom"})) < 150',
                 [("node_textfile_mtime_seconds", '{file=~".*/x\\\\.prom"}')]),
                ('cluster:cluster_cost_usd_per_hour:sum{job=""} and on() cluster_cost_collector:fresh{job=""}',
                 [("cluster:cluster_cost_usd_per_hour:sum", '{job=""}'),
                  ("cluster_cost_collector:fresh", '{job=""}')]),
                ("topk(10, sum by(reason) (slurm_pending_reason_total)) > ${limit}",
                 [("slurm_pending_reason_total", None)])):
            with self.subTest(expr=expr):
                self.assertEqual(metric_selectors(expr), expected)

    def test_every_name_read_is_reserved_or_per_node(self):
        # A name outside these groups would reach its panel or rule from
        # every scrape target. A new family that the whole cluster shares
        # belongs in the filter of the discovery jobs and in the
        # pushgateway job's drop rule.
        names = names_read()
        groups = {"reserved": set(), "per node": set(), "other": set()}
        for name in names:
            group = "reserved" if reserved(name) else "per node" if PER_NODE_RE.fullmatch(name) else "other"
            groups[group].add(name)
        self.assertEqual(groups["other"], OTHER_NAMES)
        # The scan reads the dashboards and the rule files.
        self.assertGreater(len(groups["reserved"]), 90)
        self.assertGreater(len(groups["per node"]), 70)
        for name in ("slurm_node_count_per_state", "slurm_job_node", "aws_efs_storage_bytes_average",
                     "cluster:cluster_cost_usd_per_hour:sum", "slurm_bf_cycle_cnt", "node_uname_info"):
            with self.subTest(name=name):
                self.assertIn(name, names)

    def test_pushgateway_drops_the_reserved_names(self):
        names = names_read()
        dropped = sorted(n for n in names if reserved(n)) + [
            "up", "aws_parallelcluster_monitoring_install_failed", "aws_parallelcluster_monitoring_info",
            "node_textfile_mtime_seconds"]
        for config in q.CONFIGS:
            text = q.read(os.path.join(q.PROMETHEUS, config))
            rules = relabel_rules(q.jobs(text)["pushgateway"])
            with self.subTest(config=config):
                # The first rule is the one that test_queries.py checks.
                self.assertEqual(q.drop_rule_problems(config, text), [])
                self.assertEqual(rules, [
                    {"source_labels": ["__name__"], "regex": q.DROP_REGEX, "action": "drop"},
                    {"source_labels": ["__name__"], "regex": PUSH_DROP_REGEX, "action": "drop"}])
                # honor_labels lets a push copy any target's labels.
                for labels in ({"job": "userjob"},
                               {"job": "ec2_instances", "instance_name": "HeadNode", "instance": "10.0.0.10:9100"},
                               {"job": "slurm_openmetrics", "instance": "localhost:6820"}):
                    self.assertEqual([n for n in dropped if relabel(rules, dict(labels, __name__=n)) is not None],
                                     [])
                    for name in ("node_cpu_seconds_total", "DCGM_FI_DEV_GPU_UTIL", "my_metric"):
                        self.assertIsNotNone(relabel(rules, dict(labels, __name__=name)), name)


class SameNodeTargetsTest(unittest.TestCase):

    def test_static_targets_are_addresses_with_the_label_of_the_name(self):
        total = 0
        for name, expected in STATIC_TARGET_FILES:
            with self.subTest(config=name):
                problems, same_node = static_target_problems(name, q.read(os.path.join(q.PROMETHEUS, name)))
                self.assertEqual(problems, [])
                self.assertEqual(same_node, expected)
                total += same_node
        # The Pushgateway's target is in one file, for both configurations.
        self.assertEqual(total, 13)

    def test_no_other_file_has_static_targets(self):
        found = sorted(os.path.basename(path) for path in glob.glob(os.path.join(q.PROMETHEUS, "*.yml"))
                       if "targets:" in q.without_comments(q.read(path)))
        self.assertEqual(found, sorted(name for name, count in STATIC_TARGET_FILES if count))

    def test_the_scan_catches_a_name_and_a_missing_label(self):
        for name, expected in STATIC_TARGET_FILES:
            text = q.read(os.path.join(q.PROMETHEUS, name))
            if not expected:
                continue
            for label, copy in (
                    ("localhost", text.replace("'127.0.0.1:", "'localhost:", 1)),
                    ("a host name", text.replace("'127.0.0.1:", "'head-node-1:", 1)),
                    ("no instance label", re.sub(r"(?<![A-Za-z0-9_])instance: 'localhost:\d+'", "x: 'y'", text,
                                                 count=1)),
                    ("the label of another port", re.sub(r"(?<![A-Za-z0-9_])instance: 'localhost:\d+'",
                                                         "instance: 'localhost:1'", text, count=1))):
                with self.subTest(config=name, mutation=label):
                    self.assertNotEqual(copy, text)
                    self.assertEqual(len(static_target_problems(name, copy)[0]), 1)


class RuleSourceTest(unittest.TestCase):

    def setUp(self):
        self.text = q.read(PCS_COMPAT)

    def test_every_selector_names_its_source(self):
        problems, counts = rule_source_problems(q.rule_expressions(self.text))
        self.assertEqual(problems, [])
        self.assertEqual((counts["native"], counts["exporter"], counts["up"]), NATIVE_EXPORTER_UP)
        self.assertGreater(counts["snapshot"], 0)
        self.assertGreater(counts["rule output"], 0)

    def occurrences(self, text):
        """Where text occurs in the rule file, outside its comments."""
        return [m.start() for m in re.finditer(re.escape(text), self.text)
                if not self.text[:m.start()].rsplit("\n", 1)[-1].lstrip().startswith("#")]

    def test_the_scan_catches_each_native_selector_without_a_source(self):
        # Slurm's native series, and Prometheus's up of the native jobs.
        block = "{%s}" % NATIVE_SOURCE
        starts = self.occurrences(block)
        self.assertEqual(len(starts), NATIVE_EXPORTER_UP[0] + NATIVE_EXPORTER_UP[2])
        for start in starts:
            copy = self.text[:start] + self.text[start + len(block):]
            problems, _ = rule_source_problems(q.rule_expressions(copy))
            self.assertEqual(len(problems), 1, start)

    def test_the_scan_catches_each_exporter_selector_without_a_source(self):
        # Without its job, a selector of the Slurm exporter's series would
        # read a series of that name from any target.
        starts = self.occurrences(EXPORTER_SOURCE)
        self.assertEqual(len(starts), NATIVE_EXPORTER_UP[1])
        for start in starts:
            copy = (self.text[:start] + self.text[start + len(EXPORTER_SOURCE):]).replace("{,", "{")
            problems, counts = rule_source_problems(q.rule_expressions(copy))
            self.assertEqual(len(problems), 1, start)
            self.assertEqual(counts["exporter"], NATIVE_EXPORTER_UP[1] - 1, start)

    def test_the_scan_catches_up_of_another_job(self):
        # Every target has an up series: the rules read only that of the
        # jobs that scrape slurmctld.
        selector = "up{%s}" % NATIVE_SOURCE
        self.assertEqual(len(self.occurrences(selector)), NATIVE_EXPORTER_UP[2])
        for other in ("up", 'up{job="ec2_instances"}', 'up{job=~".+"}', 'up{instance_name="HeadNode"}'):
            with self.subTest(selector=other):
                copy = self.text.replace(selector, other)
                problems, _ = rule_source_problems(q.rule_expressions(copy))
                self.assertEqual(len(problems), NATIVE_EXPORTER_UP[2])

    def test_install_failed_alert_reads_only_a_compute_nodes_node_exporter(self):
        text = q.read(HEALTH)
        exprs = dict(re.findall(r"^      - alert: (\S+)\n        expr: (.*)$", text, re.M))
        self.assertEqual(exprs["MonitoringInstallFailed"], INSTALL_FAILED)
        # The same source as ComputeNodeNotMonitored.
        blocks = {alert: [block for _, block in metric_selectors(expr)] for alert, expr in exprs.items()}
        self.assertEqual(blocks["MonitoringInstallFailed"], blocks["ComputeNodeNotMonitored"])
        self.assertEqual(blocks["MonitoringInstallFailed"], [COMPUTE_SOURCE])

    def test_version_skew_alert_reads_a_compute_nodes_node_exporter_and_the_monitoring_nodes_own(self):
        rule = alert_rule(q.read(HEALTH), "MonitoringVersionSkew")
        exprs = q.rule_expressions(rule)
        self.assertEqual(len(exprs), 1)
        # The compute nodes on a version that the monitoring node doesn't
        # report, those that answer and report none, and only while the
        # monitoring node reports exactly one.
        self.assertEqual(metric_selectors(exprs[0]), [
            (VERSION, COMPUTE_SOURCE), (VERSION, MONITORING_NODE_SOURCE),
            ("up", COMPUTE_SOURCE), (VERSION, COMPUTE_SOURCE),
            (VERSION, MONITORING_NODE_SOURCE)])
        self.assertIn("\n        for: 24h\n", rule)
        self.assertIn("\n          severity: warning\n", rule)
        # The description names the monitoring node's version, from the
        # same source.
        queries = re.findall(r'\{\{ with query "((?:[^"\\]|\\.)*)" \}\}', rule)
        self.assertEqual([query.replace('\\"', '"') for query in queries], [VERSION + MONITORING_NODE_SOURCE])

    def test_version_skew_alert_says_what_to_do_for_an_older_and_for_a_newer_compute_node(self):
        # The alert compares versions for equality, so it lists a compute
        # node on a newer release than the head or login node as it lists
        # one on an older release. The nodes of a queue that installs latest
        # get ahead with every release, until the head node is upgraded:
        # for them, installing the head node's version is a step back.
        rule = alert_rule(q.read(HEALTH), "MonitoringVersionSkew")
        self.assertIn("\n            unless on(version)\n", rule)
        description = re.search(r"^          description: '(.*)'$", rule, re.M).group(1)
        self.assertIn(VERSION_SKEW_ADVICE, description)
        self.assertNotIn("Then replace the node", description)

    def test_the_alert_rules_of_the_file(self):
        names = re.findall(r"^      - alert: (\S+)$", q.read(HEALTH), re.M)
        self.assertEqual(names, ["ComputeNodeNotMonitored", "MonitoringInstallFailed", "MonitoringVersionSkew"])

    def test_the_readme_counts_the_alerts(self):
        # README.md, "Security": of the targets that the stack doesn't
        # control, the alerts read only a compute node's port 9100, as the
        # tests above have it for each of them, so a process there can raise
        # them only for its own node. The sentence says how many they are.
        alerts = []
        for path in sorted(glob.glob(RULE_FILES)):
            alerts += re.findall(r"^ *- alert: (\S+)$", q.read(path), re.M)
        number = {2: "two", 3: "three", 4: "four", 5: "five"}[len(alerts)]
        bullets = [line for line in q.read(README).split("\n")
                   if line.startswith("- **Scrape targets on compute nodes and RES desktops**")]
        self.assertEqual(len(bullets), 1)
        self.assertIn("of these targets the %s alerts read only a compute node's port 9100, so it can raise them "
                      "only for its own node." % number, bullets[0])


class MonitoringHealthDashboardTest(unittest.TestCase):
    """grafana/dashboards/monitoring-health.json: the versions that the
    nodes report."""

    def setUp(self):
        with open(HEALTH_DASHBOARD, encoding="utf-8") as f:
            self.dashboard = json.load(f)
        self.panels = list(q.walk_panels(self.dashboard["panels"]))

    def test_identity(self):
        d = self.dashboard
        self.assertEqual((d["uid"], d["title"], d["schemaVersion"]), ("monitoring-health", "Monitoring Health", 39))
        # A shared dashboard: both platforms get it.
        self.assertEqual(os.path.dirname(HEALTH_DASHBOARD), DASHBOARDS)
        # Panels and targets use the provisioned default data source.
        self.assertEqual(q.key_count(d, "datasource"), 0)

    def test_three_panels_with_a_description_and_a_unit(self):
        self.assertEqual([p["title"] for p in self.panels], [
            "Version of the head or login node", "Versions that the nodes report",
            "Compute nodes on another version than the head or login node"])
        for panel in self.panels:
            with self.subTest(panel=panel["title"]):
                self.assertGreater(len(panel.get("description", "")), 80)
                self.assertEqual(panel["fieldConfig"]["defaults"]["unit"], "none")
                self.assertNotEqual(panel.get("targets"), [])

    def test_every_selector_names_its_job(self):
        selectors = [(name, block) for panel in self.panels for target in panel["targets"]
                     for name, block in metric_selectors(target["expr"])]
        self.assertEqual(len(selectors), 9)
        for name, block in selectors:
            with self.subTest(selector=name + (block or "")):
                self.assertIn(name, (VERSION, "up"))
                self.assertRegex(block or "", r'^\{job=~?"[a-z0-9_|]+"')

    def test_the_first_panel_shows_the_monitoring_nodes_own_version(self):
        targets = self.panels[0]["targets"]
        self.assertEqual([t["expr"] for t in targets], [VERSION + MONITORING_NODE_SOURCE])
        self.assertEqual(targets[0]["legendFormat"], "{{version}}")
        self.assertEqual(self.panels[0]["options"]["textMode"], "name")

    def test_promtool_runs_each_query_on_the_series_of_the_alert_tests(self):
        # prometheus/tests/monitoring_health_test.yml has the expected
        # result of each panel's query.
        tests = q.read(os.path.join(q.PROMETHEUS, "tests", "monitoring_health_test.yml"))
        for panel in self.panels:
            with self.subTest(panel=panel["title"]):
                for target in panel["targets"]:
                    self.assertIn("\n      - expr: %s\n        eval_time: 1h\n" % target["expr"], tests)

    def test_the_list_of_compute_nodes_is_what_the_alert_watches(self):
        alert = q.rule_expressions(alert_rule(q.read(HEALTH), "MonitoringVersionSkew"))[0]
        targets = self.panels[2]["targets"]
        self.assertEqual(len(targets), 1)
        self.assertEqual(" ".join(targets[0]["expr"].split()), " ".join(alert.split()))

    def test_the_list_says_how_to_clear_an_older_and_a_newer_compute_node(self):
        # As the alert's description does.
        text = self.panels[2]["description"]
        self.assertIn("those that report another version than the head or login node, older or newer, and those "
                      "that answer and report none", text)
        self.assertIn(VERSION_SKEW_ADVICE[0].lower() + VERSION_SKEW_ADVICE[1:], text)
        self.assertNotIn("then replace it", text)


if __name__ == "__main__":
    unittest.main()
