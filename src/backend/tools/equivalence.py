"""Prove the selected structural netlist against RTL using Liberty logic."""
import argparse
from pathlib import Path
import subprocess

def quote(path):
    return '"' + str(path.resolve(strict=True)).replace('\\','\\\\').replace('"','\\"') + '"'

def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for tag in ('core','top','liberty','netlist','out'):
        cli.add_argument('--'+tag, type=Path, required=True)
    a = cli.parse_args()
    a.out.mkdir(parents=True,exist_ok=False)
    script = '\n'.join([
        'read_verilog '+quote(a.core)+' '+quote(a.top),
        'synth -top t2_top -flatten -noabc',
        'rename t2_top gold', 'design -stash source',
        'read_liberty -ignore_miss_func '+quote(a.liberty),
        'read_verilog '+quote(a.netlist), 'hierarchy -check -top t2_top',
        'proc; flatten -wb; techmap; opt', 'rename t2_top gate',
        'design -copy-from source gold', 'equiv_make gold gate equiv',
        'hierarchy -top equiv', 'equiv_simple -seq 3', 'equiv_induct -seq 4',
        'equiv_status -assert', ''])
    (a.out/'proof.ys').write_text(script)
    with (a.out/'stdout.log').open('wb') as out, (a.out/'stderr.log').open('wb') as err:
        return subprocess.run(['yosys','-s','proof.ys'],cwd=a.out,stdout=out,stderr=err,timeout=180).returncode

if __name__=='__main__':
    raise SystemExit(main())
