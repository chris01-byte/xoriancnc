# Kiosk-Betrieb

Diese Anleitung installiert XorianCNC als lokale Kiosk-Oberfläche auf einem
Maschinenrechner mit bereits installiertem LinuxCNC. Sie ersetzt weder die
Hardware-Checkliste noch eine qualifizierte Sicherheitsabnahme:
[`hardware-inbetriebnahme.md`](hardware-inbetriebnahme.md) bleibt vor jedem
realen Betrieb verbindlich.

> **Entwurf.** Installation, Dienst und Update sind auf Ubuntu 26.04 ausprobiert, ohne Bildschirm und ohne Karte.
> Der Teil mit GDM und Chromium stammt noch aus der Zeit von Ubuntu 24.04 und ist dort wie hier ungeprüft. Ihn
> ersetzt LP-15.

## Voraussetzungen

- Ubuntu 26.04 mit GDM und LinuxCNC
- Python 3.11+ mit dem Paket `python3-venv`, Node.js 22+ mit npm, Git, curl und openssl
- Chromium (`chromium` oder `chromium-browser`), `xset` und `unclutter`
- ein Clone dieses Repositorys unter `/opt/xoriancnc`, angelegt mit `git clone` ohne `--depth` und
  `--single-branch`. In den Ordnern von Benutzern (`/home`, `/root`) sieht der Dienst ihn nicht

Node.js und npm werden nur beim Bauen der Oberfläche benötigt. Im normalen
Maschinenbetrieb hält ausschließlich `xoriand` den lokalen Port 8400; Chromium
greift auf `http://127.0.0.1:8400/` zu.

## Installation

Prüfe zuerst ohne Änderungen, welche Voraussetzungen und Aktionen der
Installer erkennt:

```bash
cd /opt/xoriancnc
sudo deploy/install.sh --dry-run
```

Der Trockenlauf darf auch auf einem Entwicklungssystem fehlende Zielsystem-
Voraussetzungen nennen; er verändert nichts. Auf dem vorbereiteten
Maschinenrechner führt der folgende Befehl den idempotenten Installationslauf
aus:

```bash
sudo deploy/install.sh
```

Der Installer legt den nicht privilegierten Benutzer `xorian` an (falls
nötig), gibt das Programm root, baut Python-Umgebung und UI, installiert die beiden
systemd-Units, die Regeln für Chromium, die Journald-Grenzen und eine Regel für
Anmeldungen, richtet GDM-Autologin ein und startet Dienst und Kiosk. Welche Fassung der Python-Bausteine er
nimmt, steht in `service/constraints.txt`.

Profile, Nullpunkte, Werkzeuge, Programme und Protokoll liegen unter
`/var/lib/xoriancnc/.xoriancnc`. Aus einer Installation von vor LP-8
(`/home/xorian/.xoriancnc`) übernimmt der Installer sie, erst nachdem der alte
Dienst steht. Das Original bleibt liegen, gilt danach aber nicht mehr.

Zum Bauen müssen 500 MB frei sein, für die Übernahme so viel, wie die Daten belegen, und
100 MB dazu. Reicht der Platz nicht, bricht der Installer ab, bevor irgendetwas steht, und
die alte Fassung läuft weiter.

Die Regel für Anmeldungen (`RemoveIPC=no` unter `/etc/systemd/logind.conf.d/`) braucht es,
weil Dienst und Kiosk unter demselben Konto laufen. Endet dessen letzte Anmeldung, zum
Beispiel weil die grafische Sitzung abstürzt, löscht das System sonst nach 10 s den
gemeinsamen Speicher des Kontos. LinuxCNC braucht ihn, und die Maschine bliebe mitten im
Programm stehen.

Alles, was scheitern kann, kommt vor dem Tausch. Kommt trotzdem etwas dazwischen, auch
`Strg+C` oder ein Stromausfall, läuft danach entweder ganz die alte oder ganz die neue
Fassung, mit den letzten Nullpunkten. Dann `install.sh` noch einmal ausführen.

