"""The slurm stage: Slurm parsing (AC 35, AC 44) for data_parser v0.0.42,
v0.0.44 and v0.0.45 and the edge cases, and the read of the Slurm snapshot
(v3.4 design D4): the failure codes of its commands and the causes of
SlurmSnapshotUnavailable. The Slurm client lookup is slurm_snapshot's, in
test_slurm_snapshot.py."""
import json
import os
import unittest

import cluster_cost as cc

from . import fakes, stub_slurm


def instances(platform):
    """The valid instances of a fleet fixture, as discovery returns them."""
    names = (["pc-describe-instances.json"] if platform == "parallelcluster"
             else ["pcs-describe-instances-cluster-id.json", "pcs-describe-instances-pcs-cluster-id.json"])
    out = {}
    for name in names:
        for rec in fakes.fixture("aws", name):
            inst, _ = cc.parse_instance(rec, cc.parse_tags(rec["Tags"]), platform)
            if inst is not None:
                out[inst.instance_id] = inst
    return [out[k] for k in sorted(out)]


def make_run(platform="parallelcluster", root="/nonexistent-root"):
    config = cc.Config(platform=platform, cluster_id=fakes.PC_CLUSTER if platform == "parallelcluster"
                       else fakes.PCS_CLUSTER, region=fakes.REGION, state_dir="/nonexistent",
                       textfile_dir="/nonexistent")
    clock = fakes.FakeClock()
    return cc.Run(config, cc.Deps(runner=fakes.FakeRunner(clock), clock=clock, owner_uid=os.getuid(), root=root,
                                  environ={}))


def parsed(nodes, jobs):
    """SlurmData from two fixtures, parsed as the stage does."""
    slurm = cc.SlurmData("/x", "test")
    slurm.nodes = cc.parse_slurm_nodes(stub_slurm.load(nodes)["nodes"])
    cc.parse_slurm_jobs(slurm, stub_slurm.load(jobs)["jobs"])
    return slurm


def shares(slurm):
    """(job_id, node) -> share of the node, before scaling."""
    return {(e.job_id, e.node): cc.share_of(e, slurm.nodes[e.node]) for e in slurm.shares}


class MemoryIsConsumableTest(unittest.TestCase):
    """AC 35, and the flag forms of design-checks/logic_check.py."""

    def test_forms(self):
        for select_type in (["CPU", "MEMORY"], ["CORE", "MEMORY"], ["CPU", "MEMORY", "PACK_NODES"],
                            ["CR_CPU_MEMORY"], ["CR_CORE_MEMORY", "CR_PACK_NODES"], ["CR_MEMORY"], "CR_CPU_MEMORY"):
            self.assertTrue(cc.memory_is_consumable(select_type), select_type)
        for select_type in (["CPU"], ["CR_CPU"], ["CR_CORE", "CR_ONE_TASK_PER_CORE", "ENFORCE_BINDING_GRES"], [],
                            None, "CR_CPU", {"MEMORY": 1}, 7, [None, 3]):
            self.assertFalse(cc.memory_is_consumable(select_type), select_type)


