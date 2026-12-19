"""The Cluster Logs dashboard on ParallelCluster head nodes
(installer/common.sh: pc_log_group_name and configure_logs_dashboard).

install.sh wires grafana/dashboards/pcluster/logs.json to the cluster's
CloudWatch log group, or removes it when the cluster has none. With
Monitoring/Logs/CloudWatch/Enabled: false, ParallelCluster writes the log
group name "NONE" and cw_logging_enabled "false" to /etc/chef/dna.json.
Earlier installers took NONE for a log group, and each of the dashboard's 7
Logs panels then failed. These tests run the two functions with bash on temp
copies of dna.json and logs.json, with a stub aws first on PATH, and check
that install.sh calls them only on ParallelCluster.

Each load of a Logs panel runs a Logs Insights query, which CloudWatch bills
for the bytes that it scans. So the dashboard has no automatic refresh and
opens on the last hour (DashboardDefaultsTest).
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from . import test_queries as q

COMMON_SH = os.path.join(q.REPO, "installer", "common.sh")
INSTALL_SH = os.path.join(q.REPO, "installer", "install.sh")
LOGS_JSON = os.path.join(q.REPO, "grafana", "dashboards", "pcluster", "logs.json")

ACCOUNT = "123456789012"
GROUP = "/aws/parallelcluster/c1-202612170000"
CALLER = "arn:%s:sts::" + ACCOUNT + ":assumed-role/r/i-0"
LOGS_ON = {"cluster": {"log_group_name": GROUP, "cw_logging_enabled": "true"}}
# What ParallelCluster 3.16.3 writes with CloudWatch logs off.
LOGS_OFF = {"cluster": {"log_group_name": "NONE", "cw_logging_enabled": "false"}}
WIRED = "[monitoring-install] Cluster Logs dashboard wired to %s\n" % GROUP
REMOVED = ("[monitoring-install] WARN: could not resolve PC log group (logging disabled?); "
           "removing Logs dashboard\n")

# Logs its arguments to $STUB/aws.log and prints $STUB/caller. Without that
# file it exits 255, as the AWS CLI does when it can't reach STS.
AWS = r'''#!/bin/sh
printf '%s\n' "$*" >> "$STUB/aws.log"
[ -e "$STUB/caller" ] || exit 255
cat "$STUB/caller"
'''


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def logs_targets(dashboard):
    return [t for p in q.walk_panels(dashboard["panels"]) for t in p.get("targets") or []
            if t.get("queryMode") == "Logs"]


class PcLogGroupNameTest(unittest.TestCase):
    """pc_log_group_name <dna.json> on a temp dna.json."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.dna = os.path.join(self.dir, "dna.json")

    def name(self, text):
        if os.path.exists(self.dna):
            os.remove(self.dna)
        if text is not None:
            write(self.dna, text)
        return subprocess.run(
            ["bash", "-c", '. "$1/installer/common.sh" && pc_log_group_name "$2"', "_", q.REPO, self.dna],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)

    def test_names(self):
        cases = (
            ("logs on", LOGS_ON, GROUP + "\n"),
            ("logs off", LOGS_OFF, ""),
            ("NONE without cw_logging_enabled", {"cluster": {"log_group_name": "NONE"}}, ""),
            ("a name with cw_logging_enabled false",
             {"cluster": {"log_group_name": GROUP, "cw_logging_enabled": "false"}}, ""),
            ("a name without cw_logging_enabled", {"cluster": {"log_group_name": GROUP}}, GROUP + "\n"),
            ("an empty name", {"cluster": {"log_group_name": "", "cw_logging_enabled": "true"}}, ""),
            ("no log_group_name", {"cluster": {"cw_logging_enabled": "true"}}, ""),
            ("no cluster", {"run_list": []}, ""),
            ("a name with |", {"cluster": {"log_group_name": GROUP + "|x"}}, ""),
            ("a name with &", {"cluster": {"log_group_name": GROUP + "&x"}}, ""),
            ("a name with a space", {"cluster": {"log_group_name": GROUP + " x"}}, ""),
        )
        for label, dna, expected in cases:
            with self.subTest(dna=label):
                result = self.name(json.dumps(dna))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, expected)

    def test_invalid_or_missing_file(self):
        for label, text in (("invalid JSON", '{"cluster": {"log_group_name": "' + GROUP), ("missing", None)):
            with self.subTest(dna=label):
                result = self.name(text)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "")


