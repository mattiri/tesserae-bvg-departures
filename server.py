"""BVG departure board: live departures with delays for Berlin and Brandenburg.

Data comes from the community-run BVG API (https://v6.bvg.transport.rest),
which wraps the same realtime feed as the BVG app: scheduled time, predicted
time, delay and cancellations for every line at a stop. No API key.

``fetch()`` resolves the place named in the ``place`` option (a stop by name
or number, an address, or several stops), optionally adds the stops within
``radius`` metres, loads the departures of each in parallel and returns one
merged, filtered and sorted list. A line can come with a rule of its own in
the ``lines`` option: where it has to be going (``140 > S Musterberg``) or where
its route has to call (``S8 via Musterbrücke``). Upstream answers are
cached briefly in ``data_dir`` so a dashboard that re-renders doesn't hammer
the API.
"""

from __future__ import annotations

import concurrent.futures
import contextlib
import contextvars
import hashlib
import json
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

API_BASE = "https://v6.bvg.transport.rest"
USER_AGENT = "tesserae/0.1 (+bvg_departures)"
HTTP_TIMEOUT_S = 6
# A trip's route is a small request; when the API is in trouble it must not
# hold up the board for long.
TRIP_TIMEOUT_S = 3
# How long one board may spend on looking up where trips are going.
TRIP_BUDGET_S = 8

# How long an upstream answer is reused. Boards go stale quickly; the other
# kinds describe things that don't move.
BOARD_TTL_S = 60
LOOKUP_TTL_S = 7 * 24 * 3600
NEARBY_TTL_S = 12 * 3600
TRIP_TTL_S = 12 * 3600
SWEEP_EVERY_S = 3600
# A name that matched nothing is asked about again soon, in case it was a
# slip of the keyboard, but not on every single render.
MISS_TTL_S = 300
# When the API is down, a board this old is still better than an error.
STALE_OK_S = 6 * 3600

MAX_PLACES = 3
MAX_STOPS = 4
MAX_RESULTS = 100
MAX_DEPARTURES = 60
# How many trips are looked up, at most, to see which way a line is going.
MAX_TRIP_CHECKS = 16
# A departure that left moments ago may still be standing at the stop.
PAST_GRACE_S = 90

# Official line colours, "Farben Liniensignets" in the VBB handbook
# "Richtlinien Fahrgastinformation" (May 2022). Buses, trams and ferries have
# no colour of their own and use the product colour below.
LINE_COLOURS = {
    "S1": "#DA6BA2",
    "S15": "#DA6BA2",
    "S2": "#007734",
    "S25": "#007734",
    "S26": "#007734",
    "S3": "#0066AD",
    "S41": "#AD5937",
    "S42": "#CB6418",
    "S45": "#CD9C53",
    "S46": "#CD9C53",
    "S47": "#CD9C53",
    "S5": "#EB7405",
    "S7": "#816DA6",
    "S75": "#816DA6",
    "S8": "#66AA22",
    "S85": "#66AA22",
    "S9": "#992746",
    "U1": "#7DAD4C",
    "U2": "#DA421E",
    "U3": "#16683D",
    "U4": "#F0D722",
    "U5": "#7E5330",
    "U6": "#8C6DAB",
    "U7": "#009BD5",
    "U8": "#224F86",
    "U9": "#F3791D",
}
# The one line whose signet carries dark type.
LINE_TEXT_DARK = {"U4"}
PRODUCT = {
    "suburban": {"color": "#007734", "icon": "ph-train-simple"},
    "subway": {"color": "#224F86", "icon": "ph-subway"},
    "bus": {"color": "#992572", "icon": "ph-bus"},
    "tram": {"color": "#C8102E", "icon": "ph-tram"},
    "ferry": {"color": "#009BD5", "icon": "ph-boat"},
    "regional": {"color": "#C8102E", "icon": "ph-train-regional"},
    "express": {"color": "#1F1F1F", "icon": "ph-train"},
}
_FALLBACK_PRODUCT = PRODUCT["bus"]

# Fixed English sentences. client.js translates the ones it knows by matching
# the sentence, so they double as stable ids and must not be reworded casually.
MSG = {
    "NO_STOP": "Set a stop in the cell options.",
    "UNKNOWN_STOP": "No stop with this name was found. Check the spelling or use the stop's number.",
    "UNKNOWN_ID": "No stop has this number.",
    "NOT_A_STOP": "This place is not a stop. Name a stop, or set a radius to show the stops around it.",
    "NO_STOPS_NEARBY": "No stops were found within that radius.",
    "NO_STOP_FOR_LINE": "None of these lines has a stop within that radius.",
    "LINE_NOT_IN_RADIUS": "At least one of these lines has no stop within that radius.",
    "TOO_MANY_REQUESTS": "The BVG API is limiting requests right now. Try again in a minute.",
    "UNREACHABLE": "The BVG API can't be reached right now.",
    "BAD_REPLY": "The BVG API sent an unexpected answer.",
    "SOME_STOPS_FAILED": "Some stops could not be loaded.",
    "TRIPS_FAILED": "Where the trains and buses are going could not be checked right now.",
}
for _code in (500, 502, 503, 504):
    MSG[f"HTTP_{_code}"] = "The BVG API is not responding right now. Try again later."


