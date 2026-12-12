"""One file you can open anywhere: the board, the styles and the code, inlined.

    python -m radar export            # out/index.html

A judge who has cloned the repo and run one scan can double-click this file and see the product
without a server, and a screenshot taken from it is the same page the server serves.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def export(out_dir: str | Path = "out", web_dir: str | Path | None = None) -> Path:
    out = Path(out_dir)
    web = Path(web_dir) if web_dir else ROOT / "web"
    board = json.loads((out / "board.json").read_text(encoding="utf-8"))
    html = (web / "index.html").read_text(encoding="utf-8")
    css = (web / "app.css").read_text(encoding="utf-8")
    js = (web / "app.js").read_text(encoding="utf-8")

    html = html.replace(
        '<link rel="stylesheet" href="app.css" />', f"<style>\n{css}\n</style>"
    ).replace(
        '<script src="app.js"></script>',
        "<script>window.RADAR_DATA=" + json.dumps(board, ensure_ascii=False) + ";</script>\n<script>\n" + js + "\n</script>",
    )
    target = out / "index.html"
    target.write_text(html, encoding="utf-8")
    return target
