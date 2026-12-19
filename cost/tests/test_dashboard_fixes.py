"""The four dashboard fixes of design "Dashboard fixes (F9, F10, R14, EFS "IA")",
AC 47-50 (U): the variables, links and expressions in the dashboard JSON.
promtool runs the R14 and F10 expressions (promtool/dashboard_fixes_test.yml).

Also Compute Node List: one row for each node with the number of its jobs
and of their users, the jobs in a table of their own, and no job from a job
list that is too old. promtool runs those queries
(promtool/dashboard_queries_test.yml).

And Storage: the panels read the gauges of the CloudWatch exporter, each a
Sum or an Average over one period. promtool runs their queries
(promtool/storage_queries_test.yml).

And the GPU figures: GPU Health counts the XID errors that dcgm-exporter
counted in its window, for one fleet, and says when a GPU of that fleet
serves no count. The cluster's GPU figures leave out the GPUs of RES
desktops, and GPU Node Details shows a node of the fleet that its Fleet
variable names. promtool runs their queries (promtool/gpu_health_test.yml)."""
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
# The same form for the two other dashboards whose node can get a new
# instance: a RES desktop's node_exporter series, and a GPU node's
# dcgm-exporter series.
F10_RES_QUERY = ('query_result(sort_desc(max by (instance_id) (max_over_time('
                 'timestamp(node_uname_info{instance_name="RES",nodename="$node"})[$__range:15s]))))')
F10_GPU_QUERY = ('query_result(sort_desc(max by (instance_id) (max_over_time('
                 'timestamp(DCGM_FI_DEV_GPU_UTIL_RATIO{instance_name="$fleet",hostname="$gpu_node"})'
                 '[$__range:15s]))))')
GPU_LIST_LINK = ('/grafana/d/hpcsyl6zhqk/?var-gpu_node=${__data.fields.hostname}'
                 '&var-instance_id=${__data.fields["Instance ID"]}')
RES_LIST_LINK = ('/grafana/d/res-node-details/?var-node=${__data.fields["Node Name"]}'
                 '&var-node_instance_id=${__data.fields["Instance ID"]}')
# A desktop's GPU % on RES Node List also links to the desktop on GPU Node
# Details, which lists the compute nodes unless its Fleet variable names
# RES. Grafana shows a column's link and the row link in one menu.
RES_GPU_LINK = ('/grafana/d/hpcsyl6zhqk/?var-fleet=RES&var-gpu_node=${__data.fields["Node Name"]}'
                '&var-instance_id=${__data.fields["Instance ID"]}')
# (dashboard, its tables, their row link, {field: the name that the link reads it by}).
LISTS = (
    (("compute-node-list.json",), 2, LIST_LINK, {"nodename": "Node Name", "instance_id": "Instance ID"}),
    (("pcs", "login-node-list.json"), 1, LIST_LINK, {"nodename": "Node Name", "instance_id": "Instance ID"}),
    (("gpu-node-list.json",), 1, GPU_LIST_LINK, {"hostname": "hostname", "instance_id": "Instance ID"}),
    (("res-node-list.json",), 1, RES_LIST_LINK, {"nodename": "Node Name", "instance_id": "Instance ID"}),
)
# The four dashboards that were written anew. Links and bookmarks carry
# their uids and their template variables' names (/grafana/d/<uid>/?var-<name>=),
# so these stay: {file: (uid, title, the variables, the last being the hidden
# one that holds the instance ID)}.
REBUILT = {
    ("compute-node-details.json",): ("compute-node-details", "Compute Node Details", ["node", "node_instance_id"]),
    ("res-node-details.json",): ("res-node-details", "RES Node Details", ["node", "node_instance_id"]),
    ("pcluster", "head-node-details.json"): ("head-node-details", "HeadNode Details", ["instance_id"]),
    ("gpu.json",): ("hpcsyl6zhqk", "GPU Node Details", ["fleet", "gpu_node", "instance_id"]),
}
NODE_DASHBOARDS = [parts for parts in sorted(REBUILT) if parts != ("gpu.json",)]
LINK_TITLES = ["Cluster Summary", "Slurm Detail", "Compute Node List", "GPU Node List", "GPU Health", "Cluster Costs",
               "Storage"]