class UpstreamError(Exception):
    """A failure the cell can explain. ``str(err)`` is a key or sentence in MSG."""


_ID_RE = re.compile(r"^(?:de:\d+:)?(\d{9})(?:::\d+)?$")
_HHMM_RE = re.compile(r"^(\d{1,2}):(\d{2})$")
# "S8 via Musterbrücke", "S8 über Musterbrücke"
_VIA_RE = re.compile(
    r"^\s*(?P<line>.+?)\s+(?:via|über|ueber)\s+(?P<station>.+?)\s*$", re.IGNORECASE
)


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


def _int(value: Any, default: int, lo: int, hi: int) -> int:
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, number))


def _slug(text: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "-", text.casefold()).strip("-")
    return out[:80] or "x"


def _clean(name: Any) -> str:
    """'S Buch (Berlin) [Am Sandhaus]' -> 'S Buch · Am Sandhaus'."""
    text = re.sub(r"\s*\(Berlin\)", "", str(name or ""))
    text = re.sub(r"\s*\[([^\]]+)\]", r" · \1", text)
    return re.sub(r"\s+", " ", text).strip()


def _station(name: Any) -> str:
    """The station a stop belongs to: 'S Buch/Röbellweg (Berlin)' -> 'S Buch'."""
    text = re.sub(r"\s*\(Berlin\)", "", str(name or ""))
    text = re.sub(r"\s*\[[^\]]+\]", "", text)
    # also the cleaned form, 'S Buch · Am Sandhaus'
    text = re.sub(r"\s*·.*$", "", text)
    return text.split("/")[0].strip()


def _norm_line(value: Any) -> str:
    """'bus 150' -> '150', 's 2' -> 'S2'."""
    text = str(value or "").strip().upper()
    text = re.sub(r"^(?:BUS|BAHN)\s*(?=\d)", "", text)
    text = re.sub(r"^([SU])\s+(\d)$", r"\1\2", text)
    return re.sub(r"\s+", "", text)


def _norm_text(value: Any) -> str:
    """For comparing names: lower case, no umlauts, ß as ss, letters and digits
    only. 'Südstern (Berlin)' -> 'sudstern berlin'."""
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9+]+", " ", text).strip()


def _is_postcode(word: str) -> bool:
    return len(word) == 5 and word.isdigit()


def _names_match(query: str, name: Any, loose: bool = False) -> bool:
    """Whether every word of ``query`` is a word of ``name``. The API answers
    a name it doesn't know with arbitrary stops, so this check is what keeps a
    misspelt name from putting another stop's departures on the wall. Words
    are matched whole: 'Buchh' must not pass because 'Buchholzweg' starts
    with it. For an address (``loose``) the postal code is left out: it is
    part of the query, not of the name."""
    words = _norm_text(query).split()
    if not words:
        return False
    haystack = set(_norm_text(name).split())
    for word in words:
        if len(word) < 2 or word in haystack:
            continue
        if loose and _is_postcode(word):
            continue
        # Hbf and Bhf stand for any name ending in "bahnhof".
        if word in ("hbf", "bhf") and any(other.endswith("bahnhof") for other in haystack):
            continue
        return False
    return True


def _same_place(query: Any, name: Any) -> bool:
    """Whether ``query`` and ``name`` are the same station, allowing for the
    API's abbreviations: 'Musterbrücke' is 'S+U Musterbrücke Bhf'."""
    words = _norm_text(query).split()
    if not words:
        return False
    haystack = _norm_text(name).split()
    for word in words:
        if len(word) < 2:
            continue
        found = any(
            other == word
            or (
                min(len(word), len(other)) >= 6
                and (word.startswith(other) or other.startswith(word))
            )
            for other in haystack
        )
        if not found:
            return False
    return True


def _epoch(iso: Any) -> float | None:
    if not isinstance(iso, str):
        return None
    try:
        return datetime.fromisoformat(iso).timestamp()
    except ValueError:
        return None


def _coords(item: dict[str, Any]) -> tuple[float | None, float | None]:
    # Stops carry their position under "location"; addresses and POIs have
    # it at the top level.
    nested = item.get("location")
    location = nested if isinstance(nested, dict) else item
    try:
        return float(location["latitude"]), float(location["longitude"])
    except (KeyError, TypeError, ValueError):
        return None, None


def _hhmm(value: Any) -> str:
    match = _HHMM_RE.match(str(value or "").strip())
    if not match:
        return ""
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        return ""
    return f"{hour:02d}:{minute:02d}"


def _station_of(stop: dict[str, Any]) -> str:
    """Station of a stop record. ``_nearby`` has it ready; a looked-up stop
    only has its cleaned name."""
    return str(stop.get("station") or _station(stop.get("name")))


