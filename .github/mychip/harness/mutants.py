"""Self-test of the harness: plant known bugs in a copy of a team's RTL and require each to be caught.

    python -m harness.mutants circuit-team-02 --dir teams/circuit-team-02

A harness that passes broken RTL is worse than none, so CI runs this on the harness itself whenever
harness/ or golden/ changes. Each mutant is a (file glob, old, new) text edit on a temporary copy;
it must make the conformance simulation fail. Mutants are generic where possible (they apply to
any design that has the pattern) and the run reports which ones did not apply.

Where the PDK is available (CIRCUIT_PDK), the board checks are tested too: one mutant hidden behind
`ifdef SYNTHESIS (RTL simulation sees the correct code, synthesis builds the bug) must be caught by
synthesis or the gate-level tests, and timing at an impossible 2 ns clock must fail.
"""
import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

from harness.run import ROOT, TEAMS, simulate, sources, team_config

MUTANTS = {
    # name: (file glob, old text, new text) - the first occurrence in the first matching file
    "tie-sticky": ("rtl/*core*.v", "new_cost_is_smaller ? 1'b0 :", "new_cost_is_smaller ? tie_flag :"),
    "tie-bit-dropped": ("rtl/*core*.v", "{tie_flag,      1'b0,", "{1'b0,      1'b0,"),
    "out-valid-early": ("rtl/*top*.v", "out_valid_reg <= (next_state == ST_OUT_LOW)",
                        "out_valid_reg <= 1'b1 || (next_state == ST_OUT_LOW)"),
    # ternary8, team 05 (one module per file)
    "illegal-not-sticky": ("src/v_ternary8_top.v", "illegal_next = illegal_weight | illegal_code",
                           "illegal_next = illegal_code"),
    "sum-11-bit": ("src/adder12.v", "output wire signed [11:0] SUM", "output wire signed [10:0] SUM"),
    # ternary8, team 03 (one file)
    "illegal-not-sticky-03": ("rtl/v_ternary8_top.v", "illegal_next = illegal | term_illegal",
                              "illegal_next = term_illegal"),
    "no-sign-extension": ("rtl/v_ternary8_top.v", "a_ext = {{4{a[7]}}, a}", "a_ext = {4'b0000, a}"),
    "result-from-old-acc": ("rtl/v_ternary8_top.v", "illegal_next, acc_next[11:0]}", "illegal_next, acc[11:0]}"),
}
# A mutant that cannot change any result (e.g. narrowing the accumulator's input, which never
# exceeds |896| before the last term) is "equivalent" and proves nothing; keep only real bugs here.


def apply(team_dir, glob, old, new):
    for path in sorted(team_dir.glob(glob)):
        text = path.read_text(encoding="utf-8")
        if old in text:
            path.write_text(text.replace(old, new, 1), encoding="utf-8")
            return path
    return None


def gate_only(team_dir, config):
    """The first applicable mutant, visible to synthesis only. RTL must pass, the PDK checks must not."""
    from harness.pdk import check_pdk
    for name, (glob, old, new) in MUTANTS.items():
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "team"
            shutil.copytree(team_dir, copy, ignore=shutil.ignore_patterns(".git"))
            if not apply(copy, glob, old, f"\n`ifdef SYNTHESIS\n{new}\n`else\n{old}\n`endif\n"):
                continue
            files = sources(copy, config["rtl"])
            try:
                if simulate(files, config["top"], config["chip"], "pr", Path(tmp) / "rtl")["status"] != "pass":
                    continue                          # not hidden from RTL simulation: proves nothing here
            except Exception:
                continue
            checks = check_pdk(files, config, "pr", Path(tmp) / "work")
            caught = any(checks.get(c, {}).get("status") == "fail" for c in ("synthesis", "gate_level"))
            return {f"gate-only:{name}": "caught" if caught else "MISSED"}
    return {"gate-only": "not applicable"}


def timing_sanity(team_dir, config):
    """Timing must fail when the clock is impossibly fast; otherwise the timing check is blind."""
    from harness.pdk import locate, synthesize, timing
    lib, _ = locate()
    with tempfile.TemporaryDirectory() as tmp:
        synthesis, netlist = synthesize([str(f) for f in sources(team_dir, config["rtl"])], config["top"], lib, Path(tmp))
        if netlist is None or synthesis["status"] != "pass":
            return {"timing-2ns": "not applicable (synthesis)"}
        result = timing(netlist, config["top"], lib, Path(tmp), period=2)
        return {"timing-2ns": "caught" if result["status"] == "fail" else "MISSED"}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("team")
    parser.add_argument("--dir")
    args = parser.parse_args(argv)
    team_dir = Path(args.dir or ROOT / "teams" / args.team).resolve()
    config = team_config(args.team, team_dir)
    report = {}
    for name, (glob, old, new) in MUTANTS.items():
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "team"
            shutil.copytree(team_dir, copy, ignore=shutil.ignore_patterns(".git"))
            if not apply(copy, glob, old, new):
                report[name] = "not applicable"
                continue
            try:
                result = simulate(sources(copy, config["rtl"]), config["top"], config["chip"], "pr", Path(tmp) / "work")
                report[name] = "caught" if result["status"] == "fail" else "MISSED"
            except Exception as exc:                 # does not compile: not a useful mutant
                report[name] = f"not applicable ({type(exc).__name__})"
    from harness.pdk import locate
    if config["kind"] == "digital" and locate()[0] is not None and sources(team_dir, config.get("rtl", [])):
        report.update(gate_only(team_dir, config))
        report.update(timing_sanity(team_dir, config))
    print(json.dumps(report, indent=2))
    return 1 if "MISSED" in report.values() else 0


if __name__ == "__main__":
    sys.exit(main())