class GresTest(unittest.TestCase):
    def test_gpu_counts(self):
        cases = {
            "gpu:T4:1(S:0)": 1,
            "gpu:a100:8(S:0-1)": 8,
            "gpu:a100:4(S:0,2),gpu:1g.10gb:7(S:1)": 11,             # MIG devices, a comma inside parentheses
            "gpu:a100:2(IDX:0,2),gpu:1g.10gb:2(IDX:5-6)": 4,
            "gpu:h100:4(IDX:0,2,4,6)": 4,
            "gpu:a10g:1(S:0),gpu:1g.5gb:2(S:0),shard:a10g:4(S:0)": 3,
            "gpu:4": 4, "gpu:a100": 1, "gpu": 1, "gpu:a100:0": 0,
            "nvme:1,mps:100(S:0)": 0, "": 0, "(null)": 0, "gpu:a100:x": 0, "gpu:t4:²": 0,
        }
        for text, want in cases.items():
            self.assertEqual(cc.gpu_count(text), want, text)
        self.assertEqual(cc.gpu_count(None), 0)
        self.assertEqual(cc.split_gres("a(1,2),b,(c,(d,e)),f"), ["a(1,2)", "b", "(c,(d,e))", "f"])

    def test_tres_gpus(self):
        self.assertEqual(cc.tres_gpus("cpu=8,mem=16G,node=2,billing=8,gres/gpu=4,gres/gpu:a100=4"), 4)
        self.assertEqual(cc.tres_gpus("cpu=8,gres/gpu:a100=4"), 0)
        self.assertEqual(cc.tres_gpus(None), 0)

    def test_numbers(self):
        self.assertEqual(cc.slurm_int({"set": True, "infinite": False, "number": 4}, 1), 4)
        self.assertIsNone(cc.slurm_int({"set": False, "infinite": False, "number": 4}, 1))
        self.assertIsNone(cc.slurm_int({"set": True, "infinite": True, "number": 4}, 1))
        self.assertIsNone(cc.slurm_int(True, 0))
        self.assertIsNone(cc.slurm_int(2.0, 0))
        self.assertIsNone(cc.slurm_int(0, 1))
        self.assertEqual(cc.slurm_int(0, 0), 0)
        self.assertEqual(cc.state_flags("RUNNING"), {"RUNNING"})
        self.assertEqual(cc.state_flags(["RUNNING", "CONFIGURING", 3]), {"RUNNING", "CONFIGURING"})
        self.assertEqual(cc.state_flags(None), frozenset())


