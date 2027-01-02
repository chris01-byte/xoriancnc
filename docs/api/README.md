# API-Vertrag XorianCNC (v1, Entwurf)

Dieser Ordner ist die **einzige Wahrheit** für die Kommunikation zwischen
`xoriand` (Machine-Service) und `xorian-ui` (AGENTS.md §2.5). Nachrichten
laufen als JSON über WebSocket (ADR-0002); Dateien und Vorschau-Geometrie
über HTTP (siehe Abschnitt „HTTP-Schnittstelle", ADR-0006).

## Dateien

| Datei                 | Inhalt |
|-----------------------|--------|
| `common.schema.json`  | Gemeinsame Definitionen (Achsen, Position, WCS, Zustände) |
| `status.schema.json`  | Status-Stream Service→UI (Vollzustand + Deltas) |
| `clock.schema.json`   | Frage nach der Zeit des Service, um das Alter eines Status zu messen |
| `command.schema.json` | Kommandos UI→Service und Antwortformat |
| `access.schema.json` | Anmeldung und Rollen (ADR-0028) |
| `event.schema.json`   | Ereignisse Service→UI: was geschehen ist |
| `health.schema.json`  | HTTP-Bereitschaft für Installation und Update |
| `tool.schema.json`    | Werkzeugtabelle, Werkzeugtypen und verlangtes Werkzeug |
| `zero.schema.json`    | Nullpunkte und ihr Verlauf (ADR-0030) |
| `probe.schema.json`   | Antasten: Abläufe, Signale und Ergebnis (ADR-0031) |
| `commissioning.schema.json` | Inbetriebnahme: Nachweise, was gerade zu tun ist, Berichtigungen (ADR-0042) |
| `program.schema.json` | HTTP-Programmablage, Fehlerantworten und Ergebnis der Startprüfung |
| `profile.schema.json` | Schema der TOML-Maschinenprofile (ADR-0003) |
| `preview.schema.json` | Vorschau-Geometrie für die 3D-Bahndarstellung (ADR-0006) |
| `profile-management.schema.json` | HTTP-Vertrag für Profile, Entwürfe und Aktivierung |
| `log.schema.json`     | Protokoll: Eintrag der Monatsdatei und HTTP-Antwort |
| `backup.schema.json`  | Sicherung: was darin steht, und was sich beim Zurückspielen ändert (ADR-0033) |
| `stick.schema.json`   | USB-Sticks am Rechner der Maschine |
| `machine-process.schema.json` | Interne Verbindung zwischen Service und Maschinenprozess (ADR-0023) |
| `machine-start.schema.json` | Interne Verbindung zwischen Service und Starter: LinuxCNC starten und beenden (ADR-0033) |
| `examples/`           | Validierbare Beispieldokumente als Referenz |

Das Service-Paket liefert dieselben Schemata mit. Unter
`service/src/api/contracts/` liegt dafür je Datei ein Verweis hierher. Fehlt
einer, schlägt `service/tests/test_contracts.py` an.

## HTTP-Schnittstelle

Basis: `http://127.0.0.1:8400/api/v1`, im Netz siehe [Zugang](#zugang). Programme liegen ausschließlich unter
`~/.xoriancnc/programs/`. Ein Name ist ein ASCII-Basisdateiname gemäß
`common.schema.json#/$defs/program_name`; Pfadbestandteile, absolute Pfade und
URL-dekodierte Escape-Versuche werden abgewiesen.

| Methode & Pfad | Erfolg | Zweck |
|----------------|--------|-------|
| `GET /health` | `200 application/json`, `health.schema.json` | Kompakte Bereitschaft von Service und LinuxCNC; bei nicht bereitem LinuxCNC `503` mit demselben Vertragskörper |
| `GET /programs` | `200 application/json`, `program_list` | Nach Name aufsteigende Programmliste (Name, Byte-Größe, Änderungszeitpunkt) |
| `PUT /programs/{name}` | `201 application/json`, `program_upload` | Programm anlegen oder die genannte [Fassung](#fassung) ersetzen; Body ist `text/plain; charset=utf-8`, höchstens 1 MiB |
| `GET /programs/{name}` | `200 text/plain; charset=utf-8` | Unveränderter G-Code-Text eines Programms, seine Fassung steht im Kopf `ETag` |
| `DELETE /programs/{name}` | `204` | Programm löschen, und zwar die [Fassung](#fassung) in `If-Match`; keine Antwortnutzlast |
| `GET /programs/{name}/preview?max_deviation_mm=0.05` | `200 application/json`, `preview.schema.json` | Vorschau-Geometrie eines gespeicherten Programms |
| `POST /programs/{name}/preview?max_deviation_mm=0.05&paths=false` | `200 application/json`, `preview.schema.json` | Vorschau eines Entwurfs, etwa um ihn zu prüfen. Body wie bei `PUT`, gespeichert wird nichts. Mit `paths=false` ist `paths` leer, denn die Bahn kann viele Megabyte groß sein |
| `GET /loaded-program` | `200 text/plain; charset=utf-8` | Text der Laufkopie, also der Fassung, die LinuxCNC geöffnet hat |
| `GET /loaded-program/preview` | `200 application/json`, `preview.schema.json` | Vorschau der Laufkopie. Im Lauf ist es die vom Start |
| `GET /profiles` | `200 application/json`, `profile_list` | Profile mit Entwurfs- und Aktivstatus |
| `GET /profiles/{name}` | `200 text/plain; charset=utf-8` | Unveränderter TOML-Text eines Profils, seine Fassung steht im Kopf `ETag` |
| `GET /profiles/{name}/activated` | `200 text/plain; charset=utf-8` | Wortlaut, mit dem das aktive Profil aktiviert ist, auch wenn in der Datei inzwischen etwas anderes steht oder es sie nicht mehr gibt. Sonst `404` |
| `PUT /profiles/{name}` | `200 application/json`, `profile_put` | TOML als Entwurf speichern, auch unvollständig. Nur unter einem neuen Namen oder über die genannte [Fassung](#fassung) eines Entwurfs: Ein Profil, das gilt oder schon einmal galt, ist schreibgeschützt (`400`, `invalid_params`) |
| `DELETE /profiles/{name}` | `200 application/json`, `profile_delete` | Einen Entwurf löschen, und zwar die [Fassung](#fassung) in `If-Match`, auch einen, der sich nicht mehr lesen lässt. Ein Profil, das gilt oder schon einmal galt, ist geschützt (`400`, `invalid_params`) |
| `POST /profiles/{name}/validate` | `200 application/json`, `profile_validation` | Vollständige Prüfung mit strukturierten Fehlern und Warnungen |
| `POST /profiles/{name}/activate` | `202`, `profile_activation` | Anfrage: `profile_activation_request`. Wechsel auf ein vollständiges Profil beginnen; bei Sicherheitsablehnung `409`. Verlauf und Ergebnis stehen im Statusfeld `profile_activation` |
| `POST /profiles/{name}/detect` | `200 application/json`, `controller_detection` | Aktion `controller.detect`: Welche Karte meldet sich? |
| `POST /profile-edit` | `200 application/json`, `profile_edit` | Anfrage: `profile_edit_request`. Rechnet aus, wie ein Profiltext mit einzelnen Änderungen lautet, und nennt seine Werte. Gespeichert wird nichts |
| `GET /log?month=…&limit=…` | `200 application/json`, `log` | Neueste Einträge des Protokolls; ohne `month` der laufende Monat, `limit` höchstens 1000, Standard 200 |
| `GET /log/{month}` | `200 application/x-ndjson` | Protokolldatei eines Monats zum Speichern, ein Eintrag je Zeile |
| `GET /backup` | `200 application/gzip` | [Sicherung](#sicherung-und-usb-sticks) aller Daten, ihr Name steht in `Content-Disposition` |
| `POST /restore/check` | `200 application/json`, `restore_plan` | Body ist eine Sicherung, höchstens 256 MiB. Prüft sie und sagt, was sich ändern würde. Geändert wird nichts |
| `POST /restore` | `202 application/json`, `restore_started` | Anfrage: `restore_request`. Spielt zurück, was `plan_id` nennt, nur bei ausgeschalteter Maschine, sonst `409` |
| `GET /sticks` | `200 application/json`, `stick_list` | Eingesteckte USB-Sticks mit ihren Programmen und Sicherungen |
| `GET /sticks/{stick}/files/{path}` | `200 application/octet-stream` | Eine Datei vom Stick, höchstens 256 MiB |
| `PUT /sticks/{stick}/files/{name}` | `201 application/json`, `written` | Datei auf den Stick schreiben, höchstens 256 MiB. Steht dort schon eine andere, `409` mit `text_outdated` |

Programm-HTTP-Fehler haben die Form aus
`program.schema.json#/$defs/http_error`: `{ "error": "<code>", "reason":
"<code>", "message": "…", "line": <optional> }`. Profil-HTTP-Fehler
folgen dagegen `profile_error` aus `profile-management.schema.json`:
`{ "v": 1, "reason": "<code>", "message": "…" }`. `reason` ist jeweils
der maschinenlesbare Vertragswert. Ungültige Namen, Bodies und Query-Werte
liefern `400`, fehlende Programme oder Profile `404`. Fehler im Programm liefern beim Hochladen und bei
der Vorschau `422` mit einer Meldung und, falls verfügbar, der 1-basierten Zeilennummer:
`program_invalid`, wenn es gesperrte Befehle enthält oder die Vorschau es nicht lesen kann,
`preview_limit`, wenn es endlos oder sehr groß ist. Was am G-Code nicht stimmt, sagt die
Meldung im englischen Wortlaut von LinuxCNC. `500` mit `internal_error` heißt: Am Programm
liegt es nicht. Ein zweiter Versuch kann gelingen, etwa wenn der Rechner überlastet war.

Regeln zur Vorschau (ADR-0006): Die Geometrie erzeugt ausschließlich der
Service über den LinuxCNC-Interpreter im Vorschau-Modus — Bögen werden
serverseitig mit der Sehnentoleranz `max_deviation_mm` (Standard 0,05 mm, mindestens
0,005 mm) tesselliert. Koordinaten sind **Maschinenkoordinaten der Werkzeugspitze** in mm:
Der Nullpunkt (WCS und `G92`) ist eingerechnet. Bei aktiver Längenkorrektur
(`G43`) steht die Z-Achse selbst um die Werkzeuglänge höher. Die Bahn beginnt dort,
wo die Achsen gerade stehen.
`points` ist ein flaches Koordinatenfeld und wird in der UI direkt als
`Float32Array` in eine Three.js-`BufferGeometry` übernommen. Den gefahrenen Weg nennt
`program.path_index` aus dem Status-Stream: Alle Pfade davor sind gefahren.

Jede Vorschau rechnet in einem eigenen Prozess, mit höchstens 15 s Rechenzeit, 600 MiB
Speicher und zwei Millionen Punkten (ADR-0026). Der Service merkt sich die letzten
Ergebnisse, solange sich Programm, Nullpunkte, Werkzeuge und Startlage nicht ändern. Zum
geladenen Programm rechnet er immer nur die neueste, eine überholte bricht er ab.

### Fassung

Grundlage ist ADR-0044. Jede Antwort mit dem Text eines Programms oder Profils nennt im Kopf `ETag` seine
Fassung, jede Antwort auf ein `PUT` die neue. Wer einen Text ersetzt, nennt im Kopf `If-Match` die Fassung, die er
gesehen hat:

- **Ohne `If-Match` legt `PUT` nur an.** Steht unter dem Namen schon ein anderer Text, antwortet der Service mit `428`.
- **Mit `If-Match` ersetzt es genau diese Fassung.** Steht dort inzwischen etwas anderes oder nichts mehr, antwortet er mit
  `412`. `*` nimmt er nicht an.
- In beiden Fällen ist `reason` `text_outdated`, gespeichert ist nichts, und `ETag` nennt die Fassung, die jetzt dort
  steht. Fehlt der Kopf, steht dort nichts. Der Client fragt den Bediener und schickt die Anfrage dann mit dieser Fassung
  noch einmal.
- Steht dort schon genau der neue Text, ist die Anfrage erfüllt. So lässt sie sich wiederholen, wenn nur die Antwort
  verloren ging.

**Auch `DELETE` verlangt sie,** für Programme und für Entwürfe: ohne `If-Match` antwortet der Service mit `428`, mit einer
anderen Fassung mit `412`. Lässt sich ein Text nicht lesen, etwa weil er kein UTF-8 ist, nennt die Ablehnung von `GET` seine
Fassung, und die Liste der Profile nennt sie je Profil (`version`). So lässt sich auch das löschen. Kennt selbst der Service
keine, weil die Platte nicht antwortet, geht es ohne.

Vergleichen und Ändern sind ein Schritt: Von zwei Anfragen mit derselben Fassung gelingt höchstens eine.

### Sicherung und USB-Sticks

Grundlage ist ADR-0033. Alle diese Anfragen brauchen die Rolle `operator`. Fehler haben die Form `error` aus
`backup.schema.json`.

Eine **Sicherung** enthält Profile, Nullpunkte, Werkzeuge, Nachweise, Programme und Protokoll, nie ein Kennwort oder einen
Schlüssel. Zuletzt steht darin ein Verzeichnis mit der Prüfsumme jeder Datei. Fehlt es, weil jemand den Stick zu früh
herauszog, passt eine Summe nicht oder ist eine Datei zu viel, gilt die ganze Sicherung nicht.

**Zurückspielen** geht in zwei Schritten: `POST /restore/check` nimmt die Datei an und sagt je Bereich, was neu ist, was
anders und was danach fehlt. `POST /restore` führt genau das aus. Ein Plan gilt nur, solange sich nichts
davon geändert hat, sonst `409` mit `check_outdated`. Das Protokoll bleibt, wie es ist, nur fehlende Monate kommen dazu.

SAFETY: Vorher sichert der Service den jetzigen Stand. Danach gelten alle Nullpunkte als unbestätigt, und welche Teile auf
dem Tisch stehen, gilt als unbekannt. Zwischen Sicherung und heute kann jemand alles umgespannt haben. Nachweise der
Inbetriebnahme beschreiben die Maschine und nicht die Daten: Gibt es hier schon welche, bleiben sie. Eine andere Maschine
bekommt sie nie aus einer Sicherung.

**USB-Sticks** hängt das System von selbst ein. `GET /sticks/{stick}/files/{path}` liefert nur, was die Liste nennt.
Geschrieben wird immer ganz oben auf dem Stick. Die Antwort kommt erst, wenn die Datei wieder gelesen dasselbe ergibt.

## Status, Meldungen und Alter der Werte

Grundlage ist ADR-0034.

**Status Feld für Feld.** `invalid` nennt die Felder, die sich gerade nicht lesen lassen. Sie
fehlen in `data`, und ihr früherer Wert gilt nicht mehr. Alle anderen stimmen. Ist ein Feld
wieder lesbar, steht es in derselben Nachricht, in der es aus `invalid` verschwindet.

**Alter.** `sent_at` ist die Zeit, zu der die Maschinenwerte gemessen wurden, in
Millisekunden. Sie steigt auch dann nicht, wenn der Service läuft, aber von der Maschine nichts
Neues weiß. Ihr Nullpunkt sagt nichts: Vergleichen lassen sich nur zwei Werte derselben
Verbindung. Die UI schickt mit jedem Kommando das letzte `sent_at` als `seen_at` zurück.

Wie alt ein Status ist, misst die UI mit `clock.request`. Der Service antwortet mit der Zeit
(`now`), zu der die Frage ankam. Seit dem Absenden der Frage um `asked` ist bei ihm höchstens so
viel Zeit vergangen wie auf dem Gerät. Ein Status ist also höchstens `(now − sent_at) + (jetzt −
asked)` alt. Eine träge Leitung macht diese Grenze größer, nie kleiner.

SAFETY: Ist `seen_at` älter als 2 s, lehnt der Service jedes Kommando ab, das nicht anhält
(`not_executed`), `jog.start`, `jog.renew`, `program.resume` und `tool_change.confirm` schon ab
0,5 s.
`machine.disable`, `program.stop` und `jog.stop` kommen nie zu spät und
scheitern an keinem Feld, das sie nicht brauchen.

Hinter einer trägen Leitung kämen die Erneuerungen eines gehaltenen Jogs noch an, wenn der
Knopf längst losgelassen ist, denn der Stopp ist genauso spät. Die Frist von 0,5 s zählt für
ihn deshalb höchstens ab 0,2 s nach `seen_at`. So bremst die Achse spätestens 0,7 s nach dem
Loslassen, gleich was die Leitung tut. Ebenso verfallen `tool_change.confirm` und `program.resume`,
die im Maschinenprozess nach derselben Frist nicht mehr gelten: Wer nichts geschehen sieht, hält noch
einmal, und das zweite „Fortsetzen“ käme erst beim nächsten `M0` an.

**Stopp.** Ein Kommando, das anhält, bestätigt der Service zweimal: `command.received` sofort,
`command.response` erst, wenn die Achsen stehen. Nur bei `jog.stop` kommt auch die zweite sofort und
heißt: Die Achse bremst. Bleibt die Antwort aus, weil die Verbindung
abriss, schickt die UI es mit derselben `id` und `resent: true` noch einmal. Hat das erste schon
gewirkt, hält der Service nicht ein zweites Mal an. Sonst träfe es eine Arbeit, die inzwischen
jemand anders begonnen hat. Eine `id` ohne `resent` ist immer ein neues Kommando. Beide
Nachrichten tragen dieselbe `id`: Erst `type` sagt, ob die Maschine schon steht.

SAFETY: Die `id` muss zufällig sein. Zählte jede Seite ihre Kommandos ab 1, hielte der Service den
Stopp des einen Geräts für den des anderen und führte ihn nicht aus. Er vergleicht deshalb auch
Gerät und Aktion und erinnert sich nur 90 s lang.

**Meldungen.** Ein Ereignis sagt, was geschehen ist, nie was gilt. `number` läuft seit dem
Dienststart fort. Jede neue Verbindung bekommt die letzten 50 noch einmal, die älteste zuerst.
Dieselbe `event_id` ist dasselbe Ereignis. Eine Lücke in den Nummern heißt: Dazwischen fehlen
welche, sie stehen im Protokoll. `sender` unterscheidet, was der Service sagt und was LinuxCNC
meldet. Häufige Meldungen von LinuxCNC übersetzt der Service, dann steht der englische Wortlaut in
`original`. Die UI zeigt beide, denn suchen lässt sich nur nach dem Wortlaut. Eine Ablehnung und eine
gescheiterte Vorschau haben nur einen Text. Dort steht er in Klammern dahinter.

**Offene Bestätigungen** stehen im Statusfeld `pending`, bis jemand bestätigt oder die Maschine
nicht mehr wartet. Bisher gibt es nur den Werkzeugwechsel.

**Achsen.** `axes` nennt je Achse Verfahrweg, Höchstgeschwindigkeit und die Referenzfahrt aus dem
aktiven Profil. Die UI rechnet daraus die Jog-Geschwindigkeit in mm/min aus und sagt vor einer
Referenzfahrt, welche Achse wann wohin fährt. Verbindlich prüft weiter der Service.

SAFETY: Steht eine Achse laut `io.limits` schon auf ihrem ausgelösten Referenzschalter, fährt LinuxCNC
zuerst von ihm weg, gegen die Richtung aus `axes`. `axis.home` lehnt der Service dann mit
`confirmation_required` ab, bis `on_switch` jede dieser Achsen nennt. Das heißt: Jemand hat
nachgesehen, und sie steht wirklich dort. Nennt es eine, deren Schalter gar nicht ausgelöst ist, fährt
auch nichts: Dann widersprechen sich Mensch und Schalter, und er ist wohl defekt. Sind die Schalter
nicht lesbar (`internal_error`), fährt ebenfalls nichts.

SAFETY: Eine Achse ohne Referenzschalter (`homing.method` ist `manual`) bekommt ihre Referenz dort, wo sie
steht, und bewegt sich dabei nicht. `axis.home` lehnt mit `confirmation_required` ab, bis `at_mark` sie nennt. Das
heißt: Jemand hat sie an ihre Marke gestellt.

SAFETY: Drückt der Taster gegen ein Teil oder ein Werkzeug auf den Messtaster, hält LinuxCNC auch eine Referenzfahrt nicht
an: Es achtet nur darauf, wo eine Berührung beginnt (B-378). Fährt dabei X, Y oder Z nach unten, bevor Z oben ist, lehnt
`axis.home` deshalb mit `confirmation_required` ab, bis `untouched` jeden nennt, der ausgelöst ist. Das heißt: Jemand hat
nachgesehen, er berührt nichts, und nur sein Kabel ist ab. Der bessere Weg ist, zuerst Z zu referenzieren.

Ist ein Endschalter ausgelöst, lässt sich die Maschine nicht einschalten. `axis.leave_limit` fährt die Achse dann
langsam ein kurzes Stück von ihm weg. Hängen beide Endschalter an einem Eingang, kann nur der Bediener wissen, wohin.

SAFETY: Danach wacht der Maschinenprozess über jeden Abschnitt der Fahrt (ADR-0025). Löst ein Schalter
erst später aus oder geht er aus, bevor seine bestätigte Achse an der Reihe ist, endet die
Referenzfahrt, bevor diese losfährt. Klemmt er, oder findet sie ihn nicht wieder, endet sie nach 25 mm
und dem Bremsweg, und spätestens nach dem ganzen Verfahrweg. Wackelt er, endet sie ebenfalls. Löste er dabei
an zwei verschiedenen Stellen aus, geht auch die Maschine aus, denn LinuxCNC hielte die Achse sonst weiter für
referenziert. Jedes davon meldet `sequence_failed`.

**Spindel und Werkzeug.** `spindle.at_rest` sagt gemessen, ob die Spindel steht. Ohne frischen Messwert
ist es `null`, denn `direction: "stopped"` heißt nur, dass sie ausgeschaltet ist. Dass sie stand, bevor
LinuxCNC sie zuletzt ein- oder ausschaltete, zählt nicht. Soll sie drehen und antwortet der Umrichter
einmal nicht, ist es sofort `null`: Sie kann seitdem angelaufen sein. `tool.doubtful_numbers` nennt nach
abgebrochenen Wechseln die Werkzeuge, die vielleicht schon stecken, 0 für keines. Sonst ist es leer.

**Warteschlange.** Jede Verbindung hat ihre eigene. Vom Status schickt der Service nur den
neuesten, Antworten und Ereignisse der Reihe nach. Liegen 200 davon, trennt er die
Verbindung. Alle 5 s schickt er einen Ping; bleibt die Antwort 2,5 s aus, trennt er auch.

**Zahl der Verbindungen.** Am Maschinenrechner bleiben höchstens 32 offen, im Netz 32 je Gerät und
256 zusammen. Am Rechner schließt der Service die überzähligen: Angemeldete bleiben, von den
übrigen fallen die ältesten zuerst. Im Netz nimmt er weitere nicht an. Das eine zählt nicht zum
anderen, ein volles Netz sperrt also niemanden an der Maschine aus.

## Meilenstein 4: Programmablage, Lauf und Vorschau

Die `program.*`-Kommandos werden ausschließlich über WebSocket
korreliert. Der Status-Teilbaum `program` enthält neben Datei, Zeile und
Zeilenzahl den vom Service bestimmten Fortschritt; die UI berechnet ihn nicht
selbst. `preview_revision` erhöht sich, wenn zum geladenen Programm eine andere Vorschau
gehört: nach dem Laden und nach Änderungen an Nullpunkten oder Werkzeugen, beim Start
auch, wenn irgendein Client noch eine Bahn von einer anderen Startlage zeigt. Clients
verwerfen dann ihren bisherigen Vorschau-Schnappschuss und laden ihn erneut. Unter
derselben Nummer bekommen alle dieselbe Vorschau: im Lauf und danach die vom Start, bis
sich Programm, Nullpunkt oder Werkzeug ändern.

`program.state` sagt, was aus dem geladenen Programm geworden ist: `none`,
`loaded`, `active`, `finished`, `aborted` oder `failed`. Ob ein aktives Programm
fährt, pausiert oder auf ein Werkzeug wartet, sagt `activity`.

Das Ereignis `program_ended` nennt Programmname, Ausgang
(`outcome`) und letzte Zeile. Es kommt für jeden Lauf genau einmal, auch nach
Stopp, Not-Aus und Ausfall der Steuerung.

**Hinweise.** Was ein Programm mit `MSG` oder `DEBUG` ausgibt, kommt als Ereignis `message`
mit `severity: "info"` und `sender: "linuxcnc"`, nach den ersten 30 höchstens zehnmal je
Sekunde. Danach nennt eines, wie viele fehlen.

**Laufkopie.** `program.load` legt eine Kopie an, und nur sie öffnet LinuxCNC. `PUT` und
`DELETE` sind deshalb jederzeit erlaubt, auch im Lauf. Weicht die gespeicherte Datei ab,
sagt das `program.source` (`changed` oder `deleted`). `program.checksum` und
`program.loaded_at` nennen die geladene Fassung. Neu geladen wird nur auf Kommando.

**Startprüfung.** `program.check` prüft die Laufkopie vom jetzigen Stand der Maschine aus.
Es ist erlaubt, wann `program.start` erlaubt ist, und bewegt nichts. Die Antwort kann bis
zu 25 s dauern und trägt in `data` das Dokument
`program.schema.json#/$defs/program_check`:

| `findings[].code` | `severity` | Bedeutung |
|---|---|---|
| `travel_exceeded` | `block` | Die Bahn verlässt den Verfahrweg einer Achse |
| `tool_missing` | `block` | Ein Werkzeug steht nicht in der Werkzeugtabelle, auch das schon eingesetzte. Für einen Probelauf muss auch das in der Spindel darin stehen, gleich ob das Programm es benutzt |
| `unsafe_code` | `block` | Das Programm schreibt Dateien oder führt Befehle des Rechners aus |
| `unsupported_code` | `block` | Ein Befehl, den es hier nicht gibt, der eine Schutzfunktion abschaltet (`M53 P0`) oder der die Bahn unprüfbar macht: `M61`, `M99` im Hauptprogramm, `M98` mit `L`, `M100` bis `M199`, `M6` ohne `T`, `G10 L0`, Splines, mehrere Umdrehungen in einem Bogen bei `G64 P`, ein voller Kreis nach bestimmten Halbkreisen, ein voller Kreis, den LinuxCNC bei `G41` oder `G42` auslässt, ein Vorschub im selben Satz wie `M6` oder `M66`, Drehzyklen (`G70` bis `G72`), die in LinuxCNC unfertigen Bohrzyklen `G87` und `G88`, ein berechneter Befehl wie `M#1`, kein Programmende, `%` bei eingeschalteter Radiuskorrektur |
| `spindle_unable` | `block` | Das kann die Spindel laut Profil nicht: `M4`, `G74` und `G84` ohne Ausgang für die Drehrichtung, `G33`, `G33.1`, `G76` und `G95` an jeder Karte, denn einen Drehgeber an der Spindel kennt das Profil noch nicht. `M19` und `G96` gibt es an keiner. Oder ein Vorschub käme, während sie mit der Drehzahl 0 laufen soll, weil das Programm `S0` nennt, auch wenn jemand sie vorher von Hand eingeschaltet hat, oder gar kein `S` und zurzeit keines gilt |
| `probe_in_spindle` | `block` | Das Programm schaltet die Spindel ein, während der Taster darin steckt oder noch stecken kann, etwa weil es vorher kein Werkzeug wechselt. Oder es fährt mit ihm im Vorschub und tastet nirgends mit ihm an (ADR-0031). Ein Probelauf und „Sicher anfahren“ gehen mit ihm nie: Dort führe er zur Seite, bevor ihn jemand wechselt (ADR-0032) |
| `depends_on_start` | `block` | In dieser Laufart geht es nicht (ADR-0032). Das Programm zählt oder tastet von dort aus, wo das Werkzeug beim Start steht, und sei es erst bei einem späteren Schnitt. Oder es steht nicht fest, wo es zum ersten Mal schneidet. Oder es tastet an, und im Probelauf berührt der Taster nichts |
| `tool_length_zero` | `confirm` | Ein Werkzeug hat die Länge 0, und es kommt auf sie an: Das Programm benutzt `G43`, oder es arbeitet nicht nur mit diesem einen. Das zählt auch, wenn beim Start ein anderes steckt oder laut Steuerung keines |
| `tool_length_mismatch` | `confirm` | Ein Werkzeug arbeitet mit der Länge eines anderen: Nach dem Wechsel fehlt ein `G43`, oder das `H` ist falsch. Setzt das Programm seinen Nullpunkt selbst, zählt jede andere Länge als die, mit der es das tat. Auch eine Korrektur, die X oder Y verschiebt (`G43.1 X…`), gehört hierher, außer das Werkzeug selbst hat diesen Versatz |
| `tool_length_unused` | `confirm` | Das Programm fährt ohne Längenkorrektur auf eine Höhe über dem Werkstück, auch im Eilgang, obwohl das Werkzeug laut Tabelle eine Länge hat. Oder laut Steuerung steckt gar keines, und in der Tabelle gibt es Längen. Das stimmt nur, wenn Z mit genau diesem Werkzeug und ohne Korrektur gesetzt ist |
| `tool_data_differs` | `confirm` | LinuxCNC rechnet bei einem benutzten Werkzeug mit anderen Maßen, als in der Werkzeugtabelle stehen. Das bleibt nach `G10 L1`, `L10` oder `L11` so, bis jemand die Tabelle speichert |
| `tool_length_changed` | `confirm` | In einem Nullpunktsystem, das das Programm benutzt, hat jemand Z mit dem Knopf genullt, und LinuxCNC rechnet seither bei diesem Werkzeug um mehr als 0,5 mm kürzer. Entweder die Länge oder der Nullpunkt stimmt nicht mehr, außer unter derselben Nummer steckt ein anderer Fräser (ADR-0030). Lief danach ein bestätigtes Programm bis zu seinem Ende, fragt es nicht mehr |
| `tool_table_changed` | `confirm` | Das Programm ändert Werkzeuglängen (`G10 L1`), die Bahn danach ist unbekannt |
| `tool_change_aborted` | `confirm` | Der letzte Werkzeugwechsel wurde abgebrochen, und das Programm fährt mit dem Werkzeug los, das LinuxCNC noch in der Spindel vermutet, oder mit einer leeren. Danach fragt es nicht |
| `low_start` | `confirm` | Das Programm fährt zuerst zur Seite, in der Höhe, in der das Werkzeug gerade steht, und will danach selbst höher sein. Nach einem „Stopp" im Werkstück zöge es den Fräser quer hindurch. Ist der letzte Lauf abgebrochen und war Z seither nicht ganz oben, kommt die Frage immer, außer das Programm fährt Z zuerst dorthin. Vor `M6` geschieht das von selbst. Sie kommt auch mit Z ganz oben, wenn eine Fahrt des Programms tiefer an einer Stelle vorbeiführt, an der ein anderes oder es selbst von einem anderen Nullpunkt aus gefräst oder jemand genullt hat, als dort Luft war. Ebenso, wenn es vor dem ersten Schnitt tiefer über sein eigenes Teil fährt als danach oder als die Kante, an der jemand dort genullt hat. Nach einem abgebrochenen Lauf steht sie zweimal in der Liste, wenn das Programm auch weiter hinten zu tief an etwas vorbeifährt. Weiß der Service nicht, was auf dem Tisch steht, genügt es, dass es nicht zuerst ganz oben über sein eigenes Teil fährt (ADR-0030). In jeder Laufart kommt sie, wenn ein Werkzeug selbst ganz oben noch in ein Teil hineinreicht und darüber fährt, sei es eines, das der Service kennt, oder das eigene dieses Programms. Ohne `line` ist das der Weg zum ersten Schnitt, bevor das Programm beginnt (ADR-0032) |
| `zero_from_position` | `confirm` | Das Programm legt seinen Nullpunkt mit `G92` oder `G10 L20` dorthin, wo die Maschine beim Start steht |
| `slanting_move` | `confirm` | X und Y fahren mit, obwohl der Satz keine von beiden nennt, auch auf dem Weg nach oben vor `M6`. Das geschieht nach einem `G40` ohne Weg und nach einer neuen Drehung (`G10 … R`) bei aktivem `G52` oder `G92` |
| `wcs_changed` | `confirm` | Das Programm fräst in einem anderen Nullpunktsystem, als der Bediener erwartet. Wählt es selbst keines, zählt das zuletzt gewählte oder bestätigte. Kam beim Wählen eine Fehlermeldung oder ein „Stopp“, zählen das alte und das neue. Dazu zählt, worin er zuletzt von Hand gewählt oder genullt hat. Dass es in seinem auch einmal hochfährt oder parkt, genügt nicht |
| `shift_active` | `block` | Es gilt eine Verschiebung (`G52`, `G92`), und mit ihr führe das Programm woandershin als ohne sie. Oder es holt mit `G92.3` eine zurück, die ausgesetzt war. Programme starten nur ohne (ADR-0037): In MDI `G92.1` eingeben. Mit `preview_failed` sperrt jede, denn niemand weiß, ob das Programm sie zurücknimmt |
| `shift_changed` | `confirm` | Seit der Bediener den Nullpunkt zuletzt gesehen hat, hat jemand in MDI eine Verschiebung eingegeben oder zurückgenommen, auch wenn sich dabei nichts geändert hat oder sie schon wieder weg ist, oder mit `M98` ein Unterprogramm aufgerufen. Oder ein Programm hat mit `G92` selbst genullt, auch wenn es danach aufräumt, oder am Ende eine Verschiebung stehen lassen, unter der es nicht mehr fräst. Sie wirkt in jedem Nullpunktsystem, deshalb kommt die Frage in jedem einmal. Nicht gefragt wird, wer genau die zurücknimmt, die `shift_active` oder `shift_ignored` ihm gerade genannt hat |
| `origin_changed` | `confirm` | Ein Nullpunkt, eine Drehung oder eine Stelle für `G28` oder `G30` liegt anders, als der Bediener sie zuletzt gesehen hat: Ein Programm hat sie geändert, oder jemand hat in MDI `G10` eingegeben, auch wenn die Zahl dabei dieselbe blieb. Nennt die Zeile ein anderes Nullpunktsystem als das, das gerade gilt, zählt sie für beide. Oder es ist unklar, wo ein Nullpunkt liegt: Beim Setzen galt eine Verschiebung, eine Drehung, die der Bediener nicht kannte, oder der Versatz eines anderen Werkzeugs, es lief nicht bis zu seinem Ende, oder der Service hat nach einem Update keine Notiz mehr |
| `probing` | `confirm` | Das Programm tastet an, die Bahn danach ist unbekannt |
| `tapping` | `confirm` | Gewinde mit `G33.1`: Beim Umkehren läuft die Spindel nach, die Achse fährt tiefer als programmiert |
| `tapping_cycle` | `confirm` | Gewinde mit `G74` oder `G84`: Spindel und Achse sind nicht gekoppelt |
| `spindle_off` | `confirm` | Das Programm fährt im Vorschub, während die Spindel steht: vor dem ersten `M3` oder `M4`, nach `M5` oder nach einem Werkzeugwechsel, denn `M6` schaltet sie aus. Auch `M72` und das Ende eines Unterprogramms mit `M73` tun das vielleicht. `message` nennt, wo sie zuletzt ausging. Läuft sie beim Start schon, zählt das bis dahin. Gefragt wird bei jedem Vorschub zur Seite oder nach unten, nur nicht, wenn Z dabei ganz oben bleibt. Wie hoch das Teil reicht, weiß der Service nicht. Antasten (`G38`) zählt nicht, danach fragt `probing`. Es gilt ab `line` bis zum nächsten `M3` oder `M4`. Weitere solche Stellen nennt `message` |
| `spindle_speed_unset` | `confirm` | Die Spindel läuft, und sei es nur in einer Pause, ohne dass das Programm ein `S` genannt hat. LinuxCNC nimmt dann die letzte Drehzahl aus einer MDI-Zeile. Nach jedem Programm und nach „Stopp" gilt keine mehr, nach einem Werkzeugwechsel in MDI, auch mit `M61`, nur eine, die in derselben Zeile steht. Oder sie läuft nach einem Werkzeugwechsel mit einer Drehzahl, die für ein anderes Werkzeug genannt ist: Das Programm nennt kein neues `S`, oder `M72` oder `M73` holt das alte zurück. Für das neue Werkzeug gilt, was in der Zeile des Wechsels oder danach steht. Vor ihr genannt, zählt ein `S` nur, bis das Werkzeug ein eigenes hat, und nur, wenn sich noch nichts damit gedreht hat. Lässt sie sich nur ein- und ausschalten, fragt danach niemand, dort ändert das `S` nichts. Mit `M3` und `M4` ist es ebenso, gefragt wird nur in einem Programm mit `M4`. Auch hier nennt `message` die weiteren Stellen |
| `spindle_speed_limited` | `confirm` | Das Programm nennt eine Drehzahl außerhalb von `rpm_min` bis `rpm_max`, auch wenn sich damit nichts zu drehen scheint (B-287). LinuxCNC nimmt die nächste erlaubte und sagt nichts. Ebenso, wenn es höchstens ein Vierhundertstel von `rpm_max` ist: Dann sollte wohl ein Punkt die Tausender trennen, und `S12.000` sind 12 U/min (B-283). Oder welche es ist, rechnet erst LinuxCNC aus, und noch im selben Satz oder gleich danach holt `M72` oder `M73` die alte zurück (B-290). Lässt sich die Spindel nur ein- und ausschalten, stellt jemand sie von Hand ein |
| `unset_parameter` | `confirm` | Das Programm liest einen Wert, den es nicht selbst gesetzt hat, etwa `#100`. Geprüft ist es für 0 |
| `preview_failed` | `confirm` | Ohne Vorschau ist nichts davon geprüft, auch nicht, ob sich die Spindel dreht |
| `slanting_move_in_air` | `note` | Dasselbe wie `slanting_move`, aber die ganze Fahrt liegt höher als jeder Schnitt davor |
| `corners_rounded` | `note` | Das Programm schaltet mit `G64` ohne `P` die Bahntoleranz ab. LinuxCNC rundet dann jede Ecke, so weit es will, und die Vorschau zeigt das nicht |
| `shift_ignored` | `note` | Es gilt eine Verschiebung, aber das Programm fährt ohne sie: Es nimmt sie selbst zurück oder bestimmt eine eigene |

`note` ist nur ein Hinweis und braucht keine Bestätigung.

*Gesehen* hat der Bediener einen Nullpunkt, wenn er ihn mit einem Knopf gesetzt hat oder wenn ein bestätigtes Programm
dort fräste und bis zu seinem Ende lief, und nur in den Achsen, die es dabei fährt. Nach einem „Stopp“ kommt jede dieser
Fragen noch einmal, ebenso, solange ein Programm in einem Nullpunktsystem nur fährt und nicht fräst. Mit `preview_failed`
ist nichts davon bestätigt.

**Frühere Teile.** Handelt ein `low_start` von einem Teil, das der Service außer dem dieses Programms noch auf dem Tisch
vermutet, nennt `other_parts` alle, die er noch kennt: den Bereich auf dem Tisch (`region`), welches Programm dort zuletzt
gefräst hat, `null` nach einem Nullen, und in welchem Nullpunktsystem. In welchen Bereichen kein früheres Teil mehr steht,
sagt ihm `program.forget_parts` mit ihren Nummern und dieser `check_id`. Er vergisst genau die, und die nächste Prüfung
fragt dort nicht mehr. Was am Nullpunkt dieses Programms steht, ist nie darunter, und was er von einem freien Weg weiß,
bleibt. Hat in einem davon seither jemand gefräst oder genullt, bleibt er ebenfalls. Erlaubt ist es, wann `program.check`
erlaubt ist (ADR-0030).

SAFETY: Der Service kann nicht nachsehen, und in einem Bereich, den er vergessen hat, warnt der Startdialog nicht mehr. Die UI
fragt deshalb nach dem Bereich und nicht nach dem Programm: Es kann dort eine ganze Reihe von Teilen gefräst haben, von denen
nur das mittlere weg ist, und gleich daneben kann das eines anderen Programms stehen. Und jemand muss den Knopf eine Sekunde
lang halten. Mit `may_be_own` gekennzeichnet ist, wo auch dieses Programm fräst: Nach dem ersten Programm kommt oft ein
zweites am selben Teil, mit einem eigenen Nullpunkt. Die UI kreuzt diesen Bereich deshalb von sich aus an.

Ob ein Nullpunkt „woandershin führt“, vergleicht der Service: Er liest das Programm auch von dem
Stand aus, den der Bediener kennt. `line` ist die erste Zeile, ab der sich beide Wege trennen.

`program.start` verlangt die `check_id`, die Laufart `mode` und in `confirmed` jeden
Befund, der eine Bestätigung braucht. Der Service prüft das selbst:

| `reason` | Bedeutung |
|---|---|
| `check_outdated` | Unbekannte Kennung, oder seit der Prüfung kam ein Kommando, das Lage, Nullpunkt, Werkzeug oder Programm ändern kann. Neu prüfen |
| `start_blocked` | Ein Befund sperrt den Start |
| `confirmation_required` | Ein Befund ist nicht bestätigt |

**Fortschritt.** `progress` ist der Anteil der geschätzten Laufzeit und geht im Lauf nie
zurück. `path_index` nennt den Pfad der Vorschau, auf dem die Maschine ist, auch im
richtigen Durchlauf einer Schleife. Alle drei Werte samt `remaining_seconds` sind `null`,
wenn es keine Vorschau gibt oder die Maschine ihre Bahn verlässt.

**Geprüfter Bereich.** Verlässt eine Achse im Lauf den Bereich aus `axes`, bricht die Maschine
das Programm ab (`outcome: failed`). Das entfällt nach `probing`, `tapping`,
`unset_parameter`, `tool_table_changed` und `preview_failed`: Dort steht der Bereich nicht
fest.

## Meilenstein 5: Werkzeugtabelle und bestätigter Werkzeugwechsel

Die Werkzeugtabelle gehört dem Service und wird ausschließlich durch
`tool.table.get` und `tool.table.update` als vollständiger, revisionsnummerierter
Schnappschuss gelesen beziehungsweise ersetzt. Jeder Eintrag enthält `tool`,
`pocket`, einen geschlossenen technischen `type`-Wert, `length_mm`,
`diameter_mm` und `comment`. Doppelte Werkzeug- oder Taschen-Nummern sind
service-seitig ungültig, auch wenn JSON Schema sie nicht als Feldform erkennen
kann.

Das Statusfeld `tool_table_checksum` ist die Prüfsumme der geltenden Tabelle. Ändert sie sich,
laden Clients die Tabelle neu, auch nach einem Profilwechsel. Eine neue Tabelle erhöht auch
`preview_revision`. Gespeichert wird eine Tabelle erst, wenn LinuxCNC sie
geladen hat. Sonst bleibt überall die alte. `status.tool` enthält zusätzlich die
wirksame Längenkorrektur in `length_offset_mm`. Solange `status.position.shifted` gilt, ist in
`position.work` eine Verschiebung eingerechnet (`G52`, `G92`).

SAFETY: `tool.table.update` ersetzt die ganze Tabelle. In `based_on` steht deshalb die Prüfsumme der
Tabelle, die der Bediener vor sich hatte. Hat sich seither etwas geändert, an einem anderen Gerät oder
weil ein Programm ein Werkzeug vermessen hat, kommt `table_outdated`, und nichts ändert sich (B-95).

Rechnet LinuxCNC mit anderen Maßen als die Tabelle, etwa nach `G10 L1` in einem Programm, stehen sie in
`deviations`. Der Service merkt sie sich, LinuxCNC beginnt also auch nach einem Neustart mit ihnen. Wer
die Tabelle speichert, entscheidet: Danach gilt für beide, was in ihr steht. Nebenbei geht das nicht.
Ändert sich etwas anderes, und ein Werkzeug mit anderen Maßen geht so mit, wie es in der Tabelle steht,
lehnt der Service mit `confirmation_required` ab (B-296). Wer sich für die Maße der Tabelle entscheidet,
schickt sie unverändert zurück.

**Welches Werkzeug steckt.** LinuxCNC beginnt nach jedem Start mit einer leeren Spindel. Solange das
niemand bestätigt hat, ist `status.tool.confirmed` `false`, und `last_number` nennt das Werkzeug, das
zuletzt steckte. `tool.set_in_spindle` sagt LinuxCNC, was jemand nachgesehen hat, mit der Länge, mit der
LinuxCNC rechnet. Nichts bewegt sich dabei. Dasselbe gilt nach einem abgebrochenen Werkzeugwechsel.

**Länge aus der Z-Position.** `tool.length_reference.set` merkt sich die jetzige Höhe als Bezugshöhe. Die
leere Spindel oder ein Werkzeug bekannter Länge berührt dabei einen festen Punkt, etwa ein Endmaß auf dem
Tisch. `tool` nennt, womit. Danach nennt `tool.length_from_position` die Länge jedes Werkzeugs, das denselben
Punkt berührt. Gespeichert wird sie damit noch nicht. Gerechnet wird in Maschinenkoordinaten: Welches
Nullpunktsystem, welche Verschiebung und welche Längenkorrektur gelten, ist gleich (B-41, B-118). Ob es eine
Bezugshöhe gibt, steht im Statusfeld `length_reference`.

SAFETY: Eine falsche Bezugshöhe steckt danach in jeder gemessenen Länge (B-300). `tool.length_from_position`
lehnt deshalb mit `not_available` ab, wenn die Länge ihres Werkzeugs seither anders in der Tabelle steht, außer
sie ist gegen diese Höhe gemessen. Referenziert Z von Hand, endet sie mit der nächsten Referenz, sonst mit
geänderten Achsen. Und lässt sie sich nicht sichern, gilt sie nicht (`internal_error`).

Bei `Tn M6`, im Programm wie in einer MDI-Zeile, schaltet LinuxCNC die Spindel aus, fährt Z ganz
nach oben und wartet (ADR-0027). `activity` wird `tool_change`, und in `pending` steht ein
Eintrag mit `kind: "tool_change"`:

| Feld | Bedeutung |
|---|---|
| `event_id` | Kennung dieser einen Anforderung |
| `tool` | das verlangte Werkzeug, bei `T0` nur `tool: 0`: Die Spindel soll leer werden |
| `spindle_at_rest` | `true`, wenn die Spindel gemessen steht, `false`, solange sie ausläuft, `null` ohne Messwert |

Ausschließlich `tool_change.confirm` setzt den Wechsel fort, mit der `event_id` und der Nummer des
eingesetzten Werkzeugs in `tool`. Danach laufen Spindel und Achsen sofort an.

| Ablehnung | Grund |
|---|---|
| `wrong_program_state` | Es wartet gerade kein Wechsel |
| `not_found` | Diese Anforderung gibt es nicht mehr |
| `wrong_tool` | Eingesetzt ist ein anderes Werkzeug als das verlangte |

`program.stop` bleibt während des Wartens der sichere Abbruchweg.

## Nullpunkte und ihr Verlauf

`wcs.zero_axis` legt den Nullpunkt so, dass eine Achse an ihrer jetzigen Stelle `position_mm` hat, ohne Angabe 0. Es
nennt immer das Nullpunktsystem. Gilt ein anderes, wählt der Service es zuerst. Welche jemand benutzt, steht im
Statusfeld `origins.systems`: das geltende und jedes, in dem etwas anderes als 0 steht. **Sind es mehrere, fragt die UI
vor jedem Nullen, welches gemeint ist, ohne Vorgabe.** Nach jedem Programm gilt G54, und wer nur bestätigt, verstellt es
leicht aus Versehen (B-176).

`wcs.history.get` liefert die letzten 50 Änderungen an Nullpunktsystemen und an den festen Stellen von `G28` und `G30`:
wann, wodurch, davor und danach. Neu zu holen ist er, sobald sich `origins.history_checksum` ändert. Steht in `problem`
etwas, kann der Service gerade nichts festhalten oder nichts sichern, etwa weil die Platte voll ist.

`wcs.take_back` nimmt eine davon zurück. Es geht nur, solange noch gilt, was sie gesetzt hat, sonst kommt
`not_available`. Welche das sind, sagt `can_be_taken_back`. Ob der nächste Start danach fragt, entscheidet die
Startprüfung wie immer: Liegt wieder alles, wo der Bediener es kennt, fragt sie nicht.

Nach zwei Anlässen fragt sie in jedem Nullpunktsystem einmal, ob es noch stimmt (`origin_changed`): wenn der Rechner
ausging, ohne dass die Steuerung beendet war, und wenn im Profil eine Achse anders zählt als zuletzt: Schritte je mm,
Richtung oder Referenz.

Eine Strecke misst `position.measure_from_here`: Ab dann nennt `position.measured`, wie weit jede Achse von dieser Stelle
weg ist, und `measured_from`, von wo. Nullpunkte und eine Startprüfung bleiben, wie sie sind. Bisher nahmen viele dafür
`G92 X0`, und danach startete kein Programm mehr.

## Profil 2, Mesa-Karten und Diagnose

Ein Profil nennt für jeden Schalter die Nummer des Eingangs an der Karte und die Art des Kontakts, für jeden
Antrieb die Zeiten aus dem Datenblatt (ADR-0029). `[controller] type` ist `sim` oder `mesa`, `board` eine Karte aus
`common.schema.json#/$defs/mesa_board`. Bei `mesa` sind Adresse, Rückmeldung der Not-Aus-Kette, Antriebe, Schalter und
Ansteuerung der Spindel Pflicht. Was das Schema nicht ausdrücken kann, prüft der Service: ob es die Klemme gibt, ob
sie doppelt belegt ist und ob der Antrieb die Schrittfrequenz schafft. Eigene HAL-Zeilen stehen nicht im Profil,
sondern in `/etc/xoriancnc/custom.hal`. Sie folgen auf das generierte HAL (ADR-0028).

Ein Profil ohne `profile_version` stammt aus der ersten Fassung. Eines für den Simulator setzt der Service beim Laden
um, eines für eine Karte lehnt er ab.

Der Status ergänzt die reinen Beobachtungs-Teilbäume `io` (Endschalter,
E-Stop-Rückmeldung, Spindelfreigabe und die bestätigten Warnungen zum Profil) und `link` (Service,
LinuxCNC, HostMot2). Im Simulator ist `link.hostmot2 = "sim"`. Diese Werte
sind Anzeige- und Diagnoseinformation, keine Bewegungsfreigabe. Nur eine
Referenzfahrt richtet sich nach `io.limits.*.home`, siehe „Achsen“.

## Meilenstein 7: Modbus-RTU-Spindelüberwachung

Die optionale `[spindle.modbus]`-Konfiguration beschreibt eine reine
Leseverbindung einschließlich Registerkarte, Skalierung und Byte-/Wortreihenfolge.
Die Profilwerte sind die einzige Quelle für Gerätepfad, seriellen Rahmen und
Umrichterregister. `spindle` liefert die gemessenen Werte `rpm_actual`,
`current_a`, `temp_c`, `drive_fault` (Code plus Klartext) und `stale`.
Nach der im Profil festgelegten Zahl fehlgeschlagener Abfragen bleiben die
letzten Werte sichtbar, sind aber zwingend als veraltet markiert.

Der Service prüft jeden Wert (ADR-0034). Ein unmöglicher ist `null`, die anderen gelten weiter.
Eine Warnung nennt ihn, bei anhaltendem Fehler nur einmal.

`link.modbus` beschreibt ausschließlich den Beobachtungskanal. Modbus ist
kein Sicherheitskanal: E-Stop, Spindelfreigabe und jede Bewegung bleiben
unabhängig davon hartverdrahtet und voll funktionsfähig. Bei einem neuen
Umrichterfehler sendet der Service einmalig `spindle_drive_fault`. Kommt derselbe immer wieder,
meldet er ihn in wachsenden Abständen von einer Minute bis zu einer Stunde.

## Meilenstein 8: Bereitschaft des Service

`GET /api/v1/health` ist ein kleiner HTTP-Schnappschuss für den lokalen
Kiosk-Start und den betrieblichen Update-Pfad. Er enthält `service`,
`linuxcnc`, den vollständigen beobachteten `link`-Teilbaum sowie
`activity`. Er ist nicht die Zustandsmaschine und keine Bewegungsfreigabe.
Nur `service: "ready"` bei bereiter Steuerung liefert HTTP `200`. Startet sie
noch oder ist sie ausgefallen, liefert Health `503` mit der Ursache in `cause`, ebenso
wenn `activity` nicht lesbar oder älter als 2 s ist.
Auch dann läuft der Service, und die Oberfläche zeigt, was fehlt. `release` nennt die Version. Daran und an
`operators` erkennt `xoriancnc update`, ob sich eine neue bewährt (ADR-0033).

## Meilenstein 9: Profilverwaltung

Maschinenprofile werden unter `/api/v1/profiles` als TOML verwaltet.
`PUT` speichert auch unvollständige Entwürfe; allein `POST /validate` prüft
gegen das vollständige Profilschema und liefert jeden Fehler mit `path`,
`expected`, `found` und `message`. Ist keiner da, nennt es die Warnungen: Erlaubtes mit Folgen,
die der Bediener kennen muss, etwa ein Endschalter als Schließer. Jede hat eine `id`.

In `machine` steht, welche Maschine das Profil beschreibt und was an ihr schon eingerichtet ist: Anzahl der Werkzeuge
und die Nullpunktsysteme mit einem Nullpunkt. Beides gilt nach dem Aktivieren weiter, denn es gehört zur Maschine und
nicht zum Profil (ADR-0030). Heißt sie anders als die bisherige und hat noch nichts, ist das die Warnung `new_machine`.
Zählen ihre Achsen damit anders als beim Setzen der Nullpunkte, ist es die Warnung `axes_changed`: Danach fragt der
Start nach jedem einmal, und die Bezugshöhe ist weg.

`POST /activate` erwartet `profile_activation_request`: in `content` den Text, den der Bediener geprüft
hat, und in `confirmed` die `id` aller Warnungen, die er dazu bestätigt hat. Fehlt eine, lehnt der Service
mit `confirmation_required` ab. Ebenso, wenn das gespeicherte Profil anders lautet als `content` (B-251),
und solange erst jemand entscheiden muss, welches Profil gilt, und die Datei aus `--profile` inzwischen anders
lautet: Im Entwurf stehen dann noch die alten Werte, und erst `control.restart` holt die neuen (B-245). Verglichen wird mit
dem Text, den `GET` liefert, also mit `\n` am Ende jeder Zeile. `PUT` nimmt höchstens 256 KiB an, sonst
passte der Text nicht mehr in diesen Auftrag. Es geht nur bei ausgeschalteter
Maschine (sonst `wrong_mode`) und nicht, während die Steuerung schon startet
(`busy`). Er antwortet sofort mit `202`, und der Wechsel läuft
im Hintergrund weiter. Den Verlauf zeigt das Statusfeld `profile_activation`:

| `state` | Bedeutung |
|---|---|
| `starting` | Die Steuerung startet mit dem neuen Profil |
| `ready` | Das neue Profil ist aktiv, auch wenn `control.restart` es beim ersten Mal selbst aus der Datei genommen hat |
| `rolled_back` | Gescheitert, das vorherige Profil läuft wieder |
| `failed` | Gescheitert, keine Steuerung ist aktiv. `control.restart` versucht es mit dem vorherigen Profil erneut, danach gilt `rolled_back`. Gab es noch keines oder steht nicht fest, welches gilt, sieht es auch in der Datei aus `--profile` neu nach |

Wie es ausging, meldet der Service außerdem als Ereignis `message`, mit `error`, sobald etwas dabei
nicht ging. Wer die Ansicht schon verlassen hat, erführe es sonst nicht (B-246).

Der Service antwortet währenddessen auf jede Anfrage, WebSocket-Verbindungen
bleiben bestehen. Nur bis er den Auftrag angenommen hat, wartet er auf die Platte und mit ihm jede andere Anfrage. Dass die
Maschine aus ist, prüft er davor. Das Profil, auf das er gerade wechselt, lehnt `PUT` mit `busy` ab
(`409`). Ebenso lehnt `POST /activate` ab, solange er gerade ein Profil speichert, dann mit
`profile_error` statt `profile_activation`.

Beim allerersten Start gilt das Profil aus `--profile` ohne diesen Weg, aber nur, wenn es keine
Warnungen hat. Sonst legt der Service es als Entwurf ab, und die Steuerung bleibt aus, bis es jemand
aktiviert. Bis dieser Entwurf anders lautet oder ein weiterer dazukommt, nimmt jeder Start die Datei
neu, auch `control.restart`.

Gilt schon ein Profil, startet die Steuerung damit, solange feststeht, dass es noch gelten soll. Nennt die Datei
aus `--profile` andere Werte als zuletzt, ist eine andere genannt, fehlt sie auf einmal oder kam das letzte Aktivieren
nicht zu Ende, bleibt sie aus (`linuxcnc: failed`), bis jemand ein Profil aktiviert, auch das bisherige (ADR-0018).
Von Hand statt als Dienst gestartet, fragt er bei jedem Start mit einer Datei, die anders lautet als das Profil einer Karte.
`linuxcnc_failure.cause` nennt den Grund und das Profil, in dem der Inhalt der Datei steht. Es ist dann schon da, eine
offene Liste muss die UI also neu laden (B-275).

`POST /detect` ist die Aktion `controller.detect`. Sie fragt die Karte unter der Adresse aus dem Profil
nach ihrem Namen und vergleicht ihn mit `board`. Sie schreibt nichts. Läuft die Steuerung gerade mit einer
Karte, fragt der Service nicht, denn das störte ihren Treiber. Dann ist `card` `null`.

SAFETY: Beim Aktivieren hält der Service fest, welche Werte und welche bestätigten Warnungen gelten. Vor jedem Start
der Steuerung vergleicht er. Hat jemand die Datei in der Ablage von Hand geändert, oder kennt eine neue Fassung zu ihr
eine Warnung, die niemand bestätigt hat, bleibt die Steuerung aus, bis jemand das Profil geprüft und aktiviert hat
(ADR-0030). `changed_by_hand` sagt in der Liste, dass die Datei anders lautet als das, womit die Maschine arbeitet.
Kommentare und Leerzeichen zählen nicht. `file_missing` sagt, dass seine Datei weg, leer oder nicht zu lesen ist. Dann
startet die Steuerung damit nicht noch einmal. Was sich geändert hat, zeigt der Vergleich mit `GET /profiles/{name}/activated`:
Diesen Wortlaut hebt der Service beim Aktivieren auf. Fehlt er noch, etwa gleich nach einem Update, kommt `404`.

### Einzelne Werte ändern

Die UI kennt kein TOML. Sie hält den Text, den der Bediener vor sich hat, und `POST /profile-edit` rechnet aus, wie er mit
einer Änderung lautet. Gespeichert wird dabei nichts. Das macht erst `PUT /profiles/{name}`.

- `content` ist der bisherige Text, `null` beginnt mit einem leeren Profil.
- `changes` nennt Stellen und neue Werte, `null` entfernt eine Angabe oder einen ganzen Abschnitt. Ohne Änderung kommen nur
  die Werte zurück.
- Die Antwort enthält den neuen Text mit allen Kommentaren, seine Werte als JSON und in `errors`, was noch fehlt oder nicht
  zusammenpasst. Felder, neben denen noch ein `TODO` steht, fehlen in den Werten: Dort steht nur ein Beispiel.
- Lässt sich der Text nicht lesen, sagt `unreadable`, warum.

SAFETY: Der Service liest jeden neuen Text zurück. Steht darin etwas anderes als die alten Werte mit genau diesen
Änderungen, lehnt er ab. Zwei Änderungen zugleich begännen beide mit demselben alten Text. Die UI schickt deshalb immer nur
eine und die nächste mit dem Text aus der Antwort.

Eine Warnung mit `confirmed: true` ist für das geltende Profil derselben Maschine schon bestätigt. Die UI muss nicht
noch einmal nach ihr fragen, `activate` verlangt sie trotzdem in `confirmed`.

Eine Warnung mit `asks_for_identity` sagt, dass es zum Namen der Maschine noch keine Daten gibt. Die UI fragt dann, ob es
dieselbe unter einem neuen Namen ist. `same_machine: true` nimmt Nullpunkte, Werkzeuge und Nachweise mit, ohne diese Angabe
beginnt sie bei null (ADR-0030).

## Einrichtbetrieb

Grundlage ist ADR-0041. `setup.enter` schaltet ihn ein, `setup.step` fährt genau einen Schritt von 0,01, 0,1 oder 1 mm,
auch ohne Referenz, `setup.leave` beendet ihn. `activity` ist so lange `setup`, und `setup` im Status nennt den Weg jeder
Achse seit dem Einschalten.

SAFETY: Er gehört der Verbindung, die ihn eingeschaltet hat, und endet mit ihr, ebenso mit `program.stop`, mit
`machine.disable`, mit jedem `axis.home` und nach fünf Minuten ohne Schritt. Darin geht sonst nichts. An einer Karte lehnt der
Service ihn mit `not_available` ab, solange in der Inbetriebnahme eine der ersten vier Seiten offen ist.

## Parken und ausschalten

Grundlage ist ADR-0043. `machine.park_and_disable` gibt es nur, wenn `parking` im Status nicht `null` ist. Die Maschine
fährt Z ganz nach oben, X und Y zur Parkstelle, Z langsam hinunter und geht dann aus. Die Antwort kommt, sobald sie
losfährt. SAFETY: Steckt ein längeres Werkzeug als `max_tool_mm` oder weiß niemand, was steckt, folgt `wrong_tool`.
Scheitert es unterwegs oder drückt jemand „Stopp“, bleibt die Maschine an. `machine.disable` schaltet weiter sofort aus.

## Inbetriebnahme

Grundlage ist ADR-0042. `commissioning` im Status nennt den Stand jeder Seite und worauf der Service gerade achtet, die
einzelnen Punkte liefert `commissioning.get`. Ändert sich `revision`, lädt die UI sie neu.

| Aktion | Wirkung |
|---|---|
| `commissioning.begin` | Ab jetzt achtet der Service auf die Signale dieser Seite. `running.step` sagt, was zu tun ist, und rückt von selbst weiter, sobald das Signal da war |
| `commissioning.answer` | Was nur ein Mensch sieht: Richtung, Messwert, „verglichen“ |
| `commissioning.skip` | Übergeht einen Punkt, der sich hier nicht prüfen lässt, mit Name und Grund |
| `commissioning.discard` | Der Punkt ist neu nachzuweisen, und was dazu zu berichtigen war, ist verworfen |
| `commissioning.end` | Nicht weiter darauf achten, und niemand fasst mehr in die Maschine. Was nachgewiesen ist, bleibt |

`commissioning.begin` lehnt mit `not_available` ab, solange eine Seite davor nicht fertig ist. Bei den Seiten 1 bis 3 und 9
muss die Maschine aus sein (`busy`): Dabei zieht jemand Drähte ab. SAFETY: Dort endet die Prüfung nur mit
`commissioning.end`. Nach dem letzten Punkt steht `running.step` auf `done`, und wenn die Verbindung des Geräts abreißt, auf
`abandoned`. Bis zum Ende lehnt der Service `machine.enable`, `axis.leave_limit` und jedes andere Profil mit `busy` ab.

SAFETY: An einer Karte (`required`) hängt daran, was sonst geht. Der Service lehnt mit `not_available` ab:
`machine.enable` und `axis.leave_limit`, solange Karte, Not-Aus oder Schalter nicht nachgewiesen sind, `setup.enter` auch bei
den Antrieben, und `axis.home` für eine Achse, die ihren Schalter sucht, solange ihre Drehrichtung fehlt. Vor einem
Programmstart fragt die Prüfung mit `commissioning_open`.

Was sich als falsch herausgestellt hat, steht in `corrections`. Die UI macht daraus mit `POST /profile-edit` und dem Text des
geltenden Profils einen neuen Entwurf.

`spindle.try` lässt die Spindel zur Probe laufen, nach dem Hochlauf noch 5 s und nur ohne Werkzeug.

## Antasten und Werkzeuglänge

Grundlage ist ADR-0031. Alles dazu steht im Statusfeld `probing`, siehe `probe.schema.json`.

| Aktion | Vorher | Ergebnis |
|---|---|---|
| `probe.edge` | Taster neben der Kante, Kugel tiefer als die Oberkante | `spot.x` oder `spot.y` |
| `probe.surface` | Taster darüber | `spot.z` |
| `probe.corner_outside` | neben der Kante in X, höchstens `distance_mm` von der Ecke | `spot.x`, `spot.y` |
| `probe.corner_inside` | in der Ecke | `spot.x`, `spot.y` |
| `probe.bore` | in der Bohrung, ungefähr in der Mitte | `spot.x`, `spot.y`, `diameter_mm` |
| `probe.tool_length` | Werkzeug in der Spindel, Messtaster eingerichtet. Ist es breiter als die Tastfläche: `lowest_point` | `length_mm` |
| `probe.calibrate_length` | Taster über der Fläche, an der die Bezugshöhe gemerkt ist | `length_mm` |
| `probe.calibrate_tip` | Taster in einem Ring bekannter Größe | `diameter_mm` |
| `probe.calibrate_toolsetter` | Werkzeug in der Spindel, dessen Länge in der Tabelle stimmt | Bezugshöhe, gilt sofort |
| `probe.apply` | ein Ergebnis mit `spot` | Nullpunkt in `wcs` |

Die Antwort auf einen Ablauf kommt, sobald er losfährt. Danach steht er in `probing.running`, die Tätigkeit ist
`probing`, und am Ende steht `probing.result` da, auch wenn er gescheitert ist (`failure`). Wohin er gerade sucht, steht
in `probing.directions`. Messen ändert keinen Nullpunkt und keine Werkzeugtabelle. `probe.apply` nennt das Ergebnis, das
der Bediener vor sich hatte. Eine gemessene Länge und den Durchmesser der Kugel speichert die UI mit
`tool.table.update`, also mit `based_on`.

**Länge und Nullpunkt gehören zusammen.** Steckt das Werkzeug, gilt seine neue Länge sofort. SAFETY: Ist sie kürzer, stünde
die Spitze aber tiefer, als die Anzeige sagt, falls Z mit demselben Fräser und der alten genullt ist, gleich in welchem
System. Dann rechnet LinuxCNC vorerst mit der längeren weiter, bis jemand mit `tool.set_in_spindle` sagt, was steckt.
Ebenso, wenn niemand weiß, womit Z im geltenden System genullt ist, etwa nach `G10` oder `G92` in MDI (B-377). Bis zu
0,5 mm gelten als Nachstellen eines abgenutzten Fräsers, gezählt ab der Länge beim Nullen. Eine Meldung nennt jedes System,
in dem beides nicht mehr zusammenpasst. Im geltenden steht es danach in `position.z_doubt`, bis jemand Z neu setzt oder ein Programm, das danach
gefragt hat, zu Ende läuft.

Anhalten lässt sich ein Ablauf mit `program.stop`, wie alles andere. Danach fährt nichts von selbst.

SAFETY: Der Service lehnt einen Ablauf ab, solange

- nicht sicher das verlangte Werkzeug steckt (`wrong_tool`), beim Antasten also der Taster,
- die Spindel eingeschaltet ist oder noch ausläuft (`busy`). Misst niemand ihre Drehzahl, zählt dafür die Zeit seit dem
  Ausschalten, so lange wie `spindle.spinup_s` im Profil,
- der Taster ausgelöst ist, sein Signal sich noch nicht gezeigt hat oder etwas fehlt, ohne das kein Maß stimmt, etwa die
  Länge des Tasters (`not_available`, `message` nennt den Grund).

SAFETY: Solange der Taster steckt oder stecken kann, joggt keine Achse schneller als `probing.jog_limit_mm_min`, was auch
immer verlangt ist. Kommt eine Berührung, während eine Achse fährt, joggt sie in dieselbe Richtung nicht weiter, bis er
wieder frei ist (`not_available`). Gemeint ist die Richtung, in die sie wirklich fuhr, auch in MDI und in einem Programm.
Alle anderen Richtungen gehen, mit höchstens 120 mm/min, und nach oben geht es immer.

SAFETY: Wer etwas berührt, steht in `probing.touching`. So lange lehnt der Service auch einen Programmstart und jede
getippte Zeile ab, die eine Achse bewegt (`not_available`): LinuxCNC hält eine Fahrt nur an, wo eine Berührung beginnt.
Ausgenommen sind `G53 G0 Z0`, also ganz nach oben, und ein Werkzeugwechsel, der dasselbe tut.

## Laufart und Restzeit

Grundlage ist ADR-0032. `program.check` und `program.start` verlangen ausdrücklich dieselbe Laufart `mode`:

| `mode` | Bevor das Programm beginnt | Danach |
|---|---|---|
| `normal` | nichts | Es läuft, wie es geschrieben ist |
| `z_locked` | Z fährt ganz nach oben und wird dort gesperrt | X und Y fahren, Z steht, Spindel und Kühlmittel bleiben aus, Werkzeuge wechselt niemand. Am Ende holt die Steuerung die gedachte Achse nach oben, und die Sperre löst sich |
| `safe_approach` | Z fährt ganz nach oben, dann fahren X und Y über den ersten Schnitt (`first_cut`) | Es läuft, wie es geschrieben ist |

Bei den letzten beiden antwortet der Service auf `program.start`, sobald die erste Fahrt beginnt. Scheitert danach etwas,
folgt eine Meldung mit `severity: "error"`. `program.state` ist von da an `active`. Davor gleicht der Service noch ab:
`activity` ist schon `program`, aber `program` nennt noch den letzten Lauf.

SAFETY: `program.pause` hält in jeder Laufart auch diesen Weg an. `activity` ist dann `program_paused`, und das Programm
beginnt erst nach `program.resume`.

SAFETY: Ob gerade ein Probelauf läuft, sagt allein `z_lock`. Es kommt vom Echtzeitteil und gilt auch noch, wenn das
Programm zu Ende ist und Z für LinuxCNC noch nicht wieder oben steht. So lange ist `activity` `moving`, obwohl nichts
mehr fährt, und `position` nennt in Z die programmierte Höhe. Auf `program.stop` antwortet der Service schon davor, sobald
alles steht. `program.mode` nennt auch einen Lauf, der vorbei ist.

`program.remaining_seconds` und `remaining_paused` bestimmt ausschließlich der Service.

## Zugang

Grundlage ist ADR-0028. Der Service hat zwei Zugänge mit denselben Wegen:

| | am Maschinenrechner | im Netz |
|---|---|---|
| Adresse | `http://127.0.0.1:8400` | `https://<Name>:8443`, nur mit Freigabe |
| `method` | `access_key` | `password` |
| Rolle nach der Anmeldung | `operator` | `observer` |

**Herkunft.** Eine Anfrage, deren `Host` kein eigener Name ist, bekommt `403` und `forbidden`,
ebenso eine mit fremdem `Origin` und eine, die laut `Sec-Fetch-Site` eine fremde Seite auslöst.
Nur als ganze Seite öffnen darf ein Link die Oberfläche von überall. Das gilt für jeden Weg, auch
für `/ws`, `/health` und die Oberfläche selbst. Programme, die kein Browser sind, schicken kein
`Origin` und brauchen auch keines. Wer im Browser die falsche Adresse öffnet, bekommt statt JSON
einen Satz zu lesen.

**Anmeldung.** Jede Verbindung beginnt ohne Rolle. Der Service schickt als Erstes
`access.required`. Bis zur Anmeldung folgt weder Status noch Meldung, und er liest nur
`access.authenticate`: Alles andere, auch eine Anmeldung, die nicht dem Schema entspricht oder
länger als 2048 Zeichen ist, beendet die Verbindung ohne Antwort. Die Rolle steht in der Antwort.
Wählen lässt sie sich nicht. Angemeldet wird einmal je Verbindung.

**HTTP.** Zur Antwort gehört ein `access_token`. Die UI schickt ihn mit jeder HTTP-Anfrage als
Kopfzeile `X-Xorian-Access`. Er gilt, solange die Verbindung besteht, und nur an dem Zugang, der
ihn ausgestellt hat. Ohne ihn antworten nur die Oberfläche und, am Maschinenrechner, `/health`.

**`observer`** bekommt Status und Meldungen und liest `/loaded-program`, dessen Vorschau und
`/health`. Jede andere Anfrage und jedes Kommando lehnt der Service mit `forbidden` ab, gleich
was die UI anbietet.

**`locked`.** Nach fünf falschen Kennwörtern insgesamt nimmt das Netz 60 s lang keine Anmeldung
an, nach jedem weiteren doppelt so lang, höchstens einen Tag. `locked_seconds` nennt den Rest. Am
Maschinenrechner gibt es keine Sperre. Dasselbe falsche Kennwort zählt nur einmal: Beim Raten hilft
es niemandem, und nach einem neuen Kennwort sperrten sonst ein paar offene Tablets das Netz.

Auf ein geprüftes Kennwort folgt immer `invalid_secret`, auch wenn es die Sperre auslöst. Dann vergisst
die UI es. Auf `locked` behält sie es und versucht es nach `locked_seconds` von selbst noch einmal, denn
es wurde nicht geprüft.

`access.network` im Status sagt, ob andere Geräte zusehen können und unter welcher Adresse. Lässt sich
die Freigabe nicht öffnen, versucht es der Service alle 30 s noch einmal.

## Was die Maschine tut

`activity` beantwortet das mit genau einem Wert. Namen, Belege und was wann erlaubt
ist, stehen in [`zustandsmaschine.md`](../service/zustandsmaschine.md). Die UI graut
danach Knöpfe aus, verbindlich prüft der Maschinenprozess (ADR-0025).

**Kommandos.** `accepted` heißt: belegt oder begonnen. Was ohne Bewegung geht, wird erst
beantwortet, wenn LinuxCNC die Wirkung zeigt. Eine Bewegung wird bei ihrem Beginn
beantwortet, scheitert sie später, folgt eine Meldung mit `severity: "error"`. Führt LinuxCNC ein
erlaubtes Kommando nicht aus, ist `reason` `not_executed`, und `message` nennt die
Ursache.

**Reihenfolge.** Kommandos einer Verbindung erreichen die Maschine in der Reihenfolge, in
der sie ankommen. Keines wartet auf die Antwort eines früheren, damit nichts einen Stopp
aufhält. Antworten können deshalb in anderer Reihenfolge eintreffen, die `id` ordnet sie
zu. Wer auf ein Ergebnis aufbaut, wartet dessen Antwort ab. Sind auf einer Verbindung schon
32 Kommandos offen, folgt auf jedes weitere `busy`, nur nicht auf eines, das anhält. Sind es
64, bekommt jedes weitere außer einem Stopp gar keine Antwort. Schaltet jemand aus, während ein
Stopp noch bremst, werden beide beantwortet, wenn die Maschine stromlos steht.

**Gehaltener Jog.** `jog.start` beginnt ihn, `jog.stop` beendet ihn. Dazwischen
verlängert `jog.renew` eine Frist von 0,5 s, die UI schickt es alle 0,15 s. Läuft die
Frist ab, hält der Maschinenprozess die Achse an und meldet `deadman_stop`. Danach
antwortet er auf `jog.renew` mit `jog_ended`: Eine Erneuerung beginnt nie eine
Bewegung, auch nicht nach einer Verbindungslücke. Jeder Jog gehört zu seiner
Verbindung und endet mit ihr.

## Steuerung: Start, Ausfall und Neustart

Der Service läuft unabhängig von der Steuerung, also von LinuxCNC samt
Maschinenprozess (ADR-0023). `link.linuxcnc` nennt ihren Zustand:

| Wert | Bedeutung |
|---|---|
| `starting` | wird gestartet, höchstens 20 s je Versuch |
| `connected` | der Maschinenprozess meldet sich laufend |
| `failed` | nicht gestartet, beendet oder so lange ohne Antwort, dass die Freigabekette abgeschaltet haben muss (im Simulator 0,7 s). `linuxcnc_failure` nennt die Ursache, die letzten Zeilen von LinuxCNC und mit `during`, ob sie vorher lief. Kam sie nie zustande und lautet die Datei aus `--profile` anders als das Profil, das gilt, steht auch das in der Ursache |

**Solange der Wert nicht `connected` ist, sind alle Maschinenwerte im Status
Platzhalter.** Die UI zeigt sie nicht an. Ausgenommen ist, was der Umrichter
misst, denn das liest der Service selbst: Dreht die Spindel nach einem Ausfall
noch (`spindle.at_rest` ist `false`), warnt das Zustandsfeld davor. Jedes
Kommando an die Maschine wird
abgelehnt, auch Stopp und Ausschalten: mit `control_starting` oder
`control_failed`. Nur `tool.table.get` bleibt möglich.

Der Übergang nach `failed` erzeugt einmal das Ereignis `control_failed`. Von
allein startet nichts neu. `control.restart` ist nur bei `failed` erlaubt, sonst
folgt `busy` (startet gerade) oder `wrong_mode` (läuft). Es nimmt dasselbe Profil noch einmal, auch
wenn die Ablage inzwischen ein anderes nennt, denn das hat niemand bestätigt. Danach ist die Maschine
im Not-Aus, nicht referenziert, und ein geladenes Programm ist vergessen.

Ein Ausfall ist endgültig. Der Service beendet die Steuerung, auch wenn sie sich noch
einmal meldet. Stockt sie nur kurz (im Simulator 0,5 bis 0,7 s), löst die Freigabekette aus, der
Wert bleibt `connected`, und eine Meldung verlangt, neu einzuschalten.

`release` zeigt die Freigabekette im Echtzeitteil (ADR-0024). Das Feld ist reine
Anzeige. Fällt die Mesa-Karte aus, endet die Steuerung mit dieser Ursache in `link.linuxcnc_failure`: LinuxCNC
spricht bis zu seinem nächsten Start nicht mehr mit ihr, und was ihre Eingänge zuletzt meldeten, ist alt.

## Protokoll

Der Service zeichnet jedes Kommando mit Absender, Ergebnis und Dauer auf, dazu
Zustandswechsel, Meldungen, Störungen und Änderungen an Programmen und Profilen.
Die Einträge gehen ins Systemjournal und in eine Datei je Monat unter
`~/.xoriancnc/log/`. Beide HTTP-Ressourcen verlangen die Rolle `operator`.

Damit Wichtiges nicht untergeht, steht vom gehaltenen Jog nur der Beginn im
Protokoll und von einem verstellten Override nur der Wert, bei dem er stehen
bleibt. Von einer Verbindung ohne Bedienrecht steht nur der erste Versuch darin,
ohne seinen Inhalt. Lange Einzelheiten werden gekürzt (`shortened`). Ist die Datei
eines Monats 100 MiB groß, nimmt nur noch das Systemjournal Neues auf.

## Regeln

1. **Schema zuerst.** Neue Nachrichten oder Felder werden erst hier
   definiert, dann implementiert — nie umgekehrt.
2. **Versionierung.** Jede Nachricht trägt `v` (ganzzahlig, aktuell 1).
   Additive Änderungen (neue optionale Felder, neue Aktionen, neue
   Ereignisarten) erhöhen `v` nicht; Empfänger ignorieren unbekannte Felder
   tolerant. Entfernte oder umgedeutete Felder erhöhen `v` und erfordern
   einen ADR-Eintrag.
3. **Validierung.** Service-Ausgaben und UI-Eingaben werden in Tests gegen
   diese Schemata geprüft (JSON Schema Draft 2020-12). Das Profilschema
   wird nach dem TOML-Parsen auf die entstandene Struktur angewendet.
4. **Benennung & Einheiten.** Feldnamen englisch, `snake_case`, Begriffe
   gemäß `docs/glossar.md`. Einheiten: mm, mm/min, mm/s², U/min, Sekunden —
   keine impliziten Umrechnungen.
5. **Status: Entwurf.** v1 deckt den Umfang der Bildschirmstruktur
   (docs/ui) ab und wird in der Prototypphase geschärft; ab dem ersten
   nutzbaren Stand gilt Regel 2 strikt. Bis dahin werden Service und UI nur
   zusammen ausgeliefert. LP-2 hat so die Werte von `link.linuxcnc` und die
   Antwort der Profilaktivierung geändert, LP-3 `busy` durch `activity` und
   `program_finished` durch `program_ended` ersetzt, LP-4 `dry_run` durch `check_id`,
   `mode` und `confirmed`. LP-5 hat `sent_at` und `invalid` ergänzt, die Ereignisse `error`,
   `warning` und `info` zu `message` zusammengelegt und `tool_change_request` und
   `tool_table_changed` durch Felder des Status ersetzt. LP-6 hat `event.ack` durch
   `tool_change.confirm` ersetzt. LP-12 hat `unavailable_functions` entfernt, denn keine Funktion ist mehr
   gesperrt, und `program.check` verlangt seither `mode`. Seit LP-14 legt `PUT` ohne `If-Match` nur noch an, vorher
   ersetzte es still (ADR-0044). `v` bleibt 1.

## Meilenstein 2: Kommandofehler

Ein syntaktisch korrektes `command` mit lesbarer `id`, das das
Kommando-Schema verletzt, erhält eine `command.response` mit
`status: "rejected"` und `reason: "invalid_params"`. Ein nicht als JSON
lesbarer Frame oder ein Frame ohne gültige `id` ist kein korrelierbares
Kommando; der Service schließt diese Verbindung mit einem Protokollfehler,
statt eine fremde oder erfundene `id` zu antworten.

Lehnt LinuxCNC eine schema-valide MDI-Zeile ab, wird auch das Kommando abgelehnt:
mit `not_executed` und der Meldung von LinuxCNC. Dabei hält es alles an. Lief die Spindel, steht sie dann, und
`message` beginnt damit (B-270). Ebenso nach jedem anderen Vorgang, der so scheitert. `M99`, Zeilen über 254 Byte (Umlaute
zählen doppelt) und Zeilen, die Dateien schreiben oder Befehle des Rechners ausführen,
lehnt schon der Maschinenprozess ab, mit `invalid_params`.

Was in MDI niemand vorher prüfen kann, lehnt der Service mit `not_available` ab: berechnete G- und M-Nummern, `M70`,
`M72` und `M73` (B-261), `M3` ohne Drehzahl, eine berechnete Drehzahl und eine, die das Profil nicht hat (B-282) oder in
der wohl ein Punkt die Tausender trennen sollte (B-283). Ebenso den Aufruf eines Unterprogramms, solange im geladenen
Programm so eine Drehzahl oder ein Werkzeugwechsel steht, ob mit `M6` (B-268, B-272) oder mit `M61` (B-289). Hinter einem Relais gilt nichts davon für die
Drehzahl, und hat es keine Drehrichtung, geht auch der Wechsel. `message` nennt den Grund und was stattdessen geht.

## Meilenstein 3: Status-Synchronisierung

Die UI akzeptiert Status-Deltas nur nach einem Vollzustand und bei lückenloser
`seq`. Bei einer Lücke oder einem Verbindungsverlust verwirft sie ihren lokalen
Schnappschuss und baut die WebSocket-Verbindung neu auf; der Service liefert
danach wieder `full: true` mit `seq: 0`. Es gibt kein `status.resync`-Kommando. Kommt 5 s lang
gar keine Nachricht, gibt die UI die Verbindung auf und baut sofort eine neue auf.
