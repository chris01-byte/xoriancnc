# Schnittstelle

*[Zur Startseite des Wikis](README.md)*

Alles, was die Oberfläche kann, kann auch ein eigenes Programm. Beide benutzen dieselbe Schnittstelle: JSON
über eine WebSocket-Verbindung für Status und Kommandos, HTTP für Dateien.

> [!CAUTION]
> Ein Programm, das Kommandos schickt, bewegt eine echte Maschine. Nur am Simulator ausprobieren.

- [Anmelden](#anmelden)
- [Den Status lesen](#den-status-lesen)
- [Kommandos schicken](#kommandos-schicken)
- [Ein Programm hochladen, prüfen und starten](#ein-programm-hochladen-prüfen-und-starten)
  - [Nichts ungesehen überschreiben](#nichts-ungesehen-überschreiben)
- [Ein ganzer Ablauf](#ein-ganzer-ablauf)
- [HTTP](#http)
- [Regeln, die man kennen muss](#regeln-die-man-kennen-muss)

Verbindlich ist der [Vertrag](../api/README.md) mit seinen JSON-Schemata. Zum Nachschlagen:
[Kommandos](referenz/kommandos.md), [Statusfelder](referenz/status.md),
[Ablehnungen und Ereignisse](referenz/ablehnungen-und-meldungen.md).

## Anmelden

Adresse: `ws://127.0.0.1:8400/ws`, nur vom selben Rechner aus. Der Zugangsschlüssel steht in
`~/.xoriancnc/access/key.json`, am installierten Rechner in `/run/xoriancnc/key.json`, und ist nur für das Konto
lesbar, unter dem der Service läuft. Er wechselt mit jedem Neustart des Rechners.

Der Service begrüßt jede Verbindung mit `access.required`. Die erste eigene Nachricht muss die Anmeldung sein.
Alles andere beendet die Verbindung.

## Den Status lesen

Dieses Programm meldet sich an und zeigt laufend, was die Maschine tut. Es braucht nur das Paket `websockets`,
das in der Umgebung des Service schon da ist.

```python
import asyncio
import json
from pathlib import Path

from websockets.asyncio.client import connect

KEY = json.loads((Path.home() / ".xoriancnc/access/key.json").read_text())["key"]


async def main():
    async with connect("ws://127.0.0.1:8400/ws") as websocket:
        login = {"v": 1, "type": "access.authenticate", "id": "login", "secret": KEY}
        await websocket.send(json.dumps(login))
        status = {}
        async for text in websocket:
            message = json.loads(text)
            if message["type"] == "access.response" and message["status"] != "accepted":
                raise SystemExit("Der Schlüssel gilt nicht.")
            if message["type"] == "status":
                status = message["data"] if message["full"] else {**status, **message["data"]}
                for name in status["invalid"]:
                    status.pop(name, None)
                print(status.get("activity"), status.get("position", {}).get("work"))


asyncio.run(main())
```

Vier Regeln stecken darin:

1. **Zuerst kommt alles** (`full: true`), danach nur, was sich geändert hat.
2. **`invalid` nennt Felder, die gerade nicht lesbar sind.** Ihr alter Wert gilt nicht mehr.
3. **`activity` sagt, was die Maschine tut,** immer mit genau einem Wert. Nichts anderes selbst daraus
   ableiten.
4. **`seq` zählt lückenlos.** Fehlt eine Nummer, neu verbinden.

## Kommandos schicken

```json
{"v": 1, "type": "command", "id": "7f3c", "action": "jog.increment", "seen_at": 7340168,
 "params": {"axis": "x", "direction": "plus", "distance_mm": 1, "velocity_mm_min": 300}}
```

Die Antwort trägt dieselbe `id`:

```json
{"v": 1, "type": "command.response", "id": "7f3c", "status": "rejected",
 "reason": "not_homed", "message": "Nicht alle Achsen sind referenziert."}
```

- **Die `id` muss zufällig sein,** nicht gezählt. Sonst hält der Service den Stopp eines Geräts für den eines
  anderen.
- **`seen_at` ist das letzte `sent_at` aus dem Status.** Damit lehnt der Service ab, was jemand vor einer
  veralteten Anzeige entschieden hat: Kommandos ab 2 s, einen gehaltenen Jog, das Fortsetzen und die
  Bestätigung eines Werkzeugs ab 0,5 s. Ohne `seen_at` fehlt dieser Schutz.
- **`accepted` heißt:** Es ist geschehen, oder die Bewegung hat begonnen. Ob sie gelingt, sagt der Status.
- **Kommandos, die anhalten,** bestätigt der Service zweimal: `command.received` sofort und
  `command.response`, wenn alles steht. Nur bei `jog.stop` heißt die zweite Antwort: Die Achse bremst.
- **Antworten kommen nicht immer in der Reihenfolge der Kommandos.** Wer auf ein Ergebnis aufbaut, wartet es
  ab.

Für einzelne Kommandos von der Kommandozeile gibt es ein fertiges Werkzeug:

```bash
.venv/bin/python tools/send_command.py jog.increment x plus 10 500
```

## Ein Programm hochladen, prüfen und starten

1. `PUT /api/v1/programs/teil.ngc` mit dem Text als Body und der Kopfzeile `Content-Type: text/plain`. `422`
   heißt: gesperrter Befehl, mit Zeile. Ersetzen lässt sich nur, [was man vorher gelesen hat](#nichts-ungesehen-überschreiben).
2. `program.load` mit dem Namen.
3. `program.check` mit der Laufart `mode`: `normal`, `z_locked` ([Probelauf](programme.md#probelauf)) oder `safe_approach`
   ([„Sicher anfahren“](programme.md#sicher-anfahren)). Die Antwort kann 25 s dauern und trägt in `data` die `check_id` und
   die Befunde. In `first_cut` steht, wohin `safe_approach` führt.
4. Befunde mit `severity: "block"` sperren den Start. Solche mit `"confirm"` muss **ein Mensch** beurteilen.
   In `other_parts` stehen dazu die Teile, die der Service noch auf dem Tisch vermutet, jedes mit einer Nummer und seinem
   Platz. Sind welche davon weg, und das weiß auch nur ein Mensch, nimmt `program.forget_parts` mit diesen Nummern und
   derselben `check_id` sie aus seinem Gedächtnis. Danach neu prüfen.
5. `program.start` mit `check_id`, derselben `mode` und den bestätigten Befunden in `confirmed`.

Ob ein Entwurf überhaupt lesbar ist, sagt vorher `POST /api/v1/programs/teil.ngc/preview`, ohne etwas zu
speichern. Auch dort steht `first_cut`, mit Zeile und im Nullpunktsystem des Programms. Mit `?paths=false` fehlt die Bahn
selbst, die sehr groß sein kann.

### Nichts ungesehen überschreiben

Jeder gespeicherte Text hat eine **Fassung**. `GET` und `PUT` nennen sie in der Kopfzeile `ETag`. Wer ein Programm ersetzen
oder löschen will, schickt sie als `If-Match` mit:

```text
GET /api/v1/programs/teil.ngc       → 200, ETag: "3f7a…"
PUT /api/v1/programs/teil.ngc       If-Match: "3f7a…"  → 201, ETag: "c0de…"
PUT /api/v1/programs/teil.ngc       If-Match: "3f7a…"  → 412, text_outdated: Inzwischen steht dort etwas anderes
PUT /api/v1/programs/teil.ngc       ohne If-Match      → 428, text_outdated: Dort steht schon etwas
DELETE /api/v1/programs/teil.ngc    ohne If-Match      → 428, text_outdated: Auch das Löschen nennt die Fassung
```

Ohne `If-Match` legt `PUT` nur an. Steht dort schon genau dieser Text, gelingt es trotzdem. Nach `412` oder `428` **nicht
einfach mit der neuen Fassung wiederholen**, sondern lesen, was dort steht, und einen Menschen fragen. Dasselbe gilt für
Entwürfe von Maschinenprofilen. Deren Fassungen stehen auch in der Liste, `GET /api/v1/profiles`.

## Ein ganzer Ablauf

So lief es am Simulator mit dem Beispiel `nut.ngc`. Ein Pfeil nach rechts geht an den Service, einer nach
links kommt zurück. Der Status ist gekürzt.

**Anmelden, einschalten, referenzieren:**

```text
← {"v": 1, "type": "access.required", "method": "access_key"}
→ {"v": 1, "type": "access.authenticate", "id": "c81e", "secret": "…"}
← {"v": 1, "type": "access.response", "id": "c81e", "status": "accepted", "role": "operator", "access_token": "GddqAFMo3hTkKZBUYYnnmMPAo1kTlJw3OmpmTP_To1o", "release": "0.15.0-a1b2c3d4"}
← {"v": 1, "type": "status", "seq": 0, "full": true, "sent_at": 7339916, "data": {"activity": "estop", "…": "alle Felder"}}
→ {"v": 1, "type": "command", "id": "4f0a", "action": "machine.enable", "params": {}, "seen_at": 7339916}
← {"v": 1, "type": "command.response", "id": "4f0a", "status": "accepted"}
← {"v": 1, "type": "status", "seq": 3, "full": false, "sent_at": 7340168, "data": {"activity": "idle"}}
→ {"v": 1, "type": "command", "id": "b2d7", "action": "axis.home", "params": {"axis": "all"}, "seen_at": 7340168}
← {"v": 1, "type": "command.response", "id": "b2d7", "status": "accepted"}
← {"v": 1, "type": "status", "seq": 4, "full": false, "sent_at": 7340253, "data": {"activity": "homing"}}
← {"v": 1, "type": "status", "seq": 25, "full": false, "sent_at": 7342373, "data": {"activity": "idle", "homed": {"x": true, "y": true, "z": true}}}
```

**Hochladen, laden, prüfen, starten.** Das Hochladen ist eine HTTP-Anfrage, `PUT /api/v1/programs/nut.ngc`,
und antwortet mit 201.

```text
→ {"v": 1, "type": "command", "id": "e613", "action": "program.load", "params": {"name": "nut.ngc"}, "seen_at": 7345945}
← {"v": 1, "type": "command.response", "id": "e613", "status": "accepted"}
→ {"v": 1, "type": "command", "id": "91c4", "action": "program.check", "params": {"mode": "normal"}, "seen_at": 7346058}
← {"v": 1, "type": "command.response", "id": "91c4", "status": "accepted", "data": {"check_id": "2c682e0216664b29bdb82dc3f272f651", "program": "nut.ngc", "mode": "normal", "first_cut": {"x_mm": 20.0, "y_mm": 20.0}, "findings": [], "axes": {"x": {"min_mm": 10.0, "max_mm": 120.0, "travel_min_mm": 0.0, "travel_max_mm": 400.0}, "y": {"min_mm": 20.0, "max_mm": 90.0, "travel_min_mm": 0.0, "travel_max_mm": 300.0}, "z": {"min_mm": -12.0, "max_mm": 0.0, "travel_min_mm": -120.0, "travel_max_mm": 0.0}}, "tools": [], "origin": {"wcs": "g54", "position": {"x": 0.0, "y": 0.0, "z": 0.0}, "rotation_deg": 0.0, "changed_at": null, "changed_by": null}, "tool_changes": 0, "estimated_seconds": 39.2, "other_parts": []}}
→ {"v": 1, "type": "command", "id": "05ba", "action": "program.start", "params": {"check_id": "2c682e0216664b29bdb82dc3f272f651", "mode": "normal", "confirmed": []}, "seen_at": 7346138}
← {"v": 1, "type": "command.response", "id": "05ba", "status": "accepted"}
← {"v": 1, "type": "status", "seq": 63, "full": false, "sent_at": 7346224, "data": {"activity": "program"}}
← {"v": 1, "type": "status", "seq": 459, "full": false, "sent_at": 7386675, "data": {"activity": "idle"}}
← {"v": 1, "type": "event", "event_id": "1f75e34d1c614566b0a4be597aeae50c", "name": "program_ended", "severity": "info", "sender": "service", "message": "Programm „nut.ngc“ ist fertig.", "timestamp": "2026-12-26T11:17:26.843702Z", "data": {"program": "nut.ngc", "outcome": "finished", "line": 16, "total_lines": 17}, "number": 1}
```

**Wenn etwas nicht geht,** sieht es so aus. Zuerst ein Start mit einer alten Prüfung, dann ein Kommando
während einer Fahrt:

```text
← {"v": 1, "type": "command.response", "id": "7d20", "status": "rejected", "reason": "check_outdated", "message": "Seit der Startprüfung hat sich etwas geändert. Bitte neu prüfen."}
← {"v": 1, "type": "command.response", "id": "a9f5", "status": "rejected", "reason": "busy", "message": "Die Maschine ist beschäftigt."}
```

Und so ein Befund, den ein Mensch beurteilen muss, bevor er in `confirmed` stehen darf:

```json
{"code": "tool_length_zero", "severity": "confirm", "message": "Werkzeug T1 hat in der Werkzeugtabelle die Länge 0. Ist Z mit einem anderen Werkzeug auf 0 gesetzt, fährt es um den Unterschied zu tief oder zu hoch.", "line": 3}
```

## HTTP

Die Anmeldung gibt ein `access_token` zurück. Es gehört als Kopfzeile `X-Xorian-Access` in jede HTTP-Anfrage
und gilt, solange die WebSocket-Verbindung besteht.

Die häufigsten Wege, alle unter `http://127.0.0.1:8400/api/v1`:

| Weg | Zweck |
|---|---|
| `GET /health` | ist der Service bereit? Ohne Anmeldung |
| `GET /programs`, `GET`, `PUT` und `DELETE /programs/{name}` | Programme, [mit ihrer Fassung](#nichts-ungesehen-überschreiben) |
| `GET /loaded-program`, `GET /loaded-program/preview` | das geladene Programm und seine Bahn |
| `GET /profiles` | Maschinenprofile |
| `GET /log` | Protokoll |

Alle Wege mit Antworten und Fehlern: [Vertrag, HTTP-Schnittstelle](../api/README.md#http-schnittstelle).

## Regeln, die man kennen muss

- **Nach `accepted` erst einen neueren Status abwarten.** Die Antwort kommt oft vor dem Status, der die
  Bewegung zeigt. Wer gleich auf `idle` prüft, hält den alten Status für das Ende. Schickt er dann das nächste
  Kommando, lehnt der Service es mit `busy` ab.
- **Ein gehaltener Jog** (`jog.start`) muss alle 0,15 s mit `jog.renew` erneuert werden. Nach 0,5 s ohne
  Erneuerung hält die Achse an.
- **Aus dem Netz** darf niemand Kommandos schicken, auch nicht mit dem Schlüssel.
- **Ein eigener Webbrowser-Client** auf einer anderen Adresse wird abgewiesen: Der Service prüft die Herkunft
  jeder Anfrage.
- **Geprüft und gestartet wird mit derselben Laufart** (`mode`). Ob Z im Probelauf gerade gesperrt ist, sagt nur `z_lock`.
- **Unbekannte Felder ignorieren.** So bleibt ein Programm auch mit neueren Fassungen verträglich. Solange es
  keine erste Freigabe gibt, kann sich der Vertrag aber noch ändern.

Eine eigene, eingeschränkte Schnittstelle für KI-Agenten, die Aufträge vorbereiten, ist
[geplant](fuer-ki-agenten.md#geplant-agenten-bereiten-aufträge-vor).