class FixtureParsingTest(unittest.TestCase):
    """The field paths are the same in data_parser v0.0.42, v0.0.44 and
    v0.0.45; select_type uses CR_TYPE flags in the first two and
    SELECT_TYPE_PARAM flags in v0.0.45."""

    def test_v0_0_42(self):
        s = parsed("nodes-v0.0.42.json", "jobs-v0.0.42.json")
        n = s.nodes["compute-st-c6i-1"]
        self.assertEqual((n.cpus, n.memory, n.gpus), (2, 6576, 0))      # effective_cpus; real - specialized memory
        self.assertEqual((n.address, n.hostname, n.instance_id), ("10.0.1.21", "ip-10-0-1-21", None))
        g = s.nodes["gpu-st-p4d-1"]
        self.assertEqual((g.cpus, g.memory, g.gpus, g.address), (96, 1100000, 11, "gpu-st-p4d-1"))
        self.assertEqual(s.nodes["compute-dy-c6i-2"].states, {"DOWN", "CLOUD", "NOT_RESPONDING"})
        self.assertEqual(len(s.nodes), 5)
        self.assertEqual(s.jobs, 4)
        got = shares(s)
        self.assertEqual(got[(301, "compute-st-c6i-1")], 0.75)          # memory 4932 / 6576 dominates
        self.assertAlmostEqual(got[(302, "gpu-st-p4d-1")], 4 / 11.0, places=12)   # 2 A100 + 2 MIG of 11
        self.assertEqual(got[(303, "compute-st-c6i-2")], 1.0)           # nodes.whole
        self.assertEqual(got[(305, "compute-st-c6i-1")], 0.5)
        self.assertTrue(all(e.memory_counts for e in s.shares))          # ["CORE", "MEMORY"]
        self.assertEqual(s.busy, {"compute-st-c6i-1", "compute-st-c6i-2", "gpu-st-p4d-1", "compute-dy-c6i-2"})

    def test_v0_0_44(self):
        s = parsed("nodes-v0.0.44.json", "jobs-v0.0.44.json")
        self.assertEqual(s.nodes["od-st-od-cr-1"].instance_id, "i-0a00000000000a002")
        self.assertEqual(s.nodes["gpu-dy-gpu-cr-1"].gpus, 1)
        got = shares(s)
        # ["CPU"]: memory isn't scheduled, so the job's full-node memory figure reserves nothing.
        self.assertEqual(got[(101, "od-st-od-cr-1")], 0.5)
        self.assertFalse(any(e.memory_counts for e in s.shares))
        self.assertEqual(got[(103, "gpu-dy-gpu-cr-1")], 1.0)            # the node's only GPU
        self.assertEqual(got[(102, "spot-dy-spot-cr-1")], 1.0)
        job101 = [e for e in s.shares if e.job_id == 101][0]
        self.assertEqual((job101.username, job101.account), ("user1", "none"))   # the job name is text, not JSON
        # CONFIGURING holds resources but isn't busy for the mapping check.
        self.assertIn("gpu-dy-gpu-cr-2", s.holding)
        self.assertNotIn("gpu-dy-gpu-cr-2", s.busy)

    def test_v0_0_45(self):
        s = parsed("nodes-v0.0.45.json", "jobs-v0.0.45.json")
        self.assertEqual(s.nodes["cb-1"].gpus, 8)
        self.assertIsNone(s.nodes["od-1"].instance_id)
        got = shares(s)
        self.assertEqual(got[(201, "od-1")], 0.75)                      # ["CR_CPU_MEMORY"]: memory counts
        self.assertEqual(got[(205, "od-1")], 0.5)
        self.assertEqual(got[(204, "cb-1")], 0.5)                       # 4 of 8 GPUs, commas inside parentheses
        uid = [e for e in s.shares if e.job_id == 205][0]
        self.assertEqual((uid.username, uid.account), ("uid:1005", "none"))
        self.assertIn("od-2", s.holding)                                # COMPLETING holds resources...
        self.assertNotIn("od-2", s.busy)                                # ...but isn't busy

    def test_edge_cases(self):
        s = parsed("nodes-edge.json", "jobs-edge.json")
        self.assertEqual(set(s.nodes), {"e-wrapped", "e-unset", "e-nomem"})     # invalid records skipped
        w, u, n = s.nodes["e-wrapped"], s.nodes["e-unset"], s.nodes["e-nomem"]
        self.assertEqual((w.cpus, w.memory, w.gpus, w.states), (6, 30000, 3, {"MIXED"}))  # wrapped, string state
        self.assertEqual((u.cpus, u.memory), (4, 16000))     # unset effective_cpus, no specialized_memory
        self.assertEqual(n.memory, -512)
        self.assertEqual(s.jobs, 5)                          # 403 PENDING, 406 bad user_name, 407 no resources
        got = shares(s)
        self.assertEqual(got[(401, "e-wrapped")], 0.5)       # string job_state, wrapped numbers, tres_alloc_str
        j401 = [e for e in s.shares if e.job_id == 401][0]
        self.assertEqual((j401.cpus, j401.memory, j401.gpus), (3, 15000, 1.0))
        self.assertEqual(got[(402, "e-unset")], 0.25)        # ["CR_CPU"]: the full-node memory counts for nothing
        j402 = [e for e in s.shares if e.job_id == 402][0]
        self.assertEqual((j402.username, j402.account), ("uid:1002", "none"))
        self.assertAlmostEqual(got[(404, "e-wrapped")], 2 / 3.0, places=12)    # gres/gpu=4 over 2 nodes
        self.assertEqual(got[(404, "e-unset")], 0.25)        # no GPU on the node: CPU and memory only
        self.assertEqual([(e.job_id, e.node) for e in s.shares if e.job_id == 405], [(405, "e-nomem")])
        self.assertEqual(got[(405, "e-nomem")], 0.5)         # M <= 0: memory ignored
        self.assertEqual(got[(408, "e-unset")], 1.0)
        self.assertNotIn(403, {e.job_id for e in s.shares})
        self.assertIn("e-nomem", s.busy)                     # job 406 is skipped, but its node is busy

    def test_truncation_before_merging(self):
        doc = stub_slurm.load("jobs-v0.0.45.json")
        for job, name in zip(doc["jobs"][:2], ("u" * 128 + "-a", "u" * 128 + "-b")):
            job["user_name"] = name
            job["account"] = "p" * 200
        slurm = cc.SlurmData()
        slurm.nodes = cc.parse_slurm_nodes(stub_slurm.load("nodes-v0.0.45.json")["nodes"])
        cc.parse_slurm_jobs(slurm, doc["jobs"])
        self.assertEqual({(e.username, e.account) for e in slurm.shares if e.job_id in (201, 202)},
                         {("u" * 128, "p" * 128)})


def live_instance(instance_id, role):
    return cc.Instance(instance_id, "c6i.large", "us-east-1a", "default", "RunInstances", "on_demand", role)


