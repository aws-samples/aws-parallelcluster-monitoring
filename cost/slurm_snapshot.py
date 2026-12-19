#!/usr/bin/python3 -I
#
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
"""Per-minute Slurm snapshot for the monitoring stack.

Runs as root from slurm-snapshot.timer every 60 seconds on the monitoring
node (the ParallelCluster head node or a PCS login node). It is the only
part of the stack that runs Slurm commands. Each run finds the Slurm client
and runs each of these once, in this order, with a 30 s timeout:

    scontrol show nodes --json
    squeue --json                 with SLURM_BITSTR_LEN=0, so that a pending
                                  job array lists every task
    sdiag --json                  only with SLURM_METRICS_SOURCE=native; on
                                  the exporter path the Slurm exporter runs
                                  its own

It then writes:

    /var/lib/aws-parallelcluster-monitoring/slurm-snapshot/snapshot.json
        root-only (0600): each command's result, the nodes document, and
        the jobs document reduced to the jobs that hold resources. The cost
        collector reads it.
    /var/lib/prometheus/node-exporter/slurm_jobs.prom
        the job-to-node mapping (slurm_job_node), as v3.3's job-to-node
        collector wrote it. Left as it is when squeue failed.
    /var/lib/prometheus/node-exporter/slurm_snapshot.prom
        each command's health and, with SLURM_METRICS_SOURCE=native, for the
        commands that succeeded: the node states and CPUs of the cluster,
        each node once; the node states, CPUs and CPU load per partition;
        the pending jobs per reason; the memory of the running jobs per user
        and per account; and the RPC statistics.

Configuration comes from the environment (the unit's EnvironmentFile,
/etc/aws-parallelcluster-monitoring/slurm-snapshot.env): PLATFORM
(parallelcluster or pcs) and SLURM_METRICS_SOURCE (native, or exporter on
ParallelCluster head nodes that run the Slurm exporter). Optional:
SLURM_SNAPSHOT_DIR, SLURM_SNAPSHOT_TEXTFILE_DIR, SLURM_SNAPSHOT_BIN_DIR (the
Slurm client directory, instead of the lookup) and SLURM_SNAPSHOT_DEBUG=1.

    slurm-snapshot            one run
    slurm-snapshot --dry-run  one run that prints both textfiles, takes no
                              lock and writes nothing

Exit codes: 0 the files were written (failed commands included), or another
run holds the lock; 1 a file couldn't be written; 2 the configuration or a
directory is invalid. Standard library only, Python 3.7 or later.
"""

import argparse
import fcntl
import itertools
import json
import logging
import math
import os
import re
import signal
import stat
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Optional

LOG = logging.getLogger("slurm_snapshot")

# --- Files -------------------------------------------------------------------
SNAPSHOT_DIR_DEFAULT = "/var/lib/aws-parallelcluster-monitoring/slurm-snapshot"
TEXTFILE_DIR_DEFAULT = "/var/lib/prometheus/node-exporter"
SNAPSHOT_FILE = "snapshot.json"
SNAPSHOT_TMP = "snapshot.json.tmp"
SNAPSHOT_TEXTFILE = "slurm_snapshot.prom"
SNAPSHOT_TEXTFILE_TMP = ".slurm_snapshot.prom.tmp"   # doesn't end in .prom: node_exporter ignores it
JOBS_TEXTFILE = "slurm_jobs.prom"
JOBS_TEXTFILE_TMP = ".slurm_jobs.prom.tmp"
LOCK_FILE = ".lock"
SNAPSHOT_MODE = 0o600                     # squeue's JSON holds each job's command, directory and paths
TEXTFILE_MODE = 0o644                     # node_exporter reads it as nobody
SCHEMA = 1
# The cost collector's price cache, which holds the PCS cluster's scheduler version.
COST_PRICES_FILE = "/var/lib/aws-parallelcluster-monitoring/cost/prices.json"

# --- Slurm commands (design D1) ----------------------------------------------
PC_SLURM_BIN = "/opt/slurm/bin"
PCS_SLURM_LINK = "/etc/aws/pcs/scheduler/slurm"
PCS_SCHEDULER_DIR = "/opt/aws/pcs/scheduler"
CLIENT_COMMANDS = ("squeue", "scontrol")  # a Slurm client directory holds both, executable
CALL_TIMEOUT = 30.0
COMMANDS = ("scontrol", "squeue", "sdiag")     # in run order; sdiag only on the native path
# name -> (arguments, the key its JSON object must have, that value's type)
COMMAND_SPECS = {
    "scontrol": (("show", "nodes", "--json"), "nodes", list),
    "squeue": (("--json",), "jobs", list),
    "sdiag": (("--json",), "statistics", dict),
}

# --- States --------------------------------------------------------------------
# Jobs in these states hold resources: snapshot.json keeps only them.
HOLDING_JOB_STATES = frozenset(["RUNNING", "CONFIGURING", "COMPLETING"])
# job_state_string() of src/common/slurm_protocol_defs.c (Slurm 25.11.8):
# the first of these flags that is set, or else the base state.
JOB_STATE_FLAG_ORDER = ("COMPLETING", "STAGE_OUT", "CONFIGURING", "EXPEDITING", "RESIZING", "REQUEUED",
                        "REQUEUE_FED", "REQUEUE_HOLD", "SPECIAL_EXIT", "STOPPED", "REVOKED", "RESV_DEL_HOLD",
                        "SIGNALING")
JOB_BASE_STATES = ("PENDING", "RUNNING", "SUSPENDED", "COMPLETED", "CANCELLED", "FAILED", "TIMEOUT",
                   "NODE_FAIL", "PREEMPTED", "BOOT_FAIL", "DEADLINE", "OUT_OF_MEMORY")
NODE_BASE_STATES = ("DOWN", "IDLE", "ALLOCATED", "ERROR", "MIXED", "FUTURE", "UNKNOWN")
# The node states of v3.2's rules: always exported, with 0 when no node has them.
ALWAYS_NODE_STATES = ("idle", "idle~", "alloc", "mix", "drng", "down", "drain")
CPU_STATES = ("allocated", "idle", "other", "total")     # sinfo's CPUS(A/I/O/T)

