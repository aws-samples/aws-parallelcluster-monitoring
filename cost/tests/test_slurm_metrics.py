"""Slurm metrics on ParallelCluster head nodes (docs/slurm-metrics.md).

installer/install.sh replaces the lines between the BEGIN and END lines of
prometheus/prometheus.yml with prometheus/scrape-slurm-exporter.yml or
prometheus/scrape-slurm-native.yml. These tests check the marked block, the
two snippets, the rule files that prometheus.yml loads, and the installer's
set_slurm_scrape_jobs, run with bash on copies of prometheus.yml.
"""
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest

from . import test_queries as q

CONFIG = os.path.join(q.PROMETHEUS, "prometheus.yml")
PCS_CONFIG = os.path.join(q.PROMETHEUS, "prometheus-pcs.yml")
EXPORTER = os.path.join(q.PROMETHEUS, "scrape-slurm-exporter.yml")
NATIVE = os.path.join(q.PROMETHEUS, "scrape-slurm-native.yml")
BEGIN = "  # BEGIN slurm_metrics"
END = "  # END slurm_metrics"
EXPORTER_JOBS = ["slurm_exporter"]
NATIVE_JOBS = ["slurm_openmetrics", "slurm_openmetrics_jobs", "slurm_openmetrics_partitions",
               "slurm_openmetrics_scheduler", "slurm_openmetrics_jobs_users_accts"]

PCS_COMPAT = os.path.join(q.PROMETHEUS, "rules", "pcs-compat.yml")
NATIVE_60S_JOBS = NATIVE_JOBS[:4]
GUARDS = ["slurm_snapshot:fresh", "slurm_snapshot:nodes_fresh"]
GROUP_RE = re.compile(r"^  - name: (\S+)$")
RECORD_RE = re.compile(r"^      - record: (\S+)$")
INTERVAL_RE = re.compile(r"^\s*scrape_interval:\s*(\S+)\s*$", re.M)
TIMEOUT_RE = re.compile(r"^\s*scrape_timeout:\s*(\S+)\s*$", re.M)

DASHBOARDS = os.path.join(q.REPO, "grafana", "dashboards")
NO_RPC = "No data: neither the Slurm snapshot nor the Slurm exporter reports RPC statistics"
NO_PENDING = "No pending jobs, or no Slurm data: see Slurm data"
# The Slurm Detail panels that only the Slurm snapshot or the Slurm exporter
# feed, and the note each shows when it is empty.
SNAPSHOT_PANELS = {
    "Pending Jobs by Reason": NO_PENDING,
    "Top Pending Reasons (now)": NO_PENDING,
    "Top RPC Message Types (avg time)": NO_RPC,
    "Top Users by RPC Count": NO_RPC,
}
# The Slurm Detail tables with one column that only the Slurm snapshot or the
# Slurm exporter feeds.
SNAPSHOT_COLUMNS = {
    "Partitions": "CPU Load",
    "Top Users (by allocated CPUs)": "Mem Alloc (B)",
    "Top Accounts (by allocated CPUs)": "Mem Alloc (B)",
    "Account Usage": "Mem Used (B)",
}
# The job panels. Slurm's native metrics feed all of them. With the Slurm
# exporter, the panels of JOB_PANELS read the exporter's count of jobs per
# user and state. The exporter has no count for those of NATIVE_JOB_PANELS,
# which read 0 there.
JOB_PANELS = {
    "ParallelCluster.json": ["Jobs Running", "Jobs Pending", "Jobs Over Time"],
    "slurm-detail.json": ["Total Pending Now", "Total Running Now", "Suspended"],
}
NATIVE_JOB_PANELS = {
    "ParallelCluster.json": ["Jobs Completed", "Jobs Failed"],
    "slurm-detail.json": ["Failed (recent)"],
}
# The dashboards with Slurm panels that count, and what their queries hold.
# A missing count reads 0 only while the source of its own figure answered:
# without it the panel shows "No data". No fill reads cluster:slurm_source:up,
# which says that some source supplies data, and not which one.
#   - A node bucket of Cluster Summary reads 0 while Total Nodes has a value.
#   - A job count and a scheduler count read 0 while slurmctld's endpoint for
#     them answered Prometheus's last scrape, or while the Slurm exporter's
#     last scrape held the nodes' CPU totals.
SLURM_DASHBOARDS = ("ParallelCluster.json", "slurm-detail.json")
SOURCE_UP = "cluster:slurm_source:up"
NODE_FILL = "sum(slurm_node_count_per_state) * 0"
EXPORTER_TOTALS = 'slurm_cpus_total{job="slurm_exporter"}'
JOB_FILL = '(vector(0) and on() (up{job="slurm_openmetrics_jobs"} == 1 or %s))' % EXPORTER_TOTALS
SCHEDULER_FILL = '(vector(0) and on() (up{job="slurm_openmetrics_scheduler"} == 1 or %s))' % EXPORTER_TOTALS
FILLS = (NODE_FILL, JOB_FILL, SCHEDULER_FILL)
SLURM_DATA = SOURCE_UP + '{job=""} or on() vector(0)'
JOB_QUERY_RE = re.compile(r'sum\(slurm_jobs_[a-z]+\) or sum\(slurm_user_state_total\{job="slurm_exporter",'
                          r'state="[A-Z]+"\}\) or ' + re.escape(JOB_FILL))