# The keys of a dashboard that was imported from grafana.com, and the key
# that names a data source: the dashboards read the default one.
IMPORT_KEYS = ("gnetId", "iteration", "__inputs", "__requires", "datasource")
# The series that their sources update every 30 seconds, while Prometheus
# scrapes every 5 seconds: the EFA counters and dcgm-exporter's.
SLOW_SOURCE_RE = re.compile(r"node_amazonefa_|DCGM_")
RATE_RE = re.compile(r"\b(irate|rate|increase)\(([A-Za-z_:][A-Za-z0-9_:]*)\{[^}]*\}\[([^\]]*)\]\)")
SWAP_PROMTOOL = os.path.join(HERE, "promtool", "dashboard_fixes_test.yml")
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

REPO = os.path.normpath(os.path.join(DASHBOARDS, os.pardir, os.pardir))
EXPORTER_CONFIG = os.path.join(REPO, "cloudwatch-exporter", "config.yml")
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
# GPU Health: the XID errors that dcgm-exporter counted in its window of 5
# minutes, for the fleet that the dashboard's Fleet variable selects. The
# counters file is the one of the directory that the container mounts.
COUNTERS = os.path.join(REPO, "dcgm", "counters.csv")
COMPUTE_GPU_YML = os.path.join(REPO, "compose", "compute.gpu.yml")
COUNTERS_DIR = "/etc/aws-parallelcluster-monitoring/dcgm"
GPU_QUERIES = os.path.join(HERE, "promtool", "gpu_health_test.yml")
FLEET = '{instance_name="$fleet"}'
COMPUTE = '{instance_name="Compute"}'
FLEET_QUERY = "label_values(DCGM_FI_DEV_GPU_UTIL_RATIO, instance_name)"
XID_COUNT = "DCGM_EXP_XID_ERRORS_COUNT" + FLEET
# A GPU counts once, whatever the number of its XID codes. Without a GPU
# that has an error, the stat reads -1 while a GPU of the fleet serves no
# count, which the panel shows as a text, and 0 when every GPU serves it. It
# has no value for a fleet without GPUs.
XID_STAT = ("count(max by (instance_id, gpu) (max_over_time(" + XID_COUNT + "[1h])) > 0) "
            "or (vector(-1) and on() count(DCGM_FI_DEV_GPU_UTIL_RATIO" + FLEET + " unless on(instance_id, gpu) "
            + XID_COUNT + ")) "
            "or (vector(0) and on() count(DCGM_FI_DEV_GPU_UTIL_RATIO" + FLEET + "))")
NOT_ALL_REPORT = "Not all GPUs report"
XID_GRAPH = "sum by (instance_id, gpu, xid) (" + XID_COUNT + ") > 0"
XID_TABLE = [
    "max by (instance_id, gpu, xid) (max_over_time(" + XID_COUNT + "[1h])) > 0",
    "min by (instance_id, gpu, xid) (min_over_time(timestamp(" + XID_COUNT + " > 0)[1h:30s])) * 1000",
    "max by (instance_id, gpu, xid) (max_over_time(timestamp(" + XID_COUNT + " > 0)[1h:30s])) * 1000",
]
THROTTLED = {
    "Thermal throttling (share of time)": "DCGM_FI_DEV_GPU_THERMAL_THROTTLE_SECONDS_TOTAL",
    "Power throttling (share of time)": "DCGM_FI_DEV_GPU_POWER_THROTTLE_SECONDS_TOTAL",
    "Sync-boost throttling (share of time)": "DCGM_FI_DEV_GPU_SYNC_BOOST_THROTTLE_SECONDS_TOTAL",
    "Board-limit throttling (share of time)": "DCGM_FI_DEV_GPU_LIMIT_THROTTLE_SECONDS_TOTAL",
    "Reliability throttling (share of time)": "DCGM_FI_DEV_GPU_RELIABILITY_THROTTLE_SECONDS_TOTAL",
}
# The cluster's GPU figures on Cluster Summary.
CLUSTER_GPUS = {
    "Total GPUs": "count(DCGM_FI_DEV_GPU_UTIL_RATIO" + COMPUTE + ") or vector(0)",
    "Avg GPU Util": "avg(DCGM_FI_DEV_GPU_UTIL_RATIO" + COMPUTE + ") * 100",
}
DCGM_SELECTOR_RE = re.compile(r"\b(DCGM_[A-Z0-9_]+)(\{[^}]*\})?")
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


