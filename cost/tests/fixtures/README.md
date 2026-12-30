# Test fixtures

The unit tests read the files of this directory in place of answers from
AWS and from Slurm. Some of them are captures: what a command printed on a
live cluster. A capture becomes a fixture without the identifiers of the
cluster, its nodes and its account:

- **Keep the fields that a test reads, and give every identifier a made-up
  value of the same form,** in those fields too, and the test the made-up
  value. Do the same in the fields that no test reads. In Slurm's JSON, the
  cluster's name (`meta.slurm.cluster`), job names (also after `-J` in
  `submit_line`), job IDs such as `sluid`, and a node's `topology`, which
  names its Availability Zone, came from the cluster too.
- **Take the made-up values that the repository already uses,** such as
  `10.0.0.10`, `ip-10-0-0-10`, `i-0123456789abcdef0`, `pcs_abc123def4`,
  `123456789012`, `2001:db8::10` and the cluster name `mycluster`.
  [`.github/ci/identifiers-allowed.txt`](../../../.github/ci/identifiers-allowed.txt)
  lists every address, ID and 12-digit number that the repository may
  hold. A new made-up value goes on that list in the same change.
- **Names that identify nothing can stay:** a queue such as `cpu`, a node
  such as `gpu-st-g4dnxl-1`, a user such as `ec2-user`, an instance type,
  a kernel or a Slurm version. The name that a run gave a cluster, a stack
  or a job doesn't stay.
- **Check it:** from the top of the repository,
  `python3 .github/ci/check-identifiers.py` fails on every address, ID and
  12-digit number of a tracked file that the list doesn't have (`git add`
  the new file first). It can't tell a made-up name from a real one, so
  read every string of a capture before you commit it.