NATIVE_JOB_QUERY_RE = re.compile(r"sum\(slurm_jobs_[a-z]+\) or " + re.escape(JOB_FILL))
# Slurm Detail's scheduler stats, with slurmctld's name of each count and
# the Slurm exporter's. The stats read the scraped series, not the records
# that pcs-compat.yml makes of the first under the name of the second: a
# record appears up to 30 s after the scrape that brings its series back.
SCHEDULER_STATS = {
    "Controller Threads": ("slurm_server_thread_cnt", "slurm_daemon_thread_count"),
    "DBD Agent Queue": ("slurm_slurmdbd_queue_size", "slurm_dbd_agent_queue_size"),
    "Backfill cycles (since sdiag's reset)": ("slurm_bf_cycle_cnt", "slurm_backfill_cycle_counter"),
    "Last Backfill Depth": ("slurm_bf_last_depth", "slurm_backfill_last_depth"),
}
SCHEDULER_QUERY = 'sum(%s{job="slurm_openmetrics_scheduler"}) or sum(%s{job="slurm_exporter"}) or ' + SCHEDULER_FILL
# The Cluster Summary panels that keep a plain "or vector(0)": the two
# 24-hour stats, where a step without data counts as 0 on purpose, and the
# GPU stats, which no Slurm source feeds.
PLAIN_ZERO = ("Idle node-hours (last 24h)", "Idle CPU-hours (last 24h)", "Total GPUs", "Avg GPU Util")
# The node buckets of Cluster Summary and of Slurm Detail's Partitions: each
# sinfo state is in one of them.
NODE_BUCKETS = (
    'state=~"(alloc|mix|comp|boot).*"',
    'state=~"(idle|plnd).*",state!="idle~"',
    'state="idle~"',
    'state=~"(down|drain|drng|fail|failg|inval|unk).*"',
    'state!~"(alloc|mix|comp|boot|idle|plnd|down|drain|drng|fail|failg|inval|unk).*"',
)
PARTITION_FILL = " or sum by(partition) (slurm_partition_node_count) * 0"
DASHBOARD_QUERIES = os.path.join(q.HERE, "promtool", "dashboard_queries_test.yml")
# The queries of the panels of SNAPSHOT_PANELS and SNAPSHOT_COLUMNS: v3.3's
# (b469c81), except the second query of each RPC table, which v3.4 limits to
# the first query's 15 keys, so that each row has both values; the node
# columns of Partitions, one for each bucket of NODE_BUCKETS; and Account
# Usage, which has no query for Slurm's account limits.
SNAPSHOT_TARGETS = {
    "Partitions": [(ref_id, "sum by(partition) (slurm_partition_node_count{%s})%s" % (bucket, PARTITION_FILL))
                   for ref_id, bucket in zip("ABCDE", NODE_BUCKETS)] + [
        ("F", "sum by(partition) (slurm_partition_alloc_cpus)"),
        ("G", "slurm_partition_idle_cpus"),
        ("H", "slurm_partition_cpu_load"),
    ],
    "Pending Jobs by Reason": [("A", "sum by(reason) (slurm_pending_reason_total)")],
    "Top Pending Reasons (now)": [("A", "topk(10, sum by(reason) (slurm_pending_reason_total))")],
    "Top Users (by allocated CPUs)": [
        ("A", 'sum by(username) (slurm_user_cpu_alloc{state="RUNNING"})'),
        ("B", 'sum by(username) (slurm_user_mem_alloc{state="RUNNING"})'),
        ("C", 'sum by(username) (slurm_user_state_total{state="RUNNING"})'),
        ("D", 'sum by(username) (slurm_user_state_total{state="PENDING"})'),
    ],
    "Top Accounts (by allocated CPUs)": [
        ("A", 'sum by(account) (slurm_account_job_state_cpu_alloc{state="RUNNING"})'),
        ("B", 'sum by(account) (slurm_account_job_state_mem_alloc{state="RUNNING"})'),
        ("C", 'sum by(account) (slurm_account_job_state_total{state="RUNNING"})'),
        ("D", 'sum by(account) (slurm_account_job_state_total{state="PENDING"})'),
    ],
    "Account Usage": [
        ("B", 'sum by(account) (slurm_account_job_state_cpu_alloc{state="RUNNING"})'),
        ("D", 'sum by(account) (slurm_account_job_state_mem_alloc{state="RUNNING"})'),
        ("F", 'sum by(account) (slurm_account_job_state_total{state=~"RUNNING|PENDING"})'),
    ],
    "Top RPC Message Types (avg time)": [
        ("A", "topk(15, slurm_rpc_msg_type_avg_time)"),
        ("B", "slurm_rpc_msg_type_count and on(type) topk(15, slurm_rpc_msg_type_avg_time)"),
    ],
    "Top Users by RPC Count": [
        ("A", "topk(15, slurm_rpc_user_count)"),
        ("B", "slurm_rpc_user_total_time and on(user) topk(15, slurm_rpc_user_count)"),
    ],
}
# With data, a table's empty cells would show defaults.noValue too: this
# override keeps them empty, so the note shows only on an empty panel.
KEEP_EMPTY_CELLS = {"matcher": {"id": "byType", "options": "number"},
                    "properties": [{"id": "noValue", "value": ""}]}


