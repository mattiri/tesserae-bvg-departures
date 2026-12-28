# Changelog

All notable changes to this widget are documented here. The widget's version is
the one in `plugin.json`.

## [0.4.1] – 2026-12-28

### Fixed

- A line with a `via` rule no longer disappears without a word when the BVG API
  is slow and the time for checking routes runs out before the first trip could
  be looked at. The board now says that the routes could not be checked.

## [0.4.0] – 2026-12-13

Prepared for the community catalog.

### Added

- Texts in Czech, Danish, Spanish, French, Italian, Dutch, Polish, Portuguese and
  Swedish, beside English and German.
- An English README, screenshots of the four cell sizes, the notes for a
  submission to the community catalog and the draft of its catalog entry.
- `tools/build_zip.py`, `tools/screenshots.py` and `tools/write_strings.py`.
- A sample board for the preview, with a delay, a cancelled run and a `via` row.
- A note on where the data comes from: the unofficial API
  `v6.bvg.transport.rest`, maintained by derhuerst in `derhuerst/bvg-rest`,
  with links to its documentation and its repository.

### Changed

- The widget's files are at the root of the repository, as the catalog's
  installer expects.
- The manifest is written in English; the German texts are in `strings/de.json`.
- Every place, line and address in the examples, the tests and the sample board
  is either invented or a public place in the centre of Berlin.
- The code follows Tesserae's style rules (`ruff`).

### Fixed

- A board takes its departures from the right stop when more than one line is
  chosen with a radius.

## [0.3.3] – 2026-12-09

### Added

- The option “How many” sets how many departures of a line stand side by side,
  delays included. Where the cell is narrow, the times shrink a little first.
- The layout “Next departure” shows one departure large. Small cells show the
  board as a list.

### Fixed

- A long destination gets a line of its own instead of being cut off.
- When the API is down, the last board is shown sooner.

## [0.2.0] – 2026-12-09

### Added

- A rule per line: `140 > S Musterberg` for a destination, `S8 via Musterbrücke`
  for a station on the route.
- Within a radius, the nearest stop of each chosen line.

## [0.1.0] – 2026-12-09

### Added

- Live departures with delays for a stop, for several stops or around an
  address, with the official signets of the S-Bahn and U-Bahn lines.
