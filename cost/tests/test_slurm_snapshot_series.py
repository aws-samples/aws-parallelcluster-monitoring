"""The Slurm snapshot, part 2: the series of slurm_snapshot.prom (design D5,
D6, D7 and "Reference: slurm_snapshot.prom") and slurm_jobs.prom, the
job-to-node mapping that v3.3's job-to-node collector wrote."""
import copy
import json
import random
import time
import unittest

import slurm_snapshot as ss

from . import fakes, stub_slurm

MIB, GIB = 1024 ** 2, 1024 ** 3


def families(nodes=None, jobs=None, sdiag=None, source="native"):
    """The parsed slurm_snapshot.prom for documents of scontrol, squeue and
    sdiag (fixture names, documents, or lists of records)."""
    outcomes = []
    for name, key, doc in (("scontrol", "nodes", nodes), ("squeue", "jobs", jobs), ("sdiag", "statistics", sdiag)):
        if doc is None:
            continue
        if isinstance(doc, str):
            doc = stub_slurm.load(doc)
        elif isinstance(doc, list):
            doc = {key: doc}
        outcomes.append(ss.Outcome(name, data=doc))
    return fakes.Exposition(ss.render_exposition(ss.build_families(source, outcomes)))


def by_state(m, family, **match):
    return {labels["state"]: v for labels, v in m.series(family)
            if all(labels.get(k) == want for k, want in match.items())}


def node(name, state, partitions=("cpu",), cpus=2, alloc=0, load=0, address=None):
    return {"name": name, "state": list(state), "partitions": list(partitions), "cpus": cpus, "alloc_cpus": alloc,
            "cpu_load": load, "address": address or name}


def job(job_id, state, user="user1", account="proj-a", reason="None", array="", alloc_tres=None, req_tres=None,
        nodes=None, name="job"):
    """A job record of squeue --json, from a running job of jobs-v0.0.44.json."""
    rec = copy.deepcopy(stub_slurm.load("jobs-v0.0.44.json")["jobs"][1])
    rec.update(job_id=job_id, job_state=list(state), user_name=user, account=account, state_reason=reason,
               array_task_string=array, name=name)
    if alloc_tres is not None:
        rec["tres_alloc_str"] = alloc_tres
    if req_tres is not None:
        rec["tres_req_str"] = req_tres
    if "PENDING" in state:
        rec.update(nodes="", job_resources={})
    if nodes is not None:
        rec.update(nodes=nodes, job_resources={})
    return rec


# Flag sets of scontrol show nodes --json and the state that Slurm 25.11.8's
# node_state_string_compact() gives for them, compiled from
# src/common/slurm_protocol_defs.c (tag slurm-25-11-8-1) and run on these sets.
# The port also matched the C function on every combination of the flags
# that it reads, with each base state.
COMPACT_STATES = [
    (["IDLE", "CLOUD"], "idle"),
    (["IDLE", "CLOUD", "POWERED_DOWN"], "idle~"),
    (["IDLE", "CLOUD", "POWERING_UP"], "idle#"),
    (["IDLE", "CLOUD", "POWERING_DOWN"], "idle%"),
    (["IDLE", "NOT_RESPONDING"], "idle*"),
    (["IDLE", "POWER_DOWN"], "idle!"),
    (["IDLE", "RESERVED"], "resv"),
    (["IDLE", "PLANNED"], "plnd"),
    (["MIXED", "CLOUD"], "mix"),
    (["MIXED", "PLANNED"], "mix-"),
    (["MIXED", "REBOOT_ISSUED"], "mix^"),
    (["ALLOCATED", "CLOUD"], "alloc"),
    (["ALLOCATED", "COMPLETING"], "alloc+"),
    (["ALLOCATED", "CLOUD", "POWERING_UP"], "alloc#"),
    (["ALLOCATED", "MAINTENANCE"], "alloc$"),
    (["ALLOCATED", "DRAIN", "CLOUD"], "drng"),
    (["MIXED", "DRAIN"], "drng"),
    (["IDLE", "COMPLETING", "DRAIN"], "drng"),
    (["IDLE", "DRAIN"], "drain"),
    (["DOWN", "DRAIN", "CLOUD"], "drain"),
    (["IDLE", "DRAIN", "CLOUD", "POWERED_DOWN"], "drain~"),
    (["DOWN", "DRAIN", "NOT_RESPONDING"], "drain*"),
    (["DOWN", "CLOUD"], "down"),
    (["DOWN", "CLOUD", "POWERED_DOWN"], "down~"),
    (["DOWN", "CLOUD", "NOT_RESPONDING"], "down*"),
    (["IDLE", "COMPLETING"], "comp"),
    (["IDLE", "MAINTENANCE"], "maint"),
    (["IDLE", "REBOOT_REQUESTED"], "boot"),
    (["IDLE", "FAIL"], "fail"),
    (["MIXED", "FAIL", "NOT_RESPONDING"], "failg*"),
    (["IDLE", "INVALID_REG", "DRAIN"], "inval"),
    (["FUTURE", "CLOUD"], "futr"),
    (["UNKNOWN", "NOT_RESPONDING"], "unk*"),
    (["ERROR", "RESUME"], "resm"),
]
# squeue's %T: job_state_string() of the same file, on these sets.
JOB_STATES = [
    (["RUNNING"], "RUNNING"),
    (["RUNNING", "CONFIGURING"], "CONFIGURING"),
    (["RUNNING", "COMPLETING"], "COMPLETING"),
    (["COMPLETED", "COMPLETING"], "COMPLETING"),
    (["PENDING"], "PENDING"),
    (["PENDING", "REQUEUE_HOLD"], "REQUEUE_HOLD"),
    (["SUSPENDED"], "SUSPENDED"),
    (["RUNNING", "STAGE_OUT", "CONFIGURING"], "STAGE_OUT"),
    (["RUNNING", "POWER_UP_NODE"], "RUNNING"),
    (["CANCELLED", "SIGNALING"], "SIGNALING"),
    (["OUT_OF_MEMORY"], "OUT_OF_MEMORY"),
    (["RUNNING", "RESIZING", "REQUEUED"], "RESIZING"),
]


