#!/usr/bin/env python3
"""Lunar habitat rack fire: run any part of the pipeline (same stages as simulation/mir/run.py).

    python simulation/moon/run.py                   # run FDS, analyse, build the viewer (no CAD needed)
    python simulation/moon/run.py run baseline      # one scenario only
    python simulation/moon/run.py geometry inputs   # after editing parts.json / conditions.json (needs CadQuery)
    python simulation/moon/run.py inputs --reuse-grid   # conditions.json only changed: no CadQuery needed
    python simulation/moon/run.py run --jobs 3 baseline microgravity earth_g   # several scenarios at once
    python simulation/moon/run.py serve             # the lab page: http://127.0.0.1:8010/mir/main?case=moon

Stages, in order:
  geometry  geometry/parts.json        -> geometry/cad/ (STEP, STL, gas domain, report)   [CadQuery]
  inputs    simulation/conditions.json -> simulation/inputs/*.fds                         [CadQuery]
  run       simulation/inputs/*.fds    -> runs/<scenario>/                                 [FDS]
  analyze   runs/baseline/             -> bundle/ (run library, 2-D fields, charts, solve log, 3-D flow) for the web app
  viewer    geometry + conditions      -> viewer/dist/index.html and bundle/viewer/index.html
"""
import os
import subprocess
import sys

MOON = os.path.dirname(os.path.abspath(__file__))
STAGES = {
    "geometry": ["geometry/build.py"],
    "inputs": ["simulation/make_inputs.py"],
    "run": ["simulation/run_fds.py"],
    "analyze": ["library/export.py"],
    "viewer": ["viewer/build.py"],
}


def main():
    args = sys.argv[1:]
    if args and args[0] in ("-h", "--help"):
        print(__doc__)
        return
    if args == ["serve"]:
        root = os.path.dirname(os.path.dirname(MOON))
        print("lab page at http://127.0.0.1:8010/mir/main?case=moon  (Ctrl-C to stop)")
        subprocess.call([sys.executable, "-m", "rag.sim_routes", "--port", "8010"], cwd=root)
        return
    reuse = [a for a in args if a == "--reuse-grid"]      # inputs without CadQuery: reuse the saved voxel grid
    stages = [a for a in args if a in STAGES] or ["run", "analyze", "viewer"]
    extra = [a for a in args if a not in STAGES and a != "--reuse-grid"]   # scenario names / --jobs, for the FDS runner
    for st in stages:
        for script in STAGES[st]:
            cmd = [sys.executable, os.path.join(MOON, script)] + (extra if st == "run" else reuse if st == "inputs" else [])
            print(f"== {st}: {script}", flush=True)
            if subprocess.call(cmd) != 0:
                sys.exit(f"stage {st} failed")


if __name__ == "__main__":
    main()
