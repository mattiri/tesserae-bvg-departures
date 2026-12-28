"""bvg_departures/server.py against a stand-in for the BVG API.

No network: the module's ``_get_json`` is replaced by a function that answers
the requests the widget makes, from a small timetable written a few minutes
around a fixed clock. The places are the ones around a made-up street in
Berlin: a few stops of a bus and two S-Bahn stations. Every place in it is made up.

Run with ``python3 tests/test_server.py`` or ``pytest tests/test_server.py``.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import re
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

_SERVER = Path(__file__).resolve().parents[1] / "server.py"

NOW = datetime(2026, 12, 9, 13, 30, tzinfo=timezone(timedelta(hours=1)))

PLAZA = "900900001"
PLAZA_NORTH = "900900002"
PLAZA_SOUTH = "900900003"
MUSTERBERG = "900900004"
MUSTERWALD = "900900005"
NORTH_EXIT = "900900006"
OLD_MILL_WAY = "900900007"
WEST_STREET = "900900008"
OLD_MILL_STOP = "900900009"
BRIDGE = "900900010"

# stop number -> (name, lines that call there)
STOPS = {
    PLAZA: ("Am Musterplatz (Berlin)", ["140"]),
    PLAZA_NORTH: ("Musterplatz Nord (Berlin)", ["140"]),
    PLAZA_SOUTH: ("Musterplatz Süd (Berlin)", ["140"]),
    MUSTERBERG: ("S Musterberg (Berlin)", ["S8", "140", "RB27"]),
    MUSTERWALD: ("S Musterwald (Berlin)", ["S8", "S8", "S8", "142", "158"]),
    NORTH_EXIT: ("S Musterwald (Berlin) [Nordausgang]", ["142", "158"]),
    OLD_MILL_WAY: ("S Musterwald/Alte Mühle (Berlin)", ["259"]),
    WEST_STREET: ("Weststraße (Berlin)", ["142", "158"]),
    OLD_MILL_STOP: ("Alte Mühle (Berlin)", ["259", "353"]),
    # Stations the trips of the S8 run through.
    BRIDGE: ("S+U Musterbrücke Bhf (Berlin)", ["S8", "S1"]),
    "900900011": ("S Mustersee (Berlin)", ["S8"]),
    "900900012": ("S Mustergrund", ["S8"]),
    "900900013": ("S Musterhain", ["S8"]),
    "900003201": ("S+U Berlin Hauptbahnhof (Berlin)", ["S8", "S3", "S5"]),
    "900230999": ("S Potsdam Hauptbahnhof", ["S8"]),
    "900550002": ("Rostock, Hauptbahnhof", ["S8"]),
}

# Stops within a radius of two points: (id, metres). The first list is
# around the address, the second around S Musterwald.
AROUND_THE_ADDRESS = [
    (PLAZA, 157),
    (PLAZA_NORTH, 235),
    (PLAZA_SOUTH, 304),
    (MUSTERBERG, 901),
    (MUSTERWALD, 1980),
]
AROUND_MUSTERWALD = [
    (MUSTERWALD, 0),
    (OLD_MILL_WAY, 201),
    (NORTH_EXIT, 216),
    (WEST_STREET, 349),
    (OLD_MILL_STOP, 584),
]

S8 = ("S8", "suburban")
BUS142 = ("142", "bus")
BUS140 = ("140", "bus")

# Trips of the S8 from S Musterberg, as the stops they run through in order. Two
# of them call at Musterbrücke after Musterberg, two passed it before.
T_LAKE = "1|928|25|86|9122026"
T_HAIN = "1|572|25|86|9122026"
T_MEADOW = "1|587|31|86|9122026"
T_FOREST = "1|920|23|86|9122026"
TRIPS = {
    T_LAKE: [MUSTERWALD, MUSTERBERG, BRIDGE, "900900011"],
    T_HAIN: ["900900012", BRIDGE, MUSTERBERG, MUSTERWALD, "900900013"],
    T_MEADOW: ["900900013", MUSTERWALD, MUSTERBERG, BRIDGE, "900900012"],
    T_FOREST: ["900900011", BRIDGE, MUSTERBERG, MUSTERWALD],
}


def _iso(minutes: float) -> str:
    return (NOW + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S+01:00")


def _dep(
    line: str,
    product: str,
    direction: str,
    at: float,
    delay: int | None = None,
    cancel: bool = False,
    stop: str = MUSTERWALD,
    trip: str = "",
) -> dict[str, Any]:
    """A departure ``at`` minutes from NOW. ``delay`` is in seconds; a
    cancelled run has no predicted time."""
    planned = _iso(at)
    when = None if cancel else _iso(at + (delay or 0) / 60)
    return {
        "tripId": trip or f"{line}|{direction}|{at}|{stop}",
        "when": when,
        "plannedWhen": planned,
        "delay": None if cancel or delay is None else delay,
        "cancelled": cancel,
        "direction": direction,
        "stop": {"id": stop, "name": STOPS[stop][0]},
        "line": {"name": line, "product": product},
    }


S_BUCH_BOARD = [
    # Long gone, and only just gone: the first is dropped, the second kept.
    _dep(*S8, "S Musterhain", -5),
    _dep(*S8, "S Musterhain", -1),
    # Two directions of one line in the same minute are two departures.
    _dep(*S8, "S Musterhain", 10),
    _dep(*S8, "S Mustersee", 10),
    # The same trip, listed again at the station's other platform.
    _dep(*S8, "S Musterhain", 10, stop=NORTH_EXIT, trip="S8|S Musterhain|10|dup"),
    _dep(*S8, "S Mustergrund", 20),
    _dep(*S8, "S Musterhain", 30),
    _dep(*S8, "S Mustersee", 30),
    _dep(*S8, "S Musterhain", 40),
    _dep(*S8, "S Musterhain", 50),
    _dep(*BUS142, "Hauptplatz", 5, delay=120),
    _dep(*BUS142, "Hauptplatz", 35),
    _dep(*BUS142, "S Musterwald", 15, stop=NORTH_EXIT),
    _dep(*BUS142, "Musterfeld Nordplatz", 25, cancel=True),
    # Another line the "lines" option filters out.
    _dep("S42", "suburban", "Ringbahn S42", 3),
]

BOARDS = {
    MUSTERWALD: S_BUCH_BOARD,
    NORTH_EXIT: S_BUCH_BOARD,
    WEST_STREET: [_dep(*BUS142, "S Musterwald", 7, stop=WEST_STREET)],
    # The 140 from the address only goes one way here.
    PLAZA: [_dep(*BUS140, "S Musterberg via Nordweg", at, stop=PLAZA) for at in (4, 14, 24)],
    # At the next stop it runs both ways.
    PLAZA_NORTH: [
        _dep(*BUS140, "S Musterberg via Nordweg", 6, stop=PLAZA_NORTH),
        _dep(*BUS140, "Musterfeld, Hofstraße", 9, stop=PLAZA_NORTH),
        _dep(*BUS140, "Musterfeld, Hofstraße", 19, stop=PLAZA_NORTH),
    ],
    PLAZA_SOUTH: [_dep(*BUS140, "S Musterberg via Nordweg", 8, stop=PLAZA_SOUTH)],
    MUSTERBERG: [
        _dep(*BUS140, "Musterfeld, Hofstraße", 3, stop=MUSTERBERG),
        _dep(*S8, "S Mustersee (Berlin)", 5, stop=MUSTERBERG, trip=T_LAKE),
        _dep(*S8, "S Musterhain", 7, stop=MUSTERBERG, trip=T_HAIN),
        _dep(*S8, "S Mustergrund", 15, stop=MUSTERBERG, trip=T_MEADOW),
        _dep(*S8, "S Musterwald (Berlin)", 20, stop=MUSTERBERG, trip=T_FOREST),
    ],
}


class UpstreamError(Exception):
    """Fallback for ``FakeApi.error``; ``_load`` installs the real class."""


class FakeApi:
    """Answers the paths server.py builds and counts the requests.
    ``error`` is the server module's own UpstreamError class, so the module's
    handlers recognise what the stand-in raises."""

    def __init__(self, error: type[Exception] | None = None) -> None:
        self.calls: list[str] = []
        self.down = False
        self.error = error or UpstreamError

    def __call__(self, path: str, *_args: Any, **_kwargs: Any) -> Any:
        self.calls.append(path)
        if self.down:
            raise self.error("HTTP_503")
        parts = urlsplit(path)
        query = parse_qs(parts.query)
        if parts.path == "/locations":
            return _search(query["query"][0], query.get("stops") == ["true"])
        if parts.path == "/locations/nearby":
            # North of the lake lies the address the board is built around.
            around = (
                AROUND_THE_ADDRESS if float(query["latitude"][0]) < 52.53 else AROUND_MUSTERWALD
            )
            return [
                _stop(stop_id, metres)
                for stop_id, metres in around
                if metres <= int(query["distance"][0])
            ]
        info = re.fullmatch(r"/stops/(\d{9})", parts.path)
        if info:
            if info.group(1) not in STOPS:
                raise self.error("HTTP_404")
            return _stop(info.group(1))
        board = re.fullmatch(r"/stops/(\d{9})/departures", parts.path)
        if board and board.group(1) in STOPS:
            rows = list(BOARDS.get(board.group(1), []))
            when = query.get("when", [""])[0]
            if when:
                # A bare time is Berlin time today.
                rows = [row for row in rows if row["plannedWhen"][11:16] >= when]
            return {"departures": rows, "realtimeDataUpdatedAt": int(NOW.timestamp())}
        trip = re.fullmatch(r"/trips/(.+)", parts.path)
        if trip:
            stops = TRIPS.get(unquote(trip.group(1)))
            if stops is None:
                raise self.error("HTTP_404")
            return {
                "trip": {
                    "stopovers": [{"stop": _stop(stop_id)} for stop_id in stops],
                }
            }
        raise AssertionError(f"unexpected request {path}")


def _stop(stop_id: str, metres: int | None = None) -> dict[str, Any]:
    name, lines = STOPS[stop_id]
    stop: dict[str, Any] = {
        "type": "stop",
        "id": stop_id,
        "name": name,
        "location": {"latitude": 52.6363, "longitude": 13.492368},
        "lines": [{"name": line} for line in lines],
    }
    if metres is not None:
        stop["distance"] = metres
    return stop


def _search(text: str, stops_only: bool) -> list[dict[str, Any]]:
    key = " ".join(text.casefold().split())

    if "hauptbahnhof" in key:
        # The API's own order: the best-known match first.
        return [_stop("900003201"), _stop("900230999"), _stop("900550002")]
    if "musterweg" in key:
        if stops_only:
            # Asked for a street, the API answers with stops that merely sound like it.
            return [_stop(MUSTERWALD), _stop(OLD_MILL_WAY)]
        return [
            # An address: no stop, its position at the top level, and the
            # postal code is in the query but not in the name.
            {
                "type": "location",
                "id": "990000072",
                "latitude": 52.52,
                "longitude": 13.40,
                "name": "Musterweg 18, Berlin",
            }
        ]
    # casefold() turns the ß into ss.
    if "weststr" in key:
        return [_stop(WEST_STREET)]
    if "beispielallee" in key:
        if stops_only:
            return []
        return [
            # Another address, this time a point of interest.
            {
                "type": "location",
                "id": "990000694",
                "latitude": 52.53,
                "longitude": 13.41,
                "name": "Beispielallee 5, 12345 Berlin",
                "poi": True,
            }
        ]
    if "musterberg" in key:
        return [_stop(MUSTERBERG)]
    if "musterwaldh" in key:
        # Asked about a misspelt name, the API answers with other stops.
        return [_stop(MUSTERWALD), _stop(WEST_STREET)]
    if "musterwald" in key:
        return [_stop(MUSTERWALD), _stop(WEST_STREET)]
    return [
        {
            "type": "location",
            "id": "980122666",
            "latitude": 52.5,
            "longitude": 13.4,
            "name": "Nirgendwo Berlin",
        }
    ]


def _load() -> tuple[Any, FakeApi]:
    """A fresh copy of server.py wired to the stand-in API."""
    spec = importlib.util.spec_from_file_location("bvg_server_under_test", _SERVER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    api = FakeApi(module.UpstreamError)
    module._get_json = api
    return module, api


def _fetch(
    options: dict[str, Any],
    api: FakeApi | None = None,
    data_dir: Path | None = None,
    fresh: bool = True,
) -> dict[str, Any]:
    module, _own_api = _load()
    if api is not None:
        api.error = module.UpstreamError
        module._get_json = api
    ctx = {"data_dir": str(data_dir or Path(tempfile.mkdtemp(prefix="bvg-"))), "fresh": fresh}
    return module.fetch(options, {}, ctx=ctx)


def _times(result: dict[str, Any]) -> list[tuple[str, str, str]]:
    return [(row["line"], row["dir"], row["t"]) for row in result.get("departures", [])]


# A made-up address, so that no real one is needed for the tests.
ADDRESS = "Musterweg 18, 12345 Berlin"


# ---------------------------------------------------------------- finding stops


def test_first_real_match_wins_over_the_rest_of_the_list() -> None:
    module, _ = _load()
    found = module._stop_by_name("Hauptbahnhof", Path(tempfile.mkdtemp()), False)
    assert found["id"] == "900003201" and found["name"] == "S+U Berlin Hauptbahnhof"
    assert "S8" in found["lines"]


def test_misspelt_name_is_not_answered_with_another_stop() -> None:
    module, api = _load()
    data_dir = Path(tempfile.mkdtemp())
    try:
        module._stop_by_name("S Musterwaldh", data_dir, False)
        raise AssertionError("a misspelt name must not resolve")
    except module.UpstreamError as err:
        assert str(err) == "UNKNOWN_STOP"
    # The miss is remembered, so it isn't asked of the API on every render.
    before = len(api.calls)
    with contextlib.suppress(module.UpstreamError):
        module._stop_by_name("S Musterwaldh", data_dir, False)
    assert len(api.calls) == before


def test_an_address_is_found_with_its_postal_code() -> None:
    module, _ = _load()
    place = module._stop_by_name(ADDRESS, Path(tempfile.mkdtemp()), False)
    assert place["id"] == "" and place["lat"] == 52.52
    assert place["name"] == "Musterweg 18, Berlin"


def test_stop_by_number_and_by_gtfs_style_id() -> None:
    result = _fetch({"place": "de:11000:900900005", "lines": "S8"})
    assert result["title"] == "S Musterwald"
    assert {row["line"] for row in result["departures"]} == {"S8"}


def test_unknown_number_and_name_say_so() -> None:
    assert "No stop has this number." in _fetch({"place": "900999999"})["error"]
    assert "No stop with this name" in _fetch({"place": "S Musterwaldh"})["error"]


def test_a_place_that_is_no_stop_needs_a_radius() -> None:
    error = _fetch({"place": ADDRESS})["error"]
    assert "This place is not a stop" in error


# ---------------------------------------------------------------- line rules


def test_rule_reading() -> None:
    module, _ = _load()
    rules = module._parse_rules(
        "140 > S Musterberg, s 8 via Musterbrücke;U8;bus 142>Hauptplatz|Musterfeld Nordplatz"
    )
    assert rules == [
        {"line": "140", "to": ["S Musterberg"], "via": ""},
        {"line": "S8", "to": [], "via": "Musterbrücke"},
        {"line": "U8", "to": [], "via": ""},
        {"line": "142", "to": ["Hauptplatz", "Musterfeld Nordplatz"], "via": ""},
    ]
    assert module._parse_rules("  ") == []


def test_lines_option_takes_every_way_of_writing_a_line() -> None:
    for lines in ("142, S8", "bus 142; s 8", "S8,BUS142"):
        found = {
            row["line"] for row in _fetch({"place": "S Musterwald", "lines": lines})["departures"]
        }
        assert found == {"142", "S8"}, lines
    only = {row["line"] for row in _fetch({"place": "S Musterwald"})["departures"]}
    assert only == {"142", "S8", "S42"}


def test_a_line_may_say_where_it_has_to_be_going() -> None:
    rows = _fetch({"place": "S Musterwald", "lines": "S8 > Mustersee"})["departures"]
    assert {row["dir"] for row in rows} == {"S Mustersee"}
    # Several destinations, any of them.
    rows = _fetch({"place": "S Musterwald", "lines": "S8 > Mustersee|Musterhain"})["departures"]
    assert {row["dir"] for row in rows} == {"S Mustersee", "S Musterhain"}
    assert "via" not in rows[0]


def test_the_direction_option_still_applies_to_lines_without_their_own_rule() -> None:
    rows = _fetch({"place": "S Musterwald", "lines": "S8, 142", "direction": "musterhain"})[
        "departures"
    ]
    assert {row["dir"] for row in rows} == {"S Musterhain"}


def test_via_keeps_the_runs_that_call_there_after_this_stop() -> None:
    result = _fetch({"place": "S Musterberg", "lines": "S8 via Musterbrücke"})
    # The trains to Musterhain and to Musterwald passed Musterbrücke before Musterberg.
    assert [row["t"] for row in result["departures"]] == ["13:35", "13:45"]
    assert {row["dir"] for row in result["departures"]} == {"S Mustersee", "S Mustergrund"}
    assert {row["via"] for row in result["departures"]} == {"Musterbrücke"}
    # The trips were looked up once each, and the answer doesn't leak them.
    assert all(not key.startswith("_") for row in result["departures"] for key in row)


def test_via_leaves_out_what_went_the_other_way_round() -> None:
    # The other way round: from Musterberg, the trains to Musterhain call at Musterwald.
    result = _fetch({"place": "S Musterberg", "lines": "S8 via Musterhain"})
    assert [row["t"] for row in result["departures"]] == ["13:37"]


def test_a_via_station_no_line_runs_to_leaves_an_empty_board() -> None:
    result = _fetch({"place": "S Musterberg", "lines": "S8 via Wannsee"})
    assert "error" not in result and result["departures"] == []


# ------------------------------------------------------------------- the board


def test_board_keeps_both_directions_and_drops_what_has_left() -> None:
    rows = _fetch({"place": "S Musterwald", "lines": "S8"})["departures"]
    assert _times({"departures": rows})[:3] == [
        ("S8", "S Musterhain", "13:29"),
        ("S8", "S Musterhain", "13:40"),
        ("S8", "S Mustersee", "13:40"),
    ]
    # The 13:25 run has left and the platform duplicate is folded away.
    assert ("S8", "S Musterhain", "13:25") not in _times({"departures": rows})
    assert ("S8", "S Musterhain", "13:40") in _times({"departures": rows})


def test_delay_cancellation_and_planned_time() -> None:
    rows = {
        (row["line"], row["dir"], row["t"]): row
        for row in _fetch({"place": "S Musterwald"})["departures"]
    }
    late = rows[("142", "Hauptplatz", "13:37")]
    assert late["p"] == "13:35" and late["delay"] == 120 and late["cancel"] is False
    gone = rows[("142", "Musterfeld Nordplatz", "13:55")]
    assert gone["cancel"] is True and gone["delay"] is None and gone["p"] == "13:55"
    on_time = rows[("S8", "S Musterhain", "13:40")]
    # No delay reported, and the predicted time is the planned one.
    assert not on_time["delay"] and on_time["p"] == "13:40"


def test_a_station_covers_its_own_bus_stops() -> None:
    rows = _fetch({"place": "S Musterwald", "lines": "142"})["departures"]
    # The 142 towards S Musterwald leaves from the "Nordausgang" stop of the station.
    assert ("142", "S Musterwald", "13:45") in _times({"departures": rows})
    assert [
        stop["name"] for stop in _fetch({"place": "S Musterwald", "lines": "142"})["stops"]
    ] == ["S Musterwald"]


def test_direction_option_filters_by_destination() -> None:
    rows = _fetch({"place": "S Musterwald", "lines": "S8", "direction": "musterhain"})["departures"]
    assert {row["dir"] for row in rows} == {"S Musterhain"}


def test_several_places_are_merged_and_keep_their_stop() -> None:
    result = _fetch({"place": "S Musterwald, Weststraße", "lines": "142"})
    assert result["title"] == "S Musterwald · Weststraße"
    assert ("142", "S Musterwald", "13:37") in _times(result)
    by_stop = {row["stop"]: row for row in result["departures"]}
    assert "Weststraße" in by_stop


def test_radius_adds_the_nearby_stops_but_not_the_stations_own_platforms() -> None:
    # Without lines to look for, the nearest stops are taken, but a station's
    # platforms and bus stops are not counted as separate stops.
    result = _fetch({"place": "S Musterwald", "radius": 400})
    assert [stop["name"] for stop in result["stops"]] == ["S Musterwald", "Weststraße"]
    assert result["stops"][1]["distance"] == 349
    assert ("142", "S Musterwald", "13:37") in _times(result)


def test_radius_around_an_address() -> None:
    result = _fetch({"place": "Beispielallee 5, 12345 Berlin", "radius": 400})
    assert [stop["name"] for stop in result["stops"]] == ["S Musterwald", "Weststraße"]


# ------------------------------------------------- radius and line rules together


def test_radius_takes_the_nearest_stop_of_each_line_not_the_nearest_stops() -> None:
    result = _fetch(
        {"place": ADDRESS, "radius": 3000, "lines": "140 > S Musterberg, S8 via Musterbrücke"}
    )
    # The four nearest stops all belong to the 140; the S8 stops at S Musterberg.
    assert [(stop["name"], stop["distance"]) for stop in result["stops"]] == [
        ("Am Musterplatz", 157),
        ("S Musterberg", 901),
    ]
    assert result["title"] == "Am Musterplatz · S Musterberg"
    assert _times(result) == [
        ("140", "S Musterberg via Nordweg", "13:34"),
        ("S8", "S Mustersee", "13:35"),
        ("140", "S Musterberg via Nordweg", "13:44"),
        ("S8", "S Mustergrund", "13:45"),
        ("140", "S Musterberg via Nordweg", "13:54"),
    ]
    # Each row says which stop it leaves from.
    assert {row["stop"] for row in result["departures"] if row["line"] == "S8"} == {"S Musterberg"}


def test_each_line_gets_its_own_nearest_stop() -> None:
    # S Musterberg serves both lines, but the 140 also stops next door.
    result = _fetch({"place": ADDRESS, "radius": 3000, "lines": "S8, 140"})
    assert [(stop["name"], stop["distance"]) for stop in result["stops"]] == [
        ("Am Musterplatz", 157),
        ("S Musterberg", 901),
    ]
    assert result["title"] == "Am Musterplatz · S Musterberg"


def test_a_line_whose_nearest_stop_runs_the_other_way_gets_the_next_one() -> None:
    result = _fetch({"place": ADDRESS, "radius": 3000, "lines": "140 > Hofstraße"})
    assert [stop["name"] for stop in result["stops"]] == ["Am Musterplatz", "Musterplatz Nord"]
    assert {row["dir"] for row in result["departures"]} == {"Musterfeld, Hofstraße"}


def test_a_line_without_a_stop_in_the_radius_is_reported() -> None:
    error = _fetch({"place": ADDRESS, "radius": 3000, "lines": "S7"})["error"]
    assert error == "None of these lines has a stop within that radius."
    result = _fetch({"place": ADDRESS, "radius": 3000, "lines": "140, S7"})
    assert result["note"] == "At least one of these lines has no stop within that radius."
    assert {row["line"] for row in result["departures"]} == {"140"}


def test_a_named_stop_counts_for_its_lines_in_a_radius() -> None:
    # S Musterwald is named and serves the S8, so the radius adds nothing for it.
    result = _fetch({"place": "S Musterwald", "radius": 3000, "lines": "S8, 142"})
    assert [stop["name"] for stop in result["stops"]] == ["S Musterwald"]


# ------------------------------------------------------------------ "from"


def test_from_ahead_loads_departures_from_that_time() -> None:
    api = FakeApi()
    module, _ = _load()
    module._get_json = api
    result = module.fetch(
        {"place": "S Musterwald", "lines": "S8", "from": "14:00"},
        {},
        ctx={"data_dir": tempfile.mkdtemp(), "fresh": True},
    )
    assert result["from_active"] is True
    assert result["departures"][0]["t"] == "14:00"
    assert any("when=14%3A00" in call for call in api.calls)


def test_from_already_passed_starts_from_now() -> None:
    result = _fetch({"place": "S Musterwald", "lines": "S8", "from": "07:00"})
    assert result["from_active"] is False
    assert result["departures"][0]["t"] == "13:29"


def test_a_time_that_is_no_time_is_ignored() -> None:
    assert "error" not in _fetch({"place": "S Musterwald", "from": "sometime"})


# ------------------------------------------------------------- when things fail


def test_an_outage_serves_the_last_board_and_marks_it_outdated() -> None:
    data_dir = Path(tempfile.mkdtemp())
    options = {"place": "S Musterwald", "lines": "S8"}
    ctx = {"data_dir": str(data_dir)}
    module, api = _load()
    assert module.fetch(options, {}, ctx=ctx)["stale"] is False
    # Let the cached board and its departures grow older than their minute.
    older = time.time() - 3 * 60
    for cached in data_dir.glob("*.json"):
        os.utime(cached, (older, older))
    api.down = True
    stale = module.fetch(options, {}, ctx=ctx)
    assert stale["stale"] is True and stale["departures"]
    # It is the old board, as it was then: drawn at 13:30, not re-dated.
    assert stale["now"] == "13:30" and stale["departures"][0]["t"] == "13:29"


def test_an_outage_falls_back_to_the_cells_last_board() -> None:
    # With nothing to rebuild the board from, the board itself is reused.
    data_dir = Path(tempfile.mkdtemp())
    options = {"place": "S Musterberg", "lines": "S8 via Musterbrücke"}
    ctx = {"data_dir": str(data_dir)}
    module, api = _load()
    first = module.fetch(options, {}, ctx=ctx)
    for cached in data_dir.glob("dep_*.json"):
        cached.unlink()
    older = time.time() - 3 * 60
    for cached in data_dir.glob("board_*.json"):
        os.utime(cached, (older, older))
    api.down = True
    again = module.fetch(options, {}, ctx=ctx)
    assert again["stale"] is True
    assert again["departures"] == first["departures"]
    assert again["title"] == "S Musterberg"


def test_an_outage_with_nothing_cached_is_an_error_not_a_crash() -> None:
    api = FakeApi()
    api.down = True
    result = _fetch({"place": "S Musterwald"}, api=api)
    assert result["error"].startswith("The BVG API is not responding")


def test_one_failing_stop_leaves_the_rest_of_the_board() -> None:
    module, api = _load()

    def flaky(path: str, *args: Any, **kwargs: Any) -> Any:
        if path.startswith(f"/stops/{WEST_STREET}/departures"):
            raise module.UpstreamError("UNREACHABLE")
        return api(path, *args, **kwargs)

    module._get_json = flaky
    result = module.fetch(
        {"place": "S Musterwald, Weststraße", "lines": "142"},
        {},
        ctx={"data_dir": tempfile.mkdtemp(), "fresh": True},
    )
    assert result["note"] == "Some stops could not be loaded."
    assert ("142", "Hauptplatz", "13:37") in _times(result)


def test_a_trip_that_cannot_be_looked_up_is_not_shown_and_is_reported() -> None:
    module, api = _load()

    def no_trips(path: str, *args: Any, **kwargs: Any) -> Any:
        if path.startswith("/trips/"):
            raise module.UpstreamError("HTTP_503")
        return api(path, *args, **kwargs)

    module._get_json = no_trips
    result = module.fetch(
        {"place": "S Musterberg", "lines": "S8 via Musterbrücke"},
        {},
        ctx={"data_dir": tempfile.mkdtemp(), "fresh": True},
    )
    assert result["departures"] == []
    assert result["note"] == "Where the trains and buses are going could not be checked right now."


def test_a_route_check_that_ran_out_of_time_is_reported() -> None:
    """A slow API can use up the time for checking routes before the first
    trip was looked at. The line is then left out, and the board says why."""
    module, api = _load()
    module.TRIP_BUDGET_S = 0
    result = module.fetch(
        {"place": "S Musterberg", "lines": "S8 via Musterbrücke"},
        {},
        ctx={"data_dir": tempfile.mkdtemp(), "fresh": True},
    )
    assert result["departures"] == []
    assert result["note"] == module.MSG["TRIPS_FAILED"]
    assert not any(call.startswith("/trips/") for call in api.calls)


# ------------------------------------------------------- what the review asked


def test_the_callers_context_holds_in_every_worker_thread() -> None:
    """The host keeps its network rules in a context variable. A thread of its
    own starts without one, so the context is handed to each worker."""
    import contextvars

    module, _own_api = _load()
    allowed = contextvars.ContextVar("allowed_hosts", default=None)
    allowed.set({"v6.bvg.transport.rest"})
    seen: list[set[str] | None] = []
    module._in_parallel([1, 2, 3, 4, 5], lambda item: seen.append(allowed.get()) or item)
    assert seen == [{"v6.bvg.transport.rest"}] * 5


def test_an_outdated_board_is_not_stored_as_if_it_were_fresh() -> None:
    """While the API is down, the last board is served for STALE_OK_S and not
    a day longer, however often the cell is rendered meanwhile."""
    api = FakeApi()
    data_dir = Path(tempfile.mkdtemp())
    options = {"place": "S Musterwald"}
    assert _fetch(options, api=api, data_dir=data_dir)["departures"]
    (board,) = data_dir.glob("board_*.json")
    (departures,) = data_dir.glob("dep_*.json")
    api.down = True
    stale = _fetch(options, api=api, data_dir=data_dir)
    assert stale["stale"] is True and stale["departures"]
    # The stale board was not written back, so its file is still as old as
    # the API's last answer. Six hours after that it is not served any more.
    for path in (board, departures):
        os.utime(path, (time.time() - 6 * 3600, time.time() - 6 * 3600))
    result = _fetch(options, api=api, data_dir=data_dir)
    assert "error" in result and "departures" not in result


def test_a_remembered_miss_is_not_read_as_a_find_later_on() -> None:
    """A miss is remembered for five minutes. Its file lives on after that,
    and used to be read as a find: one without a stop's number."""
    module, _own_api = _load()
    cache = Path(tempfile.mkdtemp()) / "place_s-musterwaldh.json"
    module._remember_miss(cache)
    try:
        module._lookup_read(cache, False)
    except module.UpstreamError as err:
        assert str(err) == "UNKNOWN_STOP"
    else:
        raise AssertionError("a miss within five minutes has to raise")
    old = time.time() - module.MISS_TTL_S - 60
    os.utime(cache, (old, old))
    assert module._lookup_read(cache, False) is None


