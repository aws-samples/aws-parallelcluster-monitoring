"""The four dashboard fixes of design "Dashboard fixes (F9, F10, R14, EFS "IA")",
AC 47-50 (U): the variables, links and expressions in the dashboard JSON.
promtool runs the R14 and F10 expressions (promtool/dashboard_fixes_test.yml).

Also Compute Node List: one row for each node with the number of its jobs
and of their users, the jobs in a table of their own, and no job from a job
list that is too old. promtool runs those queries
(promtool/dashboard_queries_test.yml).

And Storage: the panels read the gauges of the CloudWatch exporter, each a
Sum or an Average over one period. promtool runs their queries
(promtool/storage_queries_test.yml)."""
import json
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
DASHBOARDS = os.path.normpath(os.path.join(HERE, os.pardir, os.pardir, "grafana", "dashboards"))

F9_QUERY = 'label_values(node_uname_info{job="ec2_instances",instance_name="HeadNode"}, instance_id)'
# Review finding 61: only the node's own node_uname_info series, one step every 15 s.
F10_QUERY = ('query_result(sort_desc(max by (instance_id) (max_over_time('
             'timestamp(node_uname_info{nodename="$node"})[$__range:15s]))))')
F10_REGEX = '/instance_id="([^"]+)"/'
LIST_LINK = ('/grafana/d/compute-node-details/?var-node=${__data.fields["Node Name"]}'
             '&var-node_instance_id=${__data.fields["Instance ID"]}')
# The idle nodes are those in the sinfo states idle and plnd, without the
# powered-down nodes (idle~). The idle CPUs are those of Cluster Summary's
# CPUs Idle, which a recording rule counts once for each node.
R14 = {
    "Idle node-hours (last 24h)": (
        "Idle nodes (sinfo states idle and plnd, without powered-down nodes)",
        'avg_over_time((sum(slurm_node_count_per_state{state=~"(idle|plnd).*", state!~".*~.*"}) or vector(0))'
        '[24h:5m]) * 24'),
    "Idle CPU-hours (last 24h)": (
        "Idle CPUs of the nodes that have an instance (CPUs Idle)",
        'avg_over_time((sum(cluster:slurm_cpus:sum{job="",state="idle"}) or vector(0))[24h:5m]) * 24'),
}
R14_DESCRIPTION = (" summed over the 5-minute steps of the last 24 hours. Steps without data count as 0, "
                   "so on a head or login node with less than 24 hours of data the value covers only that time.")
# Compute Node List: the jobs on each compute node, and the guard that hides
# them when the job list (slurm_jobs.prom) is more than 150 s old.
JOB_NODES = ('slurm_job_node * on(node_addr) group_left(instance_id, nodename) '
             'label_replace(node_uname_info{instance_name="Compute"}, "node_addr", "$1", "instance", "(.+):[0-9]+")')
JOBS_FRESH = 'slurm_snapshot:jobs_fresh{job=""}'
PER_NODE = ('(count by (instance_id) (max by (instance_id, %s) (' + JOB_NODES + ')) or on(instance_id) '
            '(max by (instance_id) (node_uname_info{instance_name="Compute"}) * 0)) and on() ' + JOBS_FRESH)
JOB_ROWS = "max by (instance_id, nodename, jobid, jobname, user) (" + JOB_NODES + ") and on() " + JOBS_FRESH
NO_JOBS = "No running jobs, or the job list is more than 150 s old"

EXPORTER_CONFIG = os.path.normpath(os.path.join(DASHBOARDS, os.pardir, os.pardir, "cloudwatch-exporter", "config.yml"))
STORAGE_QUERIES = os.path.join(HERE, "promtool", "storage_queries_test.yml")
# Storage: bytes and operations per second are the Sum over one period,
# divided by the period's 60 seconds. EFS has a Sum only for the minutes with
# traffic, so its panel reads 0 in the others, for the file systems that
# report their permitted throughput.
PER_SECOND = "sum by (file_system_id) (%s) / 60"
EFS_PER_SECOND = "(" + PER_SECOND + ") or (sum by (file_system_id) (aws_efs_permitted_throughput_average) * 0)"
STORAGE_PER_SECOND = {
    "FSx Throughput (bytes/sec)": (PER_SECOND, "Bps", ("aws_fsx_data_read_bytes_sum", "aws_fsx_data_write_bytes_sum")),
    "FSx IOPS": (PER_SECOND, "iops", ("aws_fsx_data_read_operations_sum", "aws_fsx_data_write_operations_sum",
                                      "aws_fsx_metadata_operations_sum")),
    "EFS Throughput (bytes/sec)": (EFS_PER_SECOND, "Bps", (
        "aws_efs_data_read_iobytes_sum", "aws_efs_data_write_iobytes_sum", "aws_efs_metadata_iobytes_sum")),
}
# CloudWatch has these for each file server or storage target, in percent.
STORAGE_HIGHEST = {
    "CPU Utilization": "aws_fsx_cpuutilization_average",
    "FSx CPU Utilization %": "aws_fsx_cpuutilization_average",
    "Disk IOPS Util %": "aws_fsx_disk_iops_utilization_average",
    "FSx Disk Throughput Utilization %": "aws_fsx_file_server_disk_throughput_utilization_average",
}


