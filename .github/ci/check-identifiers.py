#!/usr/bin/env python3
"""Check that every identifier in the repository is made up or public.

Tests, fixtures and examples need addresses, IDs and account numbers. They
must be made up, or public constants such as 127.0.0.1, and never values of
a live resource. This check reads every tracked text file (git ls-files; a
file that isn't UTF-8 text, such as an image, is skipped), finds every value
of the shapes below, and fails on each value that
.github/ci/identifiers-allowed.txt doesn't list:

  ipv4          IPv4 addresses
  ipv6          IPv6 addresses: eight groups, or a form with "::"
  host-name     ip-a-b-c-d and ec2-a-b-c-d host names, checked as the
                address a.b.c.d
  aws-id        AWS resource IDs: i, vol, snap, sg, sgr, subnet, vpc, igw,
                nat, rtb, eni, eipalloc, ami, lt, fs, fsap, fsvol, acl, pcx,
                tgw or vpce, a hyphen, and 8 or 17 hexadecimal digits
  pcs-id        AWS PCS IDs: pcs_ and 10 characters of [a-z0-9]
  12-digits     12-digit numbers, as an AWS account ID is one, also the
                account of an ARN
  uuid          UUIDs
  mac           MAC addresses
  cognito-pool  Amazon Cognito user pool IDs: a Region, an underscore and
                9 letters and digits

A time such as 12:34:56 is not taken for an IPv6 address, nor a version
such as 1.2.3 for an IPv4 address, nor a slice of Python code such as
[1::2] for an IPv6 address. Addresses are compared in their short form, so
that 2001:DB8:0::A is the listed 2001:db8::a; UUIDs and MAC addresses in
lower case.

The list has one value per line, and # starts a comment. A change that adds
a made-up value to a test, a fixture or a document adds the value to the
list too, so that its reviewer sees it. With --list, the check prints every
value that it finds, listed or not, with its shape and its first place.

The check can't tell a made-up name from a real one, so it doesn't look at
names (of clusters, jobs, stacks, buckets or roles), and it doesn't look
into images. Those need a reviewer's eye.

Run from the repository root. Exits 0 when every value is on the list, 1
when one isn't, and 2 when the list or the files can't be read.
"""
import ipaddress
import re
import subprocess
import sys

LIST = ".github/ci/identifiers-allowed.txt"
HEX = "[0-9A-Fa-f]{1,4}"
OCTET = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
# In the order in which they are tried: a value inside a value of an
# earlier shape on the same line is not a value of its own (the last group
# of a UUID can be 12 digits).
SHAPES = [
    ("uuid", re.compile(r"(?<![\w-])[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}(?![\w-])")),
    ("mac", re.compile(r"(?<![\w:])[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}(?![\w:])")),
    ("host-name", re.compile(r"\b(?:ip|ec2)-\d{1,3}-\d{1,3}-\d{1,3}-\d{1,3}\b")),
    ("aws-id", re.compile(r"\b(?:i|vol|snap|sg|sgr|subnet|vpc|igw|nat|rtb|eni|eipalloc|ami|lt|fs|fsap|fsvol|acl"
                          r"|pcx|tgw|vpce)-(?:[0-9a-f]{17}|[0-9a-f]{8})\b")),
    ("pcs-id", re.compile(r"\bpcs_[a-z0-9]{10}\b")),
    ("cognito-pool", re.compile(r"\b[a-z]{2}(?:-[a-z]+)+-\d_[0-9A-Za-z]{9}\b")),
    # Eight groups; or "::" with a group on each side, after a prefix, or
    # before the groups. Not inside a longer run of groups or a word.
    ("ipv6", re.compile(r"(?<![\w:.])(?:(?:{h}:){{7}}{h}|(?:{h}:){{1,7}}(?::{h}){{1,7}}|(?:{h}:){{1,7}}:"
                        r"|::(?:{h}:){{0,6}}{h})(?![\w:])(?!\.\w)".format(h=HEX))),
    ("ipv4", re.compile(r"(?<!\w)(?<!\d\.)(?:{o}\.){{3}}{o}(?!\w)(?!\.\d)".format(o=OCTET))),
    ("12-digits", re.compile(r"(?<!\w)(?<!\d\.)\d{12}(?!\w)(?!\.\d)")),
]
PATTERNS = dict(SHAPES)
# An IPv6 form whose groups are single digits: a slice ([1::2]) or ::1.
SINGLE_DIGITS = re.compile(r"[0-9]?(?::[0-9]?)+")