def queries(dashboard):
    """The Prometheus queries of a dashboard's panels (CloudWatch targets have no expr)."""
    return [t["expr"] for p in panels(dashboard) for t in p.get("targets") or [] if t.get("expr")]


def key_count(node, name):
    """How often a key occurs in a JSON document, at any depth."""
    if isinstance(node, dict):
        return sum((key == name) + key_count(value, name) for key, value in node.items())
    if isinstance(node, list):
        return sum(key_count(value, name) for value in node)
    return 0


def all_dashboards():
    """(name, dashboard) for every dashboard of the repository."""
    found = []
    for folder, _, files in sorted(os.walk(DASHBOARDS)):
        for name in sorted(files):
            if name.endswith(".json"):
                path = os.path.join(folder, name)
                with open(path) as f:
                    found.append((os.path.relpath(path, DASHBOARDS), json.load(f)))
    return found


def dcgm_selectors(expr):
    """The matcher block of every DCGM series of an expression ("" for none)."""
    return [block for _, block in DCGM_SELECTOR_RE.findall(expr)]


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


class NewestInstanceTest(unittest.TestCase):
    """RES Node Details and GPU Node Details choose the newest instance of
    their node, as Compute Node Details does. A list of label values has the
    instance IDs in their own order, and names a terminated instance for
    hours."""

    def test_instance_variable_lists_the_newest_instance_first(self):
        for parts, name, query in ((("res-node-details.json",), "node_instance_id", F10_RES_QUERY),
                                   (("gpu.json",), "instance_id", F10_GPU_QUERY)):
            with self.subTest(dashboard="/".join(parts)):
                v = variable(load(*parts), name)
                self.assertEqual((v["query"], v["definition"], v["regex"]), (query, query, F10_REGEX))
                self.assertEqual((v["sort"], v["refresh"], v["type"], v["hide"]), (0, 2, "query", 2))

    def test_gpu_node_details_reads_the_instances_of_its_fleet(self):
        # A RES desktop can have the host name of a compute node. promtool
        # runs the variable's query for both fleets.
        with open(SWAP_PROMTOOL) as f:
            tested = set(re.findall(r"^      - expr: (.*)$", f.read(), re.M))
        self.assertTrue(F10_GPU_QUERY.startswith("query_result(") and F10_GPU_QUERY.endswith(")"))
        inner = F10_GPU_QUERY[len("query_result("):-1]
        for fleet in ("Compute", "RES"):
            with self.subTest(fleet=fleet):
                self.assertIn(inner.replace("$fleet", fleet).replace("$gpu_node", "gpu-dy-g4dnxl-1")
                              .replace("$__range", "15m"), tested)

    def test_node_pickers_list_their_fleet(self):
        for parts, name, query in (
                (("compute-node-details.json",), "node",
                 'label_values(node_uname_info{instance_name="Compute"}, nodename)'),
                (("res-node-details.json",), "node",
                 'label_values(node_uname_info{instance_name="RES"}, nodename)'),
                # GPU Node Details lists the nodes of the fleet that its Fleet variable names.
                (("gpu.json",), "gpu_node",
                 'label_values(DCGM_FI_DEV_GPU_UTIL_RATIO{instance_name="$fleet"}, hostname)')):
            with self.subTest(dashboard="/".join(parts)):
                v = variable(load(*parts), name)
                self.assertEqual((v["query"], v["type"], v["hide"], v["multi"], v["includeAll"]),
                                 (query, "query", 0, False, False))


