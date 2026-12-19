""".github/ci/check-dashboard-panels.py, which CI runs on the dashboards.

The tests copy the files that the check reads its producers from into a
temporary tree, add synthetic dashboards, and run the check with --root on
that tree: each of the five checks fails on its case and passes on the
cases that are right, and the baseline fails on a violation that it doesn't
list and on a line that no longer occurs. The last test runs the check on
the repository itself, with its baseline.
"""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import tempfile
import unittest

from . import test_queries as q

SCRIPT = os.path.join(q.REPO, ".github", "ci", "check-dashboard-panels.py")
# The files and directories that the check reads its producers from.
PRODUCER_PATHS = ("prometheus/rules", "cost/slurm_snapshot.py", "cost/cluster_cost.py", "dcgm/counters.csv",
                  "cloudwatch-exporter/config.yml", ".github/ci/metric-names")


def load_script():
    spec = importlib.util.spec_from_file_location("check_dashboard_panels", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cdp = load_script()


def panel(kind, expr="up", unit="none", **extra):
    p = {"type": kind, "title": "A panel", "gridPos": {"h": 4, "w": 6, "x": 0, "y": 0},
         "targets": [{"refId": "A", "expr": expr}], "fieldConfig": {"defaults": {}, "overrides": []}}
    if unit is not None:
        p["fieldConfig"]["defaults"]["unit"] = unit
    p.update(extra)
    return p


def dashboard(*panels, **extra):
    d = {"uid": "test", "title": "Test", "schemaVersion": 39, "panels": list(panels)}
    d.update(extra)
    return d


def table(columns, overrides=(), **organize):
    """A table with one query per refId of columns, merged and organized."""
    p = panel("table", unit=None)
    p["targets"] = [{"refId": ref, "expr": "up", "format": "table", "instant": True} for ref in columns]
    p["fieldConfig"]["overrides"] = list(overrides)
    p["transformations"] = [{"id": "merge", "options": {}}, {"id": "organize", "options": organize}]
    return p


def unit_override(matcher, options, prop="unit", value="percent"):
    return {"matcher": {"id": matcher, "options": options}, "properties": [{"id": prop, "value": value}]}


class Tree:
    """A temporary tree with the repository's producers and some dashboards."""

    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="check-dashboard-panels-")
        for path in PRODUCER_PATHS:
            source, target = os.path.join(q.REPO, path), os.path.join(self.root, path)
            if os.path.isdir(source):
                shutil.copytree(source, target)
            else:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                shutil.copy(source, target)
        os.makedirs(os.path.join(self.root, cdp.DASHBOARDS))

    def add(self, name, doc):
        with open(os.path.join(self.root, cdp.DASHBOARDS, name), "w", encoding="utf-8") as fh:
            json.dump(doc, fh)

    def baseline(self, text):
        with open(os.path.join(self.root, cdp.BASELINE), "w", encoding="utf-8") as fh:
            fh.write(text)

    def run(self, *args):
        """(exit status, output) of the check on this tree."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = cdp.main(["--root", self.root] + list(args))
        return status, out.getvalue()

    def violations(self):
        return [cdp.format_line(v) for v in cdp.violations(self.root)]

    def remove(self):
        shutil.rmtree(self.root)


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.tree = Tree()
        self.addCleanup(self.tree.remove)

    def found(self, doc):
        self.tree.add("test.json", doc)
        return self.tree.violations()

    def assertFound(self, doc, *lines):
        self.assertEqual(self.found(doc), ["\t".join(line) for line in lines])


class ImportTest(CheckTest):
    def test_a_grafana_com_id_fails(self):
        self.assertFound(dashboard(panel("stat"), gnetId=1), ("import", "grafana/dashboards/test.json", "-", "gnetId"))

    def test_import_inputs_and_requires_fail(self):
        self.assertFound(dashboard(panel("stat"), __inputs=[], __requires=[]),
                         ("import", "grafana/dashboards/test.json", "-", "__inputs,__requires"))

    def test_a_null_id_passes(self):
        self.assertFound(dashboard(panel("stat"), gnetId=None))


class SchemaTest(CheckTest):
    def test_grafana_6_keys_fail(self):
        self.assertFound(dashboard(panel("timeseries", unit="bytes", yaxes=[{"format": "bytes"}], nullPointMode="null")),
                         ("schema", "grafana/dashboards/test.json", "panels[0]", "nullPointMode,yaxes"))

    def test_a_panel_in_a_row_is_checked(self):
        row = {"type": "row", "title": "A row", "collapsed": True, "gridPos": {"h": 1, "w": 24, "x": 0, "y": 0},
               "panels": [panel("stat"), panel("stat", unit="bytes", format="bytes")]}
        self.assertFound(dashboard(row), ("schema", "grafana/dashboards/test.json", "panels[0].panels[1]", "format"))

    def test_the_current_keys_pass(self):
        self.assertFound(dashboard(panel("timeseries", unit="bytes", id=1, description="d", datasource=None,
                                         options={}, links=[], interval="1m", maxDataPoints=100)))


class UnitTest(CheckTest):
    def test_a_stat_without_unit_fails(self):
        self.assertFound(dashboard(panel("stat", unit=None)), ("unit", "grafana/dashboards/test.json", "panels[0]", "stat"))

    def test_an_empty_unit_fails(self):
        self.assertFound(dashboard(panel("gauge", unit="")), ("unit", "grafana/dashboards/test.json", "panels[0]", "gauge"))

    def test_text_and_logs_panels_need_no_unit(self):
        self.assertFound(dashboard(panel("text", unit=None), panel("logs", unit=None)))

    def test_a_table_column_without_unit_fails(self):
        self.assertFound(dashboard(table("AB", [unit_override("byName", "Value #A")])),
                         ("unit", "grafana/dashboards/test.json", "panels[0]", "Value #B"))

    def test_a_single_query_table_has_a_value_column(self):
        self.assertFound(dashboard(table("A")), ("unit", "grafana/dashboards/test.json", "panels[0]", "Value"))

    def test_the_ways_a_table_column_gets_a_unit(self):
        overrides = [unit_override("byName", "Used"),            # the new name of Value #A
                     unit_override("byRegexp", r".*\(B\)"),        # Value #B, renamed "Memory (B)"
                     unit_override("byFrameRefID", "C"),
                     unit_override("byName", "Value #D", "mappings", [{"type": "value", "options": {}}])]
        self.assertFound(dashboard(table("ABCDE", overrides, excludeByName={"Value #E": True},
                                         renameByName={"Value #A": "Used", "Value #B": "Memory (B)"})))

    def test_an_override_without_a_unit_gives_none(self):
        overrides = [unit_override("byType", "number", "noValue", "0")]
        self.assertFound(dashboard(table("A", overrides)), ("unit", "grafana/dashboards/test.json", "panels[0]", "Value"))

    def test_defaults_and_numbers_give_every_column_a_unit(self):
        with_default = table("AB")
        with_default["fieldConfig"]["defaults"]["unit"] = "currencyUSD"
        self.assertFound(dashboard(with_default, table("AB", [unit_override("byType", "number")])))


class SourceTest(CheckTest):
    def test_a_name_without_producer_fails(self):
        self.assertFound(dashboard(panel("stat", 'sum by (name) (slurm_lic_total{job=~"slurm.*"})')),
                         ("source", "grafana/dashboards/test.json", "panels[0]", "slurm_lic_total"))

    def test_a_variable_query_is_read(self):
        variables = {"list": [{"name": "fs", "type": "query", "query": {"query": "label_values(aws_fsx_nothing, fs)"}}]}
        self.assertFound(dashboard(panel("stat"), templating=variables),
                         ("source", "grafana/dashboards/test.json", "templating.list[0]", "aws_fsx_nothing"))

    def test_cloudwatch_targets_are_skipped(self):
        p = panel("stat", "no_such_metric")
        p["datasource"] = {"type": "cloudwatch", "uid": "cloudwatch"}
        self.assertFound(dashboard(p))

    def test_the_producers(self):
        exprs = ['cluster:cluster_cost_usd_per_hour:sum{job=""}',                  # a recording rule
                 'sum(slurm_snapshot_nodes{state="idle"})',                         # a snapshot family
                 'count(slurm_job_node) by (jobid)',
                 'sum(cluster_cost_nodes)',                                         # a cost collector family
                 'avg(aws_efs_data_read_iobytes_sum) + aws_fsx_cpuutilization_average',  # cloudwatch-exporter
                 'cloudwatch_exporter_scrape_error',
                 'DCGM_FI_DEV_GPU_UTIL_RATIO * 100',                                 # dcgm/counters.csv
                 'node_memory_MemTotal_bytes - on(instance) group_left(nodename) node_uname_info',
                 'slurm_cpus_total + slurm_partition_nodes_idle',                   # the Slurm name lists
                 'up{job="prometheus"} and on() prometheus_tsdb_head_series > 0 or push_time_seconds',
                 'label_replace(scrape_duration_seconds, "a", "$1", "b", "(.*)") offset 5m',
                 'sum(ALERTS{alertstate="firing"}) by (alertname)']
        self.assertFound(dashboard(*(panel("stat", e) for e in exprs)))

    def test_snake_case_of_the_exporter(self):
        self.assertEqual(cdp.snake_case("DataReadIOBytes"), "data_read_iobytes")
        self.assertEqual(cdp.snake_case("CPUUtilization"), "cpuutilization")
        self.assertEqual(cdp.snake_case("FileServerDiskThroughputUtilization"),
                         "file_server_disk_throughput_utilization")
        names = cdp.producers(self.tree.root)
        for name in ("aws_efs_data_read_iobytes_sum", "aws_fsx_cpuutilization_average",
                     "aws_efs_storage_bytes_average", "aws_fsx_client_connections_sum"):
            self.assertIn(name, names)


class RateTest(CheckTest):
    def test_rate_on_a_gauge_fails(self):
        self.assertFound(dashboard(panel("timeseries", "rate(aws_fsx_data_read_bytes_sum[5m])", "Bps")),
                         ("rate", "grafana/dashboards/test.json", "panels[0]", "rate(aws_fsx_data_read_bytes_sum)"))

    def test_irate_and_increase_are_checked(self):
        self.assertFound(dashboard(panel("timeseries", "irate(DCGM_FI_DEV_GPU_TEMP_CELSIUS[5m]) + increase(node_load1[1h])")),
                         ("rate", "grafana/dashboards/test.json", "panels[0]", "irate(DCGM_FI_DEV_GPU_TEMP_CELSIUS)"),
                         ("rate", "grafana/dashboards/test.json", "panels[0]", "increase(node_load1)"))

    def test_counters_pass(self):
        exprs = ['sum by (instance) (rate(node_cpu_seconds_total{mode="idle"}[$__rate_interval]))',
                 'rate(DCGM_FI_DEV_PCIE_REPLAY_TOTAL[5m])',
                 'rate(DCGM_FI_DEV_ECC_SBE_VOL_TOTAL[5m])',
                 '8 * rate(node_amazonefa_tx_bytes[5m])',
                 'sum(node_load1) / count(rate(node_cpu_seconds_total[1m])) by (instance)']
        self.assertFound(dashboard(*(panel("timeseries", e) for e in exprs)))


class BaselineTest(CheckTest):
    def setUp(self):
        super().setUp()
        self.tree.add("test.json", dashboard(panel("stat", "slurm_lic_total", unit=None)))
        self.lines = self.tree.violations()
        self.assertEqual(len(self.lines), 2)

    def test_listed_violations_pass(self):
        self.tree.baseline("# a comment\n\n" + "".join(line + "\n" for line in self.lines))
        status, out = self.tree.run()
        self.assertEqual(status, 0, out)
        self.assertIn("unit: 1 violations, 1 in the baseline", out)
        self.assertIn("source: 1 violations, 1 in the baseline", out)

    def test_a_new_violation_fails(self):
        self.tree.baseline(self.lines[0] + "\n")
        status, out = self.tree.run()
        self.assertEqual(status, 1)
        self.assertIn("1 violations that the baseline doesn't list", out)
        self.assertIn(self.lines[1].replace("\t", "  "), out)

    def test_a_stale_line_fails(self):
        stale = "rate\tgrafana/dashboards/test.json\tpanels[0]\trate(gone)"
        self.tree.baseline("".join(line + "\n" for line in self.lines) + stale + "\n")
        status, out = self.tree.run()
        self.assertEqual(status, 1)
        self.assertIn("1 baseline lines that no longer occur", out)
        self.assertIn(stale.replace("\t", "  "), out)

    def test_a_missing_baseline_is_empty(self):
        status, out = self.tree.run()
        self.assertEqual(status, 1)
        self.assertIn("2 violations that the baseline doesn't list", out)

    def test_no_baseline_reports_every_violation(self):
        self.tree.baseline("".join(line + "\n" for line in self.lines))
        status, out = self.tree.run("--no-baseline")
        self.assertEqual(status, 1)
        self.assertIn("2 violations that the baseline doesn't list", out)

    def test_write_baseline(self):
        status, out = self.tree.run("--write-baseline")
        self.assertEqual(status, 0, out)
        self.assertEqual(cdp.read_baseline(os.path.join(self.tree.root, cdp.BASELINE)), self.lines)
        self.assertEqual(self.tree.run()[0], 0)


class RepositoryTest(unittest.TestCase):
    def test_the_repository_passes_with_its_baseline(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = cdp.main(["--root", q.REPO])
        self.assertEqual(status, 0, out.getvalue())

    def test_the_installer_writes_the_names_that_its_list_gives(self):
        # .github/ci/metric-names/installer.txt: the series of the installed
        # version and of a kept failure, which the installer and
        # post-install.sh write as textfiles of node_exporter.
        path = os.path.join(q.REPO, ".github", "ci", "metric-names", "installer.txt")
        names = [line for line in q.read(path).split("\n") if line and not line.startswith("#")]
        self.assertEqual(names, ["aws_parallelcluster_monitoring_info",
                                 "aws_parallelcluster_monitoring_install_failed"])
        writers = (q.read(os.path.join(q.REPO, "installer", "common.sh")),
                   q.read(os.path.join(q.REPO, "post-install.sh")))
        for name, writer in zip(names, writers):
            with self.subTest(name=name):
                self.assertIn("# TYPE %s gauge" % name, writer)


if __name__ == "__main__":
    unittest.main()