def test_the_direction_counts_where_no_line_is_chosen() -> None:
    result = _fetch({"place": "S Musterberg", "direction": "Musterhain"})
    assert {row["dir"] for row in result["departures"]} == {"S Musterhain"}
    assert all(row["line"] == "S8" for row in result["departures"])


def test_the_notes_are_keys_in_the_order_they_came_up() -> None:
    module, api = _load()

    def flaky(path: str, *args: Any, **kwargs: Any) -> Any:
        if path.startswith(f"/stops/{WEST_STREET}/departures"):
            raise module.UpstreamError("UNREACHABLE")
        return api(path, *args, **kwargs)

    module._get_json = flaky
    result = module.fetch(
        {"place": "S Musterwald, Weststraße", "lines": "142"},
        {},
        ctx={"data_dir": tempfile.mkdtemp(), "fresh": True},
    )
    assert result["notes"] == ["SOME_STOPS_FAILED"]
    assert result["note"] == "Some stops could not be loaded."
    assert ("142", "Hauptplatz", "13:37") in _times(result)


def test_a_title_of_the_cells_own_has_a_board_of_its_own() -> None:
    module, _own_api = _load()
    plain = {"place": "S Musterwald"}
    assert module._board_key(plain) == module._board_key(dict(plain))
    assert module._board_key(plain) != module._board_key({**plain, "title": "Home"})


