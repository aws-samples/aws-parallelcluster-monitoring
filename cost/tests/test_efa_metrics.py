"""The EFA counters that node_exporter exports on every node
(custom-metrics/efa-metrics.sh).

efa-metrics.timer runs the script as root. It reads the hw_counters of each
EFA device from sysfs and writes them, grouped by metric, to efa.prom in
node_exporter's textfile directory. A file that isn't valid there makes
node_exporter drop every textfile metric of the node, the cost and Slurm
series of a head node included.

These tests run the script with bash on a temp sysfs tree, through the two
variables that it has for that, EFA_SYSFS_PATH and EFA_OUTPUT.

The timer runs it on every node, so what it costs counts: earlier releases
started two processes for each counter of each port, some 1,500 on an
instance with 32 EFA devices.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from . import test_queries as q

SCRIPT = os.path.join(q.REPO, "custom-metrics", "efa-metrics.sh")
# The hw_counters of an EFA device.
COUNTERS = ("impaired_remote_conn_events", "lifespan", "rdma_read_bytes", "rdma_read_resp_bytes", "rdma_read_wr_err",
            "rdma_read_wrs", "rdma_write_bytes", "rdma_write_recv_bytes", "rdma_write_wr_err", "rdma_write_wrs",
            "recv_bytes", "recv_wrs", "retrans_bytes", "retrans_pkts", "retrans_timeout_events", "rx_bytes",
            "rx_drops", "rx_pkts", "send_bytes", "send_wrs", "tx_bytes", "tx_pkts", "unresponsive_remote_events")
# Stands in for a command: it records its name in $EFA_TEST_CALLS, and then
# runs the command itself, so that the script works as before.
RECORDING = '#!/bin/bash\necho "${0##*/}" >> "${EFA_TEST_CALLS}"\nexec %s "$@"\n'


def help_and_type(counter):
    return ["# HELP node_amazonefa_%s EFA hw_counter %s from /sys/class/infiniband/*/ports/*/hw_counters"
            % (counter, counter), "# TYPE node_amazonefa_%s counter" % counter]


def sample(counter, device, port, value):
    return 'node_amazonefa_%s{device="%s",port="%s"} %s' % (counter, device, port, value)


class EfaMetricsTest(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.sysfs = os.path.join(self.dir, "infiniband")
        self.out_dir = os.path.join(self.dir, "textfile")
        self.output = os.path.join(self.out_dir, "efa.prom")

    def device(self, name, driver=None, ports=None):
        """A device in the temp sysfs: its driver link, and for each port
        its hw_counters, {port: {counter: text}} (None: no hw_counters)."""
        base = os.path.join(self.sysfs, name)
        os.makedirs(os.path.join(base, "device"))
        if driver is not None:
            target = os.path.join(self.dir, "drivers", driver)
            os.makedirs(target, exist_ok=True)
            os.symlink(target, os.path.join(base, "device", "driver"))
        for port, counters in (ports or {}).items():
            os.makedirs(os.path.join(base, "ports", port))
            if counters is None:
                continue
            os.mkdir(os.path.join(base, "ports", port, "hw_counters"))
            for counter, text in counters.items():
                with open(os.path.join(base, "ports", port, "hw_counters", counter), "w") as f:
                    f.write(text)

    def collect(self, **more):
        """Run the script, and return the lines of efa.prom."""
        env = dict(os.environ, EFA_SYSFS_PATH=self.sysfs, EFA_OUTPUT=self.output, LC_ALL="C")
        env.update(more)
        result = subprocess.run(["bash", SCRIPT], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                universal_newlines=True, env=env)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        # Written aside and renamed: no other file is left.
        self.assertEqual(os.listdir(self.out_dir), ["efa.prom"])
        return q.read(self.output).split("\n")[:-1]

    def test_no_infiniband_class(self):
        self.assertEqual(self.collect(), [])
        self.assertEqual(os.path.getsize(self.output), 0)

    def test_an_empty_file_replaces_stale_metrics(self):
        os.mkdir(self.out_dir)
        with open(self.output, "w") as f:
            f.write(sample("rx_bytes", "rdmap0s6", "1", "5") + "\n")
        self.assertEqual(self.collect(), [])

    def test_no_efa_device(self):
        os.makedirs(self.sysfs)
        self.assertEqual(self.collect(), [])
        self.device("mlx5_0", driver="mlx5_core", ports={"1": {"rx_bytes": "7\n"}})
        self.assertEqual(self.collect(), [])

    def test_a_device_with_the_efa_driver(self):
        self.device("rdmap0s6", driver="efa", ports={"1": {"rx_bytes": "1234\n", "tx_bytes": "0\n"}})
        self.assertEqual(self.collect(), help_and_type("rx_bytes") + [sample("rx_bytes", "rdmap0s6", "1", "1234")]
                         + help_and_type("tx_bytes") + [sample("tx_bytes", "rdmap0s6", "1", "0")])

    def test_a_device_found_by_its_rdma_read_bytes_counter(self):
        # No driver link, or another driver's name: the counter tells.
        self.device("rdmap0s6", ports={"1": {"rdma_read_bytes": "9\n"}})
        self.device("rdmap1s7", driver="unknown", ports={"1": {"rdma_read_bytes": "8\n"}})
        self.assertEqual(self.collect(), help_and_type("rdma_read_bytes") + [
            sample("rdma_read_bytes", "rdmap0s6", "1", "9"), sample("rdma_read_bytes", "rdmap1s7", "1", "8")])

    def test_other_devices_and_entries_are_ignored(self):
        self.device("rdmap0s6", driver="efa", ports={"1": {"rx_bytes": "1\n"}})
        self.device("mlx5_0", driver="mlx5_core", ports={"1": {"rx_bytes": "7\n", "tx_bytes": "7\n"}})
        with open(os.path.join(self.sysfs, "abi_version"), "w") as f:
            f.write("6\n")
        self.assertEqual(self.collect(), help_and_type("rx_bytes") + [sample("rx_bytes", "rdmap0s6", "1", "1")])

    def test_only_whole_numbers_are_samples(self):
        self.device("rdmap0s6", driver="efa", ports={"1": {
            "good": "18446744073709551615\n", "zero": "0\n", "na": "N/A\n", "empty": "", "negative": "-1\n",
            "decimal": "1.5\n", "text": "12abc\n", "two_values": "1 2\n", "two_lines": "1\n2\n",
            "blank_before": " 7\n", "blank_after": "7 \n", "only_newlines": "\n\n",
            # The file's text counts, without the newlines that end it.
            "no_newline": "8", "two_newlines": "9\n\n"}})
        lines = self.collect()
        self.assertEqual([line for line in lines if not line.startswith("#")], [
            sample("good", "rdmap0s6", "1", "18446744073709551615"), sample("no_newline", "rdmap0s6", "1", "8"),
            sample("two_newlines", "rdmap0s6", "1", "9"), sample("zero", "rdmap0s6", "1", "0")])

    def test_ports_and_devices_in_order_under_one_help_and_type(self):
        self.device("rdmap1s7", driver="efa", ports={"1": {"rx_bytes": "30\n", "rx_drops": "3\n"}})
        self.device("rdmap0s6", driver="efa", ports={"1": {"rx_bytes": "10\n"}, "2": {"rx_bytes": "20\n"},
                                                     "3": None})
        self.assertEqual(self.collect(), help_and_type("rx_bytes") + [
            sample("rx_bytes", "rdmap0s6", "1", "10"), sample("rx_bytes", "rdmap0s6", "2", "20"),
            sample("rx_bytes", "rdmap1s7", "1", "30")]
            + help_and_type("rx_drops") + [sample("rx_drops", "rdmap1s7", "1", "3")])

    def test_the_text_format(self):
        # What node_exporter's textfile collector needs: each metric's HELP
        # and TYPE once, before its samples, and its samples together.
        self.device("rdmap0s6", driver="efa", ports={"1": {"rx_bytes": "1\n", "tx_bytes": "2\n", "retrans_pkts": "0\n"},
                                                     "2": {"rx_bytes": "3\n", "tx_bytes": "4\n"}})
        self.device("rdmap1s7", driver="efa", ports={"1": {"rx_bytes": "5\n", "retrans_pkts": "N/A\n"}})
        lines = self.collect()
        seen, current = [], None
        for line in lines:
            if line.startswith("# HELP "):
                current = line.split()[2]
                self.assertNotIn(current, seen)
                seen.append(current)
            elif line.startswith("# TYPE "):
                self.assertEqual(line, "# TYPE %s counter" % current)
            else:
                self.assertRegex(line, r'^%s\{device="[^"]+",port="[^"]+"\} [0-9]+$' % re.escape(str(current)))
        self.assertEqual(seen, ["node_amazonefa_retrans_pkts", "node_amazonefa_rx_bytes", "node_amazonefa_tx_bytes"])
        self.assertEqual(len([line for line in lines if not line.startswith("#")]), 6)

    def many_devices(self):
        """32 EFA devices with one port and 23 counters each, as on the
        largest instances, and the lines of their efa.prom."""
        devices = ["rdmap%ds%d" % (16 + 8 * n, n % 4) for n in range(32)]
        for n, name in enumerate(devices):
            self.device(name, driver="efa", ports={"1": {
                counter: "%d\n" % (1000000 * n + 37 * i) for i, counter in enumerate(COUNTERS)}})
        expected = []
        for counter in sorted(COUNTERS):
            expected += help_and_type(counter)
            expected += [sample(counter, name, "1", 1000000 * devices.index(name) + 37 * COUNTERS.index(counter))
                         for name in sorted(devices)]
        self.assertEqual(len(expected), 23 * (2 + 32))
        return expected

    def test_32_devices_with_23_counters_each(self):
        expected = self.many_devices()
        self.assertEqual(self.collect(), expected)

    def test_no_process_is_started_to_read_a_counter_or_to_name_it(self):
        # cat for each value and basename for each name: with these two the
        # script started more than 1,500 processes on such an instance.
        expected = self.many_devices()
        stubs = os.path.join(self.dir, "bin")
        os.mkdir(stubs)
        calls = os.path.join(self.dir, "calls")
        for name in ("cat", "basename"):
            real = shutil.which(name)
            self.assertIsNotNone(real)
            path = os.path.join(stubs, name)
            with open(path, "w") as f:
                f.write(RECORDING % real)
            os.chmod(path, 0o755)
        lines = self.collect(PATH=stubs + os.pathsep + os.environ["PATH"], EFA_TEST_CALLS=calls)
        self.assertEqual(lines, expected)
        recorded = q.read(calls).split("\n")[:-1] if os.path.exists(calls) else []
        self.assertEqual((recorded.count("cat"), recorded.count("basename")), (0, 0))

    def test_the_default_paths(self):
        text = q.read(SCRIPT)
        self.assertIn('IB_PATH="${EFA_SYSFS_PATH:-/sys/class/infiniband}"\n', text)
        self.assertIn('TEXTFILE_DIR="/var/lib/prometheus/node-exporter"\n', text)
        self.assertIn('OUTPUT="${EFA_OUTPUT:-${TEXTFILE_DIR}/efa.prom}"\n', text)


if __name__ == "__main__":
    unittest.main()