def _lines_of(item: dict[str, Any]) -> list[str]:
    """The lines that call at a stop, as the API lists them with
    ``linesOfStops``, normalised the way line names in options are."""
    return sorted(
        {
            _norm_line(line.get("name"))
            for line in item.get("lines") or []
            if isinstance(line, dict) and line.get("name")
        }
    )


def _parse_rules(value: Any) -> list[dict[str, Any]]:
    """The ``lines`` option, one rule per line. A rule is a line number on
    its own, or one with where it has to be going, ``140 > S Musterberg``, where
    several destinations may be separated by ``|``, or one with a station its
    route has to call at, ``S8 via Musterbrücke``."""
    rules: list[dict[str, Any]] = []
    for part in re.split(r"[,;]+", str(value or "")):
        part = part.strip()
        if not part:
            continue
        via = _VIA_RE.match(part)
        if via:
            rules.append(
                {"line": _norm_line(via.group("line")), "to": [], "via": via.group("station")}
            )
            continue
        line, arrow, destinations = part.partition(">")
        rules.append(
            {
                "line": _norm_line(line),
                "to": [text.strip() for text in destinations.split("|") if text.strip()]
                if arrow
                else [],
                "via": "",
            }
        )
    return [rule for rule in rules if rule["line"]]


# ---------------------------------------------------------------------------
# disk cache and HTTP
# ---------------------------------------------------------------------------


def _cache_read(path: Path, ttl_s: float) -> dict[str, Any] | None:
    try:
        if time.time() - path.stat().st_mtime >= ttl_s:
            return None
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _cache_write(path: Path, payload: dict[str, Any]) -> None:
    # One temp file per thread: two renders of the same cell must not clobber
    # each other's half-written file.
    tmp = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink()


def _remember_miss(cache: Path, key: str = "UNKNOWN_STOP") -> None:
    """Keep a failed lookup for a little while (see MISS_TTL_S)."""
    _cache_write(cache, {"error": key})


def _lookup_read(cache: Path, fresh: bool) -> dict[str, Any] | None:
    """A cached lookup: a remembered miss raises, a find is returned."""
    if fresh:
        return None
    recent = _cache_read(cache, MISS_TTL_S)
    if recent is not None:
        if recent.get("error"):
            raise UpstreamError(str(recent["error"]))
        return recent
    found = _cache_read(cache, LOOKUP_TTL_S)
    # The file of a miss outlives the five minutes it is remembered for. It is
    # no find, and the API is asked again.
    if found is not None and found.get("error"):
        return None
    return found


def _get_json(path: str, timeout: float = HTTP_TIMEOUT_S) -> Any:
    """GET ``API_BASE + path`` and parse the JSON answer."""
    request = urllib.request.Request(
        API_BASE + path,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            # urllib does not decompress, so ask for plain text.
            "Accept-Encoding": "identity",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        if err.code == 429:
            raise UpstreamError("TOO_MANY_REQUESTS") from None
        raise UpstreamError(f"HTTP_{err.code}") from None
    except (urllib.error.URLError, OSError):
        raise UpstreamError("UNREACHABLE") from None
    except ValueError:
        raise UpstreamError("BAD_REPLY") from None


def _message(err: UpstreamError) -> str:
    key = str(err)
    if key in MSG:
        return MSG[key]
    if key.startswith("HTTP_"):
        return f"The BVG API answered with HTTP {key[5:]}."
    return MSG["BAD_REPLY"]


def _in_parallel(items: list[Any], work: Any) -> list[Any]:
    """``work`` for every item, a few at a time, in the order of ``items``.

    A worker thread starts with an empty context, so the caller's context is
    copied into each one. That is how the host's network rules, which it keeps
    in a context variable, hold for the requests made here."""
    if not items:
        return []
    # A context can be entered by one thread at a time only, so every item
    # gets a copy of its own, taken here where the caller's values are in force.
    contexts = [contextvars.copy_context() for _ in items]
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(items))) as pool:
        return list(
            pool.map(lambda pair: pair[0].run(work, pair[1]), zip(contexts, items, strict=True))
        )


# ---------------------------------------------------------------------------
# finding stops
# ---------------------------------------------------------------------------


def _stop_by_id(stop_id: str, data_dir: Path, fresh: bool) -> dict[str, Any]:
    cache = data_dir / f"stop_{stop_id}.json"
    hit = _lookup_read(cache, fresh)
    if hit is not None:
        return hit
    try:
        payload = _get_json(f"/stops/{stop_id}?linesOfStops=true")
    except UpstreamError as err:
        if str(err) == "HTTP_404":
            _remember_miss(cache, "UNKNOWN_ID")
            raise UpstreamError("UNKNOWN_ID") from None
        raise
    if not isinstance(payload, dict):
        raise UpstreamError("BAD_REPLY")
    lat, lon = _coords(payload)
    info = {
        "id": str(payload.get("id") or stop_id),
        "name": _clean(payload.get("name") or stop_id),
        "lat": lat,
        "lon": lon,
        "distance": None,
        "lines": _lines_of(payload),
    }
    _cache_write(cache, info)
    return info