def test_expired_routes_are_removed_from_the_cache() -> None:
    module, api = _load()
    data_dir = Path(tempfile.mkdtemp())
    options = {"place": "S Musterberg", "lines": "S8 via Musterbrücke"}
    assert _fetch(options, api=api, data_dir=data_dir)["departures"]
    routes = sorted(data_dir.glob("trip_*.json"))
    assert routes
    old = time.time() - module.TRIP_TTL_S - 60
    os.utime(routes[0], (old, old))
    (data_dir / "trip_gone.json.123.tmp").write_text("{}")
    os.utime(data_dir / "trip_gone.json.123.tmp", (old, old))
    # An hour has gone by since the last sweep.
    os.utime(data_dir / "trips_swept", (old, old))
    # The board itself is older than its minute: the next render builds it
    # anew, from the routes it still has.
    (board,) = data_dir.glob("board_*.json")
    os.utime(board, (time.time() - 120, time.time() - 120))
    assert _fetch(options, api=api, data_dir=data_dir, fresh=False)["departures"]
    # The route that was out of time is gone from the cache and was asked of
    # the API again; the half-written file of an interrupted write is gone too.
    left = {path.name: path.stat().st_mtime for path in data_dir.glob("trip_*")}
    assert "trip_gone.json.123.tmp" not in left
    assert all(stamp > old for stamp in left.values())
    assert len(left) == len(routes)
    assert any(call.startswith("/trips/") for call in api.calls[-8:])
    # The sweep leaves a mark and waits an hour before it runs again.
    assert (data_dir / "trips_swept").exists()
    (data_dir / "trip_late.json").write_text("{}")
    os.utime(data_dir / "trip_late.json", (old, old))
    os.utime(board, (time.time() - 120, time.time() - 120))
    _fetch(options, api=api, data_dir=data_dir, fresh=False)
    assert (data_dir / "trip_late.json").exists()
    os.utime(data_dir / "trips_swept", (old, old))
    os.utime(board, (time.time() - 120, time.time() - 120))
    _fetch(options, api=api, data_dir=data_dir, fresh=False)
    assert not (data_dir / "trip_late.json").exists()


