# ADR-0015: Geschlossene Mesa-Profile und beobachtbare Diagnose

**Status:** angenommen, geändert durch
[ADR-0028](ADR-0028-rechte-ueber-schluessel-im-netz-nur-beobachten.md): `[custom_hal]` gibt es im
Profil nicht mehr

**Datum:** 2026-07-11

## Kontext

Eine Maschine mit Mesa-Karte muss Verdrahtung, Skalierung und insbesondere
Bewegungsgrenzen nachvollziehbar aus einer Quelle erhalten. Gleichzeitig darf
eine neue Konfiguration nicht durch eine UI-Anzeige, einen Generator oder eine
automatisierte Prüfung als hardware-sicher gelten. Der Entwicklungsbetrieb
läuft weiterhin ausschließlich gegen den LinuxCNC-Simulator.

## Entscheidung

Das TOML-Profil erhält einen geschlossenen `[controller]`-Abschnitt. Für
`type = "mesa"` sind nur `7i95` und `7i76e` mit einer IPv4-Adresse erlaubt.
Jede Achse beschreibt entweder einen `step_dir`- oder einen `servo`-Antrieb
inklusive Skalierung und Pins; der Generator ergänzt keine Bewegungs- oder
Sicherheitswerte. Die E-Stop-Rückmeldung ist bei Mesa zwingend. Endschalter
sind je Achse explizite Eingänge; fehlen sie vollständig, entsteht eine
sichtbare Warnung im Status und im generierten Kommentar.

Der Service generiert deterministische INI- und HAL-Dateien mit HostMot2.
Die generierte Verdrahtung steht vor `custom_hal.lines`; der Escape-Hatch wird
unverändert und klar getrennt ans Ende angehängt.

Der Statusvertrag führt die reinen Beobachtungsfelder `io` und `link` ein.
Sie zeigen nur kuratierte Endschalter, E-Stop-Rückmeldung,
Spindelfreigabe und die Links von Service, LinuxCNC und HostMot2. Die UI hat
daraus keine Befehle und keine Bewegungsfreigabe. Im Simulator markiert sich
HostMot2 ausdrücklich als `sim`.

## Konsequenzen

- Gleiche TOML-Eingaben erzeugen identische Dateien; doppelte Pinbelegungen
  und unbekannte Karten werden vor der Generierung abgewiesen.
- Das Diagnosefenster macht Signale und Fehler sichtbar, verändert aber keine
  Maschine.
- Der menschliche Ablauf in `docs/service/hardware-inbetriebnahme.md` bleibt
  Voraussetzung für jede reale Inbetriebnahme. Der Service testet weder
  Hardware noch Sicherheit automatisch.
- Modbus, ein Konfigurationsassistent und automatisierte Hardwaretests sind
  ausdrücklich nicht Teil dieser Entscheidung.
