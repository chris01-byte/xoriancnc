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
- **Ein Spannungsmesser.** Ob der Not-Aus den Antrieben wirklich den Strom nimmt, zeigt nur er.
- **Ein Lineal und eine Messuhr** mit mindestens 5 mm Weg, besser 10 mm.
- **Ein Schraubendreher** für die Klemmen: Jeder Draht wird einmal abgezogen.
- **Eine zweite Person,** sobald sich etwas bewegt: Eine bedient, die andere hat die Hand am Not-Aus.

Alles auf einmal muss man nicht schaffen: Aufhören geht jederzeit, was nachgewiesen ist, bleibt.

## Teil 1: Die Angaben

Das geht am Schreibtisch. Hier entsteht das [Maschinenprofil](maschinenprofil.md), und nichts davon ändert die Maschine,
bevor jemand es aktiviert.

1. Die Ansicht **„Konfiguration“** öffnen und die Rückfrage bestätigen.
2. **„Neues Profil anlegen“** drücken. Gibt es schon eines für diese Maschine, stattdessen **„Entwurf aus Profil
   erstellen“**. Vorher sind **„Angaben“** und **„Expertenmodus“** gesperrt.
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

**Was man nicht weiß, nicht raten.** Ob eine Achse andersherum laufen muss, zeigt erst die Inbetriebnahme: Bei
**„Andersherum“** deshalb überall **„nein“** wählen. Ob Z ohne Strom absinkt, bleibt auf **„unbekannt“**.

**Zahlen ohne Punkt für die Tausender.** „24.000“ kann auch 24 heißen. Das nimmt der Bildschirm nicht an und fragt nach.

## Teil 2: Die Inbetriebnahme

Jetzt zeigt sich an der Maschine, ob die Angaben stimmen. Rechts **„Inbetriebnahme“** drücken, unter
**„Wer prüft?“** Name oder Kürzel eintragen und **„Seite beginnen“**. Ist auf einer Seite schon etwas nachgewiesen, heißt
die Taste **„Weiter prüfen“**. Dann steht groß da, was zu tun ist.

**Häkchen gibt es nicht.** Die Steuerung sieht selbst zu, und weiter geht es erst, wenn sie das Signal wirklich gesehen
hat. Zu jedem Punkt merkt sie sich Datum, Name und Messwert.

| Seite | Maschine | Was man tut |
|---|---|---|
| 1 **„Karte“** | aus | Das Netzwerkkabel der Karte abziehen. Die Steuerung fällt aus, genau das soll sie. Kabel anstecken, **„Steuerung neu starten“**, **„Prüfen beenden“** |
| 2 **„Not-Aus“** | aus | Drücken, entriegeln, einen Draht seiner Rückmeldung abziehen, wieder anklemmen |
| 3 **„Schalter“** | aus | Jeden Endschalter und Referenzschalter betätigen, jede Störungsmeldung auslösen, danach jeden Draht einmal abziehen |
| 4 **„Antriebe“** | zuletzt ein | Die Zeiten mit dem Datenblatt vergleichen. Dann messen, ob Z ohne Strom absinkt |
| 5 **„Drehrichtung“** | ein | Jede Achse fährt einen kleinen Schritt, und man sagt, wohin |
| 6 **„Maßstab“** | ein | Mit der Messuhr nachmessen, ob 10 mm wirklich 10 mm sind |
| 7 **„Referenzfahrt“** | ein | Jede Achse fährt langsam auf jeden ihrer Schalter. Danach sucht sie ihre Referenz |
| 8 **„Spindel“** | ein | Ohne Werkzeug kurz laufen lassen und sagen, wie herum sie dreht |
| 9 **„Taster“** | aus | Taster und Messtaster antippen, dann ihren Draht abziehen |

Was an der eigenen Maschine nicht vorkommt, fehlt auch hier.

**Auf jeder Seite**

- **„Prüfen beenden“** hört auf. Später geht es mit **„Weiter prüfen“** an derselben Stelle weiter.
- **Auf den Seiten 1 bis 3 und 9 fasst jemand in die Maschine.** So lange schaltet niemand ein, auch kein anderes Gerät,
  und niemand aktiviert ein anderes Profil. **Erst „Prüfen beenden“ gibt sie wieder frei,** auch nach dem letzten Punkt:
  Damit sagt man, dass keine Hand mehr darin ist. So lange steht oben links auf jedem Bildschirm
  **„Jemand fasst in die Maschine“**. Antworten und beenden kann nur das Gerät, das begonnen hat. Ist es nicht mehr
  verbunden, etwa weil ein Tablet schläft, bleibt die Maschine gesperrt. Dann nachsehen, ob noch jemand hineinfasst, und an
  irgendeinem Gerät beenden.
