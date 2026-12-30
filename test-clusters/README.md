# Test clusters

Scripts that create a ParallelCluster cluster and an AWS PCS cluster for
end-to-end tests of the monitoring stack, and delete them afterwards. They
aren't part of the release; they keep the test setup reproducible.

## Parameters

Set the parameters in `config.env`, which git ignores (start from
`config.env.example`), or in the environment. [settings.sh](settings.sh)
describes each one. Only two are required:

- `REGION`: the AWS Region of the clusters.
- `SUBNET_ID`: the subnet of every node. It needs a route to the internet,
  through an internet gateway or a NAT gateway, for the installer's
  downloads and for SSM.

`REF` and `REPO` select what the nodes install: by default the `main` branch
of aws-samples/aws-parallelcluster-monitoring. To test a branch of a fork,
set `REPO=<you>/aws-parallelcluster-monitoring` and `REF=<branch>`.

## What gets created

| Resource | Cluster | On-Demand price in us-east-1 |
|---|---|---|
| Head node, t3.medium | ParallelCluster | $0.0416/hr |
| CPU compute node, t3.medium, always on | ParallelCluster | $0.0416/hr |
| GPU compute node, g4dn.xlarge, always on | ParallelCluster | $0.526/hr |
| EFS for `/home`, created and deleted by ParallelCluster | ParallelCluster | $0.30/GB-month |
| Login node, t3.medium | AWS PCS | $0.0416/hr, plus $0.08/hr for AWS PCS |
| CPU compute node, t3.medium, always on | AWS PCS | $0.0416/hr, plus $0.08/hr for AWS PCS |
| GPU compute node, g4dn.xlarge, always on | AWS PCS | $0.526/hr, plus $0.08/hr for AWS PCS |
| Slurm controller, size SMALL | AWS PCS | $0.5825/hr |
| EFS for `/home`, from `efs-create.sh` | AWS PCS | $0.30/GB-month |

**Total: about $0.61/hr for ParallelCluster and $1.43/hr for AWS PCS while
they run**, plus the EBS volumes and the data stored on EFS. Delete them with
`teardown.sh` when you're done.

## Files

- `settings.sh`: the parameters, read by every script.
- `config.env.example`: a starting point for `config.env`.
- `pc-create.sh`: writes the ParallelCluster configuration to
  `.state/pc-cluster.yaml` and creates the cluster. With `--dryrun`, it only
  validates the configuration with `pcluster create-cluster --dryrun true`.
- `efs-create.sh`: creates the EFS file system that the AWS PCS nodes mount
  at `/home`. ParallelCluster doesn't need it.
- `pcs-create.sh`: creates the AWS PCS cluster, its security group, IAM
  roles, launch templates, node groups and queues.
- `connect.sh`: prints the SSM commands that open Grafana and read its admin
  password.
