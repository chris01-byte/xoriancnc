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
genau die Werte, die er ändern wollte (B-245).

**Gilt schon ein Profil, entscheidet immer ein Mensch, ob es noch gilt** (seit 2026-12-30). Nennt die Datei vom
Start andere Werte als zuletzt oder ist eine andere genannt, bleibt die Steuerung aus, bis jemand ein Profil
aktiviert, auch das bisherige. Der Service sagt den Grund und legt den Inhalt der Datei als Entwurf daneben.
Vorher zählte sie einfach nicht mehr, und eine Meldung wies darauf hin. Dreimal war die Regel dafür falsch: Sie
ging verloren oder kam zu Unrecht (B-258), wer irgendein anderes Profil aktivierte, bekam sie nie mehr zu sehen
(B-264), und wer beim Start den Simulator nannte, um gefahrlos zu probieren, bewegte still die echte Maschine
(B-263). Eine Maschine, die nach einer Änderung einmal nicht startet, ist lästig. Eine, die mit anderen Werten
fährt, als jemand glaubt, ist gefährlich.

Es zählen die Werte der Datei. Kommentare, Reihenfolge, Zeilenenden und „320“ statt „320.0“ ändern nichts. Die
Metadaten halten unter `settled_file` fest, welche Datei es war und was darin stand, als zuletzt feststand, was
gilt. Lautet sie wie das Profil, das gilt, ist auch nichts zu entscheiden. Fehlt nur die bisherige, etwa auf einem
Stick, startet die Steuerung. Die eine Ausnahme ist `profiles/sim.toml`: Sie gehört zum Programm, und manches
Update ändert sie. Beschreibt sie aber auf einmal eine Karte, hat sie jemand von Hand geändert.

**Ebenso, wenn ein Aktivieren nicht zu Ende kam** (B-266). Endete der Service, während das neue Profil startete,
lief danach das alte, und niemand sagte es. Deshalb steht unter `activating`, worauf er gerade wechselt, vom Auftrag
bis zu seinem Ausgang. Steht es beim nächsten Start noch da, muss jemand entscheiden. Lässt es sich gar nicht erst
vermerken, etwa weil die Platte voll ist, lehnt er den Auftrag ab.

**Ob überhaupt gewechselt werden darf, prüft der Service vor allem anderen** (B-273). Lesen und Vermerken warten auf die
Platte, und so lange kommt auch kein „Stopp“ durch. Klemmte sie, brauchte es bis zu 8 s, bei eingeschalteter Maschine.
Jetzt lehnt er dann sofort ab. Ist die Maschine aus, bewegt sich währenddessen nichts.

„Steuerung neu starten" nimmt sonst immer dasselbe Profil, auch wenn die Ablage inzwischen ein anderes
nennt: Das hat niemand bestätigt.

Der Auftrag zum Aktivieren enthält den ganzen Text, den der Bediener geprüft hat. Lautet das gespeicherte
Profil anders, lehnt der Service ab. Mit dem Namen allein wurde aktiv, was gerade gespeichert war: Klemmte
die Platte und speicherte jemand inzwischen etwas anderes, liefen die Achsen mit Werten, die niemand
aktivieren wollte (B-251). Eine Prüfsumme genügte auch. Aber die Seite müsste sie selbst berechnen, und der
Text ist nur wenige Kilobyte lang. Mehr als 256 KiB nimmt der Service nicht an, sonst ließe sich ein Profil
speichern, aber nicht mehr aktivieren (B-259).

**Welches Profil gilt, steht auf der Seite neben der Taste,** und auch, ob es dieselben Werte hat wie das im
Editor. Zwei Fenster können unter demselben Namen zwei Texte haben (B-265). Das kommt immer vom Service. Eine
Meldung kann überholt sein: Nach einer Absage ging es beim zweiten Mal, und oben stand weiter „ist nicht aktiviert“
(B-256). Eine Absage bleibt jetzt stehen, bis der Bediener sie liest oder der Service einen Auftrag dieser Seite
annimmt. Dass irgendein Profil dieses Namens gilt, genügt nicht. Kam gar keine Antwort, heißt es „ist offen“, und das
verschwindet, sobald der Status das Profil zeigt. Keine ältere Störung und keine andere Ablehnung verdeckt sie
(B-257, B-267). Was genau so schon gilt, lässt sich nicht noch einmal aktivieren.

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
