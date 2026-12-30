"""The identifiers that test-clusters/screenshots.js replaces in a page
before each shot.

The script runs in Chrome against a live cluster, and CI only checks that it
parses. These tests read its table of kinds, the ["<kind>", "<pattern>"]
pairs of rewritePage, out of the script's text, undo the JavaScript string
escapes, and join the patterns as the script does: one group per kind, in
the table's order. They run them on made-up samples of each kind, and on
text that must stay as it is: times, ::1 and versions.
"""
import json
import os
import re
import unittest

from . import test_queries as q

SCRIPT = os.path.join(q.REPO, "test-clusters", "screenshots.js")
# A JavaScript string in double quotes.
LITERAL = r'"(?:[^"\\\n]|\\.)*"'
# An entry of the table: the kind, and its pattern as one string or as
# strings joined with +.
ENTRY = re.compile(r'^\s*\[("[a-z0-9-]+"),\s*(%s(?:\s*\+\s*%s)*)\],$' % (LITERAL, LITERAL), re.M)


def kinds():
    """The table of kinds of rewritePage: [(kind, pattern)], in its order."""
    table = re.search(r"\n\s*const kinds = \[\n(.*?)\n\s*\];\n", q.read(SCRIPT), re.S).group(1)
    # Without its comments, every line is an entry or the rest of one.
    lines = [line for line in table.split("\n") if not line.strip().startswith("//")]
    entries = ENTRY.findall("\n".join(lines))
    starts = [line for line in lines if line.strip().startswith("[")]
    assert len(entries) == len(starts), (entries, starts)
    # JSON's escapes in a string are those of JavaScript that the table uses.
    return [(json.loads(kind), "".join(json.loads(s) for s in re.findall(LITERAL, pattern)))
            for kind, pattern in entries]


KINDS = kinds()
PATTERN = re.compile("|".join("(%s)" % pattern for _, pattern in KINDS))


def found(text):
    """[(kind, value)] for every match in text, as rewritePage sees them:
    the kind is that of the first group that matched."""
    out = []
    for m in PATTERN.finditer(text):
        index = [i for i, group in enumerate(m.groups()) if group is not None][0]
        out.append((KINDS[index][0], m.group(0)))
    return out


class KindsTest(unittest.TestCase):

    def test_the_table(self):
        self.assertEqual([kind for kind, _ in KINDS], [
            "instance-id", "file-system-id", "vpc-id", "subnet-id", "ip-host-name", "ipv4-address",
            "12-digit-number", "pcs-id", "ipv6-address"])
        for kind, pattern in KINDS:
            with self.subTest(kind=kind):
                # One group per kind: a pattern of its own may not add one.
                self.assertEqual(re.compile(pattern).groups, 0)

    def test_each_kind_finds_its_identifiers(self):
        for text, want in (
                ("i-0123456789abcdef0", [("instance-id", "i-0123456789abcdef0")]),
                ("ip-10-0-0-10", [("ip-host-name", "ip-10-0-0-10")]),
                ("10.0.0.10:9100", [("ipv4-address", "10.0.0.10")]),
                ("123456789012", [("12-digit-number", "123456789012")]),
                # AWS PCS: a cluster's ID and a node group's.
                ("cluster/pcs_abc123def4/computenodegroup/pcs_ng0login01",
                 [("pcs-id", "pcs_abc123def4"), ("pcs-id", "pcs_ng0login01")]),
                # IPv6: eight groups, and the forms with "::".
                ("2001:db8:0:1:1234:5678:9abc:def0", [("ipv6-address", "2001:db8:0:1:1234:5678:9abc:def0")]),
                ("node 2001:db8::10.", [("ipv6-address", "2001:db8::10")]),
                ("2001:DB8::A", [("ipv6-address", "2001:DB8::A")]),
                ("[2001:db8::11]:9100", [("ipv6-address", "2001:db8::11")]),
                ("http://[fd00:ec2::254]/latest/meta-data/", [("ipv6-address", "fd00:ec2::254")]),
                ("2001:db8::/48", [("ipv6-address", "2001:db8::")]),
                ("::ffff:0:0/96", [("ipv6-address", "::ffff:0:0")]),
                # Of an IPv4 address in IPv6, the IPv4 address.
                ("::ffff:10.0.0.10", [("ipv4-address", "10.0.0.10")])):
            with self.subTest(text=text):
                self.assertEqual(found(text), want)

    def test_text_that_stays(self):
        for text in ("12:34:56", "2026-12-29T12:34:56Z", "00:00:00.123", "::1", "[::1]:443", "[::]:443",
                     ":::9100", "1.2.3", "Slurm 25.11.8", "v3.6", "pcs_abc123", "pcs_abc123def45",
                     "PCS_ABC123", "pcs_node_management", "i-0123", "1234567890123"):
            with self.subTest(text=text):
                self.assertEqual(found(text), [])


if __name__ == "__main__":
    unittest.main()
