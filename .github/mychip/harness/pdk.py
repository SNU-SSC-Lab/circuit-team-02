"""The board conditions every digital chip shares, checked on the team's RTL with the PDK
(contract/pdk.toml). Run only where CIRCUIT_PDK points at the kit; the integration CI fetches it.

1. synthesis   Yosys maps the RTL onto the one 4th-run cell library. Fails on anything that would
               not become real gates: unmapped cells, forbidden cells (latch, tri-state), logic
               loops, undriven or multiply driven nets. A chip that fails here cannot be built
               with the shared kit, so this check blocks (harness/report.py).
2. gate_level  The same pin-level tests as the RTL, run on that netlist. Each cell behaves as its
               Liberty `function` says. Catches X from registers without reset, simulation-only
               constructs, synthesis/simulation mismatches. Reported, not blocking.
3. timing      OpenSTA on the netlist at the board clock, with the board I/O assumptions and the
               slow-silicon derating of contract/pdk.toml. Reported, not blocking: the numbers are
               this repository's assumptions until the board is fixed.

A team's own netlists, DRC/LVS and sign-off are the team's verification, not part of this file.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PDK = tomllib.loads((ROOT / "contract" / "pdk.toml").read_text(encoding="utf-8"))
INTERFACE = tomllib.loads((ROOT / "contract" / "interface.toml").read_text(encoding="utf-8"))
YOSYS_PROBLEM = re.compile(r"logic loop|conflicting|multiple drivers|is used but has no driver", re.I)


def locate():
    """(liberty path, None) when the kit on this machine is the contract's, else (None, why)."""
    root = os.environ.get("CIRCUIT_PDK")
    if not root:
        return None, "no PDK on this runner (CIRCUIT_PDK unset)"
    lib = Path(root) / PDK["digital"]["liberty"]
    if not lib.is_file():
        return None, f"{PDK['digital']['liberty']} not found under CIRCUIT_PDK"
    digest = hashlib.sha256(lib.read_bytes()).hexdigest()
    if digest != PDK["digital"]["liberty_sha256"]:
        return None, f"liberty sha256 {digest[:12]}… is not the contract's {PDK['name']}"
    return lib, None


def yosys(script, work, name):
    path = work / f"{name}.ys"
    path.write_text("\n".join(script) + "\n", encoding="utf-8")
    run = subprocess.run(["yosys", "-q", "-l", str(work / f"{name}.log"), "-s", str(path)],
                         capture_output=True, text=True)
    return run.returncode, (run.stderr or run.stdout).strip()


def q(path):
    """A path for a Yosys script, which splits on blanks and keeps quote marks in file names."""
    if any(ch.isspace() for ch in str(path)):
        raise ValueError(f"file names must not contain blanks: {path}")
    return str(path)


def synthesize(files, top, lib, work):
    """RTL -> netlist of kit cells. Returns (check, netlist path or None)."""
    digital = PDK["digital"]
    netlist, stat, check = work / "netlist.v", work / "stat.json", work / "check.txt"
    code, err = yosys([
        f"read_liberty -lib {q(lib)}",
        "read_verilog -sv " + " ".join(q(f) for f in files),
        f"hierarchy -check -top {top}",
        f"synth -flatten -top {top}",
        # The kit's only flops: DFFPOSX1, DFFNEGX1 and DFFSRX1 (async clear and preset, active low).
        "dfflegalize -cell $_DFF_P_ 01 -cell $_DFF_N_ 01 -cell $_DFFSR_PNN_ 01 -cell $_DLATCH_P_ 01",
        f"dfflibmap -liberty {q(lib)}",
        f"abc -liberty {q(lib)}",
        "opt_clean -purge",
        f"hilomap -singleton -hicell {' '.join(digital['tie_high'])} -locell {' '.join(digital['tie_low'])}",
        "opt_clean -purge",
        f"tee -q -o {q(stat)} stat -json -liberty {q(lib)}",
        f"tee -q -o {q(check)} check",
        f"write_verilog -noattr -noexpr -nohex -nodec {q(netlist)}",
    ], work, "synth")
    if code != 0:
        return {"status": "fail", "detail": "Yosys could not synthesize the RTL: " + err[-400:]}, None
    design = json.loads(stat.read_text(encoding="utf-8"))["design"]
    cells = design.get("num_cells_by_type", {})
    unmapped = sorted(c for c in cells if c.startswith("$"))
    forbidden = sorted(c for c in cells if c in digital["forbidden_cells"])
    problems = [l.strip() for l in check.read_text(encoding="utf-8").splitlines() if YOSYS_PROBLEM.search(l)]
    problems = [f"not a kit cell: {c} (latch or unsupported construct)" for c in unmapped] + \
               [f"forbidden cell {c} x{cells[c]}" for c in forbidden] + problems
    flops = sum(n for c, n in cells.items() if c.startswith("DFF"))
    result = {"status": "fail" if problems else "pass", "problems": problems[:20],
              "cells": design.get("num_cells"), "flops": flops, "area_um2": round(design.get("area", 0), 1),
              "by_type": dict(sorted(cells.items()))}
    return result, netlist