class StateStringTest(unittest.TestCase):
    def test_compact_states(self):
        self.assertGreaterEqual(len(COMPACT_STATES), 20)
        for flags, want in COMPACT_STATES:
            self.assertEqual(ss.node_state_compact(frozenset(flags)), want, flags)
        self.assertEqual(ss.node_state_compact(ss.state_flags("IDLE")), "idle")      # a string state
        self.assertEqual(ss.node_state_compact(frozenset()), "unk")                   # no base state: UNKNOWN

    def test_job_states(self):
        for flags, want in JOB_STATES:
            self.assertEqual(ss.job_state_name(frozenset(flags)), want, flags)
        self.assertEqual(ss.job_state_name(frozenset(["bogus"])), "?")


class NodeStateScenarioTest(unittest.TestCase):
    """design D6: each node's sinfo state and CPUS(A/I/O/T), for each
    sub-item of the v3.2 known issue "Native metrics: the node states stay
    approximate in some cases"."""

    def check(self, nodes, want_states, want_cpus, partition="cpu"):
        m = families(nodes=nodes)
        states = by_state(m, "slurm_snapshot_partition_nodes", partition=partition)
        self.assertEqual({s: v for s, v in states.items() if v}, want_states)
        self.assertEqual(by_state(m, "slurm_snapshot_partition_cpus", partition=partition), want_cpus)
        return m

    def test_pc_native_scenario(self):
        """validation-plan.md, run pc-native, partition cpu."""
        m = self.check([
            node("cpu-st-c6il-1", ["MIXED", "CLOUD"], cpus=2, alloc=1),
            node("cpu-dy-c6il-1", ["ALLOCATED", "DRAIN", "CLOUD"], cpus=2, alloc=2),
            node("cpu-dy-c6il-2", ["DOWN", "DRAIN", "CLOUD"], cpus=2),
            node("cpu-dy-c6ixl-1", ["IDLE", "CLOUD"], cpus=4),
            node("cpu-dy-c6ixl-2", ["IDLE", "DRAIN", "CLOUD", "POWERED_DOWN"], cpus=4),
            node("cpu-dy-c6ixl-3", ["IDLE", "CLOUD", "POWERED_DOWN"], cpus=4),
        ], {"mix": 1, "drng": 1, "drain": 1, "idle": 1, "drain~": 1, "idle~": 1},
            {"allocated": 3, "idle": 9, "other": 6, "total": 18})
        self.assertEqual(by_state(m, "slurm_snapshot_partition_node_cpus", partition="cpu"),
                         {"idle": 4, "idle~": 4, "alloc": 0, "mix": 2, "drng": 2, "down": 0, "drain": 2,
                          "drain~": 4})
        self.assertEqual(by_state(m, "slurm_snapshot_nodes"),
                         {"idle": 1, "idle~": 1, "alloc": 0, "mix": 1, "drng": 1, "down": 0, "drain": 1,
                          "drain~": 1})

    def test_a_drained_node_that_is_down_next_to_idle_nodes(self):
        self.check([node("a1", ["DOWN", "DRAIN"]), node("a2", ["DOWN", "DRAIN", "NOT_RESPONDING"]),
                    node("a3", ["IDLE"]), node("a4", ["IDLE"])],
                   {"drain": 1, "drain*": 1, "idle": 2}, {"allocated": 0, "idle": 4, "other": 4, "total": 8})

    def test_powered_down_nodes_that_are_down_or_drained(self):
        m = self.check([node("b1", ["DOWN", "CLOUD", "POWERED_DOWN"]),
                        node("b2", ["IDLE", "DRAIN", "CLOUD", "POWERED_DOWN"]), node("b3", ["IDLE", "CLOUD"])],
                       {"down~": 1, "drain~": 1, "idle": 1}, {"allocated": 0, "idle": 2, "other": 4, "total": 6})
        self.assertEqual(by_state(m, "slurm_snapshot_partition_nodes", partition="cpu")["idle~"], 0)

    def test_draining_nodes_in_their_own_state(self):
        self.check([node("c1", ["ALLOCATED", "DRAIN"], alloc=2), node("c2", ["MIXED", "DRAIN"], alloc=1),
                    node("c3", ["MIXED"], alloc=1), node("c4", ["ALLOCATED"], alloc=2)],
                   {"drng": 2, "mix": 1, "alloc": 1}, {"allocated": 6, "idle": 1, "other": 1, "total": 8})

    def test_cpus_of_powered_down_nodes_with_mixed_instance_types(self):
        m = self.check([node("d1", ["IDLE", "CLOUD", "POWERED_DOWN"], cpus=2),
                        node("d2", ["IDLE", "CLOUD", "POWERED_DOWN"], cpus=4),
                        node("d3", ["MIXED", "CLOUD"], cpus=8, alloc=4)],
                       {"idle~": 2, "mix": 1}, {"allocated": 4, "idle": 10, "other": 0, "total": 14})
        self.assertEqual(m.value("slurm_snapshot_partition_node_cpus", partition="cpu", state="idle~"), 6)

    def test_free_cpus_of_drained_draining_and_down_nodes_are_other(self):
        self.check([node("e1", ["IDLE", "DRAIN"], cpus=4), node("e2", ["MIXED", "DRAIN"], cpus=4, alloc=1),
                    node("e3", ["DOWN"], cpus=2), node("e4", ["IDLE"], cpus=2)],
                   {"drain": 1, "drng": 1, "down": 1, "idle": 1}, {"allocated": 1, "idle": 2, "other": 9, "total": 12})


