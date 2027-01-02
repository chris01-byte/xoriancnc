# Eine Maschine einrichten

*[Zur Startseite des Wikis](README.md)*

Diese Seite führt von der verdrahteten Fräse bis zur ersten Referenzfahrt. Programmieren muss dafür niemand. Wer
XorianCNC noch nie benutzt hat, beginnt im [Simulator](inbetriebnahme.md#teil-1-im-simulator).

> [!CAUTION]
> **An einer echten Maschine lief noch nichts davon.** Geprüft ist es mit dem echten LinuxCNC und einer nachgebildeten
> Karte. Deshalb geht es in Stufen: zuerst die Seiten 1 bis 3 mit **stromlosen Motoren** (F2), danach erst mit Motoren,
> ohne Werkzeug und mit einer Hand am Not-Aus (F3). Was die Stufen bedeuten, steht unter
> [Der Weg zur echten Maschine](inbetriebnahme.md#der-weg-zur-echten-maschine).

- [Vorher bereitlegen](#vorher-bereitlegen)
- [Teil 1: Die Angaben](#teil-1-die-angaben)
- [Teil 2: Die Inbetriebnahme](#teil-2-die-inbetriebnahme)
- [Wenn etwas nicht stimmt](#wenn-etwas-nicht-stimmt)
- [Was ohne Nachweis nicht geht](#was-ohne-nachweis-nicht-geht)
- [Später etwas ändern](#später-etwas-ändern)
- [Danach](#danach)
- [Im Simulator üben](#im-simulator-üben)

## Vorher bereitlegen

- **Der Not-Aus ist Hardware.** Er nimmt den Antrieben und der Spindel den Strom, ohne dass eine Software mitredet. Die
  Karte und ihre Klemmen hängen nicht daran, siehe [Anschluss](maschinenprofil.md#welche-karten-gehen).
- **Der Schaltplan** mit der Nummer jeder Klemme, dazu die Datenblätter der Antriebe und des Umrichters.
- **Eine Messuhr** mit mindestens 5 mm Weg, besser 10 mm.
- **Ein Schraubendreher** für die Klemmen: Jeder Draht wird einmal abgezogen.

Alles auf einmal muss man nicht schaffen: Aufhören geht jederzeit, was nachgewiesen ist, bleibt.

## Teil 1: Die Angaben

Das geht am Schreibtisch. Hier entsteht das [Maschinenprofil](maschinenprofil.md), und nichts davon ändert die Maschine,
bevor jemand es aktiviert.

1. Die Ansicht **„Konfiguration“** öffnen und die Rückfrage bestätigen.
2. **„Neues Profil anlegen“** drücken.
3. Die acht Seiten ausfüllen: **„Maschine“**, **„Achsen“**, **„Antriebe“**, **„Schalter“**, **„Referenz“**,
   **„Spindel“**, **„Taster“**, **„Extras“**. Wer ein Feld antippt, liest darunter, was es bedeutet und wo der Wert steht.
   Was noch fehlt, ist gelb umrandet.
4. Auf der Seite **„Maschine“** fragt **„Karte suchen“** die Karte nach ihrem Namen.
5. Zu den Schritten je Millimeter hilft die Taste mit den drei Punkten daneben: Sie rechnet sie aus Motor und
   Spindelsteigung aus.
6. **„Entwurf speichern“** geht auch, wenn noch etwas fehlt. **„Zurücknehmen“** macht die letzte Änderung rückgängig.
7. **„Prüfen und aktivieren“** nennt Fehler und Warnungen. Jede Warnung lesen und einzeln abhaken, dann
   **„Profil „…“ aktivieren“** drücken. Die Maschine muss dafür aus sein. Die Steuerung startet neu.

![Die Angaben zu den Antrieben](bilder/angaben.png)

**Was man nicht weiß, nicht raten.** Ob eine Achse andersherum laufen muss und ob Z ohne Strom absinkt, zeigt erst die
Inbetriebnahme. Die Drehrichtung lässt man deshalb auf **„nein“** und Z auf **„unbekannt“**.

## Teil 2: Die Inbetriebnahme

Jetzt zeigt sich an der Maschine, ob die Angaben stimmen. Rechts **„Inbetriebnahme“** drücken, unter
**„Wer prüft?“** Name oder Kürzel eintragen und **„Seite beginnen“**. Dann steht groß da, was zu tun ist.

**Häkchen gibt es nicht.** Die Steuerung sieht selbst zu, und weiter geht es erst, wenn sie das Signal wirklich gesehen
hat. Zu jedem Punkt merkt sie sich Datum, Name und Messwert.

| Seite | Maschine | Was man tut |
|---|---|---|
| 1 **„Karte“** | aus | Das Netzwerkkabel der Karte abziehen. Die Steuerung fällt aus, genau das soll sie. Kabel anstecken und **„Steuerung neu starten“** |
| 2 **„Not-Aus“** | aus | Drücken, entriegeln, einen Draht seiner Rückmeldung abziehen, wieder anklemmen |
| 3 **„Schalter“** | aus | Jeden Endschalter und Referenzschalter betätigen, jede Störungsmeldung auslösen, danach jeden Draht einmal abziehen |
| 4 **„Antriebe“** | zuletzt ein | Die Zeiten mit dem Datenblatt vergleichen. Dann messen, ob Z ohne Strom absinkt |
| 5 **„Drehrichtung“** | ein | Jede Achse fährt einen kleinen Schritt, und man sagt, wohin |
| 6 **„Maßstab“** | ein | Mit der Messuhr nachmessen, ob 10 mm wirklich 10 mm sind |
| 7 **„Referenzfahrt“** | ein | Jede Achse sucht ihren Schalter. Vorher zeigt sich, dass sie an einem Endschalter stehen bleibt |
| 8 **„Spindel“** | ein | Ohne Werkzeug kurz laufen lassen und sagen, wie herum sie dreht |
| 9 **„Taster“** | aus | Taster und Messtaster antippen, dann ihren Draht abziehen |

Was an der eigenen Maschine nicht vorkommt, fehlt auch hier. **Nach Seite 3 bekommen die Motoren zum ersten Mal Strom.**

**Auf jeder Seite**

- **„Prüfen beenden“** hört auf. Später geht es mit **„Weiter prüfen“** an derselben Stelle weiter.
- **„Noch einmal“** wiederholt einen einzelnen Punkt.
- **„Übergehen …“** gibt es nur dort, wo manche Maschine nicht mitspielt: bei einer Störungsmeldung, die sich nicht
  auslösen lässt, oder bei einem gelöteten Draht. Der Grund steht danach im Protokoll. Not-Aus, Schalter, Drehrichtung,
  Maßstab und Referenz lassen sich nicht übergehen.

**Zur Seite „Schalter“:** Verlangt ist immer genau einer. Drückt man einen anderen, sagt die Seite, welcher Eingang sich
gemeldet hat. Hängen mehrere Schalter an einem Eingang, kann die Steuerung sie nicht unterscheiden. Dann steht das dabei.

**Zur Seite „Antriebe“:** Z von Hand in die Mitte stellen, die Höhe anzeichnen oder eine Messuhr anstellen, einschalten,
den **Not-Aus** drücken und mindestens zehn Sekunden warten. Nur auszuschalten genügt nicht: Manche Antriebe halten den
Motor dann weiter fest. Was zu tun ist, wenn Z absinkt, steht unter
[Wenn Z ohne Strom absinkt](maschinenprofil.md#wenn-z-ohne-strom-absinkt).

**Zur Seite „Drehrichtung“:** Vorher alle Achsen von Hand etwa in die Mitte stellen. Gefahren wird im
[Einrichtbetrieb](bedienung.md#einrichtbetrieb), je Druck genau ein Schritt. Beim Fahren auf die Achse sehen und nicht auf
den Bildschirm. Der Pfeil zeigt, wohin **das Werkzeug über dem Teil** wandern soll. Fährt bei dieser Maschine der Tisch,
bewegt er sich genau andersherum.

![Wohin ist die Achse gefahren?](bilder/drehrichtung.png)

**Zur Seite „Maßstab“:** Zuerst zwei Schritte in die Richtung fahren, in der gemessen wird. Damit ist das Spiel heraus.
Dann die Messuhr auf null stellen, die Seite beginnen und nur noch in diese Richtung fahren. Weicht das Maß um mehr als
0,5 % ab, rechnet die Steuerung den richtigen Wert aus.

**Zur Seite „Referenzfahrt“:** Während die Achse sucht, von Hand einen ihrer Endschalter betätigen und festhalten, bis die
Maschine aus ist. Erst danach sucht sie ihren Referenzschalter wirklich.

## Wenn etwas nicht stimmt

Ein vertauschter Draht ist nichts Schlimmes, solange man ihn jetzt findet. Umklemmen muss man ihn nicht, es genügt, das
Profil zu berichtigen:

![Ein anderer Eingang hat sich gemeldet](bilder/falscher-schalter.png)

| Was sich zeigt | Was man tut |
|---|---|
| Ein anderer Eingang meldet sich | War es der verlangte Schalter: **„Das war …: Eingang … ins Profil“**. War es der falsche: den richtigen betätigen |
| Der Schalter meldet sich schon, bevor ihn jemand berührt | Steht die Achse darauf, sie von Hand wegstellen. Drückt ihn niemand, ist er falsch herum eingetragen oder sein Draht ab |
| Die Achse fährt gegen den Pfeil | **„Andersherum“** |
| Die Achse fährt gar nicht | **„Gar nicht“**. Hat der Antrieb Strom, ist er freigegeben, stimmt der Schrittkanal? |
| Das Maß stimmt nicht | Nichts weiter, die Steuerung hat es schon ausgerechnet |

Alles davon sammelt die Seite unter **„Im Profil zu berichtigen“**. **„Entwurf mit diesen Werten“** macht daraus ein neues
Profil. Es geht denselben Weg wie jedes andere: prüfen, Warnungen lesen, aktivieren. Danach ist nur das Berichtigte noch
einmal zu prüfen.

## Was ohne Nachweis nicht geht

An einer Karte lehnt die Steuerung ab, was noch gefährlich wäre. Das prüft sie selbst, der Bildschirm zeigt es nur.

| Was | Verlangt |
|---|---|
| **„Maschine einschalten“** | Seite 1 bis 3 |
| **„Einrichtbetrieb“** | dazu Seite 4 |
| **„Referenzfahrt“** | die Drehrichtung jeder Achse, die dabei sucht |
| Programm starten | nichts. Fehlt auf Seite 1 bis 8 noch etwas, fragt der Startdialog aber jedes Mal |

## Später etwas ändern

Die Nachweise gehören zur Maschine, also zu ihrem Namen, und nicht zu einem bestimmten Profil.

- **Anderer Verfahrweg, andere Beschleunigung:** Alles bleibt nachgewiesen.
- **Andere Geschwindigkeit:** Nur die Rechnung zum Antrieb auf Seite 4 ist noch einmal zu vergleichen.
- **Andere Klemme, anderer Kontakt, anderer Antrieb:** Was daran hing, steht auf **„neu nötig“**.
- **Umgeklemmt, ohne das Profil zu ändern:** Davon merkt die Steuerung nichts. Den Punkt dann selbst mit **„Noch einmal“**
  wiederholen.
- **Die Maschine umbenannt:** Beim Aktivieren **„Ja, sie heißt nur anders“** antworten. Dann behält sie Nachweise,
  Nullpunkte und Werkzeuge.

## Danach

Die Inbetriebnahme beweist, dass das Profil zur Maschine passt. Ob die Maschine auch im Fehlerfall tut, was sie soll,
prüft man danach einmal nach der [Checkliste](../service/hardware-inbetriebnahme.md): Not-Aus und Ausfälle in langsamer
Fahrt, der Bremsweg, der erste [Probelauf](programme.md#probelauf) und, wenn es einen gibt, der [Taster](antasten.md).

## Im Simulator üben

Mit dem Profil des Simulators gibt es dort die Seiten 5 bis 8. Es hängt nichts daran, und was nur eine echte Karte kennt,
fehlt.
