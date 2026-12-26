# Schnittstelle

*[Zur Startseite des Wikis](README.md)*

Alles, was die Oberfläche kann, kann auch ein eigenes Programm. Beide benutzen dieselbe Schnittstelle: JSON über eine WebSocket-Verbindung für Status und
Kommandos, HTTP für Dateien.

> [!CAUTION]
> Ein Programm, das Kommandos schickt, bewegt eine echte Maschine. Nur am Simulator ausprobieren.

- [Anmelden](#anmelden)
- [Den Status lesen](#den-status-lesen)
- [Kommandos schicken](#kommandos-schicken)
- [Ein Programm hochladen, prüfen und starten](#ein-programm-hochladen-prüfen-und-starten)
- [HTTP](#http)
- [Regeln, die man kennen muss](#regeln-die-man-kennen-muss)

Verbindlich ist der [Vertrag](../api/README.md) mit seinen JSON-Schemata. Zum Nachschlagen: [Kommandos](referenz/kommandos.md),
[Statusfelder](referenz/status.md), [Ablehnungen und Ereignisse](referenz/ablehnungen-und-meldungen.md).

## Anmelden

Adresse: `ws://127.0.0.1:8400/ws`, nur vom selben Rechner aus. Der Zugangsschlüssel steht in `~/.xoriancnc/access/key.json` und ist nur für das Konto lesbar, unter dem
der Service läuft. Er wechselt mit jedem Neustart des Rechners.

Die erste Nachricht muss die Anmeldung sein. Alles andere beendet die Verbindung.

## Den Status lesen

Dieses Programm meldet sich an und zeigt laufend, was die Maschine tut. Es braucht nur das Paket `websockets`, das in der Umgebung des Service schon
da ist.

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
3. **`activity` sagt, was die Maschine tut,** immer mit genau einem Wert. Nichts anderes selbst daraus ableiten.
4. **`seq` zählt lückenlos.** Fehlt eine Nummer, neu verbinden.

## Kommandos schicken

```json
{"v": 1, "type": "command", "id": "7f3c…", "action": "jog.increment",
 "params": {"axis": "x", "direction": "plus", "distance_mm": 1, "velocity_mm_min": 300}}
```

Die Antwort trägt dieselbe `id`:

```json
{"v": 1, "type": "command.response", "id": "7f3c…", "status": "rejected",
 "reason": "not_homed", "message": "Nicht alle Achsen sind referenziert."}
```

- **Die `id` muss zufällig sein,** nicht gezählt. Sonst hält der Service den Stopp eines Geräts für den eines anderen.
- **`accepted` heißt:** Es ist geschehen, oder die Bewegung hat begonnen. Ob sie gelingt, sagt der Status.
- **Kommandos, die anhalten,** bestätigt der Service zweimal: `command.received` sofort und `command.response`, wenn alles steht.
- **Antworten kommen nicht immer in der Reihenfolge der Kommandos.** Wer auf ein Ergebnis aufbaut, wartet es ab.

Für einzelne Kommandos von der Kommandozeile gibt es ein fertiges Werkzeug:

```bash
.venv/bin/python tools/send_command.py jog.increment x plus 10 500
```

## Ein Programm hochladen, prüfen und starten

1. `PUT /api/v1/programs/teil.ngc` mit dem Text als Body. `422` heißt: gesperrter Befehl, mit Zeile.
2. `program.load` mit dem Namen.
3. `program.check`. Die Antwort kann 25 s dauern und trägt in `data` die `check_id` und die Befunde.
4. Befunde mit `severity: "block"` sperren den Start. Solche mit `"confirm"` muss **ein Mensch** beurteilen.
5. `program.start` mit `check_id`, `mode: "normal"` und den bestätigten Befunden in `confirmed`.

Ob ein Entwurf überhaupt lesbar ist, sagt vorher `POST /api/v1/programs/teil.ngc/preview`, ohne etwas zu speichern.

## HTTP

Die Anmeldung gibt ein `access_token` zurück. Es gehört als Kopfzeile `X-Xorian-Access` in jede HTTP-Anfrage und gilt, solange die WebSocket-Verbindung besteht.

Die häufigsten Wege, alle unter `http://127.0.0.1:8400/api/v1`:

| Weg | Zweck |
|---|---|
| `GET /health` | ist der Service bereit? Ohne Anmeldung |
| `GET /programs`, `PUT /programs/{name}`, `DELETE /programs/{name}` | Programme |
| `GET /loaded-program`, `GET /loaded-program/preview` | das geladene Programm und seine Bahn |
| `GET /profiles` | Maschinenprofile |
| `GET /log` | Protokoll |

Alle Wege mit Antworten und Fehlern: [Vertrag, HTTP-Schnittstelle](../api/README.md#http-schnittstelle).

## Regeln, die man kennen muss

- **Ein gehaltener Jog** (`jog.start`) muss alle 0,15 s mit `jog.renew` erneuert werden. Nach 0,5 s ohne Erneuerung hält die Achse an.
- **Aus dem Netz** darf niemand Kommandos schicken, auch nicht mit dem Schlüssel.
- **Ein eigener Webbrowser-Client** auf einer anderen Adresse wird abgewiesen: Der Service prüft die Herkunft jeder Anfrage.
- **Gesperrte Funktionen** nennt das Statusfeld `unavailable_functions`.
- **Unbekannte Felder ignorieren.** So bleibt ein Programm auch mit neueren Fassungen verträglich. Solange es keine erste Freigabe gibt, kann sich der
  Vertrag aber noch ändern.

Eine eigene, eingeschränkte Schnittstelle für KI-Agenten, die Aufträge vorbereiten, ist [geplant](fuer-ki-agenten.md#geplant-agenten-bereiten-aufträge-vor).
