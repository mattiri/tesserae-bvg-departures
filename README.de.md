# BVG Abfahrten für Tesserae

Ein Widget für [Tesserae](https://github.com/dmellok/tesserae), das die nächsten
Abfahrten der Berliner Busse und Bahnen zeigt, mit ihren Verspätungen. Gewählt
wird eine Haltestelle, eine Adresse mit Umkreis oder einzelne Linien; jede Linie
darf sagen, wohin sie fahren muss oder wo sie auf dem Weg halten muss. Die Daten
sind dieselben wie in der BVG-App: Sie stammen aus der von Freiwilligen
betriebenen Schnittstelle `v6.bvg.transport.rest`, die keinen Schlüssel braucht.

[English version of this page](README.md)

![Das Widget in der größten Zellgröße](screenshots/lg.png)

*Die Tafel bei `lg`, gezeichnet mit den Beispieldaten des Widgets.*

## Installieren

**Per Upload:** Das Upload-Archiv bauen und in Tesserae unter
**Widgets → Installed widgets → Upload widget** auswählen:

```sh
python3 tools/build_zip.py        # schreibt bvg_departures.zip neben diesem Ordner
```

Das Widget landet in `data/authored/bvg_departures/`, übersteht Updates und liegt
sofort in der Widget-Auswahl unter „Transport“. Dieselbe Datei noch einmal
hochzuladen ersetzt die frühere Fassung.

## Einstellungen der Zelle

| Feld | Bedeutung |
| --- | --- |
| Haltestelle | Name, Nummer oder Adresse, zum Beispiel „S+U Alexanderplatz“, „Hauptbahnhof“ oder „900003201“, oder eine Adresse wie „Musterweg 18, 12345 Berlin“. Mehrere Haltestellen mit Komma trennen. |
| Linien | Eine Regel je Linie, siehe unten. Leer zeigt alle Linien. |
| Anzahl | So viele Abfahrten je Linie und Richtung stehen nebeneinander, Verspätungen eingeschlossen. |
| Ab | Eine Uhrzeit wie „07:00“. Zeigt alle Abfahrten ab dieser Zeit, bis die Anzahl erreicht ist. Leer heißt „ab jetzt“. |
| Anordnung | „Nach Linie“, „Abfahrten nacheinander“ oder „Nächste Abfahrt“. |

Unter „More options“: Umkreis, Richtung, Zeitfenster und ein eigener Titel.
Die Texte des Widgets gibt es auf Deutsch, Englisch, Tschechisch, Dänisch,
Niederländisch, Französisch, Italienisch, Polnisch, Portugiesisch, Schwedisch
und Spanisch.

## Regeln je Linie

| Regel | Zeigt |
| --- | --- |
| `U8` | jede Fahrt der U8 |
| `M4 > Zingster Str.` | nur Fahrten, deren Ziel den Text enthält; mehrere Ziele mit `\|` trennen |
| `S3 via Ostbahnhof` | nur Fahrten, die auf dem Weg an dieser Station halten, egal wohin sie fahren (`über` geht statt `via` ebenfalls) |

Eine Linie ohne eigene Regel nutzt das Feld „Richtung“; sind keine Linien
angegeben, gilt „Richtung“ für die ganze Tafel.

**Beispiel.** Von einer Adresse zu einer Station, die auf dem Weg liegt und nicht
am Ende der Linie:

- Haltestelle: `Musterweg 18, 12345 Berlin`
- Umkreis: `3000`
- Linien: `M4 > Zingster Str., S3 via Ostbahnhof`

Das Widget sucht im Umkreis für jede Linie die nächste Haltestelle, an der man
in die gewünschte Richtung zusteigen kann. Die S3 wird unter „über Ostbahnhof“
gezeigt, egal an welchem Ende der Linie sie hält.

## Umkreis

- **Mit Linien:** nächste Haltestelle je Linie. Hält die nächste nur in die
  andere Richtung, wird die übernächste herangezogen.
- **Ohne Linien:** die nächsten Haltestellen insgesamt, bis zu vier.
- **Adresse als Ort:** mit Umkreis größer 0. Der Umkreis reicht bis 5000 m.
- Jede Zeile sagt, von welcher Haltestelle sie abfährt und wie weit diese
  entfernt ist.

## Was die Tafel zeigt

- Jede Linie mit ihrem offiziellen Signet: Farbe, Symbol (Bus, S-Bahn, U-Bahn,
  Tram, Fähre) und Linienname. Darunter die nächsten Abfahrten, nebeneinander.
- Die Uhrzeit, daneben die Verspätung in Minuten und durchgestrichen die
  geplante Zeit.
- Ausgefallene Abfahrten durchgestrichen und mit „fällt aus“ markiert.
- Oben rechts, wann die Daten standen.
- Unter dem Titel, was der Server über die Tafel mitzuteilen hat: eine
  Haltestelle, die nicht geladen werden konnte, oder Fahrverläufe, die sich
  nicht prüfen ließen. Eine kleine Zelle und ein Streifen zeigen diese Hinweise
  unter den Abfahrten.

| `md` | `sm` |
| --- | --- |
| ![Das Widget in einer mittleren Zelle](screenshots/md.png) | ![Das Widget in einer kleinen Zelle](screenshots/sm.png) |

## Hinweise

- **Datenquelle und wer sie betreibt:** Die Abfahrten stammen aus der
  inoffiziellen Schnittstelle
  [`v6.bvg.transport.rest`](https://v6.bvg.transport.rest/). Sie ist kein
  Angebot der BVG: [derhuerst](https://github.com/derhuerst) pflegt sie im
  Projekt [transport.rest](https://github.com/public-transport/transport.rest),
  der Quellcode liegt in
  [`derhuerst/bvg-rest`](https://github.com/derhuerst/bvg-rest) (ISC-Lizenz).
  Sie kapselt die Schnittstelle, die die BVG-App nutzt, und die die BVG nicht
  dokumentiert. Die eigene Dokumentation der Schnittstelle liegt unter
  [`v6.bvg.transport.rest`](https://v6.bvg.transport.rest/api.html); Fragen zu
  fehlenden oder falschen Daten gehören in
  [die Fehlerberichte zu `bvg-rest`](https://github.com/derhuerst/bvg-rest/issues),
  nicht zur BVG.
- **Stabilität:** Weil die Schnittstelle inoffiziell ist, gilt das Widget nach
  den Stufen von Tesserae als „Best-effort“: im Alltag zuverlässig, aber es
  fällt aus, wann immer diese Schnittstelle ausfällt. Dann zeigt die Tafel die
  zuletzt geladene Version bis zu sechs Stunden lang, in jeder Größe
  gekennzeichnet mit „veraltet“. Ist nichts gespeichert, erscheint eine Meldung.
- **Anfragen:** Der Tesserae-Server ruft die Schnittstelle ab, nicht das
  Display. Antworten werden eine Minute lang wiederverwendet. Bei „via“ wird der
  Fahrverlauf jeder Fahrt einmal abgefragt und zwölf Stunden lang gemerkt; der
  erste Aufbau dauert deshalb einige Sekunden.
- **Farben:** Busse, Bahnen und Fähren haben keine eigene Linienfarbe und
  sehen gleich aus. Offiziell teilen sich S2, S25 und S26 dasselbe Grün.
- **Kleine Zellen:** Die Uhrzeiten werden etwas kleiner geschrieben, damit die
  eingestellte Anzahl Abfahrten auf eine Zeile passt; reicht das nicht, werden
  weniger Abfahrten gezeigt.
- **Schwarz-weiß-Displays:** Die Linienfarben werden zu Graustufen.

## Privatsphäre und Netzwerk

Nur `server.py` spricht mit dem Netz, und zwar mit einem einzigen Rechner, den
das Manifest benennt: `v6.bvg.transport.rest`. Dorthin geht, was die Zelle
abfragt: Name oder Nummer einer Haltestelle oder eine Adresse, um die
Haltestellen in ihrer Umgebung zu finden. Sonst verlässt nichts den Server.

Das Widget liest keine Einstellungen und braucht keinen Schlüssel. Es schreibt
nur in seinen eigenen Datenordner, in dem es die letzten Antworten eine Zeit
lang aufhebt.

## Entwicklung

Ohne Netz:

```sh
python3 tests/test_server.py
```

`tests/test_smoke.py` stellt das Widget in jeder Größe dar und prüft Manifest
und Sprachen gegen die Regeln von Tesserae. Dafür ist ein Tesserae-Checkout
nötig, in dem dieses Repository unter `plugins/bvg_departures` liegt:

```sh
.venv/bin/python -m pytest plugins/bvg_departures/tests/test_smoke.py -q
```

Die Texte der weiteren Sprachen liegen in `strings/`; `tools/write_strings.py`
schreibt sie und prüft, dass jede Sprache die englischen Texte mitbringt.
Englisch ist die Sprache des Manifests und von `client.js`.

`tools/screenshots.py` nimmt die Bilder in `screenshots/` auf:

```sh
TESSERAE_SRC=/pfad/zu/tesserae .venv/bin/python tools/screenshots.py
```

Die Hinweise für einen Vorschlag zur Aufnahme in den Community-Katalog stehen
in [`docs/pull-request.md`](docs/pull-request.md), der Eintrag für den Katalog in
[`docs/catalog-entry.json`](docs/catalog-entry.json).

## Herkunft und Lizenz

Die Linienfarben folgen „Farben Liniensignets“ aus dem VBB-Handbuch *Richtlinien
Fahrgastinformation* (Mai 2022).

Der Code dieses Widgets steht unter der GNU Affero General Public License, Version 3 oder später; siehe [LICENSE](LICENSE).
