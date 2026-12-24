# ADR-0025: Ein Zustand der Maschine, alle Kommandos im Maschinenprozess

- Status: angenommen
- Datum: 2026-12-23
- Beziehungen: ergänzt ADR-0023 und ADR-0024, löst ADR-0011 ab, ändert ADR-0010.
  Behebt B-03, B-07, B-11, B-12, B-14, B-20, B-25, B-27, B-28 und B-66. Probelauf und
  Antasten in ihrer alten Form entfallen, damit auch B-18 und B-22

## Kontext

Der Service leitete aus dem Interpreter ab, was die Maschine tut. Das war oft falsch:
Ein fahrendes Programm erschien als „pausiert", eine Referenzfahrt als „bereit", und
ein Not-Aus als „Programm abgeschlossen". Kommandos wurden angenommen, die LinuxCNC
danach verwarf. Der Totmann lief im selben Prozess wie Netzwerk und Vorschau und kam
unter Last zu spät. Wartete der Service auf LinuxCNC, stand er ganz.

## Entscheidung

**Der Maschinenprozess (ADR-0023) ist der Einzige, der mit LinuxCNC spricht.** Er prüft
jedes Kommando gegen einen einzigen, belegten Zustand, führt es aus und verfolgt es bis
zum Ende. Der Service reicht Kommandos weiter und gibt den Zustand aus.

### Die Tätigkeit

`activity` beantwortet die Frage „Was tut die Maschine?" mit genau einem Wert. Die
Tabelle steht in [`zustandsmaschine.md`](../service/zustandsmaschine.md), berechnet wird
er in `core/machine/activity.py` ohne jeden Zugriff auf LinuxCNC. Geprüft wird das an
aufgezeichneten echten Statusfolgen.

Am echten LinuxCNC zeigte sich, worauf es ankommt:

- Beim Joggen meldet LinuxCNC „fertig, in Position". Nur die Geschwindigkeit der Achsen
  belegt die Bewegung.
- „Pause" gilt erst, wenn alle Achsen stehen *und* nichts mehr aussteht. Wartet im
  Einzelsatz eine Bewegung auf die Spindeldrehzahl, steht die Maschine auch, fährt aber
  gleich von selbst los.
- Im Einzelsatz bleibt „Pause" nach dem Programmende stehen.
- Ein Bohrzyklus steht im Einzelsatz während seiner Verweilzeit, danach fährt Z von
  selbst hoch. Eine Pause beginnt deshalb erst, wenn der nächste Satz an der Reihe ist.
- „Bereit" braucht drei ruhige Takte und die Betriebsart Manuell. Zwischen zwei
  Bewegungen steht sonst kurz alles still.

### Angenommen heißt: belegt oder verfolgt

Kurze Vorgänge beantwortet der Maschinenprozess erst, wenn LinuxCNC die Wirkung zeigt:
Ein- und Ausschalten, Stopp, Nullpunkt, Programm laden, Werkzeugtabelle. Wer eine
Bewegung beginnt, bekommt die Antwort beim Beginn. Scheitert sie später, folgt eine
Meldung. Ein gescheiterter Vorgang hält die Maschine immer an.

### Stopp-Leiter

Es gibt eine einzige Stopp-Funktion. Wirkt eine Stufe nicht, folgt von allein die nächste:

| Stufe | Maßnahme | Die nächste folgt nach |
|---|---|---|
| 1 | Jog der Achse beenden | Bremszeit + 0,15 s |
| 2 | alles abbrechen | Bremszeit + 0,35 s |
| 3 | ausschalten | 0,4 s |
| 4 | Lebenszeichen einstellen, die Freigabekette schaltet ab | – |

Die Bremszeit folgt aus der gefahrenen Geschwindigkeit und der Beschleunigung der Achse,
bei 1500 mm/min sind es 0,08 s. Stopp ist erst fertig, wenn alle Achsen stehen und
LinuxCNC nichts mehr vorhat. Eine Verweilzeit im Programm genügt also nicht.

Damit nichts einen Stopp aufhält:

- Ein wartender Stopp überholt alles, was vor ihm kam, und verwirft es.
- Ein weiterer Stopp schließt sich dem laufenden an. Er beginnt die Leiter nicht von vorn.
- Ein Takt nimmt höchstens 40 ms lang Kommandos an. Sonst käme das Lebenszeichen zu spät.
- Im Service wartet kein Kommando auf die Antwort eines früheren, auch nicht auf derselben
  Verbindung.