Die ursprüngliche GDM-Datei wird einmalig als
`/etc/gdm3/custom.conf.xoriancnc-backup` gesichert. Autologin gewährt jeder
Person mit physischem Zugang eine angemeldete Bedienersitzung; der Rechner ist
deshalb als Einzelzweck-Maschinenrechner zu betreiben.

Für ein anderes Profil vor der Installation bewusst den absoluten Pfad
angeben:

```bash
sudo env XORIAN_PROFILE=/opt/xoriancnc/profiles/meine-maschine.toml deploy/install.sh
```

Aus dem Dateinamen wird der Name des Profils: nur Kleinbuchstaben ohne Umlaute, Ziffern und
Bindestriche, vorn ein Buchstabe. Passt er nicht, nennt der Installer einen, der geht.

Hat es Warnungen, etwa weil ein Endschalter fehlt, nennt der Installer sie, und die Steuerung
startet damit noch nicht. Erst unter „Konfiguration" jede lesen, bestätigen und das Profil
aktivieren. Statt sie zu bestätigen, kann man auch die Datei berichtigen und danach „Steuerung neu
starten" drücken. Ohne den Neustart nimmt der Service den Entwurf nicht an, denn darin stehen noch
die alten Werte. Das alles geht, solange noch niemand den Entwurf geändert hat. Danach zählt nur noch
er, und die Meldung sagt es.

Wer den Installer später noch einmal ausführt, muss die Datei nicht wieder nennen: Er übernimmt sie aus dem
Dienst, der schon eingerichtet ist, und zeigt sie am Anfang als „Profildatei" an. Nennt jemand dabei eine mit
anderen Werten, bleibt die Steuerung danach aus, bis jemand unter „Konfiguration" entscheidet, was gilt.

Welche Datei der Dienst nennt, zeigt auch `systemctl cat xoriand.service` hinter `--profile`. Stehen dort zwei
Startzeilen, zählt die letzte. Die hat jemand mit `systemctl edit` geschrieben, und nur dort lässt sie sich ändern. Steht
da noch `profiles/sim.toml`, obwohl es eine eigene Datei gibt, sie mit dem Befehl oben einmal nennen: Bis dahin bemerkt
die Steuerung keine Änderung darin. So ist es, wenn jemand vor dem 30.12.2026 ein zweites Mal installiert hat, ohne sie
zu nennen.

## Dienststatus und Logs

```bash
systemctl status xoriand.service
systemctl status xorian-kiosk.service
curl --fail http://127.0.0.1:8400/api/v1/health
journalctl -u xoriand.service -u xorian-kiosk.service -f
```

Der Health-Vertrag steht in
[`docs/api/health.schema.json`](../api/health.schema.json). `200` mit
`service: ready` bedeutet, dass die Steuerung bereit ist. `503` heißt, dass sie
noch startet oder ausgefallen ist, die Ursache steht in `cause`. Der Kiosk startet
auch dann, denn die Oberfläche zeigt, was fehlt. `activity` und `spindle_turns` stehen
nur für die Update-Sperre darin und sind keine Steuerfreigabe.

An `operators` sieht der Kiosk, ob sein Fenster verbunden ist und sich noch meldet. Stürzt es
ab, bleibt es auf einer Fehlerseite des Browsers stehen oder friert es ein, fehlt „Stopp".
Dann öffnet er es nach 20 bis 30 s neu, ein eingefrorenes nach bis zu 40 s. Bis dahin hilft
nur der Not-Aus. Ein zweites Fenster am selben Rechner, zum Beispiel über `show-link`
geöffnet, zählt mit: Solange es offen ist, bemerkt der Kiosk einen Absturz des ersten nicht.

Start, Ausfall, Neustart und das Protokoll des Service beschreibt
[`steuerung.md`](steuerung.md).