def _search(query: str, kinds: str) -> list[dict[str, Any]]:
    """Stops (``kinds="stops"``) or any place (``"any"``) matching ``query``."""
    wanted = {"stops": "true", "addresses": "false", "poi": "false", "linesOfStops": "true"}
    if kinds == "any":
        wanted = {"stops": "false", "addresses": "true", "poi": "true"}
    query_string = urllib.parse.urlencode({"query": query, "results": 10, **wanted})
    payload = _get_json(f"/locations?{query_string}")
    if not isinstance(payload, list):
        return []
    return [item for item in payload if isinstance(item, dict)]


def _stop_by_name(query: str, data_dir: Path, fresh: bool) -> dict[str, Any]:
    """A stop by name. The caller accepts a place that is not a stop (an
    address or POI) as the centre of a radius search."""
    cache = data_dir / f"place_{_slug(query)}.json"
    hit = _lookup_read(cache, fresh)
    if hit is not None:
        return hit

    # The API lists the best-known match first ("Hauptbahnhof" gives Berlin
    # before Potsdam and Rostock), so the first stop that really carries the
    # name is the one asked for.
    for best in _search(query, "stops"):
        if not (
            best.get("type") == "stop" and best.get("id") and _names_match(query, best.get("name"))
        ):
            continue
        lat, lon = _coords(best)
        info = {
            "id": str(best["id"]),
            "name": _clean(best.get("name") or query),
            "lat": lat,
            "lon": lon,
            "distance": None,
            "lines": _lines_of(best),
        }
        _cache_write(cache, info)
        return info

    for item in _search(query, "any"):
        lat, lon = _coords(item)
        label = item.get("name") or item.get("address")
        if lat is not None and lon is not None and _names_match(query, label, loose=True):
            info = {
                "id": "",
                "name": _clean(label or query),
                "lat": lat,
                "lon": lon,
                "distance": None,
                "lines": [],
            }
            _cache_write(cache, info)
            return info
    _remember_miss(cache)
    raise UpstreamError("UNKNOWN_STOP")


def _resolve_place(query: str, data_dir: Path, fresh: bool) -> dict[str, Any]:
    """A stop by name or number, or a place to search around."""
    match = _ID_RE.match(query)
    if match:
        return _stop_by_id(match.group(1), data_dir, fresh)
    return _stop_by_name(query, data_dir, fresh)


def _nearby(
    lat: float, lon: float, radius: int, data_dir: Path, fresh: bool
) -> list[dict[str, Any]]:
    """Stops within ``radius`` metres of a point, nearest first, each with the
    lines that call there."""
    cache = data_dir / f"nearby_{lat:.5f}_{lon:.5f}_{radius}.json"
    hit = None if fresh else _cache_read(cache, NEARBY_TTL_S)
    # An answer kept by an earlier version of the widget has no lines.
    if hit is not None and all(
        isinstance(stop.get("lines"), list) for stop in hit.get("stops") or []
    ):
        return list(hit.get("stops") or [])
    query_string = urllib.parse.urlencode(
        {
            "latitude": f"{lat:.6f}",
            "longitude": f"{lon:.6f}",
            "distance": radius,
            "results": 60,
            "stops": "true",
            "poi": "false",
            "linesOfStops": "true",
        }
    )
    payload = _get_json(f"/locations/nearby?{query_string}")
    found: list[dict[str, Any]] = []
    for item in payload if isinstance(payload, list) else []:
        if not isinstance(item, dict) or item.get("type") != "stop" or not item.get("id"):
            continue
        distance = item.get("distance")
        if not isinstance(distance, (int, float)) or distance > radius:
            continue
        stop_lat, stop_lon = _coords(item)
        found.append(
            {
                "id": str(item["id"]),
                "name": _clean(item.get("name") or item["id"]),
                "station": _station(item.get("name")),
                "lat": stop_lat,
                "lon": stop_lon,
                "distance": round(distance),
                "lines": _lines_of(item),
            }
        )
    found.sort(key=lambda stop: stop["distance"])
    _cache_write(cache, {"stops": found})
    return found