class RebuiltDashboardsTest(unittest.TestCase):
    """Compute Node Details, RES Node Details, HeadNode Details and GPU Node
    Details: their addresses, and what every panel of them has."""

    def test_addresses_are_kept(self):
        for parts, (uid, title, names) in sorted(REBUILT.items()):
            with self.subTest(dashboard="/".join(parts)):
                dashboard = load(*parts)
                self.assertEqual((dashboard["uid"], dashboard["title"]), (uid, title))
                variables = dashboard["templating"]["list"]
                self.assertEqual([v["name"] for v in variables], names)
                self.assertEqual([v["hide"] for v in variables], [0] * (len(names) - 1) + [2])
                links = [link["title"] for link in dashboard["links"]]
                self.assertEqual([t for t in links if t != "RES Node List"], LINK_TITLES)
                self.assertEqual("RES Node List" in links, parts == ("res-node-details.json",))

    def test_no_key_of_an_imported_dashboard(self):
        for parts in sorted(REBUILT):
            dashboard = load(*parts)
            for key in IMPORT_KEYS:
                with self.subTest(dashboard="/".join(parts), key=key):
                    self.assertEqual(key_count(dashboard, key), 0)

    def test_every_query_reads_the_dashboards_instance(self):
        for parts, (_, _, names) in sorted(REBUILT.items()):
            instance = 'instance_id="$%s"' % names[-1]
            exprs = queries(load(*parts))
            self.assertGreater(len(exprs), 30)
            for expr in exprs:
                with self.subTest(dashboard="/".join(parts), expr=expr):
                    blocks = re.findall(r"\{[^}]*\}", expr)
                    self.assertTrue(blocks)
                    for block in blocks:
                        self.assertTrue(block.startswith("{" + instance), block)

    def test_every_panel_says_what_it_shows(self):
        for parts in sorted(REBUILT):
            for p in panels(load(*parts)):
                if p["type"] != "row":
                    with self.subTest(dashboard="/".join(parts), panel=p["title"]):
                        self.assertGreater(len(p["description"]), 20)

    def test_node_dashboards_have_the_same_panels(self):
        titles = {parts: [(p["type"], p["title"], p["gridPos"]) for p in panels(load(*parts))]
                  for parts in NODE_DASHBOARDS}
        compute = titles[("compute-node-details.json",)]
        self.assertEqual(titles[("res-node-details.json",)], compute)
        # The head node has no Elastic Fabric Adapter.
        efa = [n for n, (kind, title, _) in enumerate(compute) if kind == "row" and title.startswith("EFA ")]
        self.assertEqual(len(efa), 1)
        self.assertEqual(titles[("pcluster", "head-node-details.json")], compute[:efa[0]])
        self.assertEqual(len(compute) - efa[0], 6)

    def test_rates_span_their_sources_updates(self):
        # No dashboard reads the last two samples of a long window.
        rates = []
        for name, dashboard in all_dashboards():
            for expr in queries(dashboard):
                with self.subTest(dashboard=name, expr=expr):
                    self.assertNotIn("irate(", expr)
                    self.assertNotIn("[30m]", expr)
                if name in [os.path.join(*parts) for parts in REBUILT]:
                    self.assertEqual(expr.count("rate("), len(RATE_RE.findall(expr)), expr)
                    rates += [(name, metric, window) for _, metric, window in RATE_RE.findall(expr)]
        self.assertGreater(len(rates), 60)
        slow = [(name, metric, window) for name, metric, window in rates if SLOW_SOURCE_RE.match(metric)]
        self.assertGreater(len(slow), 15)
        for name, metric, window in rates:
            with self.subTest(dashboard=name, metric=metric):
                self.assertEqual(window, "5m" if SLOW_SOURCE_RE.match(metric) else "$__rate_interval")

    def test_swap_in_use_has_no_value_without_swap(self):
        with open(SWAP_PROMTOOL) as f:
            tested = set(re.findall(r"^      - expr: (.*)$", f.read(), re.M))
        for parts in NODE_DASHBOARDS:
            with self.subTest(dashboard="/".join(parts)):
                p = panel(load(*parts), "Swap in use")
                instance = '{instance_id="$%s"}' % REBUILT[parts][2][-1]
                expr = ("100 * (1 - node_memory_SwapFree_bytes%s / (node_memory_SwapTotal_bytes%s > 0))"
                        % (instance, instance))
                self.assertEqual([t["expr"] for t in p["targets"]], [expr])
                self.assertEqual(p["fieldConfig"]["defaults"]["noValue"], "No swap")
                self.assertEqual(p["fieldConfig"]["defaults"]["unit"], "percent")
                # promtool runs the query for a node without swap and for one with swap.
                for instance_id in ("i-0123456789abcdef0", "i-0fedcba9876543210"):
                    self.assertIn(expr.replace("$" + REBUILT[parts][2][-1], instance_id), tested)

    def test_panels_that_can_be_empty_say_why(self):
        notes = {}
        for parts in sorted(REBUILT):
            for p in panels(load(*parts)):
                config = p.get("fieldConfig") or {}
                note = config.get("defaults", {}).get("noValue")
                if note:
                    notes.setdefault(note.split(":")[0], set()).add(p["title"])
                if p["type"] == "timeseries":
                    # A graph draws the missing values of a field whose
                    # note is "" as 0: no override sets a field's note.
                    for override in config.get("overrides") or []:
                        with self.subTest(dashboard="/".join(parts), panel=p["title"]):
                            self.assertNotIn("noValue", [prop["id"] for prop in override["properties"]])
        self.assertEqual(sorted(notes), ["No EFA data", "No NVLink data", "No profiling data", "No swap"])
        self.assertEqual(len(notes["No EFA data"]), 5)
        self.assertEqual(notes["No NVLink data"], {"NVLink traffic by GPU", "NVLink errors by GPU"})
        self.assertEqual(len(notes["No profiling data"]), 8)

    def test_gpu_node_details_reads_no_placeholder(self):
        self.assertNotIn("dcgm_nv", read("gpu.json"))
        for expr in queries(load("gpu.json")):
            self.assertRegex(expr, r"\b(DCGM_FI_|node_)")


