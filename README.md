# BVG Departures for Tesserae

A widget for [Tesserae](https://github.com/dmellok/tesserae) that shows the next
departures of Berlin's buses and trains, with their delays. Choose a stop, an
address with a radius around it, or single lines; each line may say where it has
to be going or where its route has to call. The data is what the BVG app shows
too: it comes from the community-run API at `v6.bvg.transport.rest`, which needs
no key.

[Deutsche Fassung dieser Seite](README.de.md)

![The widget at the largest cell size](screenshots/lg.png)

*The board at `lg`, drawn with the sample data of the widget.*

## Install

**By upload:** build the upload archive and choose it in Tesserae under
**Widgets → Installed widgets → Upload widget**:

```sh
python3 tools/build_zip.py        # writes bvg_departures.zip beside this file
```

The widget lands in `data/authored/bvg_departures/`, survives updates and is in
the widget picker at once, under “Transport”. Uploading the same file again
replaces the earlier version.

## Cell options

| Option | Meaning |
| --- | --- |
| Stop | A stop by name or number, such as “S+U Alexanderplatz”, “Hauptbahnhof” or “900003201”, or an address such as “Musterweg 18, 12345 Berlin”. Separate several stops with commas. |
| Lines | One rule per line, see below. Empty shows every line. |
| How many | How many departures to show for each line and direction, side by side, delays included. |
| From | A time such as “07:00”: all departures from that time until the number is reached. Empty means “from now”. |
| Layout | “By line”, “Departures in order” or “Next departure”. |

Under **More options**: radius, direction, time window and a title of your own.
The widget's texts come in Czech, Danish, Dutch, English, French, German,
Italian, Polish, Portuguese, Spanish and Swedish.

## A rule per line

| Rule | Keeps |
| --- | --- |
| `U8` | every run of the U8 |
| `M4 > Zingster Str.` | the runs whose destination contains the text; several destinations are separated by `\|` |
| `S3 via Ostbahnhof` | the runs whose route calls at that station, whatever their destination (`über` works as well as `via`) |

A line without a rule of its own uses the option **Direction**; where no lines
are given, **Direction** counts for the whole board.

**Example.** From an address to a station that lies on the way rather than at the
end of the line:

- Stop: `Musterweg 18, 12345 Berlin`
- Radius: `3000`
- Lines: `M4 > Zingster Str., S3 via Ostbahnhof`

Within the radius the widget takes, for each line, the nearest stop where it can
be boarded in the direction the rule asks for. The S3 is listed under
“via Ostbahnhof” whatever its terminus is.

## Radius

- **With lines:** the nearest stop of each line. If the nearest one only runs
  the other way, the next one is taken.
- **Without lines:** the nearest stops altogether, up to four.
- **An address as the place:** with a radius above 0. The radius goes up to
  5000 m.
- Each row says which stop it leaves from and how far that stop is.

## What the board shows

- Every line with its official signet: colour, the vehicle's silhouette (bus,
  S-Bahn, U-Bahn, tram, ferry) and the line's name. Under it the next
  departures, side by side.
- The time, the delay in minutes beside it, and the planned time struck through.
- Cancelled departures struck through, marked “cancelled”.
- At the top right, when the data was current.
- Under the title, what the server has to say about the board: a stop that could
  not be loaded, or routes that could not be checked. A small cell and a strip
  show these as marks under the departures.

| `md` | `sm` |
| --- | --- |
| ![The widget at a medium cell](screenshots/md.png) | ![The widget at a small cell](screenshots/sm.png) |

## Notes

- **Data source, and who runs it:** the departures come from the unofficial API
  at [`v6.bvg.transport.rest`](https://v6.bvg.transport.rest/). It is not a
  service of the BVG: [derhuerst](https://github.com/derhuerst) maintains it as
  part of the [transport.rest](https://github.com/public-transport/transport.rest)
  project, and its source is
  [`derhuerst/bvg-rest`](https://github.com/derhuerst/bvg-rest) (ISC licence).
  It wraps the interface the BVG app uses, which the BVG does not document. The
  API's own documentation is at
  [`v6.bvg.transport.rest`](https://v6.bvg.transport.rest/api.html); questions
  about missing or wrong data belong in
  [the issues of `bvg-rest`](https://github.com/derhuerst/bvg-rest/issues), not
  with the BVG.
- **Stability:** because the API is unofficial, this is a *best-effort* widget
  in the terms of Tesserae's widget tiers: dependable in everyday use, but it
  fails whenever that API fails. The board then shows the version loaded last
  for up to six hours, marked “outdated” at every size. When nothing is stored, a
  message appears.
- **Requests:** the Tesserae server calls the API, not the display. Answers are
  reused for a minute. For `via`, the route of each run is looked up once and
  remembered for twelve hours, so the first build takes a few seconds.
- **Colours:** buses, trams and ferries have no colour of their own and look
  the same. By official design the S2, S25 and S26 share one green.
- **Small cells:** the times shrink a little to keep the number of departures
  asked for on one line; where that is not enough, fewer are shown.
- **Black-and-white displays:** the line colours become shades of grey.

## Privacy and network

`server.py` is the only part that talks to the network, and it talks to one host
only, which the manifest declares: `v6.bvg.transport.rest`. It sends there what
the cell asks for: the name or number of a stop, or the address, in order to
find the stops around it. Nothing else leaves the server.

The widget reads no settings and needs no key. It writes only inside its own
data folder, where it keeps the last answers for a while.

## Development

Without a network:

```sh
python3 tests/test_server.py
```

`tests/test_smoke.py` draws the widget at every size and checks the manifest and
the languages against Tesserae's rules. It needs a Tesserae checkout with this
repository under `plugins/bvg_departures`:

```sh
.venv/bin/python -m pytest plugins/bvg_departures/tests/test_smoke.py -q
```

The texts of other languages live in `strings/`; `tools/write_strings.py` writes
them and checks that every language carries the English texts. English is the
language of the manifest and of `client.js`.

`tools/screenshots.py` takes the pictures in `screenshots/`:

```sh
TESSERAE_SRC=/path/to/tesserae .venv/bin/python tools/screenshots.py
```

The notes for a submission to the community catalog are in
[`docs/pull-request.md`](docs/pull-request.md), with the entry for the catalog
in [`docs/catalog-entry.json`](docs/catalog-entry.json).

## Origin and licence

Line colours follow “Farben Liniensignets” in the VBB handbook *Richtlinien
Fahrgastinformation* (May 2022).

The code of this widget is licensed under the GNU Affero General Public License,
version 3 or later; see [LICENSE](LICENSE).
