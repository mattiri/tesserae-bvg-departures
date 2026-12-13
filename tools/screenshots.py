"""Take the screenshots of the widget, as the catalog asks for them.

The widget is drawn by Tesserae itself, at the four cell sizes and with the
sample board of ``plugin.json`` (so the pictures do not depend on the time of
day), through the ``/_test/render`` route of a Tesserae checkout. The checkout
has to hold this repository under ``plugins/bvg_departures`` (a link is fine):

    TESSERAE_SRC=/path/to/tesserae .venv/bin/python tools/screenshots.py

With ``--locale de`` the pictures show the German texts. The files go to
``screenshots/<size>.png``: ``lg`` is the picture the catalog shows on its
Browse page; the others help to choose a cell size.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SIZES = {"lg": (1200, 800), "md": (640, 400), "sm": (380, 240), "xs": (180, 180)}
PLUGIN = "bvg_departures"


def _manifest() -> dict:
    return json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))


# The wait for the page font that Tesserae's own capture script uses.
FONT_WAIT = """async () => {
    if (!document.fonts || !document.fonts.load) return;
    const loads = [];
    for (const w of [400, 500, 600, 700, 800, 900])
        loads.push(document.fonts.load(w + ' 100px "Inter"').catch(() => {}));
    await Promise.all(loads);
    await document.fonts.ready;
}"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--locale", default="en")
    parser.add_argument("--theme", default="light")
    parser.add_argument("--style", default="standard")
    parser.add_argument(
        "--live", action="store_true", help="ask the BVG API for real departures instead"
    )
    args = parser.parse_args()

    source = Path(os.environ.get("TESSERAE_SRC", "") or "")
    if not (source / "app" / "main.py").is_file():
        print("TESSERAE_SRC has to point at a Tesserae checkout", file=sys.stderr)
        return 2
    sys.path.insert(0, str(source))
    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server

    from app.main import create_app

    app = create_app(
        testing=True,
        data_root=Path(tempfile.mkdtemp(prefix="bvg-screenshots-")),
        plugins_dir=source / "plugins",
    )
    if not args.live:
        # The sample board of the manifest stands in for the BVG API, so the
        # pictures are the same every time.
        import copy

        plugin = app.config["PLUGIN_REGISTRY"].get(PLUGIN)
        assert plugin is not None and plugin.server_module is not None
        sample = copy.deepcopy(_manifest()["data_schema"]["sample"])

        def show_sample(options: dict, settings: dict, *, ctx: dict) -> dict:
            del options, settings, ctx
            return copy.deepcopy(sample)

        plugin.server_module.fetch = show_sample

    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_port
    out = ROOT / "screenshots"
    out.mkdir(exist_ok=True)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            for size, (width, height) in SIZES.items():
                page = browser.new_page(viewport={"width": width, "height": height})
                query = (
                    f"plugin={PLUGIN}&size={size}&sample=1"
                    f"&locale={args.locale}&theme={args.theme}&style={args.style}"
                )
                response = page.goto(
                    f"http://127.0.0.1:{port}/_test/render?{query}", wait_until="networkidle"
                )
                if response is None or response.status != 200:
                    print(f"Tesserae could not draw {PLUGIN}: HTTP {response and response.status}")
                    print(
                        f"Is this repository under {source / 'plugins' / PLUGIN}?", file=sys.stderr
                    )
                    return 2
                page.evaluate(FONT_WAIT)
                page.wait_for_timeout(400)
                panel = page.query_selector(".panel") or page.query_selector("body")
                assert panel is not None
                dest = out / f"{size}.png"
                panel.screenshot(path=str(dest), animations="disabled")
                print(f"{dest.relative_to(ROOT)}: {dest.stat().st_size / 1024:.1f} KB")
                page.close()
            browser.close()
    finally:
        server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