def snippet_lines(text):
    """The lines of a snippet as install.sh copies them: the leading comment
    and empty lines skipped, the others indented by two spaces, empty lines
    kept empty."""
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    start = 0
    while start < len(lines) and (lines[start].startswith("#") or lines[start] == ""):
        start += 1
    return ["  " + line if line else "" for line in lines[start:]]


def block_lines(text):
    """The lines between the BEGIN and END lines."""
    lines = text.split("\n")
    return lines[lines.index(BEGIN) + 1:lines.index(END)]


def job_names(lines):
    return list(q.jobs("\n".join(lines) + "\n"))


def panels_by_title(name):
    """The panels of a dashboard by title. Rows are headings, and are left
    out: a row may have the title of its panel."""
    with open(os.path.join(DASHBOARDS, name)) as f:
        found = {}
        for panel in q.walk_panels(json.load(f)["panels"]):
            if panel["type"] == "row":
                continue
            assert panel.get("title") not in found, panel.get("title")
            found[panel.get("title")] = panel
        return found


def queries(name):
    """(panel title, query) for every query of a dashboard."""
    return [(title, target["expr"]) for title, panel in panels_by_title(name).items()
            for target in panel.get("targets") or []]


def rule_groups(text):
    """{group name: [record names in order]} of a rules file."""
    groups, name = {}, None
    for line in text.split("\n"):
        m = GROUP_RE.match(line)
        if m:
            name = m.group(1)
            groups[name] = []
            continue
        m = RECORD_RE.match(line)
        if m:
            groups[name].append(m.group(1))
    return groups


