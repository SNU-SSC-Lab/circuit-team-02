"""Tests of the top-level layout check (harness/flow.py) on throwaway git repositories."""
import subprocess

from harness import flow


def repo(tmp_path, files):
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "x"], check=True)
    return tmp_path


def test_layout_reports_until_enforced_then_fails(tmp_path, monkeypatch):
    team = repo(tmp_path, {"README.md": "x\n", "src/a.v": "module a; endmodule\n", "mychip/README.md": "x\n",
                           "rtl/b.v": "module b; endmodule\n"})
    monkeypatch.setitem(flow.FLOW["layout"], "enforce", False)
    loose = flow.check_layout(team)
    assert loose["status"] == "pass" and loose["notes"] == ["not allowed at the top: rtl (move it under src/)"]
    monkeypatch.setitem(flow.FLOW["layout"], "enforce", True)
    assert flow.check_layout(team)["status"] == "fail"
    assert flow.check_layout(team, extra=["rtl"])["status"] == "pass"


def test_layout_requires_src_and_mychip(tmp_path, monkeypatch):
    monkeypatch.setitem(flow.FLOW["layout"], "enforce", True)
    team = repo(tmp_path, {"README.md": "x\n", "docs/a.md": "x\n"})
    problems = flow.check_layout(team)["problems"]
    assert "missing at the top: src" in problems and "missing at the top: mychip" in problems
