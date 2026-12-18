"""Every rule file is loaded on every platform.

prometheus/prometheus.yml (AWS ParallelCluster) lists its rule files by
name, and prometheus/prometheus-pcs.yml (AWS PCS) loads rules/*.yml. A rule
file that is added to prometheus/rules/ and not to the list would load on
PCS only, and its alerts and recording rules would be missing on
ParallelCluster without any error.

compose/head.yml mounts the prometheus directory at /etc/prometheus, so
these tests read the rule_files entries of each config, map them to the
repository, expand them as Prometheus does (a glob in the last path
component), and compare the result with the files in prometheus/rules/.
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
