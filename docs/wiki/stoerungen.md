# Störungen

*[Zur Startseite des Wikis](README.md)*

> [!CAUTION]
> Bewegt sich etwas, das stehen soll: **zuerst den Not-Aus drücken,** dann lesen.

- [Zuerst: die Ursache finden](#zuerst-die-ursache-finden)
- [Was ich sehe](#was-ich-sehe)
- [Das Fenster ist zu](#das-fenster-ist-zu)
- [Die Steuerung startet nicht](#die-steuerung-startet-nicht)
- [Die Maschine geht nicht an](#die-maschine-geht-nicht-an)
- [Die Inbetriebnahme kommt nicht weiter](#die-inbetriebnahme-kommt-nicht-weiter)
- [Ein Programm startet nicht](#ein-programm-startet-nicht)
- [Meldungen, die nie vorkommen dürfen](#meldungen-die-nie-vorkommen-dürfen)
- [Hilfe holen](#hilfe-holen)

## Zuerst: die Ursache finden

XorianCNC nennt fast immer den Grund. Er steht an drei Stellen:

1. **oben links im Zustandsfeld:** was gerade gilt und was zu tun ist
2. **in den Meldungen:** ein Druck auf die Zeile oben in der Mitte öffnet die Liste
3. **unter „Diagnose“ im „Protokoll“:** alles der Reihe nach, mit Uhrzeit. Das hilft auch noch Tage später

## Was ich sehe

| Anzeige | Bedeutung | Was zu tun ist |
|---|---|---|
| **„Not-Aus“** | Der Taster ist gedrückt oder noch nicht zurückgesetzt | Entriegeln, einschalten, referenzieren |
| **„Nicht referenziert“** | Nach jedem Einschalten so | **„Referenzfahrt“** |
| **„Steuerung ausgefallen“** | LinuxCNC läuft nicht mehr, die Ursache steht dabei | Steht die Maschine nicht: Not-Aus. Sonst Ursache beheben, **„Steuerung neu starten“**, einschalten, referenzieren, [eingesetztes Werkzeug nennen](nullpunkte-und-werkzeuge.md#welches-werkzeug-steckt), **Nullpunkte prüfen** |
| Werte sind blass | Sie sind älter als eine halbe Sekunde | Warten, meist ist es gleich vorbei |
| **„Keine Verbindung zur Maschine“** | Seit zwei Sekunden kommt nichts Neues. Ein Programm kann weiterlaufen | Soll die Maschine stehen: Not-Aus. Sonst warten, die Seite versucht es von allein |
| **„Stopp nicht zugestellt“**, **„Stopp nicht bestätigt“**, **„Stopp nicht ausgeführt“** | Der Stopp kam nicht an, oder niemand meldet, dass die Maschine steht | Not-Aus |
| **„Kein Zugang“** | Diese Seite hat den Zugangsschlüssel nicht | Seite über die [richtige Adresse](#das-fenster-ist-zu) öffnen oder die Adresse in das Feld einfügen. Am Bildschirm der Maschine: Maschine sicher stillsetzen, Rechner neu starten |
| „Das Maschinenprofil … gilt nicht“ | Das aktive Profil passt nicht zur neuen Fassung | Unter **„Konfiguration“** eine Kopie berichtigen und aktivieren |
| **„Die Anzeige ist ausgefallen“** | Nur der Bildschirm ist abgestürzt. Die Maschine macht weiter, was sie gerade tat, auch ein Programm | Soll sie stehen: Not-Aus. Sonst kommt die Anzeige nach wenigen Sekunden von selbst wieder. Kommt es noch einmal vor, den Text unter **„Für einen Fehlerbericht“** festhalten |
| Nicht lesbar: … | Einzelne Angaben fehlen, die übrigen stimmen | Der Grund steht im Protokoll. „Stopp“ und Ausschalten gehen trotzdem |
| **„vielleicht T…“** | Nach einem abgebrochenen Wechsel ist unklar, was steckt | Nachsehen und [mit Nummer und Länge nennen](nullpunkte-und-werkzeuge.md#welches-werkzeug-steckt) |
| Eine Taste ist grau | Es geht gerade nicht | Das Zustandsfeld sagt, was vorher nötig ist |
| **„gesperrt“** auf einer Taste | Die Funktion ist noch nicht sicher und deshalb abgeschaltet | Ein Druck darauf nennt den Grund |

Alle Anzeigen mit Einzelheiten stehen unter [Steuerung und Meldungen](../service/steuerung.md).

## Das Fenster ist zu

Ein laufendes Programm fährt weiter, auch ohne Fenster. Soll die Maschine stehen: Not-Aus.

- **Am Rechner der Maschine** kommt es von allein wieder, nach einem Absturz sofort. Sagt es länger als zwei Minuten, dass die
  Steuerung nicht zu erreichen ist, hilft [diese Tabelle](installation.md#wenn-etwas-nicht-klappt).
- **Sonst** braucht ein neues Fenster die Adresse mit dem Zugangsschlüssel. Im Ordner `xoriancnc` ein Terminal
  öffnen und eingeben:

```bash
.venv/bin/python -m xoriand --show-link
```

Die Seite zeigt dann sofort, was die Maschine gerade tut. Wie man am installierten Rechner ein zweites Fenster
öffnet, steht in der [Anleitung zur Installation](../service/installation.md#wer-bedienen-darf).

## Die Steuerung startet nicht

Die Oberfläche nennt die Ursache und die letzten Zeilen von LinuxCNC. Die häufigsten:

| Meldung | Abhilfe |
|---|---|
| „LinuxCNC ist auf diesem Rechner nicht installiert." | `sudo apt install linuxcnc-uspace` |
| „Das Python-Modul von LinuxCNC fehlt." | Zuerst `sudo apt install linuxcnc-uspace`. War es schon da, wurde die Umgebung ohne `--system-site-packages` angelegt: Service mit `Strg+C` beenden, Ordner `.venv` löschen und neu [einrichten](inbetriebnahme.md#teil-1-im-simulator) |
| Auf diesem Rechner läuft schon ein anderes LinuxCNC | Es dort beenden. XorianCNC tut das absichtlich nicht selbst |
| In einem Terminal dieses Rechners ist noch „halrun“ offen | Dort `exit` eingeben, dann **„Steuerung neu starten“** |
| Zeile … in /etc/xoriancnc/custom.hal stimmt nicht | Diese Zeile der eigenen Verdrahtung verbessern, dann neu starten |
| „Unter … antwortet keine Karte." | Hat die Mesa-Karte Strom, steckt das Netzwerkkabel, stimmt die Adresse im Profil, und ist der [Netzwerkanschluss](maschinenprofil.md#welche-karten-gehen) des Rechners dafür eingerichtet? |
| „Die Karte antwortet, ihre Klemmen aber nicht." | Die Klemmen der 7i76E brauchen eigene 24 V. Sind die da, passt vielleicht die Firmware der Karte nicht |
| „Es antwortet eine …. Das Profil nennt eine andere Karte." | Im Profil unter `[controller]` die richtige Karte eintragen und jede Klemme neu prüfen, denn die Nummern bedeuten dort etwas anderes |
| „… hat sich beim Start beendet", ohne weiteren Grund | Meist ein Fehler in eigenen HAL-Zeilen. Datei und Zeile stehen in der Ausgabe |
| „Die Freigabekette …" | Eigene HAL-Zeilen verändern die Schutzschaltung. Zeilen prüfen |
| „Welches Profil gilt, steht nicht mehr in …“ | Unter **„Konfiguration“** beim richtigen Profil **„Wieder verwenden“** oder **„Entwurf fortsetzen“** drücken, prüfen und aktivieren |
| „… ist erst ein Entwurf“ oder „Es ist noch kein Profil aktiviert“ | Beim ersten Start genannt, hatte das Profil Warnungen. Unter **„Konfiguration“** **„Entwurf fortsetzen“** drücken, prüfen, jede Warnung lesen und bestätigen, dann aktivieren. **Sagt die Meldung, dass die Datei nicht gilt, zuerst sie verbessern und „Steuerung neu starten“ drücken:** Im Entwurf stehen noch die Werte von davor |
| „… zählt nicht, denn es gibt schon andere Entwürfe“ | Beim Start ist jetzt eine andere Datei genannt als beim ersten Mal, und im Entwurf stehen die Werte der ersten. Sind die der neuen richtig, sie in die erste Datei übernehmen und wieder diese nennen |
| „… lautet inzwischen anders. Zuerst die Steuerung neu starten“ | Jemand hat die Datei vom Start geändert, und im Entwurf stehen noch die alten Werte. **„Steuerung neu starten“** drücken. Danach holt **„Entwurf fortsetzen“** die neuen Werte in den Editor. Dann prüfen und aktivieren |
| „… lautet inzwischen anders als das, was geprüft ist“ | Nach dem Druck auf „aktivieren“ hat noch jemand dieses Profil geändert, vielleicht in einem anderen Fenster. Nichts ist aktiviert. **„Entwurf fortsetzen“** drücken, nachsehen, ob jeder Wert stimmt, dann prüfen und aktivieren |
| „Die Profildatei … ist geändert.“, „… lautet anders als das Profil, das gilt.“ oder „Beim Start ist eine andere Profildatei genannt als bisher: …“ | Welche Werte gelten sollen, muss jetzt ein Mensch entscheiden, vorher bewegt sich nichts. Unter **„Konfiguration“** steht der Inhalt der Datei unter dem Namen aus der Meldung. Soll er gelten: dort **„Entwurf fortsetzen“** oder **„Wieder verwenden“** drücken, prüfen und aktivieren. Soll es beim bisherigen Profil bleiben: bei diesem **„Wieder verwenden“** drücken, prüfen und aktivieren. War es ein Versehen, geht es auch so: die Datei zurückändern und **„Steuerung neu starten“** drücken. War die falsche genannt, den Service beenden und mit der richtigen starten. Endet die Meldung mit „Ohne „--profile“ startet sie gleich mit …“, läuft er nicht als der eingerichtete Dienst: Jemand hat ihn von Hand gestartet, und dann kommt die Frage jedes Mal |
| „Das Profil … ist in der Ablage geändert, seit es jemand aktiviert hat.“ | Jemand hat die Datei mit einem Editor geändert oder aus einer Sicherung zurückgeholt. Bevor sich damit etwas bewegt, muss ein Mensch sie ansehen: unter **„Konfiguration“** dort **„Wieder verwenden“** drücken, prüfen, ob jeder Wert stimmt, und aktivieren. Die Werte von davor stehen nur noch in einer Sicherung |
| „Zu diesem Profil gibt es noch … zu bestätigen.“ | Nach einem Update kennt die Software zu diesem Profil eine Gefahr, die noch niemand gelesen hat. Unter **„Konfiguration“** dort **„Wieder verwenden“** drücken, prüfen, jede Warnung lesen und bestätigen, dann aktivieren |
| „Die Profildatei … fehlt oder ist nicht zu lesen.“ | Ob sie inzwischen anders lautet, weiß jetzt niemand. Den Stick wieder einstecken oder die Datei zurückholen und **„Steuerung neu starten“** drücken. Ist sie da, darf der Dienst sie vielleicht nicht lesen: `sudo chmod a+r` und dahinter die Datei eingeben, dann neu starten. Gibt es sie nicht mehr: unter **„Konfiguration“** beim bisherigen Profil **„Wieder verwenden“** drücken, prüfen und aktivieren. Der eingerichtete Dienst fragt danach nicht mehr nach ihr. Wer den Service von Hand startet, lässt `--profile` weg |
| „… antwortet nicht. Antwortet sie wieder, …“ | Der Datenträger mit der Profildatei klemmt. Stick oder Netzlaufwerk prüfen, die Datei am besten auf die Platte dieses Rechners kopieren und beim Start diese nennen |
| „Ob das Profil noch gelten soll, ließ sich nicht feststellen“ | Die Platte antwortet nicht. Noch einmal **„Steuerung neu starten“** drücken. Kommt es wieder, siehe [Die Platte ist voll oder kaputt](#die-platte-ist-voll-oder-kaputt) |
| „Das Aktivieren von … ist nicht zu Ende gekommen.“ | Der Service endete dabei, etwa weil der Strom ausfiel. Unter **„Konfiguration“** das Profil öffnen, das gelten soll, prüfen und aktivieren: einen Entwurf mit **„Entwurf fortsetzen“**, das bisherige mit **„Wieder verwenden“** |
| „Profil … ist nicht aktiviert.“ | Es gilt weiter das Profil von davor. Der Grund steht dahinter, in voller Länge unter **„Meldungen“**. Unter **„Konfiguration“** noch einmal prüfen und aktivieren. Nimmt der Service das an, verschwindet die Meldung von allein. Was gilt, steht dort neben der Taste |
| „Ob Profil … jetzt gilt, ist offen.“ | Der Service hat auf „aktivieren“ nicht geantwortet, es aber vielleicht noch getan. **Maschine nicht einschalten,** bevor es feststeht: Unter **„Konfiguration“** steht neben der Taste, welches Profil gilt |
| „Der Machine-Service antwortet nicht. Vielleicht holt er es noch nach.“ | Meist klemmt die Platte. Eine Minute warten, eine andere Ansicht öffnen, dann wieder **„Konfiguration“**: Erst jetzt nennt die Liste sicher, was gespeichert und was aktiv ist. Kommt es wieder, siehe [Die Platte ist voll oder kaputt](#die-platte-ist-voll-oder-kaputt) |
| „… zählt nicht mehr, nur noch der Entwurf …“ | Diese Datei und der Entwurf unter **„Konfiguration“** lauten verschieden, und es gilt der Entwurf. Dort nachsehen, ob jeder Wert stimmt, vor allem Schritte je Millimeter und Verfahrwege, und erst dann aktivieren |
| „… geht nicht als Name für ein Profil“ | Die Datei so umbenennen, wie die Meldung es vorschlägt, und mit dem neuen Namen starten oder installieren |
| „Das aktive Profil … lässt sich nicht laden.“ oder „Das Maschinenprofil … gilt nicht.“ mit „Sie lässt sich nicht lesen“ | Unter **„Konfiguration“** steht bei ihm „Datei fehlt oder ist unlesbar“. Dort **„Entwurf aus Profil erstellen“** drücken, das holt den zuletzt aktivierten Wortlaut zurück, prüfen und den Entwurf aktivieren. Oder ein anderes Profil aktivieren. Steht in der Meldung „Permission denied“, fehlt dem Dienst nur das Recht: [Der Dienst darf seine Daten nicht lesen](#der-dienst-darf-seine-daten-nicht-lesen) |
| „Die Werkzeugtabelle … lässt sich nicht lesen.“ | Die genannte Datei aus einer Sicherung zurückholen. Gibt es keine, die Datei umbenennen: Dann beginnt eine leere Tabelle, und **alle Längen sind neu zu messen** |
| „Die gesicherten Nullpunkte … sind unvollständig.“ | Genauso. Ohne die Datei stehen alle Nullpunkte auf 0, und **alle sind neu zu setzen** |

Startet die Steuerung danach nicht von selbst, **„Steuerung neu starten“** drücken.

### Die Platte ist voll oder kaputt

Die Meldungen sagen dann „Die Festplatte ist voll.“ oder „Die Festplatte lässt sich nur lesen.“ Bildschirm und
„Stopp“ gehen trotzdem weiter, neue Nullpunkte überstehen aber keinen Neustart.

- **Voll:** Platz schaffen. Alte Programme lassen sich unter **„Programm“** löschen. Was sonst viel Platz
  braucht, zeigt am Terminal `df -h` und `sudo du -xh / | sort -h | tail`. Danach **„Steuerung neu starten“**.
- **Nur noch lesbar:** Ubuntu schützt so eine beschädigte Platte. Maschine nicht weiter benutzen, Daten sichern,
  Rechner neu starten. Kommt es wieder, die Platte tauschen.

### Der Dienst darf seine Daten nicht lesen

So ist es oft, nachdem jemand Dateien von Hand als root dorthin kopiert hat. Mit
[„Sicherung zurückspielen“](installation.md#zurückspielen) passiert es nicht. Am Rechner der Maschine:

```bash
sudo chown -R xorian:xorian /var/lib/xoriancnc
```

## Die Maschine geht nicht an

| Meldung | Abhilfe |
|---|---|
| **„Inbetriebnahme fehlt“** auf der Taste, **„Zuerst die Inbetriebnahme“** im Zustandsfeld | An dieser Maschine hat noch niemand nachgewiesen, dass Karte, Not-Aus und Schalter stimmen. Unter **„Konfiguration“** führt **„Inbetriebnahme“** durch die ersten drei Seiten: [Eine Maschine einrichten](neue-maschine.md#teil-2-die-inbetriebnahme). Nach einer geänderten Klemme steht dort **„neu nötig“** |
| „Der Not-Aus steht noch an.“ | Entriegeln und den Schaltschrank wieder einschalten. Sonst ist die Rückmeldung unterbrochen, ein abgerissener Draht genügt |
| „Endschalter ausgelöst: …“ | [Vom Endschalter wegfahren](bedienung.md#eine-achse-steht-auf-ihrem-endschalter) |
| „Der Antrieb … meldet eine Störung. Hat er Strom?“ | Nachsehen, was der Antrieb anzeigt. Meist fehlt ihm der Strom |
| „Das Einschalten hat zu lange gedauert, die Achse ist nicht gefahren.“ | Die Antriebe brauchten noch, etwa nach dem Not-Aus. Den Knopf noch einmal halten |
| „Die Mesa-Karte antwortet nicht mehr.“ | Das Netzwerkkabel und ihren Strom prüfen, dann **„Steuerung neu starten“** |
| „Die Mesa-Karte hat sich abgeschaltet, oder ihren Klemmen fehlt der Strom.“ | Bei der 7i76E die 24 V an den Klemmen prüfen, dann **„Steuerung neu starten“**. Kommt es wieder, ist der Rechner überlastet |
| „Gerade prüft … die Seite …“, auf der Taste **„Erst „Prüfen beenden““** | An einem Gerät läuft die Inbetriebnahme, und jemand hat die Hände in der Maschine. Erst dort **„Prüfen beenden“** drücken, auch wenn auf der Seite nichts mehr fehlt |
| „Das Gerät, an dem … die Seite … geprüft hat, ist nicht mehr verbunden.“ | Ein Tablet schläft, oder sein Netz ist weg. An der Maschine nachsehen, ob noch jemand hineinfasst. Dann unter **„Konfiguration“**, **„Inbetriebnahme“** auf **„Prüfen beenden“** |
| „Achse … führe so noch tiefer hinein“ beim Wegfahren vom Endschalter | Ihre Enden sind im Profil vertauscht, oder sie läuft verkehrt herum. Den Not-Aus drücken und sie von Hand wegdrehen. Danach das berichtigte Profil aktivieren |

Unter **„Diagnose“** steht, welcher Schalter ausgelöst und welcher Antrieb gestört ist. Steht dort **„keiner“** oder
**„nicht angeschlossen“**, gibt es dieses Signal laut Profil nicht.

## Die Inbetriebnahme kommt nicht weiter

Was die Seite verlangt, steht groß da, und darunter, was ihr aufgefallen ist. Weiter geht es nur mit einem echten Signal.

| Was man sieht | Abhilfe |
|---|---|
| Man drückt den Schalter, und nichts ändert sich | Am Eingang kommt nichts an. Bei einem Öffner mit dem Messgerät prüfen, ob er unterbricht. Unter **„Diagnose“** steht, an welchem Eingang Strom fließt |
| „Gemeldet hat sich stattdessen Eingang …“ | Die Drähte sind anders angeschlossen als eingetragen. Was man dann tut, steht unter [Wenn etwas nicht stimmt](neue-maschine.md#wenn-etwas-nicht-stimmt) |
| „… meldet sich schon“, obwohl ihn niemand berührt | Die Achse steht darauf, sein Draht ist ab, er ist ein Schließer und als Öffner eingetragen, oder er hängt an einer anderen Klemme. Ihn trotzdem betätigen, dann zeigt es sich |
| „Zugleich haben sich Eingang … gemeldet.“ | Zwei Schalter wurden zusammen betätigt, oder ein Draht liegt an zwei Klemmen. Nur den verlangten auslösen |
| **„Not-Aus entriegeln“**, obwohl keiner gedrückt ist | Die Kette ist trotzdem offen. Das Sicherheitsrelais zurücksetzen. Hilft das nicht, ist der Draht seiner Rückmeldung ab |
| „Er ist noch nicht wieder so wie am Anfang.“ | Beim Beginnen war er schon betätigt, oder die Achse stand darauf. **„Noch einmal beginnen“**, ohne ihn zu berühren |
| „Es meldet sich aber noch: …“ am Ende einer Seite | Dort ist noch etwas betätigt, abgezogen oder ausgesteckt, etwa ein Taster, der schon im Schrank liegt. Ist das nicht so, stimmt die Kontaktart nicht. Wer trotzdem beendet, prüft es noch einmal |
| „Störungsmeldung … liegt schon an“ | Der Antrieb hat keinen Strom. Auf den Seiten 1 bis 3 [die Motorkabel abziehen und den Antrieb einschalten](neue-maschine.md#seite-1-bis-3-noch-ohne-motoren) |
| **„Seite beginnen“** ist grau, und darüber steht, was zu berichtigen ist | Alles andere auf dieser Seite ist fertig. **„Entwurf mit diesen Werten“** drücken und aktivieren |
| „Bitte zuerst 2 mm in die Richtung fahren, in der gemessen wird.“ | Das Spiel ist noch nicht heraus. Zwei Schritte zu 1 mm, dann die Messuhr auf null |
| „Die Achse ist zurückgefahren“ oder „Der Einrichtbetrieb war zwischendurch aus“ beim Maßstab | Die Messung zählt nicht mehr. Zwei Schritte in einer Richtung fahren, die Messuhr auf null stellen und die Seite neu beginnen |
| „Er hat sich gemeldet, aber die Achse fuhr gerade nicht.“ | Gezählt wird nur, wenn die Achse selbst auf den Schalter fährt. Die Hand bleibt weg |
| „Achse … bekommt erst dann eine Referenz, wenn feststeht, wohin und wie weit sie fährt.“ | Es fehlen noch Punkte auf den Seiten 5 bis 7. Die Meldung nennt sie |
| „Referenziert, aber der Schalter ist noch ausgelöst.“ | Unter **„Angaben“**, Seite **„Referenz“**, den Wert **„Danach weg vom Schalter“** größer eintragen |
| **„Laufen lassen“** ist grau | Alle Achsen referenzieren, unter **„Werkzeuge“** mit **„Was steckt?“** sagen, dass nichts steckt, und warten, bis die Spindel steht |
| „Der Not-Aus kam dazwischen.“ | Ob die Maschine an diesem Schalter von selbst ausgeht, hat sich so nicht gezeigt. Noch einmal darauf fahren, mit der Hand am Not-Aus |
| „Die Achse hat noch ihre Referenz.“ | Damit hält sie vor dem Schalter an. Die Maschine aus- und wieder einschalten |
| „Der Endschalter hat sich gemeldet, aber die Maschine ging nicht aus.“ | **Nicht weiterarbeiten.** Genau das darf nie geschehen. Protokoll speichern und [Hilfe holen](#hilfe-holen) |

Mitten in einer Seite aufzuhören schadet nicht. Was nachgewiesen ist, bleibt auch nach einem Neustart.

## Ein Programm startet nicht

Der Startdialog nennt Zeile und Grund. Was dahintersteckt, erklärt [Programme](programme.md#der-startdialog).

Ist **„Start“** grau, fehlt eine Voraussetzung:

1. Die Maschine ist eingeschaltet und zeigt **„Bereit“**.
2. Alle Achsen sind referenziert.
3. Ein Programm ist geladen. Hochladen allein genügt nicht.

## Meldungen, die nie vorkommen dürfen

Erscheint eine davon, die Maschine nicht weiter benutzen. Protokoll speichern und Hilfe holen.

- Der Abbruch wirkt nicht, die Maschine wird ausgeschaltet. Nur in der Referenzfahrt kann es an einem
  Referenzschalter liegen, dann steht der Grund gleich danach
- LinuxCNC hat die Maschine nicht ausgeschaltet
- Der Jog der Achse … endet nicht
- Achse … verlässt den geprüften Bereich
- LinuxCNC übernimmt Nullpunkt, Werkzeuglänge oder modale G-Codes nicht wie angezeigt

## Hilfe holen

Wer einen Fehler meldet, hilft mit drei Dingen am meisten:

1. dem **Protokoll**: **„Diagnose“**, dann **„Protokoll speichern“**
2. dem Programm, das lief
3. einem Satz, was man erwartet hat und was stattdessen geschah

Gemeldet wird auf [GitHub unter „Issues“](https://github.com/chris01-byte/xoriancnc/issues). Die Seite ist
öffentlich. Im Protokoll stehen Namen von Programmen, MDI-Zeilen, die Werkzeugtabelle, Pfade mit dem Namen des
Benutzerkontos und Adressen aus dem eigenen Netz. Vorher durchsehen. Den Zugangsschlüssel enthält es nicht.