def gate_model(netlist, top, lib, work):
    """The netlist with every kit cell replaced by its Liberty function, as plain Verilog."""
    work.mkdir(parents=True, exist_ok=True)
    model = work / "gate_model.v"
    code, err = yosys([f"read_liberty {q(lib)}", f"read_verilog {q(netlist)}", f"hierarchy -check -top {top}",
                       "flatten", "opt_clean", f"write_verilog -noattr {q(model)}"], work, "gate_model")
    if code != 0:
        raise RuntimeError("netlist uses cells or pins the kit does not have: " + err[-400:])
    return model


def gate_level(netlist, top, core, tier, lib, work):
    from harness.run import simulate
    try:
        model = gate_model(netlist, top, lib, work)
        result = simulate([model], top, core, tier, work / "sim")
    except Exception as exc:
        return {"status": "fail", "detail": f"{type(exc).__name__}: {exc}"[:500]}
    return {"status": result["status"], "tests": result["tests"], "details": result["details"]}


STA_SCRIPT = """\
read_liberty {lib}
read_verilog {netlist}
link_design {top}
{spef_line}create_clock -name CLK -period {period} [get_ports CLK]
set data_in [delete_from_list [all_inputs] [get_ports CLK]]
set_input_delay {input_delay} -clock CLK $data_in
set_output_delay {output_delay} -clock CLK [all_outputs]
set_driving_cell -lib_cell {drive_cell} -pin {drive_pin} $data_in
set_load {load} [all_outputs]
set_timing_derate -late {late}
set_timing_derate -early {early}
puts "=== check_setup"
check_setup -verbose
puts "=== setup"
report_checks -path_delay max -digits 2 -fields {{fanout cap slew}}
puts "=== hold"
report_checks -path_delay min -digits 2
puts "=== summary"
report_worst_slack -max -digits 3
report_worst_slack -min -digits 3
exit
"""


def timing(netlist, top, lib, work, period=None, spef=None):
    if not shutil.which("sta"):
        return {"status": "missing", "detail": "OpenSTA is not installed in this image"}
    t = PDK["timing"]
    period = period or INTERFACE["wrapper"]["clock_period_ns"]
    script = work / "sta.tcl"
    script.write_text(STA_SCRIPT.format(
        lib=lib, netlist=netlist, top=top, period=period, spef_line=f"read_spef {spef}\n" if spef else "", input_delay=t["input_delay_ns"],
        output_delay=t["output_delay_ns"], drive_cell=t["driving_cell"][0], drive_pin=t["driving_cell"][1],
        load=t["output_load_pf"], late=t["late_derate"], early=t["early_derate"]), encoding="utf-8")
    run = subprocess.run(["sta", "-no_init", "-no_splash", "-exit", str(script)], capture_output=True, text=True)
    log = run.stdout + run.stderr
    (work / "sta.log").write_text(log, encoding="utf-8")
    slacks = [float(s) for s in re.findall(r"worst slack(?: max| min)?\s+(-?[\d.]+)", log)]
    if run.returncode != 0 or len(slacks) != 2:
        return {"status": "fail", "detail": "OpenSTA did not finish: " + log.strip()[-400:]}
    setup, hold = slacks
    section = log.split("=== check_setup", 1)[-1].split("=== setup", 1)[0]
    problems = [l.strip() for l in section.splitlines() if re.search(r"loop|no clock|unclocked|unconstrained", l, re.I)]
    if setup < 0:
        problems.append(f"setup slack {setup} ns at {period} ns with delays x{t['late_derate']}")
    if hold < 0:
        problems.append(f"hold slack {hold} ns with delays x{t['early_derate']}")
    return {"status": "fail" if problems else "pass", "problems": problems[:10], "period_ns": period,
            "parasitics": bool(spef),
            "setup_slack_ns": setup, "hold_slack_ns": hold,
            "derated_path_ns": round(period - setup, 2), "late_derate": t["late_derate"],
            "critical_path": critical_path(log)}


def critical_path(log):
    """Startpoint and endpoint of the worst setup path, for the report."""
    block = log.split("=== setup", 1)[-1]
    start = re.search(r"Startpoint:\s*(\S+)", block)
    end = re.search(r"Endpoint:\s*(\S+)", block)
    return f"{start.group(1)} -> {end.group(1)}" if start and end else None


def check_pdk(files, config, tier, work):
    """{synthesis, gate_level, timing} for a digital chip; {} where there is no PDK."""
    lib, why = locate()
    if lib is None:
        if os.environ.get("CIRCUIT_PDK"):               # a PDK is mounted but it is the wrong one
            return {"synthesis": {"status": "fail", "detail": why}}
        return {}
    work = work / "pdk"
    work.mkdir(parents=True, exist_ok=True)
    top = config["top"]
    try:
        synthesis, netlist = synthesize([str(f) for f in files], top, lib, work)
    except ValueError as exc:
        synthesis, netlist = {"status": "fail", "detail": str(exc)}, None
    checks = {"synthesis": synthesis}
    if netlist is None or synthesis["status"] != "pass":
        skipped = {"status": "missing", "detail": "skipped: synthesis did not pass"}
        return {**checks, "gate_level": skipped, "timing": dict(skipped)}
    checks["gate_level"] = gate_level(netlist, top, config["chip"], tier, lib, work / "gate")
    checks["timing"] = timing(netlist, top, lib, work)
    return checks