class ListLinksTest(unittest.TestCase):
    """F10 (AC 48, U): the row links of the node lists open the clicked row's
    instance. Compute Node List has two tables, the nodes and their jobs,
    with the same link."""

    def test_links_pass_the_instance_id(self):
        for parts, count, link, fields in LISTS:
            tables = [p for p in panels(load(*parts)) if p["type"] == "table"]
            self.assertEqual(len(tables), count, parts)
            for table in tables:
                with self.subTest(dashboard="/".join(parts), table=table["title"]):
                    self.assertEqual([l["url"] for l in table["fieldConfig"]["defaults"]["links"]], [link])
                    # The link reads the node's name and the "Instance ID" field: the table must
                    # keep them, visible.
                    organize = [t for t in table["transformations"] if t["id"] == "organize"]
                    self.assertEqual(len(organize), 1)
                    options = organize[0]["options"]
                    for field, read_as in sorted(fields.items()):
                        if read_as == field:
                            self.assertIn("${__data.fields.%s}" % field, link)
                        else:
                            self.assertIn('${__data.fields["%s"]}' % read_as, link)
                            self.assertEqual(options["renameByName"][field], read_as)
                        self.assertFalse(options["excludeByName"].get(field, False))
                    names = set(fields) | set(fields.values()) | {options["renameByName"][f] for f in fields}
                    for override in table["fieldConfig"].get("overrides", []):
                        if override["matcher"].get("options") in names:
                            for prop in override["properties"]:
                                self.assertFalse(prop["id"] == "custom.hidden" and prop["value"], override)

    def test_a_desktops_gpu_figure_links_to_its_gpus(self):
        # Each GPU of a RES desktop is on GPU Node Details. That dashboard
        # lists the compute nodes by default, so the link names the fleet.
        # The GPU % column has this link besides the row link.
        table = panel(load("res-node-list.json"), "RES Desktops (click row for details)")
        links = {o["matcher"]["options"]: [link["url"] for prop in o["properties"] if prop["id"] == "links"
                                           for link in prop["value"]]
                 for o in table["fieldConfig"]["overrides"] if o["matcher"]["id"] == "byName"}
        self.assertEqual({name: urls for name, urls in links.items() if urls}, {"GPU %": [RES_GPU_LINK]})
        # It reads the two fields of the row link, which the table keeps, and
        # sets every variable of GPU Node Details.
        for field in ('${__data.fields["Node Name"]}', '${__data.fields["Instance ID"]}'):
            self.assertIn(field, RES_LIST_LINK)
            self.assertIn(field, RES_GPU_LINK)
        self.assertEqual(re.findall(r"var-([a-z_]+)=", RES_GPU_LINK), REBUILT[("gpu.json",)][2])
        self.assertIn("GPU Node Details", table["description"])
        # The list of GPU nodes has compute nodes only: its link leaves the fleet at its default.
        self.assertEqual(re.findall(r"var-([a-z_]+)=", GPU_LIST_LINK), REBUILT[("gpu.json",)][2][1:])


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