# --- Series (design D5 and D7) -------------------------------------------------
LABEL_MAX = 128
JOBNAME_MAX = 50                          # v3.3's job-to-node collector cut job names to 50 characters
RPC_USER_CAP = 100
USER_CAP = 500
ACCOUNT_CAP = 500
OTHER = "(other)"
MAX_HOSTS = 64 * 1024                     # MAX_RANGE of src/common/hostlist.h
# (name, value format, help), in the order of the file
FAMILIES = (
    ("slurm_snapshot_command_ok", "count",
     "1 when the Slurm command of the last snapshot succeeded, 0 when it failed."),
    ("slurm_snapshot_command_duration_seconds", "seconds",
     "Wall time of the Slurm command in the last snapshot."),
    ("slurm_snapshot_nodes", "count",
     "Nodes in at least one partition by sinfo state, each node once."),
    ("slurm_snapshot_cpus", "count",
     "CPUs of the nodes in at least one partition as sinfo counts them: allocated, idle, other and total, "
     "each node once."),
    ("slurm_snapshot_node_cpus", "count",
     "CPUs of the nodes in at least one partition by sinfo state, each node once."),
    ("slurm_snapshot_partition_nodes", "count",
     "Nodes of the partition by sinfo state."),
    ("slurm_snapshot_partition_node_cpus", "count",
     "CPUs of the partition's nodes by sinfo state."),
    ("slurm_snapshot_partition_cpus", "count",
     "CPUs of the partition as sinfo counts them: allocated, idle, other and total."),
    ("slurm_snapshot_partition_cpu_load", "load",
     "Sum of the CPU load of the partition's nodes."),
    ("slurm_snapshot_pending_jobs", "count",
     "Pending jobs by pending reason. Each task of a pending job array counts as one job."),
    ("slurm_snapshot_user_memory_bytes", "count",
     "Memory of the user's running jobs, in bytes."),
    ("slurm_snapshot_account_memory_bytes", "count",
     "Memory of the account's running jobs, in bytes."),
    ("slurm_snapshot_rpc_type_count", "count",
     "RPCs of the message type since sdiag's last reset."),
    ("slurm_snapshot_rpc_type_avg_time_microseconds", "count",
     "Average time of the message type's RPCs, in microseconds."),
    ("slurm_snapshot_rpc_type_total_time_microseconds", "count",
     "Total time of the message type's RPCs since sdiag's last reset, in microseconds."),
    ("slurm_snapshot_rpc_user_count", "count",
     "RPCs of the user since sdiag's last reset."),
    ("slurm_snapshot_rpc_user_total_time_microseconds", "count",
     "Total time of the user's RPCs since sdiag's last reset, in microseconds."),
)
FAMILY_NAMES = tuple(f[0] for f in FAMILIES)
HEALTH_FAMILIES = FAMILY_NAMES[:2]
JOBS_HEADER = ("# HELP slurm_job_node Maps Slurm jobs to the nodes they run on\n"
               "# TYPE slurm_job_node gauge\n")

# --- Validation ----------------------------------------------------------------
SLURM_TREE_RE = re.compile(r"^slurm-[0-9]{2}\.[0-9]{2}$")
SCHEDULER_VERSION_RE = re.compile(r"^[0-9]{2}\.[0-9]{2}$")
ARRAY_ITEM_RE = re.compile(r"^([0-9]+)(?:-([0-9]+)(?::([0-9]+))?)?$")
MEMORY_RE = re.compile(r"^([0-9]+)(?:\.([0-9]+))?([KMGTP]?)$")
MEMORY_UNITS = {"": 1024 ** 2, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4, "P": 1024 ** 5}
HOSTLIST_GROUP_RE = re.compile(r"\[([^\[\]]*)\]")
HOSTLIST_RANGE_RE = re.compile(r"^([0-9]+)(?:-([0-9]+))?$")


# =============================================================================
# Configuration
# =============================================================================
class ConfigError(Exception):
    """Invalid configuration: the run exits with 2 and writes nothing."""


@dataclass
class Config:
    platform: str
    metrics_source: str
    snapshot_dir: str = SNAPSHOT_DIR_DEFAULT
    textfile_dir: str = TEXTFILE_DIR_DEFAULT
    bin_dir: Optional[str] = None
    debug: bool = False


def load_config(environ):
    """Read and validate the configuration variables."""
    platform = environ.get("PLATFORM", "")
    if platform not in ("parallelcluster", "pcs"):
        raise ConfigError("PLATFORM must be parallelcluster or pcs, not %r" % platform[:64])
    source = environ.get("SLURM_METRICS_SOURCE", "")
    if source not in ("native", "exporter"):
        raise ConfigError("SLURM_METRICS_SOURCE must be native or exporter, not %r" % source[:64])
    return Config(
        platform=platform,
        metrics_source=source,
        snapshot_dir=environ.get("SLURM_SNAPSHOT_DIR") or SNAPSHOT_DIR_DEFAULT,
        textfile_dir=environ.get("SLURM_SNAPSHOT_TEXTFILE_DIR") or TEXTFILE_DIR_DEFAULT,
        bin_dir=environ.get("SLURM_SNAPSHOT_BIN_DIR") or None,
        debug=environ.get("SLURM_SNAPSHOT_DEBUG") == "1",
    )


def check_private_dir(path, owner_uid):
    """Refuse a directory that others could use to change what we write.

    It must be an absolute path to an existing directory that isn't a
    symlink, is owned by owner_uid (root in production), and isn't writable
    by group or others.
    """
    if not os.path.isabs(path):
        raise ConfigError("%s is not an absolute path" % path)
    try:
        st = os.lstat(path)
    except OSError as e:
        raise ConfigError("%s: %s" % (path, e.strerror))
    if stat.S_ISLNK(st.st_mode):
        raise ConfigError("%s is a symlink" % path)
    if not stat.S_ISDIR(st.st_mode):
        raise ConfigError("%s is not a directory" % path)
    if st.st_uid != owner_uid:
        raise ConfigError("%s is owned by uid %d, not %d" % (path, st.st_uid, owner_uid))
    if st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise ConfigError("%s is writable by group or others (mode %04o)" % (path, stat.S_IMODE(st.st_mode)))


# =============================================================================
# Time and subprocesses
# =============================================================================
class Clock:
    """Wall clock for taken_at, monotonic clock for the run's duration."""

    def wall(self):
        return time.time()

    def monotonic(self):
        return time.monotonic()