def _choose_stops(
    place: str,
    radius: int,
    rules: list[dict[str, Any]],
    data_dir: Path,
    fresh: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str], bool]:
    """The stops the board is built from: the ones named in ``place``, and
    with a radius the ones around the first of them. Returns the stops, one
    stop in reserve for each line in case the nearest one doesn't go where
    the line's rule wants, the lines that have no stop in the radius, and
    whether ``place`` is an address rather than a stop."""
    stops: list[dict[str, Any]] = []
    seen: set[str] = set()
    centre: dict[str, Any] | None = None

    def add(found: dict[str, Any]) -> None:
        if not found["id"]:
            return
        if found["id"] not in seen:
            seen.add(found["id"])
            stops.append(found)

    # A comma may separate two stops or be part of an address, so each part
    # is read on its own first. Only when they are not all stops is the
    # whole entry read as one place.
    parts = [part.strip() for part in re.split(r"[,;]", place) if part.strip()]
    found_parts: list[dict[str, Any] | None] = []
    for part in parts[:MAX_PLACES]:
        try:
            found_parts.append(_resolve_place(part, data_dir, fresh))
        except UpstreamError:
            if len(parts) == 1:
                raise
            found_parts.append(None)
    if len(parts) > 1 and any(found is None or not found["id"] for found in found_parts):
        with contextlib.suppress(UpstreamError):
            found_parts = [_resolve_place(place, data_dir, fresh)]
    for found in found_parts:
        if found is None:
            continue
        if found["id"]:
            add(found)
        elif centre is None:
            centre = found

    wanted = list(dict.fromkeys(rule["line"] for rule in rules))
    further: list[dict[str, Any]] = []
    # Only a radius can leave a line without a stop; without one, the named
    # stops are simply asked for their departures.
    without_stop: list[str] = []
    named = len(stops)
    if radius > 0:
        anchor = stops[0] if stops else centre
        if anchor is not None and anchor.get("lat") is not None:
            near = _nearby(anchor["lat"], anchor["lon"], radius, data_dir, fresh)
            # A station's own board already lists its platforms and bus
            # stops, so those are skipped rather than fetched twice.
            stations = {_station_of(stop) for stop in stops}
            if wanted:
                # The nearest stop of each line that isn't on the board yet.
                # Which way the line goes from there isn't known until its
                # departures are loaded, so the next-nearest one is kept in
                # reserve.
                without_stop = []
                for line in wanted:
                    serving = [
                        near_stop for near_stop in near if line in near_stop.get("lines", [])
                    ]
                    # A stop already on the board is the nearest one for this
                    # line, or a named stop that serves it.
                    if not serving or _station_of(serving[0]) in stations:
                        if not serving:
                            without_stop.append(line)
                        continue
                    # Which way the line goes from there isn't known until its
                    # departures are loaded, so the next-nearest one is kept
                    # in reserve.
                    add(serving[0])
                    stations.add(_station_of(serving[0]))
                    further.extend(
                        [
                            near_stop
                            for near_stop in serving[1:]
                            if _station_of(near_stop) != _station_of(serving[0])
                        ][:1]
                    )
            else:
                for near_stop in near:
                    if _station_of(near_stop) in stations:
                        continue
                    add(near_stop)
                    stations.add(_station_of(near_stop))
                    if len(stops) >= MAX_STOPS:
                        break
    # The stops found in the radius are listed nearest first.
    stops[named:] = sorted(stops[named:], key=lambda stop: stop.get("distance") or 0)
    # Deduplicate the reserve, keeping its order, and cap what it may add.
    reserve: list[dict[str, Any]] = []
    for stop in further:
        if stop["id"] not in seen and all(stop["id"] != other["id"] for other in reserve):
            reserve.append(stop)
    return stops[:MAX_STOPS], reserve[:MAX_STOPS], without_stop, centre is not None


# ---------------------------------------------------------------------------
# departures
# ---------------------------------------------------------------------------


def _departures(
    stop: dict[str, Any], within: int, when: str, data_dir: Path, fresh: bool
) -> dict[str, Any]:
    """Departures of one stop: ``{"payload": ..., "stale": bool}``.

    ``when`` is a Berlin wall-clock time (``HH:MM``); empty means "from now".
    """
    key = f"dep_{stop['id']}_{within}" + (f"_{when.replace(':', '')}" if when else "")
    cache = data_dir / f"{key}.json"
    if not fresh:
        hit = _cache_read(cache, BOARD_TTL_S)
        if hit is not None:
            return {"payload": hit.get("payload"), "stale": False}
    path = f"/stops/{stop['id']}/departures?results={MAX_RESULTS}&duration={within}"
    if when:
        # A bare time is read as Berlin time today. A full date-time without
        # a zone would be read as UTC, which is not what the option means.
        path += f"&when={urllib.parse.quote(when)}"
    try:
        payload = _get_json(path)
        if not isinstance(payload, dict) or not isinstance(payload.get("departures"), list):
            raise UpstreamError("BAD_REPLY")
    except UpstreamError:
        old = _cache_read(cache, STALE_OK_S)
        if old is None:
            raise
        return {"payload": old.get("payload"), "stale": True}
    _cache_write(cache, {"fetched_at": time.time(), "payload": payload})
    return {"payload": payload, "stale": False}


