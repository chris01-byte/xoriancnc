# ADR-0003: TOML-Maschinenprofile statt direkter INI/HAL-Pflege

- Status: angenommen, geändert durch
  [ADR-0028](ADR-0028-rechte-ueber-schluessel-im-netz-nur-beobachten.md): `[custom_hal]` gibt es im
  Profil nicht mehr
- Datum: 2026-07-10

## Kontext

LinuxCNC wird über INI-Dateien und HAL-Verdrahtung konfiguriert. Das ist
mächtig, aber fehleranfällig, schwer lesbar und die Hauptursache der als
„verwachsen" empfundenen Bedienerfahrung. Stufe 2 soll eine geführte
Einrichtung fremder Maschinen ermöglichen (ADR-0007).

## Entscheidung

Maschinen werden durch **ein lesbares TOML-Profil** in `profiles/`
beschrieben (Achsen, Verfahrwege, Antriebe, Mesa-Karte und Pinbelegung,
Endschalter, Referenzfahrt, Spindel, Peripherie). Der Machine-Service
**generiert daraus deterministisch** die LinuxCNC-INI- und HAL-Dateien
(`service/src/config/`).

- Das Profilschema ist Teil des API-Vertrags (`docs/api/`), Änderungen
  daran sind Schema-Änderungen.
- Handgeschriebene INI/HAL-Dateien sind kein unterstützter Weg; für
  Sonderfälle gibt es einen ausgewiesenen `[custom_hal]`-Block im Profil
  (Escape-Hatch, klar gekennzeichnet).
- `profiles/sim.toml` (LinuxCNC-Simulator) existiert ab Tag 1 und ist das
  Standardziel für Entwicklung und Tests.
- TOML statt YAML/JSON: kommentierbar, eindeutig, keine
  Einrückungsfallen, gute Python-Unterstützung (`tomllib`).

## Konsequenzen

- Ein Profil = eine Wahrheit über die Maschine; UI und Assistent (ADR-0007)
  bearbeiten Profile, nie INI/HAL direkt.
- Der Generator muss die von uns unterstützte LinuxCNC-Funktionsmenge
  abdecken; exotische Setups laufen über den Escape-Hatch.
- Stufe 2 wird im Kern „mehr Profilschema + mehr Generator + Assistent",
  kein neues Konfigurationssystem.
