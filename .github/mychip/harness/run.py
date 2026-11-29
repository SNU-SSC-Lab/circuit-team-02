"""Check one team's chip against the contract and write results/<team>.json.

    python -m harness.run circuit-team-02 [--dir teams/circuit-team-02] [--tier pr|full]

Steps for a digital chip: find its RTL (contract/teams.toml, or the team's own mychip.toml),
compare the top's port list with contract/interface.toml (static, before any simulation), lint
with Verilator, then simulate harness/conformance.py with Icarus Verilog through cocotb. Then the
board conditions every chip shares (harness/pdk.py): synthesis onto the one 4th-run cell library,
the same pin-level tests on that netlist, and timing at the board's clock and I/O assumptions.
An analog chip gets the contract checks that need no simulator (harness/analog.py).
A team's own verification of its chip (its netlists, DRC/LVS, sign-off) is the team's, not here.
Statuses: pass, fail, missing (nothing to check yet). The process exits 0; report.py decides
which failures block (the chip cannot be connected) and which are only reported.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INTERFACE = tomllib.loads((ROOT / "contract" / "interface.toml").read_text(encoding="utf-8"))
TEAMS = tomllib.loads((ROOT / "contract" / "teams.toml").read_text(encoding="utf-8"))["teams"]

# Verilator warnings the guide forbids (p. 9 RTL quality); the rest are reported, not failed.
LINT_FAIL = {"LATCH", "MULTIDRIVEN", "BLKSEQ", "COMBDLY", "UNDRIVEN", "PINMISSING", "IMPLICIT"}
PORT = re.compile(r"\b(input|output|inout)\b\s*(?:wire|reg|logic)?\s*(?:signed\s*)?(\[\s*(\d+)\s*:\s*(\d+)\s*\])?\s*([A-Za-z_]\w*)")


def team_config(name, team_dir):
    """contract/teams.toml, overridden key by key by the team's own mychip.toml."""
    config = dict(TEAMS[name])
    own = team_dir / "mychip.toml"
    if own.exists():
        config.update(tomllib.loads(own.read_text(encoding="utf-8")).get("chip", {}))
        config["source"] = "mychip.toml"
    else:
        config["source"] = "contract/teams.toml"
    return config


def sources(team_dir, patterns):
    files = sorted({p for pattern in patterns for p in team_dir.glob(pattern) if p.is_file()})
    return [p for p in files if not re.search(r"(^|[/_])(tb|test|testbench)[_/.]", p.relative_to(team_dir).as_posix(), re.I)]


def top_ports(files, top):
    """The ANSI port list of module `top`, as {name: (dir, width)}; None when the module is not found."""
    for path in files:
        text = re.sub(r"//[^\n]*|/\*.*?\*/", "", path.read_text(encoding="utf-8", errors="replace"), flags=re.S)
        match = re.search(rf"\bmodule\s+{re.escape(top)}\b\s*(#\s*\(.*?\)\s*)?\((.*?)\)\s*;", text, re.S)
        if match:
            ports, last = {}, None
            for item in match.group(2).split(","):
                found = PORT.search(item)
                if found:
                    direction, _, msb, lsb, name = found.groups()
                    width = abs(int(msb) - int(lsb)) + 1 if msb is not None else 1
                    last = (direction, width)
                    ports[name] = last
                elif last and (name := item.strip()):          # "input wire a, b" continues the last type
                    ports[re.sub(r"\W", "", name)] = last
            return ports, path
    return None, None


def check_ports(ports):
    want = {p["name"]: (p["dir"], p["width"]) for p in INTERFACE["wrapper"]["ports"]}
    problems = [f"missing {n}" for n in want if n not in ports]
    problems += [f"extra port {n}" for n in ports if n not in want]
    problems += [f"{n}: {ports[n][0]} [{ports[n][1]}], contract {want[n][0]} [{want[n][1]}]"
                 for n in want if n in ports and ports[n] != want[n]]
    return problems


def lint(files, top):
    if not shutil.which("verilator"):
        return {"status": "missing", "detail": "verilator not installed"}
    run = subprocess.run(["verilator", "--lint-only", "-Wall", "-Wno-fatal", "--top-module", top, *map(str, files)],
                         capture_output=True, text=True)
    lines = [l for l in run.stderr.splitlines() if l.startswith("%")]
    codes = [m.group(1) for l in lines if (m := re.match(r"%(?:Warning|Error)-(\w+)", l))]
    errors = [l for l in lines if l.startswith("%Error")]
    bad = [l for l in lines if any(l.startswith(f"%Warning-{c}") for c in LINT_FAIL)]
    status = "fail" if errors or bad or run.returncode not in (0, 1) else "pass"
    return {"status": status, "forbidden": (errors + bad)[:10], "warnings": sorted(set(codes) - LINT_FAIL),
            "count": len(lines)}