def _records(stop: dict[str, Any], payload: Any, now_ts: float | None) -> list[dict[str, Any]]:
    """One record per departure of a stop, without any filtering by line."""
    out: list[dict[str, Any]] = []
    rows = payload.get("departures") if isinstance(payload, dict) else None
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        when, planned = row.get("when"), row.get("plannedWhen")
        iso = when if isinstance(when, str) else planned
        ts = _epoch(iso)
        if ts is None:
            continue
        # Drop what has left, but keep what may still be standing there.
        if now_ts is not None and ts < now_ts - PAST_GRACE_S:
            continue
        line = row.get("line") if isinstance(row.get("line"), dict) else {}
        name = str(line.get("name") or "?")
        product = str(line.get("product") or "bus")
        colour = LINE_COLOURS.get(name) or PRODUCT.get(product, _FALLBACK_PRODUCT)["color"]
        delay = row.get("delay")
        if isinstance(delay, bool) or not isinstance(delay, (int, float)):
            delay = None
        at = row.get("stop") if isinstance(row.get("stop"), dict) else {}
        stop_name = at.get("name") or stop.get("name") or ""
        out.append(
            {
                "line": name,
                "product": product,
                "color": colour,
                "text_color": "#111111" if name in LINE_TEXT_DARK else "#FFFFFF",
                "icon": PRODUCT.get(product, _FALLBACK_PRODUCT)["icon"],
                "dir": _clean(row.get("direction") or ""),
                "stop": _clean(stop_name),
                "station": _station(stop_name),
                "t": iso[11:16],
                "p": planned[11:16] if isinstance(planned, str) else "",
                "when": iso,
                "ts": ts,
                "delay": int(delay) if delay is not None else None,
                "cancel": bool(row.get("cancelled")) or when is None,
                "minutes": max(0, round((ts - now_ts) / 60)) if now_ts is not None else None,
                # Only for finding the trip's route; not sent to the cell.
                "_trip": str(row.get("tripId") or ""),
                "_stop_id": str(at.get("id") or stop.get("id") or ""),
            }
        )
    return out


def _sweep_trips(data_dir: Path) -> None:
    """Remove the routes that have outlived TRIP_TTL_S, at most once an hour,
    so that a board with a ``via`` rule doesn't collect files without end."""
    marker = data_dir / "trips_swept"
    try:
        if time.time() - marker.stat().st_mtime < SWEEP_EVERY_S:
            return
    except OSError:
        pass
    now = time.time()
    for path in data_dir.glob("trip_*.json*"):
        try:
            if now - path.stat().st_mtime >= TRIP_TTL_S:
                path.unlink()
        except OSError:
            continue
    with contextlib.suppress(OSError):
        marker.write_text(str(int(now)), encoding="utf-8")


def _trip_stops(trip_id: str, data_dir: Path, fresh: bool) -> list[dict[str, str]] | None:
    """The stops of one trip, in order: ``[{"id": ..., "station": ...}]``.
    None when the trip can't be looked up."""
    if not trip_id:
        return None
    cache = data_dir / f"trip_{_slug(trip_id)}.json"
    hit = None if fresh else _cache_read(cache, TRIP_TTL_S)
    if hit is not None:
        return list(hit.get("stops") or [])
    try:
        payload = _get_json(
            f"/trips/{urllib.parse.quote(trip_id, safe='')}?stopovers=true", TRIP_TIMEOUT_S
        )
    except UpstreamError:
        return None
    trip = payload.get("trip") if isinstance(payload, dict) else None
    if not isinstance(trip, dict):
        return None
    stops = []
    for stopover in trip.get("stopovers") or []:
        at = stopover.get("stop") if isinstance(stopover, dict) else None
        if isinstance(at, dict):
            stops.append({"id": str(at.get("id") or ""), "station": _station(at.get("name"))})
    _cache_write(cache, {"stops": stops})
    return stops


def _calls_after(stops: list[dict[str, str]], record: dict[str, Any], via: str) -> bool:
    """Whether a trip calls at ``via`` once it has left the stop of
    ``record``. A train that passed the station earlier on its route doesn't
    count: it isn't going there any more."""
    board = next(
        (
            index
            for index, stop in enumerate(stops)
            if (record["_stop_id"] and stop["id"] == record["_stop_id"])
            or (stop["station"] and stop["station"] == record["station"])
        ),
        None,
    )
    if board is None:
        return False
    return any(_same_place(via, stop["station"]) for stop in stops[board + 1 :])


def _via_rows(
    rows: list[dict[str, Any]],
    via: str,
    count: int,
    data_dir: Path,
    fresh: bool,
    deadline: float | None = None,
) -> tuple[list[dict[str, Any]], int, int]:
    """Of ``rows`` (in time order) those whose trip calls at ``via``. The
    trips are looked up a few at a time until enough are found, or until
    ``deadline`` (a ``time.monotonic()`` reading) passes. Returns the rows,
    how many trips were checked and how many of those couldn't be."""
    found: list[dict[str, Any]] = []
    checked = failed = 0
    index = 0
    while index < len(rows) and checked < MAX_TRIP_CHECKS:
        if deadline is not None and time.monotonic() > deadline:
            break
        batch = rows[index : index + 4]
        index += 4
        routes = _in_parallel(batch, lambda row: _trip_stops(row["_trip"], data_dir, fresh))
        for row, stops in zip(batch, routes, strict=True):
            checked += 1
            if stops is None:
                failed += 1
            elif _calls_after(stops, row, via):
                found.append(row)
        if len(found) >= count + 2:
            break
    return found, checked, failed


