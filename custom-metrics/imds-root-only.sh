#!/bin/bash
#
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
# Let only root reach the EC2 instance metadata service (IMDS) on this node.
#
# Every account on a node can ask IMDS for the credentials of the node's
# instance role. On an AWS PCS login node every cluster user has an account.
# With post-install.sh --imds-root-only the installer puts this script on
# such a node as /usr/local/bin/monitoring-imds-root-only.sh, and
# aws-parallelcluster-monitoring-imds.service runs it at every boot, before
# the network is up, and with "remove" when the unit stops.
#
# Usage: monitoring-imds-root-only.sh [remove]
#   (no argument)  Add a firewall rule, unless it is there, that rejects
#                  the TCP connections of every user but root to IMDS: first
#                  in the OUTPUT chain, with iptables for 169.254.169.254
#                  and with ip6tables for fd00:ec2::254, the service's IPv6
#                  address. It is the rule of "Limit access to the Instance
#                  Metadata Service" in the Amazon EC2 User Guide, with root
#                  as the one user that keeps its access.
#   remove         Delete both rules.
#
# The monitoring stack keeps working: its timers and collectors run as root,
# and its containers read the credentials that a root timer writes, not IMDS.
# What stops is the use of the node's role by every other account, the
# default user included unless it uses sudo, and by any service of the image
# that runs as another user. A member of the docker group can still start a
# container as root.
#
# When the IPv6 rule can't be put in place, because the node has no ip6tables
# or its kernel has no IPv6, the script asks IMDS once at its IPv6 address.
# No answer: there is nothing to close, and it says so. An answer is an
# error: other users could reach the service at that address.
# That question means something only when the installer runs the script.
# At boot the unit runs it before the network is up, when nothing can
# answer. So on a node without a working ip6tables, an IPv6 endpoint of
# IMDS that is turned on after the install stays open to every user, and
# no boot reports it. To check such a node, run this script by hand, as
# root: it fails when the address answers.
#
# Exit status: 0; 1 when a rule could not be put in place or removed; 2 for
# another argument.
set -euo pipefail

IMDS_IPV4=169.254.169.254
IMDS_IPV6=fd00:ec2::254

say() { echo "monitoring-imds-root-only: $*"; }
fail() { echo "monitoring-imds-root-only: ERROR: $*" >&2; exit 1; }

# The rule, for <iptables|ip6tables> <address>: a TCP connection to the
# address from a user other than root (uid 0) is rejected. -w waits for the
# lock that another iptables process, such as Docker's, may hold.
in_place() { "$1" -w -C OUTPUT -p tcp -d "$2" -m owner '!' --uid-owner 0 -j REJECT 2>/dev/null; }
insert()   { "$1" -w -I OUTPUT -p tcp -d "$2" -m owner '!' --uid-owner 0 -j REJECT; }
delete()   { "$1" -w -D OUTPUT -p tcp -d "$2" -m owner '!' --uid-owner 0 -j REJECT; }

# add <iptables|ip6tables> <address>: the rule is first in OUTPUT, unless
# the chain has it already. Returns 1 when it can't be added.
add() {
    if in_place "$1" "$2"; then
        say "only root can reach the instance metadata service at $2: the rule is in place"
        return 0
    fi
    insert "$1" "$2" || return 1
    say "only root can reach the instance metadata service at $2: rule added, first in the OUTPUT chain"
}

# remove <iptables|ip6tables> <address>: every copy of the rule. Returns 1
# when one can't be deleted.
remove() {
    local copies=0
    while in_place "$1" "$2"; do
        delete "$1" "$2" || return 1
        copies=$((copies + 1))
        # A delete that succeeds and leaves the rule would never end.
        [[ "${copies}" -lt 100 ]] || return 1
    done
    if [[ "${copies}" == 0 ]]; then
        say "no rule for $2 to remove"
    else
        say "every user can reach the instance metadata service at $2 again: rule removed"
    fi
}

# IMDS answers at its IPv6 address: any HTTP answer to one request. Never
# through a proxy: on a cluster whose only way out is one, the installer
# runs this script with http_proxy in its environment, and the proxy's own
# answer would count as the service's.
ipv6_answers() {
    curl -s -g --noproxy '*' -o /dev/null --connect-timeout 2 --max-time 5 \
        "http://[${IMDS_IPV6}]/latest/meta-data/" 2>/dev/null
}

if [[ $# -gt 1 ]]; then
    echo "usage: ${0##*/} [remove]" >&2
    exit 2
fi
case "${1:-}" in
    "")
        command -v iptables >/dev/null 2>&1 \
            || fail "iptables is not installed: the rule for ${IMDS_IPV4} can't be put in place, and every user can reach the instance metadata service"
        add iptables "${IMDS_IPV4}" \
            || fail "iptables could not add the rule for ${IMDS_IPV4}: every user can reach the instance metadata service"
        if command -v ip6tables >/dev/null 2>&1 && add ip6tables "${IMDS_IPV6}"; then
            :
        elif ipv6_answers; then
            fail "the rule for ${IMDS_IPV6} can't be put in place (no ip6tables, or it could not add the rule), and the instance metadata service answers at that address: other users can reach it there. Install ip6tables, or turn the IPv6 endpoint of the instance metadata service off for this instance"
        else
            say "no rule for ${IMDS_IPV6} (no ip6tables, or it could not add the rule): the instance metadata service doesn't answer at that address now. That check means something only when the installer runs it: at boot, before the network is up, nothing can answer"
        fi
        ;;
    remove)
        if command -v iptables >/dev/null 2>&1; then
            remove iptables "${IMDS_IPV4}" || fail "iptables could not delete the rule for ${IMDS_IPV4}"
        fi
        if command -v ip6tables >/dev/null 2>&1; then
            remove ip6tables "${IMDS_IPV6}" || fail "ip6tables could not delete the rule for ${IMDS_IPV6}"
        fi
        ;;
    *)
        echo "usage: ${0##*/} [remove]" >&2
        exit 2
        ;;
esac