class GpuTest(unittest.TestCase):
    """GPU Health counts XID errors from the count that dcgm-exporter keeps
    for its window, for the fleet that its Fleet variable selects. Cluster
    Summary and GPU Node List read the GPUs of compute nodes only."""

    def setUp(self):
        self.health = load("gpu-health.json")

    def test_counters_file_has_the_xid_count(self):
        rows = {}
        with open(COUNTERS, encoding="utf-8") as f:
            lines = f.read().split("\n")
        for line in lines:
            if line.strip() and not line.startswith("#"):
                name, kind = [field.strip() for field in line.split(",")[:2]]
                self.assertNotIn(name, rows)
                rows[name] = kind
        self.assertEqual(rows["DCGM_EXP_XID_ERRORS_COUNT"], "gauge")
        # The code of the last XID error stays.
        self.assertEqual(rows["DCGM_FI_DEV_XID_ERROR"], "gauge")

    def test_dcgm_exporter_reads_the_counters_file_of_the_mounted_directory(self):
        # A mount of counters.csv alone would keep the file that the
        # container started with, after the installer replaces it.
        with open(COMPUTE_GPU_YML, encoding="utf-8") as f:
            text = f.read()
        service = text[text.index("\n  dcgm-exporter:\n"):]
        command = re.search(r'^    command:\n((?:      - "[^"\n]*"\n)+)', service, re.M)
        volumes = re.search(r'^    volumes:\n((?:      - "[^"\n]*"\n)+)', service, re.M)
        # The file's name comes from the installer: counters.csv, or the
        # file without the profiling metrics (post-install.sh
        # --no-gpu-profiling).
        self.assertEqual(re.findall(r'"([^"]*)"', command.group(1)),
                         ["-f", COUNTERS_DIR + "/${DCGM_COUNTERS_FILE:-counters.csv}"])
        self.assertEqual(re.findall(r'"([^"]*)"', volumes.group(1)),
                         ["__MONITORING_HOME__/dcgm:" + COUNTERS_DIR + ":ro"])
        self.assertTrue(os.path.isfile(COUNTERS))
        # Nothing is mounted over the directory of the image's own files.
        self.assertNotIn(":/etc/dcgm-exporter", service)

    def test_fleet_variable_defaults_to_the_compute_nodes(self):
        # GPU Health and GPU Node Details: the same variable, first in the
        # list, so that the variables after it can read it.
        for name, dashboard in (("gpu-health.json", self.health), ("gpu.json", load("gpu.json"))):
            with self.subTest(dashboard=name):
                self.assertEqual(dashboard["templating"]["list"][0]["name"], "fleet")
                v = variable(dashboard, "fleet")
                self.assertEqual((v["type"], v["query"], v["definition"], v["label"]),
                                 ("query", FLEET_QUERY, FLEET_QUERY, "Fleet"))
                self.assertEqual((v["current"]["value"], v["current"]["text"]), ("Compute", "Compute"))
                self.assertEqual((v["multi"], v["includeAll"], v["refresh"], v["hide"]), (False, False, 1, 0))
        self.assertEqual(variable(load("gpu.json"), "fleet"), variable(self.health, "fleet"))

    def test_every_gpu_health_query_selects_the_fleet(self):
        exprs = queries(self.health)
        self.assertEqual(len(exprs), 25)
        for expr in exprs:
            with self.subTest(expr=expr):
                selectors = dcgm_selectors(expr)
                self.assertTrue(selectors)
                self.assertEqual(set(selectors), {FLEET})

    def test_cluster_figures_read_the_compute_nodes_only(self):
        summary = load("ParallelCluster.json")
        for title, expr in sorted(CLUSTER_GPUS.items()):
            with self.subTest(panel=title):
                p = panel(summary, title)
                self.assertEqual([t["expr"] for t in p["targets"]], [expr])
                self.assertIn("RES Node List", p["description"])
                self.assertIn("Fleet set to RES", p["description"])
        table = panel(load("gpu-node-list.json"), "GPU Nodes")
        self.assertEqual(len(table["targets"]), 4)
        for target in table["targets"]:
            with self.subTest(target=target["refId"]):
                self.assertEqual(set(dcgm_selectors(target["expr"])), {COMPUTE})
        self.assertIn("RES Node List", table["description"])

    def test_xid_errors_come_from_the_count_of_the_window(self):
        stat = panel(self.health, "GPUs with XID error (last 1h)")
        self.assertEqual([t["expr"] for t in stat["targets"]], [XID_STAT])
        graph = panel(self.health, "XID errors (count in the exporter's 5-minute window)")
        self.assertEqual([(t["expr"], t["legendFormat"]) for t in graph["targets"]],
                         [(XID_GRAPH, "{{instance_id}} GPU{{gpu}} XID {{xid}}")])
        # The empty graph says why it is empty. A graph draws the missing
        # values of a field whose note is "" as 0, so no override sets that.
        self.assertEqual(graph["fieldConfig"]["defaults"]["noValue"], "No XID error in this time range")
        self.assertNotIn("overrides", graph["fieldConfig"])
        table = panel(self.health, "XID errors in the last hour")
        self.assertEqual([(t["expr"], t["format"], t["instant"]) for t in table["targets"]],
                         [(expr, "table", True) for expr in XID_TABLE])
        # The gauge of the last XID code keeps its value for days, and a
        # first error is no change of it.
        for expr in queries(self.health):
            self.assertNotIn("DCGM_FI_DEV_XID_ERROR", expr)
            self.assertNotIn("changes(", expr)
        for p in (stat, graph, table):
            with self.subTest(panel=p["title"]):
                self.assertIn("DCGM_EXP_XID_ERRORS_COUNT", p["description"])
                self.assertIn("until the installer runs on it again or the node is replaced", p["description"])

    def test_xid_table_shows_when_the_errors_were_seen(self):
        table = panel(self.health, "XID errors in the last hour")
        options = [t for t in table["transformations"] if t["id"] == "organize"][0]["options"]
        # An instant query's Time is the time of viewing.
        self.assertEqual(options["excludeByName"], {"Time": True})
        self.assertEqual([options["renameByName"][name] for name in sorted(options["indexByName"],
                                                                         key=options["indexByName"].get)],
                         ["Instance", "GPU", "XID", "Most in 5 minutes", "First seen", "Last seen"])
        units = {o["matcher"]["options"]: [p["value"] for p in o["properties"] if p["id"] == "unit"]
                 for o in table["fieldConfig"]["overrides"] if o["matcher"]["id"] == "byName"}
        self.assertEqual(units, {"First seen": ["dateTimeAsIso"], "Last seen": ["dateTimeAsIso"]})
        self.assertEqual(table["fieldConfig"]["defaults"]["unit"], "none")
        self.assertEqual(table["options"]["sortBy"], [{"displayName": "Last seen", "desc": True}])

    def test_throttling_is_a_share_of_time(self):
        for title, metric in sorted(THROTTLED.items()):
            with self.subTest(panel=title):
                p = panel(self.health, title)
                self.assertEqual([t["expr"] for t in p["targets"]], ["rate(%s%s[5m])" % (metric, FLEET)])
                defaults = p["fieldConfig"]["defaults"]
                # From 0 to 100 %: without the bounds, a graph of zeros gets an axis up to 10000 %.
                self.assertEqual((defaults["unit"], defaults["min"], defaults["max"]), ("percentunit", 0, 1))

    def test_no_gpu_stat_shows_0_for_no_value(self):
        # Without a GPU that sends data, the XID stat and Avg GPU Util have
        # no value: they say so, and don't read 0.
        for name in ("gpu-health.json", "ParallelCluster.json", "gpu-node-list.json"):
            self.assertNotIn('"noValue": "0"', read(name), name)
        no_value = {(name, title): panel(load(name), title)["fieldConfig"]["defaults"].get("noValue")
                    for name, title in (("gpu-health.json", "Total GPUs"),
                                        ("gpu-health.json", "GPUs with XID error (last 1h)"),
                                        ("gpu-health.json", "GPUs with row-remap failure"),
                                        ("ParallelCluster.json", "Total GPUs"),
                                        ("ParallelCluster.json", "Avg GPU Util"))}
        self.assertEqual(no_value, {("gpu-health.json", "Total GPUs"): None,
                                    ("gpu-health.json", "GPUs with XID error (last 1h)"): "No GPUs",
                                    ("gpu-health.json", "GPUs with row-remap failure"): None,
                                    ("ParallelCluster.json", "Total GPUs"): None,
                                    ("ParallelCluster.json", "Avg GPU Util"): "No GPUs"})

    def test_xid_stat_shows_no_0_for_gpus_that_serve_no_count(self):
        # A GPU node on an older release serves no XID count. A 0 for the
        # fleet would say that its GPUs had no error. The query returns -1
        # then, before the 0, and the panel shows a text for it.
        stat = panel(self.health, "GPUs with XID error (last 1h)")
        branches = XID_STAT.split(" or ")
        self.assertEqual(len(branches), 3)
        self.assertTrue(branches[1].startswith("(vector(-1) and on() count("))
        self.assertIn(" unless on(instance_id, gpu) " + XID_COUNT, branches[1])
        self.assertTrue(branches[2].startswith("(vector(0) and on() count("))
        defaults = stat["fieldConfig"]["defaults"]
        self.assertEqual(defaults["mappings"],
                         [{"type": "value",
                           "options": {"-1": {"text": NOT_ALL_REPORT, "color": "orange", "index": 0}}}])
        # An error still shows as a number on red, and no GPU on green.
        self.assertEqual(defaults["thresholds"]["steps"],
                         [{"color": "green", "value": None}, {"color": "red", "value": 1}])
        self.assertIn(NOT_ALL_REPORT, stat["description"])
        # promtool runs the three cases: a GPU that serves no count, every
        # GPU serving it, and an error on a GPU that serves it.
        with open(GPU_QUERIES) as f:
            cases = f.read()
        values = re.findall(r"^      - expr: %s\n        eval_time: \S+\n        exp_samples:\n"
                            r"          - labels: '\{\}'\n            value: (-?[0-9]+)$"
                            % re.escape(XID_STAT.replace("$fleet", "Compute")), cases, re.M)
        self.assertTrue({"-1", "0", "1"} <= set(values), values)

    def test_the_promtool_cases_run_the_panels_queries(self):
        with open(GPU_QUERIES) as f:
            tested = set(re.findall(r"^      - expr: (.*)$", f.read(), re.M))
        shown = set()
        for expr in queries(self.health):
            for fleet in ("Compute", "RES"):
                shown.add(expr.replace("$fleet", fleet))
        shown.update(queries(load("ParallelCluster.json")) + queries(load("gpu-node-list.json")))
        for expr in sorted(tested):
            with self.subTest(expr=expr):
                self.assertIn(expr, shown)
        for expr in [XID_STAT, XID_GRAPH] + XID_TABLE + sorted(CLUSTER_GPUS.values()):
            with self.subTest(expr=expr):
                self.assertIn(expr.replace("$fleet", "Compute"), tested)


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
        # read as ten. The size of an EFS file system is the other way
        # round: EFS publishes it every 15 to 20 minutes, so with the
        # default range a file system has no sample between two datapoints.
        # With 30 minutes the exporter always finds one.
        for name, (period, seconds) in sorted(self.metrics.items()):
            with self.subTest(metric=name):
                self.assertEqual(seconds, 60 if period == 60 else 1800)
        self.assertEqual(sorted(name for name, (period, _) in self.metrics.items() if period != 60),
                         ["aws_efs_storage_bytes_average"])
        # Both size panels say how old their figures can be.
        for title in ("Storage (total)", "EFS Storage Bytes"):
            with self.subTest(panel=title):
                self.assertIn("reach the dashboard 10 to 40 minutes late.", panel(self.dashboard, title)["description"])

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