def simulate(files, top, core, tier, work):
    from cocotb_tools.runner import get_runner
    runner = get_runner("icarus")
    build = work / "build"
    runner.build(sources=files, hdl_toplevel=top, build_dir=build, always=True, timescale=("1ns", "1ps"))
    result_json = work / "conformance.json"
    xml = work / "results.xml"
    env = {"CI_CORE": core, "CI_TIER": tier, "CI_RESULT": str(result_json),
           "PYTHONPATH": os.pathsep.join([str(ROOT), str(ROOT / "harness")])}
    runner.test(hdl_toplevel=top, test_module="conformance", test_dir=ROOT / "harness", build_dir=build,
                extra_env=env, results_xml=str(xml))
    tests = {}
    for case in ET.parse(xml).getroot().iter("testcase"):
        failed = case.find("failure") is not None or case.find("error") is not None
        tests[case.get("name")] = "fail" if failed else "pass"
    details = json.loads(result_json.read_text(encoding="utf-8")) if result_json.exists() else {}
    status = "fail" if not tests or "fail" in tests.values() else "pass"
    return {"status": status, "tests": tests, "details": details}


def check_team(name, team_dir, tier, work):
    """What the chips promise each other and the board: the integration check of one team."""
    from harness.flow import check_layout                       # same top level in every team repository
    config = team_config(name, team_dir)
    result = {"team": name, "chip": config["chip"], "kind": config["kind"], "top": config["top"],
              "config_source": config["source"], "commit": head(team_dir), "checks": {}}
    checks = result["checks"]
    # Extra top-level names come from the contract only: a mychip.toml cannot widen them.
    checks["layout"] = check_layout(team_dir, TEAMS[name].get("layout_extra", []))
    check_design(config, team_dir, tier, work, checks)
    if checks.get("ports", {}).get("status") == "pass":         # the same tester needs the same pins
        check_board(config, team_dir, tier, work, checks)
    return result


def check_board(config, team_dir, tier, work, checks):
    """The shared board conditions: one cell library, the board clock and I/O timing (harness/pdk.py)."""
    from harness.pdk import check_pdk, locate
    board = check_pdk(sources(team_dir, config["rtl"]), config, tier, work)
    if not board:                                               # no PDK on this machine (local runs)
        board = {"synthesis": {"status": "missing", "detail": locate()[1]}}
    checks.update(board)


def check_design(config, team_dir, tier, work, checks):
    """RTL through pin-level simulation; stops at the first blocking failure."""
    if config["kind"] != "digital":
        from harness.analog import check_analog
        checks.update(check_analog(config, team_dir))
        return
    files = sources(team_dir, config.get("rtl", []))
    if not files:
        checks["rtl"] = {"status": "missing", "detail": f"no RTL matching {config.get('rtl')}"}
        return
    checks["rtl"] = {"status": "pass", "files": [p.relative_to(team_dir).as_posix() for p in files]}
    ports, where = top_ports(files, config["top"])
    if ports is None:
        checks["ports"] = {"status": "fail", "detail": f"module {config['top']} not found (ANSI port list expected)"}
        return
    problems = check_ports(ports)
    checks["ports"] = {"status": "fail" if problems else "pass", "file": where.relative_to(team_dir).as_posix(),
                       "problems": problems}
    checks["lint"] = lint(files, config["top"])
    if problems:
        checks["simulation"] = {"status": "missing", "detail": "skipped: ports do not match the contract"}
        return
    try:
        checks["simulation"] = simulate(files, config["top"], config["chip"], tier, work)
    except Exception as exc:                                    # a compile error is the team's failure
        checks["simulation"] = {"status": "fail", "detail": f"{type(exc).__name__}: {exc}"[:500]}


def head(team_dir):
    run = subprocess.run(["git", "-C", str(team_dir), "rev-parse", "HEAD"], capture_output=True, text=True)
    return run.stdout.strip() or None


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("team")
    parser.add_argument("--dir")
    parser.add_argument("--tier", default="pr", choices=("pr", "full"))
    parser.add_argument("--out", default="results")
    args = parser.parse_args(argv)
    team_dir = Path(args.dir or ROOT / "teams" / args.team).resolve()
    out = Path(args.out).resolve()
    work = out / "work" / args.team
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    result = check_team(args.team, team_dir, args.tier, work)
    (out / f"{args.team}.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v.get("status") for k, v in result["checks"].items()}))


if __name__ == "__main__":
    sys.exit(main())
