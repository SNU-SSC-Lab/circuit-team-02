"""Check a structural netlist with the team's independently reviewed pin suite."""
import argparse
import json
from pathlib import Path
import shutil
import sys

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('suite', 'model', 'netlist', 'out'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--profile', choices=('smoke','quick','full'), default='full')
    args = parser.parse_args()
    if sys.flags.optimize:
        parser.error('Run without Python optimization')
    sys.path.insert(0, str(args.suite.resolve(strict=True)))
    from checks import functional, parse_reset, RESET_ARGS
    from support import DutFailure, Incomplete, capture, compile_tb, sha, streams
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    logs = out/'logs'
    logs.mkdir()
    dut = [str(args.netlist.resolve(strict=True)), str(args.model.resolve(strict=True))]
    result = {'inputs': {Path(p).name: sha(Path(p)) for p in dut},
              'checker_sha256': {n:sha(args.suite/n) for n in ('checks.py','vectors.py','support.py','tb_pins.sv','tb_reset_matrix.sv')}}
    for n in ('tb_pins.sv','tb_reset_matrix.sv'):
        shutil.copyfile(args.suite/n,out/n)
    for case in ('normal','reset'):
        try:
            if case == 'normal':
                compile_tb(out,logs,'pin_compile','tb_pins','tb_pins.sv','pins.vvp',rtl=dut)
                data = functional(out, logs, args.profile, 'dispatch')
                result[case] = dict(status='PASS', checks=data)
            else:
                compile_tb(out,logs,'reset_compile','tb_reset_matrix','tb_reset_matrix.sv','reset.vvp',rtl=dut)
                code, text = streams(capture(out,logs,'reset',['vvp','-n','reset.vvp',*RESET_ARGS],150))
                data = parse_reset(text,code)
                result[case] = {k:v for k,v in data.items() if k!='rows'}
        except DutFailure as exc:
            result[case] = dict(status='DUT_OR_MODEL_FAIL', error=str(exc))
        except (Incomplete, ValueError, RuntimeError, OSError, KeyError) as exc:
            result[case] = dict(status='FAILED_OR_INCOMPLETE', error=str(exc))
        (out/'result.json').write_text(json.dumps(result, indent=2)+'\n')
    return int(any(result[k]['status']!='PASS' for k in ('normal','reset')))

if __name__=='__main__':
    sys.exit(main())