def read(*parts):
    with open(os.path.join(DASHBOARDS, *parts)) as f:
        return f.read()


def load(*parts):
    return json.loads(read(*parts))


def variable(dashboard, name):
    found = [v for v in dashboard["templating"]["list"] if v["name"] == name]
    assert len(found) == 1, name
    return found[0]


def panels(dashboard):
    def walk(items):
        for p in items:
            yield p
            for nested in walk(p.get("panels") or []):
                yield nested
    return list(walk(dashboard["panels"]))


def panel(dashboard, title):
    found = [p for p in panels(dashboard) if p.get("title") == title]
    assert len(found) == 1, title
    return found[0]


def exporter_metrics():
    """{series name: (period_seconds, range_seconds)} for the metrics of
    cloudwatch-exporter/config.yml. The exporter names a series
    aws_<namespace>_<metric>_<statistic>, in snake case. Its range is 600 s
    where the file sets none."""
    with open(EXPORTER_CONFIG) as f:
        blocks = re.split(r"^  - aws_namespace: AWS/", f.read(), flags=re.M)[1:]
    metrics = {}
    for block in blocks:
        fields = dict(re.findall(r"^    ([a-z_]+): (.*)$", block, re.M))
        metric = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", fields["aws_metric_name"]).lower()
        for statistic in fields["aws_statistics"].strip("[]").split(","):
            name = "aws_%s_%s_%s" % (block.split("\n")[0].lower(), metric, statistic.strip().lower())
            metrics[name] = (int(fields["period_seconds"]), int(fields.get("range_seconds", 600)))
    return metrics


class HeadNodeDetailsTest(unittest.TestCase):
    """F9 (AC 47, U): the hidden instance_id variable lists only the head node."""

    def test_instance_id_selects_the_head_node(self):
        v = variable(load("pcluster", "head-node-details.json"), "instance_id")
        self.assertEqual((v["query"], v["definition"]), (F9_QUERY, F9_QUERY))
        self.assertIn('instance_name="HeadNode"', v["query"])
        self.assertEqual((v["type"], v["hide"], v["regex"]), ("query", 2, ""))


class ComputeNodeDetailsTest(unittest.TestCase):
    """F10 (AC 48, U): the node's instances, newest first, in the query's order."""

    def test_node_instance_id_lists_the_newest_instance_first(self):
        v = variable(load("compute-node-details.json"), "node_instance_id")
        self.assertEqual((v["query"], v["definition"], v["regex"]), (F10_QUERY, F10_QUERY, F10_REGEX))
        self.assertEqual((v["sort"], v["refresh"], v["type"], v["hide"]), (0, 2, "query", 2))


class ListLinksTest(unittest.TestCase):
    """F10 (AC 48, U): the row links of Compute Node List and Login Node List
    open the clicked row's instance. Compute Node List has two tables, the
    nodes and their jobs, with the same link."""

    def test_links_pass_the_instance_id(self):
        for parts, count in ((("compute-node-list.json",), 2), (("pcs", "login-node-list.json"), 1)):
            tables = [p for p in panels(load(*parts)) if p["type"] == "table"]
            self.assertEqual(len(tables), count, parts)
            for table in tables:
                with self.subTest(dashboard="/".join(parts), table=table["title"]):
                    self.assertEqual([l["url"] for l in table["fieldConfig"]["defaults"]["links"]], [LIST_LINK])
                    # The link reads the "Node Name" and "Instance ID" fields: the table must keep
                    # them, visible.
                    organize = [t for t in table["transformations"] if t["id"] == "organize"]
                    self.assertEqual(len(organize), 1)
                    options = organize[0]["options"]
                    self.assertEqual(options["renameByName"]["nodename"], "Node Name")
                    self.assertEqual(options["renameByName"]["instance_id"], "Instance ID")
                    for field in ("nodename", "instance_id"):
                        self.assertFalse(options["excludeByName"].get(field, False))
                    for override in table["fieldConfig"].get("overrides", []):
                        if override["matcher"].get("options") in ("Instance ID", "instance_id", "Node Name",
                                                                  "nodename"):
                            for prop in override["properties"]:
                                self.assertFalse(prop["id"] == "custom.hidden" and prop["value"], override)


