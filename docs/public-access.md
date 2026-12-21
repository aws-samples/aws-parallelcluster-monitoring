# Public access to Grafana (optional)

By default, Grafana is served over HTTPS with a **self-signed certificate**
on the HeadNode. Access is via SSM Session Manager port-forward:

```bash
aws ssm start-session --target <head-node-id> --region <region> \
    --document-name AWS-StartPortForwardingSession \
    --parameters 'portNumber=["443"],localPortNumber=["8443"]'
# Then browse: https://localhost:8443/grafana/
```

This is the recommended approach for most users — no public exposure,
no domain required, works from anywhere with AWS CLI + SSM plugin.

Prometheus (`/prometheus/`) and, when it is on, the Pushgateway
(`/pushgateway/`) are available only on this path, for example at
`https://localhost:8443/prometheus/`. nginx serves them to local clients
only, and the SSM agent connects from a loopback address of the node,
127.0.0.1 or ::1. Other clients get 403.
The Pushgateway is off by default, and `/pushgateway/` then answers 404
(see [The Pushgateway](../README.md#the-pushgateway) in the README).

## Self-signed certificate details

The installer generates a 4096-bit RSA cert valid for 10 years with
these Subject Alternative Names (SANs):

- `DNS.1 = localhost` — for SSM port-forward access
- `DNS.2 = <private-hostname>` — for direct VPC access (e.g. `ip-10-3-7-74`)
- `IP.1 = 127.0.0.1` — loopback
- `IP.2 = <private-ip>` — head node's VPC IP (e.g. `10.3.7.74`)

Your browser will still show a "not trusted" warning (self-signed), but
the connection IS encrypted. Click through the warning or add an exception.

The installer keeps the key and the certificate across its runs and across
upgrades, so your browser keeps the exception that you made. It makes new
ones only when the node's host name or address has changed, when the
certificate has less than 30 days left, or when a file is missing, damaged
or readable by other accounts. Both files belong to root. Up to v3.4.4,
every installer run made new ones.

---

## Option: ALB + ACM for trusted HTTPS (requires a domain)

If you want a trusted certificate (green lock, no browser warnings) and
access without SSM, you can put an Application Load Balancer in front of
the HeadNode with an ACM certificate.

The load balancer puts Grafana on the internet. So these steps put a gate
in front of it first (step 2): the load balancer admits only your address
ranges. A sign-in at the load balancer (step 5) is recommended on top. A
load balancer that is open to everyone, with Grafana's password as the
only protection, is not a setup that this page describes; see
[Security considerations](#security-considerations).

### Prerequisites

1. A **public hosted zone** in Route53 (e.g. `example.com`)
2. An **ACM certificate** in the same region as the cluster, covering
   your desired subdomain (e.g. `grafana.example.com`)
3. Your **address ranges**: the public CIDR blocks that your users come
   from, such as your corporate network's

### Steps

#### 1. Request an ACM certificate

```bash
aws acm request-certificate \
    --domain-name grafana.example.com \
    --validation-method DNS \
    --region us-east-2
```

Follow the DNS validation instructions (add the CNAME record to Route53).
Wait for status `ISSUED`.

#### 2. Put a gate in front of Grafana

Don't skip this step. It decides who can reach Grafana at all: a security
group for the load balancer that admits HTTPS from your address ranges
only.

```bash
# The VPC of the head node
VPC_ID=$(aws ec2 describe-instances --instance-ids <head-node-id> \
    --query 'Reservations[0].Instances[0].VpcId' --output text)

# The load balancer's security group. The command prints its ID.
aws ec2 create-security-group --group-name <alb-security-group-name> \
    --description "Grafana load balancer: HTTPS from our address ranges only" \
    --vpc-id $VPC_ID --query GroupId --output text

# HTTPS from one of your address ranges. Repeat it for each range.
aws ec2 authorize-security-group-ingress --group-id <alb-sg-id> \
    --protocol tcp --port 443 --cidr <your-address-range>
```

`<your-address-range>` is a CIDR block that your users come from, such as
`203.0.113.0/24`. Don't use `0.0.0.0/0`. The load balancer of step 3 has
IPv4 addresses only, so IPv4 ranges are all that its gate takes. A
dual-stack load balancer also needs your IPv6 ranges in its security
group, such as `2001:db8::/48`, and never `::/0`.

Then let the head node admit port 443 from the load balancer's security
group, and from no other address outside the VPC, over IPv4 or over IPv6.
nginx on the head node answers on port 443 of its IPv4 and IPv6 addresses,
so a rule of the head node's own security groups that admits an outside
range of either family on port 443 lets those clients reach Grafana around
the gate. `<head-node-sg-id>` is a security group of the head node:

```bash
aws ec2 authorize-security-group-ingress --group-id <head-node-sg-id> \
    --protocol tcp --port 443 --source-group <alb-sg-id>
```

#### 3. Create the ALB

```bash
# Create ALB (internet-facing, in public subnets), with the security group
# of step 2
ALB_ARN=$(aws elbv2 create-load-balancer \
    --name pcluster-grafana \
    --subnets <public-subnet-1> <public-subnet-2> \
    --security-groups <alb-sg-id> \
    --scheme internet-facing \
    --type application \
    --query 'LoadBalancers[0].LoadBalancerArn' --output text)
```

#### 4. Create target group pointing at HeadNode:443

```bash
TG_ARN=$(aws elbv2 create-target-group \
    --name pcluster-grafana-tg \
    --protocol HTTPS \
    --port 443 \
    --vpc-id $VPC_ID \
    --target-type instance \
    --health-check-path /grafana/api/health \
    --health-check-protocol HTTPS \
    --query 'TargetGroups[0].TargetGroupArn' --output text)

aws elbv2 register-targets --target-group-arn $TG_ARN \
    --targets Id=<head-node-id>
```

#### 5. Create HTTPS listener with ACM cert

```bash
aws elbv2 create-listener \
    --load-balancer-arn $ALB_ARN \
    --protocol HTTPS \
    --port 443 \
    --certificates CertificateArn=<acm-cert-arn> \
    --default-actions Type=forward,TargetGroupArn=$TG_ARN
```

**Recommended: a sign-in at the load balancer.** An Application Load
Balancer can authenticate users itself, with an Amazon Cognito user pool
or an OpenID Connect provider, before it forwards a request: an
`authenticate-cognito` or `authenticate-oidc` action in front of the
listener's forward action. A request without a session then goes to your
identity provider and never reaches Grafana. See
[Authenticate users using an Application Load Balancer](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/listener-authenticate-users.html)
in the Elastic Load Balancing guide. This sign-in decides who reaches
Grafana. Grafana's own sign-in, with the admin password or with Cognito
SSO (step 7), still decides who they are in Grafana.

#### 6. Create Route53 alias record

```bash
ALB_DNS=$(aws elbv2 describe-load-balancers --load-balancer-arns $ALB_ARN \
    --query 'LoadBalancers[0].DNSName' --output text)
ALB_ZONE=$(aws elbv2 describe-load-balancers --load-balancer-arns $ALB_ARN \
    --query 'LoadBalancers[0].CanonicalHostedZoneId' --output text)

aws route53 change-resource-record-sets --hosted-zone-id <your-zone-id> \
    --change-batch '{
      "Changes": [{
        "Action": "CREATE",
        "ResourceRecordSet": {
          "Name": "grafana.example.com",
          "Type": "A",
          "AliasTarget": {
            "HostedZoneId": "'$ALB_ZONE'",
            "DNSName": "'$ALB_DNS'",
            "EvaluateTargetHealth": true
          }
        }
      }]
    }'
```

#### 7. With Cognito SSO, set Grafana's root URL

Without Cognito SSO, skip this step: the local admin login works at any
URL.

Grafana builds its Cognito callback URL from its root URL, as
`<root URL>login/generic_oauth`, and Cognito accepts only callback URLs
registered on the app client. The root URL is
`https://localhost:8443/grafana/` by default, the SSM port forwarding URL.
For Cognito sign-in through the ALB, the root URL must be the URL that
users open: `https://`, then the public host name of steps 1 and 6, then
`/grafana/`. With the certificate and the alias record for
`grafana.example.com`, it is `https://grafana.example.com/grafana/`, with
no port, because the listener is on 443. Use that host name in every step
below (details in [cognito/README.md](../cognito/README.md)):

1. Create an app client for the public host name:
   ```bash
   ./cognito/setup-grafana-client.sh <pool-id> grafana.example.com <region>
   ```
   It prints the root URL to store, `GRAFANA_ROOT_URL=https://grafana.example.com/grafana/`.
2. Store its values in the Cognito parameter,
   `/parallelcluster/<cluster-name>/grafana/cognito` or
   `/pcs/<cluster-id>/grafana/cognito`, with
   `"root_url": "https://grafana.example.com/grafana/"`.
3. Re-run the installer on the head or login node:
   ```bash
   sudo bash /opt/aws-parallelcluster-monitoring/installer/install.sh
   ```

Cognito sign-in then works at `https://grafana.example.com/grafana/`
only. Users who open Grafana at another URL, such as the ALB's own
`*.elb.amazonaws.com` name, are sent back to the root URL after they sign
in at Cognito, and Grafana rejects that sign-in. Over SSM port
forwarding, use the local admin login.

#### 8. Check the gate

From a machine inside your address ranges, without signing in, with your
public host name for `<grafana-host>`:

```bash
curl -s -o /dev/null -w '%{http_code}\n' https://<grafana-host>/grafana/api/dashboards/home
curl -s -o /dev/null -w '%{http_code}\n' https://<grafana-host>/prometheus/
```

The first prints `401`: Grafana answers its API only after a sign-in. The
second prints `403`: nginx serves Prometheus to local clients only. With a
sign-in at the load balancer (step 5), both print `302`, the redirect to
your identity provider.

From an address outside your ranges, the load balancer's security group
drops the connection, and the same commands print `000` once curl gives up
(add `--max-time 10` to wait no longer). If they print an HTTP status
there, the gate is open: correct the security group of step 2 before you
use the setup.

If the head node has an IPv6 address, check its own security groups as
well, from a machine outside the VPC that reaches the internet over IPv6:

```bash
curl -sk -o /dev/null -w '%{http_code}\n' --max-time 10 'https://[<head-node-ipv6-address>]/'
```

It must print `000`. An HTTP status means that a security group of the
head node admits IPv6 clients on port 443, around the gate: remove that
rule.

#### 9. Browse

`https://grafana.example.com/grafana/` — trusted cert, no warnings.

### Security considerations

- **What the load balancer exposes.** Everyone whom the load balancer's
  security group admits reaches nginx on the head node: the landing page
  and Grafana, with its sign-in page and the endpoints that Grafana
  answers without a sign-in, such as `/grafana/api/health`. Grafana runs
  in a container that holds the credentials of the head node's role
  ([imds-secured-design.md](imds-secured-design.md)).
- **A password alone is not a gate.** With a load balancer that admits
  `0.0.0.0/0`, the admin password is all that stands between the internet
  and Grafana: everyone can reach the sign-in page and those endpoints,
  and a flaw in Grafana that needs no sign-in is within everyone's reach,
  in a process that holds the role's credentials. Step 2 is what prevents
  that, so keep the security group to your address ranges.
- **On top of the gate:** a sign-in at the load balancer (step 5), Cognito
  SSO in Grafana ([cognito/README.md](../cognito/README.md), with step 7
  above), and AWS WAF on the load balancer.
- **The head node** admits port 443 from the load balancer's security
  group (step 2), not from `0.0.0.0/0` and not from `::/0`: nginx answers
  there over IPv4 and over IPv6.
- **What clients of the load balancer get:** the landing page and
  `/grafana/` only. `/prometheus/` returns 403, because nginx serves it to
  local clients only. `/pushgateway/` returns 404 while the Pushgateway is
  off, which is the default, and 403 when it is on. Reach them through SSM
  port forwarding (top of this page).
- **Grafana's session cookie** has the `Secure` attribute, so a browser
  sends it over HTTPS only. The listener of step 5 is HTTPS; don't add an
  HTTP listener that forwards to Grafana.

### Cleanup

```bash
aws elbv2 delete-load-balancer --load-balancer-arn $ALB_ARN
aws elbv2 delete-target-group --target-group-arn $TG_ARN
aws route53 change-resource-record-sets ... # DELETE the alias record
```

Then take the head node's rule of step 2 away, and delete the load
balancer's security group once the load balancer is gone:

```bash
aws ec2 revoke-security-group-ingress --group-id <head-node-sg-id> \
    --protocol tcp --port 443 --source-group <alb-sg-id>
aws ec2 delete-security-group --group-id <alb-sg-id>
```

The ALB costs ~$0.02/hr + data transfer. Delete it when not needed.
