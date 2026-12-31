# HPC Cluster Monitoring Dashboard <br/> for AWS ParallelCluster & AWS PCS <br/> + Amazon RES virtual desktops

A zero-setup monitoring solution for HPC clusters built with
[AWS ParallelCluster](https://aws.amazon.com/hpc/parallelcluster/) or
[AWS Parallel Computing Service (PCS)](https://aws.amazon.com/pcs/).
Deploys Prometheus, Grafana, node_exporter, NVIDIA DCGM exporter, and
Slurm metrics as containers — no manual configuration required. It can
also monitor [Amazon Research and Engineering Studio
(RES)](https://aws.amazon.com/hpc/res/) virtual desktops alongside the
cluster for rightsizing.

## Features

- **Dual-platform**: works on both ParallelCluster and AWS PCS
- **Zero-setup**: add a few lines to your config, create the cluster, done
- **Slurm 25.11 native metrics**: scrapes OpenMetrics directly from slurmctld — no extra exporter — on AWS PCS, and on ParallelCluster 3.15 and later when `MetricsType` is set ([details](docs/slurm-metrics.md))
- **Per-minute Slurm snapshot**: one `scontrol show nodes`, `squeue` and `sdiag` call a minute fills what native metrics lack (pending reasons, RPC statistics, partition CPU load, memory per user and per account, and each node's `sinfo` state), and feeds the job mapping and the cost estimates, so on AWS PCS and on ParallelCluster with native metrics the stack queries Slurm at most once a minute per command; on head nodes with the Slurm exporter, the exporter adds one `squeue` and one `sinfo` a minute ([details](docs/slurm-metrics.md#the-slurm-snapshot))
- **Per-user / per-account / per-partition visibility**: see who's using what, queue health, scheduler RPC stats
- **GPU profiling**: SM activity, tensor-core utilization, FP64/32/16 pipe activity (Volta+; the exporter serves no FP64 activity for some GPUs, such as the NVIDIA L4). While the exporter collects them, NVIDIA's own profilers can't use the GPU: a switch leaves them out ([details](#nvidia-profilers-on-gpu-nodes))
- **GPU health monitoring**: XID errors, throttle reasons, ECC counters, NVLink errors, retired pages
- **Secure by default**: per-cluster random password in SSM, optional Cognito SSO
- **GPU-ready**: NVIDIA DCGM exporter with custom counters auto-deploys on GPU instances
- **EFA fabric metrics**: bandwidth, packet rate, RDMA read/write throughput, SRD retransmits and work-request errors — collected automatically on EFA hardware
- **Amazon RES desktop monitoring**: monitor Research and Engineering Studio VDI desktops (CPU, RAM, GPU) for rightsizing, on the same stack — opt-in, discovered by `res:EnvironmentName` tag
- **Cost tracking**: estimated cost per hour, this month and projected, by component, queue, instance type and Spot vs On-Demand; idle cost, and per-user and per-account estimates
- **Job mapping**: see which Slurm jobs run on which nodes
- **Log search in Grafana**: CloudWatch Logs (slurmctld, slurmd, cluster daemons, bootstrap) browsable from a dashboard (ParallelCluster, with CloudWatch logs on)
- **Works with `Imds.Secured=true`**: no IMDS workarounds needed

## Dashboards

| Dashboard | Platform | Description |
|-----------|----------|-------------|
| **Cluster Summary** | Both | Cluster overview: whether the Slurm data is current, node states (allocated, idle, powered down, down or drained, reserved or other), CPUs allocated and idle, jobs, GPUs, idle node-hours and CPU-hours, top users / partitions |
| **Slurm Detail** | Both | Per-partition / per-user / per-account breakdown, account usage, queue health, scheduler RPC stats |
| **Compute Node List** | Both | Fleet table with CPU/Mem/Disk/Network gauges, Queue column, the number of jobs and users on each node, click-through; a second table lists the jobs on each node |
| **Compute Node Details** | Both | Per-node deep-dive, with a unit on every panel (CPU, memory, disk, file systems, network, EFA bandwidth/RDMA/retransmits/errors) |
| **RES Node List** | RES | Amazon RES desktop fleet: Project, Desktop, instance type, CPU/Mem/GPU/Disk gauges, network, uptime — click-through to details, and from a desktop's GPU % to its GPUs on GPU Node Details |
| **RES Node Details** | RES | Per-desktop deep-dive, with the panels of Compute Node Details (CPU, memory, disk, file systems, network) |
| **GPU Node List** | Both | GPU fleet table: model, utilization, temp, power, memory — click-through by hostname |
| **GPU Node Details** | Both | One GPU node of the fleet chosen with the Fleet selector (the cluster's compute nodes by default, or Amazon RES desktops), with a unit on every panel: overview figures, each GPU's utilization, memory, temperature, power, clocks, PCIe and NVLink traffic + Compute Pipeline activity (SM, tensor, FP64/32/16) + the host's CPU/mem/disk/net |
| **GPU Health** | Both | GPU faults of one fleet, chosen with the Fleet selector (the cluster's compute nodes by default, or Amazon RES desktops): XID errors, throttling, ECC, NVLink + PCIe errors, retired pages |
| **HeadNode Details** | ParallelCluster | Head node deep-dive, with the panels of Compute Node Details without EFA |
| **Login Node List** | PCS | The login node that runs the monitoring stack, with click-through to node details. Prometheus scrapes no other login node, so none is listed |
| **Cluster Costs** | Both | Estimated cost per hour, this month and projected, by component, queue, instance type and Spot vs On-Demand. Idle cost, and per-user and per-account estimates |
| **Storage (FSx + EFS)** | Both | Every FSx for Lustre and EFS file system with CloudWatch data in the Region, each value named by its file system ID. FSx Lustre throughput, IOPS, capacity, CPU/disk utilization; EFS throughput, IO limit, connections, storage. [Its exporter's requests cost CloudWatch charges](#what-the-stack-costs-in-cloudwatch) |
| **Cluster Logs** | ParallelCluster, with CloudWatch logs on | Searchable CloudWatch Logs (slurmctld, slurmd, clustermgtd, computemgtd, cfn-init, cloud-init) with a text filter. It opens on the last hour and doesn't refresh on its own, because [every load costs CloudWatch charges](#what-the-stack-costs-in-cloudwatch) |
| **Monitoring Health** | Both | The monitoring version that the head or login node installed, the versions that the nodes report, and the compute nodes on another version than the head or login node ([details](#installed-versions)) |


## Screenshots

[test-clusters/screenshots.js](test-clusters/README.md#screenshots-for-the-readme)
takes these images from a test cluster. It replaces instance IDs, addresses
and names in the page before each shot.

### Landing page
Entry point served at `https://<host>/` with links to Grafana, Prometheus, and
the most-used dashboards.

![Landing page](docs/screenshots/landing-page.png)

### Dashboard list
All dashboards available in Grafana. On PCS the **Login Node List** replaces
**HeadNode Details**; GPU dashboards (List + Details) are available on both
platforms. On ParallelCluster with CloudWatch logs off, there is no
**Cluster Logs** dashboard.

![Dashboard list](docs/screenshots/dashboard-list.png)

### Cluster Summary
High-level cluster view: whether the Slurm data is current, Slurm node states
with powered-down nodes on their own, CPU allocation, running/pending/
completed/failed jobs, total GPUs, and average GPU utilization. Works on both
ParallelCluster and PCS (PCS metrics are translated via Prometheus recording
rules).

![Cluster Summary](docs/screenshots/cluster-summary.png)

### Compute Node List
Sortable table of every compute node with live gauges for CPU, memory, disk,
load, and uptime, and the number of jobs and users on the node. Click any row
to drill down into per-node details. A second table lists the jobs on each
node.

![Compute Node List](docs/screenshots/compute-node-list.png)

### Compute Node Details
Per-node deep dive: CPU time by mode, memory by use, load average, disk
traffic, file systems, network traffic, file descriptors, context switches,
and more, each with its unit. The EFA row has data on instances with an
Elastic Fabric Adapter.

![Compute Node Details](docs/screenshots/compute-node-details.png)

### GPU Node List
Fleet view of the cluster's GPU compute nodes with model, utilization,
temperature, power, and memory gauges. Click any row to open the detailed
per-GPU dashboard.

![GPU Node List](docs/screenshots/gpu-node-list.png)

### Cluster Costs
Estimated cost per hour, this month and projected, by component, queue,
instance type and Spot vs On-Demand, from public list prices, current Spot
prices, the attached EBS volumes and the AWS PCS fees. Idle and unallocated
node cost, and per-user and per-account estimates from Slurm's allocations.
A health row shows whether the estimate is complete and names any failing
stage. See [how the estimates are made](docs/cost-estimates.md).

![Cluster Costs](docs/screenshots/cluster-costs.png)

## Requirements

**On your workstation,** for the commands of this README:

- A clone of this repository, for `iam/render-policy.sh`,
  `cognito/setup-grafana-client.sh` and `parallelcluster-setup/build-ami.sh`:

  ```bash
  git clone https://github.com/aws-samples/aws-parallelcluster-monitoring.git
  ```

  The commands that call these scripts run at the top of the clone. The
  source archive of a release has the scripts too, but not the tests, the
  CI files, `test-clusters/` and the screenshots of this README: take a
  clone for those.
- The AWS CLI v2, with the rights that the commands of this README need,
  such as creating IAM policies, and for
  [Cognito SSO](#optional-cognito-sso) creating an app client and an SSM
  parameter.
- `jq`, for the AWS PCS settings command of the quickstart and for the
  Cognito setup.
- `python3`, which `iam/render-policy.sh` and
  `parallelcluster-setup/build-ami.sh` run.
- The Session Manager plugin of the AWS CLI, for SSM port forwarding
  (Option B of [Access Grafana](#access-grafana)).
- On ParallelCluster, the ParallelCluster CLI, `pcluster`, of the version
  that the cluster runs: 3.14, 3.15 or 3.16.
  [Supported platforms](#supported-platforms) says which versions were
  validated live. The CLI of ParallelCluster 3.16.4 needs Python 3.10 or
  later.

**On the nodes:**

- Outbound HTTPS, directly, through a NAT gateway or through a proxy. The
  hosts are in [Network requirements](#network-requirements).
- From the head or login node to every compute node and every Amazon RES
  desktop: TCP 9100, where Prometheus scrapes node_exporter, and on GPU
  nodes TCP 9400, where it scrapes dcgm-exporter. The security groups that
  ParallelCluster creates admit the traffic between the nodes of a
  cluster. On AWS PCS, and for Amazon RES desktops, the security groups of
  these nodes must admit it from the head or login node: a compute node
  that Prometheus can't scrape is missing from Compute Node List, and the
  alert `ComputeNodeNotMonitored` names it after 15 minutes.
- On AWS PCS, from the login node to the Slurm controller: TCP 6817.
- Into the head or login node, for the dashboards: nothing for SSM port
  forwarding (Option B of [Access Grafana](#access-grafana)), TCP 443 from
  your own address ranges to open them at the node's address (Option A),
  or SSH for a tunnel (Option C).
- The instance metadata service, which the installer asks with IMDSv2
  tokens only.
- On head and login nodes, `python3` 3.7 or later, which the installer
  installs from the operating system's repositories when it is missing.
  AWS PCS custom AMIs also need the AWS CLI v2:
  [what such an AMI must include](#rhel-10-rocky-linux-10-and-ubuntu-2604-on-aws-pcs).
- An operating system of [Supported platforms](#supported-platforms). A
  ParallelCluster head node whose kernel has no IPv6 address family, as one
  booted with `ipv6.disable=1`, works over IPv4 only. An AWS PCS cluster
  with IPv6 networking needs the IPv6 address family on its login node,
  because the Slurm controller has an IPv6 address only.

## Quickstart — ParallelCluster

In your `pcluster.yaml`, add the `CustomActions` under **both** `HeadNode`
and each `SlurmQueue`, the monitoring policy under `HeadNode` **only**, and
the compute nodes' policy under each queue whose nodes you reach through
SSM:

```yaml
HeadNode:
  CustomActions:
    OnNodeConfigured:
      Script: https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.2/post-install.sh
      Args:
        - v3.6.2
  Iam:
    AdditionalIamPolicies:
      - Policy: arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
      - Policy: arn:aws:iam::<account-id>:policy/pcluster-monitoring-<cluster-name>
Scheduling:
  SlurmQueues:
    - Name: <queue-name>
      CustomActions:
        OnNodeConfigured:
          Script: https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.2/post-install.sh
          Args:
            - v3.6.2
      Iam:
        AdditionalIamPolicies:
          - Policy: arn:aws:iam::<account-id>:policy/pcluster-monitoring-compute-nodes
```

The installer tries a download or an image pull that fails again, several
times. When a compute node's install still fails, the node's bootstrap fails
with it, and ParallelCluster replaces the node. To let compute nodes join
the cluster anyway, without monitoring or with part of it, add
`--compute-failure=continue` to the queue's `Args`, after the version: an alert
then names the node. See
[Failed installs on compute nodes](#failed-installs-on-compute-nodes).

> **What a queue's role can do, every job can do.** On a compute node, the
> instance metadata service answers every process, so every Slurm job can
> use the queue's role. Compute nodes make no AWS calls for monitoring: they
> run only node_exporter, and dcgm-exporter on GPU nodes. So:
> - **Keep the monitoring policy off the queues.** It would let any job
>   read the Grafana admin password and the Cognito settings.
> - **Keep `AmazonSSMManagedInstanceCore` off the queues too.** It allows
>   `ssm:GetParameter` on every parameter, so it lets any job read the
>   Grafana admin password and the Cognito settings, of every cluster in
>   the account. Up to v3.4.3 this quickstart gave it to the queues: for
>   clusters created that way, see the `v3.4.4` section of
>   [CHANGELOG.md](CHANGELOG.md).
> - **For SSM access to compute nodes, use
>   `pcluster-monitoring-compute-nodes`,** the policy of
>   [iam/monitoring-compute-node-policy.json](iam/monitoring-compute-node-policy.json).
>   It allows Session Manager and Run Command and no parameter read, and
>   it denies the Grafana parameters of every cluster. A queue that needs
>   `AmazonSSMManagedInstanceCore` for other Systems Manager features gets
>   both policies: the deny still holds. Leave `Iam` out of a queue whose
>   nodes need no SSM access.
>
> Queues in the [offline boot mode](docs/custom-ami.md#offline-boot-mode)
> also need `Iam/S3Access` to the bucket that holds their `post-install.sh`.

> **The version in these snippets.** Every snippet of this README names
> one release, `v3.6.2`, in two places: in the address of `post-install.sh`
> and as its argument. The script and the tree that it installs then come
> from that release, and every node installs it at every boot. A release
> tag can't be moved, and the tag and the files of a release are locked
> when it is published, so the version always means the same code. A
> cluster stays on its release until you move it to a newer one:
>
> - **The head or login node.** Run the upgrade command that the newer
>   release's section of [CHANGELOG.md](CHANGELOG.md) prints, on the node.
>   On ParallelCluster, the head node's `OnNodeConfigured` runs only when
>   the cluster is created, and `pcluster update-cluster` can't change it.
> - **Compute nodes.** Change the version in each queue's `Script` and
>   `Args` and run `pcluster update-cluster`, which needs a
>   `QueueUpdateStrategy` or a stopped compute fleet for that change. On
>   AWS PCS, change it in the node groups'
>   [node lifecycle action](#standard-configuration-node-lifecycle-actions)
>   or user data. Nodes that are running keep their release until they are
>   replaced.
> - **The AWS PCS login node group.** An update of the node group, such as
>   a change of its lifecycle action, replaces the login node, and its
>   monitoring history goes with it: see
>   [What a replaced login node loses](#what-a-replaced-login-node-loses).
>   So upgrade the login node in place, as above. The node group then
>   still names the earlier release, and the new login node installs that
>   one again whenever AWS PCS replaces the login node: run the upgrade
>   command on the new login node too, or change the node group's version
>   at a time when a new login node is acceptable.
>
> **Or follow the newest release, with `latest`.** Use
> `https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/main/post-install.sh`
> as the script and `latest` as its argument. Each node then installs the
> release that
> <https://github.com/aws-samples/aws-parallelcluster-monitoring/releases/latest>
> points to when the node boots. `post-install.sh` reads the tag from that
> page's redirect, not from the rate-limited GitHub REST API, and tries 3
> times. If it can't read the tag, the install fails; it doesn't fall back
> to another version. What you give up: the script itself comes from the
> `main` branch, and what a node runs as root at boot changes with every
> release, without a change of yours. Nodes that boot after a new release
> run it, while the running nodes and the head or login node keep theirs,
> so one cluster can run several releases.

For a complete working example, see
[parallelcluster-setup/pcluster.yaml](parallelcluster-setup/pcluster.yaml).
Before you create the cluster, set its `Region` and replace the placeholders:
the subnet, the key pair, the address range that may reach the head node's
SSH port, the account ID, the cluster name, and the head node's additional
security group. That group is for Option A of
[Access Grafana](#access-grafana): one of yours that admits TCP 443 from
your own address ranges. Leave it out for SSM port forwarding and for an
SSH tunnel, which need no rule of their own.

Generate the least-privilege policy for the head node:

```bash
./iam/render-policy.sh <cluster-name> <region> > policy.json
aws iam create-policy --policy-name pcluster-monitoring-<cluster-name> \
    --policy-document file://policy.json
```

Create the compute nodes' policy, once per account. It names no cluster, so
the queues of every cluster use the same one:

```bash
aws iam create-policy --policy-name pcluster-monitoring-compute-nodes \
    --policy-document file://iam/monitoring-compute-node-policy.json
```

Run both at the top of a checkout of this repository. See
[iam/README.md](iam/README.md) for what each policy allows. The head node
needs no other policy for monitoring.

### Native Slurm metrics (ParallelCluster 3.15 and later)

Recommended on ParallelCluster 3.15 and later. With this setting, slurmctld
serves Slurm's native metrics, and the head node scrapes them instead of
running the Slurm exporter (rivosinc/prometheus-slurm-exporter), which a
maintainer has proposed to retire:

```yaml
Scheduling:
  SlurmSettings:
    CustomSlurmSettings:
      - MetricsType: metrics/openmetrics
```

- **What you gain:** the counts of completed and failed jobs. With the Slurm
  exporter, Cluster Summary **Jobs Completed** and **Jobs Failed** and Slurm
  Detail **Failed (recent)** read 0, because the exporter has no such
  counts. The panels of running, pending and suspended jobs show data with
  both.
- **Nothing lost:** native metrics have no data for Slurm Detail **Pending
  Jobs by Reason**, **Top Pending Reasons (now)**, **Top RPC Message Types
  (avg time)** and **Top Users by RPC Count**, for the CPU Load column of
  **Partitions**, or for the memory columns of **Top Users**, **Top
  Accounts** and **Account Usage**. The Slurm snapshot fills
  them, as on AWS PCS, and makes the node states exact
  ([details](docs/slurm-metrics.md#the-slurm-snapshot)).
- **Never on ParallelCluster 3.14.** Its Slurm 24.11 rejects `MetricsType`,
  and slurmctld doesn't start.

The installer uses native metrics whenever slurmctld serves them, and the
Slurm exporter otherwise. On a running cluster, run `pcluster update-cluster`,
then re-run the installer. [docs/slurm-metrics.md](docs/slurm-metrics.md)
covers the requirements, how the installer chooses, the metric names that
change and how to switch back.

### Create the cluster

With the two policies in place, and native Slurm metrics set if you want
them, put the address range that may reach the head node's SSH port in
`HeadNode/Ssh/AllowedIps`, in CIDR notation: your own network's, or the
VPC's, for a bastion host inside it or when you reach the node through SSM
alone. ParallelCluster opens port 22 of the head node to that range, and to
every IPv4 address, `0.0.0.0/0`, when `AllowedIps` is missing, also without
a key pair. The setting takes an IPv4 range, or the ID of a prefix list. The
cluster's compute nodes reach the port whatever the range is:
ParallelCluster opens every port of the head node to them. A security
group of your own on the head node must not admit every address on the
port either, `0.0.0.0/0` or `::/0`. Then create the cluster from your
configuration file, here `pcluster.yaml`:

```bash
pcluster create-cluster --region <region> --cluster-name <cluster-name> --cluster-configuration pcluster.yaml
```

The head node installs the monitoring stack before ParallelCluster reports
the cluster as created. To follow the creation, from your workstation:

```bash
pcluster describe-cluster --region <region> --cluster-name <cluster-name> --query clusterStatus
pcluster describe-cluster --region <region> --cluster-name <cluster-name> --query headNode.instanceId
```

The first command prints `"CREATE_IN_PROGRESS"` while ParallelCluster
creates the cluster, and `"CREATE_COMPLETE"` once it is created. The second
prints the head node's instance ID, which SSM port forwarding needs. Then,
on the head node, as the cluster's default user:

```bash
sudo grep -c '^\[monitoring-install\] Done\.$' /var/log/parallelcluster-monitoring-install.log
```

It prints `1` when the install succeeded. When the head node's install
fails, the creation fails, and ParallelCluster deletes the head node with
its log: [Troubleshooting](#troubleshooting) says how to keep it. Then open
the dashboards: [Access Grafana](#access-grafana).

## Quickstart — AWS PCS

> On RHEL 10, Rocky Linux 10 or Ubuntu 26.04, build a custom AMI first; see [what it must include](#rhel-10-rocky-linux-10-and-ubuntu-2604-on-aws-pcs).

### 1. Enable Slurm OpenMetrics on your cluster

```bash
settings="$(aws pcs get-cluster --region <region> --cluster-identifier <cluster-id> \
        --query 'cluster.slurmConfiguration.slurmCustomSettings' --output json |
    jq -c '(. // []) as $all
        | ([$all[] | select(.parameterName == "CommunicationParameters") | .parameterValue | split(",")[]]
           + ["enable_http"] | unique | join(",")) as $communication
        | [$all[] | select(.parameterName != "MetricsType" and .parameterName != "CommunicationParameters")]
          + [{parameterName: "MetricsType", parameterValue: "metrics/openmetrics"},
             {parameterName: "CommunicationParameters", parameterValue: $communication}]')"
aws pcs update-cluster --region <region> --cluster-identifier <cluster-id> \
    --slurm-configuration "{\"slurmCustomSettings\": ${settings}}"
```

`update-cluster` replaces the cluster's whole list of custom Slurm settings.
So the first command reads the current list and keeps it: it sets
`MetricsType`, adds `enable_http` to what `CommunicationParameters` already
holds, and leaves every other setting, such as `MinJobAge`, as it is. It
needs `jq`. `<cluster-id>` is the cluster's ID (`pcs_...`), which
`aws pcs list-clusters` prints.

Ensure your security group allows port 6817 from the login node to the slurmctld endpoint.

Clusters with IPv6 networking (`networkType=IPV6`) are supported: the
installer takes the controller's IPv6 address from the PCS API, and
Prometheus scrapes Slurm's metrics there. nginx on the login node answers
on port 443 over IPv4 and over IPv6: to open the dashboards at the login
node's IPv6 address, see Option A of [Access Grafana](#access-grafana).
SSM port forwarding, Option B, works as on every node.

### 2. Install on your node groups

Every node runs `post-install.sh`. On the login node it installs the
monitoring stack; on compute nodes, node_exporter and, on GPU nodes,
dcgm-exporter. How it runs depends on the node group's configuration, and
one cluster can mix both:

- [Standard configuration](#standard-configuration-node-lifecycle-actions),
  the console's default since 2026-11-12: the node group has no launch
  template, and the script runs as a node lifecycle action.
- [Launch template configuration](#launch-template-configuration-user-data):
  the node group uses your launch template, and the script runs from its
  user data.

#### Standard configuration (node lifecycle actions)

Add the script to each node group as a node lifecycle action. In the PCS
console, on the node group's create or edit page, under **Node lifecycle
actions**, choose **Add script**, then **Add via HTTPS**:

| Field | Login node group | Compute node groups |
|---|---|---|
| Node stage | `nodeBootstrapped` | `nodeBootstrapped` |
| Script location | `https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.2/post-install.sh` | the same |
| Name | `aws-parallelcluster-monitoring` | the same |
| Arguments | `--role`, `login`, `v3.6.2` | `v3.6.2` |
| Error handling behavior | `TERMINATE` | `TERMINATE` |
| Execution policy | `FIRST_BOOT_ONLY` | `FIRST_BOOT_ONLY` |

`nodeBootstrapped` runs before slurmd starts, so no job lands on the node
while the installer restarts Docker on GPU nodes. `FIRST_BOOT_ONLY` is
enough: the containers and the systemd timers come back by themselves after
a reboot through Slurm, which keeps the instance; see
[What a replaced login node loses](#what-a-replaced-login-node-loses).

With the AWS CLI, save the login node group's settings as
`monitoring-login.json`:

```json
{
  "stages": {
    "nodeBootstrapped": [
      {
        "name": "aws-parallelcluster-monitoring",
        "scriptSource": {
          "scriptLocation": "https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.2/post-install.sh"
        },
        "arguments": ["--role", "login", "v3.6.2"],
        "onError": "TERMINATE",
        "executionPolicy": "FIRST_BOOT_ONLY"
      }
    ]
  }
}
```

and the compute node groups' settings as `monitoring-compute.json`:

```json
{
  "stages": {
    "nodeBootstrapped": [
      {
        "name": "aws-parallelcluster-monitoring",
        "scriptSource": {
          "scriptLocation": "https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.2/post-install.sh"
        },
        "arguments": ["v3.6.2"],
        "onError": "TERMINATE",
        "executionPolicy": "FIRST_BOOT_ONLY"
      }
    ]
  }
}
```

Then pass the file to `create-compute-node-group` or
`update-compute-node-group`:

```bash
aws pcs update-compute-node-group --region <region> \
    --cluster-identifier <cluster-id> \
    --compute-node-group-identifier <login-node-group> \
    --node-lifecycle-actions file://monitoring-login.json
```

- **Updating a node group.** The value replaces the node group's whole
  lifecycle configuration, so add the scripts it already runs to the file.
  PCS then replaces the node group's instances once their jobs finish. For
  the login node group, that is the login node itself: see
  [What a replaced login node loses](#what-a-replaced-login-node-loses).
- **Requirements.** Node lifecycle actions need the PCS agent 1.5.0-1 or
  later in the AMI; the current PCS-ready DLAMIs and PCS sample AMIs have
  1.6.0-1. The node needs outbound internet access, as with user data.
  Standard configuration requires IMDSv2, which the installer always uses,
  and the installer needs no tags on the node group or its instances.
- **How the login node is identified.** `--role login` makes the node a
  login node: it runs the monitoring stack and records its own compute node
  group (`PCS_COMPUTE_NODE_GROUP_ID`, exported by the PCS agent). Prometheus
  service discovery and Cluster Costs then treat every instance of that node
  group as a login node, so use a node group that only holds login nodes.
  A node without `--role` is a compute node.
- **Limitation: one login node group.** Only the monitoring login node's own
  node group is known. Instances of another standard-configuration login
  node group show in Compute Node List, and in Cluster Costs as idle compute
  nodes in their node group's queue line. Their cost is in the total either
  way. With a launch template, tag such instances `monitoring-role=login`.
- **Limitation: one login node is monitored.** Prometheus scrapes only the
  login node on which it runs, so Login Node List shows that node and no
  other login node of the cluster.
- **Several login nodes.** Run the monitoring stack on one login node: give
  it `--role login`, in a node group of its own with one instance. Give the
  other login nodes `--role compute`, in another node group. They run the
  exporters, and show in Compute Node List, and in Cluster Costs as compute
  nodes of their node group. Every node with `--role login` runs the whole
  stack for itself: its own Prometheus and Grafana, with their own history,
  users and edited dashboards, its own EC2 service discovery and cost
  collector, and its own Slurm queries, one `scontrol show nodes`, `squeue`
  and `sdiag` call a minute next to the scrapes of slurmctld's metrics. So
  with several such nodes, slurmctld answers each query several times a
  minute, where the stack is built to ask at most once a minute. With
  launch templates, tag the one node `monitoring-role=login` and the others
  `monitoring-role=compute`.
- **Logs.** The script's output goes to
  `/var/log/amazon/pcs/lifecycle/actions/nodeBootstrapped/aws-parallelcluster-monitoring.log`:
  the installer's messages, without its command trace. The PCS agent's
  output goes to `/var/log/amazon/pcs/lifecycle/actions/executor.log`. The
  installer's full trace is only in
  `/var/log/parallelcluster-monitoring-install.log`, which only root can
  read. That log also has the messages; the two reach it separately, so a
  message can stand a few lines away from the command that printed it.
- **Re-runs.** The installer saves the node's identity in
  `/etc/aws-parallelcluster-monitoring/pcs-node.env`, so
  `sudo bash /opt/aws-parallelcluster-monitoring/installer/install.sh`
  (for example for [Cognito SSO](#optional-cognito-sso) or
  [RES](#monitoring-amazon-res-desktops)) keeps the node's role without the
  lifecycle action's environment. An AMI baked from a monitored node
  doesn't pass its role on: the file only counts on the instance that wrote
  it.
- **Debugging a failed install.** With `TERMINATE`, PCS replaces a node
  whose install fails. To keep it for inspection, set the error handling
  behavior to `STOP_SEQUENCE` while you debug, then set it back.

#### Launch template configuration (user data)

Node type (login vs compute) is determined by the `monitoring-role` tag, not by
`Name`. The `Name` tag is free for arbitrary operator use. Login nodes
(`monitoring-role=login`) are excluded from EC2 service discovery and scraped by
the static `login_node` job as `instance_name=HeadNode`; every other discovered
node is reported as `instance_name=Compute`.

The tag takes three values:

| `monitoring-role` | The node |
|---|---|
| `login` | runs the monitoring stack |
| `compute`, or no tag | runs the exporters |
| `none` | is left out: the installer logs `The monitoring-role tag of this node is none: nothing is installed` and installs nothing, Docker included |

Any other value, such as `Login` or `head`, and an empty one, fails the
install before anything is installed, with
`The monitoring-role tag of this node is '<value>': it must be login, compute or none`.
Correct the tag in the launch template. AWS PCS doesn't act on a user data
script that fails, so such a node still joins the cluster:
[Failed installs on compute nodes](#failed-installs-on-compute-nodes) says
where the failure shows. Releases before v3.6 reported
success for such a value and installed no stack or, for `head`, a stack
that scraped no Slurm metrics.

**Login node** launch template (runs the monitoring stack):
- Tag: `monitoring-role=login`, `pcs-cluster-id=<cluster-id>` (`Name` is free)
- `MetadataOptions.InstanceMetadataTags=enabled`
- User data, as the MIME multipart document that AWS PCS requires of a
  launch template:

```
MIME-Version: 1.0
Content-Type: multipart/mixed; boundary="==BOUNDARY=="

--==BOUNDARY==
Content-Type: text/x-shellscript; charset="us-ascii"

#!/bin/bash
tmp="$(mktemp)" &&
    curl -fsSL https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.2/post-install.sh -o "${tmp}" &&
    bash "${tmp}" v3.6.2

--==BOUNDARY==--
```

**Compute node** launch template (runs node_exporter + dcgm-exporter):
- Tag: `monitoring-role=compute` (optional — a node with no `monitoring-role`
  tag is treated as compute; `Name` is free)
- `MetadataOptions.InstanceMetadataTags=enabled`
- Same user data as above

The other user data examples of this README show the shell script alone.
In a launch template, such a script takes the place of the one in this
document.

> **Newer GPUs (e.g. B300):** the default dcgm-exporter image (4.10.0, with
> DCGM 4.8.0) covers B300 / p6-b300, so no setting is needed. To run a
> different build, pass `--dcgm-exporter-image=IMAGE` to `post-install.sh`
> on the GPU compute nodes, in the node lifecycle action's arguments or in
> the user data (see [Installer options](#installer-options)). In user
> data, `export DCGM_EXPORTER_IMAGE=IMAGE` before the installer runs does
> the same. The installer saves the image on the node, and later runs there
> keep it. The override must be dcgm-exporter 4.9.0 or later, because
> `dcgm/counters.csv` uses the DCGM 4.7 field names. Supply the image **by
> digest** to bypass the Docker 29.x OCI-index pull failure, e.g.
> `--dcgm-exporter-image=nvcr.io/nvidia/k8s/dcgm-exporter@sha256:<digest>`.
> Leave the option out to use the default.

#### What a replaced login node loses

The login node keeps the monitoring data on its own disk: Prometheus's
history, Grafana's database (its users, their preferences and the
dashboards saved in Grafana) and the accumulated totals of Cluster Costs.
A new login node starts without them. The dashboards that this project
ships, the Grafana admin password and the Cognito settings come back with
the install, because they are in the release and in Parameter Store.

The new login node installs the release that its node group's lifecycle
action or user data names, with the options that they pass. The settings
that an installer run saved on the old node in
`/etc/aws-parallelcluster-monitoring/` are not carried over: a size cap on
Prometheus data, the Pushgateway's choice and Amazon RES discovery. The
new node has those that the node group's arguments or user data set; set
the others again on the new node.

AWS PCS replaces the login node:

- **When its node group is updated,** for example with the
  `update-compute-node-group` command that adds or changes the node
  lifecycle action.
- **After a reboot from the operating system,** such as `sudo reboot`. In
  our tests, AWS PCS replaced a login node once after such a reboot.

To reboot the login node and keep the instance, reboot it through Slurm:

```bash
sudo "$(command -v scontrol)" reboot <node-name>
```

`<node-name>` is the node's name in Slurm. `scontrol show nodes` prints one
block per node: the login node's block is the one whose `NodeHostName` is
the node's host name, and its `NodeName` is the name to give. `sinfo`
doesn't list a login node, which is in no queue. `command -v` finds
`scontrol` in your shell's `PATH`, which `sudo` doesn't search. The
containers and the systemd timers then come back by themselves, with their
data.

### 3. IAM instance profile permissions

The **login node's** role gets one policy, rendered for the cluster from
[iam/monitoring-login-node-policy.json](iam/monitoring-login-node-policy.json).
Create it once the cluster exists, with the cluster's ID (`pcs_...`), not
its name, at the top of a checkout of this repository:

```bash
./iam/render-policy.sh --platform pcs <cluster-id> <region> > login-policy.json
aws iam create-policy --policy-name pcs-monitoring-<cluster-name> \
    --policy-document file://login-policy.json
aws iam attach-role-policy --role-name <login-node-role> \
    --policy-arn arn:aws:iam::<account-id>:policy/pcs-monitoring-<cluster-name>
```

The policy allows what the login node calls, for this cluster only: the
three AWS PCS actions on the cluster and its node groups,
`pcs:RegisterComputeNodeGroupInstance` included; the EC2, CloudWatch and
price reads of the dashboards and the cost collector; reading the
cluster's two Grafana parameters and creating the admin password once,
without the right to overwrite either; and what the SSM agent needs for
Session Manager.
[iam/README.md](iam/README.md#aws-pcs-login-nodes) lists every statement.
The policy holds for both configurations: standard configuration needs no
other permission. If you host `post-install.sh` in Amazon S3 for a node
lifecycle action, give `render-policy.sh` the account ID and the bucket as
its third and fourth arguments. The policy then also allows `s3:GetObject`
on the bucket, as PCS requires for every lifecycle script stored in S3.

**Keep `AmazonSSMManagedInstanceCore` off the login node's role.** The
managed policy allows `ssm:GetParameter` and `ssm:GetParameters` on every
parameter of the account, and every account on a login node can use the
node's role (below). With the rendered policy alone, Session Manager, port
forwarding and Run Command work on the login node. Other Systems Manager
features, such as State Manager, Patch Manager and Inventory, need actions
of the managed policy that the rendered policy doesn't have. A login node
that uses them gets those actions in a policy of your own, without the two
parameter reads: [iam/README.md](iam/README.md#aws-pcs-login-nodes) names
them.

**Compute node groups** need only what PCS itself requires,
`pcs:RegisterComputeNodeGroupInstance`. The monitoring stack on compute
nodes makes no AWS calls. Every Slurm job can use its compute node's role,
so:
- For SSM access to compute nodes, attach the policy of
  [iam/monitoring-compute-node-policy.json](iam/monitoring-compute-node-policy.json),
  `pcluster-monitoring-compute-nodes` in the
  [ParallelCluster quickstart](#quickstart--parallelcluster), and not
  `AmazonSSMManagedInstanceCore`. The managed policy allows
  `ssm:GetParameter` on every parameter, so it lets any job read the
  Grafana admin password and the Cognito settings. The compute nodes'
  policy allows Session Manager and Run Command and denies both
  parameters. A node group that needs `AmazonSSMManagedInstanceCore` for
  other Systems Manager features gets both policies: the deny still holds.
- Never use the login node's instance profile for a compute node group.
  With it, any job could read both.

**Every account on a login node can use the login node's role.** There, the
instance metadata service answers every local process, and AWS PCS has no
setting like ParallelCluster's `Imds.Secured`. With the role, an account
can read the Grafana admin password and the Cognito settings of the
cluster, and so sign in to Grafana as admin. It can't replace them: the
rendered policy lets the role create the admin password once, and never
overwrite a parameter. A role that still has the permissions that this
README listed up to v3.4.4 can replace both; the `v3.4.5` section of
[CHANGELOG.md](CHANGELOG.md) has the commands that move it to the rendered
policy. The file permissions on the node's copies of the credentials and of
these secrets protect nothing there.

**To let only root use the role, pass `--imds-root-only`** to
`post-install.sh` on the login node: in the node lifecycle action's
arguments, as `["--role", "login", "v3.6.2", "--imds-root-only"]`, or after
the version in the user data. It is off by default. The installer then adds
a firewall rule, the one that
[Limit access to the Instance Metadata Service](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/instance-metadata-limiting-access.html)
in the Amazon EC2 User Guide gives: the node rejects requests to the
metadata service (169.254.169.254, and `fd00:ec2::254` over IPv6) from
every user but root. A systemd unit,
`aws-parallelcluster-monitoring-imds.service`, puts the rule back at every
boot, before the network is up.

- **What keeps working:** the stack. Its installer, timers and collectors
  run as root, and its containers read the credentials that a root timer
  writes for them. Commands under `sudo` work as before.
- **What stops:** every other account's use of the role, the default
  user's included unless it uses `sudo`: the AWS CLI and the SDKs find no
  credentials there. A service of the AMI that runs as another user and
  needs the role or the metadata service stops working too. EC2 Instance
  Connect is such a service: it asks the metadata service for the key of
  a sign-in as the account `ec2-instance-connect`, whose requests then get
  no answer. Before you turn the option on, have another way in: a key in
  `authorized_keys`, or Session Manager.
- **What it doesn't cover:** members of the `docker` group, who can start a
  container as root. The installer adds the AMI's default user to that
  group.
- **It stays on** through reboots and through installer runs without the
  option, until the unit is disabled. A run without the option leaves the
  rule's script and unit as they are: an upgrade refreshes them when it
  passes the option again.
- **On any other node** the option changes nothing, and the installer says
  so in a warning. A ParallelCluster head node has `Imds.Secured`.

To check, as the default user of the login node:

```bash
curl -s -o /dev/null -w '%{http_code}\n' --max-time 5 -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' http://169.254.169.254/latest/api/token
sudo curl -s -o /dev/null -w '%{http_code}\n' --max-time 5 -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' http://169.254.169.254/latest/api/token
```

It prints `000`, then `200`: the node rejects the request of the default
user and answers root's. Without the option it prints `200` twice.

Run the check again after a change of the AMI's firewall setup, and after
an update of the kernel or of iptables. The installer adds the rule, the
unit adds it again at every boot, and nothing puts it back in between: when
the unit fails at boot, or when another tool rewrites the firewall's OUTPUT
chain, every account reaches the metadata service again until the unit
starts again.
`systemctl is-failed aws-parallelcluster-monitoring-imds.service` prints
`failed` for a unit that failed at boot, and `active` for one that added
the rule.

To turn it off:

```bash
sudo systemctl disable --now aws-parallelcluster-monitoring-imds.service
```

That removes the rule, and no boot adds it again.

**Important**: the IAM role name must start with `AWSPCS` or use path
`/aws-pcs/` (PCS requirement for compute-node-group instance profiles).

Then open the dashboards: [Access Grafana](#access-grafana).

## Access Grafana

nginx on the head or login node serves the landing page and Grafana on
port 443, with a self-signed certificate. Three ways lead there, and
Grafana asks for a sign-in on each.

**Option A — Public subnet (head/login node has a public IP):**

If your head node or login node is in a public subnet with a public IP,
open port 443 in the instance's security group to your own address range
(not `0.0.0.0/0`) and browse directly:

```
https://<public-ip>/grafana/
```

nginx answers on port 443 over IPv6 as well. Where the node has an IPv6
address that your network reaches, add a rule for port 443 from your own
IPv6 address range, such as `2001:db8::/48`, and put the address in
brackets:

```
https://[<ipv6-address>]/grafana/
```

A rule for IPv4 sources admits no IPv6 client, and a rule for IPv6 sources
no IPv4 client: each family gets its own rule, with the ranges that your
users come from. Never admit every address on port 443 of the node,
`0.0.0.0/0` or `::/0`. An IPv6 address of a VPC is usually a public
address: where the subnet routes `::/0` to an internet gateway, such a rule
opens the landing page and Grafana's sign-in page to the internet. For
access from the internet, follow
[docs/public-access.md](docs/public-access.md), which puts a gate in front
of Grafana first.

To see that nginx answers over IPv6, on the head or login node:

```bash
curl -sk --noproxy '*' -o /dev/null -w '%{http_code}\n' 'https://[::1]/'
curl -sk --noproxy '*' -o /dev/null -w '%{http_code}\n' 'https://[::1]/grafana/api/dashboards/home'
```

It prints `200` and `401`: the landing page, and Grafana's API, which
answers only after a sign-in. Both print `000` on a release before v3.6,
where nothing listened on port 443 over IPv6, on a node where IPv6 is
switched off, and on a node whose kernel has no IPv6 address family
(booted with `ipv6.disable=1`), where nginx listens on IPv4 only.

The self-signed certificate will trigger a browser warning — click
through it (the connection is still encrypted).

On this path `/prometheus/` returns 403, because nginx serves it to local
clients only. So does `/pushgateway/` when the
[Pushgateway](#the-pushgateway) is on; it returns 404 when it is off. Use
Option B, or Grafana's Explore view for PromQL queries.

**Option B — Private subnet (SSM port-forward):**

If the head/login node is in a private subnet (no public IP), use SSM
Session Manager to tunnel the HTTPS port to your laptop:

```bash
aws ssm start-session --target <instance-id> --region <region> \
    --document-name AWS-StartPortForwardingSession \
    --parameters 'portNumber=["443"],localPortNumber=["8443"]'
```

Then browse: `https://localhost:8443/grafana/`

**Option C — SSH tunnel (users with SSH and without AWS credentials):**

Cluster users who reach the head or login node with SSH can open the
dashboards through an SSH tunnel. They need no AWS credentials, and the
node needs no rule for port 443. On ParallelCluster, the head node admits
SSH from the range of `HeadNode/Ssh/AllowedIps`, and from the cluster's
compute nodes, whatever that range is: see
[Create the cluster](#create-the-cluster). On AWS PCS, the login node's
security groups decide:

```bash
ssh -N -L 8443:127.0.0.1:443 <user>@<head-or-login-node>
```

Then browse: `https://localhost:8443/grafana/`

- **The local port must be 8443.** Grafana's root URL is
  `https://localhost:8443/grafana/` by default: Grafana's redirects and the
  sign-in of [Cognito SSO](#optional-cognito-sso) go back to that address,
  and on another port they fail.
- **The tunnel is the user's own.** `-N` opens no shell, and Ctrl-C ends
  the tunnel. The forward listens on the loopback addresses of the user's
  machine only, which is OpenSSH's default. Don't add `-g` or a bind
  address to `-L`: other machines could then use the tunnel.
- **Grafana asks for a sign-in,** as on every other path. Give such users
  an account of their own in Grafana, or set up
  [Cognito SSO](#optional-cognito-sso), and keep the admin password to the
  admins. Accounts made in Grafana live in its database on the node: a
  replaced AWS PCS login node loses them, see
  [What a replaced login node loses](#what-a-replaced-login-node-loses).
- **Prometheus answers without a sign-in.** Through the tunnel, nginx sees
  a client on the node itself, so `/prometheus/` answers, and
  `/pushgateway/` when the [Pushgateway](#the-pushgateway) is on. That
  gives a user with SSH to the node nothing new: Prometheus and the
  Pushgateway answer every local account of the node on 127.0.0.1.

**Retrieve the admin password.** On ParallelCluster, the parameter's name
holds the cluster's name:

```bash
aws ssm get-parameter --region <region> \
    --name /parallelcluster/<cluster-name>/grafana/admin-password \
    --with-decryption --query Parameter.Value --output text
```

On AWS PCS, it holds the cluster's ID (`pcs_...`), not its name:

```bash
aws ssm get-parameter --region <region> \
    --name /pcs/<cluster-id>/grafana/admin-password \
    --with-decryption --query Parameter.Value --output text
```

The parameter outlives the cluster, and a new cluster of the same name, on
ParallelCluster, would keep the old password. Delete it when you delete the
cluster: [Uninstalling](#uninstalling) has the command.

For access from the internet with a trusted certificate (ALB + ACM), see
[docs/public-access.md](docs/public-access.md). It puts a gate in front of
Grafana first: a load balancer that admits only your address ranges.

## Optional: Cognito SSO

Replace the local `admin` login with corporate SSO via an Amazon
Cognito User Pool. Users sign in through Cognito's hosted UI; the
local admin remains as a fallback if Cognito is misconfigured.

Cognito sign-in works at one URL per node, Grafana's root URL. It is
`https://localhost:8443/grafana/` by default, the SSM port forwarding URL
of Option B. For another URL, such as an ALB's
([docs/public-access.md](docs/public-access.md)), set `root_url` in the
parameter below. The local admin login works at any URL.

Quick setup (full instructions in [cognito/README.md](cognito/README.md)):

```bash
# 1. Create a Grafana app client in your existing Cognito user pool, which
#    needs a prefix or custom domain. <grafana-host> is localhost:8443 for
#    SSM port forwarding, or your ALB's host name, such as
#    grafana.example.com.
eval "$(./cognito/setup-grafana-client.sh <pool-id> <grafana-host> <region>)"

# 2. Store the config as an SSM SecureString. The name is
#    /parallelcluster/<cluster-name>/grafana/cognito on ParallelCluster and
#    /pcs/<cluster-id>/grafana/cognito on AWS PCS.
aws ssm put-parameter --region <region> --type SecureString \
    --name "/<platform>/<cluster>/grafana/cognito" \
    --value "$(jq -n \
        --arg id "${COGNITO_CLIENT_ID}" --arg secret "${COGNITO_CLIENT_SECRET}" \
        --arg domain "${COGNITO_DOMAIN}" --arg root "${GRAFANA_ROOT_URL}" \
        '{client_id: $id, client_secret: $secret, domain: $domain, root_url: $root}')"

# 3. Re-run the installer on the head/login node (or create the cluster)
sudo bash /opt/aws-parallelcluster-monitoring/installer/install.sh
```

When the SSM parameter is present, Grafana shows a **Sign in with
Cognito** button on the login page. The installer, and
`grafana-cognito-refresh.service` at every boot, write the client secret
to tmpfs (`/run/grafana-secrets/cognito-client-secret`, mode 0640,
owned by root with the group 472, which the Grafana container has), so
sign-in keeps working after a reboot. The
container's configuration names only that file,
through `GF_AUTH_GENERIC_OAUTH_CLIENT_SECRET__FILE`, so `docker inspect`
and `docker exec grafana env` show the file's path, not the secret.
Inside the container, the Grafana image's entrypoint reads the file and
starts Grafana with the secret in `GF_AUTH_GENERIC_OAUTH_CLIENT_SECRET`.
Grafana passes its environment to the CloudWatch plugin process
(`GF_PLUGINS_FORWARD_HOST_ENV_VARS=cloudwatch` in `compose/head.yml`,
so that the plugin gets its AWS configuration). So both the Grafana
server and the CloudWatch plugin process hold the client secret and the
Grafana admin password (`GF_SECURITY_ADMIN_PASSWORD`) in their
environment. Both run as Grafana's user in the Grafana container, which
can read the secret files anyway.

## Testing from a fork

```yaml
# ParallelCluster
Args:
  - <tag-or-branch>
  - <you>/aws-parallelcluster-monitoring

# PCS (in user data)
tmp="$(mktemp)" &&
    curl -fsSL https://raw.githubusercontent.com/<you>/aws-parallelcluster-monitoring/<tag-or-branch>/post-install.sh -o "${tmp}" &&
    bash "${tmp}" <tag-or-branch> <you>/aws-parallelcluster-monitoring

# PCS (node lifecycle action; compute node groups leave out "--role", "login")
"scriptSource": {"scriptLocation": "https://raw.githubusercontent.com/<you>/aws-parallelcluster-monitoring/<tag-or-branch>/post-install.sh"},
"arguments": ["--role", "login", "<tag-or-branch>", "<you>/aws-parallelcluster-monitoring"]
```

## Upgrading

A cluster keeps the release that it installed until you move it to
another one: see "The version in these snippets" in the
[ParallelCluster quickstart](#quickstart--parallelcluster). To move a
cluster to this release:

1. **The head node or the login node.** Run this release's upgrade
   command on the node, as its default user. It is the command of this
   release's section of [CHANGELOG.md](CHANGELOG.md):

   ```bash
   tmp="$(mktemp)" &&
       curl -fsSL https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.2/post-install.sh -o "${tmp}" &&
       sudo bash "${tmp}" v3.6.2
   ```

   Run it over SSH, from Session Manager or through Run Command. It needs
   none of the node's options again: the installer saved them (below).
   Behind a proxy, read the proxy line of the Upgrade entry of v3.6 in
   [CHANGELOG.md](CHANGELOG.md), and
   [Clusters behind a proxy](#clusters-behind-a-proxy).
2. **Compute nodes.** Change the version in each queue's `Script` and
   `Args`, or in the AWS PCS node groups' lifecycle action or user data,
   as "The version in these snippets" says. Nodes that run keep their
   release until they are replaced.

From a release older than the one before this, read the Upgrade notes of
every release in between too: each says what its own upgrade changes.

To check which release's tree a head, login or compute node has:

```bash
grep -m 1 '^## v' /opt/aws-parallelcluster-monitoring/CHANGELOG.md
```

It prints the first release heading of the CHANGELOG that the node's last
install or upgrade unpacked: `## v3.6.2` and the date of the release, once
this release's tree is on the node. `post-install.sh` unpacks the tree
before the installer runs, so the command names the new release also after
an upgrade whose installer ended with an error. Whether the install
finished shows in the install log, where the installer's last message is
then `[monitoring-install] Done.` ([Troubleshooting](#troubleshooting)).
The version that the node reports, which only an install that succeeds
writes, is under [Installed versions](#installed-versions).

**What an upgrade keeps:**

- Prometheus's data, in the Docker volume `prometheus-data`, and
  Grafana's database, in `grafana-data`: its users, their preferences and
  the dashboards saved in Grafana.
- The Grafana admin password, which stays in Parameter Store, and the
  Cognito settings there.
- nginx's TLS key and certificate, while the node's names and addresses
  are the same.
- The settings that earlier runs saved in
  `/etc/aws-parallelcluster-monitoring/`:
  - `prometheus.env`: the size cap of `--prometheus-retention-size`;
  - `prometheus-memory.env`: the memory limit of
    `--prometheus-memory-limit`;
  - `pushgateway.env`: whether the Pushgateway runs (`--pushgateway`);
  - `res.env`: the Amazon RES environment that RES discovery watches;
  - `proxy.env`: the proxy;
  - `dcgm-exporter.env`, on GPU compute nodes: the image of
    `--dcgm-exporter-image` and the switch of `--no-gpu-profiling`;
  - `pcs-node.env`, on AWS PCS: the node's role and its cluster and node
    group.
- The metadata rule of `--imds-root-only` on an AWS PCS login node, with
  its unit.

**What an upgrade replaces:** every file of the tree in
`/opt/aws-parallelcluster-monitoring` that the new release has, so the
changes that you made there by hand go, and the containers whose
definition the new release changes, which its notes name.

**What an upgrade leaves:** the files of the tree that the new release no
longer has. From v3.6.2 on, the source archive leaves out the tests, the CI
files, `test-clusters/` and the screenshots of this README. Seven
images of 2020 that no page showed are gone from `docs/`, and so is
`parallelcluster-setup/pcluster-template.config`, an example configuration
for ParallelCluster 2. An upgrade from an earlier release keeps that
release's copies of them. Nothing of the stack reads them. To delete them,
on the head, login or compute node, as its default user:

```bash
cd /opt/aws-parallelcluster-monitoring &&
    sudo rm -rf .github cost/tests docs/screenshots prometheus/tests test-clusters tests \
        docs/Costs.png docs/HeadNode.png docs/List.png docs/Login1.png docs/Login2.png docs/Logs.png docs/ParallelCluster.png \
        parallelcluster-setup/pcluster-template.config
```

**Going back to an earlier release.** An earlier release's command, run
over this one, is not supported: an earlier installer doesn't know the
files and the settings of a later one. The way back installs the earlier
release from the start, so the node then has none of the data and settings
of before. Which way depends on the node:

- **A ParallelCluster head node.** Remove the stack from the node, as
  step 2 of [Uninstalling](#uninstalling) says, then run the earlier
  release's upgrade command, with the node's options again. The installer
  knows a head node by ParallelCluster's own file,
  `/etc/parallelcluster/cfnconfig`, which stays.
- **An AWS PCS login node from a launch template.** The same way. The
  installer knows such a node by the tags in its instance metadata, which
  its [launch template](#launch-template-configuration-user-data) turns
  on, and which stay.
- **An AWS PCS login node in standard configuration.** Go back through the
  node group, not on the node. Such a node has its identity from the
  [node lifecycle action](#standard-configuration-node-lifecycle-actions)
  alone: its instance metadata has no tags, and the installer saved the
  identity for later runs in
  `/etc/aws-parallelcluster-monitoring/pcs-node.env`. Uninstalling removes
  that file, and an upgrade command that you then run on the node stops
  with
  `Cannot detect platform: no ParallelCluster, PCS, or RES markers found`.
  So name the earlier release in the login node group's lifecycle action:
  AWS PCS replaces the login node for that update, and the new login node
  installs the release at its boot, as
  [What a replaced login node loses](#what-a-replaced-login-node-loses)
  says. A node group that still names the earlier release, because you
  upgraded the login node in place, installs it on the next login node
  that AWS PCS launches.

On an Ubuntu head node, the installers of v3.4.2 to v3.6.1 end with an
error at the reload of Prometheus when Run Command or a Session Manager
shell started them: the Known issues of v3.6.1 in
[CHANGELOG.md](CHANGELOG.md) say where else to expect it, and have the way
round for an earlier release's command.

## Installer options

`post-install.sh` takes options anywhere among its arguments, usually after
the version. On ParallelCluster, add them as more `Args` items. On AWS PCS,
add them to the arguments of the
[node lifecycle action](#standard-configuration-node-lifecycle-actions), or
after the version in the user data's `bash "${tmp}"` line. An unknown
option stops the install with exit status 2 and lists the valid options.
Releases before v3.3 take only `--role` (from v3.1 on): their
`post-install.sh` reads any other option right after the version as the
`owner/repo` to download from, and the install fails. If you pin a
version, pin v3.3 or later, in both the script URL and the version
argument. The five options from `--imds-root-only` down need v3.6 or
later: an earlier release stops at them with exit status 2.

| Option | Nodes | Effect | Default |
|---|---|---|---|
| `--role login\|compute` | AWS PCS | The node's role, for node groups whose instances have no `monitoring-role` tag, such as those in [standard configuration](#standard-configuration-node-lifecycle-actions). `login` runs the monitoring stack, `compute` the exporters. Also `--role=<role>`. | the `monitoring-role` instance tag, else `compute` |
| `--compute-failure=continue` | ParallelCluster and AWS PCS compute nodes | A failed install doesn't fail the node's bootstrap: the node joins the cluster without monitoring, or with part of it, and an alert names the node. See [Failed installs on compute nodes](#failed-installs-on-compute-nodes). | `--compute-failure=fail`: every failed install fails the bootstrap |
| `--prometheus-retention-size=SIZE` | head and login | The size cap on Prometheus data, for example `20GB`. See [Prometheus disk use](#prometheus-disk-use). | a quarter of the disk that holds Docker's data |
| `--offline` | ParallelCluster compute nodes on a custom AMI from `parallelcluster-setup/build-ami.sh` | The node installs from what the AMI holds and contacts no GitHub, container registry or package repository. See [Offline boot from a custom AMI](#offline-boot-from-a-custom-ami). | off: every boot downloads the monitoring tree from GitHub |
| `--pushgateway=on\|off` | head and login | `on` runs the Pushgateway on 127.0.0.1:9091, with its scrape job in Prometheus and its `/pushgateway/` route in nginx. `off` removes all three. See [The Pushgateway](#the-pushgateway). | `off`, or what an earlier run saved |
| `--imds-root-only` | AWS PCS login nodes | Only root can reach the instance metadata service, and with it the credentials of the node's role. It stays on through later runs and reboots. See [IAM instance profile permissions](#3-iam-instance-profile-permissions). | off: every account on the login node can use its role |
| `--proxy=URL` | every node of a cluster whose only way out is a proxy, when the node's environment doesn't name the proxy | The proxy's address, `http://<host>[:<port>]` or `https://<host>[:<port>]`. The installer saves it, uses it for its downloads, and gives it to the Docker daemon, when an image pull fails without it, and to the stack's calls to AWS. See [Clusters behind a proxy](#clusters-behind-a-proxy). | `HTTPS_PROXY` in the installer's environment, which ParallelCluster sets from the cluster's `Proxy` setting; else the proxy that an earlier run saved; else none |
| `--prometheus-memory-limit=SIZE` | head and login | The most memory that Prometheus may use, for example `6GB`. See [Prometheus memory use](#prometheus-memory-use). | half of the node's memory |
| `--dcgm-exporter-image=IMAGE` | GPU compute nodes | The dcgm-exporter image to run in place of the pinned one, for example a copy in a private registry. It must be dcgm-exporter 4.9.0 or later. The installer saves it, and later runs on the node keep it. See [NVIDIA profilers on GPU nodes](#nvidia-profilers-on-gpu-nodes) for the saved file. | the image that `compose/compute.gpu.yml` pins |
| `--no-gpu-profiling` | GPU compute nodes | dcgm-exporter doesn't collect its ten profiling metrics, so that NVIDIA's profilers can use the GPUs. See [NVIDIA profilers on GPU nodes](#nvidia-profilers-on-gpu-nodes). | off: dcgm-exporter collects every metric |

### Failed installs on compute nodes

By default, a failed monitoring install fails the node's bootstrap:
`post-install.sh` exits non-zero. On ParallelCluster, a compute node whose
`OnNodeConfigured` script fails is replaced, and repeated failures can put
the cluster in protected mode. ParallelCluster writes the script's error
output, with the `monitoring install FAILED with exit <n>` banner and the
last 80 lines of the installer's output, to the node's
`/var/log/parallelcluster/bootstrap_error_msg`. With CloudWatch cluster logs
on, the log stream `<host>.<instance-id>.bootstrap_error_msg` of the
cluster's log group keeps it after the node is gone.

**What the installer tries again.** On every node, a failure of these steps
is final only after several attempts:

- **Downloads:** the monitoring tree, the Docker Compose plugin, the Slurm
  exporter, the key of Docker's package repository, and the key and the
  repository definitions of the NVIDIA Container Toolkit. Four attempts, 5,
  15 and 30 s apart, each with 15 s to connect and 300 s in all, after a
  network error, a timeout or the HTTP status 408, 429 or 5xx. Each wait
  prints
  `WARN: could not download <url> (<error>): attempt <n> of 4 in <seconds> s`,
  and the fourth failure
  `ERROR: could not download <url> after 4 attempts: <error>`. Behind a
  proxy, the proxy can answer a request itself: with 503 or 504 when it
  can't reach the host, with 403 when its rules don't allow the host. The
  error then starts with `the proxy answered with HTTP status <status>`.
  Its 408, 429 and 5xx are tried again as above. Any other status of the
  proxy ends the download at the first attempt, with
  `ERROR: could not download <url> after 1 attempt: the proxy answered with HTTP status <status> (<error>). Not tried again. The hosts that a proxy must allow are in 'Network requirements' of README.md`:
  see [Network requirements](#network-requirements). The lines of the
  monitoring tree's download are in the output of `post-install.sh`, which
  downloads the tree before the install log starts. A node that
  can't reach GitHub at all fails, with a pinned version, after 50 s when
  its connections are refused, and after about 21 minutes when every
  attempt hangs until its limit. With `latest`, the lookup of the release
  fails first: after 15 s when its connections are refused, and after 105 s
  when its attempts hang.
- **Image pulls:** before Compose starts the containers, the installer
  pulls each image that the node doesn't have, with three attempts, 15 and
  45 s apart. Each wait logs
  `[monitoring-install] Could not pull <image> (<error>): attempt <n> of 3 in <seconds> s`,
  and the third failure
  `[monitoring-install][WARN] Could not pull <image> from <registry> after 3 attempts: <error>. This node needs HTTPS access to that registry: see 'Network requirements' in README.md`.
  On a head or login node the install then ends with
  `The monitoring stack's containers were not started or updated: <image> could not be pulled from <registry>`,
  and the stack is as the last install left it.
- **The package manager's locks on Ubuntu:** while another apt or dpkg
  process holds a lock, such as the daily unattended upgrade, the installer
  waits, for up to 10 minutes, and logs
  `[monitoring-install] apt-get <command>: another apt or dpkg process holds a lock (<apt's message>); trying again in 10 s`.

With `--offline`, a node downloads and pulls nothing.

**A container that doesn't stay up.** After Compose has started the
containers, the installer looks at each of them twice, 3 s apart on a
compute node or a RES desktop and 10 s apart on a head or login node. For a
container that restarts or has exited, it prints the container's status and
restarts, the listeners on its port and its last 20 log lines. The usual
cause is another process on the port, such as a node_exporter that the AMI
ships, on port 9100. After starts that failed, Docker waits before it
starts a container again, up to 60 s. When the installer finds a container
in that wait and nothing listens on its port, as right after you stopped
the other process, it logs
`[monitoring-install] The container <name> is not running yet: Docker waits up to 60 s before it starts a container again whose earlier starts failed, and nothing listens on port <port>. Waiting for Docker to start it, up to 65 s`,
waits for that start and then checks the container as any other. So the
installer can be run again as soon as the port is free. On a compute node
and on a RES desktop the install
goes on and succeeds, with one line,
`[monitoring-install][WARN] These containers of the monitoring stack don't stay up: <containers>. The install goes on. Until they run, this node's metrics are missing, or come from the process that holds the port`,
which is also in the node's journal
(`journalctl -t aws-parallelcluster-monitoring`). On a head or login node
the install fails: see below.

With `--compute-failure=continue`, a compute node whose install fails exits
0 and joins the cluster without monitoring, or with part of it, such as node
metrics without GPU metrics. The failure still shows:

- in the error output of `post-install.sh`: the
  `monitoring install FAILED with exit <n>` banner, the last 80 lines of the
  installer's output when the installer ran, and a line that starts with
  `WARN: monitoring install failed with exit <n> on this compute node (component: <component>); continuing because of --compute-failure=continue`.
  On a node of an AWS PCS node group with launch-template user data, that
  output is in the node's `/var/log/amazon/pcs/bootstrap.log` and in its
  journal, `journalctl -t user-data`: the PCS bootstrap sends the output
  of user data there, and `/var/log/cloud-init-output.log` doesn't have
  it. On a node launched outside PCS it is in
  `/var/log/cloud-init-output.log`. With a PCS node lifecycle action it is
  in
  `/var/log/amazon/pcs/lifecycle/actions/nodeBootstrapped/aws-parallelcluster-monitoring.log`.
  ParallelCluster keeps an `OnNodeConfigured` script's error output only
  when the script fails, so there the WARN line is only in the journal
  (below), and a `post-install.sh` re-run with the same arguments shows the
  error again;
- in `/var/log/parallelcluster-monitoring-install.log` on the node, when the
  installer ran: its output and its full command trace, which only root can
  read and which goes nowhere else. A failure in `post-install.sh` itself,
  such as a failed download or, with `--offline`, a missing bake marker,
  comes before the installer runs, so that log doesn't cover it;
- in the node's journal: `journalctl -t aws-parallelcluster-monitoring`.
  On ParallelCluster with CloudWatch cluster logs on, the WARN line is also
  in the node's system log stream (`<host>.<instance-id>.system-messages` on
  Amazon Linux);
- in monitoring. `post-install.sh` records the failed component in
  `/var/lib/prometheus/node-exporter/monitoring_install.prom`, as
  `aws_parallelcluster_monitoring_install_failed{component="<component>"} 1`,
  which node_exporter on the node exports. While node_exporter answers,
  for example on a GPU node whose dcgm-exporter didn't start, Prometheus on
  the head or login node raises the `MonitoringInstallFailed` alert for the
  node, with the component in its `component` label. When node_exporter
  doesn't answer, Prometheus raises `ComputeNodeNotMonitored` for the node
  after 15 minutes instead. Both alerts show in Grafana under **Alerting >
  Alert rules**, and in Prometheus at
  `https://localhost:8443/prometheus/alerts` through the SSM port forward
  (Option B of [Access Grafana](#access-grafana)). No Alertmanager is
  configured, so no notification is sent.

The component is the part of the install that failed: `download` (the
`latest` lookup, or the download or extraction of the monitoring tree),
`baked-tree` (with `--offline`, the tree or the bake marker in the AMI),
`installer` (the installer's checks of the platform, the node and the OS),
`container-runtime` (Docker or the Docker Compose plugin), `efa-collector`,
`nvidia-container-toolkit` (GPU nodes), `node-exporter` or `dcgm-exporter`
(an exporter whose container doesn't run, because its image couldn't be
pulled or Compose couldn't start it; `dcgm-exporter` also when its settings
couldn't be applied), or `exporters` (Compose failed, but the containers
run). The next install on the node that succeeds, such as a
`post-install.sh` re-run with the same arguments, deletes the file, and the
alert resolves.

Head and login nodes always fail on a failed install, with or without the
option, and so do [RES desktops](#monitoring-amazon-res-desktops) and nodes
that couldn't be identified. They print
`--compute-failure=continue applies to compute nodes only (this node: <role>); the failure is fatal`,
where `<role>` is, for example, `head`, `login`, `RES desktop` or
`not identified`.
`ComputeNodeNotMonitored` doesn't cover RES desktops, which Prometheus
scrapes in the `res_instances` job, so a failure kept on a desktop whose
node_exporter doesn't answer would show nowhere in monitoring.

Three installs fail since v3.6 that reported success before, while the
stack didn't work. Each ends `post-install.sh` with a non-zero exit status.
ParallelCluster and an AWS PCS node lifecycle action act on that status, so
there the platform shows the failure. With AWS PCS launch-template user
data the node joins the cluster all the same: the paragraph after the
table says where the failure shows. The line starts with
`[monitoring-install][ERROR]`:

| The install log ends with | Where | What to do |
|---|---|---|
| `These containers of the monitoring stack don't stay up: <containers>. See the listeners on their ports and their last log lines above. When another process holds a container's port, stop it or take it out of the image, and run the installer again` | head and login nodes | Each entry names a container, its status and restarts, and what holds its port, for example `node-exporter (status restarting, 2 restarts in 10 s; port 9100 is held by node_exporter[1234])`. Stop that process, or take it out of the AMI, and run the installer again. Without node-exporter the node has no cost and no Slurm snapshot series. An entry for `prometheus` also names the memory limit of its container, as the other possible cause: see [Prometheus memory use](#prometheus-memory-use) |
| `The PCS API gave no address for the Slurm controller of cluster <cluster-id>: privateIpAddress is '<answer>' and ipv6Address is '<answer>'. Prometheus on this login node scrapes Slurm's metrics at that address. Check that the cluster is ACTIVE and that this node's role allows pcs:GetCluster` | AWS PCS login nodes | Nothing is installed. Wait until the cluster is `ACTIVE`, then run the installer again or replace the node. Before, Prometheus scraped port 6817 of the login node itself, and the job panels read "No data" on v3.5, and 0 up to v3.4.5 |
| `The monitoring-role tag of this node is '<value>': it must be login, compute or none` | AWS PCS nodes with a launch template | Nothing is installed, and the node still joins the cluster (below). Correct the tag in the launch template. `--compute-failure=continue` doesn't keep this failure: the node's role is not known |

On AWS PCS with a node lifecycle action, the error handling behavior
`TERMINATE` that [standard configuration](#standard-configuration-node-lifecycle-actions)
sets makes PCS terminate and replace a node whose install fails. With
`--compute-failure=continue`, the action exits 0 on a compute node whose
install failed, so PCS keeps the node, without monitoring or with part of
it. With launch-template user data, AWS PCS doesn't act on the exit status
of the user data script: a node whose install fails joins the cluster in
either case and takes jobs, without monitoring or with part of it. There
the option changes the script's exit status, and adds the WARN line and
`monitoring_install.prom`. Without the option, the failure shows in three
places:

- on the node: `cloud-init status --long` names the failed `scripts-user`
  module under `detail`, and the installer's error line is in
  `/var/log/amazon/pcs/bootstrap.log` and in `journalctl -t user-data`. The
  first line, `status: error`, is no sign by itself: on some images another
  cloud-init module fails on every node;
- on the login node: the node's port 9100 target is down in
  `https://localhost:8443/prometheus/targets`, through the SSM port
  forward;
- in the alerts: `ComputeNodeNotMonitored` names the node after 15
  minutes.

On PCS, the option applies once the installer has identified the node as a
compute node. A failure before that, such as a failed `latest` lookup or
download, stays fatal in both configurations, so PCS still replaces a node
whose lifecycle action fails that way. On ParallelCluster,
`/etc/parallelcluster/cfnconfig` names the node type before the download, so
the option also covers a failed lookup or download.

`ComputeNodeNotMonitored` fires for every running compute node whose
node_exporter (port 9100) Prometheus can't scrape. So it also fires for the
nodes of a queue or node group that doesn't run the installer, when a
security group blocks port 9100 from the head or login node, and for a node
whose scrape is over the limit of 50,000 samples or 10 MB (see
[Security](#security)); the target's error on the Prometheus targets page
then says `sample limit exceeded` or `body size limit exceeded`.

ParallelCluster, in each `SlurmQueue`:

```yaml
CustomActions:
  OnNodeConfigured:
    Script: https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.2/post-install.sh
    Args:
      - v3.6.2
      - --compute-failure=continue
```

AWS PCS, in the compute node groups' node lifecycle action
(`monitoring-compute.json` in
[standard configuration](#standard-configuration-node-lifecycle-actions)):

```json
"arguments": ["v3.6.2", "--compute-failure=continue"]
```

AWS PCS, compute node user data:

```bash
#!/bin/bash
tmp="$(mktemp)" &&
    curl -fsSL https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.2/post-install.sh -o "${tmp}" &&
    bash "${tmp}" v3.6.2 --compute-failure=continue
```

### Installed versions

Every install that succeeds records the version that the node installed, in
`/var/lib/prometheus/node-exporter/monitoring_version.prom`, as
`aws_parallelcluster_monitoring_info{version="<version>"} 1`, which
node_exporter on the node exports. The version is the release tag, the
release that `latest` pointed to, the branch of an install from a branch,
or, with `--offline`, the version that the AMI holds.
A node reports the version `unknown` when a `post-install.sh` of a release
before v3.6 put the tree there. Such a copy records no version, also when
its argument installs v3.6 or a later release. That is a copy of
`post-install.sh` in Amazon S3 that a node lifecycle action or the user
data of an AWS PCS node group runs, or a `Script` URL of a cluster
configuration that names an earlier tag while `Args` name `latest` or a
later version.

Compute nodes that keep installing an older release than the head or login
node runs, from a pinned version in a queue's `Args` or from a custom AMI
with `--offline`, may lack the exporters and collectors that the dashboards
and rules of the head or login node expect. Compute nodes can also get
ahead: a head or login node keeps the release that it installed, and the
nodes of a queue that installs `latest` run each new release from their
next boot. Prometheus raises the `MonitoringVersionSkew` alert for a compute
node that has reported another version than the head or login node for 24
hours, older or newer, or none: a node of a release before v3.6 reports
none.

- **Compute nodes on an older release, or without a version.** After an
  upgrade of the head or login node to v3.6, the alert lists the compute
  nodes that still install an earlier release, a day later. It clears when
  they install the version of the head or login node, or `latest` while
  that is the release of the head or login node.
- **Compute nodes that report `unknown`.** The alert lists them a day
  after they boot, also when they install the release of the head or
  login node. Replacing such a node, or running the same copy of
  `post-install.sh` on it again, gives `unknown` again. It clears when the
  nodes boot with the `post-install.sh` of the release that they install:
  a new copy in Amazon S3, or a `Script` URL that names that release.
- **Compute nodes on a newer release.** After a new release, the alert
  lists the compute nodes that installed it with `latest`, a day after
  they boot. It clears when the head or login node is upgraded to that
  release, with the Upgrade command of the release's section of
  [CHANGELOG.md](CHANGELOG.md). Installing the version of the head or
  login node on these compute nodes clears it too, and takes them back a
  release.

The alert shows where the two alerts of
[Failed installs on compute nodes](#failed-installs-on-compute-nodes) show,
and the **Monitoring Health** dashboard lists the versions, and such
compute nodes without the 24 hours' wait.

To list the versions on the head or login node:

```bash
curl -s 'http://127.0.0.1:9090/api/v1/query?query=count%20by%20(version,instance_name)(aws_parallelcluster_monitoring_info)'
```

It prints one result per version and kind of node, such as
`{"metric":{"instance_name":"Compute","version":"v3.6"},"value":[<time>,"2"]}`
for two compute nodes on v3.6. The head or login node is
`"instance_name":"HeadNode"`.

### Prometheus disk use

Prometheus on the head or login node keeps its data in the `prometheus-data`
Docker volume, on the disk that holds Docker's data (`/var/lib/docker`,
usually the root volume). Prometheus deletes the oldest data once it is 15
days old, or once the data reaches a size cap, whichever comes first.

By default the cap is a quarter of the size of that disk, computed at
install and written in MiB. That is about 12 GiB on a 50 GiB root volume
and about 8 GiB on a 32 GiB one. Prometheus then can't fill the disk, and
the rest stays for the OS, the container images, Slurm, logs and, on
ParallelCluster, `/home`, which the head node exports from its root volume.
The 15-day time limit is the same as before.

To set the cap when you create the cluster, pass the option on the head
node or the login node.

ParallelCluster, under `HeadNode`:

```yaml
CustomActions:
  OnNodeConfigured:
    Script: https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.2/post-install.sh
    Args:
      - v3.6.2
      - --prometheus-retention-size=20GB
```

AWS PCS, login node user data:

```bash
#!/bin/bash
tmp="$(mktemp)" &&
    curl -fsSL https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.2/post-install.sh -o "${tmp}" &&
    bash "${tmp}" v3.6.2 --prometheus-retention-size=20GB
```

To change it on a running head or login node:

```bash
sudo PROMETHEUS_RETENTION_SIZE=20GB bash /opt/aws-parallelcluster-monitoring/installer/install.sh
```

The size is a whole number followed by `B`, `KB`, `MB`, `GB`, `TB`, `PB` or
`EB`. Prometheus reads these units as powers of 1024, so `20GB` is 20 GiB.
Any other value stops the install: `post-install.sh` exits with status 2
before it downloads anything, on every node, and an `install.sh` run stops
before it changes `prometheus.yml` or reloads Prometheus. Compute nodes
ignore a valid value.

The installer saves a value that you set in
`/etc/aws-parallelcluster-monitoring/prometheus.env`, and later runs and
upgrades use it. To go back to the default, delete that file and run the
installer again.

When you size the cap:

- Keep at least 24 hours of data. The Cluster Costs projection and the idle
  panels of the Cluster Summary dashboard read the last 24 hours.
- The cap counts the newest 2 to 3 hours of samples, which Prometheus keeps
  in its write-ahead log and never deletes to meet the cap. They take about
  7.4 bytes per sample, and older data about 1.6. So the newest 3 hours take
  about samples per second × 7.4 × 10,800 bytes, and when the cap is reached
  first, the rest of the cap holds about
  rest ÷ (samples per second × 1.6 × 86,400) days of older data.
- Compute nodes make most of the samples: Prometheus scrapes each one every
  5 seconds. On ParallelCluster 3.16.3 with Amazon Linux 2023, a c5.large
  compute node has 732 series, about 146 samples per second, and a
  g4dn.xlarge GPU node 864 series, about 173 samples per second. On
  ParallelCluster 3.16.4, with v3.6, a c6i.large had 734 series and a
  g4dn.xlarge 867.
  node_exporter adds about 22 series per vCPU: in our tests a c6i.large,
  with 2 vCPUs, had 741 series, and a c7i.48xlarge, with 192 vCPUs, 4,921.
  So a node with 96 vCPUs has about 2,800 series, about 560 samples per
  second. The head node and Prometheus itself add about 400 samples per
  second, and about 450 on ParallelCluster 3.16.4. On a running cluster,
  `rate(prometheus_tsdb_head_samples_appended_total[1h])` gives the samples
  per second, and `count by (instance_id) ({job="ec2_instances"})` the
  series of each node.
- With these numbers, the default cap holds 24 hours for up to about 410
  c5.large compute nodes with a 12 GiB cap, and about 260 with an 8 GiB cap,
  or for about 105 and 65 compute nodes with 96 vCPUs. For a larger cluster,
  give the head or login node a bigger root volume, so that the default cap,
  a quarter of the disk, grows with it (on ParallelCluster,
  `HeadNode/LocalStorage/RootVolume/Size`). Or set a larger cap, if the
  disk can hold it.

To see the cap in effect, open
`https://localhost:8443/prometheus/api/v1/status/runtimeinfo` through the
SSM port forward (Option B of [Access Grafana](#access-grafana)) and read
`storageRetention`, for example `15d or 12GiB492MiB`. Each installer run
also prints the line
`Prometheus keeps 15 days of data, or less once it reaches <size>`, and
`/var/log/parallelcluster-monitoring-install.log` keeps it from the last
`post-install.sh` run, at cluster creation or at an upgrade. A re-run of
`install.sh`, as above, prints the line in its own output and doesn't write
the install log, so after such a re-run the log still names the previous
cap: read `storageRetention` instead.

### Prometheus memory use

Prometheus keeps the newest two to three hours of every series in memory.
Its container on the head or login node has a memory limit: by default half
of the node's memory, computed at install in whole MiB. Prometheus sets its
own Go memory limit to 90% of the container's, so near the limit it first
frees memory harder. When it reaches the limit all the same, the kernel
stops Prometheus inside its container, Docker starts it again, and
Prometheus replays its write-ahead log: the dashboards have a gap of a
minute or two. If the cluster needs more than the limit, that repeats.
slurmctld, the users' sessions and the rest of the stack keep their memory.
Before v3.6 nothing bounded Prometheus: on a cluster with more series than
the node could hold, it took the node's memory, and the kernel then chose
what to stop.

What a limit holds: on a cluster with 100 compute nodes, Prometheus needed
about 130 MB plus 4 KB per series, as a minimum. Queries and compactions
add to that. So a Go memory limit holds at most about
(limit − 130 MB) ÷ 4 KB series:

| Memory of the head or login node | Default limit | Go memory limit | Series, at most | For example |
|---|---|---|---|---|
| 4 GiB | 1.9 GiB | 1.7 GiB | about 420,000 | 500 compute nodes with 2 vCPUs |
| 8 GiB | 3.8 GiB | 3.4 GiB | about 880,000 | 1,100 compute nodes with 2 vCPUs, or 320 with 96 vCPUs |

[Prometheus disk use](#prometheus-disk-use) has the series per compute
node. On a running cluster, the queries
`process_resident_memory_bytes{job="prometheus_server"}` and
`prometheus_tsdb_head_series` give the memory that Prometheus uses and the
number of its series. Each installer run prints
`Prometheus may use up to <n> MiB of memory`.

To set the limit when you create the cluster, pass the option on the head
node or the login node.

ParallelCluster, under `HeadNode`:

```yaml
CustomActions:
  OnNodeConfigured:
    Script: https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.2/post-install.sh
    Args:
      - v3.6.2
      - --prometheus-memory-limit=6GB
```

AWS PCS, in the login node group's node lifecycle action
(`monitoring-login.json` in
[standard configuration](#standard-configuration-node-lifecycle-actions)):

```json
"arguments": ["--role", "login", "v3.6.2", "--prometheus-memory-limit=6GB"]
```

AWS PCS, login node user data:

```bash
#!/bin/bash
tmp="$(mktemp)" &&
    curl -fsSL https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.2/post-install.sh -o "${tmp}" &&
    bash "${tmp}" v3.6.2 --prometheus-memory-limit=6GB
```

To change it on a running head or login node:

```bash
sudo PROMETHEUS_MEMORY_LIMIT=6GB bash /opt/aws-parallelcluster-monitoring/installer/install.sh
```

The size is a whole number followed by `MB` or `GB`, read as powers of
1024, so `6GB` is 6 GiB. Any other value stops the install:
`post-install.sh` exits with status 2 before it downloads anything, on
every node, and an `install.sh` run stops before it changes `prometheus.yml`
or a container. Compute nodes ignore a valid value. A new limit recreates
the `prometheus` container, which leaves a gap of some seconds in the
dashboards, or of minutes on a large Prometheus while it replays its
write-ahead log.

The installer saves a value that you set in
`/etc/aws-parallelcluster-monitoring/prometheus-memory.env`, and later runs
and upgrades use it. To go back to the default, delete that file and run
the installer again.

**Upgrades.** The upgrade to v3.6 puts a Prometheus that ran without a
limit under the default one. Where that Prometheus already uses more than
80% of the default, the installer sets the limit to the node's whole memory
instead, saves it in that file and warns, with both numbers:
`Prometheus has run without a memory limit and uses <n> MiB, more than 80% of the default limit of <n> MiB (half of this node's memory)`.
For Prometheus on that node, nothing changes then, and the three ways out
below apply.

To see whether Prometheus was stopped and started again:

```bash
sudo docker inspect -f '{{.State.OOMKilled}} {{.RestartCount}}' prometheus
```

It prints `false 0` while nothing stopped Prometheus. The number counts how
often Docker has started the container again since the installer created
it: a stop at the limit adds one, and so does any other crash. For a stop
at the limit, the kernel's log has a line with
`Memory cgroup out of memory` that names `prometheus`. The first word is
`true` only between such a stop and the next start.

**An install that ends at the limit.** After it has started the containers,
the installer waits for Prometheus and then checks that every container
stays up. At the end of the install it waits for Prometheus again, before it
reloads its configuration. When the limit stops Prometheus meanwhile, the
install fails. That can happen with a limit that is too low for the cluster,
and at an upgrade, if Prometheus needs more memory while it replays its
write-ahead log than it used before. Prometheus logs nothing when the kernel
stops it, and its container then looks as it does when another process holds
port 9090. So the last line of the install names the limit, in one of three
forms.

From the first wait, next to that other cause:
`Prometheus is not serving on 127.0.0.1:9090 (container <status>, <n> restarts in 60 s); another process may hold port 9090, or the kernel may have stopped Prometheus at the memory limit of its container, <n> MiB: see 'Prometheus memory use' in README.md`

From the check of the containers:
`These containers of the monitoring stack don't stay up: prometheus (status <status>, <n> restarts in 10 s; …; the kernel may have stopped Prometheus at the memory limit of its container, <n> MiB: see 'Prometheus memory use' in README.md). …`

From the wait at the end of the install. A Prometheus that runs and still
replays its write-ahead log after 60 s passes the first wait with a warning,
so a stop later in a long replay ends here:
`Prometheus is not up (<status>/<n>; RestartCount was <n>); see 'docker logs prometheus'; the kernel may have stopped Prometheus at the memory limit of its container, <n> MiB: see 'Prometheus memory use' in README.md`

When Docker has started Prometheus again during the reload that follows, the
line about the reload ends with the same words about the limit. A Prometheus
that was ready again in time has loaded the new configuration at its start.
The install then goes on, and that line is a warning in place of
`Prometheus reloaded its configuration (SIGHUP), without a restart`:
`Docker started Prometheus again during the reload: Prometheus loaded its configuration at that start, not with SIGHUP; see 'docker logs prometheus'; the kernel may have stopped Prometheus at the memory limit of its container, <n> MiB: see 'Prometheus memory use' in README.md`

The kernel's log line above tells whether it was the limit. After a stop at
the limit, run the installer again with a higher limit: with
`PROMETHEUS_MEMORY_LIMIT`, as above, or with `--prometheus-memory-limit=SIZE`
among the arguments of `post-install.sh`.

When Prometheus reaches its limit, there are three ways out: a head or
login node with more memory, which raises the default; a higher limit, as
above, where the node's other processes leave room for it; or fewer series,
for example without the per-user and per-account Slurm metrics
([docs/slurm-metrics.md](docs/slurm-metrics.md#cost)).

### The Pushgateway

The [Pushgateway](https://github.com/prometheus/pushgateway) takes metrics
that scripts push to it, and Prometheus scrapes them from it. The
monitoring stack pushes nothing itself, so the Pushgateway is off unless
you turn it on. Up to v3.4.4 it always ran.

- **Off**, the default: no Pushgateway container, no `pushgateway` scrape
  job in Prometheus and no `/pushgateway/` route in nginx, which answers
  404 there. Nothing of the stack listens on 127.0.0.1:9091. An install
  with the Pushgateway off also removes the container that an earlier
  install started.
- **On**: the Pushgateway listens on 127.0.0.1:9091, Prometheus scrapes it,
  and nginx serves `/pushgateway/` to local clients only: the node itself
  and SSM port forwarding. Every local account of the node can push to it;
  [Security](#security) says what Prometheus keeps of a push.

To turn it on when you create the cluster, add `--pushgateway=on` to the
head node's `Args`, or to the login node's lifecycle action arguments or
user data, after the version, like the options above. To turn it on or off
on a running head or login node:

```bash
sudo PUSHGATEWAY=on bash /opt/aws-parallelcluster-monitoring/installer/install.sh
```

The installer saves the choice in
`/etc/aws-parallelcluster-monitoring/pushgateway.env`, and later runs and
upgrades keep it; `PUSHGATEWAY=off` turns it off again. A value other than
`on` or `off` stops the install: `post-install.sh` exits with status 2
before it downloads anything, on every node, and an `install.sh` run stops
before it starts a container. Compute nodes and RES desktops ignore a valid
value. The option exists from `v3.4.5` on: an earlier release doesn't know
it, and stops with exit status 2.

The Pushgateway keeps what was pushed in memory only. When its container
goes, at a switch to off or when an upgrade replaces it, the pushed metrics
go too, and the scripts must push again. Prometheus keeps the samples that
it already scraped.

### Reloading Prometheus by hand

Prometheus reads `prometheus.yml` and its rule files when it starts and when
it reloads its configuration, and every installer run reloads it. After you
change these files yourself in `/opt/aws-parallelcluster-monitoring/prometheus/`
on the head or login node, reload Prometheus with this command. It doesn't
restart the container:

```bash
sudo sh -c 'if pid="$(docker inspect -f "{{.State.Pid}}" prometheus)" &&
        [ "$(cat "/proc/${pid}/comm" 2>/dev/null)" = prometheus ]; then
    docker exec prometheus kill -s HUP "${pid}" && echo "Sent SIGHUP to Prometheus (pid ${pid})"
else
    echo "The prometheus container is not running: nothing was signaled" >&2
    exit 1
fi'
```

It sends SIGHUP only to the process that Docker reports for the `prometheus`
container, and only when that process is Prometheus. When the container isn't
running, it signals nothing, prints
`The prometheus container is not running: nothing was signaled` and exits with
status 1. Don't use `docker kill -s HUP prometheus`: Docker then records the
container as stopped by hand and doesn't start it again at the next boot.

The signal is sent from inside the container, with `docker exec`, as the
installer sends it, so it doesn't depend on what confines the shell that
runs the command: over SSH, from Session Manager or through Run Command.
The command that this section printed up to v3.6.1 sent the signal from the
shell itself. On Ubuntu, AppArmor refuses that signal from a shell that
Systems Manager started: through Run Command, that command ended with
`sh: 3: kill: Permission denied` and exit status 1.

To check the reload:

```bash
curl -s http://127.0.0.1:9090/api/v1/status/runtimeinfo | grep -o -e '"reloadConfigSuccess":[a-z]*' -e '"lastConfigTime":"[^"]*"'
```

It prints `"reloadConfigSuccess":true` and, in `lastConfigTime`, the time of
the last successful load, in UTC. When Prometheus rejects the new
configuration, it keeps running the previous one, and the check prints
`"reloadConfigSuccess":false`.

### Clusters behind a proxy

On a cluster whose only way out is an HTTP proxy, such as a ParallelCluster
cluster with `Networking/Proxy/HttpProxyAddress`, the installer uses the
proxy for its downloads and gives it to the Docker daemon and to the parts
of the stack that call AWS. The proxy must allow the hosts of
[Network requirements](#network-requirements).

**Where the proxy comes from.** The first of these that names one:

1. `--proxy=URL` among the arguments of `post-install.sh`. It is for a node
   whose environment names no proxy: an AWS PCS node lifecycle action can't
   set a variable. On a node whose environment names another proxy, the
   option's is used and saved.
2. `HTTPS_PROXY`, or `https_proxy`, in the installer's environment.
   ParallelCluster sets it for the `OnNodeConfigured` script from the
   cluster's `Proxy` setting, so such a cluster needs no option.
3. The address that an earlier run saved in
   `/etc/aws-parallelcluster-monitoring/proxy.env`. `sudo` and Systems
   Manager start a command without the variables of the first boot, so
   without the file an upgrade or a re-run would have no way out.

The address is `http://<host>[:<port>]` or `https://<host>[:<port>]`.
`NO_PROXY` keeps its entries and gets `localhost`, `127.0.0.1` and
`169.254.169.254`, so that requests to the stack itself and to the instance
metadata service stay direct.

**What uses it:**

| What | How |
|---|---|
| The installer's downloads, the package managers and the AWS CLI | The environment of the run |
| The Docker daemon | Only after an image pull that failed without it, whatever the reason, and only when Docker has no proxy of its own. The installer then writes `/etc/systemd/system/docker.service.d/aws-parallelcluster-monitoring-proxy.conf`, restarts Docker, which starts the node's containers again, and pulls again. A node that also has a direct route pulls directly until a pull fails: from then on its Docker daemon pulls through the proxy, which must allow the registries |
| Prometheus | For EC2 service discovery only. Scrapes stay direct |
| cloudwatch-exporter | For its calls to CloudWatch. It sends them through the proxy whatever `NO_PROXY` says, so the proxy must allow `monitoring.<region>.amazonaws.com`, also where `NO_PROXY` takes the AWS endpoints out of the proxy |
| Grafana | For everything that it sends out, because the saved file is in the environment of its container: the calls of its CloudWatch data source (Cluster Logs); with [Cognito SSO](#optional-cognito-sso), the sign-in's requests to the user pool's domain, which the proxy must allow; and the one download of its own, from `grafana.com` and `storage.googleapis.com` ([Network requirements](#network-requirements)). Its queries to Prometheus stay direct |
| The cost collector, and the two jobs that read the Grafana admin password and the Cognito settings from Parameter Store | Their systemd units read the saved file |

The three containers get the saved file through `compose/head.yml`. So a
head or login node always has the file, empty when the node has no proxy,
and the first run that names a proxy, or another one, recreates the three
containers.

On ParallelCluster, the Cluster Logs dashboard reads the log groups that
ParallelCluster's own CloudWatch agent fills. In our tests with
ParallelCluster 3.16.3 and 3.16.4 that agent didn't use the cluster's
proxy. So behind
a proxy the dashboard stays empty unless the VPC has an endpoint for
CloudWatch Logs, while Grafana's own queries go through the proxy.

AWS PCS, in a node lifecycle action. PCS downloads the script itself, so
where the node can't reach GitHub without the proxy, host `post-install.sh`
in Amazon S3, as for every lifecycle script stored there:

```json
"arguments": ["--role", "login", "v3.6.2", "--proxy=http://<proxy>:<port>"]
```

AWS PCS, user data:

```bash
#!/bin/bash
tmp="$(mktemp)" &&
    curl -fsSL --proxy http://<proxy>:<port> https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.2/post-install.sh -o "${tmp}" &&
    bash "${tmp}" v3.6.2 --proxy=http://<proxy>:<port>
```

To check, on the head or login node:

```bash
cat /etc/aws-parallelcluster-monitoring/proxy.env
sudo docker info --format '{{.HTTPSProxy}}'
curl -s http://127.0.0.1:9090/api/v1/targets | grep -o '"health":"[a-z]*"' | sort | uniq -c
```

1. The first command prints the six lines of the saved file: `HTTPS_PROXY`,
   `https_proxy`, `HTTP_PROXY`, `http_proxy`, `NO_PROXY` and `no_proxy`.
   Without a proxy it prints nothing.
2. The second prints the proxy of the Docker daemon. It prints an empty
   line when Docker has none, which is also the case on a node that could
   pull its images without the proxy.
3. The third counts Prometheus's scrape targets by health. With EC2 service
   discovery through the proxy, the `"health":"up"` line counts the compute
   nodes next to the node's own services. Without it, Prometheus finds no
   compute node. A `"health":"down"` line is there on every cluster that
   has a compute node without a GPU: port 9400 of each compute node is a
   target, and only a GPU node answers there.

To set or change the proxy on a running ParallelCluster or AWS PCS node:

```bash
sudo HTTPS_PROXY=http://<proxy>:<port> bash /opt/aws-parallelcluster-monitoring/installer/install.sh
```

To stop using a proxy:

```bash
sudo rm -f /etc/aws-parallelcluster-monitoring/proxy.env
sudo bash /opt/aws-parallelcluster-monitoring/installer/install.sh
```

These two commands are for a node that has another way out. On a node
whose only way out is the proxy, the run without it reaches neither GitHub
nor AWS: in our tests it removed the Cluster Logs dashboard, with
`WARN: could not resolve PC log group (logging disabled?); removing Logs dashboard`,
ended with exit status 1 at the download of the Slurm exporter, and
Prometheus found no compute node. Set the proxy again with the command
above.

On an [Amazon RES desktop](#2-run-the-exporters-on-the-res-desktops), name
the environment in both, as the desktop's install does. The installer knows
a desktop by it: without it, the two commands above save or remove the
file and then end with `Cannot detect platform` and exit status 1. To set
or change the proxy on a desktop:

```bash
sudo RES_ENVIRONMENT_NAME=<your-res-env-name> HTTPS_PROXY=http://<proxy>:<port> bash /opt/aws-parallelcluster-monitoring/installer/install.sh
```

To stop using a proxy on a desktop:

```bash
sudo rm -f /etc/aws-parallelcluster-monitoring/proxy.env
sudo RES_ENVIRONMENT_NAME=<your-res-env-name> bash /opt/aws-parallelcluster-monitoring/installer/install.sh
```

The Docker daemon keeps its drop-in until you delete that file and restart
Docker, which restarts the node's containers. On ParallelCluster, a node
that runs the custom action again, with the cluster's `Proxy` setting in
its environment, saves the proxy again.

Not supported:

- **A proxy that needs a user name or a password.** `--proxy` refuses such
  an address, with exit status 2. One in the environment gets a warning: the
  install uses it for its own downloads, saves it nowhere and gives it
  neither to Docker nor to the stack, because local accounts can read the
  saved file, Docker's unit and the containers' environment.
- **A proxy that re-signs TLS** with a certificate authority of its own:
  the containers don't trust it.

An AMI created from a node that has the saved file carries the proxy to
the instances launched from it.

### Network requirements

The nodes need outbound HTTPS, port 443, to these hosts: directly, through
a NAT gateway or through a proxy. An allow list needs them all.

| For | Hosts | Nodes |
|---|---|---|
| `post-install.sh` and the monitoring tree | `raw.githubusercontent.com`, `github.com`, `codeload.github.com` | Every node, at every boot. Not with [`--offline`](#offline-boot-from-a-custom-ami) |
| The Docker Compose plugin on Amazon Linux, and the Slurm exporter on ParallelCluster head nodes without native Slurm metrics | `github.com`, `release-assets.githubusercontent.com` | Nodes whose AMI doesn't hold them |
| Container images | `quay.io`; `nvcr.io` on GPU nodes; `registry-1.docker.io` and `auth.docker.io` on head and login nodes; and the storage hosts that these registries redirect to, which depend on the Region. In us-east-1: `docker-images-prod.s3.dualstack.us-east-1.amazonaws.com` and `s3.us-east-1.amazonaws.com` | Nodes whose AMI doesn't hold the images |
| Packages | The operating system's repositories; `download.docker.com` on Ubuntu and Enterprise Linux; `nvidia.github.io` on GPU nodes | Nodes whose AMI doesn't hold Docker and, on GPU nodes, the NVIDIA Container Toolkit |
| AWS | The Regional endpoints of Amazon EC2 (`ec2`), CloudWatch (`monitoring`), CloudWatch Logs (`logs`), Systems Manager (`ssm`) and AWS STS (`sts`); of AWS PCS (`pcs`) on that platform; and `api.pricing.us-east-1.amazonaws.com` | Head and login nodes |
| Sign-in with [Cognito SSO](#optional-cognito-sso) | The domain of the user pool: `<prefix>.auth.<region>.amazoncognito.com`, or its custom domain. Grafana exchanges the code of every sign-in there | Head and login nodes with Cognito SSO |

Grafana also asks three hosts that the stack doesn't need, so an allow list
can leave them out. When it first starts on a new data volume, it downloads
the Metrics Drilldown app from `grafana.com` and `storage.googleapis.com`,
and logs an error when it gets no answer: no dashboard of the stack uses
that app. Its CloudWatch data source asks `oam.<region>.amazonaws.com`
whether the account is a monitoring account of CloudWatch cross-account
observability, and takes it for an ordinary account when it gets no answer.
The HeadNode's policy allows that question, `oam:ListSinks`, so that
CloudTrail records no refusal for it. Without an answer from that host, the
question fails before it reaches AWS.

Compute nodes call no AWS API for monitoring, and pull nothing from Docker
Hub (`registry-1.docker.io`), which limits anonymous pulls per source
address.

### NVIDIA profilers on GPU nodes

On GPU nodes, dcgm-exporter collects ten profiling metrics, the
`DCGM_FI_PROF_*` lines of `dcgm/counters.csv`: SM activity and occupancy,
tensor, DRAM and graphics pipe activity, FP64, FP32 and FP16 activity and
PCIe throughput. While it collects them, it holds each GPU's performance
counters, and NVIDIA's own profilers can't use them. Nsight Compute ends
with
`Profiling failed because a driver resource was unavailable. Ensure that no other tool (like DCGM) is concurrently collecting profiling data.`,
and Nsight Systems refuses its GPU metrics with `Already under profiling`.
That holds on every monitored GPU node. Where only administrators may use
the counters, which is the driver's default, it reaches those who profile
with `sudo`. Where the cluster opens the counters to every user, it reaches
every user.

There are two ways around it:

- **For the nodes whose users profile: `--no-gpu-profiling`.** Pass it to
  `post-install.sh` on those GPU nodes, as any
  [installer option](#installer-options). dcgm-exporter then starts with a
  counters file without the ten metrics, and the profilers work next to it.
  The price: for those nodes, the eight panels of GPU Node Details that
  show these metrics stay empty: **SM activity**, **SM occupancy**,
  **Tensor pipeline activity**, **Memory interface activity**, **SM
  activity and occupancy by GPU**, **Tensor, memory interface and graphics
  engine by GPU**, **Floating-point pipelines by GPU** and **PCIe traffic
  by GPU**. Every other GPU metric is collected as before.
- **For one session: stop the exporter,** as root, with
  `sudo docker stop nvidia-dcgm`, and start it afterwards with
  `sudo docker start nvidia-dcgm`. The GPU dashboards have a gap for that
  node meanwhile.

ParallelCluster, in the `SlurmQueue` of those nodes:

```yaml
CustomActions:
  OnNodeConfigured:
    Script: https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.2/post-install.sh
    Args:
      - v3.6.2
      - --no-gpu-profiling
```

AWS PCS, in the node lifecycle action of those compute node groups:

```json
"arguments": ["v3.6.2", "--no-gpu-profiling"]
```

AWS PCS, compute node user data:

```bash
#!/bin/bash
tmp="$(mktemp)" &&
    curl -fsSL https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.2/post-install.sh -o "${tmp}" &&
    bash "${tmp}" v3.6.2 --no-gpu-profiling
```

The installer saves the switch in
`/etc/aws-parallelcluster-monitoring/dcgm-exporter.env`, next to the image
of `--dcgm-exporter-image`, and later runs on the node keep both. To go
back to every metric and to the pinned image, delete that file and run the
installer again. Don't make the container again with `docker compose` by
hand: without the installer's variables, Compose starts it with the pinned
image and every metric.

To check, on the GPU node:

```bash
sudo docker inspect -f '{{.Config.Image}}' nvidia-dcgm
curl -s http://127.0.0.1:9400/metrics | grep -c '^DCGM_FI_PROF_'
```

The first command prints the image that runs. The second counts the
profiling series that the exporter serves: `0` with the switch, and more
without it.

### Offline boot from a custom AMI

With `--offline`, a ParallelCluster compute node on a custom AMI built with
`parallelcluster-setup/build-ami.sh` boots and starts monitoring from what
the AMI holds, without contacting GitHub, a container registry or a package
repository. The queue reads `post-install.sh` from your S3 bucket; see
[Offline boot mode](docs/custom-ami.md#offline-boot-mode) for the
requirements, the queue configuration and the failure messages.

## What the stack costs in CloudWatch

Two parts of the stack call Amazon CloudWatch, and AWS bills these calls.
Cluster Costs doesn't count them.

### Cluster Logs

On ParallelCluster with CloudWatch logs on, each logs panel of the Cluster
Logs dashboard runs one CloudWatch Logs Insights query when it loads. Grafana
loads the panels that are in view, at the opening of the dashboard, at each
manual refresh, and when the time range or the filter text changes. The
dashboard has seven logs panels.

Each query scans the cluster's whole log group over the dashboard's time
range, also for a panel that shows only some of the log streams. CloudWatch
Logs bills a query by the GB of log data that it scans. So the dashboard opens
on the last hour and doesn't refresh on its own. Up to v3.4.5 it opened on
the last 12 hours and refreshed every 30 seconds while its tab was visible.
A longer time range, or an automatic refresh that you set in Grafana, scans
more.

To see what the queries scanned, list them from a workstation. `<group>` is
the cluster's log group, which the CloudWatch console lists as
`/aws/parallelcluster/<cluster-name>-<creation time>`:

```bash
aws logs describe-queries --region <region> --log-group-name <group> --max-results 20
aws logs get-query-results --region <region> --query-id <query-id> --query statistics
```

The first command lists the latest queries on the log group with their IDs.
The second prints the statistics of one of them, `bytesScanned` among them.

### The CloudWatch exporter

cloudwatch-exporter feeds the Storage dashboard. It runs on every
ParallelCluster head node and every AWS PCS login node that runs the stack,
and it sends its requests whether or not anyone opens the dashboard. It asks
for every FSx for Lustre and Amazon EFS file system that has CloudWatch data
in the account and Region: the file systems of other clusters are among
them, and a deleted file system stays for up to three hours. So the number of
requests grows with the Region's file systems, and each cluster's monitoring
node sends them again.

Requests of one monitoring node:

| Request | How often | How many |
|---|---|---|
| `ListMetrics` | every 11 minutes | 17, one for each metric of `cloudwatch-exporter/config.yml`. More when a listing has more than one page |
| `GetMetricStatistics` for an FSx for Lustre file system | every minute | 7, plus 1 for each metadata server, 1 for each object storage server, and 1 for each storage target where the file system publishes `DiskIopsUtilization` |
| `GetMetricStatistics` for an EFS file system | every minute | up to 9: 3 for its connections, I/O limit and permitted throughput, up to 3 for its read, write and metadata bytes, which count only when the file system had such traffic in the last three hours, and up to 3 for its size by storage class |

For example, a Region with one FSx for Lustre file system that has one
metadata server, one object storage server and three storage targets, and one
EFS file system in use, makes 12 + 9 = 21 `GetMetricStatistics` requests a
minute and 1.55 `ListMetrics` requests a minute. That is about 970,000
requests in 30 days for each monitoring node. A Persistent 2 file system of
2.4 TiB is such a file system: its three storage targets are one metadata
target and two object storage targets.

Up to v3.4.5 the exporter sent no request for file servers and storage
targets, and the Storage dashboard's four utilization panels had no data. It
sent 18 `ListMetrics` requests every minute, and asked for one more EFS
metric and three more EFS storage classes. So the exporter now sends fewer
requests than v3.4.5 where the Region's FSx for Lustre file systems are
small, and more where they are large: more once these file systems have more
than about 16 file servers and storage targets together, plus up to 4 for
each EFS file system.

These requests grow with the size of a file system. FSx for Lustre gives a
Persistent 2 file system without EFA one object storage server for each
2.4 TiB of storage
([IP addresses for file systems](https://docs.aws.amazon.com/fsx/latest/LustreGuide/using-fsx-lustre.html#ip-addesses-for-fs)
in the FSx for Lustre User Guide). With two object storage targets for each
server, as the file system above has, a file system of 96 TiB has 40 object
storage servers and 80 object storage targets, besides its metadata servers
and targets. That is more than 120 requests a minute for its utilization
metrics: more than 5 million requests in 30 days for each monitoring node.

To measure the requests, read the exporter's own counter on the head or
login node, twice, 10 minutes apart:

```bash
curl -s http://127.0.0.1:9106/metrics | grep cloudwatch_requests_total
```

It prints the counter's two comment lines, and one line for each kind of
request and namespace, such as
`cloudwatch_requests_total{action="getMetricStatistics",namespace="AWS/FSx",} 189.0`.
The difference between the two readings is the number of requests in 10
minutes.

To leave the utilization requests out, when they cost more than the four
utilization panels are worth to you, take the three utilization metrics out
of the exporter's configuration on the head or login node. In
`/opt/aws-parallelcluster-monitoring/cloudwatch-exporter/config.yml`, delete
the entries whose `aws_metric_name` is `DiskIopsUtilization`,
`FileServerDiskThroughputUtilization` and `CPUUtilization`: each entry goes
from its `- aws_namespace: AWS/FSx` line to the blank line after it. Then
restart the exporter, which reads the file only when it starts:

```bash
sudo docker restart cloudwatch-exporter
```

The two stats, CPU Utilization and Disk IOPS Util %, then read "No data"
within about a minute, from Prometheus's next scrape of the exporter. The
two graphs, FSx Disk Throughput Utilization % and FSx CPU Utilization %, end
at the restart and keep the earlier samples of their time range: they read
"No data" once the dashboard's time range starts after the restart. The
other panels don't change. An upgrade puts the release's file back, and
doesn't restart the exporter. So the exporter keeps your configuration until
it next starts, and then reads the release's file. Make the change again
after each upgrade.

### Prices

CloudWatch bills `GetMetricStatistics` and `ListMetrics` by the number of API
requests, and CloudWatch Logs bills Logs Insights queries by the GB of data
scanned. [Amazon CloudWatch pricing](https://aws.amazon.com/cloudwatch/pricing/)
lists both prices for each Region, with the free tier.

The exporter's replacement is planned for a later major release, so that
CloudWatch is queried only while someone looks at the Storage dashboard.

## Monitoring Amazon RES desktops

If you run [Amazon Research and Engineering Studio
(RES)](https://aws.amazon.com/hpc/res/) alongside a ParallelCluster or PCS
cluster, you can monitor RES VDI desktops on the **same** monitoring stack —
useful for rightsizing (e.g. spotting an overprovisioned `g5.48xlarge` whose
GPUs sit idle). RES desktops appear in their own **RES Node List** /
**RES Node Details** dashboards, separate from the Slurm compute fleet.

This is fully opt-in: nothing changes unless you set `RES_ENVIRONMENT_NAME`.

> **Where Amazon RES stands.** RES 2026.09 is the final release of Amazon
> RES. AWS supports it until 2027-09-30 and has closed it to new adoption;
> see [Amazon RES end of support](https://docs.aws.amazon.com/res/latest/ug/res-end-of-support.html).
> Until that date this project keeps RES monitoring working and fixes its
> bugs, and adds nothing new to it. After that date it removes RES
> monitoring.

### 1. Enable RES discovery on the monitoring node

On the ParallelCluster head node (or PCS login node) already running the
stack, re-run the installer with `RES_ENVIRONMENT_NAME` set to your RES
environment name (the value of the `res:EnvironmentName` tag RES puts on its
resources):

```bash
sudo RES_ENVIRONMENT_NAME=<your-res-env-name> bash /opt/aws-parallelcluster-monitoring/installer/install.sh
```

This adds a `res_instances` Prometheus scrape job that discovers every
running instance tagged `res:EnvironmentName=<your-res-env-name>` and labels
them `instance_name="RES"`. The installer reloads Prometheus itself, so the
job takes effect without a manual restart. The head node's policy already
allows what EC2 service discovery reads in the cluster's Region,
`ec2:DescribeInstances` and, from the release after v3.6.1,
`ec2:DescribeAvailabilityZones`, so no IAM change is needed when RES is in
the same region.

The installer saves the name in
`/etc/aws-parallelcluster-monitoring/res.env`. Every later run adds the job
again from the saved name, without the variable, on ParallelCluster and on
AWS PCS: an `install.sh` re-run, a `post-install.sh` re-run and an upgrade.
A run with `RES_ENVIRONMENT_NAME` set to another name replaces the saved
name and the job, so `prometheus.yml` holds one RES job, for the last name
given. A name is saved when it starts with a letter or a digit and holds
only letters, digits, spaces and `+ - = . _ : / @`, up to 256 characters.
Any other name works for that run, with a warning, and isn't saved.

To check that discovery is on:

```bash
grep -c "job_name: 'res_instances'" /opt/aws-parallelcluster-monitoring/prometheus/prometheus.yml
cat /etc/aws-parallelcluster-monitoring/res.env
```

It prints `1` and `RES_ENVIRONMENT_NAME=<your-res-env-name>`.

> **Upgraded from v3.4.3 or earlier?** Up to v3.4.3 the name was not saved.
> A `post-install.sh` re-run without the variable removed the job without a
> message, and so did every run without it on AWS PCS. The upgrade commands
> in the release notes of v3.4.1, v3.4.2 and v3.4.3 are such re-runs. If the
> check prints `0`, run the command above once more. An upgrade to `v3.4.4`
> or later keeps a job that is still there: it reads the name from the job
> before it replaces `prometheus.yml`.

To turn RES discovery off, delete the saved name and the job, then re-run
the installer:

```bash
sudo rm -f /etc/aws-parallelcluster-monitoring/res.env
sudo sed -i '/^# BEGIN res_instances/,/^# END res_instances/d' /opt/aws-parallelcluster-monitoring/prometheus/prometheus.yml
sudo bash /opt/aws-parallelcluster-monitoring/installer/install.sh
```

### 2. Run the exporters on the RES desktops

Add the installer to your **RES project launch script** (RES → Project →
launch template, Linux script) so each desktop runs node_exporter (and
dcgm-exporter on GPU desktops):

```bash
tmp="$(mktemp)" &&
    curl -fsSL https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.2/post-install.sh -o "${tmp}" &&
    RES_ENVIRONMENT_NAME=<your-res-env-name> bash "${tmp}" v3.6.2
```

Always pass `RES_ENVIRONMENT_NAME` on RES desktops, as above: the installer
detects a RES desktop from it. Without it, the installer can only read the
`res:EnvironmentName` instance tag through IMDS, which works only when the
launch template enables instance metadata tags
(`InstanceMetadataTags=enabled`), and the launch templates that RES creates
don't. Already-running desktops can be enrolled by running the same
command over SSM.

**Operating systems.** On a desktop, the installer accepts Amazon Linux
2023 and 2, RHEL 9, Rocky Linux 9, and Ubuntu 22.04 and 24.04. It refuses
RHEL 8, with `Unsupported OS: rhel 8.<n>`, and it doesn't run on Windows
desktops. It gives the image's default user, `ec2-user`, `rocky` or
`ubuntu`, ownership of the monitoring files. Releases before v3.6 failed
on Rocky Linux 9 desktops whose image has no Docker, with
`usermod: user 'ec2-user' does not exist` and exit status 6. The installer
harness runs a desktop install on Amazon Linux 2023 and on Rocky Linux 9
([tests/README.md](tests/README.md)), and each release's notes in
[CHANGELOG.md](CHANGELOG.md) say what was validated live.

> **Note:** the desktop's security group must allow the monitoring node to
> reach port `9100` (and `9400` for GPU desktops), the same as for compute
> nodes.

### 3. View the dashboards

Open **RES Node List** in Grafana. Each row links to **RES Node Details**.
The Project column comes from the RES `res:Project` tag and Desktop from the
instance `Name` tag; the GPU% column populates on GPU desktops so idle-GPU
rightsizing candidates stand out. A click on a desktop's GPU % also offers
**View GPU node details**: it opens **GPU Node Details** for that desktop,
with its Fleet selector on RES, which shows each GPU of the desktop. **GPU
Health** shows the desktops' GPU faults when its Fleet selector is on RES.

## Supported platforms

| Platform | Slurm Source | Notes |
|----------|-------------|-------|
| ParallelCluster 3.14–3.16 | Native OpenMetrics (slurmctld:6820) when slurmctld serves them ([3.15 and later, `MetricsType` set](#native-slurm-metrics-parallelcluster-315-and-later)); rivosinc/prometheus-slurm-exporter otherwise | AL2023, Ubuntu 22.04/24.04, RHEL 9; Amazon Linux 2 only on 3.14–3.15 (ParallelCluster 3.16 dropped it). Validated live on 3.16.4 with v3.6.2, and with v3.6 after its release on Amazon Linux 2023, Ubuntu 22.04 and 24.04 and RHEL 9; on 3.16.3 with the releases from v3.2 to v3.6.1. Of 3.14 and 3.15, the last live run was v3.4.4's, on 3.15.1 with Amazon Linux 2. The table below names the release of each operating system and node role |
| AWS PCS (Slurm 25.11+) | Native OpenMetrics (slurmctld:6817) | Validated live on Slurm 25.11, and on 26.05 after an in-place upgrade. Both node group configurations: [standard configuration](#standard-configuration-node-lifecycle-actions) (node lifecycle actions) and [launch templates](#launch-template-configuration-user-data) (user data). Standard configuration validated live on Slurm 26.05 with login, CPU and GPU node groups on the PCS-ready DLAMI and a CPU node group on the AL2023 sample AMI. Clusters with IPv6 networking: Prometheus scrapes Slurm's metrics at the controller's IPv6 address, and nginx answers on port 443 over IPv6 as over IPv4 |
| Amazon RES (VDI desktops) | n/a — not Slurm-managed | Add-on: desktops monitored as compute nodes via an existing ParallelCluster/PCS monitoring host; discovered by the `res:EnvironmentName` tag ([details](#2-run-the-exporters-on-the-res-desktops)). RES 2026.09 is its final release, which AWS supports until 2027-09-30: see [where Amazon RES stands](#monitoring-amazon-res-desktops) |

ParallelCluster 3.10–3.13 are past their AWS end-of-support date; see the
[ParallelCluster support policy](https://docs.aws.amazon.com/parallelcluster/latest/ug/support-policy.html).

Clusters whose only way out is an HTTP proxy are supported on both
platforms, ParallelCluster's `Networking/Proxy` included: see
[Clusters behind a proxy](#clusters-behind-a-proxy), and
[Network requirements](#network-requirements) for the hosts that the nodes
need. A proxy that needs a user name or a password, and one that re-signs
TLS, are not.

### Operating systems and node roles

Each cell of this table has one of three values:

- **Validated** in a release: the newest release that was validated live
  on that operating system in that node role, before it was published or
  after. The [validation matrix](docs/validation-matrix.md) quotes the
  record of the run, and names the release whose notes hold it.
- **Accepted, not validated:** the installer accepts it, and no release
  recorded a live run of it.
- **Refused:** the installer stops before it installs Docker or the stack,
  with `Unsupported OS: <id> <version>`.

| Platform | Operating system | Head or login node | Compute node | GPU compute node | Notes |
|---|---|---|---|---|---|
| ParallelCluster | Amazon Linux 2023, x86_64 | Validated: v3.6.2 | Validated: v3.6.2 | Validated: v3.6.2 | GPU nodes with a Tesla T4 |
| ParallelCluster | Amazon Linux 2023, x86_64, a kernel without the IPv6 address family | Validated: v3.6.2 | Accepted, not validated | Accepted, not validated | A kernel booted with `ipv6.disable=1`: nginx listens on IPv4 only. Compute nodes run no nginx |
| ParallelCluster | Amazon Linux 2023, arm64 | Validated: v3.6.2 | Validated: v3.6.2 | Accepted, not validated | Graviton instances: c7g.large nodes, the compute node from a custom AMI that [`build-ami.sh --arch arm64`](docs/custom-ami.md) built |
| ParallelCluster | Amazon Linux 2 | Validated: v3.4.4 | Accepted, not validated | Accepted, not validated | ParallelCluster 3.14 and 3.15 only. Amazon Linux 2 reached its end of support on 2026-06-30 |
| ParallelCluster | Ubuntu 24.04 | Validated: v3.6.2 | Validated: v3.6 | Validated: v3.6 | Validated after the release of v3.6, on ParallelCluster 3.16.4; the head node again with v3.6.2 |
| ParallelCluster | Ubuntu 22.04 | Validated: v3.6.2 | Validated: v3.6 | Validated: v3.6 | Validated after the release of v3.6, on ParallelCluster 3.16.4; the head node again with v3.6.2. ParallelCluster's notes of 3.16.2 call it the last release that supports Ubuntu 22.04; 3.16.3 and 3.16.4 still offer it |
| ParallelCluster | RHEL 9 | Validated: v3.6.2 | Validated: v3.6 | Validated: v3.6 | Validated after the release of v3.6, on ParallelCluster 3.16.4, with RHEL 9.9; the head node again with v3.6.2, with SELinux enforcing |
| ParallelCluster | Rocky Linux 9 | Accepted, not validated | Accepted, not validated | Accepted, not validated | |
| ParallelCluster | RHEL 8, Rocky Linux 8 | Refused | Refused | Refused | |
| AWS PCS | Amazon Linux 2023, x86_64 (the PCS sample AMI) | Validated: v3.6.2 | Validated: v3.6.2 | Accepted, not validated | |
| AWS PCS | Ubuntu 24.04 | Validated: v3.1 | Validated: v3.1 | Validated: v3.5 | The PCS-ready DLAMI in v3.1. GPU nodes with a Tesla T4 |
| AWS PCS | Ubuntu 22.04 | Accepted, not validated | Accepted, not validated | Accepted, not validated | |
| AWS PCS | RHEL 10, Rocky Linux 10, Ubuntu 26.04 (custom AMIs) | Validated: v3.0 | Validated: v3.0 | Validated: v2.13 | x86_64, with a Tesla T4 on GPU nodes. [What the AMI must include](#rhel-10-rocky-linux-10-and-ubuntu-2604-on-aws-pcs) |
| AWS PCS | RHEL 9, Rocky Linux 9, AlmaLinux 9, AlmaLinux 10, CentOS Stream 9, CentOS Stream 10 (custom AMIs) | Accepted, not validated | Accepted, not validated | Accepted, not validated | |
| AWS PCS | RHEL 8, Rocky Linux 8, AlmaLinux 8 | Refused | Refused | Refused | |
| Amazon RES | Amazon Linux 2023, Rocky Linux 9 | — | Validated: v3.6 | Accepted, not validated | Desktops, in the Compute node column. The validation ran the README's desktop command on EC2 instances that stood in for desktops: no release was validated in an Amazon RES environment |
| Amazon RES | Amazon Linux 2, RHEL 9, Ubuntu 22.04, Ubuntu 24.04 | — | Accepted, not validated | Accepted, not validated | Desktops |
| Amazon RES | RHEL 8 | — | Refused | Refused | Desktops. Windows desktops can't run the installer |

Every other operating system is refused, such as Ubuntu 20.04 and Amazon
Linux 1. arm64 is accepted, and not validated, on AWS PCS and on Amazon RES
desktops. Two more cases:

- **The login nodes of a ParallelCluster login node pool:** refused. The
  installer knows the head node and the compute nodes of ParallelCluster,
  and stops on any other node.
- **An AWS PCS cluster with IPv6 networking, on a login node whose kernel
  has no IPv6 address family:** not supported. The Slurm controller of
  such a cluster has an IPv6 address only, so Prometheus can't reach it.

### RHEL 10, Rocky Linux 10 and Ubuntu 26.04 on AWS PCS

AWS PCS provides no AMI for these operating systems, so build a custom AMI
with the PCS agent and Slurm, as described in
[Custom Amazon Machine Images (AMIs) for AWS PCS](https://docs.aws.amazon.com/pcs/latest/userguide/working-with_ami_custom.html).
At boot, the installer adds Docker CE and the Docker Compose plugin from
Docker's repository and, on GPU nodes, the NVIDIA Container Toolkit, each
unless the AMI already has it. The AMI must provide the rest:

- **The AWS CLI v2 on login nodes.** The installer and the login node's
  password-refresh job and the cost collector call it. Login nodes also need
  `python3` 3.7 or later for the cost collector, which the installer installs
  from the OS repositories when it's missing.
- **The NVIDIA driver on GPU nodes.** The installer doesn't install it.
- **A way to detect the GPU.** The installer treats a node as a GPU node when
  `lspci` (package `pciutils`) lists an NVIDIA device or `/dev/nvidia0`
  exists. Include `pciutils` in GPU AMIs, or make sure `/dev/nvidia0` exists
  before the installer runs, for example with `nvidia-persistenced` enabled.

The installer gives the AMI's default user ownership of the monitoring files
and adds it to the `docker` group: `ec2-user` on RHEL, `rocky` on Rocky Linux
and `ubuntu` on Ubuntu.

The Rocky Linux EC2 images enable the Cockpit web console (`cockpit.socket`)
on port 9090, where Prometheus listens. On login nodes the installer stops
and disables `cockpit.socket` when it listens on 9090. To keep Cockpit, move
it to another port in the AMI.

Validated live on AWS PCS with Slurm 26.05 (x86_64), on custom AMIs of
RHEL 10.3, Rocky Linux 10.3 and Ubuntu 26.04.1 with the PCS agent 1.6.0-1:

- **v3.0**, on 2026-11-27: a login node and a CPU compute node (m6i.large)
  per operating system, installed fresh, Cluster Costs included.
- **v2.13**: a login node and a CPU compute node (m6i.large), and a GPU
  compute node (g4dn.xlarge, NVIDIA T4, driver 620.70.10), per operating
  system. v3.0 doesn't change the GPU node's install or metrics path.

Not validated: arm64, Slurm 25.11 on these operating systems, GPUs other
than the T4, in-place upgrades from v2.13, AlmaLinux 10 and CentOS
Stream 10.

## Troubleshooting

**Where the install writes.** `post-install.sh` writes the installer's
messages and its full command trace to
`/var/log/parallelcluster-monitoring-install.log` on the node, which only
root can read. Each run of `post-install.sh` that gets as far as the
installer starts the file anew. A run that ends before, at the download of
the tree for example, leaves the file of the run before, and its error is
only in the output of `post-install.sh`. A run of
`installer/install.sh` alone, as the commands of this README that change a
setting do, prints its messages and doesn't write the file. To read the
installer's last messages without the trace, as the node's default user:

```bash
sudo grep '^\[monitoring-install\]' /var/log/parallelcluster-monitoring-install.log | tail -n 20
```

After an install that succeeded, the last line is
`[monitoring-install] Done.`. A line that starts with
`[monitoring-install][WARN]` is a warning, and the line that ends a failed
install starts with `[monitoring-install][ERROR]`. The output of
`post-install.sh` itself, which downloads the tree before the installer
runs, is where the platform puts the output of the node's script: on AWS
PCS, the log of the node lifecycle action or the output of the user data,
as [Failed installs on compute nodes](#failed-installs-on-compute-nodes)
says.

**A ParallelCluster cluster whose creation fails.** When the head node's
install fails, the creation fails, and ParallelCluster deletes the head
node with its log. The failed cluster stays until you delete it, and
until then ParallelCluster creates no cluster of that name. So, to read
the log, first delete the failed cluster, from your workstation:

```bash
pcluster delete-cluster --region <region> --cluster-name <cluster-name>
```

The `--query clusterStatus` command of
[Create the cluster](#create-the-cluster) prints `"DELETE_IN_PROGRESS"`
while ParallelCluster deletes it, and a message that the cluster does not
exist once it is gone. Then create the cluster again, with
`--rollback-on-failure false` added to the create command of that section:
ParallelCluster then keeps the head node after the failure. Delete that
cluster too, with the command above, once you have read the log.

A creation can also fail for a reason outside the stack. When EC2 has no
capacity for a static compute node, ParallelCluster reports a failure of
the head node, `HeadNodeBootstrapFailure`, after 35 minutes: in our tests
on ParallelCluster 3.16.4, the install log ended with
`[monitoring-install] Done.`, and ParallelCluster's `clustermgtd` log on the
head node named `InsufficientInstanceCapacity`.

A compute node whose install fails is replaced:
[Failed installs on compute nodes](#failed-installs-on-compute-nodes) says
where its error shows, and how to let such a node join the cluster.

**The lines that end an install on a head or login node,** after
`[monitoring-install][ERROR]`:

| The install ends with | What happened | What to do |
|---|---|---|
| `nginx is not serving https://127.0.0.1/ after 60 s; another process may hold port 80 or 443` | nginx didn't start, or doesn't answer. The lines above it list the listeners on ports 80 and 443, and nginx's last log lines | Stop the process that holds the port, or take it out of the image, and run the installer again. The installer stops `apache2` itself where it holds one of these ports |
| `nginx did not apply this run's configuration: it still runs the configuration and the certificate that it had before (no new worker process within 10 s of the reload). Its log since the reload is above. When another process holds port 80 or 443, stop it and run the installer again` | nginx took the reload, and kept the configuration of before: for example, another process holds an address that the new configuration listens on. nginx's log since the reload, with its `[emerg]` lines, and the listeners on ports 80 and 443 are above the line | Stop that process and run the installer again. Until then nginx serves what it served before the run |
| `nginx did not reload: it still runs the configuration and the certificate it started with. See 'docker logs nginx'` | The reload command failed, for example on a configuration that nginx refuses | Read nginx's log, `sudo docker logs nginx` |
| `Could not send SIGHUP to Prometheus (pid <pid>): 'docker exec prometheus kill -s HUP <pid>' failed, with the message above…` | Docker couldn't run `kill` in the `prometheus` container, which is how the installer has Prometheus load its configuration again. Prometheus keeps the configuration that it had. The line above is Docker's own message, or `kill`'s: for example, the container stopped at that moment | Read `sudo docker ps -a` and `sudo docker logs prometheus`, and run the installer again. A release from v3.4.2 to v3.6.1 ends with `Could not send SIGHUP to Prometheus (pid <pid>)`, after `kill: (<pid>) - Permission denied`, on an Ubuntu head node where Run Command or a Session Manager shell started the installer: upgrade to v3.6.2 or a later release, whose installer runs from there |
| `These containers of the monitoring stack don't stay up: <containers>. …` | A container restarts or has exited | [Failed installs on compute nodes](#failed-installs-on-compute-nodes) has this line, with what to do |
| A line that names the memory limit of Prometheus's container | The kernel may have stopped Prometheus at its memory limit | [Prometheus memory use](#prometheus-memory-use) |
| `The monitoring stack's containers were not started or updated: <image> could not be pulled from <registry> (see 'Network requirements' in README.md)` | An image pull failed, after its attempts | The attempts and their messages are in [Failed installs on compute nodes](#failed-installs-on-compute-nodes), the hosts in [Network requirements](#network-requirements), and the proxy in [Clusters behind a proxy](#clusters-behind-a-proxy) |
| `Unsupported OS: <id> <version>. Supported: …` | The operating system is not one that the installer accepts | [Supported platforms](#supported-platforms) |
| `python3 3.7 or later is required on head/login nodes for the cost collector` | The installer couldn't install a `python3` of 3.7 or later from the operating system's repositories | Add one to the image, as `/usr/bin/python3` |

**Lines about nginx's listeners that are no error.** Each install of a
head or login node logs which address families nginx listens on:

- `[monitoring-install] nginx listens on ports 80 and 443 over IPv4 and IPv6`
  on a node whose kernel has the IPv6 address family, also where IPv6 is
  switched off by a setting;
- `[monitoring-install] This node's kernel has no IPv6 address family (booted with ipv6.disable=1, for example): nginx listens on ports 80 and 443 over IPv4 only`
  on a kernel without it, where the releases before v3.6.2 didn't start
  nginx. The node answers over IPv4 as any other;
- `[monitoring-install][WARN] Could not tell whether this node's kernel has the IPv6 address family (python3 exited with <status>): nginx keeps its IPv6 listeners, and doesn't start on a kernel without that family`
  when the installer's test of the address family fails in another way.

On a node whose nginx container restarts in a loop, as on such a kernel
with a release before v3.6.2, the install also logs
`[monitoring-install] The nginx container is restarting, as it does when nginx can't start: it is made again, so that it starts now with this run's configuration`.
To see the line on the address families, and the error of a reload that
didn't take effect, on the head or login node:

```bash
sudo grep -E '^\[monitoring-install\].*(nginx listens on ports 80 and 443|IPv6 address family|nginx did not apply)' /var/log/parallelcluster-monitoring-install.log
```

**More troubleshooting:** the Cluster Costs estimates in
[docs/cost-estimates.md](docs/cost-estimates.md#troubleshooting), the Slurm
panels in [docs/slurm-metrics.md](docs/slurm-metrics.md#troubleshooting),
Cognito SSO in [cognito/README.md](cognito/README.md#troubleshooting),
compute nodes in
[Failed installs on compute nodes](#failed-installs-on-compute-nodes),
Prometheus's memory in [Prometheus memory use](#prometheus-memory-use), and
proxies in [Clusters behind a proxy](#clusters-behind-a-proxy).

## Uninstalling

No script of this project removes the stack: the steps below do, with
commands that the nodes and the AWS CLI already have. Deleting the cluster
removes its nodes and what the stack put on them: then step 4 is all that
is left.

1. **Take the stack out of the cluster's configuration,** so that no new
   node installs it. On ParallelCluster, remove the monitoring
   `CustomActions` of each queue and run `pcluster update-cluster`, as for
   a change of version: see "The version in these snippets" in the
   [ParallelCluster quickstart](#quickstart--parallelcluster). The head
   node's `OnNodeConfigured` runs only when the cluster is created. On AWS
   PCS, remove the script from each node group's lifecycle action or user
   data. An update of the login node group replaces the login node, which
   then comes up without the stack.
2. **On the head node or the login node,** as its default user. The first
   command removes the stack's containers, with Prometheus's and Grafana's
   data, and their images. The loop stops and removes the stack's systemd
   units, and the lines after it remove its files, its programs and its
   group:

   ```bash
   sudo docker compose -f /opt/aws-parallelcluster-monitoring/compose/head.yml -p monitoring-head --profile pushgateway down --volumes --rmi all
   for unit in grafana-password-refresh.timer grafana-password-refresh.service grafana-cognito-refresh.service \
           prometheus-creds-refresh.timer prometheus-creds-refresh.service cluster-cost.timer cluster-cost.service \
           slurm-snapshot.timer slurm-snapshot.service efa-metrics.timer efa-metrics.service slurm_exporter.service \
           aws-parallelcluster-monitoring-imds.service; do
       if [ -e "/etc/systemd/system/${unit}" ]; then
           sudo systemctl disable --now "${unit}"
           sudo rm -f "/etc/systemd/system/${unit}"
       fi
   done
   sudo systemctl daemon-reload
   if [ -e /etc/systemd/system/docker.service.d/aws-parallelcluster-monitoring-proxy.conf ]; then
       sudo rm -f /etc/systemd/system/docker.service.d/aws-parallelcluster-monitoring-proxy.conf
       sudo systemctl daemon-reload
       sudo systemctl restart docker
   fi
   sudo rm -rf /opt/aws-parallelcluster-monitoring /etc/aws-parallelcluster-monitoring /var/lib/aws-parallelcluster-monitoring \
       /var/lib/prometheus/node-exporter /run/aws-parallelcluster-monitoring /run/grafana-secrets /run/prometheus-ec2-creds \
       /etc/tmpfiles.d/aws-parallelcluster-monitoring.conf /var/log/parallelcluster-monitoring-install.log \
       /usr/local/bin/refresh-grafana-password.sh /usr/local/bin/refresh-grafana-cognito.sh \
       /usr/local/bin/refresh-ec2-credentials.sh /usr/local/bin/monitoring-imds-root-only.sh /usr/local/bin/efa-metrics.sh \
       /usr/local/bin/cluster-cost-collector /usr/local/bin/slurm-snapshot /usr/bin/prometheus-slurm-exporter
   sudo rmdir --ignore-fail-on-non-empty /var/lib/prometheus
   if getent group monitoring-creds >/dev/null; then sudo groupdel monitoring-creds; fi
   if getent passwd monitoring-grafana >/dev/null; then sudo userdel monitoring-grafana; fi
   if getent group monitoring-grafana >/dev/null; then sudo groupdel monitoring-grafana; fi
   ```

   The stop of `aws-parallelcluster-monitoring-imds.service`, on an AWS
   PCS login node with `--imds-root-only`, removes the firewall rule of
   the metadata service. Docker restarts only on a node where the
   installer gave the Docker daemon a proxy, and then restarts the node's
   other containers too. The account `monitoring-grafana` exists only
   where the installer made it, on Amazon Linux 2.
3. **On a compute node or an Amazon RES desktop that keeps running,** as
   its default user:

   ```bash
   if sudo docker inspect nvidia-dcgm >/dev/null 2>&1; then compose=compute.gpu.yml; else compose=compute.yml; fi
   sudo docker compose -f "/opt/aws-parallelcluster-monitoring/compose/${compose}" -p monitoring-compute down --rmi all
   for unit in efa-metrics.timer efa-metrics.service; do
       if [ -e "/etc/systemd/system/${unit}" ]; then
           sudo systemctl disable --now "${unit}"
           sudo rm -f "/etc/systemd/system/${unit}"
       fi
   done
   sudo systemctl daemon-reload
   if [ -e /etc/systemd/system/docker.service.d/aws-parallelcluster-monitoring-proxy.conf ]; then
       sudo rm -f /etc/systemd/system/docker.service.d/aws-parallelcluster-monitoring-proxy.conf
       sudo systemctl daemon-reload
       sudo systemctl restart docker
   fi
   sudo rm -rf /opt/aws-parallelcluster-monitoring /etc/aws-parallelcluster-monitoring /var/lib/prometheus/node-exporter \
       /var/log/parallelcluster-monitoring-install.log /usr/local/bin/efa-metrics.sh
   sudo rmdir --ignore-fail-on-non-empty /var/lib/prometheus
   ```

   The first line picks the GPU node's file where dcgm-exporter runs. A
   compute node that the cluster launches comes up without the stack once
   step 1 is done.
4. **In the account,** from your workstation, once the cluster is deleted:
   - The Grafana admin password, which outlives the cluster. With
     `parallelcluster/<cluster-name>` or `pcs/<cluster-id>` for
     `<platform>/<cluster>`:

     ```bash
     aws ssm delete-parameter --region <region> --name /<platform>/<cluster>/grafana/admin-password
     ```

   - With [Cognito SSO](#optional-cognito-sso), its parameter, as
     [Disabling Cognito](cognito/README.md#disabling-cognito) says, and the
     app client that `cognito/setup-grafana-client.sh` created in your user
     pool.
   - The IAM policies. IAM deletes a policy only once no role has it. The
     roles that ParallelCluster created for the cluster are gone with it.
     On AWS PCS the roles of the node groups are yours, and stay: detach
     each policy from the role that has it before you delete it. The
     login node's role has `pcs-monitoring-<cluster-name>`, and the
     compute node groups' role has `pcluster-monitoring-compute-nodes`
     where you attached it:

     ```bash
     aws iam detach-role-policy --role-name <role-name> \
         --policy-arn arn:aws:iam::<account-id>:policy/<policy-name>
     ```

     Then delete each policy, with `pcluster-monitoring-<cluster-name>` on
     ParallelCluster and `pcs-monitoring-<cluster-name>` on AWS PCS for
     `<policy-name>`, and with `pcluster-monitoring-compute-nodes` once no
     queue or node group of any cluster uses it. A policy that got a new
     version, as the notes of v3.4.5 say, keeps its earlier versions, and
     IAM deletes a policy only without them: the loop deletes them first.

     ```bash
     policy=arn:aws:iam::<account-id>:policy/<policy-name>
     for version in $(aws iam list-policy-versions --policy-arn "${policy}" --query 'Versions[?!IsDefaultVersion].VersionId' --output text); do
         aws iam delete-policy-version --policy-arn "${policy}" --version-id "${version}"
     done
     aws iam delete-policy --policy-arn "${policy}"
     ```

   - The load balancer of [docs/public-access.md](docs/public-access.md),
     as its Cleanup section says.
   - The custom AMIs of `parallelcluster-setup/build-ami.sh`, with
     `pcluster delete-image`, and the S3 bucket of the
     [offline boot mode](docs/custom-ami.md#offline-boot-mode).
   - ParallelCluster's own log group of the cluster,
     `/aws/parallelcluster/<cluster-name>-<creation time>`, when the
     cluster keeps it: its `Monitoring/Logs/CloudWatch/DeletionPolicy`
     decides. In our tests, a node that was still shutting down sometimes
     created the log group again after the cluster's deletion: look for it
     once the deletion is done.

**What stays on purpose,** because the node or other software may use it:
Docker and the Docker Compose plugin, the NVIDIA Container Toolkit on GPU
nodes with its runtime in Docker's configuration, the package repositories
of Docker and NVIDIA that the installer added, `jq` and `python3`, the
default user's membership of the `docker` group, and `apache2` or
`cockpit.socket`, which the installer stopped and disabled where they held
its ports. Remove what you no longer need with the operating system's
package manager, and enable `apache2` or `cockpit.socket` again where you
use them. The image of `--dcgm-exporter-image` stays too, where a GPU node
got one: Compose removes the pinned image only.

## Architecture

```
ParallelCluster HeadNode / PCS Login Node
┌───────────────────────────────────────┐       Compute Nodes
│ nginx (TLS)                           │       ┌──────────────────────┐
│ grafana (Unix socket, for nginx)      │       │ node_exporter :9100   │
│ prometheus :9090 (127.0.0.1)          │◄──────│ dcgm-exporter :9400   │
│ pushgateway :9091 (127.0.0.1)         │       │   (GPU nodes only)    │
│   (off by default)                    │       └──────────────────────┘
│ node_exporter :9100                   │
│ slurm_exporter :9092 (127.0.0.1)      │
│   (PC without native metrics)         │
│ cloudwatch-exporter :9106 (127.0.0.1) │
│ cluster-cost collector (timer)        │       Slurm Controller
│ slurm-snapshot (timer)                │       │ :6817/metrics/*       │
│   (head + PCS login)                  │◄──────│   (PCS)               │
│ Prometheus recording rules            │       │ :6820/metrics/*       │
│   (native → compat names)             │       │   (PC, native)        │
└───────────────────────────────────────┘       └──────────────────────┘
```

## Components

| Component | Version |
|-----------|---------|
| Grafana | 13.3.4 (pinned by digest) |
| Prometheus | v3.17.0 (pinned by digest) |
| Pushgateway | v1.11.5 (pinned by digest) |
| Node Exporter | v1.13.1 (pinned by digest) |
| NGINX | 1.30.9 (`1.30.9-alpine`, pinned by digest) |
| NVIDIA DCGM Exporter | 4.10.0 (`4.8.0-4.10.0`, pinned by digest, DCGM 4.8.0) |
| prometheus-slurm-exporter | 1.8.0 (ParallelCluster without native Slurm metrics, SHA-256 verified) |
| Docker Compose | 5.8.1 (Amazon Linux 2/2023 binary, SHA-256 verified; Ubuntu and RHEL use the docker-ce repo's plugin) |
| CloudWatch Exporter | v0.19.0 (pinned by digest) |

Images are pinned in `compose/*.yml` and never use `latest`: every image names an exact version and the digest of its image index, which covers amd64 and arm64. Docker Compose pulls an image only when the node doesn't have it, so an exact version is what makes an upgrade bring the images that the release names, and the digest fixes what that version's tag names. An upgrade to `v3.4.4` or later ends with the NGINX above. Up to v3.4.3, NGINX was pinned by the tag `1.30-alpine`, which moves with each 1.30.x patch release, and a head or login node kept the patch release of its first install through every installer run and upgrade. `sudo docker exec nginx nginx -v` prints the version that a node runs.

## Security

- **Grafana password**: random 32-char hex, stored in SSM Parameter Store (SecureString). The first install creates it; the installer hands it to the AWS CLI in a file that only root can read, never on a command line. With the policies of [iam/README.md](iam/README.md), the node's role can't overwrite or delete it. The parameter outlives the cluster — see [Uninstalling](#uninstalling) for the command that deletes it
- **Who can read the Grafana admin password and the Cognito settings**: both stay in Parameter Store, as SecureStrings under the account's default key, which asks for no KMS permission. They can be read:
  - **On a ParallelCluster head node**, through the node's role, by root, ParallelCluster's administrative user and the cluster's default user, to whom `Imds.Secured` limits the role; by the three containers that hold the role's credentials (Prometheus, cloudwatch-exporter and Grafana); and by the Grafana container through its files in `/run/grafana-secrets`, which belong to root and to a group that only that container has.
  - **On compute nodes**, by no process when the queue or node group has the compute nodes' policy or no policy, and by every Slurm job when it has `AmazonSSMManagedInstanceCore` or the head node's policy (see **Queue roles** below).
  - **On an AWS PCS login node**, by every local account (see **AWS PCS login nodes** below).
  - **On RES desktops**, by every process when the desktop's role allows `ssm:GetParameter` on them.
  - **In the account**, by every principal that may call `ssm:GetParameter` on them: administrators, and roles with policies such as `AmazonSSMManagedInstanceCore` or `AmazonSSMReadOnlyAccess`.
- **Cognito SSO**: optional OAuth2 login — see [cognito/README.md](cognito/README.md)
- **IAM**: least-privilege policies, rendered per cluster, for the ParallelCluster head node and the AWS PCS login node, and one for compute nodes — see [iam/README.md](iam/README.md)
- **TLS**: self-signed cert with SANs (localhost, private IP, hostname). The key and the certificate belong to root, and the installer keeps them across its runs and across upgrades while the node's names and addresses are the same, so a browser that accepted the certificate keeps recognizing it
- **Grafana's session cookie**: has the `Secure` attribute, so browsers send it over HTTPS only. nginx serves Grafana over HTTPS only
- **Outbound connections from Grafana**: Grafana sends no usage reports to grafana.com and checks for no newer version of itself or of its plugins. Of the five apps that Grafana 13 downloads by itself, it downloads one: Metrics Drilldown, at the fixed version 3.4.0, from grafana.com, when it first starts on a new data volume. In our tests, Grafana looked up grafana.com and storage.googleapis.com for that download, and neither name afterwards. It doesn't load the other four
- **Prometheus's API**: answers no cross-origin request. Prometheus sends no CORS header, so a web page of another origin can't read `/prometheus/` through the browser of someone who has the port forward open
- **IMDS**: works with `Imds.Secured=true` via credential sidecar: a root timer writes the instance role's credentials to tmpfs, readable only by root and the monitoring containers, which read them through `credential_process`. Each container reads them again when its credentials expire, so a new key needs no restart — see [docs/imds-secured-design.md](docs/imds-secured-design.md)
- **Network**: on the head/login node, Prometheus, the Pushgateway (when it is on), the Slurm exporter (when used) and cloudwatch-exporter listen on 127.0.0.1, Grafana serves HTTP only on a Unix socket, and only nginx (80/443) and node_exporter (9100) listen on the network, on the node's IPv4 and IPv6 addresses, or on IPv4 only on a node whose kernel has no IPv6 address family. The socket is in `/run/aws-parallelcluster-monitoring/grafana/`, where only root and Grafana's user (uid 472) can write, so no other local account can create or replace it. nginx serves the landing page and `/grafana/`, proxied to that socket, to every client, and `/prometheus/` only to local clients (the node itself, at 127.0.0.1 or ::1, and SSM port forwarding), as it does `/pushgateway/` when the Pushgateway is on; it proxies no other path. It answers an IPv6 client as it answers an IPv4 client. Which clients reach the node's ports is the choice of its security groups, where IPv4 and IPv6 sources have separate rules: keep port 443 to the address ranges that your users come from, and never admit `0.0.0.0/0` or `::/0` on it — see [Access Grafana](#access-grafana). Compute nodes run node_exporter (9100) and, on GPU nodes, dcgm-exporter (9400), which Prometheus scrapes over the network
- **Local accounts on head and login nodes**: Prometheus (127.0.0.1:9090), the Pushgateway (127.0.0.1:9091, when it is on), cloudwatch-exporter (127.0.0.1:9106) and the Slurm exporter (127.0.0.1:9092, on ParallelCluster without native metrics) trust every process on the node. Each port is free while its service restarts, at an image upgrade, a Docker restart or a crash, and a local process could listen there and answer in its place. The same holds for node_exporter's port 9100 — see [docs/cost-estimates.md](docs/cost-estimates.md#who-can-see-the-figures-and-who-can-change-them). Prometheus scrapes these services at 127.0.0.1, the address where they listen, and not by the name `localhost`, which leads to `[::1]` first where `/etc/hosts` maps it there too. The Pushgateway is off by default: then nothing of the stack listens on port 9091, Prometheus has no scrape job for it and nginx no route to it, so a local process that listens there reaches neither. When it is on (`--pushgateway=on`), it takes pushes from every local account and every SSM port-forwarding client, under any labels. Prometheus drops pushed series named `slurm_*`, `cluster_cost_*`, `cluster:*`, `aws_efs_*`, `aws_fsx_*`, `node_textfile_*`, `aws_parallelcluster_monitoring_*` or `up`, so a push can't add to the Slurm, cost and storage panels, the recording rules or the alerts. It keeps the others, per-node names (`node_*`, `DCGM_*`) included, so a push can still add series to the panels that read node and GPU metrics
- **Scrape targets on compute nodes and RES desktops**: these nodes run software that the stack doesn't control, and any process there, a Slurm job included, can listen on a scraped port while its exporter doesn't: port 9400 on a node without a GPU, port 9400 of a GPU node in the seconds after a reboot, before dcgm-exporter listens, and port 9100 where node_exporter isn't running. So Prometheus keeps from these targets only what an exporter serves about its own node. From port 9400 it keeps `DCGM_*` series and nothing else. From port 9100 it keeps everything except the names that only the monitoring node may supply: `slurm_*`, `cluster_cost_*`, `cluster:*`, `aws_efs_*` and `aws_fsx_*`. The ParallelCluster head node's own node_exporter keeps every name. Such a process can therefore still serve `DCGM_*` series from port 9400, or the node's own series from port 9100, under that node's labels, and they reach the panels that read node and GPU metrics, on Cluster Summary too. It can't add to the Slurm, cost and storage panels or to the recording rules, and of these targets the three alerts read only a compute node's port 9100, so it can raise them only for its own node. If you export your own series from compute nodes or RES desktops, for example through node_exporter's textfile collector, name them outside those five families: Prometheus now drops them otherwise. Prometheus refuses a scrape of a compute node or a RES desktop that holds more than 50,000 samples, or whose body is over 10 MB: it stores nothing of that scrape, the target shows as down, and for a compute node's port 9100 `ComputeNodeNotMonitored` fires after 15 minutes. A node with 192 vCPUs sends about 4,900 samples. The limit keeps one scrape from carrying millions of series. It doesn't bound what Prometheus holds over time: a target can still send up to 50,000 new series at every scrape, every 5 seconds. The head or login node's own targets have no such limit. On ParallelCluster, AWS principals that can tag instances decide what is scraped as a compute node or as the head node; the role that ParallelCluster 3.16 gives compute nodes can't tag
- **Queue roles**: every Slurm job can use its compute node's role, because the instance metadata service answers every process there. Keep the head node's policy and `AmazonSSMManagedInstanceCore` off ParallelCluster queues and AWS PCS compute node groups: the managed policy lets any job read the Grafana admin password and the Cognito settings. For SSM access, use the policy of [iam/monitoring-compute-node-policy.json](iam/monitoring-compute-node-policy.json), which allows Session Manager and Run Command and denies those parameters; a queue or node group that needs the managed policy for other Systems Manager features gets both policies, and the deny still holds — see [iam/README.md](iam/README.md#compute-nodes)
- **AWS PCS login nodes**: the instance metadata service answers every local process, and AWS PCS has no setting like `Imds.Secured`. So every account on a login node can use the node's role, and with it read the Grafana admin password and the Cognito settings. With the policy that `iam/render-policy.sh --platform pcs` renders, it can't replace them, and it can't read any other parameter. The file permissions that protect the credentials on a ParallelCluster head node protect nothing there. The installer option `--imds-root-only`, off by default, lets only root reach the metadata service on a login node: every other account then loses the role, the default user included unless it uses `sudo`. Members of the `docker` group can still start a container as root — see [IAM instance profile permissions](#3-iam-instance-profile-permissions)
- **Docker network**: on the head/login node, cloudwatch-exporter runs on a Docker bridge network, `monitoring-head_default`. Docker gives it a subnet from its default address pools, usually 172.18.0.0/16, and the node routes that subnet to the bridge. If the node must reach hosts in that range, move the network: run `sudo docker compose -f /opt/aws-parallelcluster-monitoring/compose/head.yml -p monitoring-head down`, set `default-address-pools` in `/etc/docker/daemon.json` to an unused range, restart Docker (`sudo systemctl restart docker`) and re-run the installer (`sudo bash /opt/aws-parallelcluster-monitoring/installer/install.sh`)
- **Native Slurm metrics**: on ParallelCluster with `MetricsType` set, slurmctld serves them on ports 6820-6829 without authentication, to every user and node of the cluster. They show what `sinfo` and `squeue` show. The default head node security group admits only the cluster's compute nodes and SSH; don't open these ports wider — see [docs/slurm-metrics.md](docs/slurm-metrics.md#security)
- **Slurm snapshot**: node_exporter (9100) serves its series without authentication: pending jobs per reason, the memory of running jobs per user and per account, RPC counts and times per user, node states per partition, and the job-to-node mapping. Every host that can reach the head or login node's port 9100 can read them: on ParallelCluster every compute node, so any Slurm job; on PCS, what the login node's security groups admit. Slurm's `PrivateData` doesn't apply to them. The raw `squeue` and `scontrol` output stays root-only (0600) — see [docs/slurm-metrics.md](docs/slurm-metrics.md#security)
- **No secrets in code**: passwords, tokens, and keys are in SSM or tmpfs only

## Documentation

- [Reducing compute node boot time (custom AMI)](docs/custom-ami.md)
- [Public access (ALB + ACM)](docs/public-access.md)
- [IMDS credential sidecar design](docs/imds-secured-design.md)
- [Least-privilege IAM policies](iam/README.md)
- [How the Cluster Costs estimates are made](docs/cost-estimates.md)
- [Slurm metrics on ParallelCluster and AWS PCS: native metrics, the Slurm exporter and the Slurm snapshot](docs/slurm-metrics.md)
- [Cognito SSO setup](cognito/README.md)
- [Running the tests](tests/README.md)
- [Validation matrix: the live record behind the table of operating systems](docs/validation-matrix.md)
- [How a release is made](RELEASING.md)
- [Reporting a security issue](SECURITY.md)

## Roadmap

- [ ] CDK module for automated deployment
- [x] CI pipeline: static checks, unit tests, the installer run in OS
  containers, and a smoke test that starts the head node's containers and
  checks the paths between them, on every push to `main`, every pull
  request and every week
  ([.github/workflows/ci.yml](.github/workflows/ci.yml)); the installer's
  full matrix, which also installs Docker from each operating system's
  repositories, every week
  ([.github/workflows/installer-full.yml](.github/workflows/installer-full.yml));
  the pinned versions against their registries and upstream projects, every
  week ([.github/workflows/pins.yml](.github/workflows/pins.yml)).
  [tests/README.md](tests/README.md) says how to run them locally. Smoke
  tests on live clusters are still manual; [test-clusters/](test-clusters/)
  creates the clusters.

## License

MIT-0 — see [LICENSE](LICENSE).
