# ADR-0033: Ubuntu 26.04, drei Konten, eigenes Fenster, Update mit Rückweg

- Status: angenommen
- Datum: 2027-01-02
- Beziehungen: löst ADR-0017 ab, ergänzt ADR-0023 (Maschinenprozess) und ADR-0028 (Rechte)

## Kontext

Die Installation nach Anleitung gelang auf keinem Ubuntu (B-49). Der Dienst läuft seit LP-8 auf Ubuntu 26.04, der
Bildschirm stammt noch von Ubuntu 24.04: GNOME, X11 und ein Chromium, das als Snap die Startseite gar nicht lesen darf.
`update.sh` baut neben der laufenden Version, aber zurück zur alten führt kein Weg, und wer etwas ändert, ändert es in dem
Ordner, aus dem die Maschine gerade läuft. Eine Sicherung gibt es nicht.

Dazu kommt eine Lücke, die seit LP-8 bekannt ist: Service und LinuxCNC laufen unter demselben Konto. Der Echtzeitteil von
LinuxCNC (`rtapi_app`) hat Systemrechte und lädt Bausteine aus jedem Ordner. Wer den Service übernimmt, hat den Rechner.

Vor der Entscheidung ausprobiert, an einem frischen Ubuntu 26.04 mit echtem systemd und in einer virtuellen Maschine mit
Grafik, aber **ohne echte Grafikkarte und ohne Mesa-Karte:** LinuxCNC unter eigenem Konto hinter einem Socket, das Fenster
ohne Anmeldeprogramm, ein USB-Stick ohne Desktop, und dass ein einziger Verweis Programm und Dienste zusammen umschaltet.

## Entscheidung

### Plattform (E11)

Ubuntu 26.04 mit `linuxcnc-uspace`, `linux-image-realtime`, `cage` und PySide6, alles aus dem normalen Archiv. Empfohlen ist
Ubuntu Server: Was nicht da ist, stört nicht. Auf einem anderen Ubuntu lehnt die Installation ab, statt halb zu gelingen.

### Drei Konten, jedes mit eigener Einheit

| Konto | Einheit | Darf |
|---|---|---|
| `xorian` | `xoriand.service` | Netz, eigene Daten. Keine Systemrechte, auch nicht auf Umwegen (`NoNewPrivileges`) |
| `xorian-machine` | `xorian-machine@.service` | LinuxCNC starten, samt Echtzeitteil. Kein Zugang von außen |
| `xorian-screen` | `xorian-screen.service` | das Fenster am Rechner zeigen. Es liest nur die Startseite |

**Der Starter** ist ein kleines Programm unter dem zweiten Konto. Der Service verbindet sich mit einem Socket, den nur er
öffnen darf, systemd startet dafür einen Starter, und der begleitet genau einen Lauf von LinuxCNC, vom Anfang bis nichts
mehr davon übrig ist.

SAFETY: Der Service schickt **Angaben, keine Dateien:** Profil, Werkzeuge, Nullpunkte und Programme als Text. INI und HAL
schreibt der Starter selbst, mit denselben Prüfungen wie der Service. Welche Bausteine der Echtzeitteil lädt, bestimmt also
nie, wer den Service übernommen hat. Auch Programme und MDI-Zeilen prüft die Seite von LinuxCNC noch einmal auf Befehle, die
Dateien schreiben oder Programme starten.

SAFETY: Die Verbindung zwischen Service und Maschinenprozess reicht der Starter an den Service weiter und behält nichts
davon. Stirbt der Service, endet sie wie bisher, und die Maschine hält an (ADR-0023). Neu ist, dass danach jemand aufräumt,
auch wenn der Service nicht wiederkommt.

Auf einem Entwicklungsrechner gibt es keine drei Konten. Dort startet der Service den Starter selbst. Es ist dasselbe
Programm und derselbe Weg, damit die Tests prüfen, was an der Maschine läuft.

### Der Bildschirm

`cage` zeigt genau ein Fenster, und das ist unser eigenes: PySide6 mit der Oberfläche des Service, sonst nichts. Fremde
Adressen, neue Fenster, Kontextmenü, Vergrößern und Zurückwischen gibt es darin nicht. Es läuft als Einheit von systemd auf
dem ersten Textbildschirm, **ohne `greetd`.** Das Konzept sah es vor, aber es startet nur etwas, das systemd auch selbst
startet, und nach einem Absturz kommt das Fenster so in Sekunden wieder.

SAFETY: Ohne Fenster gibt es an der Maschine kein „Stopp“. Deshalb passt es auf sich selbst auf:

- Stürzt die Seite ab oder antwortet sie nicht mehr, lädt das Fenster sie neu. Antwortet das Fenster nicht mehr, startet
  systemd es neu.
- **Es sieht nach, ob wirklich etwas zu sehen ist,** und zwar mit einem Foto des Bildschirms (`grim`) und nicht an der
  eigenen Zeichnung. In der Erprobung meldete die Seite „geladen“, das Fenster hielt sich für gezeichnet, und der Bildschirm
  blieb leer. Dann zeichnet es ohne die Grafikkarte.

Eine Dateiauswahl des Browsers läge über „Stopp“. Am Bildschirm der Maschine liest und schreibt deshalb der Service den
USB-Stick, und die Oberfläche zeigt ihre eigene Liste.

### Ein Ordner je Version

```text
/opt/xoriancnc/
├── current ──▶ 0.15.0-a1b2c3d4     der einzige Ort, der sagt, welche Version gilt
├── 0.15.0-a1b2c3d4/                Programm, Bausteine, Oberfläche, Dienste, alles root
├── 0.14.0-99887766/                die davor
├── previous ──▶ 0.14.0-99887766    wohin „rollback“ führt
└── way-back ──▶ 0.14.0-99887766    nur während der Probezeit
```

