"""Build test for the v4.1 viewer page (simulation/mir/geometry_v41/make_viewer.py --out DIR)."""
import subprocess
import sys
from pathlib import Path

V41 = Path(__file__).resolve().parent.parent / "geometry_v41"
MAKE = V41 / "make_viewer.py"
FRAGMENT = V41 / "viewer" / "kvant1_viewer.html"
PLACEHOLDERS = ("__SCENE__", "__PARAMS__", "__COND__", "__REPORT__", "__RESULTS__", "__GRID__")


def test_out_writes_full_page(tmp_path):
    before = FRAGMENT.read_bytes() if FRAGMENT.exists() else None
    out = tmp_path / "dist"
    subprocess.run([sys.executable, str(MAKE), "--out", str(out)], check=True,
                   capture_output=True, cwd=tmp_path)
    page = (out / "index.html").read_text(encoding="utf-8")
    assert page.startswith("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">")
    assert 'name="viewport"' in page
    assert "body{margin:0}" in page
    assert "[hidden]{display:none!important}" in page
    assert page.rstrip().endswith("</body></html>")
    for key in PLACEHOLDERS:
        assert key not in page, key
    after = FRAGMENT.read_bytes() if FRAGMENT.exists() else None
    assert after == before


def test_out_is_cwd_relative(tmp_path):
    subprocess.run([sys.executable, str(MAKE), "--out", "rel/dist"], check=True,
                   capture_output=True, cwd=tmp_path)
    assert (tmp_path / "rel" / "dist" / "index.html").is_file()
