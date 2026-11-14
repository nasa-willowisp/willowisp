#!/usr/bin/env python3
"""Run the FDS scenarios in simulation/inputs/, in parallel, into mir/runs/<scenario>/.

    python simulation/mir/simulation/run_fds.py                 # all scenarios
    python simulation/mir/simulation/run_fds.py baseline fan_off

Finds FDS in this order: the FDS environment variable (path to the fds binary), `fds` on PATH,
then the usual install folders (~/FDS/*/bin, /Applications/FDS/*/bin, C:\\Program Files\\firemodels).
Each input has as many meshes as conditions.json mesh.n_mpi, so each scenario runs with that many
MPI processes. All scenarios start at once; on a 10-core laptop the five take about 8 minutes.
"""
import argparse
import glob
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
MIR = os.path.dirname(HERE)
INPUTS = os.path.join(HERE, "inputs")
RUNS = os.path.join(MIR, "runs")


def find_fds():
    cands = []
    if os.environ.get("FDS"):
        cands.append(os.environ["FDS"])
    if shutil.which("fds"):
        cands.append(shutil.which("fds"))
    home = os.path.expanduser("~")
    cands += sorted(glob.glob(os.path.join(home, "FDS", "*", "bin", "fds")), reverse=True)
    cands += sorted(glob.glob("/Applications/FDS/*/bin/fds"), reverse=True)
    cands += sorted(glob.glob(r"C:\Program Files\firemodels\FDS*\bin\fds.exe"), reverse=True)
    for c in cands:
        if c and os.path.isfile(c):
            return c
    sys.exit("FDS not found. Install it (see simulation/README.md) or set FDS=/path/to/bin/fds")


def mpi_env_and_launcher(fds):
    """The NIST bundles ship their own MPI next to fds; prefer it."""
    env = dict(os.environ)
    bindir = os.path.dirname(fds)
    ompi = os.path.join(bindir, "openmpi")
    if os.path.isdir(ompi):                       # macOS / Linux bundle: Open MPI
        env["OPAL_PREFIX"] = ompi
        env["PATH"] = os.path.join(ompi, "bin") + os.pathsep + env.get("PATH", "")
    for name in ("mpiexec", "mpirun"):
        for d in (os.path.join(ompi, "bin"), bindir):
            p = os.path.join(d, name + (".exe" if platform.system() == "Windows" else ""))
            if os.path.isfile(p):
                return env, p
        if shutil.which(name, path=env["PATH"]):
            return env, shutil.which(name, path=env["PATH"])
    return env, None


def run_one(fds, env, mpi, n, scenario):
    src = os.path.join(INPUTS, f"kvant1_{scenario}.fds")
    d = os.path.join(RUNS, scenario)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    shutil.copy(src, d)
    cmd = [fds, os.path.basename(src)]
    if mpi and n > 1:
        cmd = [mpi, "-n", str(n)] + (["--oversubscribe"] if "openmpi" in mpi or "mpirun" in mpi else []) + cmd
    t0 = time.time()
    with open(os.path.join(d, "run.log"), "w") as log:
        rc = subprocess.call(cmd, cwd=d, env=env, stdout=log, stderr=subprocess.STDOUT)
    ok = rc == 0 and "STOP: FDS completed successfully" in open(os.path.join(d, "run.log"), errors="replace").read()
    print(f"  {scenario:12s} {'done' if ok else 'FAILED (see runs/' + scenario + '/run.log)'}  {time.time() - t0:5.0f} s",
          flush=True)
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenarios", nargs="*", help="default: every inputs/kvant1_*.fds")
    args = ap.parse_args()
    all_sc = sorted(os.path.basename(f)[len("kvant1_"):-4] for f in glob.glob(os.path.join(INPUTS, "kvant1_*.fds")))
    sc = args.scenarios or all_sc
    for s in sc:
        if s not in all_sc:
            sys.exit(f"unknown scenario {s!r}; have {all_sc}")
    n = json.load(open(os.path.join(HERE, "conditions.json")))["mesh"].get("n_mpi", 1)
    fds = find_fds()
    env, mpi = mpi_env_and_launcher(fds)
    if n > 1 and not mpi:
        sys.exit(f"the inputs have {n} meshes and need MPI, but no mpiexec/mpirun was found next to {fds}")
    print(f"FDS {fds}\nMPI {mpi or '-'}  ({n} processes per scenario, {len(sc)} scenarios in parallel)")
    with ThreadPoolExecutor(max_workers=len(sc)) as ex:
        ok = list(ex.map(lambda s: run_one(fds, env, mpi, n, s), sc))
    sys.exit(0 if all(ok) else 1)


if __name__ == "__main__":
    main()
