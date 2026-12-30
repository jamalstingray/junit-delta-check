# junit-delta-check

Compare a branch's JUnit XML report with one from its base commit. If the
same test was already failing, see that separately from a new regression.
If the test disappeared or became skipped, keep it out of the recovery count.

Runs offline on Python 3.10 or later with only the standard library.

## Try it

From a checkout, run this example without installing anything.

```console
$ python junit_delta_check.py examples/baseline.xml examples/candidate.xml
[regression] scanner :: Paths :: directory (passed -> error)
[persistent] scanner :: Paths :: drive-letter (failure -> failure)
[missing] scanner :: Paths :: symlink (error -> absent)
[recovered] scanner :: Paths :: unicode (failure -> passed)
4 baseline, 3 candidate | 1 missing, 1 persistent, 1 recovered, 1 regression
```

The example exits with code 1. Both reports contain failures, but only
the candidate breaks the directory test and omits the symlink test.

## Compare two runs

In a virtual environment, install the [0.1.0 release](https://github.com/jamalstingray/junit-delta-check/releases/tag/v0.1.0)
or run `python -m pip install .` from a checkout.

```sh
python -m pip install https://github.com/jamalstingray/junit-delta-check/releases/download/v0.1.0/junit_delta_check-0.1.0-py3-none-any.whl
```

Run the same tests with the same options and dependencies on each revision.
For example, with pytest, run `python -m pytest --junitxml=baseline.xml` on
the base and `python -m pytest --junitxml=candidate.xml` on the branch.
Save both files in a common directory before comparing them.

```sh
junit-delta-check baseline.xml candidate.xml
junit-delta-check baseline.xml candidate.xml --json > delta.json
```

Keep the original test job's result alongside the comparison. A comparison
can pass while both runs still have failures. Check for collection errors,
interrupted runs and infrastructure failures before relying on the reports.

| Exit | Meaning |
| --- | --- |
| 0 | No new failures, changed failures, missing cases or new skips |
| 1 | At least one of those four changes |
| 2 | Usage error, unreadable file, invalid XML or ambiguous report. A diagnostic goes to stderr |

JSON output includes `ok`, `baseline_tests`, `candidate_tests`, `counts`
and `changes`. Only nonzero counts appear. Each change includes the suite
path as an array, class name, test name, change category and before/after
statuses. A missing side is `null`. Both output modes sort by test identity
and omit unchanged passes and unchanged skips from the detail list.

## How cases are matched

An identity consists of all enclosing `testsuite` names in order, then
`testcase` attributes `classname` and `name`. The outer `testsuites` wrapper
doesn't affect identity. Namespaces, ordering, durations and file paths are
ignored. A rename therefore produces a missing case and a new case.

| Category | Meaning |
| --- | --- |
| `regression` | A new, passing or skipped test now has a failure or error |
| `changed_failure` | Both runs failed and the outcome tag, type or message differs |
| `persistent` | Both runs failed with the same compared fields |
| `missing` | The candidate lacks a baseline case, whatever its earlier status |
| `new_skip` | A new or previously executed case is skipped |
| `recovered` | A failure or error is now a pass |
| `resumed` | A skipped test now passes |
| `added` | A new test passes |
| `unchanged` | The test passed both times or was skipped both times |

The comparison uses the `failure` or `error` element's `type` and `message`
attributes. If messages include volatile timestamps or paths, use
`--ignore-messages` to compare only the tag and type. Stack traces and
element text are ignored. Two failures with matching fields can still have
different causes. Reports omit raw messages and logs, but test names can
contain parameter values. Review them before sharing.

## Input limits

- Supply one XML file per side, rooted in `testsuite` or `testsuites`.
  The parser reads incrementally and tracks each named test. It rejects
  DTDs, empty reports, unnamed testcases and multiple outcomes per case.
- Duplicate identities in a file are ambiguous, including some retry and
  teardown reports. Compare matching shards separately or give each
  configuration a distinct suite name.
- The tool reads direct `failure`, `error` and `skipped` children. GoogleTest
  skip hints such as `status="notrun"` are also recognized. Other cases
  without these markers count as passes. Check the producer's format first.
  Suite totals and vendor-specific retry elements are not interpreted.

## Development

```sh
python -m pip install ".[dev]"
python -m pytest -q
ruff check .
ruff format --check .
```

The tests include two actual pytest runs in temporary folders. The example
reports are synthetic. OpenAI Codex wrote the initial implementation,
tests, examples and documentation. Distributed under the MIT license.
