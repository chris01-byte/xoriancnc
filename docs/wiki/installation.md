# Am Rechner der Maschine installieren, aktualisieren und sichern

*[Zur Startseite des Wikis](README.md)*

Diese Seite macht aus einem Rechner eine Steuerung: Nach dem Einschalten zeigt der Bildschirm XorianCNC und sonst nichts.
Zum Ausprobieren auf dem eigenen Rechner genügt die [Inbetriebnahme im Simulator](inbetriebnahme.md).

- [Was man braucht](#was-man-braucht)
- [Installieren](#installieren)
- [Aktualisieren](#aktualisieren)
- [Zurück zur alten Version](#zurück-zur-alten-version)
- [Sichern](#sichern)
- [Zurückspielen](#zurückspielen)
- [Programme vom USB-Stick](#programme-vom-usb-stick)
- [Wenn etwas nicht klappt](#wenn-etwas-nicht-klappt)

> [!WARNING]
> An einer echten Maschine ist noch nichts davon geprüft. Ausprobiert ist die Installation in virtuellen Maschinen.

Alle Einzelheiten und jeden Befehl nennt die [Anleitung zur Installation](../service/installation.md).

## Was man braucht

- Einen Rechner nur für die Maschine, mit Prozessor von Intel oder AMD, mindestens 4 GB Speicher und 20 GB Platz. Was vorher
  darauf war, geht beim Installieren von Ubuntu verloren.
- Zwei Netzwerkanschlüsse, wenn eine Mesa-Karte daran soll: einen für die Karte, einen für das Netz.
- Bildschirm, Tastatur und einen USB-Stick mit mindestens 4 GB.
- Internet zum Installieren und Aktualisieren. Im Betrieb braucht die Maschine keines.

## Installieren

**Schritt 1: Ubuntu Server 26.04 installieren.** Auf einem anderen Rechner das Abbild von
[ubuntu.com](https://ubuntu.com/download/server) laden und nach der
[Anleitung von Ubuntu](https://ubuntu.com/tutorials/install-ubuntu-server) auf den Stick schreiben. Den Rechner der Maschine
davon starten und überall die Vorgabe nehmen. Name und Kennwort, die man dabei vergibt, braucht man später am Textbildschirm.

**Schritt 2: XorianCNC installieren.** Nach dem Neustart anmelden und diese Befehle nacheinander eingeben:

```bash
sudo apt install -y git
```

```bash
git clone --branch claude/hopeful-maxwell-tedi6s https://github.com/chris01-byte/xoriancnc.git
```

```bash
sudo xoriancnc/deploy/install.sh
```

Der Teil `--branch …` fällt weg, sobald der [Pull Request 13](https://github.com/chris01-byte/xoriancnc/pull/13) übernommen ist.

Der letzte Befehl holt alles Nötige und baut die Oberfläche. Das dauert einige Minuten. Bricht es ab, zum Beispiel weil das Netz
ausfällt, einfach noch einmal eingeben.

**Schritt 3: Neu starten.**

```bash
sudo reboot
```

Jetzt erscheint XorianCNC, zuerst mit dem Simulator. So lässt sich alles ausprobieren, bevor eine Maschine daran hängt.

**Gut zu wissen:** Mit `Strg+Alt+F2` kommt man zu einem Textbildschirm und mit `Strg+Alt+F1` zurück. Dort gehören alle Befehle auf
dieser Seite hin.

**Schritt 4: Die Karte anschließen,** wenn es eine gibt. Bei ausgeschalteter Maschine:

```bash
sudo xoriancnc card-port
```

Das Werkzeug fragt, an welchem Anschluss sie steckt, und sagt, ob sie sich meldet. Weiter geht es mit
[Eine Maschine einrichten](neue-maschine.md).

## Aktualisieren

Zuerst am Bildschirm **„Maschine ausschalten“** drücken, dann:

```bash
sudo xoriancnc update
```

Die neue Version entsteht neben der alten. Erst wenn sie fertig ist, schaltet die Maschine um. Dann hat die neue eine Minute Zeit,
sich zu bewähren: Steuerung und Bildschirm müssen so bereit sein wie vorher. Gelingt das nicht, läuft von selbst wieder die alte,
mit allen Daten. Der Bildschirm sagt dann, warum.

Auch ein Stromausfall mittendrin schadet nicht. Nach dem Einschalten läuft entweder ganz die neue oder ganz die alte Version.

Welche läuft, steht unter **„Diagnose“** bei **„Version“**. Geräte, die nur zusehen, laden ihre Seite von selbst neu.

**Auch Ubuntu braucht ab und zu Updates.** Von selbst kommen sie auf diesem Rechner nicht, denn sie starteten sonst mitten im
Programm Dienste neu. Bei ausgeschalteter Maschine:

```bash
sudo apt update && sudo apt upgrade
```

Danach `sudo reboot`.

## Zurück zur alten Version

Gefällt etwas an der neuen nicht, geht es jederzeit zurück, auch nach Wochen:

```bash
sudo xoriancnc rollback
```

Nullpunkte, Werkzeuge und Programme bleiben dabei die von heute. Nur wenn die alte Version sie nicht lesen kann, fragt das
Werkzeug, ob die Daten von damals gelten sollen.

## Sichern

Eine Sicherung ist eine einzige Datei mit allem, was auf der Maschine eingerichtet ist: Profile, Nullpunkte, Werkzeuge,
Nachweise der Inbetriebnahme, Programme und Protokoll. Kennwörter stehen nie darin.

1. Einen USB-Stick in den Rechner der Maschine stecken. Dort erscheint er von selbst.
2. **„Konfiguration“** öffnen und unten **„Sicherung“** wählen.
3. **„Sicherung speichern“** drücken und den Stick antippen.
4. Warten, bis dasteht, dass der Stick heraus darf. Vorher liest die Maschine alles noch einmal und vergleicht.

![Die Seite „Sicherung“](bilder/sicherung.png)

Von einem anderen Gerät aus geht es nicht, dort lässt sich nur zusehen. Am besten sichert man nach der Inbetriebnahme und vor
jedem Umbau. Vor jedem Update sichert sich die Maschine außerdem selbst, aber nur auf ihre eigene Platte.

## Zurückspielen

1. Die Maschine ausschalten und den Stick einstecken.
2. Auf derselben Seite **„Sicherung zurückspielen“** drücken und die Datei antippen.
3. Lesen, was sich ändert: was neu dazukommt, was danach anders ist und was danach fehlt.
4. **„Zurückspielen“** drücken. Die Steuerung startet neu.

![Was sich beim Zurückspielen ändert](bilder/zurueckspielen.png)

Was jetzt gilt, sichert die Maschine vorher. Es ist also nichts verloren, wenn es die falsche Datei war.

**Danach fragt der Startdialog nach jedem Nullpunkt.** Das ist Absicht: Die Sicherung kann Wochen alt sein, und seitdem hat
vielleicht jemand umgespannt. Jeden Nullpunkt prüfen und erst dann bestätigen.

**Auf einem neuen Rechner,** etwa nach einem Plattenschaden, kommen auch die Nachweise der Inbetriebnahme zurück. Gibt es hier schon
welche, bleiben die von heute, denn sie beschreiben, wie die Maschine jetzt verdrahtet ist.

## Programme vom USB-Stick

Am Rechner der Maschine zeigt **„Programm hochladen“** statt der Dateiauswahl eines Browsers eine eigene Liste mit allem, was auf
dem Stick liegt. So bleibt **„Stopp“** immer zu sehen. Auch das Protokoll speichert die Maschine auf den Stick.

![Programme auf einem USB-Stick](bilder/usb-stick.png)

## Wenn etwas nicht klappt

| Was man sieht | Was hilft |
|---|---|
| „XorianCNC braucht Ubuntu 26.04“ | Mit einem anderen Ubuntu geht es nicht. Ubuntu Server 26.04 installieren |
| „Die Maschine ist nicht ausgeschaltet“ | Am Bildschirm **„Stopp“** und dann **„Maschine ausschalten“** drücken, danach noch einmal |
| „Die Steuerung ist noch nicht zu erreichen“ auf dem Bildschirm | Nach dem Einschalten ist das normal. Dauert es länger als zwei Minuten, am Textbildschirm `sudo xoriancnc status` eingeben |
| Seit dem Update geht etwas nicht | `sudo xoriancnc rollback` |
| Der Stick erscheint nicht | Herausziehen und noch einmal einstecken. FAT, exFAT, NTFS und ext4 gehen |
| Auf dem Stick fehlt ein Programm | Die Liste zeigt nur `.ngc`, `.nc`, `.cnc`, `.tap`, `.gcode` und `.txt`, bis in die vierte Ordnerebene |

Mehr steht in der [Anleitung](../service/installation.md#wenn-etwas-nicht-geht) und unter [Störungen](stoerungen.md).
