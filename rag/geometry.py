"""The spacecraft scene from simulation/<case>/geometry, as a short text the answering model can read.

The geometry is built by the simulation team (CadQuery -> geometry/cad/scene.json: triangles per part, in metres).
Here it is reduced to what placing something in the cabin needs: the frame, each part's bounding box, where the
fire and the fan are. Nothing is simulated or checked here; candidates the model proposes go to the simulation team.
"""
import json

from . import config

CASE = config.ROOT / "simulation" / "mir"


def available() -> bool:
    return (CASE / "geometry" / "cad" / "scene.json").is_file()


def _value(v):
    return v.get("value") if isinstance(v, dict) and "value" in v else v


def scene() -> dict:
    cad = json.loads((CASE / "geometry" / "cad" / "scene.json").read_text())
    params = json.loads((CASE / "geometry" / "parts.json").read_text())
    parts = []
    for p in cad["parts"]:
        t = p["tris"]
        box = [[round(min(t[i::3]), 2), round(max(t[i::3]), 2)] for i in range(3)]
        parts.append({"name": p["name"], "role": p["role"], "x": box[0], "y": box[1], "z": box[2]})
    out = {"scene": params.get("title"), "units": "m", "frame": params.get("frame"),
           "roles": {"shell": "pressure wall (the cabin is inside it)", "solid": "equipment that fills space: nothing can be placed inside it, but things can be mounted on its faces",
                     "display": "the oxygen-candle cartridge", "gas": "the free cabin air volume"},
           "parts_bounding_boxes": parts,
           "note": "Boxes are the extremes of each part. The hulls are bodies of revolution about the x axis, so the free radius is smaller near their ends than the box suggests."}
    cond_file = CASE / "simulation" / "conditions.json"
    if cond_file.is_file():
        c = json.loads(cond_file.read_text())
        ic, fire = c.get("initial_conditions", {}), c.get("fire_source", {})
        out["cabin"] = {k: _value(v) for k, v in ic.items()}
        out["cabin_fan"] = {k: v for k, v in c.get("boundaries", {}).get("cabin_fan", {}).items() if k in ("where", "volume_flow_m3_s")}
        out["open_to"] = {k: c["boundaries"][k].get("where") or c["boundaries"][k].get("type") for k in ("core_open", "soyuz") if k in c.get("boundaries", {})}
        out["fire"] = {"where": fire.get("where"), "heat_release_kw": _value(fire.get("flame", {}).get("hrr_kw")),
                       "oxygen_jet_temperature_c": _value(fire.get("o2_jet", {}).get("temperature_c")),
                       "burn_s": _value(fire.get("timing", {}).get("burn_s"))}
    return out