class CommandResult:
    """What a command did: exit code, output, and whether it ran at all."""

    def __init__(self, rc=0, stdout="", stderr="", timed_out=False, not_found=False, duration=0.0):
        self.rc = rc
        self.stdout = stdout
        self.stderr = stderr
        self.timed_out = timed_out
        self.not_found = not_found
        self.duration = duration

    def __repr__(self):
        return "CommandResult(rc=%r, timed_out=%r, not_found=%r)" % (self.rc, self.timed_out, self.not_found)


def _decode(data):
    return (data or b"").decode("utf-8", "replace")


def run_command(argv, timeout, env):
    """Run argv without a shell. On a timeout, kill its whole process group.

    The command starts in its own session, so that a child it starts (a
    stub's `sleep`) can't keep the pipes open after the timeout.
    """
    start = time.monotonic()
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, env=env, start_new_session=True,
                                close_fds=True)
    except OSError as e:
        return CommandResult(rc=127, stderr=str(e), not_found=True, duration=time.monotonic() - start)
    try:
        out, err = proc.communicate(timeout=timeout)
        return CommandResult(rc=proc.returncode, stdout=_decode(out), stderr=_decode(err),
                             duration=time.monotonic() - start)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        try:
            out, err = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            # A descendant left the process group and still holds the pipes.
            for pipe in (proc.stdout, proc.stderr):
                try:
                    pipe.close()
                except OSError:
                    pass
            proc.wait()
            out, err = b"", b""
        return CommandResult(rc=proc.returncode, stdout=_decode(out), stderr=_decode(err),
                             timed_out=True, duration=time.monotonic() - start)


