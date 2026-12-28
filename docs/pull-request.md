# Submission to the community catalog

The widget was proposed for the Tesserae community catalog
([dmellok/tesserae-widgets](https://github.com/dmellok/tesserae-widgets)) on
28 December 2026: [pull request #265](https://github.com/dmellok/tesserae-widgets/pull/265),
for version 0.4.1. Until it is merged, the widget is not in the catalog.

## What was done

1. The GitHub repository `mattiri/tesserae-bvg-departures` was made public. The
   catalog downloads the source archive of a release from there.
2. Version 0.4.1 was tagged as `v0.4.1`; the mirror carried the tag on to GitHub.
3. The checksum of the archive of that tag was taken and entered in
   [`catalog-entry.json`](catalog-entry.json):

   ```sh
   curl -sL https://github.com/mattiri/tesserae-bvg-departures/archive/refs/tags/v0.4.1.tar.gz \
     | shasum -a 256
   ```

4. The archive was checked. It is what Tesserae installs: `plugin.json` is at
   the root of the archive's single top-level folder, and `tests/`, `tools/`,
   `docs/` and `screenshots/` are not in it.
5. The pull request holds the entry from `catalog-entry.json` in `widgets.json`,
   `screenshots/bvg_departures/lg.png` from this repository's `screenshots/`,
   and the text below.

## For a later version

Raise the version in `plugin.json` and describe the change in `CHANGELOG.md`.
Tag the new version, take the checksum of its archive, and enter both in
`catalog-entry.json`. Then open a pull request in `tesserae-widgets` that
updates the entry and, if the board changed, the screenshot.

## Stability

The data comes from the unofficial API [`v6.bvg.transport.rest`](https://v6.bvg.transport.rest/).
It is not a service of the BVG. It is maintained by
[derhuerst](https://github.com/derhuerst) as part of
[transport.rest](https://github.com/public-transport/transport.rest); its source
is [`derhuerst/bvg-rest`](https://github.com/derhuerst/bvg-rest) (ISC licence),
and it wraps the interface of the BVG app, which the BVG does not document. The
API documents itself at
[`v6.bvg.transport.rest/api.html`](https://v6.bvg.transport.rest/api.html).

By the definitions in Tesserae's *Widget stability tiers* that makes this a
**best-effort** widget: it fails whenever that API fails, and it then shows its
last board, marked “outdated”, until `server.py` is adapted to a change in the
API. Questions about missing or wrong departures belong in
[`derhuerst/bvg-rest/issues`](https://github.com/derhuerst/bvg-rest/issues).

## Text for the pull request

### What's new

Initial submission: *BVG, Departures*, a widget that shows the next departures of
Berlin's buses and trains with their delays, for a stop, for the stops around an
address, or for chosen lines. A line may come with a rule for its destination or
for a station its route has to call at.

The data comes from the unofficial API `v6.bvg.transport.rest`, which
[derhuerst](https://github.com/derhuerst) maintains in
[`derhuerst/bvg-rest`](https://github.com/derhuerst/bvg-rest). It is not a
service of the BVG; see *Stability* below.

### Networking + settings

Every request is made by `server.py`; `client.js` makes none and loads only the
widget stylesheet.

| Address | What for |
|---|---|
| `https://v6.bvg.transport.rest/locations` | finding a stop by name or number, or the position of an address |
| `https://v6.bvg.transport.rest/locations/nearby` | the stops within the radius |
| `https://v6.bvg.transport.rest/stops/<number>` | the name and the lines of a stop given by its number |
| `https://v6.bvg.transport.rest/stops/<number>/departures` | the departures of a stop |
| `https://v6.bvg.transport.rest/trips/<id>` | the route of one run, only for a `via` rule |

The manifest declares `network:v6.bvg.transport.rest`, so the host refuses any
other address. The API is public and needs no key; the widget reads no settings
at all and declares none. It writes only inside its own `data_dir`, where it
keeps the last answers for a while (stops for seven days, routes for twelve
hours, departures for a minute).

The place typed into the cell is sent to that API, because that is how the
widget finds its stops.

### Testing

- `tests/test_server.py`: 36 checks without internet, against a rebuilt BVG API
  with invented stops.
- `tests/test_smoke.py`: the widget drawn at `xs`, `sm`, `md` and `lg` in English
  and German, and checks of the manifest and of the eleven languages against the
  host's rules.
- With the live API: the boards of several stops and of an address with a
  radius, at the cell sizes `xs`, `sm`, `md` and `lg` and on a tall cell.
- Not tested: the widget on a black-and-white display.

### Checklist

- [ ] `widgets.json` updated with the entry.
- [ ] `screenshots/bvg_departures/lg.png` present and in date.
- [ ] Tarball URL and sha256 in the `release` block verified locally.
- [ ] `plugin.json` validates against the host plugin schema.
- [ ] No surprising network egress; the section above lists everything.