class PartitionTest(unittest.TestCase):
    def test_seven_states_always_present(self):
        m = families(nodes=[node("n1", ["MIXED"], alloc=1, load=150)])
        for family in ("slurm_snapshot_nodes", "slurm_snapshot_node_cpus", "slurm_snapshot_partition_nodes",
                       "slurm_snapshot_partition_node_cpus"):
            self.assertEqual(sorted(by_state(m, family)), sorted(ss.ALWAYS_NODE_STATES), family)
        for family in ("slurm_snapshot_cpus", "slurm_snapshot_partition_cpus"):
            self.assertEqual(sorted(by_state(m, family)), sorted(ss.CPU_STATES), family)
        self.assertEqual(m.value("slurm_snapshot_partition_cpu_load", partition="cpu"), 1.5)
        # Without a node, the cluster's families are present with 0, and no partition has a series.
        empty = families(nodes=[])
        for family in ("slurm_snapshot_nodes", "slurm_snapshot_node_cpus"):
            self.assertEqual(by_state(empty, family), {s: 0 for s in ss.ALWAYS_NODE_STATES}, family)
        self.assertEqual(by_state(empty, "slurm_snapshot_cpus"), {s: 0 for s in ss.CPU_STATES})
        self.assertEqual(empty.families, ["slurm_snapshot_command_ok", "slurm_snapshot_command_duration_seconds",
                                          "slurm_snapshot_nodes", "slurm_snapshot_cpus", "slurm_snapshot_node_cpus"])

    def test_two_partitions_login_node_and_future_node(self):
        m = families(nodes=[
            node("n1", ["MIXED", "CLOUD"], partitions=["cpu", "all"], cpus=4, alloc=1, load=120),
            node("n2", ["IDLE", "CLOUD"], partitions=["all"], cpus=2, load=10),
            node("login-1", ["IDLE", "CLOUD"], partitions=[], cpus=1, load=36),     # a PCS login node
            node("f1", ["FUTURE", "CLOUD"], partitions=["cpu"], cpus=8),
            node("n1", ["DOWN"], partitions=["cpu"], cpus=99),                       # a repeated name: the first counts
        ])
        nodes = by_state(m, "slurm_snapshot_nodes")
        self.assertEqual((nodes["mix"], nodes["idle"], sum(nodes.values())), (1, 1, 2))       # n1 once
        self.assertEqual({p: by_state(m, "slurm_snapshot_partition_nodes", partition=p)["mix"] for p in ("cpu", "all")},
                         {"cpu": 1, "all": 1})
        self.assertEqual(by_state(m, "slurm_snapshot_partition_cpus", partition="all"),
                         {"allocated": 1, "idle": 5, "other": 0, "total": 6})
        self.assertEqual(by_state(m, "slurm_snapshot_partition_cpus", partition="cpu"),
                         {"allocated": 1, "idle": 3, "other": 0, "total": 4})
        # The cluster's CPUs count n1 once, where the two partitions add up to 10 CPUs,
        # and leave out the login node and the FUTURE node.
        self.assertEqual(by_state(m, "slurm_snapshot_cpus"), {"allocated": 1, "idle": 5, "other": 0, "total": 6})
        self.assertEqual(sum(by_state(m, "slurm_snapshot_partition_cpus", partition=p)["total"]
                             for p in ("cpu", "all")), 10)
        node_cpus = by_state(m, "slurm_snapshot_node_cpus")
        self.assertEqual((node_cpus["mix"], node_cpus["idle"], sum(node_cpus.values())), (4, 2, 6))
        self.assertEqual(m.value("slurm_snapshot_partition_cpu_load", partition="all"), 1.3)
        self.assertEqual({labels["partition"] for labels, _ in m.series("slurm_snapshot_partition_nodes")},
                         {"cpu", "all"})

    def test_cluster_cpus_of_drained_down_and_powered_down_nodes(self):
        # The free CPUs of drained, draining and down nodes are other, and those of a
        # powered-down node are idle, as in each partition. Each node counts once.
        m = families(nodes=[
            node("g1", ["IDLE", "DRAIN"], partitions=["cpu", "all"], cpus=4),
            node("g2", ["DOWN"], partitions=["cpu", "all"], cpus=8),
            node("g3", ["IDLE", "CLOUD", "POWERED_DOWN"], partitions=["cpu", "all"], cpus=16),
            node("g4", ["MIXED", "DRAIN"], partitions=["all"], cpus=4, alloc=1),
            node("g5", ["MIXED"], partitions=["all"], cpus=2, alloc=1),
        ])
        self.assertEqual(by_state(m, "slurm_snapshot_cpus"), {"allocated": 2, "idle": 17, "other": 15, "total": 34})
        self.assertEqual({s: v for s, v in by_state(m, "slurm_snapshot_node_cpus").items() if v},
                         {"drain": 4, "down": 8, "idle~": 16, "drng": 4, "mix": 2})
        self.assertEqual(by_state(m, "slurm_snapshot_partition_cpus", partition="cpu"),
                         {"allocated": 0, "idle": 16, "other": 12, "total": 28})

    def test_cpu_load_forms(self):
        wrapped = {"set": True, "infinite": False, "number": 250}
        for load, want in ((wrapped, 2.5), (dict(wrapped, set=False), 0.0), (None, 0.0), (True, 0.0), (7, 0.07)):
            m = families(nodes=[node("n1", ["IDLE"], load=load)])
            self.assertEqual(m.value("slurm_snapshot_partition_cpu_load", partition="cpu"), want, load)

    def test_edge_records(self):
        m = families(nodes="nodes-edge.json")                 # no partitions, invalid records: nothing counts
        self.assertEqual(by_state(m, "slurm_snapshot_nodes"), {s: 0 for s in ss.ALWAYS_NODE_STATES})