def scrape_settings(block):
    """(scrape_interval, scrape_timeout) of a scrape job's text, None when unset."""
    found = [r.search(block) for r in (INTERVAL_RE, TIMEOUT_RE)]
    return tuple(m.group(1) if m else None for m in found)


def set_slurm_scrape_jobs(config, snippet):
    """installer/common.sh's set_slurm_scrape_jobs on config, as install.sh runs it."""
    return subprocess.run(
        ["bash", "-c", '. "$1/installer/common.sh" && set_slurm_scrape_jobs "$2" "$3"', "_",
         q.REPO, config, snippet],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)


class ScrapeBlockTest(unittest.TestCase):
    def setUp(self):
        self.config = q.read(CONFIG)

    def test_one_block_under_scrape_configs(self):
        lines = self.config.split("\n")
        self.assertEqual((lines.count(BEGIN), lines.count(END)), (1, 1))
        self.assertLess(lines.index("scrape_configs:"), lines.index(BEGIN))
        self.assertLess(lines.index(BEGIN), lines.index(END))

    def test_block_is_the_exporter_snippet(self):
        # So that the unrendered file works as it is, and an exporter run
        # leaves it unchanged.
        self.assertEqual(block_lines(self.config), snippet_lines(q.read(EXPORTER)))
        self.assertEqual(job_names(block_lines(self.config)), EXPORTER_JOBS)

    def test_native_jobs_are_the_pcs_jobs_on_port_6820(self):
        # On the address where slurmctld listens on the head node, with the
        # instance label that the name localhost:6820 gave these series.
        pcs = q.jobs(q.read(PCS_CONFIG))
        native = q.jobs("\n".join(snippet_lines(q.read(NATIVE))) + "\n")
        self.assertEqual(list(native), NATIVE_JOBS)
        for name in NATIVE_JOBS:
            with self.subTest(job=name):
                expected = pcs[name].replace("'__SLURMCTLD_IP__:6817'", "'127.0.0.1:6820'")
                expected, labels = re.subn(r"(labels: \{slurm_endpoint: '[^']+')\}",
                                           r"\1, instance: 'localhost:6820'}", expected)
                self.assertEqual(labels, 1)
                self.assertIn("'127.0.0.1:6820'", native[name])
                self.assertEqual(native[name].rstrip(), expected.rstrip())

    def test_parallelcluster_config_loads_the_compatibility_rules(self):
        # The rules record nothing from the exporter's series, which have
        # other names, and translate the native ones.
        text = q.without_comments(self.config)
        self.assertRegex(text, r"\nrule_files:\n(?:  - \S+\n)*  - /etc/prometheus/rules/pcs-compat\.yml\n"
                               r"(?:  - \S+\n)*\s*\nscrape_configs:\n")


class ScrapeIntervalTest(unittest.TestCase):
    """Every Slurm source refreshes once a minute (design D8, D10)."""

    def test_native_jobs(self):
        for name, text in (("prometheus-pcs.yml", q.read(PCS_CONFIG)),
                           ("scrape-slurm-native.yml", "\n".join(snippet_lines(q.read(NATIVE))) + "\n")):
            found = q.jobs(text)
            for job in NATIVE_60S_JOBS:
                with self.subTest(config=name, job=job):
                    self.assertEqual(scrape_settings(found[job]), ("60s", None))
            with self.subTest(config=name, job="slurm_openmetrics_jobs_users_accts"):
                self.assertEqual(scrape_settings(found["slurm_openmetrics_jobs_users_accts"]), ("120s", "60s"))

    def test_exporter_job(self):
        for name, text in (("prometheus.yml", q.read(CONFIG)), ("scrape-slurm-exporter.yml", q.read(EXPORTER))):
            with self.subTest(config=name):
                self.assertEqual(scrape_settings(q.jobs(text)["slurm_exporter"]), ("60s", "30s"))


