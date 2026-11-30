"""The Slurm snapshot (cost/slurm_snapshot.py), part 1: the configuration,
the commands and their failure codes, the Slurm client, snapshot.json, the
files and directories, the lock and --dry-run. The derived series and
slurm_jobs.prom are in test_slurm_snapshot_series.py."""
import contextlib
import copy
import fcntl
import io
import json
import os
import stat
import unittest
from unittest import mock

import slurm_snapshot as ss

from . import fakes, stub_slurm

NATIVE = ["scontrol", "squeue", "sdiag"]
NODE_FAMILIES = ["slurm_snapshot_nodes", "slurm_snapshot_partition_nodes", "slurm_snapshot_partition_node_cpus",
                 "slurm_snapshot_partition_cpus", "slurm_snapshot_partition_cpu_load"]
JOB_FAMILIES = ["slurm_snapshot_pending_jobs", "slurm_snapshot_user_memory_bytes",
                "slurm_snapshot_account_memory_bytes"]
RPC_FAMILIES = [n for n in ss.FAMILY_NAMES if n.startswith("slurm_snapshot_rpc_")]
FAMILIES_OF = {"scontrol": NODE_FAMILIES, "squeue": JOB_FAMILIES, "sdiag": RPC_FAMILIES}
NO_CLIENT = "no directory with executable squeue and scontrol"


def argv_of(name):
    return [name] + list(ss.COMMAND_SPECS[name][0])


def jobs_with_pending(name="jobs-v0.0.45.json"):
    """A jobs fixture plus a pending job and a suspended one."""
    doc = stub_slurm.load(name)
    for job_id, state, reason in ((298, ["SUSPENDED"], "None"), (299, ["PENDING"], "Priority")):
        job = copy.deepcopy(doc["jobs"][0])
        job.update(job_id=job_id, job_state=state, state_reason=reason)
        if state == ["PENDING"]:
            job.update(nodes="", job_resources={})
        doc["jobs"].append(job)
    return doc


