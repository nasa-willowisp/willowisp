"""Build the 24 Feb 1997 Mir exterior scene from the downloaded Sketchfab GLB.

Input : sources/mir_station_with_soyuz_and_progress_docked.glb
        (tashtego, CC BY-NC 4.0; not in git, see ../README.md for how to get it and the credit line)
Output: out/scene/mir_1997-02-24.glb  -- same meshes and textures, plus
        * a root node that puts the station in the interior CFD frame
          (glTF/three coords: +x aft along Kvant-1, x = 0 at the core/Kvant-1
          docking plane, +y crew up, metres; interior world (x, y, z) = (x, -z, y))
        * the Progress at Kvant-1 aft replaced by a second Soyuz (TM-24)
        * both Soyuz rescaled to the real Soyuz TM length about their docking ends
        out/scene/scene_config.json -- the numbers used, each with a tag and source.

Run with any Python that has numpy:  python exterior/build_scene.py
"""
import json, struct, pathlib
import numpy as np

VIDEO = pathlib.Path(__file__).resolve().parent.parent
SRC = VIDEO / 'sources' / 'mir_station_with_soyuz_and_progress_docked.glb'
OUT = VIDEO / 'out' / 'scene'

# ---- numbers (model units = the GLB's world units after Sketchfab's root matrices) ----
CFG = {
    'model_axis': {'value': '+z (model world) = aft, toward Kvant-1', 'tag': 'CONFIRMED',
                   'source': 'vertex side views of the GLB: node + radial modules at z~-0.6, Kvant-1 + Sofora at z 0.56-0.99'},
    'z_core_kvant_plane': {'value': 0.555, 'unit': 'model', 'tag': 'ESTIMATED',
                           'source': 'gap in hull vertices between core aft docking unit (z 0.54) and Kvant-1 front (z 0.60)'},
    'z_kvant_aft_plane': {'value': 0.985, 'unit': 'model', 'tag': 'ESTIMATED',
                          'source': 'Kvant-1 aft docking cone (z ~1.00) meets the Progress probe (z_min 0.983)'},
    'kvant1_length_interior_m': {'value': 5.8, 'unit': 'm', 'tag': 'SECONDARY',
                                 'source': 'simulation/mir/geometry/cad/KV_HULL.stl x 0..5.8 (Gunter: 5.8 m)'},
    'roll_deg': {'value': 0.0, 'unit': 'deg', 'tag': 'ESTIMATED',
                 'source': 'model +y taken as Kvant-1 crew up; no source ties the exterior texture to the interior floor'},
    'soyuz_tm_length_m': {'value': 7.48, 'unit': 'm', 'tag': 'CONFIRMED',
                          'source': 'NASA RP-1357 Mir Hardware Heritage, Soyuz-TM: length 7.48 m (incl. docking probe)'},
    'soyuz_model_length': {'value': 0.806, 'unit': 'model', 'tag': 'CONFIRMED',
                           'source': 'Soyuz.001 mesh z extent -1.386..-0.580 in the GLB'},
    'soyuz_dock_z_front': {'value': -0.580, 'unit': 'model', 'tag': 'CONFIRMED', 'source': 'Soyuz.001 mesh z max'},
    'soyuz_dock_z_aft': {'value': 0.983, 'unit': 'model', 'tag': 'CONFIRMED', 'source': 'Progress.001 mesh z min'},
}
z0 = CFG['z_core_kvant_plane']['value']
S = CFG['kvant1_length_interior_m']['value'] / (CFG['z_kvant_aft_plane']['value'] - z0)  # m per model unit
CFG['scale_m_per_unit'] = {'value': round(S, 3), 'unit': 'm/model', 'tag': 'ESTIMATED',
                           'source': 'Kvant-1 model length mapped onto the 5.8 m interior hull so the interior fits inside the shell; '
                                     'the artist model is not to scale overall (core comes out ~16.8 m vs 13.13 m real)'}
k_soy = CFG['soyuz_tm_length_m']['value'] / (CFG['soyuz_model_length']['value'] * S)
CFG['soyuz_rescale'] = {'value': round(k_soy, 3), 'tag': 'ESTIMATED',
                        'source': 'artist Soyuz is oversized relative to Kvant-1; scaled about its docking end to 7.48 m'}
CFG['vehicles_1997_02_24'] = {
    'value': {'core_front_port': 'Soyuz TM-25 (docked 12 Feb 1997)',
              'kvant1_aft_port': 'Soyuz TM-24 (moved there 7 Feb 1997)',
              'progress': 'none docked (Progress M-33 away; status on 23-24 Feb OPEN)'},
    'tag': 'SECONDARY',
    'source': 'orbitalfocus.uk Mir 1997 diary (https://orbitalfocus.uk/Diaries/StationsMir/1997.php)'}