class ComputeNodeListTest(unittest.TestCase):
    """The node table has one row for each node, and the jobs have a table
    of their own. A target that returns one series for each job would add a
    row for each job to the node table."""

    def setUp(self):
        dashboard = load("compute-node-list.json")
        self.nodes = panel(dashboard, "Compute Nodes (click row for details)")
        self.jobs = panel(dashboard, "Jobs on compute nodes")

    @staticmethod
    def organize(table):
        return [t for t in table["transformations"] if t["id"] == "organize"][0]["options"]

    @staticmethod
    def columns(options):
        """The renamed columns, in the order of indexByName."""
        return [options["renameByName"][name] for name in sorted(options["indexByName"],
                                                                 key=options["indexByName"].get)]

    def test_node_table_counts_jobs_and_users(self):
        targets = {t["refId"]: t["expr"] for t in self.nodes["targets"]}
        self.assertEqual(sorted(targets), list("ABCDEFGHI"))
        self.assertEqual((targets["H"], targets["I"]), (PER_NODE % "jobid", PER_NODE % "user"))
        # Every other target has one series for each node: it reads no job.
        for ref_id in "ABCDEFG":
            self.assertNotIn("slurm_job_node", targets[ref_id])
        options = self.organize(self.nodes)
        self.assertEqual(self.columns(options),
                         ["Node Name", "Jobs", "Users", "Instance ID", "Instance Type", "Queue", "CPU %", "Memory %",
                          "Disk %", "Load / Core", "Network (B/s)", "Uptime"])
        self.assertEqual(sorted(options["renameByName"]), sorted(options["indexByName"]))
        # The labels that have no column of their own are hidden: the node
        # type (ParallelCluster) and the node group (AWS PCS) among them.
        for name in ("pc_node_type", "node_group_id", "Value #G"):
            self.assertTrue(options["excludeByName"][name], name)
        for name in ("Value #H", "Value #I"):
            self.assertNotIn(name, options["excludeByName"])

    def test_job_table_lists_each_job_on_each_node(self):
        self.assertEqual([(t["expr"], t["format"], t["instant"]) for t in self.jobs["targets"]],
                         [(JOB_ROWS, "table", True)])
        options = self.organize(self.jobs)
        self.assertEqual(self.columns(options), ["Node Name", "Job ID", "User", "Job Name", "Instance ID"])
        self.assertEqual(options["excludeByName"], {"Time": True, "Value": True})
        # Under the node table, without overlap.
        self.assertEqual(self.jobs["gridPos"]["y"], self.nodes["gridPos"]["y"] + self.nodes["gridPos"]["h"])

    def test_no_job_from_an_old_job_list(self):
        for table in (self.nodes, self.jobs):
            for target in table["targets"]:
                if "slurm_job_node" in target["expr"]:
                    with self.subTest(table=table["title"], target=target["refId"]):
                        self.assertTrue(target["expr"].endswith(" and on() " + JOBS_FRESH))
        defaults = self.jobs["fieldConfig"]["defaults"]
        self.assertEqual(defaults["noValue"], NO_JOBS)
        # With rows, a cell without a value, such as the name of a job that
        # has none, stays empty: the note shows only on an empty table.
        self.assertEqual(self.jobs["fieldConfig"]["overrides"],
                         [{"matcher": {"id": "byType", "options": "string"},
                           "properties": [{"id": "noValue", "value": ""}]}])
        self.assertIn("150 s", self.nodes["description"])

    def test_no_grafana_6_table_keys(self):
        for key in ("showHeader", "sort"):
            self.assertNotIn(key, self.nodes)
        self.assertTrue(self.nodes["options"]["showHeader"])


class ClusterSummaryTest(unittest.TestCase):
    """R14 (AC 49): the idle-waste stats zero-fill inside the 24-hour subquery."""

    def test_idle_stats(self):
        dashboard = load("ParallelCluster.json")
        for title, (what, expr) in sorted(R14.items()):
            with self.subTest(panel=title):
                p = panel(dashboard, title)
                self.assertEqual([t["expr"] for t in p["targets"]], [expr])
                self.assertEqual(p["description"], what + R14_DESCRIPTION)


