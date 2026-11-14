# Mir geometry (CAD as code)

## 1. What this folder is

The Kvant-1 / Mir scene is built from a script, not drawn by hand.

```
parts.json  ->  build.py (CadQuery)  ->  cad/
```

- `parts.json` holds every dimension in mm. Each entry has a `value`, a `tag` and a `source`.
  Tags: `CONFIRMED` (NASA or Energia/TsPK primary document), `SECONDARY` (encyclopedia, hobby or
  translated page), `ESTIMATED` (our choice or a measurement from an unscaled drawing, with reasoning).
- `build.py` reads the values, builds the solids and writes `cad/`.
- `cad/` contains:
  - `<PART>.step` one solid per part, in mm
  - `<PART>.stl` surface mesh, in m
  - `scene.step` all parts as named bodies, in mm
  - `gas_domain.step` and `gas_domain.stl` the fluid volume (module interiors minus equipment)
  - `report.json` volumes and checks against published numbers
  - `scene.json` triangles per part, for the team viewer

Coordinate frame: x is the Kvant-1 axis, x = 0 at the forward docking plane (mates to the Mir core
aft port), +x runs aft toward Soyuz TM-24. z is crew "up" (the floor is -z). y is left when looking aft.

Parts (from `parts()` in `build.py`):

- `KV_HULL`: Kvant-1 pressure wall (revolved shell, role `shell`)
- `CORE_PRK_HULL`: Mir core transfer section wall (shell)
- `SOYUZ_OM_HULL`: Soyuz orbital module wall (shell)
- `EQ_FLOOR`, `EQ_CEIL`, `EQ_LEFT`, `EQ_RIGHT`: equipment banks along the lab compartment (role `solid`)
- `PK_AIRLOCK`: vertical airlock cylinder through the transfer chamber (solid)
- `TGK_HOUSING`: box on the wall holding the TGK unit (solid)
- `TGK_CARTRIDGE`: the cartridge cylinder in front of the housing (role `display`, not cut from the gas)

## 2. Run

```
pip install -r simulation/requirements-geometry.txt
python simulation/mir/run.py geometry inputs
```

`geometry` rebuilds the CAD. `inputs` regenerates the FDS input files from it.

Check this after every build: the Kvant-1 sealed volume should stay near NASA's 40 m3. It is printed
at the end of the run and stored in `cad/report.json` under `checks.kvant1_sealed_volume_m3`.

## 3. CadQuery primer

CadQuery is a free, open-source Python CAD library built on the OpenCASCADE kernel (Apache-2.0).
Code: https://github.com/CadQuery/cadquery. Docs: https://cadquery.readthedocs.io.

You describe a shape with a few lines of Python. Change a number, rerun, get a new STEP file.
This build uses five operations.

**Workplane and Plane (where to sketch).** A workplane is a 2D sketch sheet placed in 3D.

```python
cq.Workplane("XZ")                                    # standard plane: local x = world X, local y = world Z
cq.Plane(origin=(x0, 0, 0), xDir=(1e-12, 1, 0), normal=(1, 0, 0))   # custom plane, extrudes along +X
```

**Polyline, close, revolve (hulls).** Draw an (x, r) outline and spin it about the x axis.

```python
cq.Workplane("XZ").polyline(pts).close().revolve(360, (0, 0, 0), (1, 0, 0)).val()
```

**moveTo, lineTo, threePointArc, close, extrude (equipment banks).** A circle segment, then push it along x.

```python
wp.moveTo(-s, -d).lineTo(s, -d).threePointArc((0, -r), (-s, -d)).close().extrude(length).val()
```

**rect or circle, extrude (TGK, airlock).** Simple prisms and cylinders.

```python
cq.Workplane(plane).rect(190, 190).extrude(430).val()
cq.Workplane(plane).circle(385).extrude(height).val()
```

**Boolean fuse and cut (gas domain).** Join the interiors, subtract the solids.

```python
g = g.fuse(other_interior)
g = g.cut(equipment_bank)
```

**Export.**

```python
cq.exporters.export(cq.Workplane().add(shape), "PART.step")   # one part
asm = cq.Assembly(); asm.add(shape, name="PART"); asm.export("scene.step")   # named bodies
```

Standalone check that your install works (a box with a hole):

```python
import cadquery as cq

box = cq.Workplane("XY").box(100, 60, 20)            # mm
part = box.faces(">Z").workplane().hole(20)           # 20 mm hole through the top face
print("volume mm3:", part.val().Volume())
cq.exporters.export(part, "box_with_hole.step")
print("wrote box_with_hole.step")
```

Run it with `python`. Open `box_with_hole.step` in any viewer from section 5.

## 4. Common edits

**Change a dimension**
1. Open `parts.json`, find the key, edit `"value"`.
2. Keep `tag` and `source` honest. If you replace a measured value with your own guess, set the tag to
   `ESTIMATED` and say why in `source`.
3. Run `python simulation/mir/run.py geometry inputs`.
4. Check the Kvant-1 sealed volume (section 2).

**Move the TGK unit**
- `tgk_x`: position along the axis (mm, from the forward docking plane).
- `tgk_z`: height (mm, negative is toward the floor).
- `tgk_side`: `"left"` or `"right"` wall. `tgk_box_x`, `tgk_box_z`, `tgk_box_out` set the housing size.
- Edit these in `parts.json`, then rerun `geometry inputs`. The housing is cut from the gas domain,
  so the fire source and the flow follow it.

**Add a new part**
1. In `build.py`, write a function that returns a CadQuery solid (use `.val()`), in mm.
2. Add it to the dict in `parts()`: `out["MY_PART"] = (solid, "solid")`.
3. Role `"solid"` means it blocks flow. It must also be cut from the gas domain: add its name to the
   tuple in `gas_domain()` (`for n in ("PK_AIRLOCK", "TGK_HOUSING"):`).
4. Role `"display"` means it is only drawn. No change to `gas_domain()`.
5. Put any new dimensions in `parts.json` with a tag and source, and read them through `P["name"]`.
6. Run `python simulation/mir/run.py geometry inputs`.

## 5. Opening the outputs

- STEP: FreeCAD (free), Fusion 360, SolidWorks, Onshape. `scene.step` keeps one named body per part.
- STL: any mesh viewer (MeshLab, Blender, your OS preview). Units are metres.
- Team viewer: `python simulation/mir/run.py serve`, then open http://localhost:8000.

## 6. Gotchas

- OpenCASCADE's parallel mesher drops faces after Booleans. `triangles_m()` meshes serially for that reason.
  Do not switch it to parallel.
- Cutters overshoot by 30 to 50 mm (the equipment banks run 30 mm past the lab compartment ends and
  50 mm past its wall). This keeps cut faces from being coplanar or co-cylindrical with the gas body,
  which leaves faces the mesher drops. Copy this habit for any new cutter.
- Units: mm in CAD and STEP, m in STL and FDS.
- Some parts are built on purpose past the gas boundary (the airlock cylinder starts below the hull).
  This is the same overshoot idea.
