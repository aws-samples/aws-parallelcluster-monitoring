# Least-privilege IAM policy

This directory contains a least-privilege IAM policy for the monitoring
stack on the ParallelCluster HeadNode, and a policy for compute nodes
([Compute nodes](#compute-nodes)). The HeadNode's policy replaces the
**five** AWS-managed policies of the README's quick-start alternative:

- `CloudWatchFullAccess` → only reads of CloudWatch metrics in the
  cluster's region, plus Logs reads and Logs Insights queries on the
  cluster's log groups
- `AWSPriceListServiceFullAccess` → only `pricing:GetProducts`
- `AmazonSSMFullAccess` → **very** overbroad; only the cluster's own Grafana
  parameters
- `AWSCloudFormationReadOnlyAccess` → not needed: the monitoring stack makes
  no CloudFormation calls
- `AmazonEC2ReadOnlyAccess` → only `ec2:DescribeInstances`,
  `ec2:DescribeVolumes` and `ec2:DescribeSpotPriceHistory`, in the
  cluster's region

Attach it to the **HeadNode only**. Compute nodes run only node_exporter
(and dcgm-exporter on GPU nodes) and make no AWS calls for monitoring.
Every job on a compute node can use the node's role, so this policy on a
queue would let any job read and change the Grafana admin password. For SSM
access to compute nodes, this directory has a second policy: see
[Compute nodes](#compute-nodes).

The policy is resource-scoped to your cluster's name and region, so even
if someone compromises the HeadNode they can't pivot to other resources.

## What the policy grants

| Sid | Actions and what calls them | Resource scope |
|---|---|---|
| EC2DescribeForPrometheusSdAndCostMetrics | `ec2:DescribeInstances`: Prometheus EC2 service discovery and the cost collector (`cluster-cost-collector`). `ec2:DescribeVolumes` and `ec2:DescribeSpotPriceHistory`: the cost collector, for the EBS volumes of cluster instances and Spot prices | Region-scoped via condition |
| PricingReadForCostMetrics | `pricing:GetProducts`: the cost collector, for EC2, EBS and AWS PCS list prices | Global (pricing is a global service) |
| S3ReadPostInstallBucketOnly | `s3:GetObject`, `s3:GetObjectVersion`, `s3:ListBucket`: only if you host the HeadNode's `post-install.sh` in your own S3 bucket. `render-policy.sh` adds this statement only when you pass the bucket | Only that bucket |
| SSMGrafanaPasswordForThisClusterOnly | `ssm:GetParameter`, `ssm:PutParameter`, `ssm:AddTagsToResource`: the installer stores the Grafana admin password; the installer and, at every boot, `grafana-cognito-refresh.service` read the optional Cognito config; the password refresh reads the password | Only `/parallelcluster/${ClusterName}/grafana/*` |
| KMSForSSMSecureString | `kms:Decrypt`: decrypt the SecureString parameters | Only via `ssm.${Region}.amazonaws.com` |
| CloudWatchMetricsReadForStorageDashboard | `cloudwatch:ListMetrics`, `cloudwatch:GetMetricStatistics`: cloudwatch-exporter (FSx and EFS metrics for the Storage dashboard) and the Grafana CloudWatch datasource health check | Region-scoped via condition |
| CloudWatchLogsReadForClusterLogs | `logs:StartQuery`, `logs:GetLogGroupFields`, `logs:FilterLogEvents`, `logs:GetLogEvents`: the Cluster Logs dashboard, which runs Logs Insights queries through the Grafana CloudWatch datasource | Only `/aws/parallelcluster/${ClusterName}*` |
| CloudWatchLogsQueryAndListForClusterLogs | `logs:DescribeLogGroups`, `logs:GetQueryResults`, `logs:StopQuery`: the log group list, Logs Insights results, and the datasource health check | Region-scoped via condition. `DescribeLogGroups` and `StopQuery` can't be scoped to a log group |

## What the policy does NOT grant

- Writing CloudWatch metrics or logs (Grafana and cloudwatch-exporter only
  read)
- EC2 actions besides DescribeInstances, DescribeVolumes and
  DescribeSpotPriceHistory
- CloudFormation or FSx API calls (FSx metrics come from CloudWatch)
- Any IAM action
- S3 access, unless you pass a bucket to `render-policy.sh`; then only read
  access to that bucket, for the HeadNode's `post-install.sh`
- SSM parameters outside `/parallelcluster/${ClusterName}/grafana/*`
- Log events and Logs Insights queries outside
  `/aws/parallelcluster/${ClusterName}*` (`logs:DescribeLogGroups` lists the
  region's log group names, not their events)
- Access in other regions (every statement except pricing and the optional
  S3 bucket is limited to the cluster's region)

## How to use it

### Option 1: a managed policy in your pcluster.yaml

Render a concrete policy JSON:

```bash
./iam/render-policy.sh <cluster-name> <region> [account-id] [s3-bucket] > my-policy.json
```

Create an IAM managed policy from it:

```bash
aws iam create-policy \
    --policy-name pcluster-monitoring-<cluster-name> \
    --policy-document file://my-policy.json
```

If you created the policy from an earlier release, render it again and
make the new document the default version instead:

```bash
aws iam create-policy-version \
    --policy-arn arn:aws:iam::<account-id>:policy/pcluster-monitoring-<cluster-name> \
    --policy-document file://my-policy.json --set-as-default
```

A managed policy keeps at most five versions. If yours has five, delete an
old non-default version first with `aws iam delete-policy-version`.

Then in your `pcluster.yaml`, replace the 5 AWS-managed policies on the
HeadNode with the ARN you just got:

```yaml
HeadNode:
  Iam:
    AdditionalIamPolicies:
      - Policy: arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore   # keep
      # Replace these five:
      # - Policy: arn:aws:iam::aws:policy/AWSCloudFormationReadOnlyAccess
      # - Policy: arn:aws:iam::aws:policy/CloudWatchFullAccess
      # - Policy: arn:aws:iam::aws:policy/AWSPriceListServiceFullAccess
      # - Policy: arn:aws:iam::aws:policy/AmazonSSMFullAccess
      # - Policy: arn:aws:iam::aws:policy/AmazonEC2ReadOnlyAccess
      # With:
      - Policy: arn:aws:iam::<account-id>:policy/pcluster-monitoring-<cluster-name>
```

Don't add it to your `SlurmQueues`. Compute nodes make no AWS calls for
monitoring, and the policy can read and change the Grafana admin password,
so on a compute node any job could do that. Don't give queues
`AmazonSSMManagedInstanceCore` either: it lets any job read the password
and the Cognito settings. For SSM access to their nodes, queues get the
policy of [Compute nodes](#compute-nodes).
Queues in the offline boot mode also need `Iam/S3Access`; see
[Compute queues in the offline boot mode](#compute-queues-in-the-offline-boot-mode).

### Option 2: CloudFormation

Embed the template as an inline policy in a custom IAM role; pass that
role's ARN to pcluster via `HeadNode.Iam.InstanceRole`. See the AWS
ParallelCluster docs for inline custom roles.

### Compute queues in the offline boot mode

A queue in the [offline boot mode](../docs/custom-ami.md#offline-boot-mode)
reads its `post-install.sh` from your S3 bucket. Give the queue that access
with its own `Iam/S3Access`, not with this policy, which stays off the
queues (see Option 1):

```yaml
Iam:
  S3Access:
    - BucketName: <bucket>
      KeyName: aws-parallelcluster-monitoring/*
```

ParallelCluster generates the policy for it: `s3:Get*` and `s3:List*` on
`arn:aws:s3:::<bucket>/aws-parallelcluster-monitoring/*` only.

## Compute nodes

`monitoring-compute-node-policy.json` is the policy for the roles of compute
nodes: ParallelCluster queues and AWS PCS compute node groups. Compute nodes
make no AWS calls for monitoring. The policy gives SSM access to them, and
keeps the stack's secrets from the jobs that run on them.

Every job on a compute node can use the node's role: the instance metadata
service answers every process there, and ParallelCluster's `Imds.Secured`
covers the head node only. `AmazonSSMManagedInstanceCore`, the usual policy
for SSM access, allows `ssm:GetParameter` and `ssm:GetParameters` on every
parameter. The Grafana admin password and the Cognito settings are
SecureString parameters under the default key, which every principal of the
account may use through Parameter Store. So with the managed policy on a
queue, any job can read both, for every cluster in the account.

| Sid | Effect | Actions | Resource scope |
|---|---|---|---|
| SsmAgentSessionManagerAndRunCommand | Allow | `ssm:UpdateInstanceInformation`, the four `ssmmessages` channel actions and the six `ec2messages` actions: what the SSM agent needs for Session Manager, port forwarding included, and for Run Command. They are a subset of `AmazonSSMManagedInstanceCore`, without any parameter action | `*` |
| DenyTheGrafanaParametersOfEveryCluster | Deny | `ssm:*` | The parameters `/parallelcluster/*/grafana/*` and `/pcs/*/grafana/*`, in every partition, Region and account |
| DenyReadsByPathAboveThem | Deny | `ssm:GetParametersByPath` | The paths above those parameters: `/`, `/parallelcluster`, `/parallelcluster/*`, `/pcs` and `/pcs/*` |

The second Deny is there because Parameter Store authorizes
`GetParametersByPath` against the path that the call names, not against the
parameters that it returns. A Deny on a parameter doesn't stop a read by
path from above it, so every path above must be denied too; see
[Managing access to Parameter Store parameters using IAM policies](https://docs.aws.amazon.com/systems-manager/latest/userguide/sysman-paramstore-access.html).
So the policy denies `GetParametersByPath` on `/`, on `/parallelcluster`
and `/pcs`, and on every path below those two, even where another policy
allows it. Reads by path elsewhere, such as `/my/app`, are not denied.

The file has no placeholder: one policy serves the queues of every cluster.
Create it once per account, at the top of a checkout of this repository:

```bash
aws iam create-policy --policy-name pcluster-monitoring-compute-nodes \
    --policy-document file://iam/monitoring-compute-node-policy.json
```

- **ParallelCluster.** Put it on each queue whose nodes you reach through
  SSM, in place of `AmazonSSMManagedInstanceCore`:

  ```yaml
  Scheduling:
    SlurmQueues:
      - Name: <queue-name>
        Iam:
          AdditionalIamPolicies:
            - Policy: arn:aws:iam::<account-id>:policy/pcluster-monitoring-compute-nodes
  ```

- **AWS PCS.** Attach it to the role of each compute node group's instance
  profile, in place of `AmazonSSMManagedInstanceCore`.
- **A queue or node group that needs `AmazonSSMManagedInstanceCore`** for
  other Systems Manager features, such as State Manager or Patch Manager,
  gets both policies. A Deny wins over every Allow, so the managed policy
  then can't read the Grafana parameters.
- **Never on the head or login node's role.** That role reads and writes its
  own Grafana parameters, and the Deny would stop the installer and the
  password refresh.
- **A queue whose nodes need no SSM access** needs neither policy.

For clusters that already run with `AmazonSSMManagedInstanceCore` on their
queues or compute node groups, the release notes that introduced this
policy, in [CHANGELOG.md](../CHANGELOG.md), give the steps, a check with the
IAM policy simulator, and what to do about the secrets.

## Validation

v3.0 changes only the EC2 statement, so its validation checks the actions
the cost collector calls. Both checks passed on 2026-11-26:
- **IAM policy simulator** (`aws iam simulate-custom-policy`):
  `ec2:DescribeInstances`, `ec2:DescribeVolumes`,
  `ec2:DescribeSpotPriceHistory` and `pricing:GetProducts` are allowed for
  the rendered policy in the cluster's region, for the five managed
  policies of the README's quick start and of
  `parallelcluster-setup/pcluster.yaml`, and for the README's PCS
  login-node permissions, which also allow `pcs:GetCluster` and
  `pcs:ListComputeNodeGroups`. The three EC2 actions are denied in another
  region. Without `AmazonEC2ReadOnlyAccess`, as in v2.13's quick start,
  `ec2:DescribeSpotPriceHistory` is denied.
- **A live ParallelCluster 3.16.3 cluster whose HeadNode has only this
  policy** and `AmazonSSMManagedInstanceCore`: three cost collector runs
  reported every stage OK, with no AccessDenied error, and a run after the
  price cache was removed fetched the list prices again and reported every
  stage OK.

The policy's other statements are unchanged since v2.12, and their checks
(SSM parameters, log groups, FSx, EFS and the Grafana CloudWatch
datasource) weren't repeated for v3.0.

`monitoring-compute-node-policy.json` was checked on 2026-12-18 with IAM
Access Analyzer (`aws accessanalyzer validate-policy`: no finding) and the
IAM policy simulator (`aws iam simulate-custom-policy`):
- **The policy alone:** `explicitDeny` for `ssm:GetParameter`,
  `ssm:GetParameters`, `ssm:GetParametersByPath`, `ssm:GetParameterHistory`,
  `ssm:PutParameter` and `ssm:DeleteParameter` on the admin password and
  the Cognito parameter of a ParallelCluster cluster and of an AWS PCS
  cluster, and `allowed` for the agent's 11 actions.
- **Next to `AmazonSSMManagedInstanceCore`:** `explicitDeny` for
  `ssm:GetParameter` and `ssm:GetParameters` on the same four parameters,
  also with ARNs of the `aws-us-gov` and `aws-cn` partitions, and `allowed`
  on another parameter. The managed policy alone gives `allowed` on all
  four.
- **Next to a policy that allows `ssm:GetParametersByPath` on every
  resource:** `explicitDeny` on `/parallelcluster`,
  `/parallelcluster/<cluster>`, `/parallelcluster/<cluster>/grafana`, `/pcs`
  and `/pcs/<cluster-id>`, and `allowed` on `/my/app`. The simulator doesn't
  evaluate the root path `/`.