- **„Noch einmal“** wiederholt einen einzelnen Punkt. **Das alte Ergebnis gilt dann sofort nicht mehr,** auch wenn man die
  neue Prüfung abbricht.
- **„Übergehen …“** gibt es nur dort, wo manche Maschine nicht mitspielt: beim Netzwerkkabel, bei einer Störungsmeldung,
  einem gelöteten Draht, Z ohne Strom, der Fahrt auf einen Schalter und der Spindel. Name und Grund stehen danach im
  Protokoll. Not-Aus, Schalter, Antriebe, Drehrichtung, Maßstab und Referenz lassen sich nicht übergehen.

![Am Ende der Seite kommen die Hände aus der Maschine](bilder/haende-heraus.png)

**Eine Achse von Hand schieben geht nur mit gedrücktem Not-Aus.** Sonst hält der Motor sie fest, bei manchen Antrieben auch
dann, wenn die Maschine ausgeschaltet ist. Hält sie ohne Strom eine Bremse, diese so lösen, wie es in der Anleitung der
Maschine steht, und die Achse dabei abstützen.

### Seite 1 bis 3, noch ohne Motoren

**Vorher:** Die Motoren bleiben ohne Strom, die Antriebe brauchen ihn aber. Sonst melden sie eine Störung, und die Seite
**„Schalter“** kommt nicht weiter. Hat ein Antrieb keine eigene Steuerspannung, ihn ausschalten, sein Motorkabel abziehen
und ihn wieder einschalten. Nie unter Strom abziehen, das kann den Antrieb zerstören.

**Not-Aus:** Den Draht dort abziehen, wo er herkommt: am Hilfskontakt des Not-Aus oder am Sicherheitsrelais, nicht an der
Karte. Beim Drücken fallen auch die Meldungen der Antriebe ab. Welcher Eingang wirklich zum Not-Aus gehört, zeigt deshalb
nur sein eigener Draht.

**Schalter:** Vorher jede Achse so stellen, dass sie auf keinem ihrer Schalter steht, und **den Not-Aus danach wieder
entriegeln.** Solange er gedrückt ist, zählt hier nichts, und nach dem Entriegeln wartet die Seite ein paar Sekunden, bis
die Antriebe wieder laufen. Verlangt ist immer genau ein Schalter, und der Bildschirm sagt in Worten, an welchem Ende er
sitzt. „Ganz links“ meint das Werkzeug über dem Tisch. Wer den vom anderen Ende drückt, hat beide vertauscht, und das fällt
erst auf Seite 7 auf. Jeden von Hand betätigen und nicht mit der Achse, und keinen anfassen, bevor er verlangt ist. Melden
sich zwei zugleich, zählt keiner. Hängen mehrere an einem Eingang, kann die Steuerung sie nicht unterscheiden. Dann steht
das dabei.

### Seite 4: Zum ersten Mal Strom

**Vorher mit dem Spannungsmesser prüfen, dass der Not-Aus jedem Antrieb und dem Umrichter wirklich den Strom nimmt.** Seite
2 zeigt nur, dass die Steuerung ihn sieht. Erst danach die Motoren anschließen, bei ausgeschalteten Antrieben.

