# ADR-0021: Bewusste LAN-Freigabe und Rollen

**Status:** abgelöst durch
[ADR-0028](ADR-0028-rechte-ueber-schluessel-im-netz-nur-beobachten.md). Weiter gilt nur der Abschnitt
„LinuxCNC selbst ist nicht im Netz"

**Datum:** 2026-07-11

## Kontext

Der Kiosk läuft auf localhost ohne Netzwerkanmeldung. Eine Öffnung des
Machine-Service ins LAN erweitert dagegen den Kreis möglicher Bediener und darf
niemals nur durch ausgeblendete UI-Elemente eingeschränkt sein.

## Entscheidung

Ein nicht-lokaler Bindepunkt benötigt `/etc/xoriancnc/lan-access.toml` mit
einem scrypt-PIN-Hash. Die Datei gehört dem Deploy-Benutzer, hat Modus `0600`
und liegt weder im Maschinenprofil noch im Repository. Der WebSocket-Handshake
legt pro Verbindung die Rolle `observer` oder `operator` fest; nach einem
Fehlversuch verzögert der Service die nächste Antwort zunehmend. Die
erfolgreiche Antwort liefert einen zufälligen Zugriffstoken für sichere
HTTP-Lese-/Schreibprüfungen derselben Browser-Sitzung.

`observer` kann Status und Vorschau empfangen, aber keine WebSocket-Kommandos
oder HTTP-Schreiboperationen ausführen. Der Service lehnt dies mit `forbidden`
ab. `operator` benutzt die vorhandene Zustandsmaschine unverändert. Eine
localhost-Verbindung bleibt ohne Anmeldung `operator`, damit der Kiosk keine
neue Bedienhürde erhält.

### LinuxCNC selbst ist nicht im Netz

Nachtrag vom 25.12.2026 (B-111). LinuxCNC öffnet von sich aus den TCP-Port 5005 auf allen Netzwerkkarten.
Wer Adresse und Port kennt, kann dort Kommandos geben: ohne PIN, vorbei an Rollen, Zustandsmaschine und
Protokoll. Im Versuch schaltete ein fremder Prozess so die Spindel ein und fuhr die Achsen.

SAFETY: Der Generator schreibt deshalb eine eigene Datei für die Verbindungen (`xoriancnc.nml`), in der dieser
Zugang fehlt. Alle Prozesse der Steuerung laufen auf demselben Rechner und brauchen ihn nicht. Ein Test am
echten LinuxCNC sieht nach, dass kein Prozess der Steuerung einen Port im Netz öffnet.

## Konsequenzen

- Der PIN selbst erscheint nie in Profilen, Logs, API-Antworten oder Git.
- TLS, Zertifikate und Netztrennung bleiben Betreiberpflicht; eine PIN ersetzt
  keine Netzsegmentierung.
- Jede Rollenprüfung bleibt in der API-Schicht, nicht im Frontend.