Alles andere verfällt nach 0,5 s. Hing der Service, gilt ein Kommando als so alt wie der
Hänger: Ein Schritt fährt nie Sekunden nach dem Druck los.

### Totmann

Ein gehaltener Jog hat eine Frist von 0,5 s. Die Oberfläche erneuert sie alle 0,15 s mit
`jog.renew`. Läuft sie ab, hält der Maschinenprozess die Achse an, gleich ob Browser,
Netz oder Service hängt.

**Eine Erneuerung startet nie eine Bewegung.** Deshalb ist sie ein eigenes Kommando. Hat
der Totmann einmal ausgelöst, muss der Bediener neu drücken, auch wenn die Verbindung
wiederkommt.

### Programmanfang

Vorschau und Programm beginnen im selben Zustand: `G17 G21 G40 G64 G80 G90 G91.1 G94 G97
G98`. Der Maschinenprozess stellt ihn vor jedem Start her. Sonst führe ein liegen
gebliebenes `G91` oder `G20` die Achsen woandershin, als die Vorschau zeigt. Sätze mit einem
Schrägstrich am Anfang überspringen beide. Nullpunktsystem und Längenkorrektur (`G43`)
bleiben, wie der Bediener sie gewählt hat.

### Werkzeugwechsel

Die Bestätigung gehört zu genau einer Anforderung. Das stellt der Echtzeitteil sicher, nicht
der Takt: Zwischen zwei Wechseln verschwindet die Anforderung nur für 50 ms.

### Programmende

Ein Programm endet als `finished`, `aborted` (Bediener) oder `failed` (Störung), jeweils
mit der letzten Zeile. Eine Störung ist jede Fehlermeldung von LinuxCNC während des
Laufs, jeder Not-Aus und jedes Abschalten, das der Bediener nicht verlangt hat. Danach
schaltet der Maschinenprozess auf Manuell zurück und, falls das Programm es nicht getan
hat, Spindel und Kühlmittel aus.

### Ohne Strom keine Referenz

**Entscheidung des Betreibers (E8): Nach jedem Ausschalten ist eine Referenzfahrt
nötig**, für alle Achsen. Takt und Richtung haben keine Rückmeldung, eine stromlose Achse
lässt sich verschieben oder sinkt ab, ohne dass es jemand merkt.

Der Generator setzt dafür `VOLATILE_HOME`. Das genügt nicht: Schaltet der Echtzeitteil
selbst ab, durch die Freigabekette oder einen Schleppfehler, behält LinuxCNC die Referenz.
Deshalb verwirft sie auch der Maschinenprozess, bevor er einschaltet.

## Konsequenzen

- Der Service ruft kein Kommando von LinuxCNC mehr auf und kann daran nicht mehr hängen.
  `wait_complete()` gibt es nicht mehr.
- `core/probe.py` und der Probelauf im Adapter sind gelöscht. Die Kommandos bleiben im
  Vertrag und werden mit `not_available` abgelehnt, bis LP-11 und LP-12 sie neu bauen.
- Die Vorschau rechnet bis LP-4 weiter im Service und blockiert ihn. Die Achsen betrifft
  das nicht mehr. Ihr Interpreter braucht die Werkzeugdaten eines laufenden LinuxCNC, der
  Service bindet sie vorher ein und lehnt die Vorschau sonst ab.
- Während sich etwas bewegt, sind nur Stopp, Ausschalten, Overrides und bei Programmen
  Pause möglich. Ein zweiter Schritt während eines Schritts wird abgelehnt statt
  verschluckt.
- Der Werkzeugwechsel hängt schon jetzt an den HAL-Pins von LinuxCNC, weil es sonst keinen
  verlässlichen Beleg für ihn gibt. Dialog und Kommando folgen mit LP-6.
- Die Nachrichtenversion bleibt 1, Service und Oberfläche werden zusammen ausgeliefert.

## Verworfen

- **Prüfung im Service:** Er kennt nur einen bis zu 40 ms alten Stand. Zwei Kommandos kurz
  nacheinander kämen beide durch.
- **`jog.start` als Erneuerung:** Eine verspätete Erneuerung setzte die Achse nach dem
  Totmann wieder in Bewegung.
- **Fehlercode von LinuxCNC (`stat.state`) als Zeichen für eine Störung:** Er steht auch
  nach einem gewöhnlichen `M2` auf Fehler, und das nächste Kommando löscht ihn.