class LiveFixtureTest(unittest.TestCase):
    """The sanitized `scontrol show nodes --json` and `squeue --json` output
    captured during the live validation: ParallelCluster 3.16.3 with Slurm
    25.11.8, and PCS with Slurm 25.11.8 and 26.05.5. Job A (-c 1 on an
    On-Demand node, account a) and job B (--gres=gpu:1, account b) were
    running, and the Spot node was idle. The expected values are the ones
    the collector recorded in the same live run."""

    # fixture prefix -> (data_parser, {node: (C, M, G, address, hostname, instance_id, states)},
    #                    [(node, job, user, account, c, m, g, share)], instance IDs without a Slurm node)
    CASES = {
        "parallelcluster-3.16.3-slurm-25.11.8": (
            "data_parser/v0.0.44",
            {"gpu-st-g4dnxl-1": (4, 15564, 1, "10.0.0.10", "gpu-st-g4dnxl-1", "i-0000000000000a001", {"CLOUD", "MIXED"}),
             "od-st-c6il-1": (2, 3891, 0, "10.0.0.11", "od-st-c6il-1", "i-0000000000000a002", {"CLOUD", "MIXED"}),
             "spot-st-c6il-1": (2, 3891, 0, "10.0.0.12", "spot-st-c6il-1", "i-0000000000000a000", {"CLOUD", "IDLE"})},
            [("gpu-st-g4dnxl-1", 2, "user2", "b", 1, 0, 1, 1.0),
             ("od-st-c6il-1", 1, "user1", "a", 1, 0, 0, 0.5)],
            ["i-0000000000000a003"]),                                    # the head node
        "pcs-slurm-25.11.8": (
            "data_parser/v0.0.44",
            {"gpu-1": (2, 15564, 1, "10.0.0.10", "ip-10-0-0-10", "i-0000000000000a001", {"CLOUD", "MIXED"}),
             "login-1": (1, 3891, 0, "10.0.0.11", "ip-10-0-0-11", "i-0000000000000a002", {"CLOUD", "IDLE"}),
             "ondemand-1": (2, 7782, 0, "10.0.0.12", "ip-10-0-0-12", "i-0000000000000a003", {"CLOUD", "MIXED"}),
             "spot-1": (1, 3891, 0, "10.0.0.13", "ip-10-0-0-13", "i-0000000000000a000", {"CLOUD", "IDLE"})},
            [("gpu-1", 2, "user2", "b", 1, 0, 1, 1.0),
             ("ondemand-1", 1, "user1", "a", 1, 0, 0, 0.5)],
            []),
        "pcs-slurm-26.05.5": (
            "data_parser/v0.0.45",
            {"gpu-1": (2, 15564, 1, "10.0.0.10", "ip-10-0-0-10", "i-0000000000000a003", {"CLOUD", "MIXED"}),
             "login-1": (1, 3891, 0, "10.0.0.11", "ip-10-0-0-11", "i-0000000000000a002", {"CLOUD", "IDLE"}),
             "ondemand-1": (2, 7782, 0, "10.0.0.12", "ip-10-0-0-12", "i-0000000000000a001", {"CLOUD", "MIXED"}),
             "spot-1": (1, 3891, 0, "10.0.0.13", "ip-10-0-0-13", "i-0000000000000a000", {"CLOUD", "IDLE"})},
            [("gpu-1", 5, "user2", "b", 1, 0, 1, 1.0),
             ("ondemand-1", 4, "user1", "a", 1, 0, 0, 0.5)],
            []),
    }

    def check(self, prefix, data_parser, nodes, want_shares, unmapped, select_type):
        nodes_doc = stub_slurm.load(prefix + "-scontrol-show-nodes.json")
        jobs_doc = stub_slurm.load(prefix + "-squeue.json")
        self.assertEqual((cc._data_parser(nodes_doc), cc._data_parser(jobs_doc)), (data_parser, data_parser))
        self.assertEqual({j["job_resources"]["select_type"][0] for j in jobs_doc["jobs"]}, {select_type})
        s = parsed(prefix + "-scontrol-show-nodes.json", prefix + "-squeue.json")
        got_nodes = {n.name: (n.cpus, n.memory, n.gpus, n.address, n.hostname, n.instance_id, set(n.states))
                     for n in s.nodes.values()}
        self.assertEqual(got_nodes, nodes)
        self.assertEqual(s.jobs, 2)
        got_shares = sorted((e.node, e.job_id, e.username, e.account, e.cpus, e.memory, e.gpus,
                             cc.share_of(e, s.nodes[e.node])) for e in s.shares)
        self.assertEqual(got_shares, want_shares)
        self.assertFalse(any(e.memory_counts for e in s.shares))       # CR_CPU: memory isn't scheduled
        busy = {e[0] for e in want_shares}
        self.assertEqual((s.busy, s.holding), (busy, busy))
        roles = {name: ("login" if name.startswith("login") else "compute") for name in nodes}
        fleet = [live_instance(v[5], roles[name]) for name, v in nodes.items()]
        fleet += [live_instance(iid, "head") for iid in unmapped]
        mapping = cc.map_slurm_nodes(s.nodes, sorted(fleet, key=lambda i: i.instance_id), s.holding)
        self.assertEqual({name: (inst.instance_id, inst.role, how) for name, (inst, how) in mapping.items()},
                         {name: (v[5], roles[name], "instance_id") for name, v in nodes.items()})

    def test_parallelcluster_25_11(self):
        self.check("parallelcluster-3.16.3-slurm-25.11.8", *self.CASES["parallelcluster-3.16.3-slurm-25.11.8"],
                   select_type="CPU")

    def test_pcs_25_11(self):
        self.check("pcs-slurm-25.11.8", *self.CASES["pcs-slurm-25.11.8"], select_type="CPU")

    def test_pcs_26_05(self):
        self.check("pcs-slurm-26.05.5", *self.CASES["pcs-slurm-26.05.5"], select_type="CR_CPU")

    def test_pcs_26_05_unresolved_uids(self):
        # The same fleet before user1 (5001) and user2 (5002) existed on the login node.
        data_parser, nodes, want, unmapped = self.CASES["pcs-slurm-26.05.5"]
        want = [s[:2] + ("uid:%d" % (5001 if s[2] == "user1" else 5002),) + s[3:] for s in want]
        self.check("pcs-slurm-26.05.5-uid-unresolved", data_parser, nodes, want, unmapped, select_type="CR_CPU")

    def test_gres_forms(self):
        gres = {}
        for prefix in ("pcs-slurm-25.11.8", "pcs-slurm-26.05.5"):
            for n in stub_slurm.load(prefix + "-scontrol-show-nodes.json")["nodes"]:
                if n["name"] == "gpu-1":
                    gres[prefix] = n["gres"]
        self.assertEqual(gres, {"pcs-slurm-25.11.8": "gpu:T4:1", "pcs-slurm-26.05.5": "gpu:T4:1(S:0)"})


