import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import junit_delta_check as cli

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    return subprocess.run(
        [sys.executable, ROOT / "junit_delta_check.py", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        timeout=20,
    )


def parse(tmp_path, xml):
    path = tmp_path / "report.xml"
    path.write_text(xml, encoding="utf-8")
    return cli.read_report(path)


def test_examples_match_by_name_across_wrappers_and_order():
    args = [ROOT / "examples/baseline.xml", ROOT / "examples/candidate.xml"]
    text = run(*args)
    assert text.returncode == 1
    assert "[missing] scanner :: Paths :: symlink (error -> absent)" in text.stdout
    result = run(*args, "--json")
    assert result.returncode == 1 and not result.stderr
    report = json.loads(result.stdout)
    assert report["ok"] is False
    assert report["baseline_tests"] == 4 and report["candidate_tests"] == 3
    assert report["counts"] == {"regression": 1, "persistent": 1, "missing": 1, "recovered": 1}
    assert [row["name"] for row in report["changes"]] == [
        "directory",
        "drive-letter",
        "symlink",
        "unicode",
    ]
    assert report["changes"][2]["after"] is None


@pytest.mark.parametrize(
    "before,after,change,ok",
    [
        ("passed", "passed", "unchanged", True),
        ("failure", "failure", "persistent", True),
        ("error", "passed", "recovered", True),
        ("failure", "skipped", "new_skip", False),
        ("passed", "skipped", "new_skip", False),
        ("skipped", "error", "regression", False),
        ("skipped", "passed", "resumed", True),
        ("skipped", "skipped", "unchanged", True),
        ("failure", "error", "changed_failure", False),
        ("passed", None, "missing", False),
        (None, "error", "regression", False),
        (None, "passed", "added", True),
        (None, "skipped", "new_skip", False),
    ],
)
def test_transitions(before, after, change, ok):
    def report(status):
        return {cli.TestID(("suite",), "", "check"): cli.Result(status)} if status else {}

    outcome = cli.compare(report(before), report(after))
    assert outcome["counts"] == {change: 1}
    assert outcome["ok"] is ok
    assert bool(outcome["changes"]) == (change != "unchanged")


def test_failure_signature_and_no_logs_in_output(tmp_path):
    def write(path, kind, message):
        path.write_text(
            '<testsuite><testcase name="sample">'
            f'<failure type="{kind}" message="{message}">private stack</failure>'
            "<system-out>private log</system-out></testcase></testsuite>"
        )

    old, new = tmp_path / "old file.xml", tmp_path / "new.xml"
    write(old, "Expected", "private 1")
    write(new, "Expected", "private 2")
    result = run(old, new, "--json")
    assert result.returncode == 1 and "private" not in result.stdout
    assert json.loads(result.stdout)["counts"] == {"changed_failure": 1}
    ignored = run(old, new, "--ignore-messages")
    assert ignored.returncode == 0 and "[persistent]" in ignored.stdout
    assert "private" not in ignored.stdout
    write(new, "Other", "private 2")
    assert run(old, new, "--ignore-messages").returncode == 1


def test_nested_namespaces_and_duplicate_names_in_distinct_suites(tmp_path):
    report = parse(
        tmp_path,
        '<testsuites xmlns="urn:sample"><testsuite name="top">'
        '<testsuite name="a"><testcase name="case" status="notrun" /></testsuite>'
        '<testsuite name="b"><testcase name="case"><skipped /></testcase></testsuite>'
        '<testsuite name="c"><testcase name="case" /></testsuite>'
        "</testsuite></testsuites>",
    )
    assert [key.suite for key in report] == [("top", "a"), ("top", "b"), ("top", "c")]
    assert [r.status for r in report.values()] == ["skipped", "skipped", "passed"]


@pytest.mark.parametrize(
    "xml,match",
    [
        ("<other/>", "root"),
        ("<testsuite/>", "no testcases"),
        ("<testsuite>", "no element found"),
        ("<testsuite><testcase/></testsuite>", "no name"),
        ('<testsuite><testcase name="a"/><testcase name="a"/></testsuite>', "duplicate"),
        ('<testsuite><testcase name="a"><error/><failure/></testcase></testsuite>', "multiple"),
        ('<testsuites><testcase name="a"/></testsuites>', "directly inside"),
        ("<testsuite><error/></testsuite>", "outside a testcase"),
        ('<!DOCTYPE testsuite [<!ENTITY x "x">]><testsuite/>', "DOCTYPE"),
        ('<?xml version="1.0" encoding="no-such-codec"?><testsuite/>', "encoding"),
    ],
)
def test_invalid_reports(tmp_path, xml, match):
    with pytest.raises(ValueError, match=match):
        parse(tmp_path, xml)


def test_invalid_input_is_not_a_test_failure(tmp_path):
    path = tmp_path / "broken.xml"
    for exists in (False, True):
        if exists:
            path.write_text("<testsuite>")
        result = run(ROOT / "examples/baseline.xml", path, "--json")
        assert result.returncode == 2 and result.stdout == ""
        assert "broken.xml" in result.stderr and "Traceback" not in result.stderr


def test_text_escapes_control_characters(tmp_path):
    report = parse(tmp_path, '<testsuite><testcase name="a&#10;b"><error/></testcase></testsuite>')
    assert r"a\nb" in cli.render(cli.compare(report, report))


def test_real_pytest_reports(tmp_path):
    def generate(label, code):
        folder = tmp_path / label
        folder.mkdir()
        (folder / "test_app.py").write_text(code)
        p = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--junitxml=run.xml"],
            cwd=folder,
            capture_output=True,
            text=True,
            timeout=30,
            env={**os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},
        )
        assert p.returncode == 1, p.stdout + p.stderr
        return folder / "run.xml"

    original = "def test_existing(): assert False\ndef test_better(): assert False\n"
    old = generate("base", original + "def test_gone(): assert False\n")
    new = generate(
        "head",
        "def test_existing(): assert False\n"
        "def test_better(): pass\n"
        "def test_new(): assert False\n",
    )
    response = run(old, new, "--json")
    assert response.returncode == 1
    assert json.loads(response.stdout)["counts"] == {
        "persistent": 1,
        "recovered": 1,
        "regression": 1,
        "missing": 1,
    }
