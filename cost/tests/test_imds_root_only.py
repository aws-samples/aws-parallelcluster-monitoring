"""The firewall rule of post-install.sh --imds-root-only
(custom-metrics/imds-root-only.sh), and the unit that keeps it
(systemd/aws-parallelcluster-monitoring-imds.service).

On an AWS PCS login node every cluster user has an account, and every
account can ask the instance metadata service (IMDS) for the credentials of
the node's role. With the option, a rule in the OUTPUT chain rejects the TCP
connections of every user but root to IMDS, at its IPv4 and at its IPv6
address. A rule that is missing, or that lets another user through, leaves
the role open while the operator believes that it is closed.

These tests run the script with bash, with stubs of iptables, ip6tables and
curl as the only commands on PATH: the script must not need anything else,
and a node without ip6tables is a PATH without that stub. The stubs keep the
rules of the OUTPUT chain in a file, so a test reads the chain that a run
leaves.
"""
import os
import re
import shutil
import unittest

from . import test_queries as q
from .shell_sandbox import Sandbox

SCRIPT = os.path.join(q.REPO, "custom-metrics", "imds-root-only.sh")
UNIT = os.path.join(q.REPO, "systemd", "aws-parallelcluster-monitoring-imds.service")
BASH = shutil.which("bash")
IPV4 = "169.254.169.254"
IPV6 = "fd00:ec2::254"
# The rule, as the script gives it to iptables and ip6tables after the chain.
RULE = "-p tcp -d %s -m owner ! --uid-owner 0 -j REJECT"
OTHER_RULE = "-p tcp --dport 22 -j ACCEPT"
NAME = "monitoring-imds-root-only: "

# iptables and ip6tables: the same stub under both names. It keeps the rules
# of the OUTPUT chain in $STUB/<name>.rules, one per line and the first rule
# first, and records its arguments in $STUB/<name>.log. It uses no command
# but the shell's own.
#   [-w] -C OUTPUT <rule>   0 when the chain has the rule, else 1 with
#                           iptables' message
#   [-w] -I OUTPUT <rule>   puts the rule first. With $STUB/<name>.broken it
#                           fails, as on a kernel that can't take the rule.
#   [-w] -D OUTPUT <rule>   deletes the first copy of the rule; 1 when the
#                           chain has none
#   anything else           exit 2
IPTABLES = r'''#!/bin/bash
name="${0##*/}"
echo "${name} $*" >> "${STUB}/${name}.log"
[[ "${1:-}" == -w ]] && shift
op="${1:-}" chain="${2:-}"
shift 2
rule="$*"
[[ "${chain}" == OUTPUT ]] || exit 2
rules=()
if [[ -f "${STUB}/${name}.rules" ]]; then
    while IFS= read -r line; do rules+=("${line}"); done < "${STUB}/${name}.rules"
fi
case "${op}" in
    -C)
        for r in "${rules[@]}"; do [[ "${r}" == "${rule}" ]] && exit 0; done
        echo "${name}: Bad rule (does a matching rule exist in that chain?)." >&2
        exit 1 ;;
    -I)
        if [[ -e "${STUB}/${name}.broken" ]]; then
            echo "${name}: can't initialize ${name} table 'filter': Address family not supported by protocol (stub)" >&2
            exit 3
        fi
        { echo "${rule}"; for r in "${rules[@]}"; do echo "${r}"; done; } > "${STUB}/${name}.rules" ;;
    -D)
        found=0
        for r in "${rules[@]}"; do [[ "${r}" == "${rule}" ]] && found=1; done
        [[ "${found}" == 1 ]] || { echo "${name}: Bad rule (does a matching rule exist in that chain?)." >&2; exit 1; }
        found=0
        {
            for r in "${rules[@]}"; do
                if [[ "${found}" == 0 && "${r}" == "${rule}" ]]; then found=1; else echo "${r}"; fi
            done
        } > "${STUB}/${name}.rules" ;;
    *) exit 2 ;;
esac
exit 0
'''
# curl: the one request to IMDS at its IPv6 address. Records its arguments in
# $STUB/curl.log. It answers, exit 0, when $STUB/ipv6-answers exists, and
# else fails as curl does without a route, exit 7.
CURL = r'''#!/bin/bash
echo "curl $*" >> "${STUB}/curl.log"
[[ -e "${STUB}/ipv6-answers" ]] || exit 7
exit 0
'''
# --noproxy *: behind a proxy the installer has http_proxy in its
# environment, and the proxy's answer would count as the service's.
PROBE = ("curl -s -g --noproxy * -o /dev/null --connect-timeout 2 --max-time 5 "
         "http://[fd00:ec2::254]/latest/meta-data/")