class SnapshotRulesTest(unittest.TestCase):
    """The Slurm snapshot's rules in pcs-compat.yml (design "Reference:
    recording rules")."""

    def setUp(self):
        self.text = q.read(PCS_COMPAT)
        self.exprs = q.rule_expressions(self.text)

    def test_snapshot_series_are_read_from_the_monitoring_node(self):
        count = 0
        for expr in self.exprs:
            for name, block in q.selectors(expr):
                if name.startswith("slurm_snapshot_") or name.startswith("node_textfile_"):
                    count += 1
                    with self.subTest(selector=name + (block or "")):
                        self.assertIsNotNone(block)
                        self.assertIn(q.S, block)
        self.assertGreater(count, 0)

    def test_guards_are_read_as_rule_outputs(self):
        count = 0
        for expr in self.exprs:
            for name, block in q.selectors(expr):
                if name in GUARDS:
                    count += 1
                    with self.subTest(expr=expr):
                        self.assertEqual(block, q.RULE_SELECTOR)
        self.assertGreater(count, 0)

    def test_guards_come_first(self):
        groups = rule_groups(self.text)
        self.assertEqual(groups["pcs_slurm_nodes"][:2], GUARDS)
        self.assertNotIn("pcs_slurm_partitions", groups)


class SetSlurmScrapeJobsTest(unittest.TestCase):
    """set_slurm_scrape_jobs on a 0644 copy of prometheus.yml."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.template = q.read(CONFIG)
        self.other_jobs = [j for j in q.jobs(self.template) if j not in EXPORTER_JOBS]

    def copy(self, text):
        path = os.path.join(self.dir, "prometheus.yml")
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, 0o644)
        return path

    def test_both_directions_and_re_runs(self):
        path = self.copy(self.template)
        inode = os.stat(path).st_ino
        for n, (snippet, expected) in enumerate(((NATIVE, NATIVE_JOBS), (NATIVE, NATIVE_JOBS),
                                                 (EXPORTER, EXPORTER_JOBS), (EXPORTER, EXPORTER_JOBS)), 1):
            with self.subTest(run=n, snippet=os.path.basename(snippet)):
                result = set_slurm_scrape_jobs(path, snippet)
                self.assertEqual(result.returncode, 0, result.stderr)
                text = q.read(path)
                lines = text.split("\n")
                self.assertEqual((lines.count(BEGIN), lines.count(END)), (1, 1))
                self.assertEqual(block_lines(text), snippet_lines(q.read(snippet)))
                self.assertEqual(list(q.jobs(text)), expected + self.other_jobs)
        # Back on the exporter, the file is the template again, with its mode
        # and inode.
        self.assertEqual(q.read(path), self.template)
        st = os.stat(path)
        self.assertEqual((stat.S_IMODE(st.st_mode), st.st_ino), (0o644, inode))

    def test_a_file_without_both_markers_is_left_alone(self):
        lines = self.template.split("\n")
        for label, drop in (("no markers", (BEGIN, END)), ("no END", (END,)), ("no BEGIN", (BEGIN,))):
            with self.subTest(copy=label):
                text = "\n".join(line for line in lines if line not in drop)
                path = self.copy(text)
                result = set_slurm_scrape_jobs(path, NATIVE)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(q.read(path), text)


class DashboardNotesTest(unittest.TestCase):
    """The Slurm panels say in place which source feeds them."""

    def setUp(self):
        self.detail = panels_by_title("slurm-detail.json")

    def test_failed_is_recent(self):
        self.assertNotIn("Failed (since boot)", self.detail)
        self.assertIn("MinJobAge", self.detail["Failed (recent)"]["description"])

    def test_empty_panels_say_why(self):
        for title, note in sorted(SNAPSHOT_PANELS.items()):
            with self.subTest(panel=title):
                panel = self.detail[title]
                self.assertEqual(panel["fieldConfig"]["defaults"]["noValue"], note)
                self.assertIn("Slurm snapshot", panel["description"])
                self.assertNotIn("Needs the Slurm exporter", panel["description"])
                # The other overrides, if any, give a column its unit.
                overrides = panel["fieldConfig"]["overrides"]
                self.assertEqual(overrides[0], KEEP_EMPTY_CELLS)
                for override in overrides[1:]:
                    self.assertEqual([prop["id"] for prop in override["properties"]], ["unit"])

    def test_column_descriptions_name_their_column(self):
        for title, column in sorted(SNAPSHOT_COLUMNS.items()):
            with self.subTest(panel=title):
                panel = self.detail[title]
                self.assertIn("The %s column" % column, panel["description"])
                self.assertIn("Slurm snapshot", panel["description"])
                self.assertNotIn("column needs the Slurm exporter", panel["description"])
                self.assertNotIn("noValue", panel["fieldConfig"]["defaults"])
                organize = [t for t in panel["transformations"] if t["id"] == "organize"]
                self.assertIn(column, organize[0]["options"]["renameByName"].values())

    def test_queries(self):
        self.assertEqual(sorted(SNAPSHOT_TARGETS), sorted(set(SNAPSHOT_PANELS) | set(SNAPSHOT_COLUMNS)))
        for title, targets in sorted(SNAPSHOT_TARGETS.items()):
            with self.subTest(panel=title):
                found = [(t["refId"], t["expr"]) for t in self.detail[title]["targets"]]
                self.assertEqual(found, targets)

    def test_job_panels_count_on_both_paths(self):
        for name, titles in sorted(JOB_PANELS.items()):
            panels = panels_by_title(name)
            for title in titles:
                with self.subTest(dashboard=name, panel=title):
                    description = panels[title]["description"]
                    self.assertIn("From Slurm's native metrics", description)
                    self.assertIn("With the Slurm exporter, from its count of jobs per user and state", description)
                    self.assertNotIn("reads 0", description)
                    for target in panels[title]["targets"]:
                        self.assertRegex(target["expr"], "^%s$" % JOB_QUERY_RE.pattern)

    def test_job_panels_without_a_count_from_the_exporter(self):
        for name, titles in sorted(NATIVE_JOB_PANELS.items()):
            panels = panels_by_title(name)
            for title in titles:
                with self.subTest(dashboard=name, panel=title):
                    self.assertIn("reads 0 with the Slurm exporter", panels[title]["description"])
                    for target in panels[title]["targets"]:
                        self.assertRegex(target["expr"], "^%s$" % NATIVE_JOB_QUERY_RE.pattern)

    def test_panels_without_a_source_are_gone(self):
        # No Slurm metrics path has a series for Slurm's licenses or for the
        # account limits.
        self.assertNotIn("Slurm Licenses", self.detail)
        self.assertNotIn("Account Quota Utilization", self.detail)
        text = q.read(os.path.join(DASHBOARDS, "slurm-detail.json"))
        for word in ("slurm_lic_", "_limit", "License", "Limit", "Quota"):
            with self.subTest(word=word):
                self.assertNotIn(word, text)
        usage = self.detail["Account Usage"]
        self.assertIn("Slurm's account limits are not shown", usage["description"])
        organize = [t for t in usage["transformations"] if t["id"] == "organize"][0]["options"]
        self.assertEqual(sorted(organize["renameByName"].values()),
                         ["Account", "CPU Used", "Jobs Used", "Mem Used (B)"])
        self.assertEqual(sorted(organize["renameByName"]), sorted(organize["indexByName"]))

    def test_partitions_has_a_column_for_each_node_bucket(self):
        organize = [t for t in self.detail["Partitions"]["transformations"] if t["id"] == "organize"][0]["options"]
        columns = sorted(organize["indexByName"], key=organize["indexByName"].get)
        self.assertEqual([organize["renameByName"][name] for name in columns],
                         ["Partition", "Nodes Busy", "Nodes Idle", "Powered down", "Nodes Down/Drain",
                          "Reserved/other", "CPUs Alloc", "CPUs Idle", "CPU Load"])
        self.assertIn("CPUs Idle counts the CPUs of powered-down nodes as idle",
                      self.detail["Partitions"]["description"])

    def test_backfill_cycles(self):
        self.assertNotIn("Backfill Cycles (since boot)", self.detail)
        stat = self.detail["Backfill cycles (since sdiag's reset)"]
        self.assertIn("midnight UTC", stat["description"])
        self.assertIn("slurmctld restarts", stat["description"])
        # The rate reads the count under a counter's name.
        self.assertEqual([t["expr"] for t in self.detail["Backfill Cycles per Minute"]["targets"]],
                         ["sum(rate(slurm_backfill_cycles_total[5m])) * 60"])
        self.assertIn("slurm_backfill_cycles_total", rule_groups(q.read(PCS_COMPAT))["pcs_slurm_scheduler"])


class MissingSourceTest(unittest.TestCase):
    """With no Slurm source, Cluster Summary and Slurm Detail show "No data",
    not an empty cluster, and a stat says whether the Slurm data is current."""

    def test_slurm_data_stat_comes_first(self):
        for name in SLURM_DASHBOARDS:
            with self.subTest(dashboard=name):
                with open(os.path.join(DASHBOARDS, name)) as f:
                    first = json.load(f)["panels"][0]
                self.assertEqual((first["type"], first["title"]), ("stat", "Slurm data"))
                self.assertEqual([t["expr"] for t in first["targets"]], [SLURM_DATA])
                mappings = first["fieldConfig"]["defaults"]["mappings"]
                self.assertEqual(len(mappings), 1)
                self.assertEqual({value: (m["text"], m["color"]) for value, m in mappings[0]["options"].items()},
                                 {"1": ("Current", "green"), "0": ("Missing", "red")})
                for phrase in ("Current:", "Missing:", "Slurm exporter", "Slurm snapshot", "native metrics"):
                    self.assertIn(phrase, first["description"])

    def test_a_missing_count_reads_0_only_while_its_own_source_answered(self):
        filled = dict.fromkeys(FILLS, 0)
        for name in SLURM_DASHBOARDS:
            for title, expr in queries(name):
                with self.subTest(dashboard=name, panel=title):
                    # Only the Slurm data stat reads the rule that says
                    # whether some source supplies data.
                    self.assertEqual(SOURCE_UP in expr, title == "Slurm data")
                    if title == "Slurm data" or title in PLAIN_ZERO or title == "Partitions":
                        continue
                    fills = [fill for fill in FILLS if expr.endswith(" or " + fill)]
                    if not fills:
                        # A query without a fill holds no 0 of its own.
                        self.assertNotIn("vector(0)", expr)
                        self.assertNotIn("* 0", expr)
                        continue
                    filled[fills[0]] += 1
                    head = expr[:-len(" or " + fills[0])]
                    self.assertNotIn("vector(0)", head)
                    self.assertNotIn("* 0", head)
                    # Each kind of count has the fill of its own source.
                    self.assertEqual(fills[0], NODE_FILL if head.startswith("sum(slurm_node_count_per_state{")
                                     else JOB_FILL if head.startswith("sum(slurm_jobs_") else SCHEDULER_FILL)
        self.assertEqual(filled, {NODE_FILL: 5, JOB_FILL: 11, SCHEDULER_FILL: 4})

    def test_scheduler_stats_read_the_scraped_series(self):
        detail = panels_by_title("slurm-detail.json")
        rules = q.read(PCS_COMPAT)
        for title, (native, exporter) in sorted(SCHEDULER_STATS.items()):
            with self.subTest(panel=title):
                self.assertEqual([t["expr"] for t in detail[title]["targets"]],
                                 [SCHEDULER_QUERY % (native, exporter)])
                # The same two names as the rule that records the first
                # under the name of the second.
                self.assertIn('      - record: %s\n        expr: %s{job=~"slurm_openmetrics.*"}\n'
                              % (exporter, native), rules)

    def test_no_slurm_panel_shows_0_for_no_value(self):
        for name in SLURM_DASHBOARDS:
            for title, panel in panels_by_title(name).items():
                if title in ("Total GPUs", "Avg GPU Util"):
                    continue
                with self.subTest(dashboard=name, panel=title):
                    config = panel.get("fieldConfig") or {}
                    self.assertNotEqual((config.get("defaults") or {}).get("noValue"), "0")
                    for override in config.get("overrides") or []:
                        self.assertNotIn({"id": "noValue", "value": "0"}, override["properties"])

    def test_cluster_summary_counts_each_node_in_one_bucket(self):
        summary = panels_by_title("ParallelCluster.json")
        buckets = ("Nodes Allocated", "Nodes Idle", "Powered down", "Nodes Down/Drain", "Reserved/other")
        for title, bucket in zip(buckets, NODE_BUCKETS):
            with self.subTest(panel=title):
                self.assertEqual([t["expr"] for t in summary[title]["targets"]],
                                 ["sum(slurm_node_count_per_state{%s}) or %s" % (bucket, NODE_FILL)])
        self.assertEqual([t["expr"] for t in summary["Total Nodes"]["targets"]], ["sum(slurm_node_count_per_state)"])
        for title in buckets:
            self.assertIn(title, summary["Total Nodes"]["description"])
        self.assertIn("idle~", summary["Powered down"]["description"])
        self.assertIn("without those of powered-down nodes", summary["CPUs Idle"]["description"])
        # The CPUs come from the rules that count each node once.
        for title, state in (("CPUs Allocated", "allocated"), ("CPUs Idle", "idle")):
            self.assertEqual([t["expr"] for t in summary[title]["targets"]],
                             ['sum(cluster:slurm_cpus:sum{job="",state="%s"})' % state])
        self.assertEqual([t["legendFormat"] for t in summary["Node States"]["targets"]],
                         ["Allocated", "Mixed", "Idle", "Powered down", "Down", "Drain", "Reserved/other"])

    def test_the_promtool_cases_run_the_panels_queries(self):
        # promtool/dashboard_queries_test.yml runs the queries on series. Its
        # queries are the panels', and it has every query with the fill.
        text = q.read(DASHBOARD_QUERIES)
        section = text[text.index("  # Cluster Summary, Slurm Detail and Compute Node List"):]
        tested = set(re.findall(r"^      - expr: (.*)$", section, re.M))
        self.assertGreater(len(tested), 30)
        on_panels = {expr for name in SLURM_DASHBOARDS + ("compute-node-list.json",) for _, expr in queries(name)}
        for expr in sorted(tested):
            if expr.endswith(" == sum(slurm_node_count_per_state)"):
                continue                                # the sum of the buckets against Total Nodes
            with self.subTest(expr=expr):
                self.assertIn(expr, on_panels)
        for name in SLURM_DASHBOARDS:
            for title, expr in queries(name):
                if expr.endswith(FILLS) or title == "Slurm data":
                    with self.subTest(dashboard=name, panel=title):
                        self.assertIn(expr, tested)


if __name__ == "__main__":
    unittest.main()