def _apply_rules(
    records: list[dict[str, Any]],
    rules: list[dict[str, Any]],
    want_dir: str,
    count: int,
    data_dir: Path,
    fresh: bool,
    deadline: float | None = None,
) -> tuple[list[dict[str, Any]], set[str], str]:
    """The records that pass their line's rule, or the direction where there
    are no rules. Each record belongs to the first rule for its line. Returns
    the records, the lines that kept at least one departure, and a note if
    routes couldn't be checked."""
    if not rules:
        if want_dir:
            records = [row for row in records if want_dir in row["dir"].casefold()]
        return records, set(), ""
    out: list[dict[str, Any]] = []
    kept: set[str] = set()
    note = ""
    by_line: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        by_line.setdefault(_norm_line(record["line"]), []).append(record)
    for rule in rules:
        rows = sorted(by_line.get(rule["line"], []), key=lambda row: row["ts"])
        if rule["via"]:
            # Not one trip could be checked, or none of those checked could be:
            # the line is missing from the board for that reason, which is
            # said, instead of looking like it doesn't run.
            candidates = len(rows)
            rows, checked, failed = _via_rows(rows, rule["via"], count, data_dir, fresh, deadline)
            if candidates and checked == failed:
                note = "TRIPS_FAILED"
            for row in rows:
                row["via"] = _clean(rule["via"])
        else:
            targets = rule["to"] or ([want_dir] if want_dir else [])
            if targets:
                rows = [
                    row
                    for row in rows
                    if any(target.casefold() in row["dir"].casefold() for target in targets)
                ]
        if rows:
            kept.add(rule["line"])
        out.extend(rows)
    return out, kept, note


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------


def _wall_clock(stamp: float, boards: list[dict[str, Any]]) -> str:
    """HH:MM of ``stamp`` in the zone the API reports its times in."""
    for board in boards:
        for row in (board.get("payload") or {}).get("departures") or []:
            iso = row.get("plannedWhen") if isinstance(row, dict) else None
            if isinstance(iso, str):
                match = re.search(r"([+-])(\d{2}):(\d{2})$", iso)
                offset = 0
                if match:
                    offset = (int(match.group(2)) * 60 + int(match.group(3))) * 60
                    if match.group(1) == "-":
                        offset = -offset
                return datetime.fromtimestamp(stamp + offset, tz=UTC).strftime("%H:%M")
    return ""