def test_answers_are_reused_between_renders() -> None:
    api = FakeApi()
    data_dir = Path(tempfile.mkdtemp())
    options = {"place": ADDRESS, "radius": 3000, "lines": "140 > S Musterberg, S8 via Musterbrücke"}
    module, _ = _load()
    module._get_json = api
    first = module.fetch(options, {}, ctx={"data_dir": str(data_dir)})
    assert any(call.startswith("/trips/") for call in api.calls)
    calls = len(api.calls)
    again = module.fetch(options, {}, ctx={"data_dir": str(data_dir)})
    assert len(api.calls) == calls
    assert again["departures"] == first["departures"]
    # A cell asking for something else is not answered from that board: a
    # narrower radius is a new search.
    narrower = module.fetch({**options, "radius": 500}, {}, ctx={"data_dir": str(data_dir)})
    assert len(api.calls) > calls
    assert [stop["name"] for stop in narrower["stops"]] == ["Am Musterplatz"]


def test_the_result_can_be_sent_to_the_panel_as_json() -> None:
    json.dumps(_fetch({"place": ADDRESS, "radius": 3000}))


if __name__ == "__main__":
    failures = 0
    for name, test in sorted(globals().items()):
        if name.startswith("test_") and callable(test):
            try:
                test()
            except Exception as err:
                failures += 1
                print(f"FAIL {name}: {type(err).__name__}: {err}")
            else:
                print(f"ok   {name}")
    print("all passed" if not failures else f"{failures} failed")
    raise SystemExit(1 if failures else 0)
