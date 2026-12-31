# Slurm metrics on ParallelCluster and AWS PCS

On an AWS ParallelCluster head node or an AWS PCS login node, the Slurm
dashboards get their data from these sources:

- **Slurm's native metrics.** slurmctld serves them itself, over HTTP, when
  `MetricsType=metrics/openmetrics` is set (Slurm 25.11 and later). On
  ParallelCluster, Prometheus scrapes them at `127.0.0.1:6820/metrics/*`; 6820
  is the first port of ParallelCluster's `SlurmctldPort` range, 6820-6829.
  AWS PCS clusters use the same endpoints, on port 6817 of the PCS
  slurmctld.
- **The Slurm exporter**,
  [rivosinc/prometheus-slurm-exporter](https://github.com/rivosinc/prometheus-slurm-exporter)
  1.8.0, on ParallelCluster only. It runs on the head node as
  `slurm_exporter.service`, on 127.0.0.1:9092, and reads `sinfo`, `squeue`
  and `sdiag`. On 2026-04-30 a maintainer wrote that it's probably time to
  sunset the project, and that slurmctld's native metrics should be the
  preferred method
  ([rivosinc/prometheus-slurm-exporter#132](https://github.com/rivosinc/prometheus-slurm-exporter/issues/132)).
- **The Slurm snapshot**, on every head and login node. Once a minute,
  `slurm-snapshot` runs `scontrol show nodes`, `squeue` and `sdiag`, and
  writes what native metrics lack: pending jobs per reason, RPC statistics,
  CPU load per partition, memory per user and per account, each node's
  state as `sinfo` shows it, and the cluster's CPUs with each node counted
  once. It also writes the job-to-node mapping and the Slurm data of the
  cost collector. See [The Slurm snapshot](#the-slurm-snapshot).

On ParallelCluster, the installer uses native metrics when slurmctld serves
them, and the Slurm exporter otherwise. A head node uses one of the two at a
time: on the native path the exporter isn't installed. AWS PCS always uses
native metrics.

Native metrics add the counts of completed and failed jobs, which read 0
with the exporter. The panels they can't feed get their data from the Slurm
snapshot, on AWS PCS and on ParallelCluster with native metrics. See
[What changes on the native path](#what-changes-on-the-native-path).

- [Requirements](#requirements)
- [Enable native metrics](#enable-native-metrics)
- [How the installer chooses](#how-the-installer-chooses)
- [Check which source a head node uses](#check-which-source-a-head-node-uses)
- [Switch back to the Slurm exporter](#switch-back-to-the-slurm-exporter)
- [The Slurm snapshot](#the-slurm-snapshot)
- [What changes on the native path](#what-changes-on-the-native-path)
- [Security](#security)
- [Cost](#cost)

## Requirements

- **ParallelCluster 3.15 or later**, which ship Slurm 25.11. Validated with
  Amazon Linux 2023, Ubuntu 24.04 and RHEL 9 head nodes on ParallelCluster
  3.16.3 (Slurm 25.11.8), and with v3.6 after its release on ParallelCluster
  3.16.4 (Slurm 25.11.9), there also with Ubuntu 22.04 through
  [the switch](#enable-native-metrics), and with v3.6.2 on an arm64 head
  node with Amazon Linux 2023: the notes of v3.6.2 in
  [CHANGELOG.md](../CHANGELOG.md) say what ran. Not validated:
  ParallelCluster 3.15, a cluster created with `MetricsType` on Ubuntu
  22.04, clusters with Slurm accounting or memory-based scheduling, and
  large clusters.
- **Amazon Linux 2023 on ParallelCluster 3.15** may serve no HTTP at all.
  ParallelCluster 3.16.0 fixed the dynamic linker's discovery of the
  http-parser library on Amazon Linux 2023, which slurmctld's HTTP listener
  needs. Without it, the installer uses the Slurm exporter.
- **Never set `MetricsType` on ParallelCluster 3.14.** It ships Slurm 24.11,
  which has no `MetricsType` key: an unknown key is a parsing error in
  slurm.conf, and slurmctld doesn't start.
- **`PrivateData` stays at ParallelCluster's default**, `PrivateData=cloud`,
  which Slurm 25.11 reads as no restriction. With any real value, such as
  `PrivateData=jobs`, slurmctld answers the metrics endpoints with HTTP 401
  for every user, root included, and the installer uses the Slurm exporter.
  Slurm 25.11.8 has no setting that exempts the metrics, and no change of
  25.11.9, which ParallelCluster 3.16.4 ships, touches `PrivateData` or the
  metrics endpoints.
- **HTTP stays enabled.** `CommunicationParameters=disable_http` turns the
  endpoints off.
- If the cluster config sets `CustomSlurmSettingsIncludeFile` instead of
  `CustomSlurmSettings`, add the line `MetricsType=metrics/openmetrics` to
  that file.

## Enable native metrics

Add `MetricsType` to the cluster config:

```yaml
Scheduling:
  Scheduler: slurm
  SlurmSettings:
    CustomSlurmSettings:
      - MetricsType: metrics/openmetrics
```

A new cluster uses native metrics from its creation.

On a running cluster:

1. Update the cluster with the new config:

   ```bash
   pcluster update-cluster --cluster-name <cluster-name> --cluster-configuration <config.yaml>
   ```

   In tests on ParallelCluster 3.16.3 and 3.16.4, the update needed no
   compute fleet stop: slurmctld restarted, and running and suspended jobs
   kept running.
2. Re-run the installer on the head node. `pcluster update-cluster` doesn't
   run it, so until then the head node keeps its Slurm exporter:

   ```bash
   sudo bash /opt/aws-parallelcluster-monitoring/installer/install.sh
   ```

   Re-running `post-install.sh` with a version, as for an upgrade, works too.

   For 5 minutes after the switch, Prometheus still returns the last samples
   of the `slurm_exporter` scrape job: Total Nodes and the other node and
   CPU counts read double, and the pending-reason, RPC, CPU Load and memory
   panels can show the exporter's last values next to the snapshot's. CPUs
   Allocated, CPUs Idle and CPU Allocation don't read double: they read
   `cluster:slurm_cpus:sum`, which records from one source at a time.

## How the installer chooses

On every run on a ParallelCluster head node, the installer requests
`http://127.0.0.1:6820/metrics/jobs` and chooses the source from the response:

| Response | Meaning | Source |
|---|---|---|
| HTTP 200, with the `slurm_jobs` series | slurmctld serves native metrics | native |
| HTTP 200, empty | `MetricsType` isn't set | Slurm exporter |
| HTTP 401 | `PrivateData` is set | Slurm exporter |
| No HTTP response in 6 tries, 5 s apart | Slurm older than 25.11 (ParallelCluster 3.14), `CommunicationParameters=disable_http`, the http-parser library missing (Amazon Linux 2023 on ParallelCluster 3.15), or a changed `SlurmctldPort` | Slurm exporter |

Any other response also selects the Slurm exporter. The request tests what
Prometheus will scrape, so it needs no version check and no parsing of
slurm.conf.

- **Native:** the installer writes the five native scrape jobs into
  Prometheus's configuration. It stops and disables `slurm_exporter.service`,
  and deletes its unit and `/usr/bin/prometheus-slurm-exporter`, if they
  exist.
- **Slurm exporter:** the installer writes the `slurm_exporter` scrape job
  and installs the exporter, as in earlier releases, with the SHA-256 check
  of its release tarball.

The installer also writes the source into
`/etc/aws-parallelcluster-monitoring/slurm-snapshot.env`
(`SLURM_METRICS_SOURCE=native` or `exporter`), and the Slurm snapshot
applies it at its next run, within a minute.

The Slurm scrape jobs sit between the lines `  # BEGIN slurm_metrics` and
`  # END slurm_metrics` of
`/opt/aws-parallelcluster-monitoring/prometheus/prometheus.yml`. Every run
replaces those lines with `prometheus/scrape-slurm-native.yml` or
`prometheus/scrape-slurm-exporter.yml`, so edits between them last only until
the next run. A `prometheus.yml` without both lines, for example one you
maintain yourself, keeps its Slurm jobs: the installer logs a warning and
uses the Slurm exporter.

The installer chooses only when it runs: at cluster creation, at a re-run and
at an upgrade. A running head node doesn't switch when `MetricsType` changes.

## Check which source a head node uses

On the head node:

- The install log names the source and the reason of the last
  `post-install.sh` run, at cluster creation or at an upgrade:

  ```bash
  sudo grep 'Slurm metrics source' /var/log/parallelcluster-monitoring-install.log
  ```

  ```
  [monitoring-install] Slurm metrics source: native (slurmctld serves them on 127.0.0.1:6820)
  ```

  A re-run of `install.sh` prints the same line in its own output, and
  doesn't write the install log. After such a re-run, the install log still
  names the source of the last `post-install.sh` run, so use the two checks
  below.

- `systemctl status slurm_exporter` reports that the unit can't be found on
  the native path, and that it is active on the Slurm exporter path.
- Prometheus's scrape jobs:

  ```bash
  curl -s http://127.0.0.1:9090/api/v1/targets | jq -r '.data.activeTargets[] | "\(.labels.job) \(.scrapeUrl) \(.health)"' | grep slurm
  ```

  On the native path, the jobs are `slurm_openmetrics`,
  `slurm_openmetrics_jobs`, `slurm_openmetrics_partitions`,
  `slurm_openmetrics_scheduler` and `slurm_openmetrics_jobs_users_accts`, on
  `127.0.0.1:6820`. On the Slurm exporter path, the job is `slurm_exporter`,
  on `127.0.0.1:9092`. Up to v3.4.3 the scrape URLs named `localhost`. The
  series' `instance` label is still `localhost:6820` or `localhost:9092`.

## Switch back to the Slurm exporter

Remove `MetricsType` from the cluster config, run `pcluster update-cluster`,
then re-run the installer as in [Enable native metrics](#enable-native-metrics).
The installer installs the Slurm exporter again.

Until the re-run, the head node keeps its native scrape jobs, and they get no
data. Without `MetricsType`, slurmctld still answers every endpoint with HTTP
200 and an empty body, so Prometheus marks the targets up, stores no samples,
and the Slurm panels that native metrics feed read 0 or show no data.
`scrape_samples_scraped{job=~"slurm_openmetrics.*", job!="slurm_openmetrics_jobs_users_accts"} == 0`
shows this state. It leaves out the job `slurm_openmetrics_jobs_users_accts`,
whose endpoint is also empty when the cluster has no jobs. The Slurm
snapshot keeps feeding its panels until the re-run.
After the re-run nothing reads double. The node counts read 0 for a
moment instead: in our tests of v3.4.3, Total Nodes read 0 for 35 seconds,
until Prometheus's first scrape of the Slurm exporter. Since v3.4.2 the
installer reloads Prometheus, where earlier releases restarted it. After a
reload, Prometheus ends a series as soon as a target that it still scrapes
no longer serves it. The snapshot stops exporting its node counts once the
Slurm exporter is back, so in that test they were gone within half a
minute of the re-run. The scrape jobs of native metrics, which the re-run
removes, keep their own series longer: in the same test their `up` series
stayed for 4 to 5 minutes, and until they are gone the expression above
can still list these jobs. The upgrade to v3.4, whose installer still
restarted Prometheus, could show v3.3's series next to the snapshot's for
up to 5 minutes, on AWS PCS and on ParallelCluster with native metrics.
CPUs Allocated, CPUs Idle and CPU Allocation are not affected: they read
`cluster:slurm_cpus:sum`, which records from one source at a time.

To keep the Slurm exporter on a cluster, don't set `MetricsType`.

## The Slurm snapshot

### What runs, and where

`slurm-snapshot.timer` runs `/usr/local/bin/slurm-snapshot` (the source is
`cost/slurm_snapshot.py`) as root, as a oneshot service, every 60 s and
30 s after boot. It runs on every ParallelCluster head node and every AWS
PCS login node that runs the monitoring stack, and it is the only part of
the stack that runs Slurm commands.

Each run finds the Slurm client: `/opt/slurm/bin` on ParallelCluster. On AWS
PCS, it tries the symlink `/etc/aws/pcs/scheduler/slurm`, then the tree of
the cluster's Slurm version, which the cost collector caches, then the only
tree under `/opt/aws/pcs/scheduler`. On both platforms, `PATH` comes last.
The directory needs executable `squeue` and `scontrol`. To use another
directory, set `SLURM_SNAPSHOT_BIN_DIR` in a drop-in of
`slurm-snapshot.service`.

Then it runs each of these once, in this order, with a 30 s timeout:

1. `scontrol show nodes --json`, the node query. `sinfo` never runs;
2. `squeue --json`, with `SLURM_BITSTR_LEN=0`, so that a pending job array
   lists every task;
3. `sdiag --json`, only on AWS PCS and on ParallelCluster with native
   metrics. On a head node with the Slurm exporter, the exporter runs its
   own `sdiag`, and the snapshot skips it.

A failed command fails only its own data. The other commands still run.

The installer writes the configuration to
`/etc/aws-parallelcluster-monitoring/slurm-snapshot.env` (0644):
`PLATFORM` (`parallelcluster` or `pcs`) and `SLURM_METRICS_SOURCE`, which is
`native` on AWS PCS and the source that the installer chose on
ParallelCluster.

### Files

| File | Owner and mode | What it holds |
|---|---|---|
| `/var/lib/aws-parallelcluster-monitoring/slurm-snapshot/` | root:root 0700 | The directory of `snapshot.json` and of the run lock, `.lock`. |
| `/var/lib/aws-parallelcluster-monitoring/slurm-snapshot/snapshot.json` | root:root 0600 | When the run started, the Slurm client it used, each command's result code, message and duration, the document that `scontrol show nodes --json` printed, and the document that `squeue --json` printed, reduced to the jobs that hold resources (RUNNING, CONFIGURING or COMPLETING). The cost collector reads it. `sdiag`'s output isn't stored. |
| `/var/lib/prometheus/node-exporter/slurm_jobs.prom` | root:root 0644 | The job-to-node mapping, `slurm_job_node{jobid,nodename,node_addr,user,jobname,state} 1`, with the series and labels of v3.3. Compute Node List's Jobs and Users columns and its table Jobs on compute nodes read it, while it is less than 150 s old. Left as it is when `squeue` fails. |
| `/var/lib/prometheus/node-exporter/slurm_snapshot.prom` | root:root 0644 | The `slurm_snapshot_*` series below. |

Each file is written under a temporary name in the same directory, which
doesn't end in `.prom`, then fsynced and renamed, so a reader sees one whole
run or the previous one. The textfile directory stays root:root 0755, and the
program refuses to write, with exit status 2, when either directory isn't
owned by root or is writable by group or others.

### Series

Every family is a gauge. A family without a series is left out, with its
HELP and TYPE lines, and the families of a command that failed are absent
rather than 0.

| Family | Labels | From | Written |
|---|---|---|---|
| `slurm_snapshot_command_ok` | `command` | each command | always: 1 when the command succeeded, 0 when it failed |
| `slurm_snapshot_command_duration_seconds` | `command` | each command | always, for the commands that ran: their wall time |
| `slurm_snapshot_nodes` | `state` | `scontrol` | native: the nodes in at least one partition, each once, by `sinfo` state |
| `slurm_snapshot_cpus` | `state` (`allocated`, `idle`, `other`, `total`) | `scontrol` | native: the cluster's CPUs as `sinfo`'s CPUS(A/I/O/T) counts them, each node once. All four states are always present |
| `slurm_snapshot_node_cpus` | `state` | `scontrol` | native: the CPUs of the nodes in each `sinfo` state, each node once |
| `slurm_snapshot_partition_nodes` | `partition`, `state` | `scontrol` | native: the nodes of each partition by state |
| `slurm_snapshot_partition_node_cpus` | `partition`, `state` | `scontrol` | native: the CPUs of those nodes |
| `slurm_snapshot_partition_cpus` | `partition`, `state` (`allocated`, `idle`, `other`, `total`) | `scontrol` | native: `sinfo`'s CPUS(A/I/O/T) per partition |
| `slurm_snapshot_partition_cpu_load` | `partition` | `scontrol` | native: the sum of the nodes' CPU load |
| `slurm_snapshot_pending_jobs` | `reason` | `squeue` | native: pending jobs per pending reason; each task of a pending job array counts |
| `slurm_snapshot_user_memory_bytes` | `username` | `squeue` | native: the memory of the user's RUNNING jobs |
| `slurm_snapshot_account_memory_bytes` | `account` (none for jobs without an account) | `squeue` | native: the same per account |
| `slurm_snapshot_rpc_type_count`, `slurm_snapshot_rpc_type_avg_time_microseconds`, `slurm_snapshot_rpc_type_total_time_microseconds` | `type` | `sdiag` | native: `sdiag`'s RPC statistics by message type |
| `slurm_snapshot_rpc_user_count`, `slurm_snapshot_rpc_user_total_time_microseconds` | `user` | `sdiag` | native: `sdiag`'s RPC statistics by user |

"Native" means `SLURM_METRICS_SOURCE=native`: AWS PCS, and ParallelCluster
with native metrics. On a head node with the Slurm exporter, the snapshot
writes only the two `slurm_snapshot_command_*` families.

A job's memory is the `mem` of its allocated TRES, or of its requested TRES
when the allocated TRES have none, as under `CR_CPU`, where Slurm doesn't
schedule memory. K, M, G, T and P are powers of 1024, and a bare number is
megabytes.

The series stay bounded on large clusters:
- no series per node or per job: nodes are summed by partition and state,
  and the two cluster-wide CPU families have 4 series and one per node
  state, whatever the cluster's size;
- one series per pending reason that has pending jobs. The reason is
  Slurm's fixed set, so node lists never become labels;
- per user with RPCs, at most 100 label values: the 99 users with the most
  RPCs, and the rest summed into `user="(other)"`;
- per user and per account with running jobs, at most 500 label values
  each: the 499 largest, and the rest summed into `(other)`;
- label values are cut to 128 characters and escaped.

With 20 partitions and 500 users, that is about 1,500 series. For comparison,
`/metrics/jobs-users-accts` serves 29 series per user and per account.

### Which panels it feeds

On AWS PCS and on ParallelCluster with native metrics, the recording rules
in [`prometheus/rules/pcs-compat.yml`](../prometheus/rules/pcs-compat.yml)
record the names that the dashboards query from the snapshot's series:

| Panels | Recorded series |
|---|---|
| Slurm Detail **Pending Jobs by Reason** and **Top Pending Reasons (now)** | `slurm_pending_reason_total` |
| Slurm Detail **Top RPC Message Types (avg time)** | `slurm_rpc_msg_type_avg_time`, `slurm_rpc_msg_type_count`, `slurm_rpc_msg_type_total_time` |
| Slurm Detail **Top Users by RPC Count** | `slurm_rpc_user_count`, `slurm_rpc_user_total_time` |
| The **CPU Load** column of Slurm Detail **Partitions** | `slurm_partition_cpu_load` |
| The memory columns of Slurm Detail **Top Users** and **Top Accounts** (Mem Alloc (B)) and **Account Usage** (Mem Used (B)) | `slurm_user_mem_alloc`, `slurm_account_job_state_mem_alloc`, with `state="RUNNING"` |
| Total Nodes, Nodes Allocated, Nodes Idle, Powered down, Nodes Down/Drain, Reserved/other, Node States and Idle node-hours (last 24h), and the node and CPU columns of Partitions and Top partitions | `slurm_node_count_per_state`, `slurm_partition_node_count`, `slurm_partition_alloc_cpus`, `slurm_partition_idle_cpus` |
| CPUs Allocated, CPUs Idle, CPU Allocation and Idle CPU-hours (last 24h) | `cluster:slurm_cpus:sum`, from `slurm_snapshot_cpus` and `slurm_snapshot_node_cpus` |
| **Slurm data** on Cluster Summary and Slurm Detail | `cluster:slurm_source:up` |
| The Jobs and Users columns of Compute Node List, and its table **Jobs on compute nodes** | `slurm_job_node`, while `slurm_snapshot:jobs_fresh` is present |

The rules read the `slurm_snapshot_*` series only from the monitoring node's
own node_exporter (job `ec2_instances` on ParallelCluster, `login_node` on
AWS PCS, with `instance_name="HeadNode"`), and only while
`slurm_snapshot.prom` was written in the last 150 s, by its
`node_textfile_mtime_seconds`. The node-state rules also need node data,
which the snapshot lacks when its last `scontrol` failed. Of the dashboard
queries, v3.4 changes only the second query of each RPC table: Top RPC
Message Types (avg time) shows the counts of the 15 message types with the
highest average time, and Top Users by RPC Count the total times of the 15
users with the most RPCs, so every row has both values. Partitions and the
two RPC tables drop the `__name__`, `instance` and `job` fields before they
merge their queries, so each shows one row per partition, message type or
user, on every path.

On ParallelCluster head nodes with the Slurm exporter, the exporter feeds
these panels, as before, and these rules record nothing from the snapshot.
The last three rows hold there too, with the exporter's series as the source
of the first two: see [The cluster-wide rules](#the-cluster-wide-rules).

On both paths, the snapshot writes the job-to-node mapping
(`slurm_jobs.prom`) and the cost collector's `snapshot.json`.

### Node states

The snapshot gives each node the state that `sinfo` prints for it (`%t`,
Slurm's compact state, such as `idle`, `mix`, `drng`, `idle~` or `drain*`),
computed from the node's state flags in the JSON. The CPUs are `sinfo`'s
CPUS(A/I/O/T): allocated is the node's allocated CPUs, and its free CPUs
count as other when the node is drained, draining or down, and as idle
otherwise. The `idle~` CPUs are the CPUs of the `idle~` nodes.

- The seven states of v3.2's rules, `idle`, `idle~`, `alloc`, `mix`, `drng`,
  `down` and `drain`, are always present, with 0 when no node has them.
  Other compact states, such as `down~`, `drain~`, `drain*` or `comp`, have
  a series when a node has them.
- Total Nodes and the other cluster-wide node counts count each node once,
  also when it belongs to several partitions. Each partition counts it too.
- CPUs Allocated, CPUs Idle, CPU Allocation and Idle CPU-hours (last 24h)
  count each node once too. They read `slurm_snapshot_cpus`, the cluster's
  CPUs with each node counted once, and with the Slurm exporter the
  exporter's own totals. Up to v3.4.5 they summed the per-partition CPU
  series, so a node in several partitions counted once in each. Only the
  fallback on Slurm's per-partition counts still does (see below).
- CPUs Idle and Idle CPU-hours (last 24h) leave out the CPUs of powered-down
  nodes (`idle~`), which have no instance: `slurm_snapshot_node_cpus` holds
  them.
- Nodes without a partition, such as AWS PCS login nodes, and nodes in the
  FUTURE state are left out, as `sinfo` leaves them out by default.
- The series have no `job`, `instance` or `slurm_endpoint` label.

Cluster Summary and the Partitions table of Slurm Detail put every compact
state in one of five buckets, so the buckets add up to Total Nodes, on every
path:

| Bucket | `sinfo` states, each with its flags such as `*` |
|---|---|
| Nodes Allocated (Nodes Busy in Partitions) | `alloc`, `mix`, `comp`, `boot` |
| Nodes Idle | `idle`, `plnd`, without `idle~` |
| Powered down | `idle~`: dynamic nodes without an instance |
| Nodes Down/Drain | `down`, `drain`, `drng`, `fail`, `failg`, `inval`, `unk`, so `down~` and `drain~` too |
| Reserved/other | every other state, such as `resv`, `maint` and `block` |

Up to v3.4.5, powered-down nodes counted as idle, and reserved, maintenance
and failing nodes counted in Total Nodes only or as busy.

While the snapshot is unavailable, the rules fall back to v3.2's rules on
Slurm's per-partition counts, and the approximations under
[Panels](#panels) apply. The snapshot is unavailable when no
`slurm_snapshot.prom` was written in the last 150 s, or when its last
`scontrol` failed. The panels keep data rather than going empty. At every
rule evaluation exactly one of the two sources records, so a switch between
them neither double counts nor leaves a gap.

### The cluster-wide rules

Three rules of `pcs-compat.yml` record on every path, the Slurm exporter's
included. The dashboards read `cluster:slurm_cpus:sum` and
`cluster:slurm_source:up` with `{job=""}`.

| Rule | What it holds | Slurm snapshot available | Native metrics, snapshot unavailable | Slurm exporter |
|---|---|---|---|---|
| `cluster:slurm_cpus:sum{state="allocated"}` | The CPUs allocated to jobs | `slurm_snapshot_cpus{state="allocated"}` | The sum of `slurm_partition_nodes_cpus_alloc` over the partitions | `slurm_cpus_total` minus `slurm_cpus_idle`, minus the CPUs of down and drained nodes in `slurm_cpus_per_state` |
| `cluster:slurm_cpus:sum{state="idle"}` | The idle CPUs of the nodes that have an instance | `slurm_snapshot_cpus{state="idle"}` minus `slurm_snapshot_node_cpus{state="idle~"}` | The sum of `slurm_partition_nodes_cpus_idle` over the partitions, minus the estimated CPUs of powered-down nodes | `slurm_cpus_idle` minus `slurm_cpus_per_state{state="idle~"}` |
| `cluster:slurm_source:up` | 1 while a Slurm source supplies data. It has no series otherwise | The snapshot is less than 150 s old and holds node data | One of the native endpoints answered the last scrape | The exporter's last scrape held `slurm_cpus_total` |
| `slurm_backfill_cycles_total` | `sdiag`'s count of backfill cycles, under a counter's name | `slurm_bf_cycle_cnt` | `slurm_bf_cycle_cnt` | `slurm_backfill_cycle_counter` |

- **Each node counts once** in `cluster:slurm_cpus:sum`, on the snapshot
  and with the Slurm exporter. On the fallback, a node in several
  partitions counts once in each.
- **With the Slurm exporter, the free CPUs of a draining node (`drng`) count
  as allocated,** because the exporter gives no figure for them.
- **`cluster:slurm_source:up` drives the Slurm data stat** of Cluster Summary
  and Slurm Detail, which reads Current or Missing, and no other panel.
  With the Slurm exporter, a stopped exporter and an exporter that can't
  reach slurmctld both read Missing.
- **`slurm_snapshot:jobs_fresh`** is a fourth rule: it is present while
  `slurm_jobs.prom` was written in the last 150 s. Compute Node List shows
  its job counts and its job table only then, so a failing `squeue` empties
  them instead of leaving old jobs.

### When a stat reads 0, and when "No data"

A Slurm stat of Cluster Summary or Slurm Detail reads "No data" when its
query has no result. Up to v3.4.5 it read 0 then, so a Slurm source that was
down looked like an empty cluster. A count can have no series when nothing
is counted, such as the Slurm exporter's jobs in a state that no job has, or
the nodes in a state that no node has. So the queries of these stats fill an
empty result with 0, and only while the source of the stat's own figure
answered:

| Panels | Read 0 for an empty result only while |
|---|---|
| Cluster Summary **Nodes Allocated**, **Nodes Idle**, **Powered down**, **Nodes Down/Drain** and **Reserved/other** | **Total Nodes** has a value |
| Cluster Summary **Jobs Running**, **Jobs Pending**, **Jobs Completed**, **Jobs Failed** and **Jobs Over Time**, and Slurm Detail **Total Pending Now**, **Total Running Now**, **Failed (recent)** and **Suspended** | slurmctld's jobs endpoint answered Prometheus's last scrape (`up{job="slurm_openmetrics_jobs"} == 1`), or the Slurm exporter's last scrape held `slurm_cpus_total` |
| Slurm Detail **Controller Threads**, **DBD Agent Queue**, **Backfill cycles (since sdiag's reset)** and **Last Backfill Depth** | slurmctld's scheduler endpoint answered Prometheus's last scrape (`up{job="slurm_openmetrics_scheduler"} == 1`), or the Slurm exporter's last scrape held `slurm_cpus_total` |

Total Nodes, CPUs Allocated and CPUs Idle have no fill.

`cluster:slurm_source:up` is no part of these queries: it says that some
source supplies data, not which one, and it is a rule, which Prometheus
evaluates every 30 s. So a stat can read "No data" while Slurm data reads
Current, and Slurm data does not always switch with the stats:

- **slurmctld stops, on AWS PCS or on ParallelCluster with native metrics.**
  Each of its endpoints fails at Prometheus's next scrape of it, which comes
  within about a minute for the jobs and the scheduler endpoints. The job
  and scheduler stats read "No data" from then on. The Slurm snapshot keeps
  the node and CPU stats at their last figures, and Slurm data at Current,
  until it is 150 s old or its next run ends without node data: for up to
  about 3 minutes after the stop. Then every Slurm stat reads "No data".
  Slurm data reads Missing at the same evaluation of the rules, unless one
  of slurmctld's endpoints still answered its last scrape: then it follows
  at the next evaluation after that endpoint failed, up to about a minute
  later, because one endpoint is scraped every 2 minutes. After the start,
  each stat shows its figure again once its own source answers, and Slurm
  data reads Current at the next evaluation of the rules, up to 30 s after
  the first stat is back.
- **The Slurm exporter stops, or can't reach slurmctld.** The node, job and
  scheduler stats read "No data" from Prometheus's next scrape of the
  exporter. CPUs Allocated, CPUs Idle and Slurm data follow at the next
  evaluation of the rules, up to 30 s later. After the start it is the same
  order: the node, job and scheduler stats show their figures from
  Prometheus's next scrape of the exporter, and CPUs Allocated, CPUs Idle
  and Slurm data follow up to 30 s later.

The four scheduler stats read slurmctld's own series
(`slurm_server_thread_cnt`, `slurm_slurmdbd_queue_size`, `slurm_bf_cycle_cnt`
and `slurm_bf_last_depth`), or the Slurm exporter's. They don't read the
names that the rules record from slurmctld's series: a record appears up to
30 s after the scrape, and a stat that filled that gap would read 0 for as
long after slurmctld starts again.

### How often the stack queries Slurm

Calls per minute on one monitoring node:

| Path | Release | `squeue` | Node query (`sinfo`, or `scontrol show nodes`) | `sdiag` | Native endpoints |
|---|---|---|---|---|---|
| AWS PCS, and ParallelCluster with native metrics | v3.3 | 3: job-to-node 2, cost 1 | 3: job-to-node `sinfo` 2, cost `scontrol` 1 | 0 | nodes 2, partitions 2, jobs 2, scheduler 2, users-accts 0.5 |
| same | v3.4 | 1: snapshot | 1: snapshot `scontrol`; `sinfo` 0 | 1: snapshot | nodes 1, partitions 1, jobs 1, scheduler 1, users-accts 0.5 |
| ParallelCluster with the Slurm exporter | v3.3 | 5: job-to-node 2, cost 1, exporter 2 | 5: job-to-node `sinfo` 2, exporter `sinfo` 2, cost `scontrol` 1 | 2: exporter | none |
| same | v3.4 | 2: snapshot 1, exporter 1 | 2: snapshot `scontrol` 1, exporter `sinfo` 1 | 1: exporter | none |

v3.3's job-to-node collector also ran one client-side
`scontrol show hostnames` per job with nodes, every 30 s. That call doesn't
contact slurmctld, and v3.4 doesn't run it.

What the calls cost slurmctld, from the Slurm 25.11.8 source:
- `squeue` sends REQUEST_JOB_INFO and packs every job under the job read
  lock.
- `sinfo` and `scontrol show nodes` each send REQUEST_NODE_INFO, which takes
  the node write lock and recomputes node allocation, then packs every node.
  Both also send REQUEST_PARTITION_INFO.
- `sdiag` sends REQUEST_STATS_INFO, which takes no lock.
- `/metrics/nodes` takes the node write lock with the same recompute, and
  `/metrics/partitions` the job read, node write and partition read locks
  together. `/metrics/jobs` and `/metrics/jobs-users-accts` take the job
  read lock, and `/metrics/scheduler` none. The endpoints don't pack the
  tables, so a scrape costs less than a `squeue` or `sinfo`.

On a head node with the Slurm exporter, `squeue` and the node query run
twice a minute: once for the snapshot and once for the exporter. The
exporter fetches fresh data on a scrape when its cache is older than 10 s,
and runs `sdiag` on every scrape, so with Prometheus's 60 s scrapes it runs
each once a minute. Native metrics remove the exporter and its calls.

### Troubleshooting

```bash
systemctl status slurm-snapshot.timer slurm-snapshot.service
sudo journalctl -u slurm-snapshot --since "-15min"
sudo jq .commands /var/lib/aws-parallelcluster-monitoring/slurm-snapshot/snapshot.json
```

Each run logs one line such as
`run done: scontrol ok in 0.214 s, squeue ok in 0.402 s, sdiag ok in 0.031 s; 7 nodes, 8 jobs`,
and one WARNING per failed command, such as
`squeue failed: SlurmCommandFailed: …`.

In Prometheus, `slurm_snapshot_command_ok == 0` shows the commands that
failed in the last run, and
`time() - node_textfile_mtime_seconds{file=~".*/slurm_snapshot\\.prom"}`
the age of the file.

`.commands` in `snapshot.json` holds each command's `argv`, `code`, `message`
and `seconds`. `code` is `null` when the command succeeded, or one of:

| Code | Meaning | What to do |
|---|---|---|
| `SlurmNotFound` | No directory with executable `squeue` and `scontrol`, or the command can't be run. | On ParallelCluster, check `/opt/slurm/bin`. On AWS PCS, check the `/etc/aws/pcs/scheduler/slurm` symlink. |
| `Timeout` | The command didn't finish in 30 s and was killed. | Check slurmctld's load and responsiveness. |
| `SlurmCommandFailed` | A non-zero exit, or errors in the JSON. | Run the command in `argv` as root and check that slurmctld answers. |
| `SlurmJsonInvalid` | The output wasn't the JSON object that the snapshot expects. | Report it with your Slurm version. |

The program exits with 0 when it wrote its files, failed commands included,
or when another run holds the lock; with 1 when a file couldn't be written;
and with 2 when the configuration or a directory is invalid, with an ERROR
line that says why. Re-running the installer restores the env file and the
directories' owners and modes.

A dry run runs the commands and prints both textfiles. It takes no lock and
writes nothing:

```bash
sudo bash -c 'set -a; . /etc/aws-parallelcluster-monitoring/slurm-snapshot.env;
  exec /usr/local/bin/slurm-snapshot --dry-run'
```

For DEBUG logging, add `Environment=SLURM_SNAPSHOT_DEBUG=1` in a drop-in of
`slurm-snapshot.service`.

## What changes on the native path

### The service, the scrape jobs and the labels

- `slurm_exporter.service` and `/usr/bin/prometheus-slurm-exporter` are
  removed, and nothing listens on 127.0.0.1:9092.
- The `slurm_exporter` scrape job is replaced by five jobs on
  `127.0.0.1:6820`, each with the label `slurm_endpoint` and the `instance`
  label `localhost:6820`:
  `slurm_openmetrics` (`/metrics/nodes`), `slurm_openmetrics_jobs`,
  `slurm_openmetrics_partitions` and `slurm_openmetrics_scheduler`, every
  60 s, and `slurm_openmetrics_jobs_users_accts`, every 120 s. Series of the
  job `slurm_exporter` stop.
- The `partition` label holds the partition's name, such as `cpu`. In its
  node and CPU series, the Slurm exporter marks the default partition with
  `sinfo`'s `*`, as in `cpu*`.
- On a cluster without Slurm accounting, jobs have no account, and the
  per-account series have no `account` label. The Slurm exporter reports
  `account="(null)"`. The account column of the Top Accounts panel is then
  empty.

### Metric names

The recording rules in
[`prometheus/rules/pcs-compat.yml`](../prometheus/rules/pcs-compat.yml),
which AWS PCS uses too, record the Slurm exporter's names that the dashboards
query, from the native series and from the Slurm snapshot. Custom dashboards
and alerts on other exporter names must move to the native names. The table
lists every name the Slurm exporter exported in the validation, and the
series that replaces it. The equivalences were checked on the same cluster,
at the same moment, with both sources.

| Slurm exporter | Native path |
|---|---|
| `slurm_node_count_per_state`, `slurm_partition_node_count` | Recorded by the rules: from the Slurm snapshot, with each node's `sinfo` state, while it is available; otherwise from Slurm's per-partition counts, with the states `idle`, `idle~`, `alloc`, `mix`, `drng`, `down` and `drain` |
| `slurm_cpus_per_state` | Recorded by the rules, with the states `idle`, `alloc` and `idle~`: from the Slurm snapshot's `slurm_snapshot_cpus` and `slurm_snapshot_node_cpus` while it is available, with each node counted once, otherwise from Slurm's per-partition counts. `idle` and `alloc` are the free and allocated CPUs of all nodes; the Slurm exporter files each node's CPUs under the node's state |
| `slurm_partition_alloc_cpus`, `slurm_partition_idle_cpus` | Recorded by the rules: from the Slurm snapshot while it is available, otherwise from Slurm's per-partition counts |
| `slurm_pending_reason_total` | Recorded by the rules from the Slurm snapshot |
| `slurm_rpc_msg_type_avg_time`, `slurm_rpc_msg_type_count`, `slurm_rpc_msg_type_total_time`, `slurm_rpc_user_count`, `slurm_rpc_user_total_time` | Recorded by the rules from the Slurm snapshot, with times in microseconds, as `sdiag` shows them |
| `slurm_partition_cpu_load` | Recorded by the rules from the Slurm snapshot |
| `slurm_user_mem_alloc`, `slurm_account_job_state_mem_alloc` | Recorded by the rules from the Slurm snapshot, with `state="RUNNING"`, in bytes (powers of 1024). The Slurm exporter multiplies megabytes by 10^6 |
| `slurm_backfill_cycle_counter`, `slurm_backfill_last_depth`, `slurm_daemon_thread_count`, `slurm_dbd_agent_queue_size` | Recorded by the rules, from `slurm_bf_cycle_cnt`, `slurm_bf_last_depth`, `slurm_server_thread_cnt` and `slurm_slurmdbd_queue_size`. Backfill Cycles per Minute reads `slurm_backfill_cycles_total`, which the rules record from `slurm_bf_cycle_cnt` here and from `slurm_backfill_cycle_counter` with the Slurm exporter. Slurm Detail's four scheduler stats read the native series themselves: see [When a stat reads 0, and when "No data"](#when-a-stat-reads-0-and-when-no-data) |
| `slurm_user_state_total`, `slurm_user_cpu_alloc`, `slurm_account_job_state_total`, `slurm_account_job_state_cpu_alloc` | Recorded by the rules, with the job states `RUNNING` and `PENDING`, and `RUNNING` only for the CPUs |
| `slurm_partition_total_cpus` | `slurm_partition_cpus` |
| `slurm_partition_real_mem`, `slurm_partition_free_mem` | `slurm_partition_nodes_mem_tot`, `slurm_partition_nodes_mem_free`, in megabytes. The Slurm exporter reports the same figures multiplied by 10^6 |
| `slurm_cpus_total`, `slurm_cpus_idle` | `sum(slurm_node_cpus)`, `sum(slurm_node_cpus_idle)`. For the cluster's allocated and idle CPUs, read `cluster:slurm_cpus:sum`, which the rules record on both paths: with the Slurm exporter from these two series and `slurm_cpus_per_state` (see [The cluster-wide rules](#the-cluster-wide-rules)) |
| `slurm_mem_real`, `slurm_mem_free`, `slurm_mem_alloc` | `sum(slurm_node_memory_bytes)`, `sum(slurm_node_memory_free_bytes)`, `sum(slurm_node_memory_alloc_bytes)`. Slurm 25.11 reports megabytes in these series, despite the `_bytes` suffix |
| `slurm_backfill_cycle_count` (the total time of the backfill cycles, in µs), `slurm_backfill_last_depth_try_sched` | `slurm_bf_cycle_tot`, `slurm_bf_last_depth_try` |
| `slurm_partition_job_state_total{partition, state}` | One series per state, such as `slurm_partition_jobs_running{partition}` and `slurm_partition_jobs_pending{partition}` |
| `slurm_cpu_load`, `slurm_backfill_job_count`, `slurm_partition_weight`, `slurm_feature_cpu_alloc`, `slurm_feature_mem_alloc`, `slurm_feature_total` | No equivalent |
| `slurm_diag_scrape_duration`, `slurm_job_scrape_duration`, `slurm_node_scrape_duration`, `slurm_diag_scrape_error`, `slurm_node_scrape_error` | `scrape_duration_seconds` and `up` of the jobs `slurm_openmetrics.*` |

The native endpoints serve 252 metric names in Slurm 25.11.8, all gauges, and
the same names in 25.11.9. See
[Slurm's metrics documentation](https://slurm.schedmd.com/metrics.html).

### Panels

These panels read 0 with the Slurm exporter and show data on the native path:

- Cluster Summary: **Jobs Completed** and **Jobs Failed**;
- Slurm Detail: **Failed (recent)**.

The exporter has no count of completed or failed jobs. The other job panels
show data on both paths: Cluster Summary **Jobs Running**, **Jobs Pending**
and **Jobs Over Time**, and Slurm Detail **Total Pending Now**, **Total
Running Now** and **Suspended**. With the Slurm exporter they read its count
of jobs per user and state, `slurm_user_state_total`. Up to v3.4.5 they read
0 there.

Native metrics have no data for these, and the Slurm snapshot fills them
on the native path and on AWS PCS (see
[Which panels it feeds](#which-panels-it-feeds)):

- Slurm Detail **Pending Jobs by Reason** and **Top Pending Reasons (now)**,
  which count each task of a pending job array, as `squeue -r` does. They
  read "No pending jobs, or no Slurm data: see Slurm data" when nothing is
  pending, or when no snapshot with `squeue` data reached Prometheus in the
  last 150 s. The **Slurm data** stat at the top of the dashboard says
  whether a Slurm source supplies data;
- Slurm Detail **Top RPC Message Types (avg time)** and **Top Users by RPC
  Count**, with `sdiag`'s statistics since its last reset;
- the **CPU Load** column of the Slurm Detail **Partitions** table, the sum
  of the CPU load of the partition's nodes;
- the memory columns of the Slurm Detail **Top Users** and **Top Accounts**
  tables (Mem Alloc (B)) and of **Account Usage** (Mem Used (B)): the
  memory of the jobs that `squeue` shows as RUNNING.

The descriptions of these panels say where their data comes from. The Jobs
and Users columns of Compute Node List, and its table Jobs on compute nodes,
come from the Slurm snapshot's `slurm_jobs.prom`, on both paths.

**Account Usage** shows what each account uses now: the CPUs and the memory
of its running jobs, and the number of its running and pending jobs. It
doesn't show Slurm's account limits. Up to v3.4.5 the table was Account
Quota Utilization, with three limit columns that no source ever filled.

Other differences:

- **Completed and failed jobs.** slurmctld holds a job for `MinJobAge` after
  it ends, 300 s by default, and the native series count only the jobs it
  holds. Jobs Completed, Jobs Failed and Failed (recent) count the jobs that
  ended in the last few minutes.
- **Jobs waiting for their nodes.** A job whose nodes are still starting,
  such as a job on a ParallelCluster dynamic node that is powering up,
  counts as running in Jobs Running, Total Running Now, Jobs Over Time, Top
  Users and Top Accounts. `squeue` shows it as CONFIGURING. The memory
  columns of Top Users and Top Accounts count only RUNNING jobs, so such a
  job shows in Jobs Running before its memory shows.
- **Suspended jobs.** Their CPUs count as allocated in Top users (CPUs
  allocated) on Cluster Summary, and in Top Users, Top Accounts and Account
  Usage on Slurm Detail.
- **Controller Threads** reads 0 on an idle controller. With the Slurm
  exporter it reads 1, because the exporter's own sdiag request counts as a
  thread.
- **Node states.** While the Slurm snapshot is available, each node counts
  in the state that `sinfo` shows for it, and the CPUs are `sinfo`'s (see
  [Node states](#node-states)). While it is unavailable, Slurm's native
  series count nodes per partition and per state flag, not per node, so the
  rules derive the states that `sinfo` shows, and these cases stay
  approximate:
  - a drained node that is also down, in a partition with idle nodes,
    makes Nodes Idle read one low and Nodes Down/Drain one high;
  - a powered-down node that is also down or drained (`down~`, `drain~`), in
    a partition with powered-up idle nodes, moves one idle node to `idle~`,
    so Nodes Idle and Idle node-hours (last 24h) count one idle node too
    few, and Powered down counts one node too many;
  - draining nodes are taken out of `mix` before `alloc`, so Node States can
    split the busy nodes differently from `sinfo`; Nodes Allocated is exact;
  - the CPUs of powered-down nodes, which CPUs Idle and Idle CPU-hours
    (last 24h) leave out, are estimated from each partition's CPUs per node,
    which is exact when all nodes of a partition have the same CPU count;
  - CPUs Idle also counts the free CPUs of drained, draining and down nodes,
    which `sinfo` counts as other;
  - a node in several partitions counts once per partition in Total Nodes,
    CPUs Allocated, CPUs Idle and CPU Allocation.

## Security

### Native metrics

- **No authentication.** Any local user on the head node, and any process
  on any node of the cluster, can read the metrics: in tests, root, the
  cluster's default user and `nobody` got them, on the head node and from a
  compute node. They show what `sinfo` and `squeue` show every user
  of the cluster: job counts per state, per user and per account, node and
  partition states, and scheduler statistics.
- slurmctld listens on every port of 6820-6829 on all interfaces. The head
  node's default security group admits only the cluster's compute security
  group and SSH, so nothing outside the cluster can reach these ports. Don't
  open them wider with an additional security group.
- `PrivateData` closes the endpoints to every user (HTTP 401). The installer
  then uses the Slurm exporter.

### The Slurm snapshot

The snapshot adds no listener. Its series reach the same audiences as the
per-user cost figures and the job-to-node mapping:

- **Who can read them:**
  - every host that can reach the monitoring node's port 9100, where
    node_exporter serves `slurm_snapshot.prom` and `slurm_jobs.prom` on all
    interfaces without authentication. On ParallelCluster, the head node's
    security group admits all traffic from the compute nodes, so any Slurm
    job can read the series with `curl http://<head node>:9100/metrics`. On
    AWS PCS, the login node's security groups decide;
  - every local user of the monitoring node, through Prometheus on
    loopback, which has no authentication;
  - anyone with an SSM port-forwarding session to the node, through nginx's
    `/prometheus/`;
  - in Grafana, every user who can open Slurm Detail or use Explore.
- **What they show:** pending jobs per reason; the memory of running jobs
  per user and per account; RPC counts and times per user and per message
  type; node states, CPUs and CPU load per partition. `slurm_jobs.prom` has
  each job's ID, user, name, state and nodes, as in v3.3. Cluster users
  already see this through `squeue`, `sinfo` and `sdiag`, unless
  `PrivateData` restricts them.
- **`PrivateData` doesn't apply to these series**, because the snapshot runs
  as root. This matches the cost figures and the job-to-node mapping. Slurm
  doesn't restrict `sdiag` to administrators.
- **The raw documents stay root-only.** `snapshot.json` holds each running
  job's command, working directory and output paths, which `PrivateData`
  can hide from other users. It is 0600, in a 0700 directory, and only the
  cost collector, as root, reads it.
- **Only root can change the series:** it alone can write to the textfile
  directory (root:root 0755). The rules read the snapshot's series only from
  the monitoring node's own node_exporter, and Slurm's native series only
  from the jobs that scrape slurmctld. Prometheus also drops every `slurm_*`
  series at the scrape when it comes from a compute node, a RES desktop or
  the Pushgateway, which is off unless `--pushgateway=on` turns it on. And
  it refuses a scrape of a compute node or a RES desktop that holds more
  than 50,000 samples or 10 MB. So neither an exporter run by a Slurm job
  nor a push by a local user can add to a Slurm panel. Up to v3.4.3 they
  could: the panels read `slurm_*` series from every scrape target, and
  only the snapshot's rules and the pushed `slurm_snapshot_*` names were
  guarded.
- **No new IAM permission, credential or secret.** The snapshot uses the
  Slurm client on the node and the cluster's own Slurm authentication.

To keep these series off the network, node_exporter would have to listen on
127.0.0.1 only: on AWS PCS login nodes, where Prometheus scrapes it at
`127.0.0.1:9100`; on ParallelCluster, with a static scrape of the head node
at 127.0.0.1 in place of its `ec2_instances` target. That changes how
Prometheus scrapes the head node, so it isn't part of this release, and it
is a possible follow-up.

## Cost

Measured on a 5-node cluster with ParallelCluster 3.16.3:

- a Prometheus scrape took 0.9-1.5 ms per endpoint;
- after 25 minutes of scrapes, slurmctld had used 1.0 % CPU on average since
  its start 35 minutes earlier, with 14.7 MB of resident memory.

Prometheus scrapes `/metrics/nodes`, `/metrics/jobs`, `/metrics/partitions`
and `/metrics/scheduler` every 60 s, as AWS's guide to the AWS PCS managed
collector recommends, because they take slurmctld's locks (see
[How often the stack queries Slurm](#how-often-the-stack-queries-slurm)).
The Slurm exporter is scraped every 60 s too. No dashboard query on these
series uses a range shorter than 5 minutes.

`/metrics/jobs-users-accts` has 29 series per user and 29 per account, one per
job state, and Slurm's documentation warns that it grows without bound with
the number of users and accounts. Prometheus scrapes it every 120 s, with a
60 s timeout. On a cluster with many users, check Prometheus's memory. To
stop scraping it, remove the job `slurm_openmetrics_jobs_users_accts` from
`/opt/aws-parallelcluster-monitoring/prometheus/scrape-slurm-native.yml` and
re-run the installer with `install.sh`, as above. Top users (CPUs allocated)
on Cluster Summary, and the CPU and job columns of Top Users, Top Accounts
and Account Usage on Slurm Detail, are then empty. An upgrade
restores the job.

The Slurm snapshot runs each of its commands once a minute. In a unit test
with 1,000 nodes, 2,000 running and 5,000 pending jobs, one run took about
1 s on a development host, and `snapshot.json` was 13 MB.

### Clusters with many jobs

The snapshot reads every job that slurmctld holds: `squeue --json` prints
them all, and the snapshot keeps that document in memory and parses it
whole, once a minute. So its run time and its memory grow with the number
of jobs, which Slurm's `MaxJobCount` bounds: 10,000 by default. Measured on
a development host, with stub commands that print documents built from
Slurm 26.05 output:

| Jobs, and the share that is pending | Nodes | Size of `squeue --json` | Run time | Peak memory of the snapshot |
|---|---|---|---|---|
| 2,000 (50%) | 500 | 18 MB | 0.3 s | 80 MiB |
| 20,000 (80%) | 1,000 | 172 MB | 2.9 s | 608 MiB |
| 100,000 (90%) | 2,000 | 849 MB | 13.3 s | 2,912 MiB |

At the default `MaxJobCount`, 10,000 jobs, that is about 1.5 s and
300 MiB, every minute: about 30 MiB per 1,000 jobs. The figures leave out
what `squeue` itself and slurmctld need to build the document, which was
not measured. On AWS PCS the snapshot runs on the login node, where users
work.

Two time limits bound a run:

- A command that takes more than 30 s is killed (`CALL_TIMEOUT` in
  `cost/slurm_snapshot.py`) and fails with the code `Timeout`
  ([Troubleshooting](#troubleshooting)). Only its own data fails. Without
  `squeue`, the run writes no job series, so the pending reasons and the
  memory per user and per account have no data, and `slurm_jobs.prom`
  keeps the job-to-node mapping of the last run that had one.
- systemd stops a whole run after 150 s (`TimeoutStartSec` of
  `slurm-snapshot.service`). That run writes nothing, and the timer starts
  the next one.

The rules count the snapshot as available while `slurm_snapshot.prom` was
written in the last 150 s. When runs keep failing or keep being stopped,
it no longer is: the panels that only the snapshot feeds read no data, the
node states fall back to Slurm's per-partition counts
([Node states](#node-states)), and the cost collector's `slurm` stage fails
with `SlurmSnapshotUnavailable`
([cost-estimates.md](cost-estimates.md#troubleshooting)).

So a cluster that raises `MaxJobCount` far above the default needs a head
or login node with the memory for the snapshot, next to
[Prometheus's](../README.md#prometheus-memory-use). Nothing shortens the
query: the snapshot needs every job, for the pending reasons and for the
memory per user and per account.
