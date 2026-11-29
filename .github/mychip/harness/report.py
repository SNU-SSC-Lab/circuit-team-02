"""One report for all chips: per-team checks, the board-level view, open decisions.

    python -m harness.report results/            # markdown to stdout (and $GITHUB_STEP_SUMMARY)
    python -m harness.report results/ --gate     # exit 1 if a blocking check failed (pin bumps, PRs)
    python -m harness.report results/ --tapeout  # exit 1 unless every chip passes and nothing is open

Blocking (❌): failures that mean the chip cannot be connected to the board or the other chips:
the RTL's ports, the pin-level protocol and golden results, synthesis onto the shared cell
library, an analog chip's pin and spec declaration.
Reported only (⚠️): the top-level layout, lint warnings, gate-level tests and board timing. They
show in the report and keep tape-out red, but never fail a PR or stop a pin.
`missing` (a team has not started that part) does not fail the gate; it keeps tape-out red.
"""
import argparse
import json
import os
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ICON = {"pass": "✅", "fail": "❌", "warn": "⚠️", "missing": "⬜", "open": "🟡", "decided": "✅"}
CHECK_ORDER = ("layout", "rtl", "ports", "lint", "simulation", "synthesis", "gate_level", "timing",
               "declaration", "pins")
REPORT_ONLY = {"layout", "lint", "gate_level", "timing"}
BOARD_CHECKS = ("synthesis", "gate_level", "timing")


def load(results_dir):
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(results_dir).glob("circuit-team-*.json"))]


def shown(name, check):
    """A check's status as reported: a failure of a report-only check is a warning."""
    status = check.get("status")
    return "warn" if status == "fail" and name in REPORT_ONLY else status


def status_of(result):
    states = [shown(name, c) for name, c in result["checks"].items()]
    for state in ("fail", "missing", "warn"):
        if state in states:
            return state
    return "pass" if states else "missing"


def team_table(results):
    columns = [c for c in CHECK_ORDER if any(c in r["checks"] for r in results)]
    lines = ["| 팀 | 칩 | top | 커밋 | " + " | ".join(columns) + " |",
             "| --- | --- | --- | --- | " + " | ".join("---" for _ in columns) + " |"]
    for r in results:
        cells = [ICON.get(shown(c, r["checks"][c]), "") if c in r["checks"] else "" for c in columns]
        commit = (r.get("commit") or "")[:7]
        lines.append(f"| {r['team']} | {r['chip']} | `{r['top']}` | `{commit}` | " + " | ".join(cells) + " |")
    return lines


def problems(results, state):
    """The details of every check whose reported status is `state` ("fail" or "warn")."""
    lines = []
    for r in results:
        for name, check in r["checks"].items():
            if shown(name, check) != state:
                continue
            lines.append(f"- **{r['team']} · {name}**")
            for item in (check.get("problems") or check.get("forbidden") or [])[:5]:
                lines.append(f"  - `{item}`")
            if check.get("detail"):
                lines.append(f"  - {check['detail']}")
            for test, result in (check.get("tests") or {}).items():
                if result == "fail":
                    for item in check.get("details", {}).get(test, {}).get("failures", [])[:3]:
                        lines.append(f"  - {test}: `{item}`")
    return lines


def board(results):
    """What the chips promise each other: timing seen on the pins and the direct-feed requirement."""
    lines = ["| 칩 (팀) | 작업당 최소 클록 | 최대 지연 (≤ 32) | 직접 연결 시 바이트 간 최소 간격 |", "| --- | --- | --- | --- |"]
    for r in results:
        sim = r["checks"].get("simulation", {})
        details = sim.get("details", {})
        b2b = details.get("golden_back_to_back", {})
        feed = details.get("direct_feed", {}).get("min_gap_cycles")
        if sim.get("status") in ("pass", "fail"):
            feed_text = "64 클록 넘게 (직접 연결 불가)" if feed is None else f"{feed} 클록"
            lines.append(f"| {r['chip']} ({r['team']}) | {b2b.get('min_job_cycles', '-')} | {b2b.get('max_latency', '-')} | {feed_text} |")
    by_chip = {}
    for r in results:
        if r["checks"].get("simulation", {}).get("status") == "pass":
            by_chip.setdefault(r["chip"], []).append(r["team"])
    notes = [f"- {chip}: {' · '.join(teams)}가 같은 golden과 모두 일치 (서로 바꿔 끼워도 기능이 같음)"
             for chip, teams in by_chip.items() if len(teams) > 1]
    return lines + ([""] + notes if notes else [])


