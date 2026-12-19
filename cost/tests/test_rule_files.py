"""Every rule file is loaded on every platform, and every EC2 service
discovery has the same settings.

prometheus/prometheus.yml (AWS ParallelCluster) lists its rule files by
name, and prometheus/prometheus-pcs.yml (AWS PCS) loads rules/*.yml. A rule
file that is added to prometheus/rules/ and not to the list would load on
PCS only, and its alerts and recording rules would be missing on
ParallelCluster without any error.

compose/head.yml mounts the prometheus directory at /etc/prometheus, so
these tests read the rule_files entries of each config, map them to the
repository, expand them as Prometheus does (a glob in the last path
component), and compare the result with the files in prometheus/rules/.

The three configs find the nodes through EC2 service discovery
(ec2_sd_configs): two entries per job, for node_exporter and for the GPU
exporter. A setting that reaches one entry and not the others shows on one
platform only, or for one kind of node, so DiscoverySettingsTest reads the
settings of every entry.
"""
import glob
import os
import re
import unittest

from . import test_queries as q

RULES_DIR = os.path.join(q.PROMETHEUS, "rules")
MOUNT = "/etc/prometheus/"


def rule_file_entries(text):
    """The entries of the top-level rule_files list of a Prometheus config."""
    lines = text.split("\n")
    starts = [i for i, line in enumerate(lines) if re.match(r"^rule_files:\s*(#.*)?$", line)]
    if len(starts) != 1:
        raise AssertionError("expected one top-level rule_files key, found %d" % len(starts))
    entries = []
    for line in lines[starts[0] + 1:]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = re.match(r"^\s+-\s+(\S+)\s*(#.*)?$", line)
        if m is None:
            break
        entries.append(m.group(1).strip("'\""))
    return entries


def discovery_entries(text):
    """The entries of every ec2_sd_configs list of a Prometheus config, in
    the order of the file: for each entry, its own settings as
    {name: value}. A setting that holds a list or a mapping, as filters,
    has the value ""."""
    entries = []
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        start = re.match(r"^( +)ec2_sd_configs:\s*(#.*)?$", lines[i])
        i += 1
        if start is None:
            continue
        indent = len(start.group(1))
        while i < len(lines):
            line = lines[i]
            if line.strip() and not line.lstrip().startswith("#"):
                if len(line) - len(line.lstrip()) <= indent:
                    break
                first = re.match(r"^ {%d}- (\w+):\s*(.*?)\s*(#.*)?$" % (indent + 2), line)
                setting = re.match(r"^ {%d}(\w+):\s*(.*?)\s*(#.*)?$" % (indent + 4), line)
                if first:
                    entries.append({first.group(1): first.group(2)})
                elif setting and entries:
                    entries[-1][setting.group(1)] = setting.group(2)
                elif setting:
                    raise AssertionError("a setting before the first entry of ec2_sd_configs: %r" % line)
            i += 1
    return entries


