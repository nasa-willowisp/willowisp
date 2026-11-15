#!/usr/bin/env python3
"""FDS .out parser for the app's solver monitor: one run's time-step log -> <bundle>/solve/<run_id>.json.

    python simulation/mir/library/solve_log.py --runs <mir_geometry>/runs --bundle data/sim
    python simulation/mir/library/solve_log.py --runs <runs> --bundle <dir> --folder-prefix ext360full

Per run id <family>_<suffix> (ext360_P2, ext360_control ...) the log is <runs>/<folder-prefix>_<suffix>/*.out
(folder prefix defaults to the id's family). Standard library only.

JSON written (and returned by parse_out):
  {"id", "chid", "version", "processes", "cells", "meshes": [{"mesh", "cells"}], "t_end_s",
   "completed": bool, "wall_total_s", "wall_stepping_s",
   "steps": [{"step", "t", "dt", "wall", "iters", "vel_err", "p_err", "cfl", "vn",
              "meshes": [{"mesh", "cfl", "div_max", "div_min", "vn"}]}]}
t = simulation time (s), dt = time step (s), wall = wall-clock seconds since the run started (the log
stamps whole seconds). FDS logs a block every 50th step, so "step" is the solver step number of that
block. Fields a log lacks are null; a log with no time-step block gives "steps": [].
"""
import argparse
import glob
import json
import os
import re
import sys
from datetime import datetime, timedelta

STAMP = re.compile(r"([A-Z][a-z]+ \d{1,2}, \d{4})\s+(\d{2}:\d{2}:\d{2})")
NUM = r"([-+]?\d*\.?\d+(?:[EeDd][-+]?\d+)?)"


def _f(s):
    return None if s is None else float(s.replace("D", "E").replace("d", "e"))


def _stamp(line):
    m = STAMP.search(line)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1) + " " + m.group(2), "%B %d, %Y %H:%M:%S")
    except ValueError:
        return None


def _grab(rx, text, cast=_f):
    m = re.search(rx, text)
    return cast(m.group(1)) if m else None


def parse_out(text, run_id=None):
    """Parse the text of an FDS .out file (see the module docstring for the result)."""
    lines = text.splitlines()
    first = next((i for i, l in enumerate(lines) if re.match(r"\s*Time Step\s+\d+\s", l)), len(lines))
    head = "\n".join(lines[:first])
    start = next((_stamp(l) for l in lines[:first] if "Current Date" in l), None)

    meshes = [{"mesh": int(m.group(1)), "cells": int(m.group(2))}
              for m in re.finditer(r"Grid Dimensions, Mesh\s+(\d+)\s.*?Number of Grid Cells\s+(\d+)", head, re.S)]
    out = {
        "id": run_id,
        "chid": _grab(r"Job ID string\s*:\s*(\S+)", head, str),
        "version": _grab(r"Revision\s*:\s*(\S+)", head, str),
        "processes": _grab(r"Number of MPI Processes:\s*(\d+)", head, int),
        "cells": _grab(r"Total Number of Grid Cells\s+(\d+)", head, int),
        "meshes": meshes,
        "t_end_s": _grab(r"Simulation End Time \(s\)\s+" + NUM, head),
        "completed": "STOP: FDS completed successfully" in text,
        "wall_total_s": _grab(r"Total Elapsed Wall Clock Time \(s\):\s+" + NUM, text),
        "wall_stepping_s": _grab(r"Time Stepping Wall Clock Time \(s\):\s+" + NUM, text),
    }

    steps, cur, mesh, prev, day = [], None, None, start, 0
    for l in lines[first:]:
        m = re.match(r"\s*Time Step\s+(\d+)\s", l)
        if m:
            when = _stamp(l)
            wall = None
            if when and start:
                wall = (when - start).total_seconds()
                if wall < 0:   # the clock passed midnight between two stamps
                    wall += 86400
            cur = {"step": int(m.group(1)), "t": None, "dt": None, "wall": wall, "iters": None, "vel_err": None,
                   "p_err": None, "cfl": None, "vn": None, "meshes": []}
            steps.append(cur)
            mesh = None
            continue
        if cur is None:
            continue
        m = re.search(r"Step Size:\s+" + NUM + r"\s+s,\s+Total Time:\s+" + NUM, l)
        if m:
            cur["dt"], cur["t"] = _f(m.group(1)), _f(m.group(2)); continue
        m = re.search(r"Pressure Iterations:\s+(\d+)", l)
        if m:
            cur["iters"] = int(m.group(1)); continue
        for key, rx in (("vel_err", "Maximum Velocity Error"), ("p_err", "Maximum Pressure Error"),
                        ("cfl", "Maximum CFL Number"), ("vn", "Maximum VN Number")):
            m = re.match(r"\s*" + rx + r"\s*:\s+" + NUM, l)
            if m:
                cur[key] = _f(m.group(1)); break
        else:
            m = re.match(r"\s*Mesh\s+(\d+)\s*$", l)
            if m:
                mesh = {"mesh": int(m.group(1)), "cfl": None, "div_max": None, "div_min": None, "vn": None}
                cur["meshes"].append(mesh); continue
            if mesh is not None:
                for key, rx in (("cfl", "Max CFL number"), ("div_max", "Max divergence"),
                                ("div_min", "Min divergence"), ("vn", "Max VN number")):
                    m = re.match(r"\s*" + rx + r"\s*:\s+" + NUM, l)
                    if m:
                        mesh[key] = _f(m.group(1)); break
    out["steps"] = [s for s in steps if s["t"] is not None]
    return out


def parse_file(path, run_id=None):
    with open(path, errors="replace") as f:
        return parse_out(f.read(), run_id)


def run_folder(runs_dir, run_id, folder_prefix=None):
    """<runs>/<prefix>_<suffix> for a run id <family>_<suffix>; None when it is missing."""
    family, _, suffix = run_id.partition("_")
    d = os.path.join(runs_dir, "%s_%s" % (folder_prefix or family, suffix))
    return d if os.path.isdir(d) else None


def build(runs_dir, bundle_dir, run_ids, folder_prefix=None):
    """Write <bundle>/solve/<id>.json for every run id whose folder has an .out; returns the ids written."""
    done = []
    for rid in run_ids:
        d = run_folder(runs_dir, rid, folder_prefix)
        outs = sorted(glob.glob(os.path.join(d, "*.out"))) if d else []
        if not outs:
            print("no .out for %s" % rid, file=sys.stderr)
            continue
        doc = parse_file(outs[0], rid)
        os.makedirs(os.path.join(bundle_dir, "solve"), exist_ok=True)
        with open(os.path.join(bundle_dir, "solve", rid + ".json"), "w") as f:
            json.dump(doc, f, separators=(",", ":"))
        done.append(rid)
        print("%s: %d steps, wall %s s" % (rid, len(doc["steps"]), doc["wall_total_s"]))
    return done


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--runs", required=True, help="the run folders' parent (mir_geometry/runs)")
    ap.add_argument("--bundle", required=True, help="the bundle directory (gets solve/<id>.json)")
    ap.add_argument("--folder-prefix", help="run folder prefix when it differs from the id's family (ext360full)")
    ap.add_argument("--ids", nargs="*", help="run ids (default: the runs of <bundle>/index.json)")
    a = ap.parse_args(argv)
    ids = a.ids
    if not ids:
        with open(os.path.join(a.bundle, "index.json")) as f:
            ids = [r["id"] for r in json.load(f)["runs"]]
    return 0 if build(a.runs, a.bundle, ids, a.folder_prefix) else 1


if __name__ == "__main__":
    sys.exit(main())
