# ADR-0028: Rechte über Schlüssel, im Netz nur Beobachten

- Status: angenommen
- Datum: 2026-12-26
- Beziehungen: löst ADR-0021 ab. Ändert ADR-0003 und ADR-0015 (`custom_hal` und `[network]` im
  Profil) und ADR-0017 (Rechte der Installation). Behebt B-19, B-35, B-37 und B-64, Entscheidung E10

## Kontext

Bisher galt: Wer von `127.0.0.1` kommt, darf alles. Im Versuch fuhr deshalb eine beliebige Webseite,
geöffnet auf dem Maschinenrechner, die X-Achse. Hinter einem Proxy auf demselben Rechner galt sogar
jedes Gerät im Netz als lokal. Die PIN im Netz schützte kaum: Sie durfte vier Ziffern haben, galt
für beide Rollen und ging unverschlüsselt durch die Leitung.

Ein Profil konnte unter `custom_hal` Befehle mitbringen. LinuxCNC führt sie beim Start aus, und sein
Echtzeitteil (`rtapi_app`) lädt mit Systemrechten Module aus jedem Ordner. Ein gespeichertes Profil
genügte also, um den ganzen Rechner zu übernehmen.

## Entscheidung

### Zwei Zugänge

| | am Rechner | im Netz |
|---|---|---|
| Adresse | `http://127.0.0.1:8400` | `https://<Name>:8443` |
| offen | immer | nur mit der Datei `/etc/xoriancnc/lan-access.toml` |
| Geheimnis | Zugangsschlüssel | Kennwort |
| Rolle | Bedienen | Beobachten |

**Eine Adresse gibt nie ein Recht.** Jede Verbindung beginnt ohne Rolle. Welche sie bekommt,
bestimmt allein der Zugang, an dem sie das richtige Geheimnis nennt. Im Netz gilt der
Zugangsschlüssel nicht, und einen zweiten Weg zum Bedienen gibt es dort nicht (E10).

### Der Zugangsschlüssel

Der Service legt ihn als `key.json` an: 256 zufällige Bit, nur für sein eigenes Benutzerkonto
lesbar. Daneben liegt `start.html`. Diese Seite öffnet das Kioskfenster, und sie leitet es mit dem
Schlüssel hinter dem `#` zur Oberfläche weiter. So steht er in keiner Prozessliste und in keiner
Anfrage. Die Oberfläche nimmt ihn sofort aus der Adresse und merkt ihn sich für diesen Tab.

SAFETY: Beide liegen im Arbeitsspeicher, unter `/run/xoriancnc`. Auf der Platte kostete eine volle
den Bildschirm der Maschine: Nach dem Hochfahren galt der alte Schlüssel weiter, und sobald wieder
Platz war, legte der nächste Neustart des Service einen neuen an, den der Bildschirm nicht kannte.
Den Ordner legt systemd an und lässt ihn stehen, wenn der Service neu startet (`RuntimeDirectory`).
Wer den Service selbst startet, etwa mit dem Simulator, findet beide unter `~/.xoriancnc/access`.

SAFETY: Den Schlüssel, der zuletzt galt, gibt sie erst auf, wenn der Service ihn ablehnt. Im Versuch
ersetzte ihn ein alter Link im selben Tab, und nach der nächsten Unterbrechung fehlte „Stopp". Sperrt
der Browser seinen Speicher oder ist er voll, merkt sie ihn sich bis zum Neuladen.

Er gilt, bis der Rechner neu startet, nicht nur bis zum nächsten Start des Service.

SAFETY: Nach einem Absturz des Service meldet sich der Bildschirm so von selbst wieder an, sobald
systemd ihn nach 3 s neu gestartet hat. Mit einem Schlüssel je Start stünde der Bediener ohne „Stopp"
da, bis jemand den Kiosk neu öffnet. Lässt sich kein neuer Schlüssel ablegen, gilt der alte weiter.

SAFETY: Auch das Kioskfenster selbst kann abstürzen oder auf einer Fehlerseite des Browsers stehen
bleiben. Der Service sagt in `health`, wie viele Fenster am Rechner angemeldet sind. Ist es 15 s lang
keines, öffnet der Kiosk es neu.

Wer den Service im Terminal startet, bekommt dort die Adresse mit Schlüssel. Ins Systemjournal
schreibt er sie nicht. `python -m xoriand --show-link` zeigt sie noch einmal.

### Herkunft und Rechnername