def command_ok(m):
    return {labels["command"]: v for labels, v in m.series("slurm_snapshot_command_ok")}


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.h = fakes.SnapshotHarness()

    def tearDown(self):
        self.h.close()

    def test_platform_and_source_are_required(self):
        for key, value in (("PLATFORM", None), ("PLATFORM", ""), ("PLATFORM", "res"),
                           ("SLURM_METRICS_SOURCE", None), ("SLURM_METRICS_SOURCE", "Native"),
                           ("SLURM_METRICS_SOURCE", "openmetrics")):
            environ = dict(self.h.environ)
            if value is None:
                del environ[key]
            else:
                environ[key] = value
            self.assertEqual(ss.main([], environ, self.h.deps()), 2, (key, value))
            self.assertIn("ERROR invalid configuration: %s must be" % key, self.h.log())
        self.assertEqual(self.h.runner.calls, [])
        self.assertEqual(os.listdir(self.h.scratch.state), [])
        self.assertEqual(os.listdir(self.h.scratch.textfile), [])

    def test_defaults_and_optional_variables(self):
        c = ss.load_config({"PLATFORM": "pcs", "SLURM_METRICS_SOURCE": "native"})
        self.assertEqual((c.platform, c.metrics_source, c.snapshot_dir, c.textfile_dir, c.bin_dir, c.debug),
                         ("pcs", "native", "/var/lib/aws-parallelcluster-monitoring/slurm-snapshot",
                          "/var/lib/prometheus/node-exporter", None, False))
        c = ss.load_config({"PLATFORM": "parallelcluster", "SLURM_METRICS_SOURCE": "exporter",
                            "SLURM_SNAPSHOT_DIR": "/s", "SLURM_SNAPSHOT_TEXTFILE_DIR": "/t",
                            "SLURM_SNAPSHOT_BIN_DIR": "/b", "SLURM_SNAPSHOT_DEBUG": "1",
                            "CLUSTER_COST_SLURM_BIN_DIR": "/ignored"})
        self.assertEqual((c.snapshot_dir, c.textfile_dir, c.bin_dir, c.debug), ("/s", "/t", "/b", True))

    def test_help(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(ss.main(["--help"], dict(self.h.environ), self.h.deps()), 0)
            self.assertEqual(ss.main(["--bogus"], dict(self.h.environ), self.h.deps()), 2)
        self.assertIn("--dry-run", out.getvalue())
        self.assertIn("unrecognized arguments: --bogus", err.getvalue())
        self.assertEqual(self.h.runner.calls, [])


class CommandsTest(unittest.TestCase):
    """design D1: each command once, in order, with a 30 s timeout; sdiag
    only on the native path."""

    def setUp(self):
        self.h = fakes.SnapshotHarness("pcs")

    def tearDown(self):
        self.h.close()

    def test_argv_timeouts_and_environment(self):
        self.h.environ["SLURM_BITSTR_LEN"] = "64"          # the caller's value reaches no command
        self.assertEqual(self.h.run(), 0)
        calls = self.h.slurm_calls()
        self.assertEqual([c.argv for c in calls], [[os.path.join(self.h.slurm_bin, n)] + argv_of(n)[1:]
                                                   for n in NATIVE])
        self.assertEqual(self.h.runner.calls, calls)        # nothing else runs
        self.assertEqual([c.timeout for c in calls], [30.0, 30.0, 30.0])
        self.assertEqual([c.env.get("SLURM_BITSTR_LEN") for c in calls], [None, "0", None])
        self.assertEqual({c.env["PATH"] for c in calls}, {"/usr/local/bin:/usr/bin:/bin"})
        self.assertEqual(command_ok(self.h.metrics()), {"scontrol": 1, "squeue": 1, "sdiag": 1})

    def test_exporter_path_runs_no_sdiag(self):
        h = fakes.SnapshotHarness("parallelcluster", "exporter")
        try:
            self.assertEqual(h.run(), 0)
            self.assertEqual([os.path.basename(c.argv[0]) for c in h.slurm_calls()], ["scontrol", "squeue"])
            self.assertEqual(list(h.snapshot()["commands"]), ["scontrol", "squeue"])
            m = h.metrics()
            self.assertEqual(m.families, list(ss.HEALTH_FAMILIES))
            self.assertEqual(command_ok(m), {"scontrol": 1, "squeue": 1})
            self.assertTrue(h.jobs().series("slurm_job_node"))     # the job-to-node mapping on both paths
        finally:
            h.close()

    def test_stub_executables(self):
        """The real runner and the stub executables, which log their argv."""
        for source, want in (("native", NATIVE), ("exporter", ["scontrol", "squeue"])):
            h = fakes.SnapshotHarness("parallelcluster", source)
            try:
                log = h.scratch.path("stub.log")
                h.environ["COST_SLURM_STUB_LOG"] = log
                self.assertEqual(ss.main([], dict(h.environ), h.deps(runner=ss.run_command)), 0)
                self.assertEqual(fakes.read_stub_log(log), [{"argv": argv_of(n)} for n in want])
                self.assertEqual(h.runner.calls, [])
                m = h.metrics()
                self.assertEqual(command_ok(m), {n: 1 for n in want})
                self.assertEqual({labels["command"] for labels, _ in
                                  m.series("slurm_snapshot_command_duration_seconds")}, set(want))
            finally:
                h.close()

    def test_missing_sdiag_fails_only_sdiag(self):
        os.unlink(os.path.join(self.h.slurm_bin, "sdiag"))
        self.assertEqual(ss.main([], dict(self.h.environ), self.h.deps(runner=ss.run_command)), 0)
        commands = self.h.snapshot()["commands"]
        self.assertEqual({n: c["code"] for n, c in commands.items()},
                         {"scontrol": None, "squeue": None, "sdiag": "SlurmNotFound"})
        self.assertTrue(commands["sdiag"]["message"].startswith("sdiag couldn't be executed: [Errno 2]"))
        m = self.h.metrics()
        self.assertEqual(command_ok(m), {"scontrol": 1, "squeue": 1, "sdiag": 0})
        self.assertIn("slurm_snapshot_nodes", m.families)
        self.assertFalse(set(RPC_FAMILIES) & set(m.families))


class FailureCodesTest(unittest.TestCase):
    """Each code of each command (v3.0's slurm_command() codes): recorded in
    snapshot.json and in slurm_snapshot_command_ok; that command's families
    are absent, and slurm_jobs.prom stays as it was when squeue failed."""

    def setUp(self):
        self.h = fakes.SnapshotHarness("pcs")
        self.h.use_slurm("nodes-v0.0.45.json", jobs_with_pending())
        self.assertEqual(self.h.run(), 0)                   # a first run writes every file
        m = self.h.metrics()
        for family in NODE_FAMILIES + JOB_FAMILIES + RPC_FAMILIES:
            self.assertIn(family, m.families)
        self.h.clock.advance(60)

    def tearDown(self):
        self.h.close()

    def check(self, name, answer, code, message):
        jobs_text = self.h.text(ss.JOBS_TEXTFILE)
        jobs_inode = os.stat(self.h.path(ss.JOBS_TEXTFILE)).st_ino
        self.h.runner.on(fakes.is_command(name), answer, times=1)
        self.h.stderr.truncate(0)
        self.h.stderr.seek(0)
        self.assertEqual(self.h.run(), 0)
        doc = self.h.snapshot()
        self.assertEqual(doc["commands"][name], {"argv": argv_of(name), "code": code, "message": message,
                                                 "seconds": 0.0})
        self.assertEqual({n: c["code"] for n, c in doc["commands"].items() if n != name},
                         {n: None for n in NATIVE if n != name})
        self.assertEqual(doc["nodes"] is None, name == "scontrol")
        self.assertEqual(doc["jobs"] is None, name == "squeue")
        m = self.h.metrics()
        self.assertEqual(command_ok(m), {n: 0 if n == name else 1 for n in NATIVE})
        for command, families in FAMILIES_OF.items():
            for family in families:
                self.assertEqual(family in m.families, command != name, (name, family))
        if name == "squeue":
            self.assertEqual(self.h.text(ss.JOBS_TEXTFILE), jobs_text)
            self.assertEqual(os.stat(self.h.path(ss.JOBS_TEXTFILE)).st_ino, jobs_inode)
        else:
            self.assertNotEqual(os.stat(self.h.path(ss.JOBS_TEXTFILE)).st_ino, jobs_inode)
        self.assertIn("WARNING %s failed: %s: %s" % (name, code, message), self.h.log())
        self.h.clock.advance(60)

    def test_slurm_not_found(self):
        for name in NATIVE:
            answer = ss.CommandResult(rc=127, stderr="[Errno 8] Exec format error: '%s'" % name, not_found=True)
            self.check(name, answer, "SlurmNotFound",
                       "%s couldn't be executed: [Errno 8] Exec format error: '%s'" % (name, name))

    def test_timeout(self):
        for name in NATIVE:
            self.check(name, ss.CommandResult(rc=-9, timed_out=True), "Timeout", "%s killed after 30 s" % name)

    def test_non_zero_exit(self):
        for name in NATIVE:
            answer = ss.CommandResult(rc=1, stderr="%s: error: Unable to contact slurm controller\n" % name)
            self.check(name, answer, "SlurmCommandFailed",
                       "%s exited with 1: %s: error: Unable to contact slurm controller" % (name, name))

    def test_errors_array_with_exit_0(self):
        for name in NATIVE:
            doc = stub_slurm.load("jobs-errors.json")
            doc[ss.COMMAND_SPECS[name][1]] = {} if name == "sdiag" else []
            self.check(name, fakes.ok(doc), "SlurmCommandFailed",
                       "%s reported an error: Unable to contact slurm controller (connect failure)" % name)

    def test_invalid_json(self):
        for name in NATIVE:
            key = ss.COMMAND_SPECS[name][1]
            what = "object" if name == "sdiag" else "list"
            for answer, message in ((fakes.ok("%s: no JSON plugin" % name), "%s printed no JSON object" % name),
                                    (fakes.ok("[]"), "%s printed no JSON object" % name),
                                    (fakes.ok({key: "x", "errors": []}), "%s printed no %s %s" % (name, key, what)),
                                    (fakes.ok({"meta": {}}), "%s printed no %s %s" % (name, key, what)),
                                    (fakes.ok({key: [], "errors": "x"}),
                                     "%s printed an errors field that isn't a list" % name)):
                self.check(name, answer, "SlurmJsonInvalid", message)

    def test_message_is_one_line_of_at_most_200_characters(self):
        answer = ss.CommandResult(rc=2, stderr="squeue: error:\n\tfirst  line\n" + "x" * 300)
        self.h.runner.on(fakes.is_command("squeue"), answer, times=1)
        self.h.run()
        message = self.h.snapshot()["commands"]["squeue"]["message"]
        self.assertEqual(len(message), 200)
        self.assertTrue(message.startswith("squeue exited with 2: squeue: error: first line xxx"))

    def test_warnings_at_debug_only(self):
        self.h.use_slurm("nodes-edge.json", "jobs-edge.json")
        self.h.run()
        self.assertNotIn("has no job_resources", self.h.log())
        self.h.environ["SLURM_SNAPSHOT_DEBUG"] = "1"
        self.h.clock.advance(60)
        self.h.run()
        self.assertIn("DEBUG squeue warning: Job 407 has no job_resources", self.h.log())
        self.assertIn("DEBUG scontrol warning: Job 407 has no job_resources", self.h.log())


class SlurmClientTest(unittest.TestCase):
    def setUp(self):
        self.h = fakes.SnapshotHarness("parallelcluster")

    def tearDown(self):
        self.h.close()

    def check_no_client(self):
        self.assertEqual(self.h.run(), 0)
        self.assertEqual(self.h.runner.calls, [])
        doc = self.h.snapshot()
        self.assertEqual((doc["slurm_bin_dir"], doc["found_by"], doc["nodes"], doc["jobs"]), (None, None, None, None))
        self.assertEqual(doc["commands"], {n: {"argv": argv_of(n), "code": "SlurmNotFound", "message": NO_CLIENT,
                                               "seconds": None} for n in NATIVE})
        m = self.h.metrics()
        self.assertEqual(m.families, ["slurm_snapshot_command_ok"])      # nothing ran: no duration
        self.assertEqual(command_ok(m), {n: 0 for n in NATIVE})
        self.assertFalse(os.path.exists(self.h.path(ss.JOBS_TEXTFILE)))
        self.assertIn("WARNING Slurm client not found: SlurmNotFound: " + NO_CLIENT, self.h.log())

    def test_no_slurm_client(self):
        del self.h.environ["SLURM_SNAPSHOT_BIN_DIR"]
        empty = self.h.scratch.path("empty")
        os.mkdir(empty)
        self.h.environ["PATH"] = empty
        self.check_no_client()
        client = self.h.scratch.path("opt", "slurm", "bin")              # /opt/slurm/bin under the root
        os.makedirs(client)
        fakes.write_slurm_stubs(client, "nodes-v0.0.44.json")
        self.h.clock.advance(60)
        self.assertEqual(self.h.run(), 0)
        doc = self.h.snapshot()
        self.assertEqual((doc["slurm_bin_dir"], doc["found_by"]), (client, "/opt/slurm/bin"))
        self.assertEqual([c.argv[0] for c in self.h.slurm_calls()], [os.path.join(client, n) for n in NATIVE])

    def test_override_without_a_client(self):
        os.unlink(os.path.join(self.h.slurm_bin, "scontrol"))
        os.makedirs(self.h.scratch.path("opt", "slurm", "bin"))
        fakes.write_slurm_stubs(self.h.scratch.path("opt", "slurm", "bin"), "nodes-v0.0.44.json")
        self.check_no_client()                                            # no fallback to the lookup


class SnapshotDocumentTest(unittest.TestCase):
    """design "Reference: snapshot.json"."""

    def setUp(self):
        self.h = fakes.SnapshotHarness("pcs")

    def tearDown(self):
        self.h.close()

    def test_document(self):
        jobs = jobs_with_pending()
        self.h.use_slurm("nodes-v0.0.45.json", jobs)
        self.h.runner.on(fakes.is_command("squeue"), ss.CommandResult(stdout=json.dumps(jobs), duration=0.40234),
                         seconds=5)                              # the clock moves while squeue runs
        self.assertEqual(self.h.run(), 0)
        doc = self.h.snapshot()
        self.assertEqual(list(doc), ["schema", "taken_at", "platform", "metrics_source", "slurm_bin_dir",
                                     "found_by", "commands", "nodes", "jobs"])
        self.assertEqual((doc["schema"], doc["taken_at"], doc["platform"], doc["metrics_source"]),
                         (1, fakes.START, "pcs", "native"))
        self.assertEqual((doc["slurm_bin_dir"], doc["found_by"]), (self.h.slurm_bin, "SLURM_SNAPSHOT_BIN_DIR"))
        self.assertEqual(doc["commands"], {
            "scontrol": {"argv": ["scontrol", "show", "nodes", "--json"], "code": None, "message": "", "seconds": 0.0},
            "squeue": {"argv": ["squeue", "--json"], "code": None, "message": "", "seconds": 0.402},
            "sdiag": {"argv": ["sdiag", "--json"], "code": None, "message": "", "seconds": 0.0}})
        self.assertEqual(doc["nodes"], stub_slurm.load("nodes-v0.0.45.json"))
        # RUNNING, and COMPLETED with COMPLETING (206); not SUSPENDED (298) or PENDING (299).
        self.assertEqual([j["job_id"] for j in doc["jobs"]["jobs"]], [201, 202, 203, 204, 205, 206])
        self.assertEqual(doc["jobs"]["jobs"], jobs["jobs"][:6])
        self.assertEqual({k: v for k, v in doc["jobs"].items() if k != "jobs"},
                         {k: v for k, v in jobs.items() if k != "jobs"})

    def test_configuring_jobs_are_kept(self):
        self.h.use_slurm("nodes-v0.0.44.json", "jobs-v0.0.44.json")
        self.h.run()
        self.assertEqual([j["job_id"] for j in self.h.snapshot()["jobs"]["jobs"]], [101, 102, 103, 105])

    def test_builder(self):
        nodes, jobs = stub_slurm.load("nodes-v0.0.44.json"), stub_slurm.load("jobs-v0.0.44.json")
        doc = ss.build_snapshot_document(1795608000.5, "parallelcluster", "exporter", "/opt/slurm/bin",
                                         "/opt/slurm/bin", [ss.Outcome("scontrol", data=nodes),
                                                            ss.Outcome("squeue", "Timeout", "squeue killed after 30 s",
                                                                       30.002, data=jobs)])
        self.assertEqual(doc["commands"]["squeue"], {"argv": ["squeue", "--json"], "code": "Timeout",
                                                     "message": "squeue killed after 30 s", "seconds": 30.002})
        self.assertEqual((doc["nodes"], doc["jobs"]), (nodes, None))
        self.assertNotIn("sdiag", doc["commands"])
        self.assertEqual(json.loads(json.dumps(doc)), doc)


class FilesTest(unittest.TestCase):
    def setUp(self):
        self.h = fakes.SnapshotHarness("parallelcluster")

    def tearDown(self):
        self.h.close()

    def mode(self, path):
        return stat.S_IMODE(os.stat(path).st_mode)

    def test_names_and_modes(self):
        self.assertEqual(self.h.run(), 0)
        self.assertEqual(sorted(os.listdir(self.h.scratch.state)), [".lock", "snapshot.json"])
        self.assertEqual(sorted(os.listdir(self.h.scratch.textfile)), ["slurm_jobs.prom", "slurm_snapshot.prom"])
        self.assertEqual(self.mode(self.h.path(ss.SNAPSHOT_FILE)), 0o600)
        self.assertEqual(self.mode(os.path.join(self.h.scratch.state, ss.LOCK_FILE)), 0o600)
        self.assertEqual(self.mode(self.h.path(ss.JOBS_TEXTFILE)), 0o644)
        self.assertEqual(self.mode(self.h.path(ss.SNAPSHOT_TEXTFILE)), 0o644)
        for tmp in (ss.SNAPSHOT_TEXTFILE_TMP, ss.JOBS_TEXTFILE_TMP, ss.SNAPSHOT_TMP):
            self.assertFalse(tmp.endswith(".prom"), tmp)
        m = self.h.metrics()                                       # raises if a family is in two blocks
        self.assertEqual(m.families, [f for f in ss.FAMILY_NAMES if f in m.families])

    def test_every_run_replaces_the_files(self):
        self.h.run()
        inodes = [os.stat(self.h.path(n)).st_ino for n in (ss.SNAPSHOT_FILE, ss.JOBS_TEXTFILE, ss.SNAPSHOT_TEXTFILE)]
        self.h.clock.advance(60)
        self.h.run()
        for name, inode in zip((ss.SNAPSHOT_FILE, ss.JOBS_TEXTFILE, ss.SNAPSHOT_TEXTFILE), inodes):
            self.assertNotEqual(os.stat(self.h.path(name)).st_ino, inode, name)
        self.assertEqual(self.h.snapshot()["taken_at"], fakes.START + 60)

    def test_leftover_temporary_symlinks_are_not_followed(self):
        victim = self.h.scratch.path("victim")
        with open(victim, "w") as f:
            f.write("keep")
        for directory, tmp in ((self.h.scratch.state, ss.SNAPSHOT_TMP), (self.h.scratch.textfile, ss.JOBS_TEXTFILE_TMP),
                               (self.h.scratch.textfile, ss.SNAPSHOT_TEXTFILE_TMP)):
            os.symlink(victim, os.path.join(directory, tmp))
        self.assertEqual(self.h.run(), 0)
        with open(victim) as f:
            self.assertEqual(f.read(), "keep")
        self.assertEqual(sorted(os.listdir(self.h.scratch.textfile)), ["slurm_jobs.prom", "slurm_snapshot.prom"])
        self.assertEqual(sorted(os.listdir(self.h.scratch.state)), [".lock", "snapshot.json"])

    def test_write_failure_exits_1_and_writes_the_rest(self):
        real = os.replace

        def failing(src, dst):
            if dst.endswith(ss.JOBS_TEXTFILE):
                raise OSError(28, "No space left on device")
            return real(src, dst)
        with mock.patch.object(ss.os, "replace", failing):
            self.assertEqual(self.h.run(), 1)
        self.assertEqual(sorted(os.listdir(self.h.scratch.textfile)), ["slurm_snapshot.prom"])
        self.assertTrue(os.path.exists(self.h.path(ss.SNAPSHOT_FILE)))
        self.assertIn("ERROR couldn't write %s" % self.h.path(ss.JOBS_TEXTFILE), self.h.log())

    def test_unexpected_error_exits_1(self):
        with mock.patch.object(ss, "build_families", side_effect=RuntimeError("boom")):
            self.assertEqual(self.h.run(), 1)
        self.assertIn("ERROR unexpected error", self.h.log())
        self.assertEqual(os.listdir(self.h.scratch.textfile), [])


class DirectoryTest(unittest.TestCase):
    """Exit 2, no command and nothing written for an unsafe directory."""

    def check_refused(self, h, words):
        self.assertEqual(h.run(), 2)
        self.assertIn(words, h.log())
        self.assertEqual(h.runner.calls, [])
        self.assertEqual(os.listdir(h.scratch.textfile), [])
        self.assertEqual(os.listdir(h.scratch.state), [])

    def test_unsafe_directories(self):
        for variable in ("SLURM_SNAPSHOT_DIR", "SLURM_SNAPSHOT_TEXTFILE_DIR"):
            h = fakes.SnapshotHarness()
            try:
                directory = h.environ[variable]
                link = h.scratch.path("link")
                os.symlink(directory, link)
                h.environ[variable] = link
                self.check_refused(h, "%s is a symlink" % link)
                h.environ[variable] = "relative/dir"
                self.check_refused(h, "relative/dir is not an absolute path")
                h.environ[variable] = h.scratch.path("missing")
                self.check_refused(h, "No such file or directory")
                h.environ[variable] = directory
                os.chmod(directory, 0o775)
                self.check_refused(h, "%s is writable by group or others (mode 0775)" % directory)
                os.chmod(directory, 0o757)
                self.check_refused(h, "is writable by group or others (mode 0757)")
                os.chmod(directory, 0o755)
                self.assertEqual(h.run(), 0)
            finally:
                h.close()

    def test_foreign_owner(self):
        h = fakes.SnapshotHarness()
        try:
            h.owner_uid = os.getuid() + 1                 # the expected owner (root in production)
            self.check_refused(h, "is owned by uid %d, not %d" % (os.getuid(), os.getuid() + 1))
        finally:
            h.close()


class LockAndDryRunTest(unittest.TestCase):
    def setUp(self):
        self.h = fakes.SnapshotHarness("pcs")

    def tearDown(self):
        self.h.close()

    def test_lock_held_by_another_run(self):
        fd = os.open(os.path.join(self.h.scratch.state, ss.LOCK_FILE), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(self.h.run(), 0)
            self.assertEqual(self.h.runner.calls, [])
            self.assertEqual(os.listdir(self.h.scratch.textfile), [])
            self.assertEqual(os.listdir(self.h.scratch.state), [ss.LOCK_FILE])
            self.assertIn("INFO another run holds the lock: nothing to do", self.h.log())
            self.assertEqual(self.h.run("--dry-run"), 0)            # the dry run takes no lock
            self.assertEqual(len(self.h.slurm_calls()), 3)
        finally:
            os.close(fd)
        self.assertEqual(self.h.run(), 0)
        self.assertTrue(os.path.exists(self.h.path(ss.SNAPSHOT_FILE)))

    def test_dry_run_prints_both_textfiles_and_writes_nothing(self):
        self.assertEqual(self.h.run("--dry-run"), 0)
        self.assertEqual(os.listdir(self.h.scratch.state), [])           # not even the lock file
        self.assertEqual(os.listdir(self.h.scratch.textfile), [])
        out = self.h.stdout.getvalue()
        m = fakes.Exposition(out)
        self.assertEqual(m.families[0], "slurm_snapshot_command_ok")
        self.assertEqual(m.families[-1], "slurm_job_node")
        self.assertEqual(self.h.run(), 0)
        self.assertEqual(out, self.h.text(ss.SNAPSHOT_TEXTFILE) + self.h.text(ss.JOBS_TEXTFILE))


class LogTest(unittest.TestCase):
    def test_one_info_line_per_run(self):
        h = fakes.SnapshotHarness("pcs")
        try:
            h.use_slurm("nodes-v0.0.45.json", jobs_with_pending())
            h.runner.on(fakes.is_command("scontrol"), lambda call: ss.CommandResult(
                stdout=stub_slurm.read("nodes-v0.0.45.json"), duration=0.2144))
            h.runner.on(fakes.is_command("sdiag"), ss.CommandResult(rc=1, stderr="sdiag: error: x", duration=0.031))
            self.assertEqual(h.run(), 0)
            info = [line for line in h.log().splitlines() if line.startswith("INFO ")]
            self.assertEqual(info, ["INFO run done: scontrol ok in 0.214 s, squeue ok in 0.000 s, "
                                    "sdiag SlurmCommandFailed in 0.031 s; 7 nodes, 8 jobs"])
            h.runner.on(fakes.is_command("squeue"), ss.CommandResult(rc=-9, timed_out=True, duration=30.0))
            h.clock.advance(60)
            h.run()
            self.assertIn("INFO run done: scontrol ok in 0.214 s, squeue Timeout in 30.000 s, "
                          "sdiag SlurmCommandFailed in 0.031 s; 7 nodes, jobs unknown", h.log())
        finally:
            h.close()


if __name__ == "__main__":
    unittest.main()