class DiscoverySettingsTest(unittest.TestCase):
    """The settings of every EC2 service discovery of the three configs."""

    # Two per job of compute nodes or desktops: node_exporter on port 9100
    # and the GPU exporter on 9400. prometheus.yml has one more, for the
    # ParallelCluster head node's own node_exporter. A new entry gets the
    # settings of the others, and its file's count changes here.
    ENTRIES = {"prometheus.yml": 3, "prometheus-pcs.yml": 2, "prometheus-res.yml": 2}

    def entries(self, config):
        return discovery_entries(q.read(os.path.join(q.PROMETHEUS, config)))

    def test_there_are_seven_discoveries(self):
        self.assertEqual(sorted(self.ENTRIES), sorted(q.ALL_CONFIGS))
        self.assertEqual(sum(self.ENTRIES.values()), 7)
        for config, count in sorted(self.ENTRIES.items()):
            with self.subTest(config=config):
                entries = self.entries(config)
                self.assertEqual(len(entries), count)
                for entry in entries:
                    self.assertRegex(entry.get("port", ""), r"^\d+$")
                    self.assertEqual(entry.get("region"), "__AWS_REGION__")

    def test_every_discovery_takes_the_proxy_from_the_environment(self):
        # On a cluster whose only way out is a proxy, Prometheus has it in
        # its environment (compose/head.yml), and without this setting its
        # calls to the EC2 API don't use it: no target is found, and nothing
        # is scraped.
        for config in q.ALL_CONFIGS:
            with self.subTest(config=config):
                text = q.read(os.path.join(q.PROMETHEUS, config))
                entries = discovery_entries(text)
                self.assertEqual([entry.get("proxy_from_environment") for entry in entries], ["true"] * len(entries))
                # And nothing else does: scrapes stay direct.
                self.assertEqual(len(re.findall(r"^\s*proxy_from_environment:", text, re.M)), len(entries))

    def test_every_discovery_asks_the_ec2_api_once_a_minute(self):
        # Earlier releases asked every 10 s, for each entry: twelve
        # DescribeInstances calls a minute, and twenty-four with Amazon RES
        # discovery, to find a new node at most 50 s sooner. 60 s is also
        # what Prometheus does without the setting.
        for config in q.ALL_CONFIGS:
            with self.subTest(config=config):
                text = q.read(os.path.join(q.PROMETHEUS, config))
                entries = discovery_entries(text)
                self.assertEqual([entry.get("refresh_interval") for entry in entries], ["60s"] * len(entries))
                self.assertEqual(len(re.findall(r"^\s*refresh_interval:", text, re.M)), len(entries))

    def test_the_parser(self):
        text = ("scrape_configs:\n  - job_name: 'a'\n    ec2_sd_configs:  # two entries\n"
                "      # node_exporter\n      - port: 9100\n        region: us-east-1\n\n"
                "        proxy_from_environment: true  # a comment\n        filters:\n"
                "          - name: instance-state-name\n            values: [running]\n"
                "      - region: us-east-1\n        port: 9400\n    relabel_configs:\n"
                "      - source_labels: [__meta_ec2_tag_Name]\n        target_label: instance_name\n"
                "  - job_name: 'b'\n    ec2_sd_configs:\n      - port: 9100\n")
        self.assertEqual(discovery_entries(text), [
            {"port": "9100", "region": "us-east-1", "proxy_from_environment": "true", "filters": ""},
            {"region": "us-east-1", "port": "9400"}, {"port": "9100"}])
        self.assertEqual(discovery_entries("scrape_configs:\n  - job_name: 'a'\n    static_configs: []\n"), [])


class RuleFilesTest(unittest.TestCase):

    def rule_files(self):
        found = sorted(name for name in os.listdir(RULES_DIR) if name.endswith((".yml", ".yaml")))
        self.assertNotEqual(found, [])
        return found

    def loaded(self, config):
        """The files of prometheus/rules/ that a config loads."""
        entries = rule_file_entries(q.read(os.path.join(q.PROMETHEUS, config)))
        self.assertNotEqual(entries, [], config)
        loaded = set()
        for entry in entries:
            self.assertTrue(entry.startswith(MOUNT), "%s: %s is not under %s" % (config, entry, MOUNT))
            paths = glob.glob(os.path.join(q.PROMETHEUS, entry[len(MOUNT):]))
            # An entry that matches nothing loads nothing, without an error.
            self.assertNotEqual(paths, [], "%s: %s matches no file" % (config, entry))
            for path in paths:
                self.assertEqual(os.path.dirname(path), RULES_DIR, "%s: %s is not in prometheus/rules/"
                                 % (config, entry))
                loaded.add(os.path.basename(path))
        return sorted(loaded)

    def test_each_config_loads_every_rule_file(self):
        for config in q.CONFIGS:
            with self.subTest(config=config):
                self.assertEqual(self.loaded(config), self.rule_files())

    def test_the_res_snippet_has_no_rule_files(self):
        # installer/install.sh appends it under scrape_configs.
        self.assertNotIn("rule_files", q.read(os.path.join(q.PROMETHEUS, "prometheus-res.yml")))

    def test_the_parser(self):
        text = ("global:\n  scrape_interval: 15s\nrule_files:  # loaded at start\n"
                "  - /etc/prometheus/rules/a.yml\n\n  # a comment\n  - '/etc/prometheus/rules/b*.yml'  # quoted\n"
                "scrape_configs:\n  - job_name: x\n")
        self.assertEqual(rule_file_entries(text), ["/etc/prometheus/rules/a.yml", "/etc/prometheus/rules/b*.yml"])
        with self.assertRaises(AssertionError):
            rule_file_entries("global: {}\n")


if __name__ == "__main__":
    unittest.main()