class LiveFixtureTest(unittest.TestCase):
    """The scontrol and squeue output captured on ParallelCluster 3.16.3
    (Slurm 25.11.8) and AWS PCS (Slurm 25.11.8 and 26.05.5): jobs A (user1,
    account a) and B (user2, account b) each held one CPU, with --mem=1G,
    under CR_CPU, so the allocated TRES have no mem."""

    CASES = {
        "parallelcluster-3.16.3-slurm-25.11.8": {
            "gpu": ({"mix": 1}, {"allocated": 1, "idle": 3, "other": 0, "total": 4}, 0.47),
            "od": ({"mix": 1}, {"allocated": 1, "idle": 1, "other": 0, "total": 2}, 0.5),
            "spot": ({"idle": 1}, {"allocated": 0, "idle": 2, "other": 0, "total": 2}, 0.46)},
        "pcs-slurm-25.11.8": {
            "gpu": ({"mix": 1}, {"allocated": 1, "idle": 1, "other": 0, "total": 2}, 0.5),
            "cpu": ({"mix": 1, "idle": 1}, {"allocated": 1, "idle": 2, "other": 0, "total": 3}, 0.15)},
        "pcs-slurm-26.05.5": {
            "gpu": ({"mix": 1}, {"allocated": 1, "idle": 1, "other": 0, "total": 2}, 0.04),
            "cpu": ({"mix": 1, "idle": 1}, {"allocated": 1, "idle": 2, "other": 0, "total": 3}, 0.03)},
        # The same fleet before user1 (5001) and user2 (5002) existed on the login node.
        "pcs-slurm-26.05.5-uid-unresolved": {
            "gpu": ({"mix": 1}, {"allocated": 1, "idle": 1, "other": 0, "total": 2}, 0.07),
            "cpu": ({"mix": 1, "idle": 1}, {"allocated": 1, "idle": 2, "other": 0, "total": 3}, 0.05)},
    }

    def check(self, prefix, users):
        m = families(nodes=prefix + "-scontrol-show-nodes.json", jobs=prefix + "-squeue.json")
        want = self.CASES[prefix]
        for partition, (states, cpus, load) in want.items():
            self.assertEqual({s: v for s, v in by_state(m, "slurm_snapshot_partition_nodes",
                                                         partition=partition).items() if v}, states, partition)
            self.assertEqual(by_state(m, "slurm_snapshot_partition_cpus", partition=partition), cpus, partition)
            self.assertAlmostEqual(m.value("slurm_snapshot_partition_cpu_load", partition=partition), load,
                                   places=9)
        cluster = {}
        for states, _, _ in want.values():
            for s, v in states.items():
                cluster[s] = cluster.get(s, 0) + v
        self.assertEqual({s: v for s, v in by_state(m, "slurm_snapshot_nodes").items() if v}, cluster)
        # The cluster's CPUs: each node of the fixture that is in a partition, once. None is drained or down.
        nodes = {n["name"]: n for n in stub_slurm.load(prefix + "-scontrol-show-nodes.json")["nodes"]
                 if n["partitions"]}
        total = sum(n["cpus"] for n in nodes.values())
        allocated = sum(n["alloc_cpus"] for n in nodes.values())
        self.assertEqual(by_state(m, "slurm_snapshot_cpus"),
                         {"allocated": allocated, "idle": total - allocated, "other": 0, "total": total})
        self.assertEqual(sum(by_state(m, "slurm_snapshot_node_cpus").values()), total)
        self.assertEqual({labels["partition"] for labels, _ in m.series("slurm_snapshot_partition_cpu_load")},
                         set(want))                                       # the login node is left out
        self.assertEqual(m.series("slurm_snapshot_user_memory_bytes"),
                         [({"username": u}, float(GIB)) for u in users])  # ReqTRES mem=1G
        self.assertEqual(m.series("slurm_snapshot_account_memory_bytes"),
                         [({"account": "a"}, float(GIB)), ({"account": "b"}, float(GIB))])
        self.assertNotIn("slurm_snapshot_pending_jobs", m.families)

    def test_parallelcluster_25_11(self):
        self.check("parallelcluster-3.16.3-slurm-25.11.8", ["user1", "user2"])

    def test_pcs_25_11(self):
        self.check("pcs-slurm-25.11.8", ["user1", "user2"])

    def test_pcs_26_05(self):
        self.check("pcs-slurm-26.05.5", ["user1", "user2"])

    def test_pcs_26_05_unresolved_uids(self):
        self.check("pcs-slurm-26.05.5-uid-unresolved", ["5001", "5002"])        # squeue's %u prints the UID