**Z ohne Strom:** Z von Hand in die Mitte stellen und die Höhe anzeichnen. Keine Messuhr darunter stellen: Sinkt Z ganz ab,
zerdrückt sie die Uhr. Einschalten, den **Not-Aus** drücken und 30 Sekunden warten. Nur auszuschalten genügt nicht: Manche
Antriebe halten den Motor dann weiter fest. Alles zählt, was zu sehen ist, denn ein Zehntel in einer halben Minute ist ein
Zentimeter in der Stunde. Was zu tun ist, wenn Z absinkt, steht unter
[Wenn Z ohne Strom absinkt](maschinenprofil.md#wenn-z-ohne-strom-absinkt).

### Seite 5: Drehrichtung

**Vorher** alle Achsen von Hand etwa in die Mitte stellen, die Spindel leer, der Tisch frei. Gefahren wird im
[Einrichtbetrieb](bedienung.md#einrichtbetrieb), je Druck genau ein Schritt. Beim Fahren auf die Achse sehen und nicht auf
den Bildschirm. Gefragt ist immer nach dem letzten Schritt. Der Pfeil zeigt, wohin **das Werkzeug über dem Teil** gewandert
sein soll. Fährt bei dieser Maschine der Tisch, bewegt er sich genau andersherum.

![Wohin ist die Achse gefahren?](bilder/drehrichtung.png)

### Seite 6: Maßstab

1. 1 mm fahren und mit dem Lineal ansehen. Fährt die Achse zehnmal so weit, zerdrückt sie sonst die Messuhr.
2. Noch mindestens 2 mm in die Richtung fahren, in der gemessen wird. Damit ist das Spiel heraus.
3. Die Messuhr auf null stellen und die Seite beginnen.
4. Immer dieselbe Taste drücken, bis 5 oder besser 10 mm gefahren sind, und nach jedem Druck auf die Uhr sehen.

Weicht das Maß um 0,5 % oder mehr ab, rechnet die Steuerung den richtigen Wert aus.

### Seite 7: Referenzfahrt

**Vorher nachsehen,** ob jeder Schalter gedrückt bleibt, bis die Achse an ihrem Ende steht, und ob hinter jedem Endschalter
noch Platz zum Bremsen ist. Wie man das prüft, steht in der
[Checkliste](../service/hardware-inbetriebnahme.md#endschalter-und-referenzschalter).

**Zuerst fährt jede Achse langsam auf jeden ihrer Schalter,** Z vor den anderen, damit das Werkzeug oben ist:

1. Bei gedrücktem Not-Aus von Hand bis etwa 5 mm vor den Schalter stellen, von der Mitte her, entriegeln, einschalten.
2. Mit 1 mm je Druck auf ihn fahren. An einem Endschalter muss die Maschine **von selbst ausgehen.** Tut sie es nicht,
   sofort Not-Aus. Nachgewiesen ist er damit nicht. An einem Referenzschalter bleibt sie an.
3. Mit **„Vom Endschalter wegfahren“** geht es wieder herunter. Hat sich schon gezeigt, dass die Enden vertauscht sind oder
   die Achse verkehrt herum läuft, lehnt die Steuerung das ab: Es führte tiefer hinein. Dann bei gedrücktem Not-Aus von
   Hand wegdrehen.

Erst so steht fest, an welchem Ende jeder Schalter sitzt. Meldet sich der vom anderen Ende, fragt der Bildschirm noch
einmal nach der Fahrt und schlägt dann vor, was im Profil zu tauschen ist. An einer fahrenden Achse hat dabei niemand die
Hand.

![Mit 1 mm je Druck auf den Endschalter](bilder/auf-den-endschalter.png)

**Danach sucht jede Achse ihre Referenz.** Vorher nachsehen, dass der Weg frei ist.

### Seite 8: Spindel

**Vorher** den Umrichter ohne Motor prüfen, wie es in der
[Checkliste](../service/hardware-inbetriebnahme.md#spindel) steht. Wer an seine Klemmen geht, trennt ihn zuerst **vom Netz**
und wartet die Entladezeit aus seinem Handbuch ab. Bis dahin sind sie lebensgefährlich, auch wenn alles steht.

Dann alle Achsen referenzieren und unter **„Werkzeuge“** mit **„Was steckt?“** sagen, dass die Spindel leer ist. Mit der
kleinsten Drehzahl beginnen und Abstand halten. Hängt sie nur an einem Relais, läuft sie sofort mit voller Drehzahl.

## Wenn etwas nicht stimmt

Ein vertauschter Draht ist nichts Schlimmes, solange man ihn jetzt findet. Umklemmen muss man ihn nicht, es genügt, das
Profil zu berichtigen:

![Ein anderer Eingang hat sich gemeldet](bilder/falscher-schalter.png)

| Was sich zeigt | Was man tut |
|---|---|
| Ein anderer Eingang meldet sich | War es der verlangte Schalter: **„Das war …: Eingang … ins Profil“**. War es der falsche: den richtigen betätigen |
| Der Schalter meldet sich schon, bevor ihn jemand berührt | Steht die Achse darauf, sie von Hand wegstellen. Sonst ist er falsch herum eingetragen, sein Draht ist ab, oder er hängt an einer anderen Klemme. Ihn trotzdem betätigen, dann zeigt es sich |
| Er meldet sich in Ruhe und hört damit auf, solange man ihn betätigt | Er ist falsch herum eingetragen. Auf der Taste steht **„Jemand betätigt ihn gerade: umgekehrt ins Profil“** oder **„Niemand betätigt ihn gerade: umgekehrt ins Profil“**, je nachdem, was er meldet. Nur drücken, wenn das stimmt, sonst **„Noch einmal beginnen“** |
| Die Achse fährt gegen den Pfeil | **„Andersherum“** |
| Die Achse fährt gar nicht | **„Gar nicht“**. Hat der Antrieb Strom, ist er freigegeben, stimmt der Schrittkanal? |
| Das Maß stimmt nicht | Nichts weiter, die Steuerung hat es schon ausgerechnet |
| Auf Seite 7 meldet sich der Schalter vom anderen Ende | Die Frage beantworten, ob die Achse wirklich so gefahren ist |
| Die Spindel dreht falsch herum | Am einfachsten im Umrichter umkehren. Wer Motorkabel tauscht: zuerst vom Netz trennen und die Entladezeit abwarten |

Alles davon sammelt die Seite unter **„Im Profil zu berichtigen“**, und die Prüfung geht mit dem nächsten Punkt weiter. Was
ohne die Berichtigung nicht mehr gelingt, wartet so lange. **„Entwurf mit diesen Werten“** macht aus allem zusammen ein
neues Profil. Es geht denselben Weg wie jedes andere: prüfen, Warnungen lesen, aktivieren. Danach ist nur noch einmal zu
prüfen, was an den geänderten Werten hängt. Bei den Schritten je Millimeter gehört dazu auch der Vergleich auf Seite 4.

![Was im Profil zu berichtigen ist](bilder/berichtigen.png)

Gehörte die gefundene Klemme laut Profil schon etwas anderem, steht auch das in der Liste, mit „vermutlich vertauscht“. Ob es
stimmt, zeigt sich, wenn es selbst an der Reihe ist. Wer sich bei einer Antwort vertan hat, drückt neben der Berichtigung
**„Verwerfen“** und prüft den Punkt noch einmal.

## Was ohne Nachweis nicht geht

An einer Karte lehnt die Steuerung ab, was noch gefährlich wäre. Das prüft sie selbst, der Bildschirm zeigt es nur.

| Was | Verlangt |
|---|---|
| **„Maschine einschalten“** | Seite 1 bis 3 |
| **„Einrichtbetrieb“** | dazu Seite 4 |
| **„Referenzfahrt“** | dazu von jeder Achse, die dabei ist: Drehrichtung, Maßstab und jeder ihrer Schalter angefahren |
| Programm starten | nichts. Fehlt auf Seite 1 bis 8 noch etwas, fragt der Startdialog aber jedes Mal |

## Später etwas ändern

Die Nachweise gehören zur Maschine, also zu ihrem Namen, und nicht zu einem bestimmten Profil.

- **Anderer Verfahrweg, andere Beschleunigung:** Alles bleibt nachgewiesen.
- **Andere Geschwindigkeit:** Nur die Rechnung zum Antrieb auf Seite 4 ist noch einmal zu vergleichen.
- **Andere Klemme, anderer Kontakt, anderer Antrieb:** Was daran hing, steht auf **„neu nötig“**. Das gilt auch, wenn sich
  nur die Richtung oder die Schritte je Millimeter ändern.
- **Umgeklemmt, ohne das Profil zu ändern:** Davon merkt die Steuerung nichts. Den Punkt dann selbst mit **„Noch einmal“**
  wiederholen.
- **Die Maschine umbenannt:** Beim Aktivieren **„Ja, sie heißt nur anders“** antworten. Dann behält sie Nachweise,
  Nullpunkte und Werkzeuge.

## Danach

Die Inbetriebnahme beweist, dass das Profil zur Maschine passt. Ob die Maschine auch im Fehlerfall tut, was sie soll,
prüft man nach der [Checkliste](../service/hardware-inbetriebnahme.md). Was daraus **vor** eine Seite gehört, steht oben bei
ihr. Der Rest kommt jetzt: Not-Aus und Ausfälle in langsamer Fahrt, der Bremsweg, der erste
[Probelauf](programme.md#probelauf) und, wenn es einen gibt, der [Taster](antasten.md).

## Im Simulator üben

Mit dem Profil des Simulators gibt es dort die Seiten 5 bis 8. Es hängt nichts daran, und was nur eine echte Karte kennt,
fehlt.