Vor allem anderen prüft der Service jede Anfrage gegen feste Listen, und zwar ohne Ausnahme für
einzelne Wege:

- `Host` muss einer der eigenen Namen sein. Sonst bekäme eine fremde Seite über einen umgebogenen
  Namen (DNS-Rebinding) Zutritt.
- `Origin` muss, wenn vorhanden, die eigene Oberfläche sein.
- Sagt der Browser mit `Sec-Fetch-Site`, dass eine fremde Seite die Anfrage auslöst, wird nur das
  Öffnen der Oberfläche selbst erlaubt.

Alles andere bekommt `403`. Jede Antwort verbietet zudem, sie in fremde Seiten einzubetten, und die
Oberfläche darf nur eigene Skripte laden (`Content-Security-Policy`).

### Im Netz

- **Nur verschlüsselt.** Das Zertifikat erzeugt `deploy/configure-lan-access.py`, zusammen mit der
  Freigabedatei. Der Service verschlüsselt selbst, ein Proxy davor ist nicht vorgesehen.
- **Kennwort statt PIN**, mindestens acht Zeichen. Gespeichert ist nur ein scrypt-Hash.
- **Sperre:** Nach fünf falschen Kennwörtern insgesamt nimmt das Netz 60 s lang keine Anmeldung an,
  nach jedem weiteren doppelt so lang, höchstens einen Tag. Ein richtiges setzt die Zählung zurück.
  Dasselbe falsche zählt nur einmal, sonst sperrten nach einem neuen Kennwort ein paar offene Tablets
  mit dem alten das Netz für alle. Nach der Sperre meldet sich ein Gerät, das ein Kennwort hat, von
  selbst wieder an. Den Bildschirm der Maschine betrifft das nie. Wer weiter rät, füllt auch das Protokoll nicht: Es
  nennt die Sperre und höchstens alle zehn Sekunden einen Versuch.
- **Nur, was Beobachten braucht:** Status, Meldungen, das geladene Programm und seine Vorschau.
  Programmliste, andere Programme, Profile und Protokoll bleiben am Rechner.
- **Höchstens 32 Verbindungen je Gerät und 256 insgesamt**, gezählt beim Annehmen, also auch vor der
  Verschlüsselung.

SAFETY: Eine Freigabe, die sich nicht öffnen lässt, hält die Maschine nicht auf. Der Zugang am
Rechner läuft weiter, und die Diagnose nennt den Grund. Alle 30 s versucht der Service es noch
einmal, denn beim Hochfahren fehlt dem Rechner oft noch seine Adresse. Als eigene Adresse gilt nur
eine IPv4-Adresse: Nach einem Namen müsste der Service im Netz fragen, und solange niemand antwortet,
stünde er still, im Versuch jedes Mal 10 s.

SAFETY: Eine Seite aus dem Netz zeigt keine Taste der Maschine, auch nicht, bevor jemand angemeldet
ist. Im Versuch war auf einem Tablet so lange ein „Stopp" zu sehen, das nichts bewirkte.

Die Freigabe steht nicht mehr im Profil: Sie gehört zum Rechner. Ein Profil, das jemand weitergibt,
soll keine Maschine ins Netz stellen. `[network]` in älteren Profilen hat keine Wirkung mehr und
entfällt mit Profil 2 (LP-9).

### Profile und Programme führen nichts aus

- `custom_hal` gibt es im Profil nicht mehr. Eigene HAL-Zeilen kommen aus
  `/etc/xoriancnc/custom.hal` und gelten für Profile mit einer Karte. Datei und Ordner müssen root
  gehören, und niemand sonst darf darin schreiben. Ein Verweis auf eine andere Datei gilt nicht.
  Sonst startet die Steuerung nicht: Zeilen stillschweigend wegzulassen wäre gefährlich, weil sie
  etwa eine Bremse schalten können. Ein leerer Abschnitt `[custom_hal]`, wie ihn die alte Vorlage
  hatte, stört nicht.
- Gilt das aktive Profil nach einem Update nicht mehr, startet nur die Steuerung nicht. Der Bildschirm
  bleibt an und nennt den Grund. `update.sh` probiert das vorher aus und lässt dann die alte Fassung
  laufen. Dasselbe gilt für alles andere, was unter den Daten fehlt oder beschädigt ist: Profil,
  Werkzeugtabelle, Nullpunkte, Protokoll.
- G-Code, der Dateien schreibt oder Befehle ausführt, wird schon beim Speichern abgelehnt, mit Zeile
  und Grund. Die Sperren bei Vorschau, Start und MDI (B-73) bleiben: Eine Datei kann auch anders in
  den Ordner gelangen.