def read_glb(p):
    b = p.read_bytes()
    magic, ver, _ = struct.unpack_from('<4sII', b, 0)
    assert magic == b'glTF' and ver == 2
    off, chunks = 12, []
    while off < len(b):
        ln, ty = struct.unpack_from('<I4s', b, off)
        chunks.append((ty, b[off + 8: off + 8 + ln])); off += 8 + ln
    return json.loads(chunks[0][1]), chunks[1][1]


def write_glb(p, g, binb):
    js = json.dumps(g, separators=(',', ':')).encode()
    js += b' ' * (-len(js) % 4); binb += b'\0' * (-len(binb) % 4)
    total = 12 + 8 + len(js) + 8 + len(binb)
    p.write_bytes(struct.pack('<4sII', b'glTF', 2, total) + struct.pack('<I4s', len(js), b'JSON') + js
                  + struct.pack('<I4s', len(binb), b'BIN\0') + binb)


def mat(n):
    return np.array(n['matrix'], float).reshape(4, 4).T if 'matrix' in n else np.eye(4)


def flat(M):
    return [float(x) for x in M.T.reshape(-1)]


def scale_about_z(k, zc):
    """Uniform scale k about the point (0, 0, zc) in model world coords."""
    T = np.eye(4); T[2, 3] = zc
    return T @ np.diag([k, k, k, 1]) @ np.linalg.inv(T)


def main():
    g, binb = read_glb(SRC)
    N = g['nodes']
    idx = {n.get('name'): i for i, n in enumerate(N)}
    # world matrix of RootNode (parent of the vehicle nodes)
    P = mat(N[idx['Sketchfab_model']]) @ mat(N[idx['9a7447e58cf84b1394d80e6e5167b83c.fbx']]) @ mat(N[idx['RootNode']])
    Pi = np.linalg.inv(P)
    soy, pro = idx['Soyuz.001'], idx['Progress.001']
    Wsoy = P @ mat(N[soy]); Wpro = P @ mat(N[pro])

    # TM-25 at core front: original Soyuz, rescaled about its docking end
    W25 = scale_about_z(k_soy, CFG['soyuz_dock_z_front']['value']) @ Wsoy
    N[soy]['matrix'] = flat(Pi @ W25); N[soy]['name'] = 'Soyuz_TM-25_core_front'
    # TM-24 at Kvant-1 aft: Progress pose, Soyuz meshes
    W24 = scale_about_z(k_soy, CFG['soyuz_dock_z_aft']['value']) @ Wpro
    N[pro]['matrix'] = flat(Pi @ W24); N[pro]['name'] = 'Soyuz_TM-24_kvant1_aft'
    kids = N[soy]['children']
    new = []
    for c in kids:
        nn = dict(N[c]); nn['name'] = N[c]['name'].replace('Soyuz.001', 'Soyuz_TM-24'); N.append(nn); new.append(len(N) - 1)
    N[pro]['children'] = new           # Progress meshes are dropped from the scene (kept in the buffer)
    N[soy]['children'] = kids
    for c in kids: N[c]['name'] = N[c]['name'].replace('Soyuz.001', 'Soyuz_TM-25')
    N[idx['Mir']]['name'] = 'Mir_station'

    # root frame: model world (x, y, z) -> three (S (z - z0), S y, -S x), then roll about +x
    R = np.array([[0, 0, 1, 0], [0, 1, 0, 0], [-1, 0, 0, 0], [0, 0, 0, 1]], float)
    T = np.eye(4); T[2, 3] = -z0
    a = np.radians(CFG['roll_deg']['value'])
    Rx = np.array([[1, 0, 0, 0], [0, np.cos(a), -np.sin(a), 0], [0, np.sin(a), np.cos(a), 0], [0, 0, 0, 1]])
    F = Rx @ np.diag([S, S, S, 1]) @ R @ T
    N.append({'name': 'Mir_1997-02-24_interior_frame', 'matrix': flat(F), 'children': g['scenes'][0]['nodes']})
    g['scenes'][0]['nodes'] = [len(N) - 1]
    g['asset'].setdefault('extras', {})['modified'] = (
        'Placed in the Kvant-1 CFD frame, Progress replaced by Soyuz TM-24, Soyuz rescaled; NASA Space Apps 2026 team build')

    OUT.mkdir(parents=True, exist_ok=True)
    write_glb(OUT / 'mir_1997-02-24.glb', g, binb)
    (OUT / 'scene_config.json').write_text(json.dumps(CFG, indent=2))
    print(f'scale {S:.3f} m/unit, soyuz rescale {k_soy:.3f} -> {OUT / "mir_1997-02-24.glb"}')


if __name__ == '__main__':
    main()
