"""Assemble out/viewer/mir_fire_flyin.html: template + embedded scene GLB + interior STL parts + labels.

Interior parts are read (never written) from the team's Kvant-1 CFD geometry, by default
../simulation/mir/geometry/cad/*.stl (metres, interior frame); override with MIR_CAD_DIR.
Run:  python exterior/make_viewer.py
"""
import base64, json, os, pathlib
import numpy as np

HERE = pathlib.Path(__file__).resolve().parent          # video/exterior
VIDEO = HERE.parent
CAD = pathlib.Path(os.environ.get('MIR_CAD_DIR', VIDEO.parent / 'simulation' / 'mir' / 'geometry' / 'cad'))
PARTS = {  # part -> (style, clipped by the cutaway plane)
    'KV_HULL': ('shell', True), 'CORE_PRK_HULL': ('shell', True), 'SOYUZ_OM_HULL': ('shell', True),
    'PK_AIRLOCK': ('solid', True), 'EQ_FLOOR': ('solid', True), 'EQ_LEFT': ('solid', True),
    'EQ_RIGHT': ('solid', True), 'EQ_CEIL': ('ceil', True), 'STOW_RIGHT_FWD': ('stow', True),
    'STOW_RIGHT_AFT': ('stow', True), 'STOW_LEFT_AFT': ('stow', True),
    'TGK_HOUSING': ('tgk', False), 'TGK_CARTRIDGE': ('tgk', False),
}


def read_stl(p):
    b = p.read_bytes()
    if b[:5] == b'solid' and b'facet' in b[:300]:
        return np.array([l.split()[1:] for l in b.decode().splitlines() if l.strip().startswith('vertex')], np.float32).reshape(-1)
    n = int(np.frombuffer(b, np.uint32, 1, 80)[0])
    d = np.frombuffer(b, np.dtype([('n', '<3f4'), ('v', '<9f4'), ('a', '<u2')]), n, 84)
    return d['v'].astype(np.float32).reshape(-1)


def main():
    interior = []
    for name, (style, clip) in PARTS.items():
        f = CAD / f'{name}.stl'
        if not f.exists():
            print('skip (missing)', f.name); continue
        interior.append({'name': name, 'style': style, 'clip': clip,
                         'tris': base64.b64encode(read_stl(f).tobytes()).decode()})
    html = (HERE / 'flyin_template.html').read_text()
    html = html.replace('__GLB_B64__', base64.b64encode((VIDEO / 'out' / 'scene' / 'mir_1997-02-24.glb').read_bytes()).decode())
    html = html.replace('__INTERIOR__', json.dumps(interior))
    html = html.replace('__LABELS__', (HERE / 'labels.json').read_text())
    out = VIDEO / 'out' / 'viewer' / 'mir_fire_flyin.html'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html)
    print(f'{out} {out.stat().st_size / 1e6:.1f} MB, {len(interior)} interior parts')


if __name__ == '__main__':
    main()