class ConfigureLogsDashboardTest(unittest.TestCase):
    """configure_logs_dashboard <logs.json> <dna.json> on a temp copy of
    grafana/dashboards/pcluster/logs.json, with the stub aws first on PATH."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.bin = os.path.join(self.dir, "bin")
        os.mkdir(self.bin)
        write(os.path.join(self.bin, "aws"), AWS)
        os.chmod(os.path.join(self.bin, "aws"), 0o755)
        self.dash = os.path.join(self.dir, "logs.json")
        self.dna = os.path.join(self.dir, "dna.json")

    def configure(self, dna, caller, region="us-east-1"):
        """Run configure_logs_dashboard on a fresh copy of logs.json. dna is
        written as JSON, or as is when it is a str; caller is STS's answer,
        or None for a failing STS call."""
        shutil.copyfile(LOGS_JSON, self.dash)
        write(self.dna, dna if isinstance(dna, str) else json.dumps(dna))
        for name in ("caller", "aws.log"):
            if os.path.exists(os.path.join(self.dir, name)):
                os.remove(os.path.join(self.dir, name))
        if caller is not None:
            write(os.path.join(self.dir, "caller"), caller + "\n")
        env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"], STUB=self.dir,
                   PLATFORM_REGION=region)
        return subprocess.run(
            ["bash", "-c", '. "$1/installer/common.sh" && configure_logs_dashboard "$2" "$3"', "_", q.REPO,
             self.dash, self.dna],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, env=env)

    def assert_wired(self, arn, region):
        text = read(self.dash)
        self.assertEqual(re.findall(r"__[A-Z_]+__", text), [])
        targets = logs_targets(json.loads(text))
        self.assertEqual(len(targets), 7)
        for target in targets:
            self.assertEqual(target["region"], region)
            self.assertEqual(target["logGroups"], [{"arn": arn, "name": GROUP}])

    def test_logs_on(self):
        result = self.configure(LOGS_ON, CALLER % "aws")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, WIRED)
        self.assert_wired("arn:aws:logs:us-east-1:%s:log-group:%s:*" % (ACCOUNT, GROUP), "us-east-1")
        self.assertEqual(read(os.path.join(self.dir, "aws.log")),
                         "sts get-caller-identity --query Arn --output text\n")

    def test_the_partition_comes_from_sts(self):
        for partition, region in (("aws-us-gov", "us-gov-west-1"), ("aws-cn", "cn-north-1")):
            with self.subTest(partition=partition):
                result = self.configure(LOGS_ON, CALLER % partition, region)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, WIRED)
                self.assert_wired("arn:%s:logs:%s:%s:log-group:%s:*" % (partition, region, ACCOUNT, GROUP),
                                  region)

    def test_removed_without_a_log_group_or_an_sts_answer(self):
        cases = (
            ("logs off", LOGS_OFF, CALLER % "aws"),
            ("STS fails", LOGS_ON, None),
            ("STS answers None", LOGS_ON, "None"),
            ("dna.json is not JSON", "{", CALLER % "aws"),
        )
        for label, dna, caller in cases:
            with self.subTest(case=label):
                result = self.configure(dna, caller)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, REMOVED)
                self.assertFalse(os.path.exists(self.dash))


class DashboardDefaultsTest(unittest.TestCase):
    """grafana/dashboards/pcluster/logs.json as the repository has it."""

    def setUp(self):
        self.dashboard = json.loads(read(LOGS_JSON))

    def test_no_automatic_refresh_and_the_last_hour(self):
        self.assertEqual(self.dashboard["refresh"], "")
        self.assertEqual(self.dashboard["time"], {"from": "now-1h", "to": "now"})

    def test_seven_logs_panels_that_say_what_a_load_costs(self):
        panels = [p for p in q.walk_panels(self.dashboard["panels"]) if p["type"] == "logs"]
        self.assertEqual(len(panels), 7)
        self.assertEqual(len(logs_targets(self.dashboard)), 7)
        for panel in panels:
            with self.subTest(panel=panel["title"]):
                self.assertIn("Logs Insights query", panel["description"])
                self.assertIn("bills", panel["description"])

    def test_a_text_filter_and_no_log_group_selector(self):
        self.assertEqual([v["name"] for v in self.dashboard["templating"]["list"]], ["search"])
        self.assertNotIn("selected group", read(LOGS_JSON))


class StaticTest(unittest.TestCase):

    def test_install_sh_calls_configure_logs_dashboard_inside_the_parallelcluster_guard(self):
        lines = [line.strip() for line in read(INSTALL_SH).split("\n")]
        calls = [i for i, line in enumerate(lines) if "configure_logs_dashboard" in line and not line.startswith("#")]
        self.assertEqual(len(calls), 1)
        self.assertEqual(lines[calls[0]], 'configure_logs_dashboard "${logs_dash}" /etc/chef/dna.json')
        self.assertEqual(lines[calls[0] - 1],
                         'if [[ "${PLATFORM}" == "parallelcluster" && -f "${logs_dash}" ]]; then')

    def test_install_sh_has_no_log_group_code_of_its_own(self):
        text = read(INSTALL_SH)
        for word in ("log_group_name", "get-caller-identity", "arn:aws:"):
            with self.subTest(word=word):
                self.assertNotIn(word, text)

    def test_common_sh_writes_no_fixed_partition(self):
        self.assertEqual([line for line in read(COMMON_SH).split("\n")
                          if "arn:aws:" in line and not line.lstrip().startswith("#")], [])


if __name__ == "__main__":
    unittest.main()