def added(address):
    return NAME + "only root can reach the instance metadata service at %s: rule added, first in the OUTPUT chain\n" \
        % address


def in_place(address):
    return NAME + "only root can reach the instance metadata service at %s: the rule is in place\n" % address


def removed(address):
    return NAME + "every user can reach the instance metadata service at %s again: rule removed\n" % address


def nothing_to_remove(address):
    return NAME + "no rule for %s to remove\n" % address


class ImdsRootOnlyTest(unittest.TestCase):

    def setUp(self):
        self.box = Sandbox(self)
        self.commands("iptables", "ip6tables", "curl")

    def commands(self, *names):
        """The commands that the node has: nothing else is on PATH."""
        for name in ("iptables", "ip6tables", "curl"):
            path = os.path.join(self.box.bin, name)
            if os.path.exists(path):
                os.remove(path)
        for name in names:
            self.box.stub(name, CURL if name == "curl" else IPTABLES)

    def state(self, name, text=""):
        return self.box.write(os.path.join(self.box.state, name), text)

    def chain(self, name, rules=None):
        """The rules of the OUTPUT chain of iptables or ip6tables. With
        rules, set them first."""
        path = os.path.join(self.box.state, name + ".rules")
        if rules is not None:
            self.state(name + ".rules", "".join(rule + "\n" for rule in rules))
        return q.read(path).split("\n")[:-1] if os.path.exists(path) else []

    def run_script(self, *args):
        for name in ("iptables.log", "ip6tables.log", "curl.log"):
            if os.path.exists(os.path.join(self.box.state, name)):
                os.remove(os.path.join(self.box.state, name))
        return self.box.run([BASH, SCRIPT] + list(args), env={"PATH": self.box.bin})

    def calls(self, name):
        """The operations that a stub was asked for, without "<name> -w"."""
        calls = self.box.calls(name)
        for call in calls:
            self.assertTrue(call.startswith(name + " -w "), call)
        return [call[len(name) + 4:] for call in calls]

    def test_it_adds_the_two_rules(self):
        result = self.run_script()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(result.stdout, added(IPV4) + added(IPV6))
        self.assertEqual(self.chain("iptables"), [RULE % IPV4])
        self.assertEqual(self.chain("ip6tables"), [RULE % IPV6])
        # It asks whether the rule is there, then inserts it, and waits for
        # the lock of another iptables process (-w).
        self.assertEqual(self.calls("iptables"), ["-C OUTPUT " + RULE % IPV4, "-I OUTPUT " + RULE % IPV4])
        self.assertEqual(self.calls("ip6tables"), ["-C OUTPUT " + RULE % IPV6, "-I OUTPUT " + RULE % IPV6])
        self.assertEqual(self.box.calls("curl"), [])

    def test_the_rule(self):
        # Every user but root (uid 0), TCP, to the address of IMDS, rejected:
        # the rule of the EC2 User Guide, with root as the user that keeps
        # its access.
        self.assertEqual(RULE % IPV4, "-p tcp -d 169.254.169.254 -m owner ! --uid-owner 0 -j REJECT")
        self.assertEqual(RULE % IPV6, "-p tcp -d fd00:ec2::254 -m owner ! --uid-owner 0 -j REJECT")

    def test_the_rule_goes_first(self):
        # A rule before it that accepts the traffic would let it through.
        self.chain("iptables", ["-d 169.254.169.254 -j ACCEPT", OTHER_RULE])
        self.chain("ip6tables", [OTHER_RULE])
        self.assertEqual(self.run_script().returncode, 0)
        self.assertEqual(self.chain("iptables"), [RULE % IPV4, "-d 169.254.169.254 -j ACCEPT", OTHER_RULE])
        self.assertEqual(self.chain("ip6tables"), [RULE % IPV6, OTHER_RULE])

    def test_a_second_run_adds_none(self):
        self.run_script()
        result = self.run_script()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(result.stdout, in_place(IPV4) + in_place(IPV6))
        self.assertEqual(self.chain("iptables"), [RULE % IPV4])
        self.assertEqual(self.chain("ip6tables"), [RULE % IPV6])
        self.assertEqual(self.calls("iptables"), ["-C OUTPUT " + RULE % IPV4])
        self.assertEqual(self.calls("ip6tables"), ["-C OUTPUT " + RULE % IPV6])

    def test_remove_deletes_both_rules(self):
        self.chain("iptables", [OTHER_RULE])
        self.run_script()
        result = self.run_script("remove")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(result.stdout, removed(IPV4) + removed(IPV6))
        # The other rules of the chain stay.
        self.assertEqual(self.chain("iptables"), [OTHER_RULE])
        self.assertEqual(self.chain("ip6tables"), [])
        self.assertEqual(self.calls("iptables"),
                         ["-C OUTPUT " + RULE % IPV4, "-D OUTPUT " + RULE % IPV4, "-C OUTPUT " + RULE % IPV4])
        self.assertEqual(self.box.calls("curl"), [])

    def test_remove_deletes_every_copy(self):
        self.chain("iptables", [RULE % IPV4, OTHER_RULE, RULE % IPV4])
        result = self.run_script("remove")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(self.chain("iptables"), [OTHER_RULE])

    def test_remove_without_a_rule(self):
        result = self.run_script("remove")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(result.stdout, nothing_to_remove(IPV4) + nothing_to_remove(IPV6))
        self.assertEqual(self.calls("iptables"), ["-C OUTPUT " + RULE % IPV4])
        self.assertEqual(self.calls("ip6tables"), ["-C OUTPUT " + RULE % IPV6])

    def test_remove_then_add(self):
        self.run_script()
        self.run_script("remove")
        result = self.run_script()
        self.assertEqual(result.stdout, added(IPV4) + added(IPV6))
        self.assertEqual(self.chain("iptables"), [RULE % IPV4])

    # The line says when its check counts: the unit runs the script at boot
    # before the network is up, where no address answers.
    NO_IPV6_RULE = (NAME + "no rule for fd00:ec2::254 (no ip6tables, or it could not add the rule): the instance "
                    "metadata service doesn't answer at that address now. That check means something only when the "
                    "installer runs it: at boot, before the network is up, nothing can answer\n")
    IPV6_OPEN = (NAME + "ERROR: the rule for fd00:ec2::254 can't be put in place (no ip6tables, or it could not add "
                 "the rule), and the instance metadata service answers at that address: other users can reach it "
                 "there. Install ip6tables, or turn the IPv6 endpoint of the instance metadata service off for "
                 "this instance\n")

    def test_no_ip6tables_and_no_answer_at_the_ipv6_address(self):
        self.commands("iptables", "curl")
        result = self.run_script()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(result.stdout, added(IPV4) + self.NO_IPV6_RULE)
        self.assertEqual(self.chain("iptables"), [RULE % IPV4])
        # It asks once.
        self.assertEqual(self.box.calls("curl"), [PROBE])

    def test_no_ip6tables_and_an_answer_at_the_ipv6_address_is_an_error(self):
        self.commands("iptables", "curl")
        self.state("ipv6-answers")
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, self.IPV6_OPEN)
        self.assertEqual(result.stdout, added(IPV4))
        self.assertEqual(self.box.calls("curl"), [PROBE])
        # The IPv4 rule stays: it closes what it can.
        self.assertEqual(self.chain("iptables"), [RULE % IPV4])

    def test_an_ip6tables_that_cannot_add_the_rule(self):
        # A kernel without IPv6: the command is there, and fails.
        self.state("ip6tables.broken")
        result = self.run_script()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, added(IPV4) + self.NO_IPV6_RULE)
        self.assertIn("ip6tables: can't initialize ip6tables table 'filter'", result.stderr)
        self.assertEqual(self.box.calls("curl"), [PROBE])
        self.state("ipv6-answers")
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stderr.endswith(self.IPV6_OPEN), result.stderr)

    def test_no_curl_is_no_answer(self):
        self.commands("iptables")
        result = self.run_script()
        self.assertEqual((result.returncode, result.stdout), (0, added(IPV4) + self.NO_IPV6_RULE))

    def test_no_iptables_is_an_error(self):
        self.commands("ip6tables", "curl")
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, NAME + "ERROR: iptables is not installed: the rule for 169.254.169.254 can't "
                                               "be put in place, and every user can reach the instance metadata "
                                               "service\n")
        self.assertEqual(result.stdout, "")
        # Nothing is done for IPv6 either: the option failed as a whole.
        self.assertEqual(self.box.calls("ip6tables"), [])

    def test_an_iptables_that_cannot_add_the_rule_is_an_error(self):
        self.state("iptables.broken")
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stderr.endswith(
            NAME + "ERROR: iptables could not add the rule for 169.254.169.254: every user can reach the instance "
                   "metadata service\n"), result.stderr)
        self.assertEqual(self.chain("iptables"), [])
        self.assertEqual(self.box.calls("ip6tables"), [])

    def test_remove_without_ip6tables(self):
        self.commands("iptables", "curl")
        self.run_script()
        result = self.run_script("remove")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, removed(IPV4), ""))
        self.assertEqual(self.chain("iptables"), [])
        self.assertEqual(self.box.calls("curl"), [])

    def test_remove_without_iptables_and_ip6tables(self):
        self.commands("curl")
        result = self.run_script("remove")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_another_argument_is_refused(self):
        for args in (("add",), ("--remove",), ("remove", "now"), ("",)):
            with self.subTest(args=args):
                result = self.run_script(*args)
                if args == ("",):
                    # An empty argument is no argument.
                    self.assertEqual(result.returncode, 0)
                    continue
                self.assertEqual((result.returncode, result.stdout), (2, ""))
                self.assertEqual(result.stderr, "usage: imds-root-only.sh [remove]\n")
                self.assertEqual(self.box.calls("iptables"), [])
                self.assertEqual(self.box.calls("ip6tables"), [])

    def test_the_script_is_executable(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK))

    def test_the_header_says_when_the_question_to_the_ipv6_address_counts(self):
        # The unit starts the script before the network (UnitFileTest), so
        # at boot the question gets no answer whatever the instance's
        # settings are: it guards the install, and the header says so.
        self.assertIn("\nBefore=network-pre.target shutdown.target\n", q.read(UNIT))
        comment = " ".join(line.lstrip("# ") for line in q.read(SCRIPT).split("\n") if line.startswith("#"))
        self.assertIn("That question means something only when the installer runs the script.", comment)
        self.assertIn("At boot the unit runs it before the network is up, when nothing can answer", comment)