def _kill_group(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        try:
            proc.kill()
        except OSError:
            pass


# =============================================================================
# Files
# =============================================================================
def fsync_dir(path):
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_all(fd, data):
    view = memoryview(data)
    while view:
        n = os.write(fd, view)
        view = view[n:]


def _unlink_quietly(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def write_new_file(path, data, mode):
    """Create path afresh (a leftover is removed first, and a symlink is never
    followed), write data, set mode and fsync."""
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        try:
            _write_all(fd, data)
            os.fchmod(fd, mode)
            os.fsync(fd)
        finally:
            os.close(fd)
    except BaseException:
        _unlink_quietly(path)
        raise


def write_file_atomic(directory, name, tmp_name, data, mode):
    """Write data to directory/name by temporary file, fsync and rename."""
    tmp = os.path.join(directory, tmp_name)
    write_new_file(tmp, data, mode)
    try:
        os.replace(tmp, os.path.join(directory, name))
    except BaseException:
        _unlink_quietly(tmp)
        raise
    fsync_dir(directory)


def acquire_lock(snapshot_dir):
    """A non-blocking flock on <snapshot dir>/.lock: the fd, or None when held."""
    fd = os.open(os.path.join(snapshot_dir, LOCK_FILE), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, SNAPSHOT_MODE)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def release_lock(fd):
    if fd is not None:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


# =============================================================================
# The run
# =============================================================================
class Deps:
    """Everything that tests replace: the command runner, the clock, the
    expected owner of the output directories, the file-system root (for the
    Slurm lookups), the caller's environment, stdout (for --dry-run) and
    the log stream."""

    def __init__(self, runner=None, clock=None, owner_uid=0, root="/", environ=None, stdout=None,
                 stderr=None):
        self.runner = runner or run_command
        self.clock = clock or Clock()
        self.owner_uid = owner_uid
        self.root = root
        self.environ = environ
        self.stdout = stdout
        self.stderr = stderr


class Run:
    """One run: its configuration and dependencies, when it started, and the
    environment of the Slurm commands."""

    def __init__(self, config, deps):
        self.config = config
        self.deps = deps
        self.taken_at = deps.clock.wall()
        self.started = deps.clock.monotonic()
        environ = deps.environ if deps.environ is not None else os.environ
        # squeue alone gets SLURM_BITSTR_LEN (slurm_command).
        self.env = {k: v for k, v in environ.items() if k != "SLURM_BITSTR_LEN"}


# =============================================================================
# Slurm client lookup (v3.0's, from the cost collector)
# =============================================================================
def _rooted(run, path):
    """An absolute path under the injected file-system root (tests use a scratch root)."""
    return (run.deps.root or "/").rstrip("/") + path


def _has_slurm_client(directory):
    for name in CLIENT_COMMANDS:
        path = os.path.join(directory, name)
        if not (os.path.isfile(path) and os.access(path, os.X_OK)):
            return False
    return True


def _nested(obj, *path):
    for name in path:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(name)
    return obj


def _cached_scheduler_version(run):
    """The PCS cluster's Slurm version: scheduler.version of the get-cluster
    result that the cost collector caches in its prices.json. Read
    best-effort: None when the file is missing, unreadable or holds no valid
    version (DEBUG)."""
    try:
        with open(_rooted(run, COST_PRICES_FILE), "rb") as f:
            data = json.loads(f.read().decode("utf-8"))
    except OSError as e:
        LOG.debug("%s: %s: no cached PCS scheduler version", COST_PRICES_FILE, e.strerror)
        return None
    except ValueError:
        LOG.debug("%s doesn't parse: no cached PCS scheduler version", COST_PRICES_FILE)
        return None
    version = _nested(data, "entries", "pcs|cluster", "value", "scheduler_version")
    if isinstance(version, str) and SCHEDULER_VERSION_RE.match(version):
        return version
    if version is not None:
        LOG.debug("cached PCS scheduler version %r: skipped", str(version)[:32])
    return None


def _pcs_slurm_candidates(run):
    """PCS, in order: the node's configured version (the symlink), the
    cluster's scheduler.version from the cost collector's cached get-cluster
    result, and the only Slurm tree. Values that fail their checks are
    skipped (DEBUG)."""
    out = []
    link = _rooted(run, PCS_SLURM_LINK)
    if os.path.islink(link):
        try:
            name = os.path.basename(os.readlink(link).rstrip("/"))
        except OSError:
            name = ""
        if SLURM_TREE_RE.match(name):
            out.append(("symlink " + PCS_SLURM_LINK, _rooted(run, "%s/%s/bin" % (PCS_SCHEDULER_DIR, name))))
        else:
            LOG.debug("%s points to %r: skipped", PCS_SLURM_LINK, name[:64])
    version = _cached_scheduler_version(run)
    if version is not None:
        out.append(("pcs scheduler.version", _rooted(run, "%s/slurm-%s/bin" % (PCS_SCHEDULER_DIR, version))))
    base = _rooted(run, PCS_SCHEDULER_DIR)
    try:
        trees = sorted(n for n in os.listdir(base) if SLURM_TREE_RE.match(n) and os.path.isdir(os.path.join(base, n)))
    except OSError:
        trees = []
    if len(trees) == 1:
        out.append(("only tree under " + PCS_SCHEDULER_DIR, os.path.join(base, trees[0], "bin")))
    elif trees:
        LOG.debug("%d Slurm trees under %s (%s): none picked", len(trees), PCS_SCHEDULER_DIR, ", ".join(trees))
    return out


def find_slurm_bin(run):
    """(directory, how it was found) of the Slurm client, or (None, None): the
    first candidate that holds executable squeue and scontrol. No shell is
    run, and of several PCS trees none is guessed. SLURM_SNAPSHOT_BIN_DIR
    replaces the lookup."""
    override = run.config.bin_dir
    if override is not None:
        if os.path.isabs(override) and _has_slurm_client(override):
            return override, "SLURM_SNAPSHOT_BIN_DIR"
        LOG.debug("SLURM_SNAPSHOT_BIN_DIR %s holds no executable squeue and scontrol", override[:200])
        return None, None
    if run.config.platform == "parallelcluster":
        candidates = [(PC_SLURM_BIN, _rooted(run, PC_SLURM_BIN))]
    else:
        candidates = _pcs_slurm_candidates(run)
    environ = run.deps.environ if run.deps.environ is not None else os.environ
    candidates += [("PATH", d) for d in (environ.get("PATH") or "").split(os.pathsep) if os.path.isabs(d)]
    for how, directory in candidates:
        if _has_slurm_client(directory):
            return directory, how
        LOG.debug("no executable squeue and scontrol in %s (%s)", directory, how)
    return None, None


# =============================================================================
# Slurm commands
# =============================================================================
_NOT_JSON = object()


def _parse_json(text):
    try:
        return json.loads(text)
    except ValueError:
        return _NOT_JSON


def _slurm_message(entry):
    text = entry.get("description") if isinstance(entry, dict) else entry
    return " ".join(str(text).split())[:200]


class Outcome:
    """One Slurm command of a run: its code (None when it succeeded), its
    message, its wall time in seconds (None when it didn't run), and the
    JSON object it printed when it succeeded."""

    def __init__(self, name, code=None, message="", seconds=0.0, data=None):
        self.name = name
        self.code = code
        self.message = message
        self.seconds = seconds
        self.data = data if code is None else None

    @property
    def ok(self):
        return self.code is None

    def describe(self):
        """Its entry in snapshot.json's commands."""
        return {"argv": [self.name] + list(COMMAND_SPECS[self.name][0]), "code": self.code,
                "message": self.message, "seconds": self.seconds}

    def __repr__(self):
        return "Outcome(%s, code=%r)" % (self.name, self.code)


def slurm_command(run, directory, name):
    """Run one Slurm command of the client directory with a 30 s timeout. Its
    Outcome, with the code that v3.0's slurm_command() assigned: SlurmNotFound,
    Timeout, SlurmCommandFailed or SlurmJsonInvalid. squeue gets
    SLURM_BITSTR_LEN=0, so that array_task_string lists every task."""
    args, key, kind = COMMAND_SPECS[name]
    env = dict(run.env, SLURM_BITSTR_LEN="0") if name == "squeue" else run.env
    result = run.deps.runner([os.path.join(directory, name)] + list(args), CALL_TIMEOUT, env)
    stderr = " ".join((result.stderr or "").split())[:200]
    data, code, message = None, None, ""
    if result.not_found:
        code, message = "SlurmNotFound", "%s couldn't be executed: %s" % (name, stderr)
    elif result.timed_out:
        code, message = "Timeout", "%s killed after %.0f s" % (name, CALL_TIMEOUT)
    elif result.rc != 0:
        code, message = "SlurmCommandFailed", "%s exited with %d: %s" % (name, result.rc, stderr)
    else:
        data = _parse_json(result.stdout)
        if not isinstance(data, dict):
            code, message = "SlurmJsonInvalid", "%s printed no JSON object" % name
        else:
            warnings = data.get("warnings")
            for w in warnings if isinstance(warnings, list) else []:
                LOG.debug("%s warning: %s", name, _slurm_message(w))
            errors = data.get("errors")
            if errors is not None and not isinstance(errors, list):
                code, message = "SlurmJsonInvalid", "%s printed an errors field that isn't a list" % name
            elif errors:
                code, message = "SlurmCommandFailed", "%s reported an error: %s" % (name, _slurm_message(errors[0]))
            elif not isinstance(data.get(key), kind):
                code, message = "SlurmJsonInvalid", "%s printed no %s %s" % (
                    name, key, "list" if kind is list else "object")
    message = " ".join(message.split())[:200]
    if code is not None:
        LOG.warning("%s failed: %s: %s", name, code, message)
    return Outcome(name, code, message, round(result.duration, 3), data)


def run_commands(run):
    """Find the Slurm client and run the commands in order: scontrol, squeue
    and, on the native path, sdiag. Returns (client directory, how it was
    found, [Outcome]). Without a client, every command gets SlurmNotFound and
    none runs."""
    names = [n for n in COMMANDS if n != "sdiag" or run.config.metrics_source == "native"]
    directory, how = find_slurm_bin(run)
    if directory is None:
        message = "no directory with executable squeue and scontrol"
        LOG.warning("Slurm client not found: SlurmNotFound: %s", message)
        return None, None, [Outcome(n, "SlurmNotFound", message, None) for n in names]
    return directory, how, [slurm_command(run, directory, n) for n in names]


# =============================================================================
# snapshot.json (design "Reference: snapshot.json")
# =============================================================================
def unwrap_number(value):
    """A Slurm number: plain, or the number of a {"set", "infinite", "number"}
    object, which is None when unset or infinite."""
    if isinstance(value, dict) and "number" in value:
        if value.get("infinite") is True or value.get("set") is False:
            return None
        return value.get("number")
    return value


def slurm_int(value, minimum):
    """An integer >= minimum (unwrapped), or None."""
    value = unwrap_number(value)
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        return None
    return value


def state_flags(value):
    """A Slurm state, a string or a list of flags, as a set of flags."""
    if isinstance(value, str):
        return frozenset([value])
    if isinstance(value, list):
        return frozenset(v for v in value if isinstance(v, str))
    return frozenset()


def holding_jobs(doc):
    """squeue's document with its jobs list reduced to the jobs that hold
    resources: those whose job_state contains RUNNING, CONFIGURING or
    COMPLETING. Every other key (meta, errors, warnings) stays as squeue
    printed it."""
    reduced = dict(doc)
    reduced["jobs"] = [j for j in doc["jobs"]
                       if isinstance(j, dict) and state_flags(j.get("job_state")) & HOLDING_JOB_STATES]
    return reduced


def build_snapshot_document(taken_at, platform, metrics_source, slurm_bin_dir, found_by, outcomes):
    """The snapshot.json object of a run (schema 1). outcomes are the run's
    Outcome objects, in run order. "nodes" is scontrol's document and "jobs"
    squeue's, reduced by holding_jobs(); each is None when its command
    failed or didn't run."""
    by_name = {o.name: o for o in outcomes}
    scontrol, squeue = by_name.get("scontrol"), by_name.get("squeue")
    return {
        "schema": SCHEMA,
        "taken_at": taken_at,
        "platform": platform,
        "metrics_source": metrics_source,
        "slurm_bin_dir": slurm_bin_dir,
        "found_by": found_by,
        "commands": {o.name: o.describe() for o in outcomes},
        "nodes": scontrol.data if scontrol is not None and scontrol.ok else None,
        "jobs": holding_jobs(squeue.data) if squeue is not None and squeue.ok else None,
    }


# =============================================================================
# Slurm's state strings
# =============================================================================
def node_base_state(states):
    """The base state among a node's JSON state flags; UNKNOWN without one."""
    for name in NODE_BASE_STATES:
        if name in states:
            return name
    return "UNKNOWN"


def node_state_compact(states):
    """sinfo's %t for a node's JSON state flags: a port of
    node_state_string_compact() of Slurm 25.11.8 (src/common/
    slurm_protocol_defs.c, tag slurm-25-11-8-1), lowercased. The flags are
    the names of that file's node_states[] and node_state_flags[]."""
    base = node_base_state(states)
    busy = base in ("ALLOCATED", "MIXED")
    comp = "COMPLETING" in states
    drain = "DRAIN" in states
    maint = "MAINTENANCE" in states
    no_resp = "NOT_RESPONDING" in states
    reboot = "REBOOT_REQUESTED" in states
    reboot_issued = "REBOOT_ISSUED" in states
    if "INVALID_REG" in states:
        return "inval"
    if maint and not (drain or busy or base == "DOWN"):
        return "maint*" if no_resp else "maint"
    if (reboot or reboot_issued) and not busy:
        if reboot_issued:
            return "boot^"
        return "boot*" if no_resp else "boot"
    # Most states take the mark of the first of these flags that is set.
    mark = next((m for m, flag in (("$", maint), ("^", reboot_issued), ("@", reboot),
                                   ("#", "POWERING_UP" in states), ("%", "POWERING_DOWN" in states),
                                   ("~", "POWERED_DOWN" in states), ("!", "POWER_DOWN" in states),
                                   ("*", no_resp)) if flag), "")
    if drain:
        return ("drng" if comp or busy else "drain") + mark
    if "FAIL" in states:
        name = "failg" if comp or busy else "fail"
        return name + "*" if no_resp else name
    # The C function then compares the base state with flag values (REBOOT_ISSUED,
    # CLOUD, EXTERNAL, POWER_DOWN and others). A base state never equals a flag,
    # so those branches are never taken, and they aren't ported.
    if base == "DOWN":
        return "down" + mark
    if base == "ALLOCATED":
        return "alloc" + (mark or ("+" if comp else ""))
    if comp:
        return "comp" + mark
    if base == "IDLE":
        if mark:
            return "idle" + mark
        if "RESERVED" in states:
            return "resv"
        if "BLOCKED" in states:
            return "block"
        return "plnd" if "PLANNED" in states else "idle"
    if base == "MIXED":
        return "mix" + (mark or ("-" if "PLANNED" in states else ""))
    if base == "FUTURE":
        return "futr" + mark
    if "RESUME" in states:
        return "resm"
    if base == "UNKNOWN":
        return "unk*" if no_resp else "unk"
    return "?"


def job_state_name(states):
    """squeue's %T for a job's JSON state flags: a port of job_state_string()
    of Slurm 25.11.8 (src/common/slurm_protocol_defs.c): the first of its
    flags that is set, else the base state; '?' without one."""
    for name in JOB_STATE_FLAG_ORDER:
        if name in states:
            return name
    for name in JOB_BASE_STATES:
        if name in states:
            return name
    return "?"


# =============================================================================
# Jobs
# =============================================================================
def job_user(job):
    """squeue's %u: user_name, or user_id as text when the name is empty.
    None when the job has neither."""
    name = job.get("user_name")
    if isinstance(name, str) and name:
        return name
    uid = slurm_int(job.get("user_id"), 0)
    return None if uid is None else "%d" % uid


def array_task_count(text):
    """The jobs that a pending record of squeue --json stands for: the tasks
    of its array_task_string, with the throttle suffix %N ignored ('1-5%2' is
    5, '1,3,5-7' is 5, '1-15:2' is 8), and 1 for any other record ('', or no
    array)."""
    if not isinstance(text, str) or not text:
        return 1
    total = 0
    for item in text.split("%", 1)[0].split(","):
        m = ARRAY_ITEM_RE.match(item.strip())
        if m is None:
            break
        lo = int(m.group(1))
        hi = int(m.group(2) or lo)
        step = int(m.group(3) or 1)
        if hi < lo or step < 1:
            break
        total += (hi - lo) // step + 1
    else:
        return total
    LOG.debug("array_task_string %r isn't a task list: counted as 1 job", text[:64])
    return 1


def tres_memory(text):
    """The bytes of the mem= item of a TRES string, or None. K, M, G, T and P
    are powers of 1024, and a bare number is MiB: mem=1G is 1073741824."""
    if not isinstance(text, str):
        return None
    for item in text.split(","):
        name, _, value = item.partition("=")
        if name.strip() != "mem":
            continue
        m = MEMORY_RE.match(value.strip())
        if m is None:
            return None
        whole, fraction, unit = m.groups()
        if fraction is None:
            return int(whole) * MEMORY_UNITS[unit]
        return int(round(float("%s.%s" % (whole, fraction)) * MEMORY_UNITS[unit]))
    return None


def job_memory(job):
    """A job's memory in bytes: the mem of tres_alloc_str, or of tres_req_str
    when the allocated TRES have none (CR_CPU, where Slurm doesn't schedule
    memory). 0 when neither has one."""
    memory = tres_memory(job.get("tres_alloc_str"))
    if memory is None:
        memory = tres_memory(job.get("tres_req_str"))
    return memory or 0


def _hostlist_tokens(text):
    """A hostlist split on the separators outside brackets (Slurm's
    _next_tok(): commas and white space)."""
    tokens, current, depth = [], [], 0
    for ch in text:
        if ch == "[":
            depth += 1
        elif ch == "]" and depth:
            depth -= 1
        if depth == 0 and ch in ", \t\n":
            tokens.append("".join(current))
            current = []
        else:
            current.append(ch)
    tokens.append("".join(current))
    return [t for t in tokens if t]


def _hostlist_numbers(text):
    """The numbers of one bracket group ('1-3,05'), each padded to the width
    of its range's first number. None when the group isn't valid."""
    out = []
    for item in text.split(","):
        m = HOSTLIST_RANGE_RE.match(item)
        if m is None:
            return None
        lo_text, hi_text = m.groups()
        lo = int(lo_text)
        hi = int(hi_text) if hi_text is not None else lo
        if hi < lo or hi - lo + 1 > MAX_HOSTS:
            return None
        out.extend("%0*d" % (len(lo_text), n) for n in range(lo, hi + 1))
    return out


def expand_hostlist(text):
    """The host names of a Slurm hostlist, in the order of scontrol show
    hostnames: 'q-[1-2,05],b' is q-1, q-2, q-05 and b, and 'r[1-2]-n[01-02]'
    is r1-n01, r1-n02, r2-n01 and r2-n02. None when it isn't a valid hostlist
    or names more than 65,536 hosts."""
    if not isinstance(text, str):
        return None
    hosts = []
    for token in _hostlist_tokens(text):
        parts = HOSTLIST_GROUP_RE.split(token)       # text, group, text, ..., text
        if any("[" in p or "]" in p for p in parts[0::2]):
            return None
        choices, size = [], 1
        for i, part in enumerate(parts):
            if i % 2 == 0:
                choices.append([part])
                continue
            numbers = _hostlist_numbers(part)
            if numbers is None:
                return None
            choices.append(numbers)
            size *= len(numbers)
        if len(hosts) + size > MAX_HOSTS:
            return None
        hosts.extend("".join(c) for c in itertools.product(*choices))
    return hosts


def job_node_names(job):
    """The nodes of a job, in order and once each: the names in
    job_resources.nodes.allocation, or else its nodes hostlist, expanded."""
    resources = job.get("job_resources")
    node_res = resources.get("nodes") if isinstance(resources, dict) else None
    entries = node_res.get("allocation") if isinstance(node_res, dict) else None
    names = []
    if isinstance(entries, list):
        names = [e["name"] for e in entries if isinstance(e, dict) and isinstance(e.get("name"), str) and e["name"]]
    if not names and isinstance(job.get("nodes"), str) and job["nodes"]:
        names = expand_hostlist(job["nodes"])
        if names is None:
            LOG.debug("job %s: nodes %r isn't a valid hostlist: skipped", job.get("job_id"), job["nodes"][:64])
            names = []
    out, seen = [], set()
    for name in names:
        if name not in seen:
            seen.add(name)
            out.append(name)
    return out


# =============================================================================
# slurm_snapshot.prom (design "Reference: slurm_snapshot.prom")
# =============================================================================
def truncate(value):
    return value[:LABEL_MAX]


def label_key(labels):
    """A series key: (name, value) pairs sorted by name, values truncated to
    128 characters, absent labels (None) left out. Equal keys are one series."""
    return tuple(sorted((k, truncate(str(v))) for k, v in labels.items() if v is not None))


def _add(fam, name, labels, value):
    key = label_key(labels)
    fam[name][key] = fam[name].get(key, 0) + value


def _keep(values, cap):
    """The label values that a cap keeps: all of them when there are at most
    cap, else the cap - 1 largest (ties by name). The rest go into (other)."""
    if len(values) <= cap:
        return set(values)
    return set(sorted(values, key=lambda k: (-values[k], k))[:cap - 1])


def _fold(values, keep):
    """values with the label values that aren't kept summed into (other)."""
    out = {}
    for k, v in values.items():
        k = k if k in keep else OTHER
        out[k] = out.get(k, 0) + v
    return out


def node_cpu_load(value):
    """A node's CPU load: its cpu_load, in hundredths (plain or a set
    wrapper), / 100; 0 when that isn't a number."""
    value = unwrap_number(value)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return 0.0
    return value / 100.0


def add_node_families(fam, records):
    """The node families from scontrol's node records (design D6): each
    node's sinfo state and CPUs, summed per partition and state, and each
    node once for the cluster: the nodes and their CPUs by state, and the
    CPUs as sinfo counts them. A node in several partitions counts once in
    each partition and once in the cluster. Nodes without a partition and
    FUTURE nodes are left out, as sinfo leaves them out. The seven states of
    v3.2 and the four CPU states are always present."""
    for state in ALWAYS_NODE_STATES:
        fam["slurm_snapshot_nodes"][label_key({"state": state})] = 0
        fam["slurm_snapshot_node_cpus"][label_key({"state": state})] = 0
    for state in CPU_STATES:
        fam["slurm_snapshot_cpus"][label_key({"state": state})] = 0
    names, partitions_seen = set(), set()
    for rec in records:
        if not isinstance(rec, dict) or not isinstance(rec.get("name"), str) or not rec["name"]:
            LOG.debug("Slurm node record without a name: skipped")
            continue
        if rec["name"] in names:
            continue
        names.add(rec["name"])
        states = state_flags(rec.get("state"))
        base = node_base_state(states)
        listed = rec.get("partitions")
        partitions = sorted({truncate(p) for p in listed if isinstance(p, str) and p}) if isinstance(listed, list) else []
        if base == "FUTURE" or not partitions:
            continue
        state = node_state_compact(states)
        cpus = slurm_int(rec.get("cpus"), 0) or 0
        alloc = slurm_int(rec.get("alloc_cpus"), 0) or 0
        # _update_sinfo() of src/sinfo/sinfo.c: the free CPUs of a drained or
        # down node are other, not idle.
        free_state = "other" if "DRAIN" in states or base == "DOWN" else "idle"
        load = node_cpu_load(rec.get("cpu_load"))
        _add(fam, "slurm_snapshot_nodes", {"state": state}, 1)
        _add(fam, "slurm_snapshot_node_cpus", {"state": state}, cpus)
        _add(fam, "slurm_snapshot_cpus", {"state": "allocated"}, alloc)
        _add(fam, "slurm_snapshot_cpus", {"state": free_state}, cpus - alloc)
        _add(fam, "slurm_snapshot_cpus", {"state": "total"}, cpus)
        for p in partitions:
            if p not in partitions_seen:
                partitions_seen.add(p)
                for s in ALWAYS_NODE_STATES:
                    fam["slurm_snapshot_partition_nodes"][label_key({"partition": p, "state": s})] = 0
                    fam["slurm_snapshot_partition_node_cpus"][label_key({"partition": p, "state": s})] = 0
                for s in CPU_STATES:
                    fam["slurm_snapshot_partition_cpus"][label_key({"partition": p, "state": s})] = 0
                fam["slurm_snapshot_partition_cpu_load"][label_key({"partition": p})] = 0.0
            _add(fam, "slurm_snapshot_partition_nodes", {"partition": p, "state": state}, 1)
            _add(fam, "slurm_snapshot_partition_node_cpus", {"partition": p, "state": state}, cpus)
            _add(fam, "slurm_snapshot_partition_cpus", {"partition": p, "state": "allocated"}, alloc)
            _add(fam, "slurm_snapshot_partition_cpus", {"partition": p, "state": free_state}, cpus - alloc)
            _add(fam, "slurm_snapshot_partition_cpus", {"partition": p, "state": "total"}, cpus)
            _add(fam, "slurm_snapshot_partition_cpu_load", {"partition": p}, load)


def add_job_families(fam, records):
    """The job families from squeue's job records: the pending jobs per
    reason (each array task counts), and the memory of the jobs that squeue
    shows as RUNNING per user and per account, capped at 500 label values
    each. A job without an account adds to the series without an account
    label."""
    pending, users, accounts = {}, {}, {}
    for job in records:
        if not isinstance(job, dict):
            continue
        states = state_flags(job.get("job_state"))
        if "PENDING" in states:
            reason = job.get("state_reason")
            reason = truncate(reason) if isinstance(reason, str) and reason else "None"
            pending[reason] = pending.get(reason, 0) + array_task_count(job.get("array_task_string"))
        elif job_state_name(states) == "RUNNING":
            user = job_user(job)
            if user is None:
                LOG.debug("job %s: no user name and no valid user ID: skipped", job.get("job_id"))
                continue
            user = truncate(user)
            account = job.get("account")
            account = truncate(account) if isinstance(account, str) else ""
            memory = job_memory(job)
            users[user] = users.get(user, 0) + memory
            accounts[account] = accounts.get(account, 0) + memory
    for reason, count in pending.items():
        fam["slurm_snapshot_pending_jobs"][label_key({"reason": reason})] = count
    for user, memory in _fold(users, _keep(users, USER_CAP)).items():
        fam["slurm_snapshot_user_memory_bytes"][label_key({"username": user})] = memory
    for account, memory in _fold(accounts, _keep(accounts, ACCOUNT_CAP)).items():
        fam["slurm_snapshot_account_memory_bytes"][label_key({"account": account or None})] = memory


def add_rpc_families(fam, statistics):
    """The RPC families from sdiag's statistics: per message type, and per
    user with at most 100 label values. Values of 0 are left out."""
    by_type = statistics.get("rpcs_by_message_type")
    for e in by_type if isinstance(by_type, list) else []:
        if not isinstance(e, dict) or not isinstance(e.get("message_type"), str) or not e["message_type"]:
            continue
        for name, field in (("slurm_snapshot_rpc_type_count", "count"),
                            ("slurm_snapshot_rpc_type_avg_time_microseconds", "average_time"),
                            ("slurm_snapshot_rpc_type_total_time_microseconds", "total_time")):
            value = slurm_int(e.get(field), 0)
            if value:
                _add(fam, name, {"type": e["message_type"]}, value)
    counts, times = {}, {}
    by_user = statistics.get("rpcs_by_user")
    for e in by_user if isinstance(by_user, list) else []:
        if not isinstance(e, dict):
            continue
        user = e.get("user")
        if not isinstance(user, str) or not user:
            uid = slurm_int(e.get("user_id"), 0)
            if uid is None:
                continue
            user = "%d" % uid
        user = truncate(user)
        count, total = slurm_int(e.get("count"), 0) or 0, slurm_int(e.get("total_time"), 0) or 0
        if count or total:
            counts[user] = counts.get(user, 0) + count
            times[user] = times.get(user, 0) + total
    keep = _keep(counts, RPC_USER_CAP)
    for name, values in (("slurm_snapshot_rpc_user_count", counts),
                         ("slurm_snapshot_rpc_user_total_time_microseconds", times)):
        for user, value in _fold(values, keep).items():
            if value:
                fam[name][label_key({"user": user})] = value


def build_families(metrics_source, outcomes):
    """The series of slurm_snapshot.prom, per family: the health of every
    command, and on the native path the families of each command that
    succeeded (design D5). A failed command's families are absent."""
    fam = {name: {} for name in FAMILY_NAMES}
    for o in outcomes:
        key = label_key({"command": o.name})
        fam["slurm_snapshot_command_ok"][key] = 1 if o.ok else 0
        if o.seconds is not None:
            fam["slurm_snapshot_command_duration_seconds"][key] = o.seconds
    if metrics_source != "native":
        return fam
    by_name = {o.name: o for o in outcomes}
    if "scontrol" in by_name and by_name["scontrol"].ok:
        add_node_families(fam, by_name["scontrol"].data["nodes"])
    if "squeue" in by_name and by_name["squeue"].ok:
        add_job_families(fam, by_name["squeue"].data["jobs"])
    if "sdiag" in by_name and by_name["sdiag"].ok:
        add_rpc_families(fam, by_name["sdiag"].data["statistics"])
    return fam


def escape_label(value):
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def format_value(value, fmt):
    if fmt == "count":
        return "%d" % value
    if fmt == "load":
        return "%.2f" % value
    return "%.3f" % value


def render_exposition(families):
    """Prometheus text format 0.0.4: each family in one block (HELP, TYPE,
    then its series sorted by labels), in the fixed order, no timestamps.
    Families without a series are left out."""
    out = []
    for name, fmt, help_text in FAMILIES:
        series = families.get(name)
        if not series:
            continue
        out.append("# HELP %s %s\n" % (name, help_text))
        out.append("# TYPE %s gauge\n" % name)
        for key in sorted(series):
            labels = ",".join('%s="%s"' % (k, escape_label(v)) for k, v in key)
            out.append("%s%s %s\n" % (name, "{%s}" % labels if labels else "", format_value(series[key], fmt)))
    return "".join(out)


# =============================================================================
# slurm_jobs.prom (v3.3's job-to-node mapping)
# =============================================================================
def node_addresses(records):
    """Node name -> its address, from scontrol's node records."""
    out = {}
    for rec in records:
        if isinstance(rec, dict) and isinstance(rec.get("name"), str) and isinstance(rec.get("address"), str):
            out.setdefault(rec["name"], rec["address"])
    return out


def render_job_nodes(jobs, addresses):
    """slurm_jobs.prom as v3.3's job-to-node collector wrote it: its HELP and
    TYPE lines, and one slurm_job_node series per job and node, with the
    labels jobid, nodename, node_addr, user, jobname and state in that order.
    Jobs without nodes are left out. Unlike v3.3, label values are escaped."""
    out = [JOBS_HEADER]
    for job in jobs:
        if not isinstance(job, dict):
            continue
        job_id = slurm_int(job.get("job_id"), 1)
        nodes = job_node_names(job)
        if job_id is None or not nodes:
            continue
        name = job.get("name")
        labels = [("jobid", "%d" % job_id), ("nodename", None), ("node_addr", None),
                  ("user", job_user(job) or ""),
                  ("jobname", name.replace('"', "")[:JOBNAME_MAX] if isinstance(name, str) else ""),
                  ("state", job_state_name(state_flags(job.get("job_state"))))]
        for node in nodes:
            labels[1] = ("nodename", node)
            labels[2] = ("node_addr", addresses.get(node, ""))
            out.append("slurm_job_node{%s} 1\n" % ",".join('%s="%s"' % (k, escape_label(v)) for k, v in labels))
    return "".join(out)


# =============================================================================
# Run sequence
# =============================================================================
def _summary(outcomes):
    """The INFO line of a run: each command's result and duration, and the
    counts of nodes and jobs."""
    parts = []
    for o in outcomes:
        text = "%s %s" % (o.name, "ok" if o.ok else o.code)
        if o.seconds is not None:
            text += " in %.3f s" % o.seconds
        parts.append(text)
    by_name = {o.name: o for o in outcomes}
    counts = []
    for name, key, what in (("scontrol", "nodes", "nodes"), ("squeue", "jobs", "jobs")):
        o = by_name.get(name)
        counts.append("%d %s" % (len(o.data[key]), what) if o is not None and o.ok else "%s unknown" % what)
    return "run done: %s; %s" % (", ".join(parts), ", ".join(counts))


def _execute(config, deps, dry_run):
    run = Run(config, deps)
    bin_dir, found_by, outcomes = run_commands(run)
    by_name = {o.name: o for o in outcomes}
    snapshot_text = render_exposition(build_families(config.metrics_source, outcomes))
    jobs_text = None
    if by_name["squeue"].ok:
        scontrol = by_name["scontrol"]
        addresses = node_addresses(scontrol.data["nodes"]) if scontrol.ok else {}
        jobs_text = render_job_nodes(by_name["squeue"].data["jobs"], addresses)
    exit_code = 0
    if dry_run:
        out = deps.stdout or sys.stdout
        out.write(snapshot_text)
        out.write(jobs_text or "")
        out.flush()
    else:
        doc = build_snapshot_document(round(run.taken_at, 3), config.platform, config.metrics_source,
                                      bin_dir, found_by, outcomes)
        writes = [(config.snapshot_dir, SNAPSHOT_FILE, SNAPSHOT_TMP, SNAPSHOT_MODE,
                   json.dumps(doc, separators=(",", ":")) + "\n")]
        if jobs_text is not None:
            writes.append((config.textfile_dir, JOBS_TEXTFILE, JOBS_TEXTFILE_TMP, TEXTFILE_MODE, jobs_text))
        writes.append((config.textfile_dir, SNAPSHOT_TEXTFILE, SNAPSHOT_TEXTFILE_TMP, TEXTFILE_MODE, snapshot_text))
        for directory, name, tmp_name, mode, text in writes:
            try:
                write_file_atomic(directory, name, tmp_name, text.encode("utf-8", "replace"), mode)
            except OSError as e:
                LOG.error("couldn't write %s: %s", os.path.join(directory, name), e)
                exit_code = 1
    LOG.info("%s", _summary(outcomes))
    return exit_code


def run_once(config, deps, dry_run=False):
    """One run. Returns the exit code (0 or 1)."""
    lock = None
    if not dry_run:
        lock = acquire_lock(config.snapshot_dir)
        if lock is None:
            LOG.info("another run holds the lock: nothing to do")
            return 0
    try:
        return _execute(config, deps, dry_run)
    finally:
        release_lock(lock)


def setup_logging(debug, stream):
    for h in list(LOG.handlers):
        if getattr(h, "slurm_snapshot", False):
            LOG.removeHandler(h)
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    handler.slurm_snapshot = True
    LOG.addHandler(handler)
    LOG.setLevel(logging.DEBUG if debug else logging.INFO)
    LOG.propagate = False


def main(argv=None, environ=None, deps=None):
    parser = argparse.ArgumentParser(
        prog="slurm-snapshot",
        description="Run the Slurm commands of the monitoring stack once and write their snapshot.")
    parser.add_argument("--dry-run", action="store_true",
                        help="run the Slurm commands and print both textfiles; take no lock and write nothing")
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 2
    environ = os.environ if environ is None else environ
    deps = deps or Deps()
    if deps.environ is None:
        deps.environ = dict(environ)
    setup_logging(environ.get("SLURM_SNAPSHOT_DEBUG") == "1", deps.stderr or sys.stderr)
    try:
        config = load_config(environ)
        check_private_dir(config.snapshot_dir, deps.owner_uid)
        check_private_dir(config.textfile_dir, deps.owner_uid)
    except ConfigError as e:
        LOG.error("invalid configuration: %s", e)
        return 2
    try:
        return run_once(config, deps, dry_run=args.dry_run)
    except Exception:
        LOG.exception("unexpected error")
        return 1


if __name__ == "__main__":
    sys.exit(main())