def conditions(results):
    """The shared board conditions: size and timing margin of each chip on the 4th-run cells."""
    rows = [r for r in results if r["checks"].get("synthesis", {}).get("status") in ("pass", "fail")]
    if not rows:
        return ["이번 실행에는 PDK가 없었다 (contract/pdk.toml)."]
    lines = ["| 칩 (팀) | 합성 | 셀 | 플립플롭 | 면적 (mm²) | 게이트 수준 | 타이밍 | setup 여유 (ns) | hold 여유 (ns) | 가장 긴 경로 |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in rows:
        syn, gate, sta = (r["checks"].get(c, {}) for c in BOARD_CHECKS)
        area = f"{syn['area_um2'] / 1e6:.3f}" if syn.get("area_um2") is not None else "-"
        icon = {c: ICON.get(shown(c, r["checks"].get(c, {})), "-") for c in BOARD_CHECKS}
        lines.append(f"| {r['chip']} ({r['team']}) | {icon['synthesis']} | {syn.get('cells', '-')} | {syn.get('flops', '-')} | "
                     f"{area} | {icon['gate_level']} | {icon['timing']} | {sta.get('setup_slack_ns', '-')} | "
                     f"{sta.get('hold_slack_ns', '-')} | `{sta.get('critical_path') or '-'}` |")
    pdk = tomllib.loads((ROOT / "contract" / "pdk.toml").read_text(encoding="utf-8"))
    t = pdk["timing"]
    lines += ["", f"4차 표준셀({pdk['name']})로 합성한 netlist에 같은 시험기를 돌리고, 10 MHz에서 입력 지연 "
              f"{t['input_delay_ns']} ns · 출력 지연 {t['output_delay_ns']} ns · 부하 {t['output_load_pf']} pF로 타이밍을 본다. "
              f"PDK에 typical 라이브러리만 있어 지연을 ×{t['late_derate']}(setup) · ×{t['early_derate']}(hold)로 바꿔 본다. "
              "이 값들은 보드가 정해지기 전까지 이 저장소의 가정이다 (contract/pdk.toml)."]
    return lines


def decisions():
    system = tomllib.loads((ROOT / "contract" / "system.toml").read_text(encoding="utf-8"))
    items = system.get("decisions", [])
    lines = [f"- {ICON[d['status']]} **{d['id']}**: {d['question']}" + (f" → {d['decision']}" if d.get("decision") else "")
             for d in items]
    return lines, [d for d in items if d["status"] != "decided"]


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("results")
    parser.add_argument("--gate", action="store_true")
    parser.add_argument("--tapeout", action="store_true")
    args = parser.parse_args(argv)
    results = load(args.results)
    states = {r["team"]: status_of(r) for r in results}
    failed = [t for t, s in states.items() if s == "fail"]
    missing = [t for t, s in states.items() if s == "missing"]
    warned = [t for t, s in states.items() if s == "warn"]
    decision_lines, still_open = decisions()
    ready = not failed and not missing and not warned and not still_open
    pending = ", ".join(part for part in (f"미구현 {len(missing)}팀" if missing else "",
                                          f"보고 {len(warned)}팀" if warned else "",
                                          f"미결정 {len(still_open)}건" if still_open else "") if part)
    headline = "❌ 연결할 수 없는 칩 있음" if failed else "✅ 연결을 막는 문제 없음"
    if warned:
        headline += f" · ⚠️ 보고 {len(warned)}팀"
    text = [f"## MyChip 통합 검사 — {headline}", "",
            f"칩끼리 맞물리는가: {'✅' if ready else f'🟡 아직 ({pending})'}", "",
            "❌는 PR 체크를 실패시키고 고정 커밋을 멈춘다. ⚠️는 보고만 한다.", "",
            "### 칩별 검사", *team_table(results), ""]
    if failed:
        text += ["### 연결을 막는 실패 (❌)", *problems(results, "fail"), ""]
    if warned:
        text += ["### 보고 (⚠️, 막지 않음)", *problems(results, "warn"), ""]
    text += ["### 보드 연결 (합체)", *board(results), "",
             "### 보드 조건 (4차 표준셀 · 10 MHz)", *conditions(results), "",
             "### 사람이 정할 것 (contract/system.toml)", *decision_lines, ""]
    out = "\n".join(text)
    print(out)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(out + "\n")
    if args.gate and failed:
        return 1
    if args.tapeout and not ready:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