class SnapshotReadTest(unittest.TestCase):
    """design D4 and "Reference: the cost collector": the slurm stage reads
    snapshot.json, propagates the code of a failed command, and fails with
    SlurmSnapshotUnavailable when the file can't be used."""

    def setUp(self):
        self.h = fakes.Harness("pcs")
        self.h.use_slurm("nodes-v0.0.45.json", "jobs-v0.0.45.json")

    def tearDown(self):
        self.h.close()

    def snapshot_calls(self):
        return [c for c in self.h.report()["calls"] if c["call"] == "slurm snapshot"]

    def read(self, owner_uid=None):
        """read_slurm() on the snapshot as it is (no refresh): (stage, logs)."""
        deps = self.h.deps()
        if owner_uid is not None:
            deps.owner_uid = owner_uid
        run = cc.Run(cc.load_config(self.h.environ), deps)
        stage = run.health.stage("slurm")
        with self.assertLogs(cc.LOG, "DEBUG") as logs:
            cc.LOG.debug("start")
            cc.read_slurm(run, stage, instances("pcs"))
        self.assertEqual([c["call"] for c in run.calls], ["slurm snapshot"])
        self.assertEqual(run.calls[0]["code"], stage.code)
        return stage, logs.output

    def unavailable(self, cause, owner_uid=None):
        stage, logs = self.read(owner_uid)
        self.assertEqual(stage.code, "SlurmSnapshotUnavailable", cause)
        message = stage.describe()["message"]
        self.assertTrue(message.startswith(cc.SNAPSHOT_FILE + " "), message)
        self.assertIn(cause, message)
        self.assertIn("WARNING:cluster_cost:slurm failed: SlurmSnapshotUnavailable: " + message, logs)
        return message

    def failure(self, **snapshot):
        """A full run with this snapshot: no allocation series, the cost
        lines kept, collector_up 0. Returns the slurm stage's code."""
        self.h.write_snapshot(**snapshot)
        self.h.clock.advance(60)
        self.assertEqual(self.h.run(), 0)
        m = self.h.metrics()
        for family in ("cluster_cost_user_usd_per_hour", "cluster_cost_unallocated_usd_per_hour",
                       "cluster_cost_idle_nodes"):
            self.assertEqual(m.series(family), [], family)
        self.assertTrue(m.series("cluster_cost_usd_per_hour"))
        self.assertEqual(m.value("cluster_cost_collector_up"), 0)
        code = m.stage_errors()["slurm"]
        self.assertEqual([c["code"] for c in self.snapshot_calls()], [code])
        return code

    def test_reads_the_snapshot_and_runs_no_command(self):
        self.assertEqual(self.h.run(), 0)
        self.assertEqual(self.h.metrics().stages_ok()["slurm"], 1)
        self.assertEqual([c for c in self.h.runner.calls if c.argv[0] != "aws"], [])
        self.assertEqual(self.snapshot_calls(), [{"call": "slurm snapshot", "code": None, "age_seconds": 0.0}])
        slurm = self.h.report()["slurm"]
        self.assertEqual((slurm["bin_dir"], slurm["found_by"]), (self.h.slurm_bin, "SLURM_SNAPSHOT_BIN_DIR"))
        self.assertEqual((slurm["snapshot_taken_at"], slurm["snapshot_age_seconds"]), ("2026-11-25T12:00:00Z", 0.0))

    def test_each_command_code_propagates(self):
        for command, code, message in (
                ("squeue", "SlurmCommandFailed", "squeue exited with 1: squeue: error: Unable to contact slurm "
                                                 "controller"),
                ("squeue", "SlurmCommandFailed", "squeue reported an error: Unable to contact slurm controller "
                                                 "(connect failure)"),
                ("scontrol", "Timeout", "scontrol killed after 30 s"),
                ("squeue", "SlurmNotFound", "squeue couldn't be executed: [Errno 8] Exec format error"),
                ("scontrol", "SlurmJsonInvalid", "scontrol printed no JSON object")):
            self.assertEqual(self.failure(codes={command: (code, message)}), code, message)
            self.assertEqual(self.h.report()["stages"]["slurm"],
                             {"ok": False, "code": code, "why": "stage failed", "message": message})
            self.assertIn("WARNING slurm failed: %s: %s" % (code, message), self.h.log())

    def test_scontrol_is_checked_first(self):
        self.assertEqual(self.failure(codes={"scontrol": "Timeout", "squeue": "SlurmCommandFailed"}), "Timeout")

    def test_command_document_without_its_list(self):
        doc = fakes.snapshot_document(self.h.clock.wall() + 60, "nodes-v0.0.45.json", "jobs-v0.0.45.json")
        doc["jobs"] = {"jobs": {}}
        self.assertEqual(self.failure(raw=json.dumps(doc)), "SlurmJsonInvalid")
        self.assertIn("has no jobs list for squeue", self.h.log())

    def test_missing(self):
        os.unlink(self.h.snapshot_path())
        self.unavailable("is missing")

    def test_symlink(self):
        path = self.h.snapshot_path()
        os.rename(path, path + ".real")
        os.symlink(path + ".real", path)
        self.unavailable("is not a regular file: a symlink")

    def test_not_a_regular_file(self):
        path = self.h.snapshot_path()
        os.unlink(path)
        os.mkdir(path)
        self.unavailable("is not a regular file")

    def test_foreign_owner(self):
        self.unavailable("is owned by uid %d, not %d" % (os.getuid(), os.getuid() + 1), owner_uid=os.getuid() + 1)

    def test_invalid_json(self):
        for raw in ("{", "[]", "\xff"):
            self.h.write_snapshot(raw=raw)
            self.unavailable("is not a JSON object")

    def test_schema(self):
        for schema in (2, True, "1", None):
            self.h.write_snapshot(schema=schema)
            self.unavailable("has schema %s, not 1" % json.dumps(schema))

    def test_taken_at(self):
        for taken_at in ("x", True, float("nan")):
            self.h.write_snapshot(taken_at=taken_at)
            self.unavailable("has no numeric taken_at")

    def test_unknown_command_code(self):
        self.h.write_snapshot(codes={"squeue": ("NoSuchCode", "x")})
        self.unavailable("has the unknown squeue code NoSuchCode")

    def test_age(self):
        now = self.h.clock.wall()
        self.h.write_snapshot(taken_at=now - 151)
        self.unavailable("is 151.0 s old, more than 150 s")
        self.h.write_snapshot(taken_at=now + 61)
        self.unavailable("is dated 61.0 s in the future, more than 60 s")
        for taken_at, age in ((now - 150, 150.0), (now + 60, -60.0)):              # the boundaries are accepted
            self.h.write_snapshot(taken_at=taken_at)
            stage, _ = self.read()
            self.assertTrue(stage.ok, (age, stage.describe()))

    def test_stale_snapshot_in_a_full_run(self):
        self.assertEqual(self.failure(taken_at=self.h.clock.wall() + 60 - 151.25), "SlurmSnapshotUnavailable")
        self.assertEqual(self.snapshot_calls()[0]["age_seconds"], 151.2)
        slurm = self.h.report()["slurm"]
        self.assertEqual((slurm["bin_dir"], slurm["nodes"], slurm["mapping"]), (None, 0, []))
        self.assertEqual((slurm["snapshot_taken_at"], slurm["snapshot_age_seconds"]),
                         ("2026-11-25T11:58:28Z", 151.2))
        self.assertIn("failed stages: slurm=SlurmSnapshotUnavailable", self.h.log())

    def test_absurd_taken_at_is_reported_as_null(self):
        self.assertEqual(self.failure(taken_at=1e300), "SlurmSnapshotUnavailable")
        self.assertIsNone(self.h.report()["slurm"]["snapshot_taken_at"])

    def test_warnings_at_debug_only(self):
        self.h.use_slurm("nodes-edge.json", "jobs-edge.json")
        self.h.run()
        self.assertNotIn("has no job_resources", self.h.log())
        self.h.environ["CLUSTER_COST_DEBUG"] = "1"
        self.h.clock.advance(60)
        self.h.run()
        self.assertIn("DEBUG squeue warning: Job 407 has no job_resources", self.h.log())
        self.assertIn("DEBUG scontrol warning: Job 407 has no job_resources", self.h.log())

    def test_data_parser_in_the_report(self):
        self.h.run()
        slurm = self.h.report()["slurm"]
        self.assertEqual(slurm["data_parser"], {"scontrol": "data_parser/v0.0.45", "squeue": "data_parser/v0.0.45"})
        self.assertEqual((slurm["nodes"], slurm["jobs"]), (7, 6))


