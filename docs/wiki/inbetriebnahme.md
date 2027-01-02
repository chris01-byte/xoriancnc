# Inbetriebnahme

*[Zur Startseite des Wikis](README.md)*

Diese Anleitung führt vom leeren Rechner bis zum ersten Programm im Simulator. Dafür braucht es keine Maschine
und keine Programmierkenntnisse. Einplanen sollte man etwa eine Stunde.

Danach steht, was bis zur echten Maschine noch fehlt.

- [Teil 1: Im Simulator](#teil-1-im-simulator)
- [Teil 2: Das erste Programm](#teil-2-das-erste-programm)
- [Teil 3: Abnahme](#teil-3-abnahme)
- [Der Weg zur echten Maschine](#der-weg-zur-echten-maschine)
- [Wenn etwas nicht klappt](#wenn-etwas-nicht-klappt)

## Was man braucht

- Einen Rechner oder eine virtuelle Maschine mit **Ubuntu 26.04** (64 Bit). Ältere Versionen haben kein
  passendes LinuxCNC im Archiv.
- Internet für die Installation, danach nicht mehr.
- Einen Bildschirm ab 1280 × 800, mit Maus oder Touchscreen.
- Ein Benutzerkonto, das `sudo` benutzen darf.

Alle Befehle gehören in ein Terminal. Es öffnet sich mit `Strg+Alt+T`. Zeile für Zeile einfügen und jeweils
mit der Eingabetaste bestätigen.

## Teil 1: Im Simulator

**Schritt 1: Programme installieren.** Das lädt einige hundert Megabyte.

```bash
sudo apt update
```

```bash
sudo apt install git linuxcnc-uspace python3-venv nodejs npm
```

**Schritt 2: XorianCNC holen.** Es landet im Ordner `xoriancnc` im eigenen Benutzerordner.

```bash
git clone https://github.com/chris01-byte/xoriancnc.git ~/xoriancnc
```

```bash
cd ~/xoriancnc
```

Der Umbau liegt noch in einem eigenen Zweig. Solange der
[Pull Request 13](https://github.com/chris01-byte/xoriancnc/pull/13) offen ist, gehört dieser Befehl dazu:

```bash
git switch claude/hopeful-maxwell-tedi6s
```

Alle weiteren Befehle laufen in diesem Ordner. In einem neuen Terminal zuerst wieder `cd ~/xoriancnc`
eingeben.

**Schritt 3: Den Service einrichten.**

```bash
python3 -m venv --system-site-packages .venv
```

```bash
.venv/bin/python -m pip install ./service
```

**Schritt 4: Die Oberfläche bauen.** Das dauert etwa eine Minute.

```bash
npm --prefix ui ci
```

```bash
npm --prefix ui run build
```

**Schritt 5: Starten.**

```bash
.venv/bin/python -m xoriand --profile profiles/sim.toml
```

Im Terminal erscheinen zwei Zeilen wie diese:

```text
Oberfläche öffnen: http://127.0.0.1:8400/#key=…
Es gilt das Profil „sim“.
```

**Schritt 6: Die Adresse öffnen.** Mit gedrückter Strg-Taste auf die Adresse klicken oder sie in einen Browser
kopieren, samt allem hinter dem `#`. Das ist der Zugangsschlüssel. Ohne ihn zeigt die Seite nur **„Kein
Zugang“**.

Nach etwa zwei Sekunden steht oben links **„Not-Aus“**. Das ist richtig so: Nach jedem Start ist die Maschine
aus.

![Die Oberfläche nach dem Start](bilder/nach-dem-start.png)

> [!IMPORTANT]
> Die Datei hinter `--profile` übernimmt die Steuerung nur beim allerersten Start. Danach gilt das Profil, das zuletzt
> unter **„Konfiguration“** aktiviert wurde. Nennt die Datei andere Werte, bleibt die Steuerung aus, bis jemand
> [entscheidet](maschinenprofil.md#ein-profil-anlegen). **Vor dem Einschalten über die Achsen sehen: Dort muss
> „Istwerte im Simulator“ stehen.** Steht da nur „Istwerte“, bewegt sich eine echte Maschine.

Der Schlüssel gilt, bis der Rechner neu startet. Ist das Fenster zu, zeigt ein zweites Terminal die Adresse
noch einmal:

```bash
.venv/bin/python -m xoriand --show-link
```

Beendet wird XorianCNC mit `Strg+C` in dem Terminal, in dem es läuft.

## Teil 2: Das erste Programm

Der Simulator verhält sich wie eine Maschine, nur ohne Motoren. Solange er läuft, kann man nichts kaputt
machen.

**Einschalten und referenzieren**

1. Unten **„Einrichten“** wählen, dann rechts **„Maschine einschalten“** drücken. Oben links steht jetzt
   **„Nicht referenziert“**: Die Steuerung weiß noch nicht, wo die Achsen stehen.
2. **„Referenzfahrt“** drücken. Eine Rückfrage nennt, welche Achse zuerst wohin fährt. Mit **„Referenzfahrt
   starten“** bestätigen. Danach steht **„Bereit“** da.

**Von Hand fahren**

3. Unter **„Schrittweite“** 1 mm wählen und X+, Y+ oder Z− drücken. Der Istwert links ändert sich um genau 1
   mm. In die anderen Richtungen geht es nach der Referenzfahrt nicht weiter, dort endet der Verfahrweg.
4. **„Dauernd“** wählen und eine Taste halten. Die Achse fährt, bis man loslässt.

**Nullpunkt setzen**

5. X und Y etwa in die Mitte fahren. Dann **„X auf 0 setzen“** drücken und bestätigen, ebenso für Y. Jetzt
   zählt das Programm von hier aus. Z bleibt für dieses Beispiel, wo es ist. Wie man Z bei einem echten
   Werkstück setzt, steht unter [Z einrichten](nullpunkte-und-werkzeuge.md#z-einrichten-schritt-für-schritt).

**Programm laden und starten**

6. Unten **„Programm“** wählen, dann **„Programm hochladen“**. Die Datei liegt unter
   `xoriancnc/profiles/beispiele/nut.ngc`.
7. Das Programm in der Liste antippen und **„In Maschine laden“** drücken.
8. Unten **„Ausführen“** wählen. Zu sehen ist die Bahn, die der Fräser fahren wird. **„Start“** drücken.
9. Der Startdialog prüft das Programm und nennt Fahrbereich, Nullpunkt und Dauer. Meldet er **„Start
   gesperrt“**, steht der Grund dabei, meist ein Nullpunkt zu nah am Rand.
10. **„Programm starten“** drücken. Zeile, Fortschritt und Bahn laufen mit, bis **„Fertig“** da steht.

Oben rechts steht **„Stopp“**. Es hält jede Bewegung an. Am besten gleich ausprobieren, solange nichts
passieren kann.

Mehr dazu unter [Bedienung](bedienung.md).

## Teil 3: Abnahme

Die Freigabestufe F1 heißt: Die Software arbeitet im Simulator so, wie sie soll. Das prüft der Betreiber
selbst, also wer die Maschine später benutzen will. Dafür gibt es eine Liste zum Abhaken:
[Abnahme F1](../loesungskonzept/abnahme-f1.md). Sie dauert etwa eine Stunde.

## Der Weg zur echten Maschine

> [!CAUTION]
> **Keine Stufe überspringen.** An einer echten Maschine lief noch nichts von dieser Software. Bis F2 bestanden ist,
> bekommen die Motoren keinen Strom.

| Stufe | Was dann geht | Was davor fertig sein muss |
|---|---|---|
| **F1** Simulator | alles üben | erreicht, wenn der Betreiber die Abnahme gemacht hat |
| **F2** Elektrik, Motoren stromlos | Karte, Not-Aus und Schalter prüfen | die Software ist so weit. Jetzt braucht es die echte Karte und die [Seiten 1 bis 3](neue-maschine.md#teil-2-die-inbetriebnahme) der Inbetriebnahme |
| **F3** Achsen ohne Werkzeug | langsam fahren, referenzieren, messen | F2, dazu Z gegen Absinken gesichert. Die Software ist so weit: Seiten 4 bis 9, danach die [Checkliste](../service/hardware-inbetriebnahme.md) |
| **F4** Zerspanen | arbeiten | Installation und Kiosk (LP-14, LP-15), Abnahme von F1 bis F3 |

Die Pakete (LP) erklärt [Stand und Geschichte](geschichte.md).

**Schon jetzt vorbereiten** lässt sich:

- **Not-Aus** als Schaltung in Hardware, die den Antrieben den Strom nimmt. Software darf dabei keine Rolle
  spielen.
- **Schalter als Öffner.** Dann fällt ein abgerissener Draht auf.
- **Ein eigener Referenzschalter je Achse,** getrennt vom Endschalter.
- **Z gegen Absinken sichern,** wenn die Achse schwer ist und keine Bremse hat.
- **Alle Maße der Maschine notieren:** Verfahrwege, Schritte je Millimeter, Geschwindigkeiten, Klemmen, Pulszeiten der
  Antriebe. Welche Angaben ein Profil braucht, steht unter
  [Maschinenprofil](maschinenprofil.md#welche-angaben-man-braucht).

Die Warum-Fragen dazu beantworten die
[Entscheidungen des Betreibers](../loesungskonzept/loesungskonzept.md#2-entscheidungen-des-betreibers).

**Wenn es so weit ist,** geht es hier weiter:

- [Eine Maschine einrichten](neue-maschine.md): Schritt für Schritt vom leeren Profil bis zur ersten Referenzfahrt. Das
  lässt sich jetzt schon im Simulator üben.
- [Checkliste zur Hardware-Inbetriebnahme](../service/hardware-inbetriebnahme.md): was danach an der Maschine einmal zu
  prüfen ist, etwa Ausfälle und der Bremsweg.
- [Kiosk-Betrieb](../service/kiosk-betrieb.md): XorianCNC startet mit dem Rechner und füllt den Bildschirm. Ein Entwurf,
  bis F4 erreicht ist.

## Wenn etwas nicht klappt

| Was man sieht | Ursache und Abhilfe |
|---|---|
| `Unable to locate package linuxcnc-uspace` | Kein Ubuntu 26.04, oder `sudo apt update` fehlt |
| „Die gebaute Oberfläche fehlt." | Schritt 4 fehlt |
| **„Kein Zugang“** | Der Teil hinter dem `#` fehlt. Adresse mit `--show-link` noch einmal holen |
| **„Steuerung ausgefallen“** | Die Ursache steht dabei, siehe [Störungen](stoerungen.md#die-steuerung-startet-nicht) |
| „LinuxCNC ist auf diesem Rechner nicht installiert." | Schritt 1 wiederholen |
| „Das Python-Modul von LinuxCNC fehlt." | Schritt 1 wiederholen. Hilft das nicht, den Service beenden, den Ordner `.venv` löschen und Schritt 3 wiederholen |
| Die Bahn ist nicht zu sehen, alles andere geht | Dem Browser fehlt WebGL. In einer virtuellen Maschine 3D-Beschleunigung einschalten |
| Der Browser läuft auf einem anderen Rechner | [Über einen SSH-Tunnel](../../README.md#von-einem-anderen-rechner-aus) |

**Neuere Fassung holen:** XorianCNC beenden, `git pull` eingeben und die Schritte 3 bis 5 wiederholen. Ist der
Pull Request 13 inzwischen übernommen, vorher `git switch main` eingeben. Das gespeicherte Maschinenprofil
ändert sich dabei nicht. Für die eingerichtete Maschine gilt das nicht, dort holt
[`update.sh`](../service/kiosk-betrieb.md#update-und-geordnetes-herunterfahren) die neue Fassung.
