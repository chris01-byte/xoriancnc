# ADR-0011: Statusfeld `busy` für die UI-Spiegelung

- Status: abgelöst durch [ADR-0025](ADR-0025-zustandsmodell-und-kommandos-im-maschinenprozess.md)
- Datum: 2026-07-10

## Kontext

Die Zustandsmaschine prüft für Setup-Kommandos, ob der Interpreter beschäftigt
ist und ob ein kontinuierlicher Jog aktiv überwacht wird. Der bisherige
Statusvertrag stellte nur `program.state` bereit. Damit konnte eine UI weder
MDI-Aktivität noch den von einem anderen Client gehaltenen Jog zuverlässig
erkennen und die dokumentierte Zulässigkeitsmatrix nicht als reine
Komfortanzeige spiegeln.

## Entscheidung

Der Statusvertrag erhält additiv das Boolesche Feld `busy`. Der Service setzt
es bei Interpreter-Aktivität und solange er einen kontinuierlichen Jog
überwacht. Das Feld wird mit Vollzuständen geliefert und als Delta übertragen,
wenn es sich ändert. Die Statusbeschreibung präzisiert zugleich, dass eine UI
bei einer Sequenzlücke reconnectet; ein `status.resync`-Kommando existiert
nicht im v1-Vertrag.

## Konsequenzen

Die UI kann Bedienelemente als Komfort entsprechend den bekannten
Vorbedingungen ausgrauen, ohne aus unvollständigen Daten einen Zustand zu
erraten. `busy: false` ist keine Autorisierung: Profilgrenzen und alle
Sicherheitsentscheidungen bleiben ausschließlich beim Machine-Service. Da v1
vor dem ersten UI-Client noch Entwurf ist, bleibt die Protokollversion bei 1.