class ReadSlurmTest(unittest.TestCase):
    def test_mapping_check_failure_keeps_the_data(self):
        scratch = fakes.Scratch()
        try:
            run = make_run("parallelcluster", root=scratch.root)
            fakes.write_snapshot_file(scratch.root, fakes.snapshot_document(run.now, "nodes-v0.0.44.json",
                                                                            "jobs-v0.0.44.json"))
            fleet = [i for i in instances("parallelcluster") if i.instance_id != "i-0a00000000000a003"]
            stage = run.health.stage("slurm")
            with self.assertLogs(cc.LOG, "WARNING") as logs:
                slurm = cc.read_slurm(run, stage, fleet)
        finally:
            scratch.cleanup()
        self.assertEqual(logs.output, ["WARNING:cluster_cost:slurm failed: NodeMappingIncomplete: busy Slurm nodes "
                                       "map to no running cluster instance: spot-dy-spot-cr-1"])
        self.assertEqual(stage.code, "NodeMappingIncomplete")
        self.assertEqual(slurm.busy_unmapped, ["spot-dy-spot-cr-1"])
        self.assertEqual(set(slurm.mapping), {"od-st-od-cr-1", "gpu-dy-gpu-cr-1"})
        self.assertEqual(json.loads(json.dumps(slurm.data_parser))["squeue"], "data_parser/v0.0.44")
        self.assertEqual(run.calls, [{"call": "slurm snapshot", "code": None, "age_seconds": 0.0}])
        self.assertEqual(run.deps.runner.calls, [])


if __name__ == "__main__":
    unittest.main()