class PendingJobsTest(unittest.TestCase):
    def test_array_task_counts(self):
        for text, want in (("1-5%2", 5), ("1,3,5-7", 5), ("1-15:2", 8), ("", 1), (None, 1), ("7", 1),
                           ("0-99%10", 100), ("1-5,10-20:5%3", 8), ("2-4,x", 1), ("5-1", 1), ("1-9:0", 1)):
            self.assertEqual(ss.array_task_count(text), want, text)

    def test_pending_reasons(self):
        m = families(jobs=[
            job(1, ["PENDING"], reason="Resources"), job(2, ["PENDING"], reason="Dependency"),
            job(3, ["PENDING"], reason="BeginTime"), job(4, ["PENDING"], reason="JobHeldUser"),
            job(5, ["PENDING"], reason="JobArrayTaskLimit", array="2-4%1"),
            job(6, ["PENDING"], reason="Priority", array="1,3,5-7"),
            job(7, ["PENDING", "REQUEUE_HOLD"], reason="JobHeldAdmin"),
            job(8, ["PENDING"], reason=""),
            job(9, ["RUNNING"], reason="None"), job(10, ["SUSPENDED"], reason="None")])
        self.assertEqual({labels["reason"]: v for labels, v in m.series("slurm_snapshot_pending_jobs")},
                         {"Resources": 1, "Dependency": 1, "BeginTime": 1, "JobHeldUser": 1, "JobArrayTaskLimit": 3,
                          "Priority": 5, "JobHeldAdmin": 1, "None": 1})
        self.assertNotIn("slurm_snapshot_pending_jobs", families(jobs="jobs-v0.0.44.json").families)


