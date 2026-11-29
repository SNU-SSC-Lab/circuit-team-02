"""Contract checks for an analog chip that need no simulator.

An analog team declares its chip in `mychip.toml` ([chip] plus [pins] and [spec]). Until it does,
the chip is `missing`. Spectre/ADE results come from the licensed server (phase 2: self-hosted
runner) and are checked as evidence then; here only the interface that other chips and the board
depend on: pin list, supply, and the output spec that a consumer (the LDO) would rely on.
"""
INTERFACE_KEYS = {"bgr": ("vref_nominal_v", "vref_tolerance_pct", "max_load_na", "max_cload_pf", "supply_v"),
                  "ldo": ("vref_in_v", "vout_nominal_v", "vout_tolerance_pct", "max_load_ma", "max_dropout_v",
                          "supply_v")}


def check_analog(config, team_dir):
    keys = INTERFACE_KEYS.get(config["chip"], ())
    if config["source"] != "mychip.toml":
        return {"declaration": {"status": "missing",
                                "detail": "no mychip.toml in the team repository (pins, supply, output spec)"}}
    spec = config.get("spec", {})
    missing = [k for k in keys if k not in spec]
    pins = config.get("pins", {})
    out = {"declaration": {"status": "fail" if missing else "pass", "missing": missing}}
    out["pins"] = {"status": "pass" if pins and len(pins) <= 25 else "fail", "count": len(pins)}
    return out
