"""The four dashboard fixes of design "Dashboard fixes (F9, F10, R14, EFS "IA")",
AC 47-50 (U): the variables, links and expressions in the dashboard JSON.
promtool runs the R14 and F10 expressions (promtool/dashboard_fixes_test.yml).

Also Compute Node List: one row for each node with the number of its jobs
and of their users, the jobs in a table of their own, and no job from a job
list that is too old. promtool runs those queries
(promtool/dashboard_queries_test.yml)."""
import json
import os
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
    """EFS "IA" (AC 50): series C asks for the storage class CloudWatch reports."""

    def test_infrequent_access_line(self):
        self.assertNotIn("InfrequentAccess", read("storage.json"))
        targets = {t["refId"]: t for t in panel(load("storage.json"), "EFS Storage Bytes")["targets"]}
        self.assertEqual(targets["C"]["expr"], 'aws_efs_storage_bytes_average{storage_class="IA"}')
        self.assertEqual(targets["C"]["legendFormat"], "IA {{file_system_id}}")


if __name__ == "__main__":
    unittest.main()
