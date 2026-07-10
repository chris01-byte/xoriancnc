# ADR-0005: Projektname XorianCNC und Namensschema

- Status: angenommen
- Datum: 2026-07-10

## Kontext

Das Projekt braucht einen eindeutigen, auffindbaren Namen für Repo,
Komponenten und CLI. Ein früherer Kandidat („MillIQ") wurde verworfen:
phonetisch identisch mit der eingetragenen Marke Milli-Q (Merck/Millipore,
Laborwasser) und klanglich nah an MileIQ; schlechte Auffindbarkeit.

## Entscheidung

Der Projektname ist **XorianCNC**.

Kollisionslage bei Recherche am 2026-07-10: keine exakten Treffer für
„XorianCNC". Entfernte Namensnachbarn ohne CNC-Bezug: Xoriant
(US-Softwarefirma), Xorian Consulting, Xoran Technologies (Medizin-CT).
Bewertung: unkritisch für ein Open-Source-Projekt; vor einer etwaigen
Kommerzialisierung (Stufe 2+) ist eine professionelle Markenrecherche
durchzuführen.

## Namensschema

| Komponente        | Name          |
|-------------------|---------------|
| Repository        | `xoriancnc`   |
| Machine-Service   | `xoriand`     |
| Web-Frontend      | `xorian-ui`   |
| CLI-Werkzeug      | `xorian`      |
| Maschinenprofile  | `profiles/<maschine>.toml` |

Schreibweise in Texten: „XorianCNC" (X und CNC groß).