class UnitFileTest(unittest.TestCase):
    """The unit puts the rule back at every boot, before the network is up,
    and deletes it when it is stopped."""

    def setUp(self):
        self.lines = [line for line in q.read(UNIT).split("\n") if line and not line.startswith("#")]

    def values(self, key):
        return [line.split("=", 1)[1] for line in self.lines if line.startswith(key + "=")]

    def test_the_sections(self):
        self.assertEqual([line for line in self.lines if line.startswith("[")], ["[Unit]", "[Service]", "[Install]"])

    def test_it_runs_the_installed_script(self):
        self.assertEqual(self.values("Type"), ["oneshot"])
        # Without RemainAfterExit the unit would be inactive once the script
        # ends, and stopping it would not delete the rule.
        self.assertEqual(self.values("RemainAfterExit"), ["yes"])
        self.assertEqual(self.values("ExecStart"), ["/usr/local/bin/monitoring-imds-root-only.sh"])
        self.assertEqual(self.values("ExecStop"), ["/usr/local/bin/monitoring-imds-root-only.sh remove"])
        self.assertEqual(self.values("WantedBy"), ["multi-user.target"])

    def test_before_the_network(self):
        self.assertEqual(self.values("Wants"), ["network-pre.target"])
        self.assertIn("network-pre.target", " ".join(self.values("Before")).split())

    def test_no_default_dependencies(self):
        # With the default dependencies the unit starts after sysinit.target.
        # On Ubuntu 22.04 and 24.04 cloud-init's network stage starts before
        # that target and after the network: together with
        # Before=network-pre.target that is an ordering cycle, which systemd
        # breaks by dropping a job, cloud-init's among them. So the unit has
        # the dependencies of a firewall unit: none by default, after the
        # local file systems, and stopped at shutdown.
        self.assertEqual(self.values("DefaultDependencies"), ["no"])
        self.assertEqual(self.values("After"), ["local-fs.target"])
        self.assertEqual(sorted(" ".join(self.values("Before")).split()), ["network-pre.target", "shutdown.target"])
        self.assertEqual(self.values("Conflicts"), ["shutdown.target"])
        self.assertEqual(self.values("Requires"), [])

    def test_no_other_setting(self):
        keys = sorted(set(line.split("=", 1)[0] for line in self.lines if "=" in line))
        self.assertEqual(keys, ["After", "Before", "Conflicts", "DefaultDependencies", "Description", "ExecStart",
                                "ExecStop", "RemainAfterExit", "Type", "WantedBy", "Wants"])
        self.assertTrue(re.match(r"^[^\n]{10,120}$", self.values("Description")[0]))


if __name__ == "__main__":
    unittest.main()