def key(value):
    """The form in which a value is compared with the list."""
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        if PATTERNS["uuid"].fullmatch(value) or PATTERNS["mac"].fullmatch(value):
            return value.lower()
        return value


def find(line):
    """[(shape, value, compared form)] of a line, in the order of the line."""
    taken, found = [], []
    for shape, pattern in SHAPES:
        for m in pattern.finditer(line):
            if any(start <= m.start() and m.end() <= end for start, end in taken):
                continue
            value = m.group(0)
            if shape == "ipv6" and SINGLE_DIGITS.fullmatch(value):
                continue                               # [1::2], ::1
            taken.append((m.start(), m.end()))
            address = value.split("-", 1)[1].replace("-", ".") if shape == "host-name" else value
            found.append((m.start(), shape, value, key(address)))
    return [(shape, value, compared) for _, shape, value, compared in sorted(found)]


def load_list(path):
    """The compared forms of the values that the list file holds."""
    allowed = set()
    with open(path, encoding="utf-8") as f:
        for line in f:
            value = line.split("#", 1)[0].strip()
            if value:
                allowed.add(key(value))
    return allowed


def tracked_files():
    out = subprocess.run(["git", "ls-files", "-z"], check=True, stdout=subprocess.PIPE).stdout
    return [name for name in out.decode("utf-8").split("\0") if name]


def scan(paths):
    """(findings, skipped): findings are (path, line number, shape, value,
    compared form) of every text file of paths; skipped are the paths that
    aren't UTF-8 text files."""
    findings, skipped = [], []
    for path in paths:
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
        except (UnicodeDecodeError, IsADirectoryError, FileNotFoundError):
            skipped.append(path)
            continue
        if "\0" in text:
            skipped.append(path)
            continue
        for number, line in enumerate(text.split("\n"), 1):
            for shape, value, compared in find(line):
                findings.append((path, number, shape, value, compared))
    return findings, skipped


def main(argv):
    if argv not in ([], ["--list"]):
        print("usage: %s [--list]" % sys.argv[0], file=sys.stderr)
        return 2
    try:
        allowed = load_list(LIST)
        # The list's own lines are the allowed values, not findings.
        paths = [path for path in tracked_files() if path != LIST]
    except (OSError, subprocess.CalledProcessError) as e:
        print("ERROR %s" % e)
        return 2
    if not paths:
        print("ERROR git ls-files lists no file: run the check from the repository root")
        return 2
    findings, skipped = scan(paths)
    if argv == ["--list"]:
        first = {}
        for path, number, shape, value, compared in findings:
            first.setdefault((shape, compared), (value, path, number))
        for (shape, compared), (value, path, number) in sorted(first.items()):
            print("%s %s %s:%d%s" % (shape, value, path, number, "" if compared in allowed else " (not in the list)"))
    unlisted = [f for f in findings if f[4] not in allowed]
    print("checked %d text files (%d others skipped): %d identifiers, %d distinct; not in %s: %d"
          % (len(paths) - len(skipped), len(skipped), len(findings), len({(f[2], f[4]) for f in findings}), LIST,
             len(unlisted)))
    for path, number, shape, value, _ in unlisted:
        print("ERROR %s:%d: %s %s is not in %s" % (path, number, shape, value, LIST))
    return 1 if unlisted else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