class MemoryTest(unittest.TestCase):
    def test_units(self):
        for text, want in (("cpu=1,mem=500M,node=1", 500 * MIB), ("mem=1G", GIB), ("mem=2048", 2048 * MIB),
                           ("mem=64K", 64 * 1024), ("mem=2T", 2 * 1024 ** 4), ("mem=1P", 1024 ** 5),
                           ("mem=1.5G", 3 * GIB // 2), ("cpu=1,node=1", None), ("mem=lots", None), (None, None),
                           ("vmem=1G", None)):
            self.assertEqual(ss.tres_memory(text), want, text)

    def test_running_jobs_per_user_and_account(self):
        m = families(jobs=[
            job(1, ["RUNNING"], "u1", "a", alloc_tres="cpu=1,mem=500M,node=1"),
            job(2, ["RUNNING"], "u1", "a", alloc_tres="cpu=1,node=1", req_tres="cpu=1,mem=1G,node=1"),  # CR_CPU
            job(3, ["RUNNING"], "u2", "b", alloc_tres="cpu=1,mem=256M,node=1"),
            job(4, ["RUNNING", "CONFIGURING"], "u2", "b", alloc_tres="mem=4G"),
            job(5, ["RUNNING", "COMPLETING"], "u2", "b", alloc_tres="mem=4G"),
            job(6, ["SUSPENDED"], "u2", "b", alloc_tres="mem=4G"),
            job(7, ["PENDING"], "u2", "b", alloc_tres="mem=4G"),
            job(8, ["RUNNING"], "", "", alloc_tres="mem=2048"),                       # user_id 1002, no account
            job(9, ["RUNNING"], "u3", "b", alloc_tres="cpu=1", req_tres="cpu=1")])    # no mem anywhere
        self.assertEqual({labels["username"]: v for labels, v in m.series("slurm_snapshot_user_memory_bytes")},
                         {"u1": 500 * MIB + GIB, "u2": 256 * MIB, "1002": 2 * GIB, "u3": 0})
        self.assertEqual(m.series("slurm_snapshot_account_memory_bytes"),
                         [({}, 2.0 * GIB), ({"account": "a"}, float(500 * MIB + GIB)),
                          ({"account": "b"}, float(256 * MIB))])
        self.assertIn("slurm_snapshot_account_memory_bytes 2147483648\n", ss.render_exposition(
            ss.build_families("native", [ss.Outcome("squeue", data={"jobs": [job(8, ["RUNNING"], "", "",
                                                                                 alloc_tres="mem=2G")]})])))

    def test_caps(self):
        jobs = [job(i, ["RUNNING"], "user%03d" % i, "acct%03d" % i, alloc_tres="mem=%dM" % (i + 1))
                for i in range(600)]
        m = families(jobs=jobs)
        users = {labels["username"]: v for labels, v in m.series("slurm_snapshot_user_memory_bytes")}
        accounts = {labels["account"]: v for labels, v in m.series("slurm_snapshot_account_memory_bytes")}
        for values, prefix in ((users, "user"), (accounts, "acct")):
            self.assertEqual(len(values), 500)
            self.assertEqual(values["(other)"], sum(range(1, 102)) * MIB)      # the 101 smallest
            self.assertEqual(min(v for k, v in values.items() if k != "(other)"), 102 * MIB)
            self.assertEqual(values["%s599" % prefix], 600 * MIB)
        self.assertEqual(sum(users.values()), sum(range(1, 601)) * MIB)


class RpcTest(unittest.TestCase):
    def test_wrapped_and_plain_averages(self):
        wrapped = families(sdiag="sdiag-v0.0.44.json")
        plain = families(sdiag="sdiag-v0.0.45.json")
        self.assertEqual(wrapped.samples, plain.samples)
        for family, value in (("slurm_snapshot_rpc_type_count", 312),
                              ("slurm_snapshot_rpc_type_avg_time_microseconds", 99),
                              ("slurm_snapshot_rpc_type_total_time_microseconds", 30946)):
            self.assertEqual(wrapped.value(family, type="REQUEST_PARTITION_INFO"), value)
            self.assertEqual(len(wrapped.series(family)), 14)
        self.assertEqual({labels["user"]: v for labels, v in wrapped.series("slurm_snapshot_rpc_user_count")},
                         {"root": 573, "pcluster-admin": 122, "ec2-user": 8})
        self.assertEqual({labels["user"]: v for labels, v in
                          wrapped.series("slurm_snapshot_rpc_user_total_time_microseconds")},
                         {"root": 62652, "pcluster-admin": 7881, "ec2-user": 5931})

    def test_zeros_are_left_out(self):
        doc = stub_slurm.load("sdiag-v0.0.44.json")
        types, users = doc["statistics"]["rpcs_by_message_type"], doc["statistics"]["rpcs_by_user"]
        types[0].update(count=0, total_time=0, average_time={"set": True, "infinite": False, "number": 0})
        types[1]["average_time"] = {"set": False, "infinite": False, "number": 0}
        users[0].update(count=0, total_time=0)
        users[1].update(user="")                                  # the name is empty: the UID
        m = families(sdiag=doc)
        self.assertFalse(any(labels["type"] == "REQUEST_PARTITION_INFO" for name in ss.FAMILY_NAMES
                             for labels, _ in m.series(name) if "type" in labels))
        self.assertIsNone(m.value("slurm_snapshot_rpc_type_avg_time_microseconds", type="REQUEST_NODE_INFO"))
        self.assertEqual(m.value("slurm_snapshot_rpc_type_count", type="REQUEST_NODE_INFO"), 203)
        self.assertEqual({labels["user"]: v for labels, v in m.series("slurm_snapshot_rpc_user_count")},
                         {"400": 122, "ec2-user": 8})

    def test_user_cap(self):
        doc = stub_slurm.load("sdiag-v0.0.45.json")
        doc["statistics"]["rpcs_by_user"] = [{"user": "u%03d" % i, "user_id": 2000 + i, "count": i + 1,
                                              "total_time": 10 * (i + 1), "average_time": 10} for i in range(150)]
        m = families(sdiag=doc)
        counts = {labels["user"]: v for labels, v in m.series("slurm_snapshot_rpc_user_count")}
        times = {labels["user"]: v for labels, v in m.series("slurm_snapshot_rpc_user_total_time_microseconds")}
        self.assertEqual(len(counts), 100)
        self.assertEqual(set(counts), set(times))
        self.assertEqual(counts["(other)"], sum(range(1, 52)))                 # the 51 with the fewest RPCs
        self.assertEqual(times["(other)"], 10 * sum(range(1, 52)))
        self.assertEqual(min(v for k, v in counts.items() if k != "(other)"), 52)


class PathTest(unittest.TestCase):
    def test_exporter_path_writes_only_the_health_families(self):
        m = families(nodes="nodes-v0.0.45.json", jobs="jobs-edge.json", sdiag="sdiag-v0.0.44.json",
                     source="exporter")
        self.assertEqual(m.families, list(ss.HEALTH_FAMILIES))
        self.assertEqual({labels["command"] for labels, _ in m.series("slurm_snapshot_command_ok")},
                         {"scontrol", "squeue", "sdiag"})

    def test_labels_are_truncated_and_escaped(self):
        name = 'p"a\\r\nt' + "x" * 200
        m = families(nodes=[node("n1", ["IDLE"], partitions=[name])],
                     jobs=[job(1, ["RUNNING"], "u" * 130, alloc_tres="mem=1M")])
        self.assertEqual({labels["partition"] for labels, _ in m.series("slurm_snapshot_partition_cpus")},
                         {name[:128]})
        self.assertEqual(m.series("slurm_snapshot_user_memory_bytes"), [({"username": "u" * 128}, float(MIB))])
        text = ss.render_exposition(ss.build_families("native", [ss.Outcome("scontrol", data={
            "nodes": [node("n1", ["IDLE"], partitions=[name])]})]))
        self.assertIn('partition="p\\"a\\\\r\\nt', text)


V33_JOBS_V0_0_44 = (
    '# HELP slurm_job_node Maps Slurm jobs to the nodes they run on\n'
    '# TYPE slurm_job_node gauge\n'
    'slurm_job_node{jobid="101",nodename="od-st-od-cr-1",node_addr="10.0.1.11",user="user1",'
    'jobname="user_name=user2 account=proj-z",state="RUNNING"} 1\n'
    'slurm_job_node{jobid="102",nodename="spot-dy-spot-cr-1",node_addr="10.0.1.12",user="user2",'
    'jobname="job",state="RUNNING"} 1\n'
    'slurm_job_node{jobid="103",nodename="gpu-dy-gpu-cr-1",node_addr="10.0.1.13",user="user1",'
    'jobname="job",state="RUNNING"} 1\n'
    'slurm_job_node{jobid="105",nodename="gpu-dy-gpu-cr-2",node_addr="gpu-dy-gpu-cr-2",user="user2",'
    'jobname="job",state="CONFIGURING"} 1\n')


class JobNodesTest(unittest.TestCase):
    """slurm_jobs.prom: v3.3's slurm_job_node series, from squeue --json and
    the nodes' addresses in scontrol show nodes --json."""

    def render(self, jobs, nodes="nodes-v0.0.44.json"):
        addresses = ss.node_addresses(stub_slurm.load(nodes)["nodes"]) if nodes else {}
        return ss.render_job_nodes(jobs, addresses)

    def test_v3_3_output(self):
        """The text that v3.3's job-to-node collector (a bash script) wrote for
        jobs-v0.0.44.json on nodes-v0.0.44.json: squeue's %A, %N (expanded),
        sinfo's %o, %u, %j without double quotes and cut to 50, and %T."""
        text = self.render(stub_slurm.load("jobs-v0.0.44.json")["jobs"])
        self.assertEqual(text, V33_JOBS_V0_0_44)
        self.assertEqual(text.splitlines(), V33_JOBS_V0_0_44.splitlines())
        fakes.Exposition(text)

    def test_end_to_end(self):
        h = fakes.SnapshotHarness("parallelcluster")
        try:
            self.assertEqual(h.run(), 0)
            self.assertEqual(h.text(ss.JOBS_TEXTFILE), V33_JOBS_V0_0_44)
            h.runner.on(fakes.is_command("scontrol"), ss.CommandResult(rc=1, stderr="scontrol: error"))
            h.clock.advance(60)
            self.assertEqual(h.run(), 0)
            self.assertEqual({labels["node_addr"] for labels, _ in h.jobs().series("slurm_job_node")}, {""})
        finally:
            h.close()

    def test_escaping_and_job_names(self):
        jobs = [job(1, ["RUNNING"], name='a\\b\n"c"'), job(2, ["RUNNING"], name='"q"' + "n" * 60),
                job(3, ["RUNNING"], name=None)]
        text = self.render(jobs)
        self.assertIn('jobname="a\\\\b\\nc"', text)
        series = fakes.Exposition(text).series("slurm_job_node")       # node_exporter can parse the file
        self.assertEqual({labels["jobid"]: labels["jobname"] for labels, _ in series},
                         {"1": "a\\b\nc", "2": "q" + "n" * 49, "3": ""})

    def test_nodes_and_users(self):
        alloc = job(1, ["RUNNING"])
        alloc["job_resources"]["nodes"]["allocation"] = [{"name": "n1"}, {"name": "n2"}, {"name": "n1"}, {"x": 1}]
        jobs = [alloc,
                job(2, ["RUNNING"], nodes="q-[1-2,05],r[1-2]-n[01-02]"),     # no allocation: the hostlist
                job(3, ["PENDING"]),                                         # no nodes: left out
                job(4, ["RUNNING"], nodes="bad[1-"),                         # not a hostlist: left out
                job(5, ["RUNNING", "COMPLETING"], user="", nodes="c1")]      # an unresolved user: the UID
        series = fakes.Exposition(self.render(jobs, nodes=None)).series("slurm_job_node")
        got = [(labels["jobid"], labels["nodename"], labels["user"], labels["state"]) for labels, _ in series]
        self.assertEqual(sorted(got), sorted(
            [("1", "n1", "user1", "RUNNING"), ("1", "n2", "user1", "RUNNING")]
            + [("2", n, "user1", "RUNNING") for n in ("q-1", "q-2", "q-05", "r1-n01", "r1-n02", "r2-n01", "r2-n02")]
            + [("5", "c1", "1002", "COMPLETING")]))

    def test_hostlists(self):
        for text, want in (("a", ["a"]), ("a,b", ["a", "b"]), ("node[8-10]", ["node8", "node9", "node10"]),
                           ("node[08-10]", ["node08", "node09", "node10"]), ("a[1-2].ib", ["a1.ib", "a2.ib"]),
                           ("r[1-2]-n[1-2],x", ["r1-n1", "r1-n2", "r2-n1", "r2-n2", "x"]), ("", []),
                           ("a[", None), ("a]", None), ("a[2-1]", None), ("a[x]", None), ("a[]", None),
                           ("a[0-70000]", None), (None, None)):
            self.assertEqual(ss.expand_hostlist(text), want, text)

    def test_header_without_jobs(self):
        self.assertEqual(self.render([]), ss.JOBS_HEADER)


class PerformanceTest(unittest.TestCase):
    """1,000 nodes, 2,000 running and 5,000 pending jobs in under 10 s."""

    NODES, RUNNING, PENDING = 1000, 2000, 5000

    def documents(self):
        rng = random.Random(5)
        node_template = stub_slurm.load("parallelcluster-3.16.3-slurm-25.11.8-scontrol-show-nodes.json")
        job_template = json.dumps(stub_slurm.load("parallelcluster-3.16.3-slurm-25.11.8-squeue.json")["jobs"][0])
        states = [["MIXED", "CLOUD"], ["ALLOCATED", "CLOUD"], ["IDLE", "CLOUD"], ["IDLE", "CLOUD", "POWERED_DOWN"],
                  ["MIXED", "DRAIN", "CLOUD"], ["DOWN", "CLOUD", "NOT_RESPONDING"]]
        nodes = []
        for i in range(self.NODES):
            rec = copy.deepcopy(node_template["nodes"][0])
            rec.update(name="node-%04d" % i, address="10.0.%d.%d" % (i // 250, i % 250 + 1), cpus=96,
                       alloc_cpus=rng.randrange(97), cpu_load=rng.randrange(9600), state=rng.choice(states),
                       partitions=["q%02d" % (i % 20)] + (["all"] if i % 3 == 0 else []))
            nodes.append(rec)
        jobs = []
        for j in range(self.RUNNING + self.PENDING):
            rec = json.loads(job_template)
            rec.update(job_id=10000 + j, user_name="user%03d" % (j % 600), account="proj-%02d" % (j % 50))
            if j < self.RUNNING:
                width = rng.choice([1, 1, 2, 4])
                first = rng.randrange(self.NODES - width)
                entries = rec["job_resources"]["nodes"]["allocation"]
                rec["job_resources"]["nodes"]["allocation"] = [dict(entries[0], index=k, name="node-%04d" % (first + k))
                                                               for k in range(width)]
                rec["tres_alloc_str"] = "cpu=%d,mem=%dM,node=%d" % (4 * width, 4000 * width, width)
            else:
                rec.update(job_state=["PENDING"], state_reason=rng.choice(["Priority", "Resources", "Dependency"]),
                           nodes="", job_resources={}, array_task_string="1-100%10" if j % 50 == 0 else "")
            jobs.append(rec)
        meta = node_template["meta"]
        return (json.dumps({"nodes": nodes, "meta": meta, "errors": [], "warnings": []}),
                json.dumps({"jobs": jobs, "meta": meta, "errors": [], "warnings": []}), jobs)

    def test_large_cluster(self):
        nodes_text, jobs_text, jobs = self.documents()
        self.assertGreater(len(jobs_text), 20000000)                     # the JSON of a large queue
        h = fakes.SnapshotHarness("parallelcluster")
        try:
            h.runner.on(fakes.is_command("scontrol"), fakes.ok(nodes_text))
            h.runner.on(fakes.is_command("squeue"), fakes.ok(jobs_text))
            started = time.monotonic()
            self.assertEqual(h.run(), 0)
            elapsed = time.monotonic() - started
            doc = h.snapshot()
            m = h.metrics()
            job_nodes = h.jobs().series("slurm_job_node")
        finally:
            h.close()
        self.assertLess(elapsed, 10.0, "the snapshot took %.2f s" % elapsed)
        self.assertEqual((len(doc["nodes"]["nodes"]), len(doc["jobs"]["jobs"])), (self.NODES, self.RUNNING))
        self.assertEqual(sum(by_state(m, "slurm_snapshot_nodes").values()), self.NODES)
        # Each node once, the third of them that is in two partitions too.
        cpus = by_state(m, "slurm_snapshot_cpus")
        self.assertEqual(cpus["total"], 96 * self.NODES)
        self.assertEqual(cpus["allocated"], sum(n["alloc_cpus"] for n in json.loads(nodes_text)["nodes"]))
        self.assertEqual(cpus["allocated"] + cpus["idle"] + cpus["other"], cpus["total"])
        self.assertEqual(sum(by_state(m, "slurm_snapshot_node_cpus").values()), 96 * self.NODES)
        pending = sum(v for _, v in m.series("slurm_snapshot_pending_jobs"))
        self.assertEqual(pending, self.PENDING - self.PENDING // 50 + 100 * (self.PENDING // 50))
        self.assertEqual(len(m.series("slurm_snapshot_user_memory_bytes")), 500)
        self.assertEqual(len(job_nodes), sum(len(j["job_resources"]["nodes"]["allocation"])
                                             for j in jobs[:self.RUNNING]))


if __name__ == "__main__":
    unittest.main()
