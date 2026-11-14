#!/usr/bin/env python3
"""Mir 1997 Kvant-1 fire: run any part of the pipeline.

    python simulation/mir/run.py                   # run FDS, analyse, build the viewer (no CAD needed)
    python simulation/mir/run.py run baseline      # one scenario only
    python simulation/mir/run.py geometry inputs   # after editing parts.json / conditions.json (needs CadQuery)
    python simulation/mir/run.py inputs --reuse-grid   # conditions.json only changed: no CadQuery needed
    python simulation/mir/run.py run --jobs 3 ext_control ext_P1_CO2_q20 ...   # extinguisher sweep runs
    python simulation/mir/run.py serve             # open the viewer at http://localhost:8000

Stages, in order:
  geometry  geometry/parts.json        -> geometry/cad/ (STEP, STL, gas domain, report)   [CadQuery]
  inputs    simulation/conditions.json -> simulation/inputs/*.fds                         [CadQuery]
  run       simulation/inputs/*.fds    -> runs/<scenario>/                                 [FDS]
  analyze   runs/                      -> analysis/out/results.json, viewer/dist/flow/
  viewer    everything above           -> viewer/dist/index.html
"""
import os
import subprocess
import sys

MIR = os.path.dirname(os.path.abspath(__file__))
STAGES = {
    "geometry": ["geometry/build.py"],
    "inputs": ["simulation/make_inputs.py"],
    "run": ["simulation/run_fds.py"],
    "analyze": ["analysis/probes.py", "analysis/flow3d.py"],
    "viewer": ["viewer/build.py"],
}


def main():
    args = sys.argv[1:]
    if args and args[0] in ("-h", "--help"):
        print(__doc__)
        return
    if args == ["serve"]:
        print("viewer at http://localhost:8000  (Ctrl-C to stop)")
        subprocess.call([sys.executable, "-m", "http.server", "-d", os.path.join(MIR, "viewer", "dist"), "8000"])
        return
    reuse = [a for a in args if a == "--reuse-grid"]      # inputs without CadQuery: reuse the saved voxel grid
    stages = [a for a in args if a in STAGES] or ["run", "analyze", "viewer"]
    extra = [a for a in args if a not in STAGES and a != "--reuse-grid"]   # scenario names / --jobs, for the FDS runner
    for st in stages:
        for script in STAGES[st]:
            cmd = [sys.executable, os.path.join(MIR, script)] + (extra if st == "run" else reuse if st == "inputs" else [])
            print(f"== {st}: {script}", flush=True)
            if subprocess.call(cmd) != 0:
                sys.exit(f"stage {st} failed")


if __name__ == "__main__":
    main()
