# ADR-0021: Bewusste LAN-Freigabe und Rollen

**Status:** angenommen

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

## Konsequenzen

- Der PIN selbst erscheint nie in Profilen, Logs, API-Antworten oder Git.
- TLS, Zertifikate und Netztrennung bleiben Betreiberpflicht; eine PIN ersetzt
  keine Netzsegmentierung.
- Jede Rollenprüfung bleibt in der API-Schicht, nicht im Frontend.