Die Datei `deploy/journald/xoriancnc.conf` begrenzt das Systemjournal auf
200 MiB, einzelne Dateien auf 25 MiB und die Aufbewahrung auf 30 Tage. Diese
Grenzen gelten für das lokale Systemjournal, nicht nur für XorianCNC.

## Update und geordnetes Herunterfahren

Vor einem Update Maschine sicher anhalten und das Programm mit der Oberfläche
beenden. Dann:

```bash
cd /opt/xoriancnc
sudo deploy/update.sh
```

So läuft es ab:

1. Ruht die Maschine nicht (bereit, ausgeschaltet oder im Not-Aus) oder dreht sich die
   Spindel, endet `update.sh` hier.
2. Es holt den neuen Stand, so wie `git pull --ff-only`, baut die neue Fassung neben der
   alten und probiert, ob sie mit dem gespeicherten Profil starten kann. Das dauert Minuten.
   So lange laufen Dienst und Bildschirm der alten Fassung weiter, mit „Stopp".
3. Es fragt noch einmal, ob die Maschine ruht. Fährt sie inzwischen, endet es hier.
4. Es hält Dienst und Kiosk an, tauscht die Fassungen, startet beide und wartet, bis die
   Steuerung bereit ist. Das dauert wenige Sekunden.

Bis Schritt 3 läuft nach einem Abbruch dieselbe Fassung wie vorher, auch nach `Strg+C`. Danach
läuft ganz die alte oder ganz die neue. In jedem Fall startet `update.sh` beide Dienste wieder,
auch wenn sie vorher jemand angehalten hat, und ebenso `install.sh`. Fällt der Strom aus, holt der Dienst beim nächsten
Start nach, was vom Tausch noch fehlt. Nur wer das Skript selbst mit `kill -9` beendet, muss
danach den Rechner neu starten.

Kam der neue Stand nur halb an, etwa weil die Platte voll war oder der Strom ausfiel, nimmt
`update.sh` ihn zurück, spätestens beim nächsten Mal. Was jemand selbst im Ordner des Programms
geändert oder angelegt hat, verwirft es nicht. Steht es dem neuen Stand im Weg, scheitert das
Update und nennt die Datei. Dann die eigene Datei woanders hin kopieren, hier löschen und das Update
wiederholen. Eine Ausnahme gibt es: Fiel im letzten Update der Strom aus und hat
jemand danach dieselbe Datei geändert oder angelegt, die auch der neue Stand ändert oder
mitbringt, stellt das nächste Update sie auf den Stand von davor zurück.

`install.sh` lehnt ab, solange Dateien unter `deploy/` geändert oder unvollständig sind, und
nennt den Befehl, der sie nach einem Stromausfall zurückholt. Kam das letzte Update nur halb an,
verlangt es danach zuerst `update.sh`. Eigene Änderungen an den Diensten gehören nicht in diese
Dateien, sondern in `sudo systemctl edit xoriand.service`. Dort überstehen sie jedes Update.