- `teardown.sh`: deletes everything, in reverse dependency order.
- `screenshots.js`: takes the README's screenshots from a running cluster.
  See [Screenshots for the README](#screenshots-for-the-readme).

`.state/`, which git ignores, holds the generated configuration and the IDs
that `connect.sh` and `teardown.sh` read.

## Usage

```bash
cd test-clusters/
cp config.env.example config.env   # then set REGION, SUBNET_ID and REF
bash pc-create.sh --dryrun         # validates the configuration; creates only two IAM policies
bash pc-create.sh                  # 15-25 minutes
bash efs-create.sh                 # about 1 minute, for AWS PCS only
bash pcs-create.sh                 # 10-20 minutes
bash connect.sh                    # prints the connection commands

# When done:
bash teardown.sh                   # blocks until everything is deleted
```

## Screenshots for the README

`screenshots.js` takes the seven images of `docs/screenshots/`, which the
README shows, from a cluster that runs the monitoring stack. Run it again
when a release changes one of these pages, so that the images show the
release.

It needs Node.js 18 or later, the `puppeteer-core` module, Chrome or
Chromium, and the AWS CLI with credentials that may read the Grafana admin
password. It was written for `puppeteer-core` 25. Install the module outside
the checkout:

```bash
npm install --prefix "$HOME/monitoring-screenshots" puppeteer-core@25
export NODE_PATH="$HOME/monitoring-screenshots/node_modules"
```

The script looks for Chrome in the usual places. Set `CHROME_PATH` to the
binary when it finds none.

1. Give the cluster something to show: jobs that run on a CPU node and on
   the GPU node, and pending jobs.
2. Open the SSM port forward that `connect.sh` prints, and leave it open.
   Its local port is 8443 for the ParallelCluster cluster and 8444 for the
   AWS PCS cluster. The script sends the Grafana admin password to that
   port, so check that the port forward is yours and open before the next
   step.
3. From the top of the checkout, run the script with that port and with the
   name of the password's parameter, which `connect.sh` also prints:

   ```bash
   node test-clusters/screenshots.js --port 8443 \
       --password-parameter /parallelcluster/<cluster-name>/grafana/admin-password \
       --region <region> --out <dir> --replace <cluster-name>=demo
   ```

4. Look at each image in `<dir>`, then copy the seven files to
   `docs/screenshots/`. They keep their names, so the README needs no
   change.

What the script does:

- **It reads the admin password from Parameter Store into memory,** with
  the AWS CLI. It never prints the password and never writes it to a file.
  It signs in with a POST to `/grafana/login`, and accepts nginx's
  self-signed certificate.
- **It sends the admin password to `https://localhost:<port>` without
  checking the certificate.** Whatever listens on that local port gets the
  password. With your SSM port forward open, that is nginx on the node.
  Without it, on a workstation that others use, it is the process that took
  the port. So give `--port` only the port of your own port forward, while
  it is open.
- **It opens each page in headless Chrome,** 1920 px wide. The Grafana pages
  are in kiosk mode, without Grafana's menus. Each dashboard gets a fixed
  time range that ends when the script starts, and its image ends below its
  last panel.

  | File | Page | Time range |
  |---|---|---|
  | `landing-page.png` | `/` | |
  | `dashboard-list.png` | `/grafana/dashboards` | |
  | `cluster-summary.png` | Cluster Summary | 1 hour |
  | `compute-node-list.png` | Compute Node List | 15 minutes |
  | `compute-node-details.png` | Compute Node Details, for the first compute node by host name | 15 minutes |
  | `gpu-node-list.png` | GPU Node List | 1 hour |
  | `cluster-costs.png` | Cluster Costs | 24 hours |

  A GPU node is a compute node too. With `--gpu-node <host name>`, Compute
  Node Details is shot for the first compute node other than that one.
- **It replaces identifiers in the page before each shot.** It rewrites the
  page's text, and rewrites it again whenever the page changes:
  - instance IDs become `i-0123456789abcdef0` and the IDs that follow it;
  - IPv4 addresses become `10.0.0.10`, `10.0.0.11` and so on, and a host
    name such as `ip-10-0-0-10` follows its address. 127.0.0.1 and 0.0.0.0
    stay;
  - IPv6 addresses, in full or with `::`, become `2001:db8::10`,
    `2001:db8::11` and so on. `::1` stays, and a time such as 12:34:56 is
    not taken for an address;
  - AWS PCS IDs, of a cluster or of a node group, become `pcs_ng00000001`
    and the IDs that follow it;
  - file system, VPC and subnet IDs get the same 17 digits after their
    prefix;
  - every 12-digit number, as an AWS account ID is one, becomes
    `123456789012` and the numbers that follow it;
  - each `--replace OLD=NEW` replaces the text OLD with NEW. Use it for the
    cluster's name, and for user, account, job and queue names that should
    not show. The option may be given several times.

  A value gets the same placeholder on every page.
- **It fails when a page's text still holds an identifier afterwards,** and
  keeps no image of that page. An identifier that is split over two
  elements of a page is such a case.
- **It prints,** for each file, the number of replacements of each kind,
  and at the end the number of distinct values of each kind.

The script can't rewrite text that a page draws in a canvas, such as the
axis of a graph, and it doesn't know names. So look at each image before you
publish it.

## Notes

- **ParallelCluster version.** `pc-create.sh` and `teardown.sh` run the
  pcluster CLI on `PATH`, or `$PCLUSTER`. The CLI's version is the cluster's
  version. The CLI of ParallelCluster 3.16.4 needs Python 3.10 or later,
  where 3.16.3's also ran on Python 3.9. On Amazon Linux 2023, whose
  `python3` is 3.9, install it with a newer Python, in a virtual environment
  of its own.
- **AMIs.** ParallelCluster uses its official Amazon Linux 2023 AMI. On AWS
  PCS, the login and CPU nodes use the newest AWS PCS sample AMI for Amazon
  Linux 2023, and the GPU node the newest PCS-ready DLAMI (Ubuntu 24.04),
  which has the NVIDIA driver. The scripts look the AMIs up by name; set
  `AMI_ID` or `GPU_AMI_ID` to use others.
- **Slurm.** The AWS PCS cluster runs Slurm `SLURM_VERSION`, 26.05 by default
  (AWS PCS also offers 25.11), with the OpenMetrics settings of the README's
  AWS PCS quickstart. ParallelCluster brings its own Slurm.
- **AWS PCS node groups.** They use custom launch templates (launch template
  mode `CUSTOM`, the API's default), as in the README's AWS PCS quickstart:
  the user data runs `post-install.sh`, and the instance tags mark the login
  node. The login node is a node group in no queue. The scripts don't create
  node groups with standard configuration (`MANAGED`), the AWS PCS console's
  default.
- **IAM.** The clusters get the policies of [iam/](../iam/README.md), as the
  README's quickstarts describe, and no broad AWS-managed policy:
  - On ParallelCluster, the head node gets `AmazonSSMManagedInstanceCore`
    and `PREFIX-pc-monitoring`, which is what `iam/render-policy.sh` prints
    for the cluster. The queues get only `PREFIX-compute-nodes`, the policy
    of `iam/monitoring-compute-node-policy.json`, for SSM access.
  - On AWS PCS, the login node gets only `PREFIX-pcs-login`, which is what
    `iam/render-policy.sh --platform pcs` prints for the cluster, SSM access
    included. The compute nodes get `pcs:RegisterComputeNodeGroupInstance`
    and `PREFIX-compute-nodes`.

  The scripts create the three policies when they don't exist. The dry run
  creates the two of ParallelCluster. A later run makes the current
  rendering the default version of `PREFIX-pc-monitoring` and of
  `PREFIX-pcs-login`. `teardown.sh` deletes all three.
- **Access.** The scripts reach the nodes through SSM, so no key pair is
  needed, and the dry run's `KeyPairValidator` warning is expected. Set
  `KEY_NAME` to add one. The head node's SSH port admits `SSH_ALLOWED_IPS`,
  by default the IPv4 range of the subnet's VPC: ParallelCluster opens it to
  every IPv4 address when the configuration names no range.
- **Storage.** `FSX_ID` mounts an existing FSx for Lustre file system at
  `/shared` on the ParallelCluster cluster. The Storage dashboard reads the
  CloudWatch metrics of every FSx and EFS file system in the Region, mounted
  or not.
- **Names and tags.** Resource names start with `PREFIX` (`monitoring-test`).
  Every resource has the tag `aws-parallelcluster-monitoring-test`, and the
  tags in `TAGS`.
