# Least-privilege IAM policies

This directory contains the IAM policies of the monitoring stack:

| File | For the role of | Section |
|---|---|---|
| `monitoring-head-node-policy.json` | The HeadNode of a ParallelCluster cluster | [What the policy grants](#what-the-policy-grants) and [How to use it](#how-to-use-it) |
| `monitoring-login-node-policy.json` | The login node of an AWS PCS cluster | [AWS PCS login nodes](#aws-pcs-login-nodes) |
| `monitoring-compute-node-policy.json` | Compute nodes: ParallelCluster queues and AWS PCS compute node groups | [Compute nodes](#compute-nodes) |

The first two are templates. `render-policy.sh` fills one in for one
cluster: its name or ID, its Region and your account. The rendered policy
names that cluster's resources. It allows nothing on the Grafana
parameters, the log groups or the AWS PCS resources of another cluster.

Up to v3.4.4 the README also offered a quick-start alternative for the
HeadNode: five broad AWS-managed policies, with full access to CloudWatch,
the AWS Price List and Systems Manager and read-only access to
CloudFormation and Amazon EC2. The HeadNode's policy replaces all five. It
grants what the stack calls and nothing else:

- CloudWatch: only reads of metrics in the cluster's region, plus Logs
  reads and Logs Insights queries on the cluster's log group
- AWS Price List: only `pricing:GetProducts`
- Systems Manager: only the cluster's own Grafana parameters, which the
  role can read, and of which it can create the admin password once
- CloudFormation: nothing. The monitoring stack makes no CloudFormation
  calls
- Amazon EC2: only `ec2:DescribeAvailabilityZones`,
  `ec2:DescribeInstances`, `ec2:DescribeVolumes` and
  `ec2:DescribeSpotPriceHistory`, in the cluster's region
- CloudWatch cross-account observability: only `oam:ListSinks`, in the
  cluster's region

Attach it to the **HeadNode only**. Compute nodes run only node_exporter
(and dcgm-exporter on GPU nodes) and make no AWS calls for monitoring.
Every job on a compute node can use the node's role, so this policy on a
queue would let any job read the Grafana admin password and the Cognito
settings. For SSM access to compute nodes, this directory has a second
policy: see [Compute nodes](#compute-nodes).

## What the policy grants

| Sid | Actions and what calls them | Resource scope |
|---|---|---|
| EC2DescribeForPrometheusSdAndCostMetrics | `ec2:DescribeInstances`: Prometheus EC2 service discovery and the cost collector (`cluster-cost-collector`). `ec2:DescribeAvailabilityZones`: Prometheus EC2 service discovery, which reads the Region's Availability Zones once per discovery, when Prometheus starts, to label each target with its zone's ID. `ec2:DescribeVolumes` and `ec2:DescribeSpotPriceHistory`: the cost collector, for the EBS volumes of cluster instances and Spot prices | Region-scoped via condition |
| PricingReadForCostMetrics | `pricing:GetProducts`: the cost collector, for EC2, EBS and AWS PCS list prices | Global (pricing is a global service) |
| S3ReadPostInstallBucketOnly | `s3:GetObject`, `s3:GetObjectVersion`, `s3:ListBucket`: only if you host the HeadNode's `post-install.sh` in your own S3 bucket. `render-policy.sh` adds this statement only when you pass the bucket | Only that bucket |
| SSMReadTheGrafanaParametersOfThisCluster | `ssm:GetParameter`: the installer and the password refresh read the Grafana admin password; the installer and, at every boot, `grafana-cognito-refresh.service` read the optional Cognito config | Only `/parallelcluster/${ClusterName}/grafana/*` |
| SSMCreateTheGrafanaAdminPasswordOnce | `ssm:PutParameter`, `ssm:AddTagsToResource`: the first install creates the Grafana admin password, with a tag that names the cluster | Only `/parallelcluster/${ClusterName}/grafana/admin-password` |
| SSMNeverOverwriteTheGrafanaParameters | A Deny of `ssm:PutParameter` for requests that overwrite (the condition key `ssm:Overwrite` is `true`). Parameter Store refuses a `PutParameter` on an existing parameter unless the request overwrites, so the role can create the password and can never replace it | `/parallelcluster/${ClusterName}/grafana/*` |
| CloudWatchMetricsReadForStorageDashboard | `cloudwatch:ListMetrics`, `cloudwatch:GetMetricStatistics`: cloudwatch-exporter (FSx and EFS metrics for the Storage dashboard) and the Grafana CloudWatch datasource health check | Region-scoped via condition |
| CloudWatchLogsReadForClusterLogs | `logs:StartQuery`, `logs:GetLogGroupFields`, `logs:FilterLogEvents`, `logs:GetLogEvents`: the Cluster Logs dashboard, which runs Logs Insights queries through the Grafana CloudWatch datasource | Only the cluster's log group and its streams. ParallelCluster names the group `/aws/parallelcluster/${ClusterName}-` and 12 digits, the time of its creation; the resource has one `?` per digit |
| CloudWatchLogsQueryAndListForClusterLogs | `logs:DescribeLogGroups`, `logs:GetQueryResults`, `logs:StopQuery`: the log group list, Logs Insights results, and the datasource health check | Region-scoped via condition. `DescribeLogGroups` and `StopQuery` can't be scoped to a log group |
| OamListSinksForClusterLogs | `oam:ListSinks`: the Grafana CloudWatch datasource, before the Logs Insights queries of the Cluster Logs dashboard. It asks whether the account is a monitoring account of CloudWatch cross-account observability, which only a monitoring account's sink makes it. With the answer, it asks at the first load of the dashboard after Grafana starts, and not at later loads. Grafana has no setting that leaves the question out | Region-scoped via condition. `ListSinks` can't be scoped to a resource |

Up to v3.6.1 the policy had neither `ec2:DescribeAvailabilityZones` nor
`oam:ListSinks`. Nothing was missing from a dashboard, because both
components go on without the answer, but AWS refused each call and
CloudTrail recorded every refusal: Prometheus asked again at every refresh
of its EC2 discovery, about 4,300 times a day on v3.6 and 26,000 times on
v3.5, and Grafana at each load of Cluster Logs. Neither has a setting that
leaves its question out. A role that has the earlier policy goes on that
way until you make the new document its default version, as
[How to use it](#how-to-use-it) says.

The policy has no AWS KMS statement. The installer creates the admin
password as a SecureString under the account's default key for Parameter
Store (`alias/aws/ssm`), and [cognito/README.md](../cognito/README.md)
does the same for the Cognito config. The policy of that key lets every
principal of the account use it through Parameter Store, so a role that
may call `ssm:GetParameter` on a parameter needs no KMS permission to read
it. Up to v3.4.4 the policy allowed `kms:Decrypt` through Parameter Store
on every key of the account.

If you store the Cognito config under a customer managed key instead, the
role also needs `kms:Decrypt` on that key. Add a statement that allows it
on the key's ARN, with the condition that
`kms:EncryptionContext:PARAMETER_ARN` equals the ARN of the Cognito
parameter. That is the encryption context that Parameter Store sends, and
[How AWS Systems Manager Parameter Store uses AWS KMS](https://docs.aws.amazon.com/kms/latest/developerguide/services-parameter-store.html)
shows such a statement. This case was not validated.

## What the policy does NOT grant

- Writing CloudWatch metrics or logs (Grafana and cloudwatch-exporter only
  read)
- EC2 actions besides DescribeAvailabilityZones, DescribeInstances,
  DescribeVolumes and DescribeSpotPriceHistory
- Any action of CloudWatch cross-account observability (`oam:`) besides
  `oam:ListSinks`, which tells whether the account has a sink. The role
  can't read another account's metrics or logs, link an account or create
  a sink
- CloudFormation or FSx API calls (FSx metrics come from CloudWatch)
- Any IAM action, and any AWS KMS action
- S3 access, unless you pass a bucket to `render-policy.sh`; then only read
  access to that bucket, for the HeadNode's `post-install.sh`
- A new value for a Grafana parameter that exists, or the deletion of one.
  Whoever holds the role can read the admin password and the Cognito
  config, and can't replace them. To change the password, call
  `aws ssm put-parameter --overwrite` with your own credentials. The role
  can't create the Cognito parameter either: that one is yours to write
- Any other SSM parameter. The policy names only the two under
  `/parallelcluster/${ClusterName}/grafana/`. The HeadNode's role as a
  whole can read more: `AmazonSSMManagedInstanceCore`, which the README's
  quickstart puts on the HeadNode for SSM access, allows `ssm:GetParameter`
  and `ssm:GetParameters` on every parameter of the account. On the
  HeadNode, ParallelCluster's `Imds.Secured`, on by default, limits the
  role to root, ParallelCluster's administrative user and the cluster's
  default user, and to the three containers that the stack gives the
  role's credentials; see
  [docs/imds-secured-design.md](../docs/imds-secured-design.md)
- Log events and Logs Insights queries outside the cluster's log group.
  Up to v3.4.4 the resource was `/aws/parallelcluster/${ClusterName}*`,
  which also matched the log groups of every cluster whose name starts
  with this cluster's name (`logs:DescribeLogGroups` lists the region's
  log group names, not their events)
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

Against the policy of v3.4.4 and earlier, the new document takes three
things away from the role: a new value for a Grafana parameter and the
creation of the Cognito parameter, `kms:Decrypt`, and the log groups of
other clusters whose names start with this cluster's name.
[What the policy does NOT grant](#what-the-policy-does-not-grant) says what
to do in place of the first, and the paragraphs on AWS KMS above it what a
Cognito config under a customer managed key needs.

Then in your `pcluster.yaml`, put the ARN you just got on the HeadNode,
next to `AmazonSSMManagedInstanceCore`. They are the only two policies that
the HeadNode needs for monitoring. If it has the five AWS-managed policies
of the earlier quick start, remove them. The stack uses none of their other
rights, and whatever else used them with the HeadNode's role loses them:
[What the policy does NOT grant](#what-the-policy-does-not-grant) lists
what the HeadNode's policy leaves out. The HeadNode then has:

```yaml
HeadNode:
  Iam:
    AdditionalIamPolicies:
      - Policy: arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
      - Policy: arn:aws:iam::<account-id>:policy/pcluster-monitoring-<cluster-name>
```

Don't add it to your `SlurmQueues`. Compute nodes make no AWS calls for
monitoring, and the policy can read the Grafana admin password and the
Cognito settings, so on a compute node any job could do that. Don't give
queues `AmazonSSMManagedInstanceCore` either: it lets any job read the password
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

## AWS PCS login nodes

`monitoring-login-node-policy.json` is the policy for the role of the login
node's instance profile. It holds what the monitoring stack calls, what
AWS PCS requires of every node group's role, and what the SSM agent needs
for Session Manager, port forwarding and Run Command. For those, the role
needs no other policy. A login node that uses other Systems Manager
features needs more: see below.

| Sid | Actions and what calls them | Resource scope |
|---|---|---|
| PcsReadThisCluster | `pcs:GetCluster`: the installer, to find the slurmctld endpoint, and the cost collector, for the AWS PCS fees | Only the cluster, by its ID |
| PcsListNodeGroupsOfThisCluster | `pcs:ListComputeNodeGroups`: the cost collector, for the node group names | Only the cluster and its node groups, by the cluster's ID. AWS PCS checks this action against the cluster's node groups (`cluster/<cluster-id>/computenodegroup/*`), while its reference names the cluster: with the cluster alone, the call is denied. The statement names both |
| PcsRegisterLoginNodeOfThisCluster | `pcs:RegisterComputeNodeGroupInstance`: AWS PCS requires it of every node group's role, and the login node uses it when its node group launches it | Only the cluster, by its ID |
| EC2DescribeForPrometheusSdAndCostMetrics, PricingReadForCostMetrics, CloudWatchMetricsReadForStorageDashboard | The same statements as on the HeadNode: Prometheus EC2 service discovery also asks `ec2:DescribeAvailabilityZones` here, which the login node's policy allows from the release after v3.6.1 on | As on the HeadNode |
| S3ReadPostInstallBucketOnly | The same statement as on the HeadNode: only if you host `post-install.sh` in your own S3 bucket, where AWS PCS reads a node lifecycle script with the node's role. `render-policy.sh` adds this statement only when you pass the bucket | Only that bucket |
| SSMReadTheGrafanaParametersOfThisCluster, SSMCreateTheGrafanaAdminPasswordOnce, SSMNeverOverwriteTheGrafanaParameters | The same three statements as on the HeadNode: the role reads the cluster's two Grafana parameters, creates the admin password at the first install, and can never replace either | Only `/pcs/${ClusterId}/grafana/*`; the creation only `/pcs/${ClusterId}/grafana/admin-password` |
| SsmAgentSessionManagerAndRunCommand | The first statement of the [compute nodes' policy](#compute-nodes): what the SSM agent needs for Session Manager, port forwarding included, and for Run Command, without any parameter action | `*` |

The policy has no CloudWatch Logs statement: the Cluster Logs dashboard
reads ParallelCluster's log group. So it has no `oam:ListSinks` either,
which Grafana asks only before a Logs query. It has no AWS KMS statement
either, for
the same reason as the HeadNode's. With a customer managed key on the
Cognito config, add the statement that
[What the policy grants](#what-the-policy-grants) describes.

**Keep `AmazonSSMManagedInstanceCore` off the login node's role.** Every
account on a login node can use the node's role: the instance metadata
service answers every local process there, and AWS PCS has no setting like
ParallelCluster's `Imds.Secured`. The managed policy allows
`ssm:GetParameter` and `ssm:GetParameters` on every parameter of the
account, so with it every account on the login node could read them all.
The rendered policy brings the agent's permissions for Session Manager,
port forwarding and Run Command without that. With the rendered policy
alone, those three work on the login node, and an account on the login
node can still read the cluster's Grafana admin password and Cognito
config, and so sign in to Grafana as admin. It can't replace or delete
them, and it can't read any other parameter.

**Other Systems Manager features on the login node,** such as State
Manager, Patch Manager and Inventory, need actions of the managed policy
that the rendered policy doesn't have. Next to the eleven actions of
`SsmAgentSessionManagerAndRunCommand` and to the two parameter reads,
`AmazonSSMManagedInstanceCore` (version 2) allows twelve more, all on `*`:
`ssm:DescribeAssociation`, `ssm:ListAssociations`,
`ssm:ListInstanceAssociations`, `ssm:UpdateAssociationStatus`,
`ssm:UpdateInstanceAssociationStatus`, `ssm:GetDocument`,
`ssm:DescribeDocument`, `ssm:GetManifest`, `ssm:PutConfigurePackageResult`,
`ssm:PutInventory`, `ssm:PutComplianceItems` and
`ssm:GetDeployablePatchSnapshotForInstance`. Its
[reference page](https://docs.aws.amazon.com/aws-managed-policy/latest/reference/AmazonSSMManagedInstanceCore.html)
has the policy in full. A login node that uses such a feature gets those
actions in a policy of your own, without `ssm:GetParameter` and
`ssm:GetParameters`. It doesn't get the managed policy next to the
rendered one, as a queue does (see [Compute nodes](#compute-nodes)). On a
queue, the compute nodes' policy denies the Grafana parameters of every
cluster, and that Deny holds against the managed policy's reads too. The
login node's policy has no such Deny, because the login node reads its own
cluster's Grafana parameters: with the managed policy, every account on
the login node could read every parameter of the account, the Grafana
parameters of other clusters included. This project has not validated
those features with such a policy.

Render the policy with the cluster's **ID** (`pcs_...`), not its name: the
ID is what the cluster's ARN and the names of its Grafana parameters hold,
and `render-policy.sh` refuses a name. `aws pcs list-clusters` prints
both. The cluster must therefore exist before its policy does. Then create
the policy and attach it to the login node's role, at the top of a
checkout of this repository:

```bash
./iam/render-policy.sh --platform pcs <cluster-id> <region> > login-policy.json
aws iam create-policy --policy-name pcs-monitoring-<cluster-name> \
    --policy-document file://login-policy.json
aws iam attach-role-policy --role-name <login-node-role> \
    --policy-arn arn:aws:iam::<account-id>:policy/pcs-monitoring-<cluster-name>
```

After the Region, `render-policy.sh` takes the same optional arguments as
for ParallelCluster: `[account-id] [s3-bucket]`.

A login node's role with the permissions that the README listed up to
v3.4.4 keeps working: they hold everything that the stack calls. To move
such a role to the rendered policy, attach the rendered policy first, then
remove the policy that holds the old list, and detach
`AmazonSSMManagedInstanceCore`. The `v3.4.5` section of
[CHANGELOG.md](../CHANGELOG.md) gives the commands, and says what a login
node that uses other Systems Manager features needs first.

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
- **Never on the head or login node's role.** That role reads its own
  Grafana parameters and creates the admin password, and the Deny would
  stop the installer and the password refresh.
- **A queue whose nodes need no SSM access** needs neither policy.

For clusters that already run with `AmazonSSMManagedInstanceCore` on their
queues or compute node groups, the release notes that introduced this
policy, in [CHANGELOG.md](../CHANGELOG.md), give the steps, a check with the
IAM policy simulator, and what to do about the secrets.

## Validation

The HeadNode's and the login node's policies were checked on 2026-12-19,
as `render-policy.sh` prints them for a cluster in `us-east-1`, with IAM
Access Analyzer (`aws accessanalyzer validate-policy`: no finding) and the
IAM policy simulator (`aws iam simulate-custom-policy`):
- **The Grafana parameters, in both policies:** `allowed` for
  `ssm:GetParameter` on the admin password and on the Cognito parameter,
  and for `ssm:PutParameter` and `ssm:AddTagsToResource` on the admin
  password, also with `ssm:Overwrite` set to `false`. `explicitDeny` for
  `ssm:PutParameter` on both parameters with `ssm:Overwrite` set to `true`.
  `implicitDeny` for `ssm:PutParameter` and `ssm:AddTagsToResource` on the
  Cognito parameter, for `ssm:DeleteParameter` on both, for
  `ssm:GetParametersByPath` on their path, for `ssm:GetParameter` on the
  admin password of another cluster and on another parameter, and for
  `kms:Decrypt` through Parameter Store.
- **The reads, in both policies:** the three EC2 actions and the two
  CloudWatch actions are `allowed` in the cluster's region and
  `implicitDeny` in another, and `pricing:GetProducts` is `allowed`. With
  a bucket, `s3:GetObject` and `s3:ListBucket` are `allowed` on that
  bucket and `implicitDeny` on another.
- **Cluster Logs, in the HeadNode's policy:** the four actions on log
  events are `allowed` on a log group named `<cluster-name>-` and 12
  digits, on the same with `:*`, and on one of its log streams. They are
  `implicitDeny` on log groups named `<cluster-name>-2-` and
  `<cluster-name>2-` and 12 digits, as clusters have them whose names
  start with this cluster's name. The three actions that can't name a log
  group are `allowed` in the cluster's region.
- **AWS PCS, in the login node's policy:** `pcs:GetCluster`,
  `pcs:ListComputeNodeGroups` and `pcs:RegisterComputeNodeGroupInstance`
  are `allowed` on the cluster and `implicitDeny` on another cluster.
  `pcs:ListComputeNodeGroups` is also `allowed` on the cluster's node
  groups and `implicitDeny` on another cluster's: on a login node whose
  role had this policy alone, the call was denied until the policy named
  the node groups. The SSM agent's actions are `allowed`. In the
  HeadNode's policy, the AWS PCS actions and the agent's actions are
  `implicitDeny`.

The release notes of `v3.4.5`, in [CHANGELOG.md](../CHANGELOG.md), describe
the checks of both policies on live clusters. The checks above ran before
the policies had `ec2:DescribeAvailabilityZones` and `oam:ListSinks`: the
release that added them says in its notes how they were checked.

For v3.0, which changed the EC2 statement, two checks of the actions that
the cost collector calls passed on 2026-11-26:
- **IAM policy simulator** (`aws iam simulate-custom-policy`):
  `ec2:DescribeInstances`, `ec2:DescribeVolumes`,
  `ec2:DescribeSpotPriceHistory` and `pricing:GetProducts` are allowed for
  the rendered policy in the cluster's region, and the three EC2 actions
  are denied in another region.
- **A live ParallelCluster 3.16.3 cluster whose HeadNode has only this
  policy** and `AmazonSSMManagedInstanceCore`: three cost collector runs
  reported every stage OK, with no AccessDenied error, and a run after the
  price cache was removed fetched the list prices again and reported every
  stage OK.

With v3.6, after its release, on ParallelCluster 3.16.4: a cluster whose
head node had only this policy and `AmazonSSMManagedInstanceCore`, with
CloudWatch logs off and so without `CloudWatchAgentServerPolicy`, made
every call that the stack made there without a refusal, but
`ec2:DescribeAvailabilityZones`, which the policy then lacked: 63 minutes
of CloudTrail's history of its head node. That cluster had no Cluster Logs
dashboard, and so made no `oam:ListSinks` call, and no file system, so
cloudwatch-exporter made no `cloudwatch:GetMetricStatistics` call.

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