Solange der [Pull Request 13](https://github.com/chris01-byte/xoriancnc/pull/13) offen ist, folgt die
Installation dessen Zweig, und `update.sh` sagt das jedes Mal am Ende. Ist er übernommen, wechselt es
von selbst zu `main`. Erkennt es das nicht und gibt es den Zweig auf GitHub nicht mehr, bleibt es bei
der alten Fassung und nennt den Befehl für den Wechsel. Steht auf der Seite des Pull Requests oben
„Merged", und `update.sh` sagt trotzdem noch, dass die Installation dem Zweig folgt, hilft
[Genau die Fassung von GitHub nehmen](#genau-die-fassung-von-github-nehmen) mit `main`.

Ist die Steuerung ausgefallen, antwortet der Dienst nicht oder ist er noch von vor LP-8, wissen
die Skripte nicht, ob die Maschine steht. Dann nennen sie den Ausweg: selbst nachsehen, auch nach
der Spindel, beide Dienste anhalten und noch einmal beginnen:

```bash
sudo systemctl stop xorian-kiosk.service xoriand.service
```

Sagt `update.sh` am Ende, dass sich die Einrichtung des Rechners geändert hat, danach
noch einmal `install.sh` ausführen. Läuft der Service, fragt auch `install.sh` zweimal, ob die
Maschine ruht.

Gilt das aktive Profil nach einem Update nicht mehr, bleibt der Bildschirm an und nennt den
Grund. Unter „Konfiguration" dann eine Kopie berichtigen und aktivieren.

Ein manuelles Stoppen des Service ist kein normaler Bedienweg. Falls es für
Wartung nötig ist, Programm zuvor sicher stoppen und dann `systemctl stop
xoriand.service` verwenden. Der Service behandelt SIGTERM als Shutdown:
kontinuierliche Jogs und ein möglicher Programmlauf werden abgebrochen, die
Maschine wird ausgeschaltet, dann endet LinuxCNC. Auch ein Absturz des Service
hält die Achsen an, das ist aber kein Bedienweg: systemd beendet dabei nur den
Service selbst (`KillMode=process`), alles Übrige räumt der Maschinenprozess auf. Hängt der
Service, beendet systemd ihn nach 10 s (`WatchdogSec`), siehe
[`steuerung.md`](steuerung.md#was-bei-einem-ausfall-geschieht).
Niemals den Rechner während einer Bearbeitung ausschalten.

### Eine Installation von vor LP-8

`update.sh` nimmt sie nicht an. Sie gehört noch nicht root, deshalb lehnt Git dort ein
gewöhnliches `git pull` als root ab („dubious ownership"). Einmal so holen:

```bash
sudo sh -c "git -c safe.directory='*' -c core.fsync=all -C /opt/xoriancnc pull --ff-only && sync"
```

Solange der [Pull Request 13](https://github.com/chris01-byte/xoriancnc/pull/13) offen ist, liegt LP-8
noch in einem eigenen Zweig. Dann gehört auch dieser Befehl dazu:

```bash
sudo sh -c "git -c safe.directory='*' -c core.fsync=all -C /opt/xoriancnc switch claude/hopeful-maxwell-tedi6s && sync"
```

Fällt bei einem der Befehle der Strom aus, zuerst die drei Befehle aus dem
[nächsten Abschnitt](#nach-einem-stromausfall-mitten-im-update) eingeben und dann hier von vorn
beginnen. Nennt git dabei Dateien und sagt „would be overwritten", hilft der
[Abschnitt danach](#genau-die-fassung-von-github-nehmen).

Danach installieren. Der Befehl sieht zuerst nach, ob es wirklich die neue Fassung ist. Die alte
fragt nicht, ob die Maschine ruht:

```bash
sudo sh -c "git -c safe.directory='*' -C /opt/xoriancnc cat-file -e HEAD:deploy/build.sh && /opt/xoriancnc/deploy/install.sh"
```

### Nach einem Stromausfall mitten im Update

Fällt der Strom in dem Bruchteil einer Sekunde aus, in dem git die Dateien schreibt, sind
vielleicht auch die Skripte leer: Nach dem Einschalten öffnet sich kein Fenster, und `update.sh`
tut nichts. Dann mit `Strg+Alt+F3` zu einem Textbildschirm wechseln, mit dem eigenen Konto
anmelden und eingeben:

```bash
sudo find /opt/xoriancnc/.git -type f '(' -name '*.lock' -o -empty ')' -delete
```

```bash
sudo sh -c "git -c safe.directory='*' -c core.fsync=all -C /opt/xoriancnc reset --hard HEAD && sync"
```

```bash
sudo systemctl restart xorian-kiosk.service
```

Danach das Update wiederholen. Der zweite Befehl verwirft eigene Änderungen am Programm. Scheitert
er mit einer Meldung von git, hilft [Git kann den Ordner nicht lesen](#git-kann-den-ordner-nicht-lesen).
Scheitert der dritte, nach einer Minute noch einmal eingeben: systemd lässt sonst nicht beliebig
viele Starts nacheinander zu.

### Genau die Fassung von GitHub nehmen

Dieser Befehl macht das Programm genau so, wie es auf GitHub liegt. Er verwirft dabei alles, was
jemand auf diesem Rechner daran geändert hat. Nullpunkte, Werkzeuge, Profile und Programme liegen
woanders und bleiben:

```bash
sudo sh -c 'zweig=claude/hopeful-maxwell-tedi6s; cd /opt/xoriancnc && git -c safe.directory="*" cat-file -e origin/$zweig:deploy/build.sh && git -c safe.directory="*" -c core.fsync=all switch -f -C $zweig origin/$zweig && sync'
```

Steht auf der Seite des [Pull Requests 13](https://github.com/chris01-byte/xoriancnc/pull/13) oben
„Merged", ist er übernommen. Dann in dem Befehl `main` statt `claude/hopeful-maxwell-tedi6s`
eingeben. Nennt `update.sh` die Seite mit allen Zweigen, dort den nehmen, der zuletzt geändert wurde.

Der Befehl sieht zuerst nach, ob dieser Zweig LP-8 schon enthält. Sagt git „does not exist" oder
„invalid object name", enthält er es nicht, oder der Name ist falsch geschrieben. Dann ist nichts
geändert.

Danach das Update wiederholen. Bei einer Installation von vor LP-8 stattdessen installieren, wie
[oben](#eine-installation-von-vor-lp-8) beschrieben.

Gebraucht wird der Befehl selten:

- Jemand hat die neue Fassung von Hand geholt, mit `git pull` oder `git switch` statt mit
  `update.sh`, und dabei fiel der Strom aus. Dann liegen halb geschriebene Dateien im Weg. Auch nach
  den drei Befehlen von oben sagt git „would be overwritten" und nennt sie.
- `update.sh` sagt, dass die Installation etwas enthält, das es auf GitHub nicht gibt.

### Git kann den Ordner nicht lesen

Meldet `install.sh` oder `update.sh` das, sagt git „not a git repository" oder scheitert einer der
Befehle oben mit einer Meldung von git, dann ist der Bestand von git selbst beschädigt, der Ordner
`.git`. **Den Ordner `/opt/xoriancnc` dann weder umbenennen noch löschen:** Darin liegt das
Programm, mit dem die Maschine läuft. Ersetzt wird nur `.git`. Zuerst einen neuen holen. Scheitert
das, etwa ohne Netz, ist noch nichts geändert:

```bash
sudo git clone --no-checkout --branch claude/hopeful-maxwell-tedi6s https://github.com/chris01-byte/xoriancnc.git /opt/xoriancnc-neu
```

`--branch` mit dem Namen dahinter gehört dazu, solange der
[Pull Request 13](https://github.com/chris01-byte/xoriancnc/pull/13) offen ist, danach nicht mehr.

Dann tauschen. Der Befehl sieht zuerst nach, ob der neue zu dieser Fassung passt, und tauscht nur
einmal:

```bash
sudo sh -c 'cd /opt/xoriancnc-neu && git cat-file -e HEAD:deploy/build.sh && (mv /opt/xoriancnc/.git alt; mv -T .git /opt/xoriancnc/.git) && sync'
```

Danach die drei Befehle [von weiter oben](#nach-einem-stromausfall-mitten-im-update) eingeben und das
Update wiederholen. Läuft die Maschine wieder, kann `/opt/xoriancnc-neu` weg.

## Wer bedienen darf

Bedienen darf nur, wer den Zugangsschlüssel des Service kennt
([ADR-0028](../adr/ADR-0028-rechte-ueber-schluessel-im-netz-nur-beobachten.md)). Der Kiosk
bekommt ihn von allein: Er öffnet die Startseite, die der Service unter
`/run/xoriancnc/start.html` ablegt. Dieser Ordner liegt im Arbeitsspeicher. Der Schlüssel gilt
also, bis der Rechner neu startet, und braucht keinen Platz auf der Platte.

Ein zweites Fenster am selben Rechner braucht die Adresse mit Schlüssel:

```bash
sudo -u xorian env HOME=/var/lib/xoriancnc /opt/xoriancnc/.venv/bin/python -m xoriand --show-link
```

Die Adresse nicht weitergeben und nicht in ein Skript schreiben. Soll ein Schlüssel sofort
ungültig werden, die Datei `/run/xoriancnc/key.json` löschen und Service und Kiosk neu starten,
bei ausgeschalteter Maschine.

Der Kiosk zeigt nur die eigene Oberfläche. Das legt
`/etc/chromium/policies/managed/xoriancnc.json` fest, und zwar für jedes Chromium auf
diesem Rechner. „Protokoll speichern" legt die Datei im Kiosk unter
`/home/xorian/Downloads` ab. Dieselben Zeilen stehen, nach Monaten geteilt, unter
`/var/lib/xoriancnc/.xoriancnc/log`.

## Zusehen im Netz

Andere Geräte können zusehen, mehr nicht: kein Kommando, auch kein „Stopp". Einrichten:

```bash
sudo /opt/xoriancnc/deploy/configure-lan-access.py
sudo systemctl restart xoriand.service
```

Den Service nur bei ausgeschalteter Maschine neu starten. Das Werkzeug fragt nach den
Namen des Rechners und nach einem Kennwort mit mindestens acht Zeichen, erzeugt ein
Zertifikat und zeigt dessen Fingerabdruck. Danach öffnen andere Geräte
`https://<Name>:8443`. Beim ersten Mal warnt der Browser, weil das Zertifikat selbst
ausgestellt ist: Fingerabdruck vergleichen, dann fortfahren. Das Zertifikat gilt gut zwei
Jahre, danach das Werkzeug noch einmal ausführen.

Ein neues Kennwort vergibt man auf demselben Weg. Bleiben die Namen gleich, bleibt auch das
Zertifikat, und offene Geräte fragen von selbst nach dem neuen Kennwort. Sagt das Werkzeug, dass
das Zertifikat neu ist, muss man die Seite auf jedem Gerät neu laden und den Fingerabdruck noch
einmal vergleichen.

- Eine fremde Adresse in der Adresszeile lehnt der Service ab. Ändert sich die IP-Adresse
  des Rechners oft, den Namen mit `.local` benutzen.
- Nach fünf verschiedenen falschen Kennwörtern ist die Anmeldung 60 s gesperrt, danach jedes
  Mal doppelt so lang. Wer schon zusieht, merkt davon nichts. Ein Gerät, das sein Kennwort
  kennt, meldet sich nach der Sperre von selbst wieder an.
- „Diagnose" zeigt unter „Zusehen im Netz", ob der Zugang offen ist und sonst den Grund.
  Ein Fehler darin hält die Maschine nicht auf. Der Service versucht es alle 30 s noch einmal.
- Wer `lan-access.toml` von Hand ändert: Unter `address` steht eine IPv4-Adresse, kein Name.
- Zurücknehmen: `/etc/xoriancnc/lan-access.toml` und `lan-access.pem` löschen, Service neu
  starten.

Aus der Ferne bedienen ist nicht vorgesehen. Den Simulator kann man über einen SSH-Tunnel
bedienen, siehe [README](../../README.md#von-einem-anderen-rechner-aus). An einer echten
Maschine muss man danebenstehen.

## Eigene HAL-Zeilen

Zusätzliche Verdrahtung, etwa für eine Bremse oder ein Handrad, steht in
`/etc/xoriancnc/custom.hal`. Sie folgt unverändert auf das, was der Service aus dem Profil
erzeugt, und gilt nur für Profile mit einer Karte. LinuxCNC führt sie mit Systemrechten
aus. Deshalb müssen Datei und Ordner root gehören:

```bash
sudo install -m 0644 -o root -g root custom.hal /etc/xoriancnc/custom.hal
```

LinuxCNC lädt keinen Baustein zweimal. Diese gehören schon der Steuerung und fehlen deshalb für
eigene Zeilen: `flipflop`, `logic`, `oneshot`, `watchdog`, `mux2`, `mux4`, `sum2`, `wcomp`, `limit2`, `near`,
`bitslice` und bei einem Taster oder Messtaster `timedelay`.

Z führt immer über die Z-Sperre des [Probelaufs](steuerung.md#probelauf). Wer den Sollwert dieser Achse selbst
verdrahtet, umgeht sie. Der Probelauf merkt das und schaltet die Maschine aus.

Kann jemand anders sie ändern oder ist sie nur ein Verweis auf eine andere Datei, startet
die Steuerung nicht und sagt warum. Steht darin ein Fehler, nennt die Meldung seine Zeile.

SAFETY: Diese Zeilen können die Freigabekette umgehen. Jede Änderung wie eine Änderung an
der Verdrahtung behandeln und nach
[`hardware-inbetriebnahme.md`](hardware-inbetriebnahme.md) neu abnehmen.

## Was der Dienst nicht darf

Das Programm unter `/opt/xoriancnc` und alles unter `/etc/xoriancnc` gehört root. Der
Dienst schreibt nur nach `/var/lib/xoriancnc`, das erzwingt systemd. Gebaut wird bei
Installation und Update unter dem Benutzerkonto `xorian-build`, das nichts besitzt.

**Grenze:** Der Echtzeitteil von LinuxCNC (`rtapi_app`) läuft mit Systemrechten und lädt
Module aus jedem Ordner. Wer das Konto `xorian` übernimmt, kommt darüber an den ganzen
Rechner. Das schließt erst LP-15 mit zwei getrennten Diensten. Bis dahin gehört auf diesen
Rechner kein weiteres Programm unter diesem Konto.

Modbus-Telemetrie, Diagnose und Health sind Beobachtungskanäle und ersetzen weder
Hardware-Not-Aus noch Spindelfreigabe.

## Am Zielsystem zu prüfen

- GDM-Autologin startet nach einem vollständigen Neustart tatsächlich den
  Benutzer `xorian`; vorhandene lokale Anmelde- und Unternehmensrichtlinien
  dürfen nicht unbeabsichtigt überschrieben sein.
- Das verwendete Chromium kann aus der systemd-Unit auf die X11-Sitzung
  `DISPLAY=:0` zugreifen. GPU- und Mehrschirm-Konfigurationen können zusätzliche
  lokale Einstellungen benötigen.
- Chromium als Snap, wie Ubuntu es mitbringt, darf Ordner unter `/var/lib` nicht
  lesen, also weder die Startseite noch seinen eigenen Datenordner. Damit startet der
  Kiosk nicht. LP-15 ersetzt ihn.
- Bildschirm bleibt wach: DPMS, Bildschirmschoner und Mauszeiger verhalten
  sich im echten Kiosk wie erwartet. `unclutter` versteckt den Zeiger nur in
  der X11-Sitzung; Wayland ist hierfür in der GDM-Konfiguration abzuschalten.
- Der Benutzer `xorian` besitzt wirksam `realtime`-/`dialout`-Rechte und
  LinuxCNC startet mit den erforderlichen Echtzeitgrenzen. Das ist keine
  automatische Realtime- oder Sicherheitsprüfung.
- Die Konfigurationsansicht darf ein Mesa-Board nur als erreichbar erkennen.
  Board-Variante, Firmwarestand, Pinbelegung und die tatsächliche Wirkung von
  Endschaltern müssen am angeschlossenen Zielsystem gegen die vorgesehene
  Hardware geprüft werden; eine positive Erkennung ist keine Freigabe für
  Bewegung oder Produktion.
- Danach die vollständige reale
  [`Hardware-Inbetriebnahme`](hardware-inbetriebnahme.md) durchführen,
  einschließlich Not-Aus, Endschaltern, Richtungen und Modbus bei stehender
  Maschine.
