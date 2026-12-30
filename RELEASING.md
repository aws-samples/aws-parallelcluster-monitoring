# Releasing

How a release of this project is built and published. The repository's
rules on GitHub protect `main` and the release tags, for every account;
the steps below follow them.

## While a release is built

- **Its name is `vNEXT`** until it is published. Its section of
  [CHANGELOG.md](CHANGELOG.md) is the first one, under the heading
  `## vNEXT — YYYY-MM-DD`.
- **Every install snippet names `vNEXT`,** in the script's address and as
  its argument: in [README.md](README.md), [docs/custom-ami.md](docs/custom-ami.md),
  [parallelcluster-setup/pcluster.yaml](parallelcluster-setup/pcluster.yaml)
  and the two build-image configurations of
  [parallelcluster-setup/](parallelcluster-setup/). `SnippetPinTest` of
  [cost/tests/test_release_docs.py](cost/tests/test_release_docs.py)
  requires the snippets to name the release of the CHANGELOG's first
  section. A branch that is rebased onto a newer `main` gives `vNEXT` back
  to the snippets, which name the newer release there.
- **Values in the repository are made up.** Tests, fixtures, examples and
  images hold no value read from a resource of an AWS account: no address,
  no ID, no account number, and no name of a test cluster or job. The CI
  job `Dashboards and Markdown links` runs
  `.github/ci/check-identifiers.py`, which fails on an address or an ID
  that `.github/ci/identifiers-allowed.txt` doesn't list. A new made-up
  value goes on that list in the same change. The check can't see names
  and images: look at each image before you commit it.

## The release notes

A release's section of CHANGELOG.md starts with a summary: what the release
fixes and adds, and which nodes to upgrade. Then, in this order:

- `### Security` or `### Fixed`, which starts with the upgrade command of
  the release. Each fix says what was wrong, which releases it affects, who
  is affected, what the fix is, and how to check it: a command that the
  cluster's default user runs, with what it prints.
- `### Changed`, `### Added`, `### Documentation` and `### Tests and CI`,
  as far as the release has them.
- `### Upgrade notes`: every change that users of an earlier release see.
- `### Validation`: what was validated live, on which platforms and
  versions, followed by what was not validated live.

Every command that the notes and the docs print runs live before the
release is published, as printed, by the cluster's default user on the
platform that it is written for. The Validation subsection says what ran,
and what didn't. The sections of published releases, and their release
notes on GitHub, are not edited: a later release says what it corrects.

A release also adds its section to
[docs/validation-matrix.md](docs/validation-matrix.md): one row per
operating system and node role that its validation ran, with the words of
its Validation subsection that record the run. Until that subsection is
written, the record of a row reads
`(to be quoted from this release's Validation)`. The cells of those rows in
the README's table of operating systems, under
[Supported platforms](README.md#supported-platforms), name the release.
`SupportTableTest` holds the table, the matrix and the notes to each other.
It fails on a release whose notes have a Validation subsection and that has
no section in the matrix, and on a record that is still to be quoted once
that subsection is there.

## Version numbers

A release has two numbers, such as `v3.6`, or three for a fix release,
such as `v3.6.1`. The tags of releases have the same names.

## Publishing

1. **The final commit** makes two replacements, and changes nothing else:
   - **The version in place of `vNEXT`,** wherever the word stands, in
     every file that `git grep -l vNEXT` lists but this one. Those files
     are CHANGELOG.md, with the heading of the release's section and its
     notes, the files with the install snippets, the docs that name the
     release, and
     [cost/tests/test_release_docs.py](cost/tests/test_release_docs.py),
     which quotes such a doc.
   - **The date in place of `YYYY-MM-DD`, in one line:** the heading of the
     release's section in CHANGELOG.md. No other file takes the date. The
     test file names that placeholder too, in a test of an earlier
     release's heading, which stays as it is.

   RELEASING.md keeps both placeholders, which it names as such: after the
   commit, `git grep -l vNEXT` lists this file and no other.
   `ReleasingDocsTest` of that test file fails on a RELEASING.md that lost
   them.
2. **Push it to a temporary branch with a draft pull request** against
   `main`: the checks of [.github/workflows/ci.yml](.github/workflows/ci.yml)
   run on pull requests and on `main` only. Wait until every check of that
   commit has passed. `main` requires these eight:
   - `shellcheck, yamllint, actionlint`
   - `Prometheus, Compose, nginx and cloudwatch-exporter configs`
   - `Dashboards and Markdown links`
   - `Cost collector unit tests (Python 3.7)`
   - `Cost collector unit tests (Python 3.14)`
   - `Installer in OS containers`
   - `Unit tests (Amazon Linux 2, bash 4.2 and gawk 4.0)`
   - `Head node stack smoke test`

   These run too, and `main` doesn't require them, so look at them as well:
   `Cost collector unit tests (Python 3.15)`, `Installer (full matrix)`
   when the pull request changes the installer, `Pinned versions against
   upstream` when it changes a file of `compose/`, `installer/common.sh`,
   a workflow or `.github/ci/check-pins.py`, and GitHub's code scanning.
3. **Fast-forward `main`** to that commit and push it. `main` takes only a
   commit whose required checks passed on GitHub, and it can't be
   force-pushed or deleted. If `main` moved meanwhile, rebase onto it and
   start again at step 2.
4. **Tag that commit once,** with an annotated tag named after the version,
   and push the tag. A tag whose name starts with `v` can't be moved or
   deleted.
5. **Publish the release** of that tag on GitHub, with the release's section
   of CHANGELOG.md as its notes. A published release is immutable: its tag
   and its files are locked.
6. **Check** that
   <https://github.com/aws-samples/aws-parallelcluster-monitoring/releases/latest>
   names the new release and that CI is green on `main`. Then delete the
   temporary branch: GitHub marks the pull request as merged.

`main` refuses a commit whose message has `[skip ci]` or a similar marker,
because no check runs for it. It also refuses a commit that renames or
removes a job of `ci.yml` until the repository's list of required checks
names the new job names: an administrator of the repository changes that
list first.