def _fetch(options: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    place = str(options.get("place") or "").strip()
    if not place:
        return {"error": MSG["NO_STOP"]}
    radius = _int(options.get("radius"), 0, 0, 5000)
    within = _int(options.get("within"), 120, 15, 1440)
    from_txt = _hhmm(options.get("from"))
    rules = _parse_rules(options.get("lines"))
    want_dir = str(options.get("direction") or "").strip().casefold()
    count = _int(options.get("count"), 3, 1, 6)

    data_dir = Path(ctx.get("data_dir") or ".")
    data_dir.mkdir(parents=True, exist_ok=True)
    fresh = bool(ctx.get("fresh"))
    _sweep_trips(data_dir)
    # Looking up where trips are going must not hold up the board for long.
    deadline = time.monotonic() + TRIP_BUDGET_S

    # 1. The stops the board is built from.
    stops, reserve, without_stop, is_place = _choose_stops(place, radius, rules, data_dir, fresh)
    if not stops:
        if radius > 0:
            raise UpstreamError("NO_STOP_FOR_LINE" if rules else "NO_STOPS_NEARBY")
        raise UpstreamError("NOT_A_STOP" if is_place else "UNKNOWN_STOP")

    # 2. Departures of every stop, fetched in parallel to stay inside the
    #    composer's per-widget time budget.
    def load(stop: dict[str, Any], when: str = "") -> dict[str, Any]:
        try:
            return _departures(stop, within, when, data_dir, fresh)
        except UpstreamError as err:
            return {"error": err}

    def load_all(which: list[dict[str, Any]], when: str = "") -> list[dict[str, Any]]:
        return _in_parallel(which, lambda stop: load(stop, when))

    boards = load_all(stops)

    # 3. "from HH:MM": load again starting at that time while it is still
    #    ahead today. Once it has passed, the board simply starts from now.
    now_ts: float | None = None
    for board in boards:
        stamp = (board.get("payload") or {}).get("realtimeDataUpdatedAt")
        if isinstance(stamp, (int, float)) and (now_ts is None or stamp > now_ts):
            now_ts = float(stamp)
    clock = _wall_clock(now_ts, boards) if now_ts is not None else ""
    from_active = False
    if from_txt and clock and from_txt > clock:
        boards = load_all(stops, from_txt)
        from_active = True

    def merge() -> list[dict[str, Any]]:
        """Every departure of every stop so far, one record per trip."""
        merged: list[dict[str, Any]] = []
        seen_trips: set[tuple[Any, ...]] = set()
        for stop, board in zip(stops, boards, strict=True):
            payload = board.get("payload") or {}
            for record in _records(stop, payload, now_ts):
                # One trip shows up once per platform it serves, so those fold
                # together. At a board of several stations the same trip at
                # another station is another walk and stays on the list.
                key = (
                    record["when"],
                    record["line"],
                    record["dir"],
                    record["station"] if len(stops) > 1 else "",
                )
                if key in seen_trips:
                    continue
                seen_trips.add(key)
                record["distance"] = stop.get("distance")
                merged.append(record)
        return merged

    departures, kept, note = _apply_rules(
        merge(), rules, want_dir, count, data_dir, fresh, deadline
    )

    # 4. A line whose nearest stop only runs the other way gets the
    #    next-nearest one, as long as there is one in reserve.
    for _attempt in range(len(reserve)):
        missing = [rule["line"] for rule in rules if rule["line"] not in kept]
        if not missing:
            break
        spare = [stop for stop in reserve if any(line in stop.get("lines", []) for line in missing)]
        if not spare or len(stops) >= MAX_STOPS:
            break
        more = spare[: MAX_STOPS - len(stops)]
        stops.extend(more)
        reserve = [stop for stop in reserve if stop not in more]
        boards.extend(load_all(more, from_txt if from_active else ""))
        departures, kept, note = _apply_rules(
            merge(), rules, want_dir, count, data_dir, fresh, deadline
        )

    failed = [board for board in boards if board.get("error")]
    if failed and len(failed) == len(boards):
        raise failed[0]["error"]

    departures.sort(key=lambda row: row["ts"])
    departures = departures[:MAX_DEPARTURES]

    names: list[str] = []
    for stop in stops:
        station = _station_of(stop)
        if station and station not in names:
            names.append(station)
    if len(names) == 1:
        title = names[0]
    elif names:
        title = " · ".join(names[:2]) + (f" +{len(names) - 2}" if len(names) > 2 else "")
    else:
        title = ""
    title = str(options.get("title") or "").strip() or title

    next_row = next(
        (row for row in departures if not row["cancel"]), departures[0] if departures else None
    )
    notes = []
    if failed:
        notes.append("SOME_STOPS_FAILED")
    if without_stop:
        notes.append("LINE_NOT_IN_RADIUS")
    if note:
        notes.append(note)

    return {
        "title": title,
        # Whether the title is the operator's own word rather than a stop name.
        "title_custom": bool(str(options.get("title") or "").strip()),
        "stops": [{"name": _station_of(stop), "distance": stop.get("distance")} for stop in stops],
        "lines": sorted({row["line"] for row in departures}),
        "now": clock,
        "stamp": int(now_ts) if now_ts is not None else None,
        "age_s": max(0, int(time.time() - now_ts)) if now_ts is not None else None,
        "from": from_txt,
        "from_active": from_active,
        # Whether any shown departure carries a realtime prediction.
        "live": any(row["delay"] is not None or row["cancel"] for row in departures),
        "stale": any(board.get("stale") for board in boards),
        # The notes as keys, for the widget's own words for them; "note" is
        # the same in English, for as long as a board is read without them.
        "notes": notes,
        "note": " ".join(MSG[key] for key in notes),
        "departures": [
            {key: value for key, value in row.items() if not key.startswith("_")}
            for row in departures
        ],
        "next_line": next_row["line"] if next_row else "",
        "next_time": next_row["t"] if next_row else "",
        # Delay in minutes; 0 when on time, None when there is no prediction.
        "next_delay": (
            round(next_row["delay"] / 60) if next_row and next_row["delay"] is not None else None
        ),
    }


def _board_key(options: dict[str, Any]) -> str:
    """Identifies the board a cell asks for, without the options that don't
    change it."""
    data = {
        name: str(options.get(name) or "").strip()
        for name in ("place", "lines", "direction", "from", "title")
    }
    for name, default, lo, hi in (
        ("radius", 0, 0, 5000),
        ("within", 120, 15, 1440),
        ("count", 3, 1, 6),
    ):
        data[name] = _int(options.get(name), default, lo, hi)
    return hashlib.sha1(json.dumps(data, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def fetch(
    options: dict[str, Any], settings: dict[str, Any], *, ctx: dict[str, Any]
) -> dict[str, Any]:
    """Departures for this cell. Returns ``{"error": "..."}`` instead of raising."""
    del settings
    try:
        data_dir = Path(ctx.get("data_dir") or ".")
        data_dir.mkdir(parents=True, exist_ok=True)
        cache = data_dir / f"board_{_board_key(options)}.json"
        if not ctx.get("fresh"):
            hit = _cache_read(cache, BOARD_TTL_S)
            if hit is not None and isinstance(hit.get("result"), dict):
                return hit["result"]
        result = _fetch(options, ctx)
        # An outdated board is not stored: written anew, it would count as
        # fresh for another STALE_OK_S each time the API is down.
        if "error" not in result and not result.get("stale"):
            _cache_write(cache, {"result": result})
        return result
    except UpstreamError as err:
        # The API is down: the last board of this cell is still better than
        # an error, for as long as its departures are served (STALE_OK_S).
        old = _cache_read(cache, STALE_OK_S)
        if isinstance(old, dict) and isinstance(old.get("result"), dict):
            return {**old["result"], "stale": True}
        return {"error": _message(err)}
    except Exception as err:  # never raise: the cell shows the text
        return {"error": f"Couldn't load departures right now ({type(err).__name__}: {err})."}
