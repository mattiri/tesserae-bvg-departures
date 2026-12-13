"""Checks that need a Tesserae checkout: the widget renders at every size while
a stand-in answers for the BVG API (no network), and the widget keeps to the
host's contracts (manifest schema, languages).

Run from a Tesserae checkout with this repository under plugins/bvg_departures:

    .venv/bin/python -m pytest plugins/bvg_departures/tests/test_smoke.py -q
"""

from __future__ import annotations

import importlib.util
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest.mock import patch

import jsonschema
import pytest
from flask.testing import FlaskClient

_PLUGIN = Path(__file__).resolve().parents[1]
_manifest = json.loads((_PLUGIN / "plugin.json").read_text(encoding="utf-8"))
_ID = "bvg_departures"
_STOP = {
    "type": "stop",
    "id": "900900005",
    "name": "S Musterwald (Berlin)",
    "location": {"latitude": 52.52, "longitude": 13.40},
    "lines": [{"name": "S8"}],
}


def _iso(minutes: float) -> str:
    zone = timezone(timedelta(hours=1))
    stamp = datetime.now(zone) + timedelta(minutes=minutes)
    return stamp.strftime("%Y-%m-%dT%H:%M:%S+01:00")


def _departure(
    line: str, product: str, direction: str, at: float, delay: int | None = None
) -> dict:
    return {
        "tripId": f"{line}|{direction}|{at}",
        "when": _iso(at + (delay or 0) / 60),
        "plannedWhen": _iso(at),
        "delay": delay,
        "cancelled": False,
        "direction": direction,
        "stop": {"id": _STOP["id"], "name": _STOP["name"]},
        "line": {"name": line, "product": product},
    }


def _payload() -> dict:
    """A board a few minutes ahead: the S8 in two directions, a late bus."""
    return {
        "departures": [
            _departure("S8", "suburban", "S Musterhain", 4),
            _departure("142", "bus", "Hauptplatz", 6, delay=120),
            _departure("S8", "suburban", "S Mustersee", 9),
            _departure("S8", "suburban", "S Musterhain", 14),
        ],
        "realtimeDataUpdatedAt": int(time.time()),
    }


class _Response:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False


def _answer(url: str | object, *_args: object, **_kwargs: object) -> _Response:
    """Stands in for urllib.request.urlopen."""
    text = str(getattr(url, "full_url", url))
    if "/departures?" in text:
        payload: Any = _payload()
    elif "/locations?" in text:
        payload = [_STOP]
    else:
        payload = _STOP
    return _Response(json.dumps(payload).encode("utf-8"))


@pytest.fixture(scope="module")
def server() -> Any:
    spec = importlib.util.spec_from_file_location("bvg_departures_server", _PLUGIN / "server.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ------------------------------------------------------------------ rendering


@pytest.mark.parametrize("size", ["xs", "sm", "md", "lg"])
@pytest.mark.parametrize("locale", ["en", "de"])
def test_widget_renders(client: FlaskClient, size: str, locale: str) -> None:
    with patch("urllib.request.urlopen", side_effect=_answer):
        response = client.get(f"/_test/render?plugin={_ID}&size={size}&locale={locale}")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert f'data-plugin="{_ID}"' in body


def test_fetch_finds_the_stop_and_its_departures(tmp_path: Path, server: Any) -> None:
    with patch("urllib.request.urlopen", side_effect=_answer):
        board = server.fetch(
            {"place": "S Musterwald", "lines": "S8, 142"},
            {},
            ctx={"data_dir": str(tmp_path), "fresh": True},
        )
    assert board["title"] == "S Musterwald"
    assert [row["line"] for row in board["departures"]] == ["S8", "142", "S8", "S8"]
    late = board["departures"][1]
    assert late["delay"] == 120 and late["p"] != late["t"]
    assert board["next_line"] == "S8"


# ------------------------------------------------------------ host contracts


def test_manifest_validates_against_the_host_schema(app: Any) -> None:
    schema = json.loads(Path(app.config["PLUGIN_SCHEMA"]).read_text(encoding="utf-8"))
    jsonschema.validate(_manifest, schema)


def test_languages_are_complete_and_english_comes_first() -> None:
    locales = _manifest["locales"]
    assert locales[0] == "en"
    shipped = sorted(path.stem for path in (_PLUGIN / "strings").glob("*.json"))
    assert sorted(locales) == shipped
    english = json.loads((_PLUGIN / "strings" / "en.json").read_text(encoding="utf-8"))
    assert english and all(value.strip() for value in english.values())
    for locale in locales:
        texts = json.loads((_PLUGIN / "strings" / f"{locale}.json").read_text(encoding="utf-8"))
        assert not [key for key in english if key not in texts], locale
        assert not [key for key, value in texts.items() if not str(value).strip()], locale


def test_the_texts_client_js_falls_back_to_are_the_english_texts() -> None:
    """A literal ``t(key, fallback)`` in client.js must agree with en.json, so
    that a missing translation reads the same as the English board."""
    english = json.loads((_PLUGIN / "strings" / "en.json").read_text(encoding="utf-8"))
    code = (_PLUGIN / "client.js").read_text(encoding="utf-8")
    calls = re.findall(r'\bt\("([a-z_]+)",\s*(?:"((?:[^"\\]|\\.)*)"|\'((?:[^\'\\]|\\.)*)\')', code)
    assert calls
    for key, double, single in calls:
        assert key in english, key
        assert (double or single) == english[key], key
