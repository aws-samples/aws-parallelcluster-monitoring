# Reducing compute node boot time with a custom AMI

## Why this matters

By default the monitoring stack is installed by a ParallelCluster **post-install (`OnNodeConfigured`) action** that runs [`post-install.sh`](../post-install.sh), which downloads this repo to node-local `/opt` and hands off to [`installer/install.sh`](../installer/install.sh).

On a compute node this runs **every time a node is launched** — that is, on every scale-up event, because ParallelCluster launches compute instances dynamically as jobs are queued. Each boot the installer has to:

1. Install Docker and the Docker Compose v2 plugin for the node's OS ([`installer/os/*.sh`](../installer/os))
2. **GPU nodes only:** add the NVIDIA repository, install the [NVIDIA Container Toolkit](https://github.com/NVIDIA/nvidia-container-toolkit), run `nvidia-ctk runtime configure`, and restart Docker
3. `docker compose ... up -d`, which **pulls the container images over the network** — `node-exporter` (`compose/compute.yml`), plus the large `dcgm-exporter` image on GPU nodes (`compose/compute.gpu.yml`)

These are all network-bound steps that sit between "instance launched" and "node ready to run jobs". The more your fleet scales out and back, the more often you pay this cost.

The fix is to **bake the packages and images into a custom compute-node AMI**, so at boot the node only has to start already-present containers from already-cached images.

## Important: custom AMIs are tied to a ParallelCluster version

A ParallelCluster custom AMI is built **on top of the official ParallelCluster base AMI for a specific ParallelCluster version and OS**. You cannot use an AMI built for one ParallelCluster version with a different version — the cluster fails validation.

For that reason **we do not publish a prebuilt AMI**. This page documents the procedure so you can build one against the exact ParallelCluster version and OS you run, and rebuild it whenever you upgrade ParallelCluster. (This solution supports ParallelCluster 3.14–3.16 on AL2023, Ubuntu 22.04/24.04 and RHEL 9, and Amazon Linux 2 on 3.14–3.15 only, because ParallelCluster 3.16 dropped it. ParallelCluster 3.10–3.13 are past their AWS end-of-support date; see the [support policy](https://docs.aws.amazon.com/parallelcluster/latest/ug/support-policy.html).)

> When you adopt a new ParallelCluster release, repeat these steps to produce a matching AMI and update `CustomAmi` in your cluster config.

## Expected boot time impact

On a custom AMI, `installer/install.sh` detects that the container runtime is already present and **skips the entire per-OS bootstrap** (docker install + Compose plugin download), and `docker compose up` starts the containers from the **pre-baked images** instead of pulling them. So the monitoring stack adds only a few seconds to boot.

| Compute node type | Standard method (installer runs full bootstrap every boot) | Custom AMI, default mode (runtime + images pre-baked) | Custom AMI, [offline boot mode](#offline-boot-mode) (`--offline`) |
|---|---|---|---|
| CPU node | docker install + ~34 MB Compose plugin download + `node-exporter` image pull | OS bootstrap skipped, image served from cache; the node still downloads `post-install.sh` and the monitoring tree from GitHub | no contact with GitHub, a container registry or a package repository; ParallelCluster reads `post-install.sh` from your S3 bucket |
| GPU node | above **plus** NVIDIA Container Toolkit install + Docker restart + `dcgm-exporter` image pull (about 49 MB to download, about 150 MB on disk with Docker 25) | toolkit install is a no-op and both images are served from cache; the node still downloads from GitHub, contacts the NVIDIA package repository and restarts Docker for the NVIDIA runtime | as for CPU nodes; the node registers the NVIDIA runtime from the toolkit in the AMI and restarts Docker, both local |

> **Validated live** (ParallelCluster 3.15.1, Amazon Linux 2023). Custom-AMI compute nodes were compared against a control queue on the stock AMI, both running the same installer pinned to `main`:
>
> - **CPU (`c5.large`)**: time from EC2 launch to `node-exporter` running was **~109 s on the custom AMI vs ~126 s on the stock AMI (~17 s faster)**. On the custom node the installer logged *"Container runtime already present (pre-baked AMI) — skipping OS bootstrap"*: **zero** Compose-plugin downloads and **zero** image pulls at boot, versus one of each on the stock node. Both served 665 `node_` metrics.
> - **GPU (`g4dn.xlarge`, Tesla T4)**: both the `node-exporter` image and the `dcgm-exporter` image (about 49 MB to download, about 150 MB on disk with Docker 25) were served from the pre-baked cache with **zero pulls at boot**, the NVIDIA Container Toolkit install was a no-op, and the OS bootstrap was skipped. This is where pre-baking helps most, since the stock path would otherwise download the large `dcgm-exporter` image on every scale-up.
>
> The launch-to-ready times above include the OS boot and the ParallelCluster bootstrap. Measure in your own environment before drawing conclusions.
>
> **On ParallelCluster 3.16.4**, with v3.6 after its release, one node of each type: launch to `node-exporter` running took 138 s in the default mode and 135 s in the offline mode against 188 s on the stock AMI on a `c6i.large` with Amazon Linux 2023, 151 s against 172 s on a `g4dn.xlarge`, and 191 s against 236 s on a `c6i.large` with Ubuntu 24.04. There the ParallelCluster bootstrap was not the same on both AMIs: from launch to the installer's start took 49 to 82 s longer on the custom AMIs.

**Benefits of the custom AMI approach:**

- Compute nodes become ready for Slurm much faster, so jobs start sooner and autoscaling is more responsive.
- Boot no longer pulls images from quay.io or nvcr.io and no longer installs Docker or the Compose plugin, which removes a class of transient boot failures and rate-limit issues. In the default mode, nodes still need outbound HTTPS: every boot downloads `post-install.sh` and the monitoring tree from GitHub (with `Args: latest`, it also reads the repository's `releases/latest` page), and GPU nodes still contact the NVIDIA package repository. See [Step 5](#step-5--reference-the-custom-ami-in-your-cluster-configuration). In the [offline boot mode](#offline-boot-mode), a node contacts no GitHub, container registry or package repository: ParallelCluster reads `post-install.sh` from your S3 bucket, and the node starts monitoring from what the AMI holds.
- More predictable, repeatable boot times across the fleet.

**Trade-off:** you take on the maintenance of rebuilding the AMI for each ParallelCluster version you upgrade to (see note above).

## Prerequisites

- The [AWS ParallelCluster CLI](https://docs.aws.amazon.com/parallelcluster/latest/ug/install-v3.html) installed, at the **same version** you use to create your cluster:
  ```bash
  pcluster version
  ```
- Credentials for an account/region where EC2 Image Builder can run (the build launches a temporary EC2 instance).
- The build component script from this repo, [`parallelcluster-setup/build-custom-ami-component.sh`](../parallelcluster-setup/build-custom-ami-component.sh). It reuses this repo's own installer to install Docker + the Compose plugin and pre-pulls the exact pinned images from the `compose/` files, and — when it detects an NVIDIA GPU on the build instance — installs the NVIDIA Container Toolkit and pre-pulls `dcgm-exporter`.

## Shortcut: `build-ami.sh`

If you just want the AMI, the helper [`parallelcluster-setup/build-ami.sh`](../parallelcluster-setup/build-ami.sh) automates Steps 1, 3 and 4 — it resolves the official base AMI, fills in the build template, and runs `pcluster build-image`:

```bash
# CPU AMI on Amazon Linux 2023
parallelcluster-setup/build-ami.sh --type cpu --os alinux2023 --region us-east-1 --wait

# GPU AMI (builds on a GPU instance; bakes the NVIDIA toolkit + dcgm-exporter image)
parallelcluster-setup/build-ami.sh --type gpu --os alinux2023 --region us-east-1 --wait

# CPU AMI on Amazon Linux 2023 for Graviton (arm64) instances
parallelcluster-setup/build-ami.sh --type cpu --os alinux2023 --region us-east-1 --arch arm64 --wait
```

It uses the templates [`build-image-cpu.yaml`](../parallelcluster-setup/build-image-cpu.yaml) / [`build-image-gpu.yaml`](../parallelcluster-setup/build-image-gpu.yaml). The manual steps below explain what it does and how to customize the build. Either way, continue at Step 5 to use the resulting AMI.

The build runs on an instance of the AMI's architecture. With `--arch x86_64`, the default, that is the template's `InstanceType`: `c5.xlarge` for a CPU AMI and `g4dn.xlarge` for a GPU AMI. With `--arch arm64` it is `c7g.xlarge` for a CPU AMI and `g5g.xlarge` for a GPU AMI. `--instance-type <type>` names another one, for example when that type has no capacity in your Region. The script prints the type next to the base AMI. A cluster's head node and compute nodes have one architecture, so an arm64 AMI is for the compute nodes of a cluster whose head node is arm64 too. With v3.6.2 on ParallelCluster 3.16.4, the arm64 CPU build took 30 minutes on a `c7g.xlarge`, and the install of a `c7g.large` compute node from its AMI ended 188 s after the node's launch, with no package-manager call and no image pull. The arm64 GPU build passed ParallelCluster's dry run only.

The image's ID is `monitoring-compute-<type>-<os>`, whatever the architecture, and ParallelCluster refuses an ID that is in use. `--image-id <id>` names another one: the arm64 example above needs it when the image of the first example exists.

## Step 1 — Find the official ParallelCluster base AMI for your version

The custom AMI must be built on the official ParallelCluster AMI matching your CLI version and target OS. List them:

```bash
pcluster list-official-images --region <your-region> --os alinux2023
```

Note the `amiId` returned for your OS (e.g. `ami-0123456789abcdef0`) — you'll use it as the `ParentImage` below. Supported `--os` values for this solution: `alinux2023`, `ubuntu2204`, `ubuntu2404` and `rhel9`, plus `alinux2` with ParallelCluster 3.15 or earlier.

## Step 2 — Choose how to reference the build component script

The build configuration references the component script by an `https` or `s3` URL.

- **Simplest:** reference the raw file of this release, `v3.6.2`, from this repository. A release tag can't be moved, so the build always runs the same script. The script installs the monitoring release that `latest` names when the AMI is built, which Step 4's log prints; a node whose `Args` name that release starts its containers from the baked images, and a node whose `Args` name another release downloads that release's tree and pulls the images that differ:
  ```
  https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.2/parallelcluster-setup/build-custom-ami-component.sh
  ```
- **Recommended for production:** upload a copy to your own S3 bucket so the build is reproducible and unaffected by upstream changes:
  ```bash
  aws s3 cp parallelcluster-setup/build-custom-ami-component.sh \
    s3://<your-bucket>/pcluster/build-custom-ami-component.sh
  ```
  Then reference `s3://<your-bucket>/pcluster/build-custom-ami-component.sh` and give the build instance read access (see the `Iam` note in Step 3).

## Step 3 — Create the build-image configuration file

Create `build-image-config.yaml`. Replace `ParentImage` with the AMI ID from Step 1 and set `InstanceType` for the architecture you target.

For a **CPU** compute-node AMI:

```yaml
Build:
  InstanceType: c5.xlarge
  ParentImage: ami-0123456789abcdef0   # from: pcluster list-official-images
  UpdateOsPackages:
    Enabled: false
  Components:
    - Type: script
      Value: https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.2/parallelcluster-setup/build-custom-ami-component.sh
```

For a **GPU** compute-node AMI, build on a GPU instance so the component installs the NVIDIA Container Toolkit and pre-pulls `dcgm-exporter`. You can also let ParallelCluster install the NVIDIA GPU driver/CUDA into the AMI:

```yaml
Build:
  InstanceType: g4dn.xlarge
  ParentImage: ami-0123456789abcdef0   # from: pcluster list-official-images
  UpdateOsPackages:
    Enabled: false
  Installation:
    NvidiaSoftware:
      Enabled: true                    # installs the NVIDIA GPU driver + CUDA
  Components:
    - Type: script
      Value: https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/v3.6.2/parallelcluster-setup/build-custom-ami-component.sh
```

> **If you host the script in your own S3 bucket**, grant the build instance read access:
> ```yaml
>   Iam:
>     AdditionalIamPolicies:
>       - Policy: arn:aws:iam::aws:policy/AmazonS3ReadOnlyAccess
> ```
> **Newer GPUs (e.g. B300):** the default `dcgm-exporter` image (4.10.0, with DCGM 4.8.0) covers B300. To pre-bake a different build, set `DCGM_EXPORTER_IMAGE` (by digest, to bypass the Docker 29.x OCI-index pull issue) in the component's environment — the script honors it, same as the boot-time installer. The override must be dcgm-exporter 4.9.0 or later, because `dcgm/counters.csv` uses the DCGM 4.7 field names. The AMI then holds only that image, so name the same image at boot, with `--dcgm-exporter-image=IMAGE` in the queue's `Args`: without it, a node pulls the default image at boot, and a node in the [offline boot mode](#offline-boot-mode) fails.

## Step 4 — Build the image

```bash
pcluster build-image \
  --image-id monitoring-compute-alinux2023 \
  --image-configuration build-image-config.yaml \
  --region <your-region>
```

Building takes up to ~1 hour (EC2 Image Builder provisions an instance, runs the component, creates the AMI, then launches and tests it).

Monitor progress:

```bash
# Overall status
pcluster describe-image --image-id monitoring-compute-alinux2023 --region <your-region>

# Tail build logs
pcluster list-image-log-streams --image-id monitoring-compute-alinux2023 --region <your-region>
pcluster get-image-log-events --image-id monitoring-compute-alinux2023 \
  --log-stream-name <stream-name> --region <your-region>
```

When the status is `BUILD_COMPLETE`, `describe-image` returns the new `amiId`. Note it for the next step.

## Step 5 — Reference the custom AMI in your cluster configuration

Point your compute queues at the custom AMI with `Image / CustomAmi`. Set it per queue (recommended, so the head node keeps the official AMI), or globally under the top-level `Image` section.

```yaml
Scheduling:
  Scheduler: slurm
  SlurmQueues:
    - Name: queue0
      Image:
        CustomAmi: ami-0abc123customami456   # the amiId from Step 4
      ComputeResources:
        - Name: queue0-compute-resource-0
          Instances:
            - InstanceType: c5n.large
          MinCount: 0
          MaxCount: 4
      # keep your existing Networking / Iam / CustomActions (OnNodeConfigured) here
```

Keep the existing `OnNodeConfigured` post-install action in place (see [the Quickstart in the README](../README.md#quickstart--parallelcluster)). On a custom AMI the installer detects the pre-baked runtime and short-circuits:

- It **skips the entire per-OS bootstrap** — no docker install and no Compose plugin download — logging *"Container runtime already present (pre-baked AMI) — skipping OS bootstrap"*.
- `docker compose ... up -d` starts the containers from the **pre-baked images** instead of pulling them. On GPU nodes this avoids the large `dcgm-exporter` download, and the installer skips the NVIDIA Container Toolkit that the AMI holds, logging *"nvidia-container-toolkit is already installed (…): not installing it again"*.

This behavior is automatic (added in `installer/install.sh` via `docker_runtime_ready`); no extra flag or slimmed script is needed. It needs installer v2.11 or later, the version that `Args` selects. With an older release the node runs the full OS bootstrap on every boot, and the custom AMI saves only the image pulls.

In the default mode, these steps still run on every compute-node boot, even on the fast path:

- ParallelCluster downloads `post-install.sh` from GitHub, and `post-install.sh` downloads the monitoring tree from GitHub. With `Args: latest` it first reads the tag that `https://github.com/aws-samples/aws-parallelcluster-monitoring/releases/latest` redirects to, without the GitHub REST API, and the install fails if it can't.
- On GPU nodes, the installer runs `nvidia-ctk runtime configure` and restarts Docker to activate the NVIDIA runtime. It downloads nothing for the NVIDIA Container Toolkit and runs no package manager: the node keeps the toolkit version of its AMI. Releases before v3.6 downloaded the toolkit's repository definition and ran the package manager against it at every boot.

The [offline boot mode](#offline-boot-mode) removes the GitHub downloads: ParallelCluster reads `post-install.sh` from your S3 bucket, and the node uses the tree, the toolkit and the images in the AMI.

The head/login node still needs the full installer (it configures Prometheus, Grafana, TLS, SSM, etc.), so leave it on the official AMI unless you also pre-bake its images. On a head or login node, the fast path also installs `jq` if the AMI lacks it.

## Offline boot mode

With `--offline` in `Args`, a compute node on an AMI built with `build-ami.sh` boots and starts monitoring without contacting GitHub, a container registry or a package repository:

- `post-install.sh` downloads no monitoring tree. It uses the tree that the AMI build put in `/opt/aws-parallelcluster-monitoring`.
- The installer uses the Docker, Compose plugin and images in the AMI and, on GPU nodes, the NVIDIA Container Toolkit in the AMI. It installs no package, and it starts the containers with `docker compose ... up -d --pull never`, so Compose never contacts a registry.

Without `--offline`, nodes behave as Step 5 describes.

### Requirements

- An AMI built with [`parallelcluster-setup/build-ami.sh`](../parallelcluster-setup/build-ami.sh), or with the build component of Step 3, from a release that has the offline boot mode. These AMIs carry `/opt/aws-parallelcluster-monitoring/.ami-bake`, two lines that name what the AMI holds:
  ```
  MONITORING_REF=<tag>
  MONITORING_REPO_SLUG=aws-samples/aws-parallelcluster-monitoring
  ```
  The component writes this file as its last step, so it exists only when the build installed everything. AMIs built by earlier releases don't have it; rebuild them.
- For GPU queues, a GPU AMI (`build-ami.sh --type gpu`) that holds the default `dcgm-exporter` image. A CPU AMI has neither the NVIDIA Container Toolkit nor the `dcgm-exporter` image. If you set `DCGM_EXPORTER_IMAGE` when you build an AMI for offline GPU queues, the AMI holds only the override: add `--dcgm-exporter-image=IMAGE`, with the same image, to the queue's `Args`, next to `--offline`. Without it Compose asks for the default image, and `--pull never` doesn't fetch it.
- ParallelCluster compute queues. The head node stays on the default mode (see [Head and login nodes](#head-and-login-nodes)). AWS PCS isn't covered.
- ParallelCluster 3.16.4 or later, so that the node's credentials stay out of its logs. ParallelCluster's notes of 3.16.4 fix "the custom action executor logging the session token and the access key id of the node credentials, as part of the signed requests used to download custom action scripts from S3", which is how an offline queue gets its `post-install.sh`. On ParallelCluster 3.16.3 the nodes of an offline queue logged those temporary credentials of the queue's role at each boot, in logs that ParallelCluster ships to the cluster's log group when CloudWatch logs are on, and that the Cluster Logs dashboard shows. Versions before 3.16.3 were not checked. A script at an `https://` address, as in the README's quickstart, is downloaded without a signature, and was not affected.

### Get `post-install.sh` from S3

ParallelCluster downloads the `OnNodeConfigured` script itself, before the script runs, and it accepts only `https://` and `s3://` URLs. A GitHub URL would make every boot contact GitHub again, and ParallelCluster can't run a script that is already on the node. So offline queues read `post-install.sh` from an S3 bucket.

Upload the `post-install.sh` of the release that the AMI holds. The build log names that release on the line `[build-ami] Resolved 'latest' -> <tag>`, and again on `Wrote the bake marker /opt/aws-parallelcluster-monitoring/.ami-bake: MONITORING_REF=<tag>` (Step 4 shows how to read the build log):

```bash
curl -fsSL -o post-install.sh \
  https://raw.githubusercontent.com/aws-samples/aws-parallelcluster-monitoring/<tag>/post-install.sh
aws s3 cp post-install.sh s3://<bucket>/aws-parallelcluster-monitoring/<tag>/post-install.sh
```

Use a bucket in the cluster's Region. In subnets without internet access, the S3 gateway endpoint that ParallelCluster already needs there serves the download (see [AWS ParallelCluster in a single subnet with no internet access](https://docs.aws.amazon.com/parallelcluster/latest/ug/aws-parallelcluster-in-a-single-public-subnet-no-internet-v3.html)). A gateway endpoint reaches only buckets in its own Region.

Every node of an offline queue runs the script at that key as root at each boot, so whoever can write it decides what those nodes run. Only administrators should be able to write the `aws-parallelcluster-monitoring/` prefix of the bucket. The queues themselves only read it (see [Queue configuration](#queue-configuration)).

### Queue configuration

```yaml
Scheduling:
  Scheduler: slurm
  SlurmQueues:
    - Name: queue0
      Image:
        CustomAmi: ami-0abc123customami456   # built with build-ami.sh
      CustomActions:
        OnNodeConfigured:
          Script: s3://<bucket>/aws-parallelcluster-monitoring/<tag>/post-install.sh
          Args:
            - --offline
      Iam:
        S3Access:
          - BucketName: <bucket>
            KeyName: aws-parallelcluster-monitoring/*
        AdditionalIamPolicies:
          - Policy: arn:aws:iam::<account-id>:policy/pcluster-monitoring-compute-nodes
      # keep your existing ComputeResources and Networking here
```

From `S3Access`, ParallelCluster adds a policy to the queue's role that allows `s3:Get*` and `s3:List*` on `arn:aws:s3:::<bucket>/aws-parallelcluster-monitoring/*` only. `pcluster-monitoring-compute-nodes` gives SSM access to the queue's nodes without letting a job read the Grafana admin password; leave it out when you don't reach the nodes through SSM (see [Compute nodes](../iam/README.md#compute-nodes) in iam/README.md). The monitoring policy of [iam/README.md](../iam/README.md) and `AmazonSSMManagedInstanceCore` stay off the queues. A queue that needs the managed policy for other Systems Manager features, such as State Manager or Patch Manager, gets it next to `pcluster-monitoring-compute-nodes`, whose deny still holds.

With `Args: [--offline]`, the node uses the version that the AMI holds and prints `Offline mode: using <tag> baked into this AMI (/opt/aws-parallelcluster-monitoring); no download`. To also check that the AMI holds the version you expect, put that version before the option:

```yaml
          Args:
            - <tag>
            - --offline
```

### What still runs at boot

- ParallelCluster downloads `post-install.sh` from S3 with the queue's role.
- On GPU nodes, the installer runs `nvidia-ctk runtime configure --runtime=docker` and restarts Docker to load the NVIDIA runtime. Both steps are local.
- The installer's other steps are local too: the EFA collector timer, and `docker compose ... up -d --pull never` with the images in the AMI. The install log, `/var/log/parallelcluster-monitoring-install.log`, has the line `Offline mode: using the AMI's container runtime and images; no downloads, package installs or image pulls`.
- ParallelCluster's own bootstrap still calls AWS services in the Region, as on any node, and the operating system's services still run. On Amazon Linux 2023, for example, the `update-motd` service runs `dnf` once at boot to count available updates. Without access to the package repositories, it fails quietly and the boot goes on.

### When the offline boot fails

Each case below fails the node's bootstrap with the `monitoring install FAILED with exit <n>` banner, like any failed install. None of them downloads anything first.

| Case | Message |
|---|---|
| The AMI has no bake marker: an official AMI, or one built by an earlier release. A head node on the official AMI, as Step 5 recommends, stops here too | `ERROR: offline mode needs the monitoring tree that parallelcluster-setup/build-ami.sh bakes into the AMI; /opt/aws-parallelcluster-monitoring/.ami-bake not found` |
| `Args` name `latest`, which needs GitHub | `ERROR: offline mode can't resolve latest (it needs GitHub); this AMI holds <tag>: pass that version or none` |
| `Args` name a version other than the one the AMI holds | `ERROR: Args ask for <version>, but this AMI holds <tag>: rebuild the AMI or change Args` |
| A head node on an AMI that has the bake marker, such as one built with `build-ami.sh` | `[monitoring-install][ERROR] Offline mode (--offline) supports compute nodes only, and this is a head node. Remove --offline from this node's arguments` |
| Docker or the Compose plugin doesn't work on the node | `[monitoring-install][ERROR] Offline mode: Docker and the Docker Compose plugin aren't usable on this node, and offline mode doesn't install them. Use an AMI built with parallelcluster-setup/build-ami.sh` |
| A GPU node without the NVIDIA Container Toolkit, such as a CPU AMI in a GPU queue | `[monitoring-install][ERROR] Offline mode: the NVIDIA Container Toolkit isn't installed on this GPU node. Use an AMI built with parallelcluster-setup/build-ami.sh --type gpu` |
| A GPU AMI built with `DCGM_EXPORTER_IMAGE` set, which lacks the default `dcgm-exporter` image, in a queue whose `Args` don't name that image with `--dcgm-exporter-image` | `docker compose ... up -d --pull never` fails with a `No such image` error that names the default `dcgm-exporter` image |

The `ERROR:` lines come from `post-install.sh`, before the installer runs. The `[monitoring-install][ERROR]` lines come from the installer, and the `No such image` error from the `docker compose` command that the installer runs; the install log has both.

To let a compute node join the cluster without monitoring when its offline boot fails, add `--compute-failure=continue`:

```yaml
          Args:
            - --offline
            - --compute-failure=continue
```

The failure then shows in the node's journal (`journalctl -t aws-parallelcluster-monitoring`) and in monitoring, through the `MonitoringInstallFailed` or the `ComputeNodeNotMonitored` alert, as [Failed installs on compute nodes](../README.md#failed-installs-on-compute-nodes) in the README describes. ParallelCluster doesn't keep the error output of an `OnNodeConfigured` script that exits 0, so to see the error itself, run `post-install.sh` again on the node with the same arguments.

### Head and login nodes

Keep the head node and login nodes on the default mode, with the script from GitHub. Their installer pulls the head-node images and, on a ParallelCluster head node whose slurmctld doesn't serve [native Slurm metrics](slurm-metrics.md), downloads the Slurm exporter from GitHub, so it refuses `--offline`. On the official AMI, `post-install.sh` stops first, because the AMI has no bake marker; on an AMI with the marker, the installer refuses (see the table above).

### Upgrades

The AMI holds one release. To move offline queues to another release:

1. Rebuild the AMI (Steps 1–4, or `build-ami.sh`). It bakes the release that `latest` names at build time.
2. Upload that release's `post-install.sh` to `s3://<bucket>/aws-parallelcluster-monitoring/<tag>/post-install.sh`.
3. Change the queue's `CustomAmi` and `Script` together and run `pcluster update-cluster`. Both settings need the compute fleet stopped or a `QueueUpdateStrategy`.

## Maintenance reminder

Custom AMIs are pinned to a ParallelCluster version. **Each time you upgrade the ParallelCluster CLI**, rebuild the AMI (repeat Steps 1–4 with the new version's base image) and update `CustomAmi` in your cluster config. Otherwise cluster create/update fails validation because of the version mismatch. Bump container/tool versions in the repo's `compose/*.yml` and `installer/` — the build component reads them from there, so a rebuilt AMI automatically matches the boot-time installer.

## References

- [Building a custom AWS ParallelCluster AMI](https://docs.aws.amazon.com/parallelcluster/latest/ug/building-custom-ami-v3.html)
- [AWS ParallelCluster AMI customization](https://docs.aws.amazon.com/parallelcluster/latest/ug/custom-ami-v3.html)
- [`pcluster build-image` command reference](https://docs.aws.amazon.com/parallelcluster/latest/ug/pcluster.build-image-v3.html)
- [Build section reference](https://docs.aws.amazon.com/parallelcluster/latest/ug/Build-v3.html)