### Rechte der Installation

Das Programm gehört root. Der Dienst schreibt nur unter `/var/lib/xoriancnc`, das erzwingt systemd
(`ProtectSystem=strict`, `ProtectHome`). So kann ein übernommener Dienst weder sich selbst noch das
nächste Update verändern. Gebaut wird unter einem eigenen Benutzerkonto, nicht als root.

Installation und Update bauen neben der laufenden Fassung, probieren die neue mit den gespeicherten
Daten aus und tauschen erst, wenn die Maschine ruht und auch die Spindel steht. Ab einem Vermerk auf der
Platte gilt die neue. Fällt mitten im Tausch der Strom aus, vollendet ihn der Dienst beim nächsten Start.
Was git schreibt, muss auf der Platte sein, bevor es weitergeht. Im Versuch waren nach einem Stromausfall
bis zu 36 s danach die Skripte leer, mit denen der Bildschirm startet, und kein Update ging mehr.

Dienst und Kiosk teilen sich ein Konto. Deshalb darf logind beim Ende von dessen letzter Anmeldung nichts
aufräumen (`RemoveIPC=no`), sonst nimmt es LinuxCNC den gemeinsamen Speicher weg. Mit zwei Konten (LP-15)
entfällt das.

SAFETY: Welche Nullpunkte und Werkzeuge gelten, sagt allein der eingerichtete Dienst. Im Versuch
scheiterte ein Umzug nach dem Kopieren, der alte Dienst lief im alten Ordner weiter, und der nächste
Versuch nahm die Kopie von davor. Der Nullpunkt sprang um 70 mm zurück, ohne Meldung.

### Gepflegte Bausteine

Ein eigener Auftrag der CI sucht jeden Monat und bei jeder geänderten Abhängigkeit nach bekannten
Schwachstellen. `npm audit` schlägt ab der Stufe „hoch" fehl, `pip-audit` bei jeder. Es gibt nur noch
ein Lockfile je Paket, das von npm. Für Python nennt `service/constraints.txt` genaue Versionen, und
Installation, Update und CI benutzen dieselben.

## Verworfen

- **Cookie statt Schlüssel in der Seite:** Der Browser schickt es auch, wenn eine fremde Seite die
  Anfrage auslöst, und an jeden anderen Port desselben Rechners.
- **Schlüssel auf der Kommandozeile des Browsers:** Jedes Konto des Rechners liest ihn aus der
  Prozessliste.
- **Bedienen aus dem Netz mit eigenem Geheimnis und Bestätigung am Kiosk:** Der Betreiber will nur
  zusehen lassen (E10). Wer entfernt bedienen muss, etwa am Simulator, nimmt einen SSH-Tunnel. Dann
  entscheidet das Konto auf dem Rechner.
- **Eigener Prozess für das Netz:** Gemessen am Service mit laufendem LinuxCNC-Simulator: Eine Flut
  von 2000 Verbindungen je Sekunde verzögert eine Antwort am Bildschirm meist um 12 ms, im
  schlimmsten Fall um 0,14 s. „Stopp" dauert so lange wie sonst. Der zusätzliche Prozess lohnt sich
  nicht.
- **Sperre je Gerät:** Wer genug Adressen hat, umgeht sie.

## Konsequenzen

- Ein zweites Browserfenster am Rechner braucht die Adresse mit Schlüssel. Ohne ihn sagt die Seite,
  wie man sie bekommt.
- Wer im Netz fünfmal falsch rät, sperrt auch alle anderen Beobachter aus. Wer schon angemeldet ist,
  sieht weiter zu.
- **Grenze:** Programme unter demselben Benutzerkonto wie der Service lesen den Schlüssel. Wer
  dieses Konto übernimmt, kommt über `rtapi_app` auch an Systemrechte. Das schließt erst die
  Trennung in zwei Dienste (LP-15), denn LinuxCNC braucht dieses Recht für die Echtzeit. Deshalb
  darf `NoNewPrivileges` hier nicht gesetzt sein.
- Das Zertifikat ist selbst ausgestellt. Beim ersten Öffnen warnt der Browser, dann ist der
  Fingerabdruck zu vergleichen, den das Werkzeug anzeigt.
- Neue Wege im Service sind von allein geschützt: Die Prüfung sitzt vor der Verteilung der Anfragen,
  und ein Test ruft jeden Weg mit fremder Herkunft auf.
