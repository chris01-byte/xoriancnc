# Bedienung

*[Zur Startseite des Wikis](README.md)*

Diese Seite erklärt die Arbeit am Bildschirm. Wie XorianCNC zum ersten Mal startet, steht unter
[Inbetriebnahme](inbetriebnahme.md).

- [Der Bildschirm](#der-bildschirm)
- [Anhalten](#anhalten)
- [Ein Arbeitstag](#ein-arbeitstag)
- [Einschalten und referenzieren](#einschalten-und-referenzieren)
- [Von Hand fahren](#von-hand-fahren)
- [Einrichtbetrieb](#einrichtbetrieb)
- [Ein Programm fahren](#ein-programm-fahren)
- [Werkzeug wechseln](#werkzeug-wechseln)
- [Parken und ausschalten](#parken-und-ausschalten)
- [Meldungen](#meldungen)
- [Tasten](#tasten)
- [Zusehen](#zusehen)

## Der Bildschirm

![Die Ansicht „Einrichten“](bilder/einrichten.png)

Die Seite rollt nie. Was hier steht, steht in jeder Ansicht an derselben Stelle.

| Wo | Was |
|---|---|
| oben links | **Zustandsfeld:** was die Maschine gerade tut, und darunter, was zu tun ist |
| oben Mitte | das geladene Programm mit Fortschritt, darunter die neueste Meldung |
| oben rechts | **„Stopp“** |
| links | **Istwerte**, im Simulator steht das dabei, darunter Werkzeug (T), Vorschub (F), Spindel (S) und Eilgang (G0) |
| Mitte | die gewählte Ansicht |
| rechts | Tasten für das, was sich in dieser Ansicht tun lässt |
| unten | die sechs Ansichten, Uhr, hell oder dunkel |

**Was das Zustandsfeld sagt:**

| Anzeige | Bedeutung | Was zu tun ist |
|---|---|---|
| **„Not-Aus“** | Der Not-Aus ist gedrückt oder noch nicht zurückgesetzt | Entriegeln, dann einschalten |
| **„Maschine aus“** | Bereit zum Einschalten | **„Maschine einschalten“**. Steht darunter **„Zuerst die Inbetriebnahme“**, fehlt noch [ein Nachweis](neue-maschine.md#was-ohne-nachweis-nicht-geht). Steht dort **„Jemand fasst in die Maschine“**, prüft gerade jemand Schalter und Drähte, vielleicht an einem anderen Gerät |
| **„Nicht referenziert“** | Die Steuerung kennt die Lage der Achsen nicht | **„Referenzfahrt“** |
| **„Bereit“** | Alles steht, die Maschine wartet | – |
| **„Joggen“**, **„Referenzfahrt“**, **„Antasten“**, **„Vorgang läuft“**, **„Programm läuft“** | Achsen fahren | Hände weg |
| **„Probelauf“** | Ein Programm fährt ab, ohne zu fräsen: Z ist ganz oben gesperrt, X und Y fahren wirklich | Hände weg. [Mehr dazu](programme.md#probelauf) |
| **„Einrichtbetrieb“** | Achsen fahren einzeln, auch ohne Referenz, je Druck ein Schritt | [Mehr dazu](#einrichtbetrieb) |
| **„Pause“** | Ein Programm ist angehalten und geht auf Druck weiter | **„Fortsetzen“** oder **„Stopp“** |
| **„Werkzeugwechsel“** | Das Programm wartet auf ein Werkzeug | [Werkzeug wechseln](#werkzeug-wechseln) |
| **„Störung“** | LinuxCNC ist ausgefallen. In der Ansicht steht **„Steuerung ausgefallen“** mit der Ursache | [Störungen](stoerungen.md#was-ich-sehe) |

Steht darunter „Nicht lesbar“, ist unbekannt, ob sich etwas bewegt. Dann so vorsichtig sein, als führe die
Maschine.

Dort steht auch, was die Spindel tut. „Spindel steht“ erscheint nur, wenn der Umrichter den Stillstand
gemessen hat. Sonst heißt es „Spindel aus oder im Auslauf“, und man sieht selbst nach.

Werte, die älter als eine halbe Sekunde sind, werden blass. Nach zwei Sekunden deckt **„Keine Verbindung zur
Maschine“** alles zu.

## Anhalten

**„Stopp“** steht oben rechts, in jeder Ansicht und neben jedem Dialog. Es hält jede Bewegung an: Programm,
einzelne Zeile, Joggen, Referenzfahrt. Auch die Spindel schaltet es aus, sie läuft dann aus. Es wirkt beim
Drücken, nicht erst beim Loslassen. Die Taste Esc tut dasselbe.

**Solange sich etwas bewegt, kein Programm hochladen und kein Protokoll speichern.** Dabei legt der Browser
etwas über die Seite, und der nächste Druck auf „Stopp“ oder Esc geht verloren.

> [!CAUTION]
> **„Stopp“ ist kein Not-Aus.** Es braucht Software, Rechner und LinuxCNC. Ist jemand in Gefahr, immer den roten
> Not-Aus-Taster an der Maschine drücken.

Eine Maschine steht nicht sofort. Eine schwere braucht Sekunden, und der Weg ist länger, als man nach der
Beschleunigung im Profil rechnen würde. Den Bremsweg misst man einmal und hängt ihn an der Maschine aus.

Diese Anzeigen bedeuten: **sofort Not-Aus drücken.** Es gibt sie auch für „Maschine ausschalten“.

| Anzeige | Warum |
|---|---|
| **„Stopp nicht zugestellt“** | Der Service hat den Stopp nicht bekommen |
| **„Stopp nicht bestätigt“** | Er hat ihn, meldet aber keinen Stillstand |
| **„Stopp nicht ausgeführt“** | Er konnte ihn nicht ausführen |

Nach „Stopp“ nimmt die Seite kurz nur noch an, was anhält. Das ist Absicht: Wer aus Schreck mehrmals drückt,
soll nichts in Gang setzen.

## Ein Arbeitstag

1. Einschalten
2. Referenzfahrt
3. Steckt schon ein Werkzeug, es der Steuerung [nennen](nullpunkte-und-werkzeuge.md#welches-werkzeug-steckt)
4. Werkzeuge eintragen oder prüfen
5. Werkstück spannen, Nullpunkt setzen, von Hand oder durch [Antasten](antasten.md)
6. Programm laden und die Bahn ansehen
7. Starten, dabei bleiben, bei jedem Werkzeugwechsel bestätigen
8. Am Ende **„Maschine ausschalten“** oder, wenn Z ohne Strom absinkt,
   [**„Parken und ausschalten“**](#parken-und-ausschalten)

Erst die Werkzeuge, dann der Nullpunkt: Wer danach eine Werkzeuglänge ändert, muss Z neu setzen.

## Einschalten und referenzieren

In der Ansicht **„Einrichten“** rechts **„Maschine einschalten“** drücken.

**Nach jedem Einschalten ist eine Referenzfahrt nötig,** auch nach Not-Aus. Ohne Strom lassen sich Achsen
verschieben, und die Steuerung merkt es nicht.

**„Referenzfahrt“** öffnet eine Rückfrage. Sie nennt, welche Achse zuerst wohin fährt. Der Weg muss frei sein.
Dann **„Referenzfahrt starten“** drücken.

Steht dort **„Referenzschalter schon ausgelöst“**, fährt die Achse zuerst andersherum als sonst. Vorher an der
Maschine nachsehen: Steht sie wirklich auf dem Schalter? Wenn nicht, klemmt er oder ist falsch angeschlossen.
Dann nicht starten.

Steht dort **„Achse ohne Referenzschalter“**, bewegt sich diese Achse nicht. Sie gilt als referenziert, wo sie gerade
steht. Bestätigen darf man das nur, wenn sie genau an ihrer Marke steht. Zum Verstellen den Not-Aus drücken, die Achse
von Hand an die Marke drehen, entriegeln und wieder einschalten. Nur auszuschalten genügt oft nicht: Hat der Antrieb
keinen eigenen Ausgang für die Freigabe, hält der Motor weiter fest.

Steht dort **„Taster ausgelöst“**, berührt der [Taster](antasten.md) in der Spindel etwas, oder ein Werkzeug drückt auf den
Messtaster. Eine Achse, die dagegen fährt, hielte dann nichts mehr an. Am besten in der Rückfrage zuerst nur **„Z“** wählen:
Das fährt nach oben, und danach ist er frei. Berührt er in Wirklichkeit nichts, ist meist sein Kabel ab. Erst wenn man
nachgesehen hat, den Haken setzen.

![Der Taster berührt noch etwas: Zuerst nur Z referenzieren](bilder/referenz-mit-taster.png)

### Eine Achse steht auf ihrem Endschalter

Dann geht die Maschine aus, und einschalten lässt sie sich nicht mehr. Im Zustandsfeld steht, welche Achse es ist, und
in der Ansicht **„Einrichten“** erscheint die Taste **„Vom Endschalter wegfahren“**. Sie öffnet einen Dialog mit der
Richtung, die vom Schalter weg führt. Diese Taste eine Sekunde halten: Die Maschine schaltet sich ein,
und die Achse fährt langsam 5 mm. Danach ist eine Referenzfahrt nötig.

**Hängen mehrere Endschalter an einem Eingang,** weiß die Steuerung nicht, welche Achse an welchem Ende steht. Dann
stehen alle da, die es sein können. Zuerst an der Maschine nachsehen und nur diese Achse wegfahren. Jeder Druck fährt
1 mm, danach geht die Maschine wieder aus, bis der Schalter frei ist.

Steht die Achse gar nicht auf einem Schalter, ist wahrscheinlich ein Draht ab. Dann nicht fahren, sondern Schalter und
Kabel prüfen.

**An einer neuen Maschine** hat vielleicht noch niemand nachgewiesen, dass die Achse richtig herum läuft. Dann fährt sie
auch hier nur 1 mm. Drückt sie dabei fester auf den Schalter, ihren Strom abschalten und sie von Hand wegdrehen.

## Von Hand fahren

Das heißt hier Joggen. Auf jeder Taste des Kreuzes steht, was ein Druck bewirkt:

- **Mit Schrittweite** (0,01, 0,1 oder 1 mm) fährt jeder Druck genau einen Schritt.
- **Mit „Dauernd“** fährt die Achse, solange man hält.

Unter **„Geschwindigkeit“** stellt man ein, wie schnell. Nach jedem Einschalten gilt wieder die kleinste.

Reißt die Verbindung ab, während jemand hält, bremst die Achse nach spätestens einer halben Sekunde von
selbst. Zum Weiterfahren neu drücken.

**Steckt ein Taster in der Spindel,** fährt jede Achse höchstens so schnell, dass er eine Berührung übersteht. Wie schnell,
steht unter den Tasten. Berührt er etwas, halten die Achsen an. In dieselbe Richtung geht es dann nicht weiter, in alle
anderen nur langsam, nach oben immer. Dasselbe gilt, solange nach einem Neustart niemand gesagt hat, ob er steckt. Mehr dazu
unter [Antasten](antasten.md#fahren-mit-dem-taster).

**Mit der Tastatur** geht es auch: **„Mit Tasten fahren“** einschalten, dann fahren die Pfeiltasten X und Y,
Bild auf und Bild ab fahren Z. Sobald man etwas anderes berührt, schaltet es sich wieder aus.

**Einzelne Zeile (MDI):** In der Ansicht **„Programm“** führt das Feld **„MDI-Zeile“** eine Zeile G-Code aus,
etwa `G0 X10`. Steht in diesem Wiki „in MDI“, ist dieses Feld gemeint. **Die Zeile fährt sofort,** ohne
Rückfrage und ohne Prüfung, `G0` mit vollem Eilgang. **Ein Tippfehler schaltet die Spindel aus:** LinuxCNC hält danach
alles an. Die Meldung sagt es, vor dem nächsten Schnitt `M3 S…` neu eingeben.

## Einrichtbetrieb

Ohne Referenzfahrt lässt sich keine Achse joggen, denn die Steuerung weiß nicht, wo ihr Weg endet. Für die allererste
Bewegung einer neuen Maschine gibt es deshalb den Einrichtbetrieb: Je Druck fährt **eine** Achse **einen** kleinen Schritt,
mit höchstens 2 mm/s.

1. In der Ansicht **„Einrichten“** rechts **„Einrichtbetrieb“** drücken und die Rückfrage lesen. Die Taste ist da, solange
   eine Achse keine Referenz hat.
2. **„Schrittweite“** wählen, 0,01, 0,1 oder 1 mm, und die Achse fahren. Wer doppelt drückt, bekommt trotzdem nur einen
   Schritt.
3. Noch einmal auf **„Einrichtbetrieb“** drücken, dann ist er aus.

![Der Einrichtbetrieb](bilder/einrichtbetrieb.png)

> [!CAUTION]
> **Darin gibt es keine Grenzen.** Anhalten können nur Endschalter, „Stopp“ und der Not-Aus.

Joggen, MDI, Programme und Spindel gehen so lange nicht. Er endet von selbst: nach fünf Minuten ohne Druck, mit jeder
Referenzfahrt, mit „Stopp“, mit dem Ausschalten und sobald jemand die Ansicht verlässt. Fahren und referenzieren kann so
lange nur das Gerät, das ihn eingeschaltet hat.

An einer Karte geht er erst, wenn Not-Aus, Schalter und Antriebe
[nachgewiesen](neue-maschine.md#was-ohne-nachweis-nicht-geht) sind.

## Ein Programm fahren

1. Ansicht **„Programm“**: **„Programm hochladen“**, das Programm antippen, **„In Maschine laden“**. Gibt es den Namen
   schon, [fragt der Bildschirm vorher](programme.md#hochladen-und-bearbeiten).
2. Ansicht **„Ausführen“**: die Bahn ansehen. Mit einem Finger dreht sie sich, mit zweien wird sie größer.
3. **„Start“** drücken. XorianCNC prüft das Programm und zeigt das Ergebnis. Nichts bewegt sich dabei.
4. Fahrbereich, Nullpunkt und Werkzeuge vergleichen. Was die Anzeigen bedeuten, steht unter
   [Programme](programme.md#der-startdialog).
5. **„Programm starten“** drücken.

**Ein neues Programm zuerst als [Probelauf](programme.md#probelauf) fahren.** Die Taste **„Probelauf“** liegt zwischen
**„Neu laden“** und **„Start“**. Z bleibt dabei ganz oben, und man sieht, ob X und Y an der richtigen Stelle arbeiten.

Steht das Werkzeug noch über einem anderen Teil oder tief, im Startdialog
[**„Sicher anfahren“**](programme.md#sicher-anfahren) wählen. Dann fährt die Maschine zuerst ganz nach oben und über das
Teil.

Beim Laden macht XorianCNC eine Kopie, und nur die wird gefahren. Das Original darf man währenddessen ändern
oder löschen.

| Taste | Wirkung |
|---|---|
| **„Pause“** | hält an, Spindel und Kühlung laufen weiter |
| **„Fortsetzen“** | geht weiter. Eine Sekunde halten, denn danach fahren die Achsen sofort |
| **„Einzelsatz“** | hält nach jeder Zeile an |
| **„Stopp“** | bricht ab. Vor einem neuen Start [Z nach oben fahren](programme.md#nach-dem-ende) |

Die Regler links ändern Vorschub, Eilgang und Drehzahl in Prozent. Sie folgen nur, wenn man ihren Griff zieht.
Antippen und Wischen verstellen nichts. Der für die Spindel endet bei 50 %, denn bei 0 bliebe sie im Schnitt stehen, und
der Vorschub liefe weiter. Schaltet ein Programm mit `M49` oder `M50 P0` einen Regler ab, wirkt er bis zum Ende des
Programms nicht. **„Pause“** und **„Stopp“** gehen immer, auch schon, während die Maschine erst zum Programm hinfährt.

> [!IMPORTANT]
> Die Prüfung kennt den Verfahrweg und die Werkzeugtabelle. **Schraubstock, Spannpratzen und Rohteil kennt sie nicht.**

## Werkzeug wechseln

Verlangt das Programm ein anderes Werkzeug, geht die Spindel aus, Z fährt ganz nach oben, und ein Dialog nennt
das Werkzeug. Die Kühlung läuft weiter, bis das Programm sie mit `M9` ausschaltet.

1. Warten, bis **„Die Spindel steht.“** da steht. Ohne Messwert sagt der Dialog das, dann selbst nachsehen.
2. Werkzeug einsetzen. Nummer und Durchmesser vergleichen.
3. Hände aus der Maschine, dann **„T… ist eingesetzt“** eine Sekunde mit einem Finger halten. **Danach laufen
   Spindel und Achsen sofort an.**

Abbrechen geht mit **„Stopp“** oben rechts. LinuxCNC rechnet dann weiter mit dem vorigen Werkzeug. Steckt
schon das neue, muss man es sagen: unter **„Werkzeuge“** auf **„Was steckt?“** drücken. Mehr
dazu unter [Welches Werkzeug steckt?](nullpunkte-und-werkzeuge.md#welches-werkzeug-steckt)

## Parken und ausschalten

Ohne Strom hält ein Motor nichts fest. Eine schwere Z-Achse ohne Bremse sinkt dann ab, und das Werkzeug trifft, was
darunter liegt. Steht im Profil eine [Parkstelle](maschinenprofil.md#wenn-z-ohne-strom-absinkt), gibt es dagegen die Taste
**„Parken und ausschalten“**. Man findet sie in der Ansicht **„Einrichten“**, sobald alle Achsen referenziert sind.

![Parken und ausschalten](bilder/parken.png)

Die Rückfrage nennt jeden Weg: Z ganz nach oben, X und Y zur Parkstelle, Z langsam hinunter. Erst dort geht die Maschine
aus. Auf dem ganzen Weg darf nichts stehen. Dann die Taste eine Sekunde halten.

- **Ein zu langes Werkzeug** träfe unten zuerst auf. Ist es länger, als dort Platz hat, steht seine Länge nicht in der
  Werkzeugtabelle, oder hat niemand gesagt, was steckt, fährt nichts los.
- **Steht ein Regler auf 0 %,** fährt auch nichts los. Sonst käme Z erst herunter, wenn ihn jemand wieder aufdreht.
- **„Stopp“** hält auch das Parken an. Die Maschine bleibt dann eingeschaltet, und Z hält.
- **„Maschine ausschalten“** schaltet weiter immer sofort ab, und der Not-Aus auch. Z bleibt dann, wo es ist, und sinkt
  vielleicht ab.

## Meldungen

Die Zeile oben zeigt die wichtigste ungelesene Meldung. Ein Druck darauf öffnet die Liste mit Zeit und
Herkunft. Häufige Meldungen von LinuxCNC sind übersetzt, der englische Wortlaut steht dabei.

Was geschah, steht unter **„Diagnose“** im **„Protokoll“**, nach Monaten geordnet. Zu sehen sind die neuesten
200 Einträge, **„Protokoll speichern“** speichert den ganzen Monat. Bei einem Fehler hilft dieses Protokoll am
meisten.

## Tasten

| Taste | Wirkung |
|---|---|
| Esc | **„Stopp“** |
| F1 bis F6 | **„Einrichten“**, **„Ausführen“**, **„Werkzeuge“**, **„Programm“**, **„Diagnose“**, **„Konfiguration“** |

Alles Weitere nennt [`tastenkuerzel.md`](../ui/tastenkuerzel.md).

## Zusehen

Andere Geräte im selben Netz können zusehen, wenn das eingerichtet ist: Istwerte, Programm, Bahn und
Meldungen. Bedienen können sie nichts, auch nicht anhalten. Ein „Stopp“ gibt es dort nicht. Eingerichtet wird
es am Maschinenrechner, siehe [Zusehen im Netz](../service/installation.md#zusehen-im-netz).
