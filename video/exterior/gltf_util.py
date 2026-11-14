"""Minimal glTF reader: world-space vertex arrays per mesh node (no external deps beyond numpy)."""
import json, numpy as np, pathlib
CT = {5126: np.float32, 5125: np.uint32, 5123: np.uint16}
NC = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4}

def load(path):
    path = pathlib.Path(path); g = json.loads(path.read_text())
    bins = [ (path.parent / b['uri']).read_bytes() for b in g['buffers'] ]
    def acc(i):
        a = g['accessors'][i]; v = g['bufferViews'][a['bufferView']]
        off = v.get('byteOffset', 0) + a.get('byteOffset', 0); n = NC[a['type']]
        arr = np.frombuffer(bins[v['buffer']], CT[a['componentType']], a['count'] * n, off)
        return arr.reshape(-1, n) if n > 1 else arr
    out = {}
    def M(n):
        return np.array(n['matrix']).reshape(4, 4).T if 'matrix' in n else np.eye(4)
    def walk(i, P):
        n = g['nodes'][i]; W = P @ M(n)
        if 'mesh' in n:
            for p in g['meshes'][n['mesh']]['primitives']:
                v = acc(p['attributes']['POSITION']).astype(float)
                v = (np.c_[v, np.ones(len(v))] @ W.T)[:, :3]
                out[n['name']] = (v, acc(p['indices']).reshape(-1, 3))
        for c in n.get('children', []): walk(c, W)
    for r in g['scenes'][0]['nodes']: walk(r, np.eye(4))
    return out