class StorageTest(unittest.TestCase):
    """The Storage dashboard's queries, against cloudwatch-exporter/config.yml."""

    def setUp(self):
        self.dashboard = load("storage.json")
        self.queries = [t["expr"] for p in panels(self.dashboard) for t in p.get("targets") or []]
        self.metrics = exporter_metrics()

    def test_infrequent_access_line(self):
        # EFS "IA" (AC 50): series C asks for the storage class CloudWatch reports.
        self.assertNotIn("InfrequentAccess", read("storage.json"))
        targets = {t["refId"]: t for t in panel(load("storage.json"), "EFS Storage Bytes")["targets"]}
        self.assertEqual(targets["C"]["expr"], 'aws_efs_storage_bytes_average{storage_class="IA"}')
        self.assertEqual(targets["C"]["legendFormat"], "IA {{file_system_id}}")

    def test_no_rate_of_a_gauge(self):
        # The exporter's series are gauges. rate() of equal Sums is 0, and a
        # Sum that falls a little reads as a counter reset.
        self.assertTrue(self.queries)
        for expr in self.queries:
            with self.subTest(expr=expr):
                self.assertIsNone(re.search(r"\b(rate|irate|increase|delta|deriv)\s*\(", expr))

    def test_sums_divided_by_their_period(self):
        for title, (form, unit, names) in sorted(STORAGE_PER_SECOND.items()):
            with self.subTest(panel=title):
                p = panel(self.dashboard, title)
                self.assertEqual([t["expr"] for t in p["targets"]], [form % name for name in names])
                self.assertEqual(p["fieldConfig"]["defaults"]["unit"], unit)
                for name in names:
                    self.assertEqual(self.metrics[name][0], 60, name)
        # No other query divides.
        divided = [form % name for form, _, names in STORAGE_PER_SECOND.values() for name in names]
        self.assertEqual([expr for expr in self.queries if "/" in expr and expr not in divided], [])

    def test_one_minute_requested_for_the_one_minute_metrics(self):
        # With the exporter's default range of 600 s, a minute without a
        # datapoint repeats the last one: one minute of writing to EFS would
        # read as ten.
        for name, (period, seconds) in sorted(self.metrics.items()):
            with self.subTest(metric=name):
                self.assertEqual(seconds, 60 if period == 60 else 600)
        self.assertEqual(sorted(name for name, (period, _) in self.metrics.items() if period != 60),
                         ["aws_efs_storage_bytes_average"])

    def test_one_list_request_for_each_metric_every_ten_minutes(self):
        self.assertEqual(len(self.metrics), 17)
        self.assertNotIn("aws_efs_total_iobytes_sum", self.metrics)
        with open(EXPORTER_CONFIG) as f:
            self.assertEqual(re.findall(r"^list_metrics_cache_ttl: (.*)$", f.read(), re.M), ["600"])

    def test_utilization_is_the_highest_of_a_file_system_in_percent(self):
        for title, name in sorted(STORAGE_HIGHEST.items()):
            with self.subTest(panel=title):
                p = panel(self.dashboard, title)
                self.assertEqual([t["expr"] for t in p["targets"]], ["max by (file_system_id) (%s)" % name])
                self.assertEqual(p["fieldConfig"]["defaults"]["unit"], "percent")
        self.assertEqual([expr for expr in self.queries if "* 100" in expr], [])

    def test_stats_name_each_file_system_and_show_no_zero_without_data(self):
        stats = [p for p in panels(self.dashboard) if p["type"] == "stat"]
        self.assertEqual(len(stats), 8)
        for p in stats:
            with self.subTest(panel=p["title"], y=p["gridPos"]["y"]):
                self.assertEqual([t["legendFormat"] for t in p["targets"]], ["{{file_system_id}}"])
                self.assertEqual(p["options"]["textMode"], "value_and_name")
        self.assertNotIn("noValue", read("storage.json"))

    def test_each_panel_says_where_its_figure_comes_from(self):
        for p in panels(self.dashboard):
            if p["type"] in ("row", "text"):
                continue
            with self.subTest(panel=p["title"], y=p["gridPos"]["y"]):
                self.assertIn("Source: ", p["description"])
                self.assertRegex(p["description"], r"reach the dashboard .* late\.$")
        about = panels(self.dashboard)[0]
        self.assertEqual(about["type"], "text")
        self.assertIn("other clusters", about["options"]["content"])

    def test_the_promtool_cases_run_the_panels_queries(self):
        with open(STORAGE_QUERIES) as f:
            tested = set(re.findall(r"^      - expr: (.*)$", f.read(), re.M))
        for expr in sorted(tested):
            with self.subTest(expr=expr):
                self.assertIn(expr, self.queries)
        for expr in self.queries:
            if "sum by" in expr or "max by" in expr:
                with self.subTest(expr=expr):
                    self.assertIn(expr, tested)


if __name__ == "__main__":
    unittest.main()
