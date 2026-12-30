# Validation matrix

The record behind the table of operating systems in the README's
[Supported platforms](../README.md#supported-platforms). A cell of that
table that reads "Validated" names a release: the newest one whose live
validation ran that operating system in that node role. This file has that
release's row, with the words of its notes that record the run.

What the section of a release holds:

- **v3.6 and later releases:** one row per operating system and node role
  that the release's notes record as validated live. Each release adds its
  section when its validation is written.
- **v3.5 and earlier releases:** only the rows that the README's table
  names, those for which the release is the newest one. These releases
  validated more than their rows here: v3.5, for example, also ran
  ParallelCluster and AWS PCS clusters with Amazon Linux 2023, which later
  releases ran too. A release that is the newest for no row has no section,
  such as v3.4.3 and v3.3.

The notes of each release in [CHANGELOG.md](../CHANGELOG.md) say all that
its validation ran, on which versions of ParallelCluster and Slurm, and
what it didn't validate live. A row names the operating system as the
README's table does.

## vNEXT

Recorded in the notes of this release in [CHANGELOG.md](../CHANGELOG.md),
under Validation:

| Platform | Operating system | Node | Record |
|---|---|---|---|
| ParallelCluster | Amazon Linux 2023, x86_64 | head or login node | (to be quoted from this release's Validation) |
| ParallelCluster | Amazon Linux 2023, x86_64 | compute node | (to be quoted from this release's Validation) |
| ParallelCluster | Amazon Linux 2023, x86_64 | GPU compute node | (to be quoted from this release's Validation) |
| ParallelCluster | Amazon Linux 2023, x86_64, a kernel without the IPv6 address family | head or login node | (to be quoted from this release's Validation) |
| AWS PCS | Amazon Linux 2023, x86_64 (the PCS sample AMI) | head or login node | (to be quoted from this release's Validation) |
| AWS PCS | Amazon Linux 2023, x86_64 (the PCS sample AMI) | compute node | (to be quoted from this release's Validation) |

## v3.6.1

Recorded in the notes of [v3.6.1](../CHANGELOG.md#v361--2026-12-30), under
Validation:

| Platform | Operating system | Node | Record |
|---|---|---|---|
| ParallelCluster | Amazon Linux 2023, x86_64 | head or login node | "ParallelCluster 3.16.3, Amazon Linux 2023, native Slurm metrics, CloudWatch logs on, `Imds.Secured: true`, a static c6i.large compute node: created with v3.6 and upgraded in place" |
| ParallelCluster | Amazon Linux 2023, x86_64 | compute node | "The cluster created with this release installed it on both nodes." |
| AWS PCS | Amazon Linux 2023, x86_64 (the PCS sample AMI) | head or login node | "AWS PCS, Slurm 26.05, the AWS PCS sample AMI for Amazon Linux 2023, a login node and a static c6i.large compute node, both from launch templates with v3.6's user data: created with v3.6. The login node got the manual fix of Security, and then the upgrade" |

## v3.6

After its release, v3.6 was also validated live on ParallelCluster 3.16.4,
on more operating systems and node roles than the rows below: the notes of
vNEXT in [CHANGELOG.md](../CHANGELOG.md), under Documentation, record what
ran. The rows below are those of its own validation.

Recorded in the notes of [v3.6](../CHANGELOG.md#v36--2026-12-21), under
Validation:

| Platform | Operating system | Node | Record |
|---|---|---|---|
| ParallelCluster | Amazon Linux 2023, x86_64 | head or login node | "The ParallelCluster head nodes and the AWS PCS login nodes had Amazon Linux 2023" |
| ParallelCluster | Amazon Linux 2023, x86_64 | compute node | "four queues with one static node each: a c6i.large and a g4dn.xlarge with a Tesla T4 on v3.5, and a c6i.large and a g4dn.xlarge that install this release" |
| ParallelCluster | Amazon Linux 2023, x86_64 | GPU compute node | "four queues with one static node each: a c6i.large and a g4dn.xlarge with a Tesla T4 on v3.5, and a c6i.large and a g4dn.xlarge that install this release" |
| AWS PCS | Amazon Linux 2023, x86_64 (the PCS sample AMI) | head or login node | "AWS PCS, Slurm 26.05, IPv6 networking, the AWS PCS sample AMI for Amazon Linux 2023, with c6i.large login nodes" |
| AWS PCS | Amazon Linux 2023, x86_64 (the PCS sample AMI) | compute node | "The compute nodes ran this release's installer at their first boot: a c6i.xlarge from a launch template" |
| Amazon RES | Amazon Linux 2023, Rocky Linux 9 | desktop | "two stand-in instances, installed with the README's command for an Amazon RES desktop: one with Rocky Linux 9.9, and one with Amazon Linux 2023 behind the proxy" |

## v3.5

Recorded in the notes of [v3.5](../CHANGELOG.md#v35--2026-12-20), under
Validation:

| Platform | Operating system | Node | Record |
|---|---|---|---|
| AWS PCS | Ubuntu 24.04 | GPU compute node | "a static g4dn.xlarge GPU node on Ubuntu 24.04" |

## v3.4.5

Recorded in the notes of [v3.4.5](../CHANGELOG.md#v345--2026-12-19), under
Validation:

| Platform | Operating system | Node | Record |
|---|---|---|---|
| ParallelCluster | RHEL 9 | head or login node | "ParallelCluster 3.16.3, RHEL 9.9, native Slurm metrics, no compute node: created with v3.4.4 and upgraded in place" |

## v3.4.4

Recorded in the notes of [v3.4.4](../CHANGELOG.md#v344--2026-12-18), under
Validation:

| Platform | Operating system | Node | Record |
|---|---|---|---|
| ParallelCluster | Amazon Linux 2 | head or login node | "ParallelCluster 3.15.1, Amazon Linux 2, the Slurm exporter path, no compute node: created with v3.4.1 and upgraded in place" |

## v3.2

Recorded in the notes of [v3.2](../CHANGELOG.md#v32--2026-11-27), under
Validation:

| Platform | Operating system | Node | Record |
|---|---|---|---|
| ParallelCluster | Ubuntu 24.04 | head or login node | "an Amazon Linux 2023 and an Ubuntu 24.04 cluster that ran v3.0 with `MetricsType` set, upgraded in place, with static and dynamic c6i.large nodes in two queues" |

## v3.1

Recorded in the notes of [v3.1](../CHANGELOG.md#v31--2026-11-27), under
Validation:

| Platform | Operating system | Node | Record |
|---|---|---|---|
| AWS PCS | Ubuntu 24.04 | head or login node | "a login node group (t3.large), a CPU node group (c6i.large) and a GPU node group (g4dn.xlarge, Tesla T4, driver 595.112.07) on the PCS-ready DLAMI (Ubuntu 24.04, Docker 29.9.3)" |
| AWS PCS | Ubuntu 24.04 | compute node | "a login node group (t3.large), a CPU node group (c6i.large) and a GPU node group (g4dn.xlarge, Tesla T4, driver 595.112.07) on the PCS-ready DLAMI (Ubuntu 24.04, Docker 29.9.3)" |

## v3.0

Recorded in the notes of [v3.1](../CHANGELOG.md#v31--2026-11-27), under
Documentation: v3.0 was validated live on these operating systems after
its release.

| Platform | Operating system | Node | Record |
|---|---|---|---|
| AWS PCS | RHEL 10, Rocky Linux 10, Ubuntu 26.04 (custom AMIs) | head or login node | "After its release, on 2026-11-27, v3.0 was validated live on these operating systems on AWS PCS with Slurm 26.05.5, with a login node and a CPU compute node each." |
| AWS PCS | RHEL 10, Rocky Linux 10, Ubuntu 26.04 (custom AMIs) | compute node | "After its release, on 2026-11-27, v3.0 was validated live on these operating systems on AWS PCS with Slurm 26.05.5, with a login node and a CPU compute node each." |

## v2.13

Recorded in the notes of [v2.13](../CHANGELOG.md#v213--2026-11-26):

| Platform | Operating system | Node | Record |
|---|---|---|---|
| AWS PCS | RHEL 10, Rocky Linux 10, Ubuntu 26.04 (custom AMIs) | GPU compute node | "Each cluster had a login node and a CPU compute node (m6i.large), and a GPU compute node (g4dn.xlarge, NVIDIA T4, driver 620.70.10)." |
