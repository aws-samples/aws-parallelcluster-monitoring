""".github/ci/check-identifiers.py, which CI runs on every tracked text file.

The tests give the check lines and files of their own: each shape is found
in a line, a listed value passes and an unlisted one fails with its file
and line, times, versions and slices of code are no addresses, the list
file's own lines are not read as findings, and a file that isn't text is
skipped. CI's docs job runs the check on the repository with its list.
"""
import contextlib
import importlib.util
import io
import os
import shutil
import tempfile
import unittest

from . import test_queries as q

SCRIPT = os.path.join(q.REPO, ".github", "ci", "check-identifiers.py")


def load_script():
    spec = importlib.util.spec_from_file_location("check_identifiers", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ci = load_script()


class FindTest(unittest.TestCase):

    def found(self, line):
        return [(shape, value) for shape, value, _ in ci.find(line)]

    def test_each_shape(self):
        for line, want in (
                ("node 10.0.0.10:9100.", [("ipv4", "10.0.0.10")]),
                ("[2001:db8::10]:443", [("ipv6", "2001:db8::10")]),
                ("2001:db8:0:1:1234:5678:9abc:def0", [("ipv6", "2001:db8:0:1:1234:5678:9abc:def0")]),
                ("from 2001:db8::/48 only", [("ipv6", "2001:db8::")]),
                ("ip-10-0-0-10.ec2.internal", [("host-name", "ip-10-0-0-10")]),
                ("ec2-192-0-2-1.compute-1.amazonaws.com", [("host-name", "ec2-192-0-2-1")]),
                ("i-0123456789abcdef0, vol-0a00000000000b001 and i-00000001",
                 [("aws-id", "i-0123456789abcdef0"), ("aws-id", "vol-0a00000000000b001"), ("aws-id", "i-00000001")]),
                ("cluster/pcs_abc123def4", [("pcs-id", "pcs_abc123def4")]),
                ("arn:aws:iam::123456789012:role/x", [("12-digits", "123456789012")]),
                # The last group of a UUID is no 12-digit number of its own.
                ("12345678-1234-1234-1234-123456789012", [("uuid", "12345678-1234-1234-1234-123456789012")]),
                ("ether 02:00:00:00:00:01", [("mac", "02:00:00:00:00:01")]),
                ("us-east-1_abcDEF123", [("cognito-pool", "us-east-1_abcDEF123")])):
            with self.subTest(line=line):
                self.assertEqual(self.found(line), want)

    def test_times_versions_and_slices_are_no_identifiers(self):
        for line in ("at 12:34:56, 2026-12-29T12:34:56Z, 00:00:00.123", "Slurm 25.11.8, v3.6, version 1.2.3",
                     "v1.2.3.4 and 1.2.3.4.5", "parts[1::2], parts[0::2], ::1, [::]:443, :::9100",
                     "::ffff:a.b.c.d", "std::fs", "0.123456789012 and 1234567890123", "i-0123 and i-gone"):
            with self.subTest(line=line):
                self.assertEqual(self.found(line), [])

    def test_the_compared_form(self):
        # An address in its short form, a host name as its address.
        for line, compared in (("2001:DB8:0::10", "2001:db8::10"), ("ip-10-0-0-10", "10.0.0.10"),
                               ("12345678-1234-1234-1234-123456789ABC", "12345678-1234-1234-1234-123456789abc")):
            with self.subTest(line=line):
                self.assertEqual([c for _, _, c in ci.find(line)], [compared])


class MainTest(unittest.TestCase):
    """main() in a directory of its own, whose tracked files the test
    names."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.dir)
        os.makedirs(os.path.join(".github", "ci"))
        self.files = []
        self.addCleanup(setattr, ci, "tracked_files", ci.tracked_files)
        ci.tracked_files = lambda: list(self.files)

    def write(self, path, data, tracked=True):
        with open(path, "wb" if isinstance(data, bytes) else "w") as f:
            f.write(data)
        if tracked:
            self.files.append(path)

    def check(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = ci.main(list(argv))
        lines = out.getvalue().splitlines()
        return rc, [line for line in lines if line.startswith("ERROR")], lines

    def test_a_listed_value_passes_and_an_unlisted_one_fails_with_its_line(self):
        self.write(ci.LIST, "# made up\n10.0.0.10\n2001:db8::10  # the first IPv6 node\n")
        self.write("notes.md", "one\nnode 10.0.0.10 and 10.0.0.11\nip-10-0-0-10 and 2001:DB8:0::10\n")
        rc, errors, _ = self.check()
        self.assertEqual((rc, errors),
                         (1, ["ERROR notes.md:2: ipv4 10.0.0.11 is not in .github/ci/identifiers-allowed.txt"]))
        self.write(ci.LIST, "10.0.0.10\n10.0.0.11\n2001:db8::10\n", tracked=False)
        self.assertEqual(self.check()[:2], (0, []))

    def test_the_lists_own_lines_are_not_findings(self):
        self.write(ci.LIST, "# 10.0.0.12 is in a comment, 10.0.0.11 is listed\n10.0.0.11\n")
        self.write("notes.md", "10.0.0.11\n")
        rc, errors, lines = self.check()
        self.assertEqual((rc, errors), (0, []))
        self.assertIn("checked 1 text files (0 others skipped): 1 identifiers, 1 distinct; "
                      "not in .github/ci/identifiers-allowed.txt: 0", lines)

    def test_a_file_that_is_not_text_is_skipped(self):
        self.write(ci.LIST, "10.0.0.10\n")
        self.write("image.png", b"\x89PNG\r\n\x1a\n\x00\xff 10.0.0.12")
        self.write("nul.txt", b"10.0.0.12\x00")
        self.write("notes.md", "10.0.0.10\n")
        rc, errors, lines = self.check()
        self.assertEqual((rc, errors), (0, []))
        self.assertIn("checked 1 text files (2 others skipped): 1 identifiers, 1 distinct; "
                      "not in .github/ci/identifiers-allowed.txt: 0", lines)

    def test_list_prints_every_value_with_its_first_place(self):
        self.write(ci.LIST, "10.0.0.10\n")
        self.write("notes.md", "10.0.0.10\nhost ip-10-0-0-11\n10.0.0.11\n")
        rc, errors, lines = self.check("--list")
        self.assertEqual(rc, 1)
        self.assertEqual(lines[:2], ["host-name ip-10-0-0-11 notes.md:2 (not in the list)",
                                     "ipv4 10.0.0.10 notes.md:1"])
        self.assertEqual(lines[2], "ipv4 10.0.0.11 notes.md:3 (not in the list)")
        self.assertEqual(errors, ["ERROR notes.md:2: host-name ip-10-0-0-11 is not in .github/ci/identifiers-allowed.txt",
                                  "ERROR notes.md:3: ipv4 10.0.0.11 is not in .github/ci/identifiers-allowed.txt"])

    def test_usage_and_a_missing_list(self):
        self.write("notes.md", "10.0.0.10\n")
        self.assertEqual(self.check()[0], 2)
        self.write(ci.LIST, "10.0.0.10\n")
        self.assertEqual(self.check("--all")[0], 2)
        self.files = []
        self.assertEqual(self.check()[0], 2)


if __name__ == "__main__":
    unittest.main()
