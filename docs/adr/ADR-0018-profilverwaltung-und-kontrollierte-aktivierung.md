# ADR-0018: Profilverwaltung und kontrollierte Aktivierung

**Status:** angenommen; seit 2026-12-23 läuft die Aktivierung im Hintergrund, ohne
WebSocket-Verbindungen zu trennen ([ADR-0023](ADR-0023-maschinenprozess-als-display-programm.md))

**Datum:** 2026-07-11

## Kontext

Der Einrichtungsassistent aus ADR-0007 benötigt dauerhafte Zwischenstände
und einen direkten Expertenzugriff auf TOML. Ein unvollständiger Entwurf darf
gespeichert werden, darf aber niemals LinuxCNC starten. Die Aktivierung eines
neuen Profils verändert die generierte LinuxCNC-Konfiguration und ist daher
ein sicherheitsrelevanter, rücksetzbarer Vorgang.

## Entscheidung

Der Machine-Service verwaltet TOML-Dateien in einem eigenen
Profilverzeichnis. Die aktive Startkonfiguration wird dort beim Dienststart
registriert; Entwurfsstatus und aktiver Name werden atomar als Service-Metadaten
gespeichert. `GET` und `PUT` übertragen unverändertes TOML als `text/plain`.
Eine PUT-Anfrage darf syntaktisch oder fachlich unvollständige Entwürfe
speichern. Ein Profil, das gilt oder schon einmal galt, ändert sie nie (seit
2026-12-29, B-218): Wer nach einem Versuch zurück will, findet es unverändert vor. Sind die
Metadaten nicht zu lesen, weiß niemand mehr, welches Profil schon galt. Dann sind alle
schreibgeschützt (B-222).
`POST /validate` liefert dagegen immer eine strukturierte Liste aus
Profilpfad, Erwartung, Fund und Meldung.

Beim allerersten Start gilt das genannte Profil sofort, aber nur ohne Warnungen (seit
2026-12-29, B-220). Hat es welche, wird es ein Entwurf, und die Steuerung bleibt aus, bis
jemand sie unter „Konfiguration" gelesen und bestätigt hat. Sonst liefe eine Maschine ohne
Endschalter los, und niemand hätte es gesagt bekommen.

Solange niemand diesen Entwurf ändert, nimmt jeder Start die Datei neu, auch „Steuerung neu
starten" (B-228). Wer nach den Warnungen die Datei berichtigt, bestätigte sonst die alten Werte. Die
Metadaten halten dazu unter `from_file` Namen und Prüfsumme dieses Entwurfs fest. Lautet er anders,
gleich ob auf der Seite oder von Hand in der Ablage geändert, zählt nur noch er. Ebenso, sobald es
einen zweiten gibt. Eine Datei mit anderem Namen zählt dann auch nicht: Wer noch einmal installiert
und sein Profil nicht nennt, bekäme sonst den Simulator. In jedem dieser Fälle sagen es die Meldung
und `--check`. Ein Entwurf, der sich an anderer Stelle geändert hat, wird aus einer noch offenen Seite
nicht überschrieben.

Wer die Datei berichtigt und ohne Neustart den Entwurf aktiviert, wird abgelehnt: Er bestätigte sonst
genau die Werte, die er ändern wollte (B-245). Gilt erst ein Profil, zählt die Datei nicht mehr. Ändert sie
danach noch jemand, sagt es jeder Start, bis jemand ein Profil aktiviert (B-254). Die Metadaten halten dazu
unter `file_seen` ihre Prüfsumme fest, so wie sie davor zuletzt lautete. Anfangs stand es zu jeder Änderung nur
einmal da. Dann ging es verloren: hinter einer älteren Störung, bei langsamer Platte, oder wenn gerade niemand
hinsah. Und wer den ersten Entwurf nur weiterentwickelt hatte, las es zu Unrecht (B-258). Startet die Steuerung
nicht, steht es in der Ursache. Gilt ein Profil für eine Fräse, zählt eine Änderung an der Datei vom Simulator
nicht, denn die ändert manches Update. Übernommen wird eine Datei erst mit den Profilständen aus LP-10 (B-31).

„Steuerung neu starten" nimmt sonst immer dasselbe Profil, auch wenn die Ablage inzwischen ein anderes
nennt: Das hat niemand bestätigt.

Der Auftrag zum Aktivieren enthält den ganzen Text, den der Bediener geprüft hat. Lautet das gespeicherte
Profil anders, lehnt der Service ab. Mit dem Namen allein wurde aktiv, was gerade gespeichert war: Klemmte
die Platte und speicherte jemand inzwischen etwas anderes, liefen die Achsen mit Werten, die niemand
aktivieren wollte (B-251). Eine Prüfsumme genügte auch. Aber die Seite müsste sie selbst berechnen, und der
Text ist nur wenige Kilobyte lang. Mehr als 256 KiB nimmt der Service nicht an, sonst ließe sich ein Profil
speichern, aber nicht mehr aktivieren (B-259).

Welches Profil gilt, steht auf der Seite neben der Taste und kommt immer aus der Liste des Service. Eine
Meldung kann überholt sein: Nach einer Absage ging es beim zweiten Mal, und oben stand weiter „ist nicht
aktiviert“ (B-256). Solche Meldungen verschwinden jetzt, sobald der Status dieses Profil zeigt, und vorher
verdeckt sie keine ältere Störung (B-257).

Nur `POST /activate` verlangt ein vollständig gültiges Profil. Vor dem
Neustart prüft der Service den realen Maschinenzustand: eingeschaltete
Maschine wird mit `wrong_mode`, ein laufender, pausierter oder anderweitig
beschäftigter Ablauf mit `busy` abgewiesen. Erst dann stoppt er LinuxCNC,
generiert und startet gegen das Kandidatenprofil. Schlägt das fehl, startet er
das zuvor aktive Profil erneut und meldet `rollback: true`; der aktive Name
wird erst nach erfolgreichem Neustart geändert. Der WebSocket wird für den
Neustart geschlossen, damit Clients über die bestehende Reconnect-Logik einen
frischen Vollstatus erhalten.

`POST /detect` ist die HTTP-Aktion `controller.detect`. Der Simulator liefert
deterministisch `sim`; Mesa-Erkennung liefert eine vorsichtige
Erreichbarkeits- und Firmware-Auskunft, die auf realer Hardware zu prüfen ist.
Sie schreibt keine Hardware und ersetzt weder die Hardware-Checkliste noch
die Sicherheitskette.

Es entstehen keine neuen Laufzeitabhängigkeiten. Der Vertrag liegt in
`profile-management.schema.json`; die API bleibt vollständig in der
Service-Schicht.

## Konsequenzen

- Die UI speichert und validiert Entwürfe ausschließlich über die API; sie
  erzeugt weder INI/HAL noch entscheidet sie über Aktivierungssicherheit.
- Ein aktiviertes Profil startet LinuxCNC kontrolliert neu, wodurch
  WebSocket-Clients kurz verbinden und anschließend einen Vollstatus erhalten.
- Karten-Erkennung ist Beobachtung, keine automatische Freigabe. Ihre reale
  Prüfung bleibt Teil der Zielsystem-Inbetriebnahme.
