"""Which failures block (❌: PR check red, pin stays) and which are only reported (⚠️)."""
import json

import pytest

from harness import report


def write(tmp_path, team, checks, chip="ternary8"):
    result = {"team": team, "chip": chip, "kind": "digital", "top": "top", "commit": "0" * 40, "checks": checks}
    (tmp_path / f"{team}.json").write_text(json.dumps(result), encoding="utf-8")


PASS = {"status": "pass"}


@pytest.mark.parametrize("check", sorted(report.REPORT_ONLY))
def test_report_only_failure_passes_the_gate(tmp_path, check):
    write(tmp_path, "circuit-team-05", {"ports": PASS, "simulation": PASS, check: {"status": "fail", "problems": ["x"]}})
    assert report.main([str(tmp_path), "--gate"]) == 0
    assert report.main([str(tmp_path), "--tapeout"]) == 1          # still keeps tape-out red


@pytest.mark.parametrize("check", ["ports", "simulation", "synthesis", "declaration", "pins"])
def test_connection_failure_blocks(tmp_path, check):
    write(tmp_path, "circuit-team-05", {"layout": PASS, check: {"status": "fail", "problems": ["x"]}})
    assert report.main([str(tmp_path), "--gate"]) == 1


def test_missing_does_not_block(tmp_path):
    write(tmp_path, "circuit-team-01", {"layout": PASS, "rtl": {"status": "missing"}}, chip="census8")
    assert report.main([str(tmp_path), "--gate"]) == 0


def test_report_shows_warning_and_its_problem(tmp_path, capsys):
    write(tmp_path, "circuit-team-05", {"ports": PASS, "synthesis": {"status": "pass", "cells": 386},
                                        "timing": {"status": "fail", "problems": ["setup slack -3.2 ns"]}})
    report.main([str(tmp_path)])
    out = capsys.readouterr().out
    assert "⚠️ 보고 1팀" in out and "`setup slack -3.2 ns`" in out and "❌ 연결할 수 없는" not in out