Dienste, Regeln und das Werkzeug `xoriancnc` sind Verweise durch `current`. **Umgeschaltet wird mit einem einzigen
Umbenennen.** Danach gilt alles Neue oder alles Alte, nie ein Gemisch. Was neu ist, steht vorher ganz auf der Platte.

### Update

`sudo xoriancnc update`:

1. Die neue Version holen, in ihrem Ordner bauen und fragen, ob sie mit dem gespeicherten Profil starten kann. So lange
   läuft die alte weiter und die Maschine lässt sich bedienen. Scheitert etwas, ist nichts geändert.
2. Den Service bitten zu enden, **aber nur, wenn die Maschine aus ist.** Das entscheidet er selbst und in einem Schritt.
   Ein Blick von außen käme immer einen Augenblick zu früh.
3. Alle Daten sichern.
4. `current` umstellen. Ab hier läuft die **Probezeit:** Innerhalb von 60 s muss die neue Version antworten, ihre Steuerung
   muss laufen und ihr Bildschirm verbunden sein, so wie es vorher war. Schaltet jemand in dieser Zeit die Maschine ein, hat
   sie sich bewährt: Dann wird nichts mehr zurückgenommen.
5. Gelingt das, ist die neue Version angenommen, und `previous` zeigt auf die alte. Sonst gelten wieder die alte und die
   Daten von eben.

SAFETY: Fällt in der Probezeit der Strom aus, gilt nach dem Einschalten die alte Version. Was sich nicht bewährt hat, startet
nie von selbst.

`sudo xoriancnc rollback` geht auch später zurück, aber nur zu einer Version, die sich auf diesem Rechner schon bewährt hat.
Die Daten bleiben dabei die von heute, außer die alte Version versteht sie nicht. Dann nennt das Werkzeug die Sicherung von
damals und fragt.

Eine Kopie von git liegt auf der Maschine nicht mehr. Jedes Update holt die Version neu. Mit ihr verschwinden alle Fälle, in
denen ein Stromausfall den Bestand von git beschädigte.

### Sicherung

Eine Datei mit Profilen, Nullpunkten, Werkzeugen, Nachweisen, Programmen und Protokoll. Sie entsteht mit einem Knopf, mit
`sudo xoriancnc backup` und vor jedem Update. Zurückspielen geht nur bei ausgeschalteter Maschine, zeigt vorher, was sich
ändert, und sichert zuerst den jetzigen Stand.

SAFETY: Nach dem Zurückspielen fragt der Startdialog nach jedem Nullpunkt noch einmal, und welche Teile auf dem Tisch stehen,
gilt als unbekannt. Die Datei kann Wochen alt sein. **Nachweise der Inbetriebnahme** sagen, wie die Maschine verdrahtet ist,
nicht, wie sie es war. Deshalb bleiben die von heute, und eine andere Maschine bekommt nie welche aus einer Datei. Nur auf
einem Rechner ohne einen einzigen Nachweis, etwa nach einem Plattenschaden, gelten die aus der Sicherung.

Getauscht wird erst beim nächsten Start des Service, bevor er etwas davon öffnet. Jeder Ordner wechselt mit einem einzigen
Umbenennen, und was ein Stromausfall unterbricht, geht beim nächsten Start weiter.

### Das Betriebssystem

SAFETY: Ubuntu Server spielt Sicherheitsupdates von selbst ein und startet danach Dienste neu, die etwas davon benutzen. Mitten
im Programm wäre das Werkstück verloren. Die Installation schaltet beides ab. Aktualisiert wird, wenn jemand es sagt, und
dann bei ausgeschalteter Maschine.

## Folgen

- Auf dem Rechner gibt es keinen Desktop mehr, nur noch die Steuerung und Textbildschirme (`Strg+Alt+F2`).
- Wer das Konto des Service übernimmt, kann die Maschine bedienen, aber nicht den Rechner. Ein falsches Profil bleibt möglich.
- Sicherheitsupdates von Ubuntu kommen nur noch, wenn jemand sie einspielt. Das steht in der Anleitung und im Wiki.
- Ein Update braucht Platz für zwei Versionen und eine Internetverbindung.
- Ob das beschleunigte Zeichnen auf einem echten Rechner gelingt, ist offen. Das Fenster kommt auch ohne aus.

## Neue Bausteine

| Baustein | Wozu | Lizenz |
|---|---|---|
| PySide6 mit Qt WebEngine | das Fenster | LGPL-3.0 oder GPL-2.0, Chromium darin BSD-3-Clause |
| cage, wlroots | zeigt ein einziges Fenster | MIT |
| seatd | gibt `cage` den Bildschirm, ohne dass sich jemand anmeldet | MIT |
| grim | fotografiert den Bildschirm für das Nachsehen | MIT |

Alle kommen aus dem Archiv von Ubuntu und laufen in eigenen Prozessen.

## Verworfen

- **`greetd`:** siehe oben.
- **AppArmor statt eines zweiten Kontos:** Es könnte den Echtzeitteil auf die Bausteine von LinuxCNC beschränken. Der Service
  behielte aber den Weg zu jedem anderen Programm mit Systemrechten.
- **Gespeicherte INI- und HAL-Dateien vom Service:** Damit wäre die Trennung nur gemalt.
- **Zwei ganze Systemabbilder (A/B):** Sie nähmen auch Ubuntu mit zurück, aber das verlangte eine eigene Distribution (Stufe 2).
- **Update aus der Oberfläche:** Es braucht root. Ein Knopf gäbe dem Service genau das Recht, das er nicht haben soll.
