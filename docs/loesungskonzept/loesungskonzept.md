# Lösungskonzept XorianCNC

| | |
|---|---|
| Grundlage | Prüfbericht vom 23.12.2026 mit 65 Befunden (`audit/2026-12-23/pruefbericht.md`), Commit `0ffe556` |
| Stand | Geschrieben am 23.12.2026 als Plan, seitdem fortgeschrieben. LP-0 bis LP-14 sind umgesetzt, siehe [Stand der Umsetzung](#71-reihenfolge) |
| Was gilt | Für fertige Pakete die [Entscheidungen](../wiki/referenz/entscheidungen.md) (ADR), der Vertrag und die Anleitungen, auch wo sie von diesem Text abweichen. Für offene Pakete dieser Text |
| Erprobt | 15 Prototypen am echten LinuxCNC 2.9.4 im Simulator, die Mesa-Karte als Attrappe. **Nichts wurde an Hardware geprüft.** |
| Prototypen | liegen in `docs/loesungskonzept/prototypen/`. Sie sind keine Vorlage zum Einbauen, sondern der Nachweis, dass der Entwurf trägt |

## Inhalt

1. [Kurzfassung](#1-kurzfassung)
2. [Entscheidungen des Betreibers](#2-entscheidungen-des-betreibers)
3. [Ursachen und Grundsätze](#3-ursachen-und-grundsätze)
4. [Zielbild](#4-zielbild)
5. [Lösungen im Einzelnen](#5-lösungen-im-einzelnen)
6. [Änderungen an Schnittstelle, Profil und Daten](#6-änderungen-an-schnittstelle-profil-und-daten)
7. [Umsetzungsplan](#7-umsetzungsplan)
8. [Tests und Freigabe](#8-tests-und-freigabe)
9. [Risiken und offene Punkte](#9-risiken-und-offene-punkte)
10. [Rückverfolgung aller Befunde](#10-rückverfolgung-aller-befunde)
11. [Anhang](#11-anhang)

---

## 1. Kurzfassung

Die 65 Befunde haben sieben gemeinsame Ursachen. Das Konzept beseitigt die
Ursachen, statt 65 Einzelstellen zu flicken. Vier Ideen tragen es:

1. **Ein eigener kleiner Prozess fährt die Maschine.** Er spricht als Einziger
   mit LinuxCNC und tut sonst nichts. Vorschau, Browser und Netzwerk können ihn
   nicht mehr aufhalten.
2. **Eine Freigabekette im Echtzeitteil.** Der Maschinenprozess sendet
   fortlaufend ein Lebenszeichen. Bleibt es aus, bremst der Echtzeitteil und
   schaltet Achsen und Spindel danach selbst ab, auch wenn LinuxCNC abgestürzt
   ist. Wie lange er bremst, folgt seit LP-9 aus dem Profil: 0,3 bis 1,2 s.
3. **Bewiesener Zustand.** „Bereit“ meldet die Software nur, wenn LinuxCNC es
   belegt. „Angenommen“ heißt, dass das Kommando wirklich wirkt.
4. **Gefährliches wird durch Bauart unmöglich.** Im Probelauf hält der
   Echtzeitteil die Z-Achse fest, das Programm kann sie gar nicht bewegen. Ein
   abgerissener Draht gilt immer als Störung. Das Kioskfenster kann keine fremde
   Webseite öffnen.

### Vor dem Umbau und mit dem neuen Entwurf

| Situation | Vorher (Prüfbericht) | Prototyp |
|---|---|---|
| Start | bricht nach 15 s ab | bereit nach 0,9 s, zehn von zehn |
| Neustart nach hartem Absturz | zeigt eine tote Instanz als „Maschine ein“ | frische Instanz im Not-Aus nach 1,1 s, vier von vier |
| LinuxCNC-Hauptprozess stirbt in der Fahrt | Achse fährt unbemerkt weiter | steht nach 0,3 s (5 mm bei 1500 mm/min), Ursache wird genannt |
| Service ist ausgelastet, während jemand joggt | 13 s und 328 mm Nachlauf | 0,46 s und 10 mm |
| Zweites Referenzkommando | andere Achse läuft weg | wird abgelehnt |
| Anzeige während der Bewegung | „pausiert“ oder „bereit“ | in 17 Situationen richtig, höchstens 33 ms verzögert |
| Zweites Programm nach dem ersten | gesperrt bis zum Neustart | läuft |
| Werkzeugwechsel | wird nie erkannt | wartet, prüft die Nummer, lässt sich abbrechen |
| Abbruch beim Antasten | wirkt nach 7 s | wirkt nach 0,03 s |
| Antasten und Werkzeuglänge | falsche Richtung, falsches Vorzeichen | zehn Messungen auf 0,001 mm genau |
| Probelauf | fährt auf volle Tiefe | Z bewegt sich in neun Fällen um 0,000 mm |
| Vorschau eines Endlosprogramms | blockiert den Service bis zu 9,8 s | höchstens 3 ms |
| Fortschritt und Restzeit in Schleifen | springt vor und zurück | höchstens 18 % daneben |
| Mesa-Konfiguration | lädt nicht | lädt für 7i95 und 7i76E gegen eine Attrappe mit den echten Pins |

### Was sich an der Maschine ändert

- Oben auf dem Schirm steht immer groß, was die Maschine tut, und rechts daneben
  der Stopp-Knopf, in jeder Ansicht ([Bild](bilder/bildschirm-entwurf.jpg)).
- Vor jedem Start zeigt die Software, welcher Nullpunkt und welche Werkzeuge
  gelten und ob die Bahn in den Verfahrweg passt.
- Nach jedem Ausschalten muss neu referenziert werden, weil die Steuerung die
  Lage stromloser Achsen nicht kennt.
- Beim Probelauf fahren nur X und Y. Z bleibt oben, die Spindel bleibt aus.
- Vom Tablet im LAN lässt sich nur noch zusehen, nicht mehr fahren.

### Reihenfolge

Fünfzehn Arbeitspakete in vier Etappen. Nach jeder Etappe wird eine
Freigabestufe aus dem Prüfkonzept neu bewertet:

| Etappe | Ergebnis | Pakete |
|---|---|---|
| 1 Fundament | F1: am Simulator sicher bedienbar | LP-1 bis LP-6 |
| 2 Maschine anschließen | F2: Elektrik ohne Motorleistung | LP-7 bis LP-9 |
| 3 Achsen fahren | F3: Achsen ohne Werkzeug | LP-10 bis LP-13 |
| 4 Betrieb | F4: Zerspanen, wenn der Betreiber F1 bis F3 abgenommen hat | LP-14, LP-15 |

Vorab und unabhängig davon: LP-0 sperrt Probelauf, Antasten und Längenmessung
sofort.

Drei Zusatzpakete gehören zu keiner Etappe und halten keine auf: LP-16 lässt KI-Agenten vorbereiten, LP-17 fährt
Portalfräsen mit zwei Motoren an einer Achse, LP-18 liest Glasmaßstäbe an den Achsen.

---

## 2. Entscheidungen des Betreibers

Das Konzept rechnet mit der Spalte „Empfehlung“. Weicht eine Entscheidung davon
ab, ändert sich nur, was in der letzten Spalte steht.

| Nr. | Frage | Empfehlung | Warum | Wenn anders | Entschieden |
|---|---|---|---|---|---|
| E1 | Welche Mesa-Karte? | **7i76E** statt 7i95 | Die 7i95 hat keinen Analogausgang für die Spindeldrehzahl und nur sechs Ausgänge, der geplante pneumatische Werkzeugwechsler braucht mehr (Abschnitt 5 K) | 7i95 geht auch, die Spindel dann über Takt/Richtung | **Einstellung im Profil,** 29.12.2026 |
| E2 | Wie bekommt der S3a-Umrichter seine Solldrehzahl? | Analog 0 bis 10 V und Freigabeklemme | einfach, mit E1 ohne Zusatzplatine möglich; im Handbuch des S3a prüfen | LP-9 erzeugt stattdessen Takt/Richtung | **Einstellung im Profil,** 29.12.2026 |
| E3 | Alle Schalter und Störungsmeldungen als Öffner? | ja | nur dann fällt ein abgerissener Draht auf | Not-Aus-Rückmeldung ist nur als Öffner möglich, bei den anderen warnt die Software | **Einstellung im Profil,** 29.12.2026 |
| E4 | Eigener Referenzschalter je Achse, getrennt vom Endschalter? | ja | der Endschalter bleibt in der Referenzfahrt wirksam | gemeinsamer Schalter nur mit eigener Freigabe im Profil | **Einstellung im Profil,** 29.12.2026 |
| E5 | Störungsausgang der CL57Y-Antriebe anschließen? | ja, je Achse ein Eingang | eine Achse mit Fehler hält alle an | Schrittverlust bliebe unbemerkt | **Einstellung im Profil,** 29.12.2026 |
| E6 | Woher kommt „Drehzahl erreicht“? | Klemme am S3a | der Vorschub wartet auf die Spindel | feste Hochlaufzeit im Profil | **Einstellung im Profil,** 29.12.2026 |
| E7 | Z gegen Absinken sichern, bevor sie zum ersten Mal fährt? | ja, Gewichtsausgleich vor F3 | 20 kg ohne Bremse. Software kann das Absinken nur melden, nicht verhindern | Z vor jedem Ausschalten auf eine Stütze fahren | **Einstellung im Profil,** „Parken und ausschalten“ (ADR-0043), 01.01.2027 |
| E8 | Nach jedem Ausschalten neu referenzieren? | ja | Takt/Richtung hat keine Rückmeldung, stromlose Achsen lassen sich verschieben | nur für Achsen, die nachweislich stehen bleiben | **ja,** 23.12.2026 |
| E9 | Probelauf mit festgehaltener Z-Achse statt mit Anhebung? | ja | 10 mm Anhebung reichen für ein 20 mm tiefes Programm nicht (Abschnitt 5 J) | Funktion ganz streichen | **ja,** 01.01.2027 |
| E10 | Aus dem LAN nur beobachten? | ja | kein Fremder kann fahren | Bedienen nur mit eigenem Geheimnis und Bestätigung am Kiosk | **ja,** 26.12.2026 |
| E11 | Zielplattform Ubuntu 26.04? | ja | bringt LinuxCNC 2.9.4, einen Echtzeitkernel und einen Wayland-Kiosk aus dem normalen Archiv | LP-15 neu prüfen | **ja,** 02.01.2027 |
| E12 | GitHub Pro? | **nicht mehr nötig** | Das Repository ist seit dem 25.12.2026 öffentlich, damit ist der Schutz von `main` kostenlos. Einschalten muss ihn der Betreiber: *Settings → Rules → Rulesets* | Regel von Hand: nie zusammenführen, solange ein Test rot ist | erledigt, nur noch einzuschalten |
| E13 | Dürfen KI-Agenten vorbereiten, aber nie starten? | ja | nimmt Arbeit ab, ohne dass jemand anders als der Bediener die Maschine bewegt | Programme weiter von Hand hochladen | offen |
| E14 | Soll die Steuerung auf Knopfdruck selbst über das Teil fahren, bevor ein Programm beginnt? | ja, mit einem Knopf „Sicher anfahren“ im Startdialog | Z geht ganz nach oben, dann über den ersten Schnitt, und erst dort beginnt das Programm. Bei Programmen, die mit `G0 Z5` beginnen, entfällt damit rund die Hälfte der Fragen nach anderen Teilen | Der Bediener fährt weiter selbst dorthin oder ändert den Anfang des Programms | **ja,** 01.01.2027 |

E13 braucht es vor LP-16. E7 gehört zu LP-13, E9 und E14 zu LP-12.

**E1 bis E6 sind seit dem 29.12.2026 keine Entscheidungen für diese eine Maschine mehr.** Die Software soll frei
verfügbar sein und zu verschiedenen Maschinen passen. Karte, Kontaktart, Schalter, Störungsmeldungen und Ansteuerung
der Spindel sind deshalb Einstellungen im Profil (ADR-0029). Die Spalte „Empfehlung“ sagt weiter, was sich bewährt, und
wer davon abweicht, bekommt eine Warnung, die er bestätigen muss.

**Am 25.12.2026 außerdem entschieden:**

- Der Umfang bleibt wie geplant, auch wo er über „LinuxCNC mit neuer Oberfläche" hinausgeht.
- Der Bildschirm richtet sich nach SINUMERIK und HEIDENHAIN, in eigener moderner Form (ADR-0036).
- Das Repository ist öffentlich, die CI darf ohne Rücksicht auf Kosten rechnen.

---

## 3. Ursachen und Grundsätze

### 3.1 Sieben Ursachen

| Ursache | Befunde | Lösung in Abschnitt 5 |
|---|---|---|
| **Alles hängt an einem Prozess.** Eine Vorschau oder ein hängender Client hält auch Totmann und Stopp auf | B-03, B-09, B-10, B-11, B-33, B-38, B-55 | A, B, F |
| **Annahmen statt Beweise.** Der Service glaubt, was er gesendet hat, und deutet LinuxCNC-Zustände falsch | B-07, B-14, B-15, B-18, B-25, B-27, B-28, B-57, B-62, B-63 | D, E, G, H, J |
| **Schutz nur für den Gutfall.** Fehlt ein Signal oder scheitert ein Schritt, bleibt der Schutz aus | B-08, B-12, B-13, B-16, B-17, B-20, B-21, B-22, B-42, B-43, B-46, B-47 | C, D, F, G, J, K, L, O |
| **Nie am echten System gemessen.** Der Code passt zu seinen eigenen Tests, nicht zu LinuxCNC | B-01, B-02, B-04, B-05, B-06, B-23, B-24, B-26, B-32, B-45, B-48, B-49, B-54, B-58, B-59, B-60 | A, I, J, K, N, O, P |
| **Daten ohne festen Platz.** Nullpunkte, Profile und Meldungen gehen verloren oder überschreiben sich | B-29, B-30, B-31, B-36, B-39, B-40, B-41, B-50, B-56 | A, E, H, I, L |
| **Vertrauen ohne Prüfung.** Netzwerk, Dateien, Profile und Messwerte gelten ungeprüft | B-19, B-34, B-35, B-37, B-52, B-64 | F, K, M |
| **Bedienung vom Schreibtisch aus gedacht.** Schrift, Größe und Abläufe passen nicht zur Werkstatt | B-44, B-51, B-53, B-61, B-65 | L, N, P |

### 3.2 Sieben Grundsätze

Sie ergänzen Abschnitt 2 von `AGENTS.md` und gelten für jedes Arbeitspaket.

1. **Beweisen statt annehmen.** Ein Zustand gilt erst, wenn LinuxCNC ihn belegt.
   Eine Antwort „angenommen“ heißt, dass die Wirkung eingetreten ist oder
   nachverfolgt wird.
2. **Der Maschinenprozess wartet nie auf eine Bewegung.** Er sendet, liest den
   Status und entscheidet im nächsten Takt neu. `wait_complete()` ist verboten.
3. **Stopp braucht keine Erlaubnis.** Er ist in jedem Zustand möglich, wird
   überprüft und von allein stärker, wenn er nicht wirkt.
4. **Fehlt das Lebenszeichen, steht die Maschine.** Ein Ausfall darf nie so
   aussehen wie Normalbetrieb.
5. **Kein Signal heißt Störung.** Sicherheitsrelevante Eingänge sind Öffner.
6. **Bauart vor Sorgfalt.** Was gefährlich ist, wird so gebaut, dass es nicht
   geht, statt es zu verbieten.
7. **Kein „fertig“ ohne echtes LinuxCNC.** Stellvertreter prüfen Rechenwege,
   nie das Verhalten der Maschine.

---

## 4. Zielbild

### 4.1 Wer macht was

```text
 Kioskfenster · Tablet
        │  WebSocket und HTTP, Port 8400
        ▼
 ┌────────────────────────┐  startet je Anfrage  ┌──────────────────────┐
 │ Service (xoriand)      │─────────────────────▶│ Vorschauprozess      │
 │ Schnittstelle, Rollen, │                      │ höchstens 15 s,      │
 │ Dateien, Meldungen     │                      │ 600 MiB              │
 └───────────┬────────────┘                      └──────────────────────┘
             │  Unix-Socket, eine JSON-Zeile je Nachricht
             ▼
 ┌────────────────────────┐  Kommandos  ┌──────────────────┐
 │ Maschinenprozess       │────────────▶│ LinuxCNC         │
 │ Zustand, Prüfung,      │◀────────────│ (milltask, io)   │
 │ Totmann, Abläufe       │   Status    └────────┬─────────┘
 └───────────┬────────────┘                      ▼
             │  Lebenszeichen, HAL-Pins  ┌──────────────────┐
             └──────────────────────────▶│ Echtzeitteil     │──▶ Mesa-Karte
                                         │ Freigabekette    │
                                         └──────────────────┘
```

| Teil | Aufgabe | Was geschieht, wenn er ausfällt (gemessen, wo nichts anderes steht) |
|---|---|---|
| Kioskfenster, Tablet | anzeigen, Eingaben weiterreichen | Jog endet sofort oder nach 0,5 s, Programm läuft weiter |
| Service | Netzwerk, Dateien, Profile, Rollen | Maschinenprozess hält an, schaltet aus und beendet LinuxCNC geordnet: Stillstand nach 0,12 s |
| Vorschauprozess | Bahn berechnen | nichts, die nächste Vorschau startet einen neuen |
| Maschinenprozess | als Einziger mit LinuxCNC sprechen | Lebenszeichen fehlt, der Echtzeitteil schaltet ab: 0,3 s. Bei Absturz räumt LinuxCNC sich selbst weg |
| `milltask` | Hauptprozess von LinuxCNC | Maschinenprozess stellt das Lebenszeichen ein: 0,3 s, Oberfläche nennt die Ursache |
| Echtzeitteil | Bahn und Ausgänge | der Watchdog auf der Mesa-Karte trennt nach 5 ms alle Ausgänge (laut Handbuch, nicht geprüft) |

Die drei Schichten aus ADR-0001 bleiben. Neu ist, dass die Service-Schicht aus
drei Prozessen besteht.

### 4.2 Freigabekette im Echtzeitteil

```text
 Lebenszeichen alle 20 ms ─┬─ fehlt seit 0,15 s ─▶ geregelt bremsen (feed-inhibit)
                           │
                           └─ fehlt seit 0,3 s ──┐
 Karte: Watchdog oder Paketverluste ─────────────┼─ eines genügt ─▶ motion.enable aus
 Antriebe: Störung ──────────────────────────────┘                        │
                                                                          ▼
 Spindel läuft nur, wenn: Achsen freigegeben UND Spindelbefehl UND kein Probelauf
```

Die Kette besteht aus fertigen LinuxCNC-Bausteinen (`oneshot`, `watchdog`, `and2`,
`lut5`, `logic`) und läuft im Takt der Achsregelung. Der Generator erzeugt sie
immer, sie ist nicht abschaltbar.

Zwei Lehren aus den Prototypen:

- Stirbt `milltask`, bleibt der Spindelbefehl im HAL stehen. `motion.enable`
  allein hält also nur die Achsen an. Deshalb läuft jeder gefährliche Ausgang
  zusätzlich durch die Kette.
- Beim Abschalten endet die Schrittausgabe laut Handbuch ohne Bremsrampe. Eine
  schnelle Achse könnte dabei Schritte verlieren. Deshalb bremst die Vorstufe
  zuerst geregelt. Bei 1500 mm/min stand die Achse dann schon fast, wenn die
  Freigabe fiel (0,2 statt 25 mm/s).

Die Kette **ersetzt nicht** den Not-Aus. Der trennt die Motorleistung in Hardware
und wird von der Software nur angezeigt.

### 4.3 Stopp-Leiter

Wirkt eine Stufe nicht, folgt von allein die nächste. „Wirkt“ heißt: Die Achsen
stehen nachweislich.

| Stufe | Maßnahme | Beginnt bei | Nächste Stufe nach |
|---|---|---|---|
| 1 | Jog der Achse beenden | Loslassen, Totmann, Verbindungsende | 0,2 s |
| 2 | LinuxCNC bricht alles ab (`abort`) | Stopp-Knopf | 0,4 s |
| 3 | Maschine ausschalten | „Maschine aus“ | 0,4 s |
| 4 | Lebenszeichen einstellen, Echtzeitteil bremst und schaltet ab | Stufe 3 ohne Wirkung, jeder Ausfall | nach 0,3 s wirksam |
| – | Not-Aus an der Maschine | jederzeit durch den Menschen | |

Erprobt mit absichtlich wirkungslosen Befehlen, bei 1500 mm/min:

| Situation | Wirkungslos gemacht | Stillstand nach | Weg |
|---|---|---|---|
| Stopp-Knopf im Programm | nichts | 0,11 s | 1,5 mm |
| | `abort` | 0,4 s | 11 mm |
| | `abort` und Ausschalten | 1,1 s | 26 mm |
| Jog losgelassen | nichts | 0,08 s | 0,8 mm |
| | Jog-Stopp | 0,3 s | 7 mm |
| | alle drei | 1,3 s | 33 mm |
| „Maschine aus“ im Programm | Ausschalten | 0,7 s | 16 mm |

### 4.4 Zustandsmodell

Es gibt genau eine Antwort auf die Frage „Was tut die Maschine?“. Die erste
zutreffende Zeile gilt:

| `activity` | Anzeige | Beleg aus LinuxCNC |
|---|---|---|
| `failed` | Störung der Steuerung | Prozess beendet oder antwortet nicht |
| `estop` | Not-Aus | `task_state` ist ESTOP |
| `off` | Maschine aus | `task_state` ist nicht ON |
| `tool_change` | Werkzeug wechseln | HAL-Pin `iocontrol.0.tool-change` |
| `homing` | Referenzfahrt | `joint[n].homing` oder der Ablauf ist noch offen |
| `jogging` | Joggen | Frist des Totmanns läuft |
| `probing` | Antasten | Ablauf ist offen |
| `program_paused` | Pause | LinuxCNC meldet Pause **und** alle Achsen stehen |
| `program` | Programm läuft | gestartet, und das Ende ist noch nicht festgestellt |
| `moving` | Achse fährt | Interpreter, `exec_state`, Warteschlange, `inpos` oder Geschwindigkeit sagen „noch nicht fertig“ |
| `idle` | Bereit | nichts davon, seit drei Takten |

Drei Regeln haben erst die Prototypen gezeigt:

- „Pause“ darf erst erscheinen, wenn die Achsen stehen. Die erste Fassung meldete
  sie bis zu 150 ms zu früh, während noch gebremst wurde.
- Zwischen zwei Achsgruppen der Referenzfahrt steht kurz alles still. Fertig ist
  sie erst, wenn alle Achsen referenziert sind.
- „Bereit“ darf erst erscheinen, wenn feststeht, *wie* das Programm geendet hat.

Ein Programm endet immer auf genau eine Art: `finished` (regulär), `aborted`
(Bediener) oder `failed` (Störung, Not-Aus, Fehler im Programm).

### 4.5 Was wann erlaubt ist

| Kommando | Erlaubt bei |
|---|---|
| Stopp, Maschine aus, Jog beenden, Antasten abbrechen | immer |
| Maschine ein | `estop`, `off` |
| Joggen | `idle` und alle Achsen referenziert; Erneuern bei `jogging` |
| Referenzfahrt, Programm laden | `idle` |
| Schritt, MDI, Nullpunkt, Antasten, Werkzeugtabelle, Programmstart | `idle` und referenziert |
| Einrichtschritt | `idle`, auch ohne Referenz, nur im Einrichtbetrieb |
| Pause / Weiter | `program` / `program_paused` |
| Werkzeugwechsel bestätigen | `tool_change`, und die Nummer stimmt |
| Vorschub, Eilgang, Spindel in Prozent | sobald eingeschaltet |
| Steuerung neu starten | `failed` |

So war es geplant. Was heute gilt, steht in [`zustandsmaschine.md`](../service/zustandsmaschine.md), und ein Test vergleicht
es mit dem Code. Es weicht in Einzelheiten ab: Ein Programm lässt sich zum Beispiel auch ausgeschaltet laden.

---

## 5. Lösungen im Einzelnen

Jeder Abschnitt nennt die Befunde, die Lösung, den Nachweis und was offen bleibt.
Die Nachweise P01 bis P15 stehen in `ausgaben/`, Übersicht in Abschnitt 11.1.

### A. LinuxCNC starten und überwachen

**Behebt** B-09, B-23, B-24, B-50, B-55 · **Paket** LP-2 · **Nachweis** P01, P02, P06

**Lösung.** Das Startskript von LinuxCNC startet als Letztes ein
„DISPLAY“-Programm und räumt alles auf, sobald es endet. Der Maschinenprozess
wird genau dieses Programm. Damit entfallen Raten und Zusatzcode:

- Er startet erst, wenn alles andere steht (B-24).
- Er gehört immer zur richtigen Instanz. Einen liegengebliebenen Speicher räumt
  das Startskript vorher selbst weg (B-09).
- Endet er, endet LinuxCNC. Es bleibt nichts zurück.

**Ablauf beim Start**

1. Der Service legt einen Laufordner mit INI, HAL und Werkzeugtabelle an. Der Name
   der INI ist bei jedem Start neu.
2. Er öffnet einen Unix-Socket, den nur der Dienstbenutzer lesen darf, und startet
   `linuxcnc -r <INI>`. Dessen Ausgabe geht ins Protokoll statt nach `DEVNULL`.
3. Der Maschinenprozess wartet, bis der Status lesbar ist, `ini_filename` zur
   eigenen INI passt und die vier LinuxCNC-Prozesse laufen. Dann verbindet er seine
   HAL-Pins und meldet „bereit“.
4. Kommt das nicht innerhalb von 20 s, zeigt die Oberfläche die letzten Zeilen der
   LinuxCNC-Ausgabe.

**Überwachung.** Jeder LinuxCNC-Prozess wird über einen `pidfd` beobachtet, sein
Ende ist im nächsten Takt bekannt. Hängt `milltask`, ohne zu sterben, fällt das
durch einen Ruf alle 0,2 s auf. Als Ruf dient `set_optional_stop` mit
unverändertem Wert: Es wird in jedem Zustand in höchstens 35 ms quittiert und hat
keine Nebenwirkung.

**Lehre aus dem Prototyp:** Das naheliegende `debug` taugt nicht. Während `M6`
wartet, reicht LinuxCNC es an den Werkzeugteil weiter und blockiert.

**Nach einem Ausfall** zeigt die Oberfläche die Ursache („milltask beendet“) und
den Knopf „Steuerung neu starten“. Von allein startet nichts wieder. Health
liefert 503.

**Protokoll.** Jedes Kommando mit Absender, Ergebnis und Dauer, jeder
Zustandswechsel, jede Meldung und jede Ausnahme gehen ins Journal. Dazu kommt eine
eigene Datei je Monat, die sich in der Oberfläche ansehen und ausgeben lässt.

**Profilaktivierung** wird ein Vorgang im Hintergrund: „wird gestartet“,
„bereit“ oder „gescheitert, altes Profil läuft wieder“ oder „gescheitert, keine
Steuerung aktiv“. Der Service antwortet dabei durchgehend.

### B. Maschinenprozess und Totmann

**Behebt** B-03, B-11, B-12, B-38 · **Pakete** LP-3, LP-4 · **Nachweis** P02, P03, P11

**Regeln für diesen Prozess**

- Fester Takt von 20 ms: Kommandos annehmen, Status lesen, Zustand bilden, Fristen
  prüfen, laufenden Ablauf einen Schritt weiterführen, Lebenszeichen geben.
- Das Lebenszeichen kommt zuletzt, also nur, wenn der ganze Takt geklappt hat.
- Mehrschrittige Vorgänge (Einschalten, Referenzfahrt, MDI, Antasten, Stopp) sind
  Abläufe, die je Takt einen Schritt machen und eine Frist haben. Es läuft immer
  nur einer. Ein Stopp ersetzt ihn sofort.
- Keine Netzwerk-, Datei- oder Vorschauarbeit.

**Totmann.** Beim Joggen erneuert die Oberfläche alle 0,15 s eine Frist von
0,5 s. Läuft sie ab, bremst der Maschinenprozess. Es ist egal, ob Browser,
Netzwerk oder Service hängt.

| Fall bei 1500 mm/min | Stillstand nach | Nachlauf |
|---|---|---|
| losgelassen | 0,08 s | 0,8 mm |
| Service blockiert | 0,46 s | 10 mm |
| losgelassen, aber LinuxCNC nimmt den Stopp nicht an | 0,25 s | 6 mm |

Auch unter Volllast (acht rechnende Prozesse auf vier Kernen, 25 s) löste der
Watchdog nicht fälschlich aus. Der längste Takt dauerte je nach Lauf 61 bis 71 ms,
erlaubt sind 150 bis zum Bremsen und 300 bis zum Abschalten.

**Vorschau.** Sie läuft je Anfrage in einem eigenen Prozess mit Grenzen: 15 s,
600 MiB, zwei Millionen Punkte, niedrige Priorität. Ein gewöhnliches Programm
dauert mit Prozessstart 0,1 s, 52 000 Zeilen rund eine Sekunde. Endlosprogramme enden mit einer
verständlichen Meldung. Das Ergebnis wird gespeichert und gilt, solange sich
Programm, Nullpunkte, Werkzeuge und Startlage nicht ändern. Mit dem laufenden LinuxCNC
teilt der Prozess nichts, sonst könnte sein Ende die Maschine anhalten (LP-4).

### C. Freigabekette und Stopp

**Behebt** B-12, B-13, Teile von B-09 und B-21 · **Pakete** LP-2, LP-3, LP-9 ·
**Nachweis** P02, P13

Kette und Leiter stehen in 4.2 und 4.3. Für die Umsetzung gilt:

- **„Maschine aus“** sendet zuerst und ohne Bedingung „aus“. Aufgeräumt wird
  danach. Wer Z vorher parken will, benutzt dafür einen eigenen Knopf (Abschnitt K).
- Es gibt **eine** Stopp-Funktion für alle Wege. Ein Fehler in einer Stufe
  führt zur nächsten, nie zum Abbruch des Stoppens. Sie ist erst fertig, wenn die
  Achsen stehen, bei „Maschine aus“ erst, wenn die Maschine wirklich aus ist.
- Beim **Einschalten** wird der Watchdog neu scharf geschaltet. Ohne laufendes
  Lebenszeichen lässt sich die Maschine nicht einschalten.
- Löst die Kette aus, bleibt sie aus, bis jemand bewusst neu einschaltet.

| Ausfall in der Fahrt bei 1500 mm/min | Stillstand nach | Weg |
|---|---|---|
| `milltask` beendet | 0,30 s | 4,7 mm |
| `milltask` eingefroren | 0,36 s | 6,2 mm |
| Maschinenprozess eingefroren | 0,30 s | 4,8 mm |
| Maschinenprozess beendet | 0,10 s | 1,1 mm |
| Service beendet | 0,12 s | 2,2 mm |

In allen Fällen gingen Achsfreigabe und Spindelausgang aus.

### D. Zustand und Kommandos

**Behebt** B-07, B-14, B-20, B-25, B-27, B-28 · **Paket** LP-3 · **Nachweis** P04, P10

- Das Zustandsmodell aus 4.4 ersetzt `_program_state`, `_machine_busy` und
  `busy`.
- Jedes Kommando wird gegen diesen Zustand geprüft und danach verfolgt. Verwirft
  LinuxCNC es trotzdem, bekommt der Bediener eine deutsche Meldung.
- Nach Programmende, Stopp und Störung schaltet der Maschinenprozess auf Manuell
  zurück, sobald alles steht. Ein zweites Programm startet danach normal (B-25).
- `VOLATILE_HOME` wird für jede Achse gesetzt, die laut Profil stromlos ihre Lage
  verlieren kann (B-20). Bei Takt/Richtung ist das die Vorgabe, denn die Karte
  zählt nur ausgegebene Schritte. Im Versuch waren nach Aus und Ein nur die so
  markierten Achsen unreferenziert.

**Nachweis.** 17 Situationen, verglichen mit der wirklichen Achsbewegung alle
4 ms: kurze und lange Programme, Pause, `M0`, Verweilzeit, Vorschub 0 %, Warten
auf die Spindel, Stopp, Programmfehler, Not-Aus, Schritt, MDI, Joggen und
Referenzfahrt. Nie meldete das Modell „bereit“ oder „Pause“ länger als 33 ms, während sich
etwas bewegte.

### E. Programm laden, prüfen, starten

**Behebt** B-14, B-29, B-36, B-62 · **Paket** LP-4 · **Nachweis** P04, P09, P11, P15

**Laufkopie.** Beim Laden entsteht eine unveränderliche Kopie mit Prüfsumme. Nur
sie öffnet LinuxCNC. Das Original darf jederzeit bearbeitet oder gelöscht werden,
die Oberfläche zeigt dann „Original geändert, geladene Fassung von 14:02“.

**Startprüfung.** Der Startdialog zeigt vor jedem Start:

| Geprüft wird | Bei Abweichung |
|---|---|
| Bahn liegt mit dem geltenden Nullpunkt im Verfahrweg, je Achse mit Zahlen | Start gesperrt |
| Alle Werkzeuge stehen in der Tabelle | Start gesperrt |
| LinuxCNC rechnet mit der Werkzeuglänge 0 oder mit der des vorigen Werkzeugs | Warnung mit Bestätigung |
| Programm enthält Befehle, die Dateien schreiben | Start gesperrt |
| Vorschau war nicht möglich | Start nur mit ausdrücklicher Bestätigung |
| Es gilt ein anderes Nullpunktsystem als zuletzt, etwa nach `M2` (B-75) | Warnung mit Bestätigung |
| Programm tastet an, ändert Werkzeuglängen oder liest Parameter, die es nicht selbst setzt: Die Bahn ist dann nicht sicher bekannt | Warnung mit Bestätigung |
| Geltender Nullpunkt mit Uhrzeit der letzten Änderung | wird angezeigt |

Die Prüfung liefert eine Kennung. `program.start` gilt nur mit der Kennung der
aktuellen Prüfung. Ändert sich dazwischen Programm, Nullpunkt oder Werkzeug, muss
neu geprüft werden.

**Fortschritt und Restzeit.** Die Vorschau kennt alle Bewegungen in der
Reihenfolge, in der sie gefahren werden, auch die Wiederholungen einer Schleife.
Ein Zeiger läuft in dieser Liste mit. Die Restzeit ist die Summe der noch
offenen Bewegungen, geteilt durch den eingestellten Vorschub in Prozent. Der
angezeigte Fortschritt geht nie zurück. Ohne Vorschau steht dort „unbekannt“ statt
einer falschen Zahl. Im Versuch mit zwölffacher Schleife und mit einem
Unterprogramm lag die Restzeit höchstens 18 % daneben.

### F. Status, Meldungen, Messwerte

**Behebt** B-10, B-33, B-34, B-42 · **Paket** LP-5 · **Nachweis** teilweise P04

- **Ein Fehler beendet nie den Statusstrom.** Lässt sich ein Teil nicht lesen,
  wird er leer und als ungültig gemeldet, der Rest geht weiter. Alle neun
  Nullpunktsysteme kommen in den Vertrag.
- **Jeder Client hat eine eigene Warteschlange.** Beim Status zählt nur der
  neueste Wert. Laufen 200 Meldungen auf, wird der Client getrennt. Alle 5 s
  prüft der Service, ob er noch antwortet.
- **Die Oberfläche misst das Alter der Werte.** Nach 0,5 s ohne Nachricht werden
  sie grau, nach 2 s erscheint „Keine Verbindung“ über der ganzen Seite.
  Bewegungsknöpfe sind dann gesperrt, Stopp bleibt bedienbar. Kommt er nicht an,
  steht das groß da („Stopp nicht zugestellt, Not-Aus benutzen“), und er wird beim
  Wiederverbinden nachgeholt.
- **Meldungen haben Nummer, Zeit und Schwere** und werden gespeichert. Wer sich
  neu verbindet, bekommt die letzten 50 und alle offenen. LinuxCNC unterscheidet
  selbst zwischen Fehler, Hinweis und Text, das wird übernommen. Ein
  `(MSG,…)` im Programm ist dann kein Fehler mehr (erprobt).
- **Offene Quittungen stehen im Status**, nicht in der Meldungsliste. Sie können
  nicht mehr durch andere Meldungen verdrängt werden.
- **Umrichterwerte** werden vor der Übernahme geprüft: keine Zahl, unendlich oder
  außerhalb des Messbereichs heißt „ungültig“. Die Abfrage läuft weiter.

### G. Werkzeugwechsel

**Behebt** B-15, B-16 · **Paket** LP-6 · **Nachweis** P05

LinuxCNC hat für den Wechsel eigene HAL-Pins. Sie sagen eindeutig, wann gewartet
wird und auf welches Werkzeug. Der heutige Code rät das aus Statusfeldern, eines
davon gibt es gar nicht.

**Ablauf**

1. Das Programm erreicht `M6`. LinuxCNC hält die Spindel an und fährt Z ganz nach
   oben (`TOOL_CHANGE_QUILL_UP = 1`).
2. Der Pin `tool-change` geht an. Der Maschinenprozess meldet `tool_change` mit
   der Werkzeugnummer aus `tool-prep-number`.
3. Der Dialog zeigt Nummer, Bezeichnung und ob die Spindel steht. Ausgewählt ist
   „Programm stoppen“.
4. Der Bediener hält „T2 ist eingesetzt“ eine Sekunde lang gedrückt. Tastatur und
   Enter lösen das nicht aus.
5. Der Service prüft die Nummer. Stimmt sie, setzt er `tool-changed`, bis
   LinuxCNC die Anforderung zurücknimmt.

Simulator und Mesa benutzen dieselben Pins. Die Selbstquittung der
Simulatorbibliothek wird getrennt.

**Nachweis.** Ein Programm mit drei Wechseln und früh programmiertem `T2`: Es kam
keine falsche Aufforderung, ohne Quittung bewegte sich nichts, eine falsche Nummer
wurde abgelehnt. Stopp während des Wartens brach sauber ab, eine verspätete
Quittung blieb wirkungslos.

**Später.** Der pneumatische Wechsler benutzt dieselben Pins. Dann antwortet
statt des Bedieners ein Ablauf im Maschinenprozess.

### H. Nullpunkte, Werkzeuge, Profile

**Behebt** B-29, B-30, B-31, B-41, B-57, B-63, B-118 · **Paket** LP-10 · **Nachweis** P09

**Daten gehören zur Maschine, nicht zum Profil.** Nullpunkte, Werkzeuge und Bezugshöhe liegen unter
dem Namen der Maschine. Ein geändertes Profil ist ein neuer *Stand* derselben Maschine und verliert nichts. Umgesetzt
mit LP-10 ([ADR-0030](../adr/ADR-0030-daten-gehoeren-zur-maschine.md)). Zuerst war dafür eine eigene Kennung
`machine_id` vorgesehen. Sie stünde in einer Zeile, die niemand liest: Wer sein Profil für eine zweite Fräse kopiert,
behielte sie, und die Werkzeuge der einen gälten still an der anderen.

| Thema | Lösung |
|---|---|
| Nullpunkt überlebt einen Absturz | Nach jeder Änderung zurück auf Manuell, dann schreibt LinuxCNC seine Datei. Der Service sichert sie zusätzlich mit Uhrzeit und altem Wert auf die Platte. Im Versuch überlebten alle vier Werte ein `kill -9` unmittelbar danach |
| Falscher Nullpunkt nach einem Ausfall | Vor dem ersten Start zeigt die Oberfläche die geltenden Werte und verlangt eine Bestätigung |
| Versehentlich genullt | Die letzten 50 Änderungen sind sichtbar und lassen sich zurücknehmen |
| Vorschau mit altem Nullpunkt | Sie benutzt die eben gesicherte Datei, nie eine ältere |
| Werkzeugtabelle kommt nicht an | Nach dem Laden wird sie aus LinuxCNC zurückgelesen und verglichen, sonst Wiederholung oder Fehlermeldung |
| Winzige Zahlen machen G-Code ungültig | Alle erzeugten Zahlen haben sechs feste Nachkommastellen |
| Geänderte Profildatei wird ignoriert | Beim Start wird sie mit dem Stand verglichen, bei dem zuletzt jemand entschieden hat. Weicht sie ab oder fehlt sie, bleibt die Steuerung aus, und ihr Inhalt liegt als Entwurf bereit. Übernehmen geht nur ausdrücklich (umgesetzt mit LP-9) |
| Werkzeuglänge aus aktueller Z-Position | Rechnet der Service, nicht der Browser, und zwar gegen eine gemerkte feste Höhe der Maschine statt gegen das gewählte Koordinatensystem. Gesperrt ohne diese Höhe, ohne Verbindung und ohne Referenz. Eine aktive Längenkorrektur stört nicht mehr, denn gerechnet wird in Maschinenkoordinaten |

### I. Antasten und Werkzeuglänge

**Behebt** B-01 (Abheben), B-02, B-03, B-04, B-05, B-06, B-32, B-56 · **Paket**
LP-11 · **Nachweis** P07

Umgesetzt mit LP-11 ([ADR-0031](../adr/ADR-0031-antasten-mit-absoluten-zielen.md)). Beim Bauen kam dazu:

- Der Taster steht als Werkzeug in der Tabelle, mit Länge und Durchmesser der Kugel. Steckt er, dreht sich die Spindel
  nicht: Startprüfung, MDI und der Echtzeitteil verhindern es.
- Vor der ersten Suche nach dem Einschalten tippt ihn jemand mit dem Finger an. Ein loses Kabel sieht sonst aus wie ein
  Taster, der nichts berührt.
- Mit ihm joggt die Maschine langsamer, und eine Berührung hält die Achse mit Rampe an (B-359). In dieselbe Richtung geht es
  danach nicht weiter, bis er wieder frei ist (B-364). Welche das ist, sagt der wirkliche Weg der Achse (B-376).
- Solange etwas anliegt, startet kein Programm, und getippte Fahrten sind abgelehnt, außer ganz nach oben. Die
  Referenzfahrt fragt nach (B-376, B-378).
- Fräsen geht mit ihm auch dann nicht, wenn das Programm die Spindel gar nicht einschaltet (B-363).
- Ist ein Werkzeug breiter als der Messtaster, fragt der Dialog, wo es am tiefsten ist: Ein Planfräser ist in der Mitte
  hohl, ein großer Bohrer hat dort seine Spitze (B-366).
- Eine gemessene Länge gilt sofort, nicht erst, wenn jemand das Werkzeug neu nennt (B-360). Eine kürzere wartet, wenn Z mit
  der alten genullt ist, und solange beides nicht zusammenpasst, steht es am Istwert (B-377).
- Kalibriert wird in einem Ring, ein Endmaß bräuchte Fahrten darüber hinweg.

**Regeln für jede Suchfahrt**

- Gesucht wird mit `G38.3` auf ein **absolutes** Ziel. Der Maschinenprozess rechnet
  es aus Istlage, Nullpunkt, `G92` und Längenkorrektur aus. Die Zeile setzt G21, G90
  und G94 selbst. Nach einem Abbruch gilt also immer dieser Grundzustand, nie ein
  vergessenes G91.
- Das Ziel wird auf den Verfahrweg begrenzt.
- Es zählt die Position **im Augenblick des Kontakts** (`probed_position`), nicht
  die nach dem Abbremsen.
- Abgehoben wird auf eine absolute Maschinenposition (`G53 G0`).
- Auch das Umfahren einer Ecke ist eine Suchfahrt. Löst der Taster dabei aus, ist
  etwas im Weg, und der Zyklus bricht ab.
- Ist der Taster schon ausgelöst, startet nichts.

**Zyklen**

| Zyklus | Ablauf | Ergebnis |
|---|---|---|
| Kante X oder Y | schnell suchen, abheben, langsam suchen | Kontakt plus oder minus Kugelradius |
| Oberkante Z | wie zuvor | Kontakt **ohne** Kugelradius, abzüglich der Länge des Tasters |
| Außenecke | Kante, um die Ecke fahren, zweite Kante | X und Y |
| Innenecke | zwei Kanten nacheinander | X und Y |
| Bohrung | X in beide Richtungen, auf die Mitte, Y in beide Richtungen | Mittelpunkt |
| Werkzeuglänge | Z ganz nach oben, über den Messtaster, suchen, nach oben | Länge |

**Werkzeuglänge.** Die Formel lautet Länge = Kontakthöhe − Bezugshöhe. Die
Bezugshöhe wird einmal mit einem Werkzeug bekannter Länge bestimmt:
Bezugshöhe = Kontakthöhe − bekannte Länge. Beispiel: Ein 50 mm langes
Prüfwerkzeug löst bei Z = −60 aus, die Bezugshöhe ist −110. Ein anderes Werkzeug
löst bei −65 aus, es ist also 45 mm lang.

**Kugelradius.** Die wirksame Größe wird an einem Lehrring kalibriert statt nur
eingetragen.

**Gültigkeit.** Ein Ergebnis verfällt nach zehn Minuten, beim Ausschalten, bei
einer Referenzfahrt und bei jeder Änderung des Nullpunkts.

**Nachweis.** Zehn Messungen gegen Quader, Bohrung und Messtaster im HAL, auch mit
aktivem `G55` und `G92`: größte Abweichung 0,0008 mm. Das ist die Genauigkeit
der Rechnung, nicht die eines echten Tasters. Ein Abbruch hielt die Achse nach
0,03 s an, der Status lief währenddessen weiter.

### J. Probelauf

**Behebt** B-01, B-18, B-22 · **Paket** LP-12 · **Nachweis** P08, P13, umgesetzt am 01.01.2027 (ADR-0032)

| Weg | Hält er, was er verspricht? | Urteil |
|---|---|---|
| Heute: einmal hochfahren | nein, volle Tiefe | entfernen |
| Nullpunkt anheben | nein bei `G55`, `G53`, `G92` | verwerfen |
| Externer Versatz um 10 mm | hebt immer 10 mm an, aber ein 60 mm tiefes Programm taucht trotzdem bis −50 ein | verwerfen |
| **Z im Echtzeitteil festhalten** | Z bewegt sich nicht, egal was im Programm steht | **empfohlen** |

**Das weicht vom Prüfbericht ab.** Dort habe ich den externen Versatz empfohlen
(Abschnitt 5, P3). Er wirkt technisch richtig, schützt aber nur, wenn die
Anhebung größer ist als die Tiefe des Programms. Das Festhalten braucht diese
Bedingung nicht.

**Ablauf**

1. Z fährt ganz nach oben.
2. Ein Baustein im HAL hält den Sollwert zum Antrieb fest. LinuxCNC rechnet weiter
   und glaubt, Z zu bewegen.
3. Das Programm läuft unverändert. X und Y fahren, die Spindel ist über dieselbe
   Sperre abgeschaltet.
4. Am Ende wird der Spindelbefehl gelöscht und die gedachte Z-Achse zur wirklichen
   zurückgeholt.
5. Erst wenn beide übereinstimmen **und** der Spindelbefehl aus ist, löst der
   Echtzeitteil die Sperre. Diese Bedingung steckt im HAL, nicht im Service. Ein
   Sprung ist damit ausgeschlossen, und die Falle aus B-22 kann nicht zuschnappen.

**Anzeige.** „PROBELAUF“ kommt direkt vom Signal der Sperre. Solange Z gesperrt
ist, steht es da, danach nicht mehr. Die Positionsanzeige nennt die programmierte
und die wirkliche Höhe.

**Nachweis.** Sieben Programmarten (einfach, `G55`, `G53 Z0`, `G28`, `G92`, `G43`
mit `M6`, ohne `M5` am Ende), dazu Stopp und Not-Aus mitten im Lauf: Z bewegte
sich um 0,000000 mm, der Spindelausgang ging nie an, beim Lösen gab es keinen
Sprung. Auch an der Kartenattrappe wurde kein Z-Schritt ausgegeben.

**Grenzen.** Man sieht nicht, wie tief das Werkzeug fahren würde, das zeigt die
Vorschau. X und Y fahren wirklich: Spannmittel, die bis zur obersten Z-Stellung
reichen, werden getroffen. Suchfahrten im Programm finden keinen Kontakt, und so ein
Programm bekommt keinen Probelauf.

**Was bei der Umsetzung dazukam**

- **Werkzeuge wechselt im Probelauf niemand.** Der Maschinenprozess bestätigt jeden Wechsel selbst und sagt es. Danach
  nennt er LinuxCNC wieder das Werkzeug, das wirklich steckt. Ohne das rechnete das nächste Programm mit der Länge des
  einen und fräste mit dem anderen.
- **Der Vorschub wartet nicht auf die gesperrte Spindel.** An einer Karte stünde der Probelauf sonst beim ersten `G1`.
- **Die Startprüfung rechnet von dort, wo der Probelauf beginnt**, und sperrt Programme, die ihre Höhe von dort aus
  zählen, wo das Werkzeug beim Start steht. Der Nullpunkt läge danach ganz oben.
- **Aus einem Probelauf lernt der Service nichts.** Kein Teil gilt danach als gefräst und kein Nullpunkt als gesehen.
- **Mit dem Taster in der Spindel** gibt es weder Probelauf noch „Sicher anfahren“.
- **„Stopp“ ist bestätigt, sobald alles steht.** Die gedachte Achse kommt danach zurück, und für sie zählt kein Regler.
- **„Pause“ hält auch den Weg zum Programm an.** LinuxCNC hält eine getippte Zeile an, führt die nächste aber trotzdem aus.
  Deshalb wartet der Maschinenprozess mit ihr.
- **„Sicher anfahren“ (E14)** ist die dritte Laufart: Z ganz nach oben, dann X und Y über den ersten Schnitt, und erst dort
  beginnt das Programm. Die Vorschau sagt, wo das ist. Der Service rechnet das Programm von beiden Anfängen aus und lehnt
  ab, wenn nicht jeder Schnitt beide Male an derselben Stelle liegt.
- **Ganz oben ist nicht überall Platz.** Ein langes Werkzeug reicht auch dort in ein hohes Teil. Kennt der Service das Teil,
  fragt er danach, im Probelauf, bei „Sicher anfahren“ und wenn das Programm selbst ganz oben fährt.

### K. Mesa-Karte, Antriebe, Schalter, Referenzfahrt

**Behebt** B-08, B-20, B-21, B-26, B-46, B-52, B-54 · **Paket** LP-9 · **Nachweis**
P10, P13, umgesetzt am 29.12.2026

Der Entwurf rechnete mit der Fräse des Betreibers. Umgesetzt ist er für jede Fräse mit einer von drei Karten, dazu kam
die 7i96S: Karte, Kontakte, Schalter, Störmeldungen und Spindel sind Angaben im Profil. Was gilt, steht in
[ADR-0029](../adr/ADR-0029-profil-2-klemmen-statt-pins.md) und im [Wiki](../wiki/maschinenprofil.md).

**Welche Karte?** Angaben aus dem Treiber und den Handbuchseiten von
LinuxCNC 2.9.4, vor dem Kauf mit dem Kartenhandbuch abgleichen:

| | 7i95 | 7i76E |
|---|---|---|
| Eingänge | 24 | 32 |
| Ausgänge | 6 | 16 |
| Analogausgang Spindel | **keiner** | ja, dazu Freigabe und Richtung |
| Schrittkanäle | 6 | 5 (steht nicht im Treiber, im Handbuch prüfen) |

Bedarf der Fräse, geschätzt:

| | Eingänge | Ausgänge |
|---|---|---|
| Not-Aus-Rückmeldung | 1 | |
| Drei Achsen: zwei Endschalter, Referenz, Störung | 12 | 1 bis 3 |
| Taster, Messtaster | 2 | |
| Spindel: Drehzahl erreicht, Störung | 2 | 1 |
| Kühlung, Sperrluft | | 2 |
| **Summe heute** | **17** | **4 bis 6** |
| Pneumatischer Wechsler, später | 6 bis 8 | 3 bis 4 |
| **Summe später** | **23 bis 25** | **7 bis 10** |

An der 7i95 wären die sechs Ausgänge heute schon fast belegt und mit Wechsler zu
wenige. Deshalb E1.

**Klemmen statt Pins.** Das Profil nennt den Eingang so, wie er auf der Karte
steht, und die Art des Kontakts. Den HAL-Namen kennt nur eine Datentabelle je
Karte:

```toml
[axes.x.switches]
min  = { input = 1, contact = "normally_closed" }   # Öffner
max  = { input = 2, contact = "normally_closed" }
home = { input = 3, contact = "normally_closed" }
```

**Schutz, der immer mit erzeugt wird**

| Schutz | Wirkung im Versuch, beide Karten als Attrappe |
|---|---|
| Störung eines Antriebs | alle Achsen: keine Schritte mehr nach weniger als 10 ms |
| Watchdog der Karte, Paketverluste | wie zuvor |
| Draht am Endschalter ab | wie zuvor, Meldung nennt das Gelenk |
| Draht an der Not-Aus-Rückmeldung ab | Zustand Not-Aus |
| Drehzahl noch nicht erreicht | der Vorschub wartet |
| Endschalter während der Referenzfahrt | hält an (`HOME_IGNORE_LIMITS = NO`), ebenfalls unter 10 ms |

In diesen Fällen endet die Schrittausgabe schlagartig. Eine schnelle Achse läuft
dabei nach und kann Schritte verlieren. Danach gilt deshalb immer: neu
referenzieren.

**Antriebszeiten.** Pulslänge, Pulspause, Richtungsvorlauf und -nachlauf sind
Pflichtangaben aus dem Datenblatt des Antriebs. Der Generator rechnet nach: Mit
800 Schritten je Millimeter verlangen 3000 mm/min 40 kHz. Bei je 2,5 µs Puls und
Pause wären 200 kHz möglich, mit den Vorgabewerten des Treibers (163,8 µs) nur
229 mm/min. Unmögliches lehnt er mit dieser Rechnung in der Meldung ab.

**Referenzfahrt**

- Jede Achse braucht einen Referenzschalter. „Referenzieren von Hand“ ist möglich,
  muss aber im Profil ausdrücklich so heißen.
- Reihenfolge lückenlos ab 0, Z zuerst und nach oben. Anderes nur mit Bestätigung.
- Stromlos verliert jede Achse ihre Referenz, außer das Profil sagt ausdrücklich,
  dass sie stehen bleibt. Der Prüfbericht nennt nur Z. Bei Takt/Richtung gilt es
  für alle: Die Karte zählt Schritte und merkt nicht, wenn jemand die Achse
  verschiebt oder sie beim Not-Aus nachläuft.

**Absinkende Z-Achse.** Software kann sie nicht halten, davor schützt nur Mechanik
(E7). Sie hilft an zwei Stellen: Ein eigener Knopf „Parken und ausschalten“ fährt
Z auf eine Position, die der Betreiber festlegt, und schaltet erst dann ab. Und
nach jedem Not-Aus verlangt sie die Referenzfahrt. „Maschine aus“ bleibt davon
getrennt und schaltet immer sofort ab.

**Profilprüfung.** Grenzwerte je Karte, Vorschübe nie über der
Achsgeschwindigkeit, Suchweg nie über dem Verfahrweg. Was erlaubt, aber
ungewöhnlich ist, wird als Warnung gezeigt und muss einzeln bestätigt werden.

**Kartenerkennung.** Der Service fragt den Namen der Karte per UDP ab, so wie der
Treiber (`hm2_eth.c`, Port 27181), und vergleicht ihn mit dem Profil. Nur bei
ausgeschalteter Steuerung, damit er den Treiber nicht stört. Nicht erprobt.

### L. Bedienoberfläche

**Behebt** B-17, B-39, B-40, B-43, B-44, B-51, B-65 · **Pakete** LP-7, LP-14 ·
**Nachweis** umgesetzt, `ui/browser-tests/`, `service/tests/test_unseen_text.py`

![Entwurf: Zustandsfeld, Stopp, Meldungen und Navigation bleiben immer sichtbar](bilder/bildschirm-entwurf.jpg)

So sah der Entwurf aus. Umgesetzt ist er mit LP-7 in der Aufteilung von CNC-Steuerungen, siehe
[ADR-0035](../adr/ADR-0035-fester-rahmen-ein-stopp-tastenreihen.md),
[ADR-0036](../adr/ADR-0036-gestaltung-nach-cnc-steuerungen.md) und
[`bildschirmstruktur.md`](../ui/bildschirmstruktur.md). Eine Regel ist strenger geworden: Vorgewählt ist
in einem Dialog gar kein Knopf.

**Fester Rahmen.** Zustandsfeld, Stopp-Knopf, Meldungszeile und Navigation stehen
immer an derselben Stelle. Nur der Bereich dazwischen wechselt und rollt. Der
Stopp-Knopf ist mindestens 200 × 88 Pixel groß, liegt auch über jedem Dialog und
hält alles an: Programm, MDI, Joggen, Referenzfahrt, Antasten.

**Zustandsfeld.** Jeder Zustand hat Farbe, Symbol **und** Wort. So bleibt er auch
in Graustufen und bei Farbfehlsichtigkeit lesbar. Die zweite Zeile sagt, was zu tun
ist.

![Entwurf: zehn Zustände des Zustandsfelds](bilder/zustandsfeld.jpg)

| Thema | Regel |
|---|---|
| Dialoge (B-43) | Vorgewählt ist immer der harmlose Knopf. Enter löst nur den Knopf aus, der den Fokus hat, gehaltene Tasten zählen nicht. Solange ein Dialog offen ist, wirken keine Bewegungstasten |
| Referenzfahrt (B-43) | Mit Rückfrage, die Reihenfolge und Richtung nennt: „Z fährt zuerst nach oben, dann X und Y“ |
| Tastatur-Joggen | Muss eingeschaltet werden und schaltet nach 60 s ohne Nutzung ab |
| Jog-Geschwindigkeit (B-45) | Einstellbar in 10, 50 und 100 % der Grenze aus dem Profil, nach dem Einschalten steht sie auf 10 % |
| Diagnose (B-51) | „ausgelöst“ und „frei“ statt „aktiv“. Farbe nur für das Auffällige |
| Große Programme (B-44) | Gezeichnet werden nur die sichtbaren Zeilen |
| Editor (B-40) | „Prüfen“ speichert nicht mehr und zeigt, wo es zum ersten Mal schneidet. Vor jedem Überschreiben kommt eine Rückfrage, auch beim Hochladen, und der Service nimmt nur an, was den Stand nennt, den es ersetzt ([ADR-0044](../adr/ADR-0044-niemand-ueberschreibt-ungesehen.md)). Ungespeicherter Text übersteht den Ansichtswechsel und das Neuladen der Seite |
| Expertenmodus (B-39) | Der Text wird Zeichen für Zeichen gespeichert. Der Assistent liest seine Felder aus dem Text, nicht umgekehrt |
| Texte (B-65) | Für jeden Ablehnungsgrund und jede Meldung gibt es einen deutschen Text, ein Test prüft das. Häufige LinuxCNC-Meldungen werden übersetzt, das Original steht darunter |
| Kürzel (B-65) | ADR-0004 wird geändert: Kürzel gibt es für Navigation und Stopp, nicht für Bewegungen und Quittungen |

### M. IT-Sicherheit

**Behebt** B-19, B-35, B-37, B-64 · **Paket** LP-8 · **Nachweis** P12, P14

| Gefahr | Gegenmittel |
|---|---|
| Fremde Webseite auf dem Maschinenrechner fährt die Achsen (B-19) | Das Kioskfenster zeigt nur die eigene Adresse, alles andere weist es ab (erprobt). Zusätzlich prüft der Service Herkunft und Rechnernamen jeder Anfrage gegen eine feste Liste, bevor er sie annimmt |
| „Lokal“ heißt automatisch „darf alles“ (B-19, B-35) | Rechte hängen an einem Schlüssel, nie an der Adresse. Das Kioskfenster liest ihn aus einer Datei, die nur der Dienstbenutzer lesen kann. Er gilt, bis der Rechner neu startet: Nach einem Absturz des Service meldet sich der Bildschirm so von selbst wieder an |
| PIN durchprobieren (B-35) | Nach fünf Fehlversuchen insgesamt 60 s Sperre, danach jedes Mal doppelt so lang. Mindestens acht Zeichen. Geprüft wird außerhalb der Hauptschleife |
| Beobachter macht sich zum Bediener (B-35) | Aus dem LAN gibt es nur Beobachten (E10). Wird Bedienen gewünscht, dann mit eigenem Geheimnis und Bestätigung am Kiosk |
| Mitlesen im Netz (B-35) | LAN nur verschlüsselt, das Zertifikat erzeugt die Installation |
| G-Code schreibt Dateien oder führt Befehle aus (B-37, B-73) | `LOGOPEN`, `LOGAPPEND`, `PROBEOPEN`, Python und Namen von Unterprogrammen mit Sonderzeichen starten nicht und gehen weder in die Vorschau noch in MDI, in jeder Schreibweise (LP-4). Auch beim Hochladen werden sie abgelehnt (LP-8) |
| Profil führt Befehle aus (B-37) | `custom_hal` verschwindet aus dem Profil. Eigene HAL-Zeilen kommen aus `/etc/xoriancnc/custom.hal`, die nur root ändern kann |
| Vom Dienstbenutzer zu Systemrechten (B-37) | Der Programmordner gehört root, der Dienst darf nur in seinen Datenordner schreiben. `rtapi_app` lädt Module mit Systemrechten aus jedem Ordner, deshalb startet es seit LP-15 ein eigenes Konto, und der Service schickt ihm nur Angaben, keine Dateien (ADR-0033) |
| Veraltete Bausteine (B-64) | Prüfung in der CI, jeden Monat und bei jeder geänderten Abhängigkeit |

**Einschränkungen durch systemd.** `ProtectSystem=strict`, `ProtectHome` und ein
einziger beschreibbarer Datenordner sind die zweite Barriere, falls ein Filter
versagt. Eine Ausnahme ist wichtig: `NoNewPrivileges` darf **nicht** für den
Teil gelten, der LinuxCNC startet. `rtapi_app` braucht Systemrechte für die
Echtzeit und liefe sonst nicht mehr. Service und LinuxCNC-Teil haben deshalb
seit LP-15 getrennte Einheiten und getrennte Konten, der Service die strengere mit `NoNewPrivileges`.

### N. Einrichtbetrieb, Assistent, Inbetriebnahme

**Behebt** B-45, B-53 · **Paket** LP-13 · **Nachweis** P10, umgesetzt am 02.01.2027
([ADR-0041](../adr/ADR-0041-einrichtbetrieb.md), [ADR-0042](../adr/ADR-0042-inbetriebnahme-mit-nachweis.md),
[ADR-0043](../adr/ADR-0043-parken-und-ausschalten.md))

Beim Bauen kam dazu:

- **Angaben und Nachweise sind getrennt.** Den ersten Nachweis gibt es nur mit einem ganzen Profil, denn mit einem halben
  startet die Steuerung nicht. Deshalb füllt man es zuerst am Schreibtisch aus, auf acht Seiten, und weist es danach an
  der Maschine nach.
- **Ein Nachweis gilt für die Werte, mit denen er entstand,** und gehört zur Maschine. Wer eine Klemme ändert, prüft nur
  diese neu.
- **Was falsch ist, berichtigt die Steuerung selbst:** Eine vertauschte Klemme, eine verkehrte Drehrichtung oder ein
  falscher Maßstab wird zu einem neuen Entwurf.
- **Eine neunte Seite** für Taster und Messtaster.
- **An welchem Ende ein Schalter sitzt, zeigt nur die Achse selbst.** Geplant war eine Hand am Endschalter, während sie
  sucht. Das bewies nicht, was es sollte, und die Hand war dort, wohin die Achse fährt (B-405, B-409).
- **Eine Referenz gibt es erst, wenn feststeht, wohin und wie weit die Achse fährt,** auch von Hand (B-407, B-408).
- **Ob Z ohne Strom absinkt,** zeigt nur der Not-Aus. Nach „Maschine ausschalten“ halten manche Antriebe den Motor weiter
  fest.

**Einrichtbetrieb.** Er schließt die Lücke, dass heute die allererste Bewegung
eine Referenzfahrt mit ungeprüfter Richtung ist.

- Bewegt genau ein Gelenk um 0,01, 0,1 oder 1 mm mit höchstens 2 mm/s. Ein Druck
  ist ein Schritt, dauerndes Fahren gibt es nicht.
- Geht ohne Referenz, aber nur auf einer eigenen Seite und mit eigener Anzeige.
  Endet nach fünf Minuten ohne Nutzung und mit jeder Referenzfahrt.
- Endschalter und Freigabekette wirken voll.

**Assistent mit Beweis statt Häkchen.** Eine Seite ist erst fertig, wenn die
Software das Signal wirklich gesehen hat:

| Seite | Was geschieht | Beweis |
|---|---|---|
| 1 Karte | Karte wird erkannt | Name stimmt mit dem Profil überein |
| 2 Not-Aus | drücken, entriegeln, Draht abziehen | alle drei Wechsel gesehen |
| 3 Schalter | jeden betätigen, Draht abziehen | richtiger Eingang, richtige Achse und Seite |
| 4 Antriebe | Werte aus dem Datenblatt | Rechnung geht auf |
| 5 Drehrichtung | Einrichtschritt, Pfeil zeigt die Sollrichtung | Bediener bestätigt, die Umkehr landet im Profil |
| 6 Maßstab | 10 mm fahren, Messwert der Messuhr eingeben | Abweichung unter 0,5 %, sonst neuer Wert und Wiederholung |
| 7 Referenzfahrt | jede Achse fährt langsam auf jeden ihrer Schalter, danach sucht sie ihre Referenz | der richtige meldete sich am richtigen Ende, und die Maschine ging aus |
| 8 Spindel | ohne Werkzeug ein, Drehzahl, aus | „Drehzahl erreicht“ kam und ging |

Jede Seite schreibt Datum, Name und Messwert in ein Protokoll. Der Entwurf der
Checkliste aus dem Prüfbericht (Abschnitt 8.6) wird zum Text dieser Seiten.

**Empfehlung für den Bau.** Die Elektrik zuerst mit der mitgelieferten
LinuxCNC-Oberfläche AXIS und einer von Hand geprüften Konfiguration in Betrieb
nehmen. Läuft die Maschine damit richtig, sind spätere Fehler eindeutig der
Software zuzuordnen. Die gemessenen Werte (Richtung, Maßstab, Zeiten) gehen dann
ins Profil.

### O. Installation, Betrieb, Update

**Behebt** B-47, B-48, B-49, Teile von B-65 · **Paket** LP-15 · **Nachweis** P14,
Paketprüfung

So sah der Entwurf aus. Umgesetzt ist er mit LP-15, siehe
[ADR-0033](../adr/ADR-0033-ubuntu-2604-installation-bildschirm-update.md). Beim Bauen kam dazu oder anders:

- **Drei Konten** statt eines: Der Service, LinuxCNC und das Fenster laufen getrennt. Wer den Service übernimmt, hat damit
  nicht mehr den Rechner.
- **Ohne `greetd`.** systemd startet das Fenster selbst, und nach einem Absturz ist es in Sekunden wieder da.
- **Das Fenster fotografiert den Bildschirm.** Die Seite kann „geladen“ melden, während nichts zu sehen ist (B-471).
- **Keine Sperre „Wartung“.** Gebaut wird neben der laufenden Version, so lange lässt sich die Maschine bedienen. Danach
  bittet das Update den Service zu enden, und er selbst entscheidet in einem Schritt, ob die Maschine aus ist.
- **Ein Stromausfall in der Probezeit** führt beim Einschalten zur alten Version zurück, nicht zur unbewährten.
- **Ubuntu aktualisiert nichts mehr von selbst** (B-470).
- **Ein USB-Stick** erscheint in einer eigenen Liste der Oberfläche, die Dateiauswahl des Browsers läge über „Stopp“.

**Plattform.** Ubuntu 26.04 bringt alles aus dem normalen Archiv mit:

| Baustein | Paket | Stand der Prüfung |
|---|---|---|
| LinuxCNC | `linuxcnc-uspace` 2.9.4 | im Einsatz geprüft |
| Echtzeitkernel | `linux-realtime` 7.0 | Paket vorhanden, nicht erprobt |
| Kiosk | `cage` 0.2.1 | mit der heutigen Oberfläche erprobt ([Bild](bilder/kiosk-wayland.jpg)), ohne Grafikkarte |
| Kioskfenster | `python3-pyside6.qtwebenginewidgets` 6.10 | erprobt, rund 30 Zeilen Code |
| Anmeldung ohne Bediener | `greetd` 0.10.3 | Paket vorhanden, nicht erprobt |

X11, GNOME, Chromium-Snap, `unclutter` und die Gruppe `realtime` entfallen.

**Lehre aus dem Prototyp:** `cage` 0.2.1 stürzt ab, wenn ein Programm selbst
Vollbild anfordert. Das Kioskfenster darf das also nicht tun, `cage` macht es von
allein.

**Ordner**

| Ort | Inhalt | Gehört |
|---|---|---|
| `/opt/xoriancnc/<Version>/` | Programm, je Version ein Ordner, `current` zeigt auf die aktive | root |
| `/etc/xoriancnc/` | Freigabe fürs LAN, eigene HAL-Zeilen | root |
| `/var/lib/xoriancnc/` | Profile, Nullpunkte, Werkzeuge, Programme, Protokoll | Dienst |

**Update**

1. Die Maschine muss aus sein. Der Service sperrt danach jede Bedienung („Wartung“).
2. Sicherung aller Daten.
3. Die neue Version entsteht in ihrem eigenen Ordner. Scheitert das, hat sich
   nichts geändert.
4. Unmittelbar vor dem Umschalten wird noch einmal geprüft, dass die Maschine aus
   ist.
5. `current` wird umgestellt, der Dienst startet, Health muss innerhalb von 60 s
   „bereit“ melden. Sonst stellt das Skript die alte Version wieder her.

**Sicherung.** Ein Befehl und ein Knopf in der Oberfläche packen den Datenordner in
eine Datei. Zurückspielen geht nur bei ausgeschalteter Maschine und zeigt vorher,
was sich ändert.

### P. Tests und CI

**Behebt** B-58, B-59, B-60, B-61 · **Paket** LP-1, danach jedes Paket

| Ebene | Womit | Prüft |
|---|---|---|
| Rechenwege | Unit-Tests | Formeln, Zustandsmodell, Prüfregeln, Generator |
| Verhalten | echtes LinuxCNC im Simulator, Taster und Karte im HAL nachgebildet | jede Zusage aus diesem Konzept |
| Oberfläche | Browser gegen den Simulator | Rahmen, Dialoge, Tastatur, große Programme |
| Wert der Tests | `mutanten.py` aus dem Prüfbericht | mindestens 38 von 42 absichtlichen Fehlern fallen auf |
| Maschine | Mensch mit Checkliste | alles, was Strom, Mechanik und Bremswege betrifft |

- **Stellvertreter behalten nur eine Aufgabe:** Fehler einspeisen. Wie sich
  LinuxCNC verhält, kommt aus aufgezeichneten echten Statusfolgen.
- **Übersprungene Integrationstests sind ein Fehler.** Den Wächter und den Entwurf
  der CI gibt es im Prüfbericht (Abschnitt 8.5).
- **Schemata haben eine Quelle.** `docs/api/` wird beim Bauen kopiert, ein Test
  vergleicht.
- **Die Prototypen werden zu Integrationstests.** Welcher in welches Paket gehört,
  steht in Abschnitt 7.

### Q. Schnittstelle für KI-Agenten

**Wunsch des Betreibers vom 26.12.2026** · **Paket** LP-16 · **Entscheidung** E13

Ein Mensch sagt „fräse dieses Bauteil aus Fusion", und ein KI-Agent bereitet alles so vor, dass er nur noch
spannen, prüfen und starten muss.

| Schritt | Wer | Womit |
|---|---|---|
| Verfahrwege, Drehzahlen und Werkzeuge der Maschine lesen | Agent | Profil und Werkzeugtabelle über den Service |
| Fräsbahnen und G-Code erzeugen | Agent | Fusion, mit Vorlage und Postprozessor für diese Maschine |
| Hochladen, Vorschau und Prüfung lesen, Fehler beheben | Agent | Programmablage, Vorschau und Startprüfung |
| Rohteil, Spannlage, Nullpunkt und Werkzeuge beschreiben | Agent | **neu:** Auftragsblatt |
| Rohteil spannen, Werkzeuge einsetzen und messen, Nullpunkt setzen | **Mensch** | Bildschirm der Maschine, Schritt für Schritt nach dem Auftragsblatt |
| Bahn ansehen und starten | **Mensch** | Startdialog, wie bei jedem Programm |

SAFETY: Der Agent bereitet vor, er fährt nie. Er kann keine Achse bewegen, keinen Nullpunkt setzen, kein Werkzeug
bestätigen und nichts starten. Das prüft der Service, nicht der Agent. Was die Software nicht sieht, sieht auch er
nicht: Spannmittel, Rohteil und das Werkzeug, das wirklich steckt. Ein falscher Vorschub oder eine Bahn durch den
Schraubstock fällt in keiner Prüfung auf. Das erste Teil läuft deshalb als Luftlauf, und der Bildschirm zeigt, dass
ein Agent den Auftrag vorbereitet hat.

**Was es schon gibt.** Einen maschinenlesbaren Vertrag, die Vorschau eines Entwurfs ohne Speichern, die Startprüfung
mit Befunden je Zeile und die Sperre für gefährlichen G-Code beim Hochladen.

**Was fehlt:**

1. Eine dritte Rolle „Vorbereiten" zwischen Beobachten und Bedienen, mit eigenem Kennwort und zuerst ausgeschaltet. Sie
   liest, lädt unter neuem Namen hoch und schlägt Aufträge vor. Überschreiben und löschen kann sie nichts.
2. Ein kleiner MCP-Server (*Model Context Protocol*, die übliche Verbindung zwischen KI-Agenten und Programmen) mit
   wenigen Werkzeugen: Maschine beschreiben, Werkzeuge lesen, Programm prüfen, Programm hochladen, Auftrag vorschlagen.
3. Der Auftrag als eigenes Dokument im Vertrag: Programm mit Prüfsumme, Rohteil, Spannlage, Nullpunkt, verlangte
   Werkzeuge. Die Oberfläche führt danach durch das Einrichten.
4. Eine Prüfung für einen gedachten Nullpunkt. Die heutige Startprüfung rechnet mit dem, der gerade gilt.
5. Vorlage und Postprozessor für Fusion, die zu den Regeln der Startprüfung passen, belegt an Musterteilen.

**Fusion.** Autodesk bietet laut seiner Hilfe selbst MCP-Server an: einen
[auf dem eigenen Rechner](https://help.autodesk.com/view/ADSKMCP/ENU/?guid=ADSKMCP_FusionDesktopMcp_autodesk_fusion_mcp_server_html)
für das laufende Fusion und einen
[in der Cloud](https://www.autodesk.com/products/fusion-360/blog/fusion-compute-mcp/), der auch Fräsbahnen berechnet, als
öffentliche Vorschau und nur mit gültiger Lizenz. Gelesen sind davon bisher nur Auszüge einer Suche. Offen ist, ob die
kostenlose persönliche Lizenz genügt und ob G-Code mit eigenem Postprozessor herauskommt. Klappt es nicht, bleibt
FreeCAD: Es ist frei, lässt sich mit Python steuern und schreibt G-Code für LinuxCNC.

**In drei Stufen:** A liest, lädt hoch und prüft, nur am Simulator. B bringt das Auftragsblatt und führt am Bildschirm
durch das Einrichten. C verbindet Fusion und fräst das erste echte Teil, frühestens nach F3.

---

## 6. Änderungen an Schnittstelle, Profil und Daten

Nach `AGENTS.md` wird zuerst der Vertrag in `docs/api/` geändert, dann der Code.
Service und Oberfläche werden immer zusammen ausgeliefert. Alte Felder werden
deshalb ersetzt, nicht mitgeschleppt. Die Nachrichtenversion steigt auf 2.

### 6.1 Schnittstelle

**Status**

| Feld | Inhalt | Ersetzt | Paket |
|---|---|---|---|
| `activity` | Zustand aus 4.4 | `busy` und das Raten in `program.state` | LP-3 |
| `program.state` | `none`, `loaded`, `active`, `finished`, `aborted`, `failed` | bisherige Werte | LP-3 |
| `program.checksum`, `program.loaded_at` | Laufkopie | – | LP-4 |
| `release` | Lebenszeichen, Karte, Antriebe, Not-Aus-Kette, je ja oder nein | – | LP-2, LP-9 |
| `link.linuxcnc` | `starting`, `connected`, `failed`, dazu die Ursache | fest eingetragenes „connected“ | LP-2 |
| `invalid` | Namen der Felder, die gerade nicht lesbar sind | – | LP-5 |
| `sent_at` | Zeitpunkt der Messung | – | LP-5 |
| `wcs` | alle neun Systeme bis `g59.3` | sechs | LP-5 |
| `pending` | worauf die Maschine wartet, beim Werkzeugwechsel mit Nummer, Bezeichnung und seit wann | Ereignisse mit `requires_ack`, `tool_change_request` | LP-5 |
| `tool_table_checksum` | Kennung der geltenden Werkzeugtabelle | Ereignis `tool_table_changed` | LP-5 |
| `z_lock` | Z wird gerade festgehalten, mit seiner wirklichen Lage und dem Werkzeug, mit dem das Programm rechnet | `program.dry_run` | LP-12 |
| `program.mode` | Laufart des jetzigen oder letzten Laufs | – | LP-12 |
| `setup`, `parking`, `commissioning` | Einrichtbetrieb mit gefahrenem Weg, Parkstelle aus dem Profil, Stand der Inbetriebnahme | – | LP-13 |

**Kommandos**

| Kommando | Änderung | Paket |
|---|---|---|
| `control.restart` | neu, startet LinuxCNC nach einem Ausfall | LP-2 |
| `machine.park_and_disable` | neu, fährt Z auf die Parkposition und schaltet dann ab | LP-13 |
| `axis.leave_limit` | neu, fährt eine Achse langsam von ihrem Endschalter weg | LP-9 |
| `program.check` | neu, liefert Prüfergebnis und `check_id`, seit LP-12 für die Laufart `mode` | LP-4, LP-12 |
| `program.start` | verlangt `check_id` und `mode` (`normal`, `z_locked` oder `safe_approach`) statt `dry_run` | LP-4, LP-12 |
| `tool_change.confirm` | neu, mit Werkzeugnummer, ersetzt `event.ack` bei `M6` | LP-6 |
| `wcs.zero_axis` | nennt sein Nullpunktsystem und nimmt eine Zahl | LP-10 |
| `wcs.history.get`, `wcs.take_back` | neu, Verlauf der Nullpunkte und Zurücknehmen | LP-10 |
| `position.measure_from_here` | neu, misst eine Strecke ohne `G92` | LP-10 |
| `tool.set_in_spindle`, `tool.length_reference.set`, `tool.length_from_position` | neu | LP-10 |
| `tool.table.update` | nennt in `based_on`, von welcher Tabelle es ausgeht | LP-10 |
| `probe.edge`, `probe.surface`, `probe.corner_outside`, `probe.corner_inside`, `probe.bore`, `probe.tool_length`, `probe.calibrate_length`, `probe.calibrate_tip`, `probe.calibrate_toolsetter`, `probe.apply` | neu geschnitten | LP-11 |
| `setup.enter`, `setup.step`, `setup.leave` | neu | LP-13 |
| `commissioning.get`, `commissioning.begin`, `commissioning.answer`, `commissioning.skip`, `commissioning.discard`, `commissioning.end`, `spindle.try` | neu, die Inbetriebnahme | LP-13 |
| `program.forget_parts` | neu, der Service vergisst frühere Teile, die nicht mehr auf dem Tisch stehen | LP-14 |

**HTTP:** Programme und Entwürfe von Profilen haben eine Fassung (`ETag`). `PUT` ersetzt nur die, die der Absender nennt
(`If-Match`), sonst kommt `text_outdated` (LP-14).

**Ablehnungsgründe** sind eine geschlossene Liste im Vertrag. Neu: `not_available`,
`control_failed`, `stale_check`, `out_of_travel`, `wrong_tool`, `rotated_wcs`.

**Ereignisse:** `program_ended` mit Ergebnis und letzter Zeile, `message` mit
Schwere und Herkunft, `control_failed`, `deadman_stop`, `probe_result`.

### 6.2 Profil 2

Auszug, die Werte sind Beispiele:

```toml
profile_version = 2
machine_id = "uhpc-1"              # bleibt gleich, Nullpunkte und Werkzeuge hängen daran

[controller]
type = "mesa"
board = "7i76e"
ip = "192.168.1.121"

[safety.estop_feedback]
input = 0
contact = "normally_closed"        # Pflicht, ein Schließer wird abgelehnt

[axes.x]
travel_min_mm = 0.0
travel_max_mm = 400.0
max_velocity_mm_min = 3000.0
max_accel_mm_s2 = 300.0
holds_position_unpowered = false   # stromlos geht die Referenz verloren

[axes.x.drive]
type = "step_dir"
channel = 0
steps_per_mm = 800.0
reverse = false                    # Ergebnis der Drehrichtungsprüfung
pulse_ns = 2500                    # aus dem Datenblatt des Antriebs
pause_ns = 2500
dir_setup_ns = 5000
dir_hold_ns = 5000
fault = { input = 4, contact = "normally_closed" }

[axes.x.switches]
min  = { input = 1, contact = "normally_closed" }
max  = { input = 2, contact = "normally_closed" }
home = { input = 3, contact = "normally_closed" }

[spindle]
output = "analog"                  # an der 7i95: "step_dir"
rpm_max = 24000.0
at_speed = { input = 13, contact = "normally_open" }
```

**Es entfallen** `gpio`, `invert`, `step_gpio`, `dir_gpio`, `pwm_channel`,
`custom_hal`, `dry_run_z_lift_mm` und `diagnostics.simulated_io`.

**Umstellung.** Ein altes Profil wird als Entwurf übernommen. Alles, was es nicht
enthält, bleibt sichtbar offen. Ein Profil mit offenen Angaben startet nicht.

### 6.3 Daten

```text
/var/lib/xoriancnc/
├── profiles/uhpc-1/0007.toml        jeder Stand eine Datei, „active" zeigt auf einen
├── machines/uhpc-1/
│   ├── offsets.json                 Nullpunkte mit Zeit, Herkunft und altem Wert
│   ├── linuxcnc.var                 Parameterdatei von LinuxCNC
│   ├── tools.json
│   └── log/2026-12.jsonl            Protokoll
├── programs/
└── run/20261223-140211/             Laufordner: INI, HAL, Laufkopie des Programms
```

Laufordner werden nach 30 Tagen gelöscht, alles andere nur durch den Bediener.

### 6.4 Service und Maschinenprozess

Eine Verbindung über einen Unix-Socket, eine JSON-Zeile je Nachricht. Der
Vertrag steht in `docs/api/machine-process.schema.json`.

| Richtung | Nachricht | Wann |
|---|---|---|
| ← | `ready` mit INI-Name und Version | einmal nach dem Start |
| → | `command` mit Kennung und Absender | bei Bedarf |
| ← | `response` | im selben Takt |
| ← | `status` | alle 40 ms |
| ← | `event` | sofort |

Schließt der Service die Verbindung oder stirbt er, hält der Maschinenprozess an,
schaltet aus und beendet LinuxCNC.

### 6.5 Neue Architekturentscheidungen

| ADR | Inhalt | Verhältnis zu bestehenden | Paket |
|---|---|---|---|
| 0023 | Maschinenprozess als DISPLAY-Programm | ergänzt 0001, löst 0009 ab | LP-2 |
| 0024 | Freigabekette im HAL | ergänzt 0015 | LP-2 |
| 0025 | Zustandsmodell `activity` | löst 0011 ab, ändert 0010 | LP-3 |
| 0026 | Vorschauprozess, Laufkopie, Startprüfung | ergänzt 0006 und 0013 | LP-4 |
| 0027 | Werkzeugwechsel über HAL-Pins | ändert 0014 | LP-6 |
| 0028 | Rechte über Schlüssel, LAN nur Beobachten | löst 0021 ab | LP-8 |
| 0029 | Profil 2 mit Klemmen | ändert 0003, 0007 und 0015 | LP-9 |
| 0030 | Daten je Maschine | ändert 0014 und 0018 | LP-10 |
| 0031 | Antastzyklen mit absoluten Zielen | löst 0019 ab | LP-11 |
| 0032 | Probelauf mit Z-Sperre und „Sicher anfahren“ | löst 0020 ab | LP-12 |
| 0033 | Ubuntu 26.04, Wayland-Kiosk, Update | löst 0017 ab | LP-15 |
| 0034 | Status Feld für Feld, nachgelieferte Meldungen, Alter der Werte | ergänzt 0002, ändert 0014 und 0016 | LP-5 |
| 0035 | Fester Rahmen, ein „Stopp", Tastenreihen | ändert 0004, 0027 und 0034 | LP-7 |
| 0036 | Gestaltung nach dem Vorbild von CNC-Steuerungen | ergänzt 0035 | LP-7 |
| 0037 | Programme starten nur ohne Verschiebung | ändert 0026 | LP-8 |
| 0038 | KI-Agenten bereiten vor: Rolle, Auftrag, MCP-Server | ergänzt 0028 | LP-16 |
| 0039 | Zwei Motoren an einer Achse | ändert 0025 und 0029 | LP-17 |
| 0040 | Glasmaßstäbe: überwachen, dann regeln | ändert 0024 und 0029 | LP-18 |
| 0041 | Einrichtbetrieb für die erste Bewegung | ergänzt 0025 und 0035 | LP-13 |
| 0042 | Inbetriebnahme mit Nachweis statt Häkchen | ersetzt die Schrittfolge aus 0007 | LP-13 |
| 0043 | „Parken und ausschalten“ als Einstellung im Profil | ergänzt 0025 und 0029 | LP-13 |
| 0044 | Niemand überschreibt, was er nicht gesehen hat | ergänzt 0018 und 0026 | LP-14 |

**Neue Begriffe fürs Glossar:** Freigabekette (`release`), Lebenszeichen
(`heartbeat`), Tätigkeit (`activity`), Laufkopie (`run_copy`), Startprüfung
(`program_check`), Z-Sperre (`z_lock`), Einrichtbetrieb (`setup`), Öffner
(`normally_closed`), Schließer (`normally_open`).

---

## 7. Umsetzungsplan

### 7.1 Reihenfolge

Der Plan ersetzt Abschnitt 6 des Prüfberichts. Die Pakete heißen deshalb LP statt
AP. Jedes ist so geschnitten, dass ein Coding-Agent es allein umsetzen kann.

```text
 LP-0 Sperren (sofort, unabhängig)

 LP-1 Testfundament ─▶ LP-2 Maschinenprozess ─▶ LP-3 Zustand, Stopp ─┬─▶ LP-4 Vorschau, Start ─┐
                                                                     ├─▶ LP-5 Status ──────────┼─▶ F1
                                                                     └─▶ LP-6 Werkzeugwechsel ─┘
 LP-5 ─▶ LP-7 Bildschirm ─────┐
 LP-3 ─▶ LP-8 IT-Sicherheit ──┼─▶ F2
 LP-6 ─▶ LP-9 Mesa, Profil 2 ─┘
 LP-4 ─▶ LP-10 Daten ─▶ LP-11 Antasten ─┐
 LP-9 ─▶ LP-12 Probelauf ───────────────┼─▶ F3
 LP-9 ─▶ LP-13 Einrichten, Assistent ───┘
 LP-7 ─▶ LP-14 Editor ─────────┐
 LP-8 ─▶ LP-15 Installation ───┴─▶ F4

 Zusatzpakete, sie halten keine Stufe auf:
 LP-10 ─▶ LP-16 KI-Agenten bereiten vor
 LP-13 ─▶ LP-17 Zwei Motoren an einer Achse
 LP-13 ─▶ LP-18 Glasmaßstäbe an den Achsen
```

| Paket | Umfang | Behebt |
|---|---|---|
| LP-0 Sofort sperren | klein | entschärft B-01 bis B-06 |
| LP-1 Testfundament und CI | mittel | B-58, B-59, B-60, B-61 |
| LP-2 Maschinenprozess und Freigabekette | **groß** | B-09, B-13, B-23, B-24, B-50, B-55 |
| LP-3 Zustand, Kommandos, Totmann, Stopp | **groß** | B-03, B-07, B-11, B-12, B-14, B-18, B-20, B-22, B-25, B-27, B-28 |
| LP-4 Vorschau, Laufkopie, Startprüfung | mittel | B-36, B-38, B-62, B-71 bis B-93, Teile von B-11 und B-29 |
| LP-5 Status, Meldungen, Messwerte | mittel | B-10, B-33, B-34, B-42, B-94 bis B-103 |
| LP-6 Werkzeugwechsel | klein | B-15, B-16, B-104 bis B-106 |
| LP-7 Bildschirm und Bedienung | mittel | B-17, B-43, B-44, B-51, Teile von B-65, B-107 bis B-117 |
| LP-8 IT-Sicherheit | mittel | B-19, B-35, B-37, B-47, B-48, B-64, B-119 bis B-175, B-177 bis B-185 |
| LP-9 Profil 2 und Mesa-Generator | **groß** | B-08, B-21, B-26, B-46, B-52, B-54 |
| LP-10 Nullpunkte, Werkzeuge, Profilstände | mittel | B-29, B-30, B-31, B-41, B-57, B-63, B-118, B-176 |
| LP-11 Antasten und Werkzeuglänge | mittel | B-01 (Abheben), B-02, B-04, B-05, B-06, B-32, B-56, B-359 bis B-380 |
| LP-12 Probelauf mit Z-Sperre, „Sicher anfahren“ | mittel | B-01, B-18, B-22, baut die in LP-3 entfernte Funktion neu, B-381 bis B-402 |
| LP-13 Einrichtbetrieb und Assistent | mittel | B-45, B-53, B-403 bis B-450 |
| LP-14 Editor und Expertenmodus | klein | B-39, B-40, B-451 bis B-469 |
| LP-15 Installation, Kiosk, Update, Sicherung | **groß** | B-49, B-65, B-470 bis B-472 |
| LP-16 Schnittstelle für KI-Agenten | mittel | Wunsch vom 26.12.2026 (Abschnitt 5 Q) |
| LP-17 Zwei Motoren an einer Achse | mittel | Wunsch vom 30.12.2026 |
| LP-18 Glasmaßstäbe an den Achsen | mittel | Wunsch vom 30.12.2026 |

**Regeln für jedes Paket**

- Zuerst ADR und Vertrag, dann ein Test, der heute scheitert, dann der Code.
- Kein Test wird je übersprungen. Ab LP-2 ist ein Paket erst fertig, wenn alle
  Integrationstests grün sind, die es betrifft. Rot bleibt nur, was ein späteres
  Paket behebt, und das steht dabei.
- Große Pakete werden in mehrere Pull Requests geteilt, höchstens ein Schritt je
  Pull Request.
- Änderungen an einem Sicherheitsweg liest ein Mensch, bevor sie auf `main`
  kommen.
- Nach jeder Etappe prüft ein Agent nach, der nicht daran mitgeschrieben hat.

**Stand der Umsetzung**

| Paket | Stand | Was dabei herauskam |
|---|---|---|
| LP-0 | umgesetzt am 23.12.2026 | Der Service nennt gesperrte Funktionen im Statusfeld `unavailable_functions`. LP-11 und LP-12 haben den jeweiligen Eintrag entfernt, und mit dem letzten das Feld |
| LP-1 | umgesetzt am 23.12.2026 | Die Tests bemerken 38 statt 21 der 42 absichtlichen Fehler, die übrigen vier liegen in Code, den LP-3, LP-6 und LP-11 ersetzen |
| LP-2 | umgesetzt am 23.12.2026 | P01, P02 und P06 sind Integrationstests und bestehen, ebenso Meilenstein 2 und 9. Zwei Fehler der Prototypen fielen dabei auf. Zwei unabhängige Gegenprüfungen fanden danach weitere Lücken, alle sind behoben oder unten einem Paket zugeordnet. B-13 kam aus LP-3 dazu |
| LP-3 | umgesetzt am 24.12.2026 | P03, P04 und P10 sind Integrationstests und bestehen, ebenso alle Meilensteine. B-15 und B-16 kamen aus LP-6 dazu, B-29 zum größten Teil aus LP-10. Zwei unabhängige Gegenprüfungen fanden vier Fahrfehler, die auch auf `main` stecken (B-67 bis B-70). Alle Funde sind behoben oder unten einem Paket zugeordnet |
| LP-4 | umgesetzt am 24.12.2026 | P11 und P15 sind Integrationstests und bestehen. Ein Start mit veralteter Prüfung wird abgelehnt, der Fortschritt einer zwölffachen Schleife steigt gleichmäßig. B-44 kam aus LP-7 dazu, die Sperre für gefährlichen G-Code aus LP-8. Dabei und bei drei unabhängigen Gegenprüfungen fielen 23 weitere Fehler auf, die auch auf `main` stecken (B-71 bis B-93). Drei Runden mit je zwei Nachprüfern fanden in den Korrekturen noch Lücken und vier neue Fahrfehler, eine eigene Zufallsreihe einen weiteren. Alle Funde sind behoben oder unten einem Paket zugeordnet. Die Sperre für gefährlichen G-Code (B-73) hat nur eigene Tests, kein Unabhängiger hat sie angesehen |
| LP-5 | umgesetzt am 25.12.2026 | Im Browser am LinuxCNC-Simulator nachgestellt: Netz weg im Jog, hängender und abgeschossener Service, jedes Statusfeld einzeln unlesbar, Werkzeugwechsel mit 28 Meldungen und neu geladener Seite. Zwei unabhängige Gegenprüfungen fanden 25 Mängel, darunter drei gefährliche: Ein gehaltener Jog fuhr an einer trägen Leitung bis 1,9 s weiter (B-97), ein Druck auf „Stopp“ traf nach dem Verschwinden der Tafel den Knopf darunter, ein Doppelklick bestätigte zwei Werkzeugwechsel (B-96). Nebenbei fiel auf, dass die Stopp-Leiter aus LP-3 eine schwere Maschine mitten im Bremsen ausschaltete (B-94). Drei Nachprüfer fanden in den Korrekturen noch 40 Mängel, im letzten Durchgang sieben und davon keinen gefährlichen. Danach fand ein Skript, das zufällig drückt, noch einen: Blitzte die Tafel nur kurz auf, startete ein später Finger einen Jog. Die gefährlichsten der Nachprüfer: Im LAN gaben zwei Geräte ihren Kommandos dieselben Kennungen, und ein nachgeholter Stopp galt als erledigt. Verschwand nach der Tafel auch der Hinweis, schaltete der nächste Druck die Maschine wieder ein. Drei weitere stecken auch auf `main` (B-99 bis B-101). Alles ist behoben oder unten einem Paket zugeordnet |
| LP-6 | umgesetzt am 25.12.2026 | P05 ist ein Integrationstest und besteht, ebenso Meilenstein 5. Bestätigt wird durch Halten mit einem einzelnen Finger, geprüft im Browser am LinuxCNC-Simulator auf acht Bildschirmgrößen, mit Maus, Fingern, Handballen, hängender Seite und langsamer Leitung. Zwei unabhängige Gegenprüfungen fanden drei gefährliche Fehler: Nach einem abgebrochenen Wechsel fuhr das nächste Programm mit dem falschen Werkzeug (B-104), Z fuhr nach `G40` schräg in die fertige Kontur (B-105), und ein Druck auf „Programm stoppen“ ging verloren, wenn der Dialog gerade verschwand (B-106). Die Nachprüfung fand in den Korrekturen wieder drei gefährliche: Das „Stopp“, das danach noch wirkte, war unsichtbar und brach Programme ab, unter einem offenen Dialog wirkte es nicht, und wer einfach weiter hielt, bestätigte auch den nächsten Wechsel. Beim eigenen Nachmessen fiel noch auf, dass ein Finger beim Loslassen drückte, was inzwischen darunterlag. Der letzte Durchgang fand noch einen: Stand `G49` im selben Satz wie `G40`, hielt die neue Prüfung das Werkzeug für herausgefahren und sagte nichts. Seitdem schweigt sie nie, sie unterscheidet nur noch zwischen Frage und Hinweis. In 1622 ausgewürfelten Programmen blieb von 1947 schrägen Fahrten im Material, deren Satz weder X noch Y nennt, keine ungenannt, 35 kamen nur als Hinweis. Ein unabhängiger Prüfer fand danach nichts Gefährliches mehr. Alles ist behoben oder unten einem Paket zugeordnet |
| LP-7 | umgesetzt am 25.12.2026 | Der Bildschirm ist neu aufgeteilt und gestaltet (ADR-0035, ADR-0036). „Stopp“ ist auf acht Bildschirmgrößen in jeder Ansicht, jedem Zustand und neben jedem Dialog ganz zu sehen und zu treffen, gemessen im echten Browser. Die Fallen a und c aus dem Prüfbericht lösen nichts mehr aus, 1 MiB G-Code steht in unter einer Sekunde da. Neu sind Tests im Browser, auch am echten LinuxCNC, und eine Liste absichtlicher Fehler für die Oberfläche. Zwei unabhängige Gegenprüfungen fanden 32 Mängel, die gefährlichsten: Ein Wischen über den Regler stellte den Vorschub auf 190 % (B-109). Eine Achse auf ihrem Referenzschalter fuhr andersherum los als angekündigt (B-107). „Spindel aus“ stand da, während sie noch auslief. Zum „Fortsetzen“ genügte ein Antippen. Neun gefährliche Fehler, die ein Prüfer selbst einbaute, bemerkte kein Test. Zwei frische Nachprüfer fanden danach noch 33 Mängel, elf davon gefährlich. Der größte steckt in jedem LinuxCNC: Es nimmt auf Port 5005 aus dem Netz Kommandos an, ohne PIN und am Service vorbei (B-111). F7 neben F6 ließ den Browser eine Frage stellen, und kein Druck auf „Stopp“ kam mehr an (B-112). Löste ein Referenzschalter erst unterwegs aus, fuhr seine Achse 800 mm verkehrt herum. Im Streifen unter „Stopp“ traf ein Finger „Zeile ausführen“. Ein dritter Nachprüfer fand in den Korrekturen daran noch neun Mängel, vier davon gefährlich: Die Aufsicht über die Referenzfahrt sah in zweien ihrer Abschnitte nicht hin, Strg+Umschalt+C legte weiter etwas über „Stopp“, und die Rückfrage vergaß einen wackelnden Schalter, sobald kurz etwas anderes lief. Dazu zwei alte: LinuxCNC glaubt einem losen Referenzschalter, und die Achse steht ganz woanders als angezeigt (B-116). Und nach einem Not-Aus mitten in der Referenzfahrt ließ sich die Maschine nicht wieder einschalten (B-117). Alles ist behoben oder unten einem Paket zugeordnet |
| LP-8 | umgesetzt am 26.12.2026 | Bedienen geht nur noch mit dem Zugangsschlüssel des Rechners, aus dem Netz lässt sich nur noch zusehen (E10, ADR-0028). Die Angriffe aus dem Prüfbericht scheitern alle, nachgestellt mit denselben Skripten. Zwei unabhängige Code-Prüfungen fanden 34 Mängel, die gefährlichsten: Ein alter Link im selben Fenster, eine volle Platte, ein ungültiges Profil oder ein gestörtes Netz nahmen der Maschine den Bildschirm und damit „Stopp“. Ein Gerät im Netz zeigte vor der Anmeldung ein „Stopp“, das nichts bewirkte. Ein Update fragte nur einmal, ob die Maschine ruht, baute dann minutenlang und startete den Service neu, auch wenn inzwischen eine Achse fuhr. B-47 und B-48 kamen deshalb aus LP-15 dazu. Ein dritter Prüfer spielte das neue Wiki am Simulator nach und fand Anleitungen, nach denen das Werkzeug ins Werkstück gefahren wäre, dazu fünf Fehler der Steuerung (B-119 bis B-123), vier davon auch auf `main`. Zwei frische Prüfer sahen danach die Korrekturen durch und fanden noch 28 Mängel, acht davon gefährlich, zum Beispiel: Nach einem Neustart fuhr das Programm vom Vortag um die ganze Werkzeuglänge zu tief, ohne Rückfrage. Nach einer gescheiterten Installation sprangen Nullpunkte und Werkzeuge auf einen alten Stand zurück. Einen hängenden Service beendete niemand, eine Achse fuhr 45 s weiter. 21 Fehler, die sie selbst einbauten, bemerkte kein Test. Seitdem laufen Installation und Update im Test wirklich, auf einem nachgebauten Rechner, dem an jeder Stelle der Strom ausfällt. Ein letzter Blick zweier weiterer Prüfer fand noch 16 Mängel, elf davon gefährlich, zum Beispiel: Nach einem „Stopp“ blieb eine Verschiebung stehen, und der nächste Start fuhr zu tief (B-124). Ein `G92` am Anfang des Programms schaltete die Prüfung der Werkzeuglängen ab. Ein Stromausfall kurz nach dem Holen einer neuen Fassung, ein neuer Name für den Rechner oder eine eingefrorene Seite nahmen der Maschine den Bildschirm (B-126, B-127). Danach sahen dieselben beiden noch einmal nach und fanden elf weitere Lücken, neun davon gefährlich, die meisten in den Korrekturen davor: Ein Programm kann nicht nur eine Verschiebung stehen lassen, sondern auch Nullpunkt, Drehung und feste Stellen (B-128 bis B-130), und nahm das Update einen halben Stand zurück, stand auch das noch nicht auf der Platte. Seitdem merkt sich der Service, was der Bediener selbst gesetzt oder bestätigt hat, und fragt nach allem anderen. Beim nächsten Nachsehen fanden sie noch 15 Mängel, neun davon gefährlich: Fünf übersah die Startprüfung, weil sie jeden Nullpunkt einzeln verfolgte. „Z auf 0 setzen“ rechnete mit der Länge eines anderen Werkzeugs (B-135 bis B-141). Seitdem liest sie das Programm zweimal, vom wirklichen Stand aus und von dem, den der Bediener kennt, und fragt, sobald sich die Wege trennen. Eine Zufallsreihe am echten LinuxCNC, in der ein Bediener nullt, Systeme wählt, tippt, stoppt und startet, fand in rund 3000 Prüfungen noch einen stillen Fall: Solange eine Verschiebung gilt, kann dieselbe Zahl eine andere Stelle meinen. Auch der ist behoben, danach fand sie keinen mehr. Beim vierten Nachsehen fanden die beiden noch 13 Mängel, vier davon gefährlich, aber selten: Nach einem abgebrochenen Werkzeugwechsel ließ sich Z mit der Länge des alten Werkzeugs nullen, getipptes `G52` machte einen verstellten Nullpunkt bekannt, und zwei Auswege nach einem Stromausfall oder Kopieren nahmen der Maschine den Bildschirm (B-143 bis B-147). Beim fünften Nachsehen waren es noch zehn, vier davon gefährlich, alle in den Korrekturen davor: `G52` in zwei Schraubstöcken, Nullen im einen, während im anderen noch eine Verschiebung galt, und ein Ausweg der Anleitung, der die alte Fassung holte. Seitdem ist das Gedächtnis der Nullpunkte neu gefasst: Jedes Kommando kündigt vorher an, was der Bediener damit setzt. Ein Modell dessen, was er meint, prüft es mit Hunderttausenden zufälliger Folgen und fand weitere stille Lücken, bevor es jemand anders tat (B-148 bis B-150). Beim sechsten Nachsehen waren es noch acht, zwei davon gefährlich: Im Gedächtnis zählte ein Kommando schon beim Absenden, auch wenn LinuxCNC es ablehnte oder ein „Stopp“ es abbrach. Seitdem zählt es erst, wenn es ausgeführt ist. Das Modell folgt jetzt auch jedem Rat des Dialogs, und es fand dabei selbst noch zwei seltene stille Fälle (B-151 bis B-155). Beim siebten Nachsehen waren es noch neun, vier davon gefährlich, zwei hatte erst die Korrektur davor mitgebracht: Die Vorschau hielt jeden Wechsel des Koordinatensystems für eine eigene Verschiebung des Programms, und das Zurücknehmen von `G92` galt zu oft als Ende einer Messung. Ein leeres Skript nach einem Stromausfall hielt jede Maschine für ruhend (B-156 bis B-158). Beim achten Nachsehen waren es noch 14, drei davon gefährlich, alle drei im Gedächtnis der Nullpunkte: Wieder fand der Prüfer Wege an einer Regel vorbei, die erraten wollte, was der Bediener mit einem getippten `G52` oder `G92` meint. Seitdem rät der Service nicht mehr. Nach jeder getippten Verschiebung fragt der Dialog einmal, und das Modell liest jeden seiner Sätze nach (B-159, B-160). Beim neunten Nachsehen waren es noch fünf, zwei davon gefährlich, beide im Gedächtnis: `G92.1` nach dem Messen nahm auch ein `G52` mit, das der Bediener noch in keinem Dialog bestätigt hatte. Und räumte ein Programm am Ende auf, galt das Aufgeräumte als gesehen. Seitdem zählt nur, womit ein bestätigtes Programm wirklich fuhr, je Koordinatensystem und je Achse, und alles Eingegebene bleibt bis dahin vermerkt. Das Modell hatte beides übersehen, weil es dieselbe Regel benutzte wie der Service. Jetzt denken darin zwölf Bediener verschieden (B-161 bis B-164). Beim zehnten Nachsehen waren es noch sieben, drei davon gefährlich, alle in der Regel selbst: Was in einem Zug getippt war, galt als eins. Fuhr ein Programm in einem Koordinatensystem nur hoch oder parkte dort, galt es als gesehen. Und wer dieselbe Zeile noch einmal tippte, erfuhr nicht, dass sie nichts mehr verschiebt. Seitdem macht die Regel keine Ausnahme mehr: Jede getippte Verschiebung ist einmal eine Frage, und gesehen hat der Bediener nur, was gefräst wurde. Im Modell denken jetzt 24 Bediener verschieden (B-165 bis B-168). Beim Umbau fiel noch ein vierter gefährlicher Fall auf: Auch was der Bediener nach einem Blick auf die Maschine gestoppt hatte, galt als gesehen (B-169). Beim elften Nachsehen waren es noch sieben, vier davon gefährlich, und wieder steckten alle vier in der Regel selbst: Eine nur in einer Achse zurückgenommene Verschiebung blieb in der anderen stehen, ein Knopf schloss die Frage nach einer getippten, wer nach einem Programm aufräumte, wurde nicht gefragt, und eine Zeile mit `G10 L2` bedeutet an anderen Steuerungen etwas anderes. Dazu fragte der Dialog an einem Tag mit `G52` vor fast jedem Start. Seitdem gilt eine einfachere Regel: Mit einer Verschiebung von vorher startet kein Programm mehr, und was jemand in MDI an Nullpunkten eingibt, fragt immer einmal (B-170 bis B-175, ADR-0037). Das Modell ist dafür neu geschrieben und fand selbst noch eine Lücke bei der Wahl des Koordinatensystems (B-177). Beim zwölften Nachsehen hielt die neue Regel. Zwei gefährliche Lücken lagen daneben: Ein Programm kann auch selbst nullen, und ein Rat des Dialogs setzte den falschen Nullpunkt, wenn zwei fraglich waren (B-178 bis B-182). Das dreizehnte Nachsehen galt nur noch diesen Korrekturen und fand zwei Fälle, die sie nicht erfassten: Antasten mit `G92` und eine Verschiebung ganz am Ende (B-183 bis B-185). Alles ist behoben oder unten einem Paket zugeordnet. **Ein unabhängiger Angriffstest fehlt:** Den Agenten, der ihn machen sollte, hielt eine Schutzregel seines Anbieters an |
| LP-9 | umgesetzt am 29.12.2026 | Allgemein statt für eine bestimmte Fräse, so hat es der Betreiber entschieden: Karte, Kontakte, Schalter und Spindel sind Angaben im Profil. P13 ist ein Integrationstest und besteht mit allen drei Karten, dazu Referenzfahrt, Spindel, Wegfahren vom Endschalter und Warnungen, die einzeln zu bestätigen sind. Der unveränderte Kartentreiber von LinuxCNC lädt die erzeugte Verdrahtung und fährt damit. Nachgebildet ist nur die Karte am anderen Ende des Netzwerkkabels, **mit einer echten hat noch niemand gesprochen**. Zwei unabhängige Gegenprüfungen fanden 20 Mängel, elf davon gefährlich. Vom Endschalter wegfahren ging nur vor der ersten Referenzfahrt, hinter einem gemeinsamen Eingang fuhr vielleicht die falsche Achse (B-190 bis B-193). Im Expertenmodus wurde aus einem Kartenprofil still eines für den Simulator (B-194). Der Vorschub begann, während die Spindel noch umkehrte oder hochlief (B-196, B-197), und nach `M49` bremste die Freigabekette nicht mehr (B-198). Der zweite Prüfer schrieb dafür die Karte, gegen die der echte Treiber seitdem in der CI läuft. Zwei frische Nachprüfer fanden danach noch 21 Mängel, fünf davon gefährlich. Der größte steckte in einer Korrektur der ersten Runde: Nach „Stopp“ in einem langen Programm lief die Spindel weiter (B-207). „Alle Achsen“ ein zweites Mal von Hand behielt still alte Stellen (B-210), ein „Stopp“ gleich nach dem Wegfahren ließ den Endschalter unbeachtet (B-211), und fehlte nach einem Werkzeugwechsel das `M3`, fragte niemand (B-213). Zwei weitere frische Prüfer fanden danach noch 20, zwei davon gefährlich, wieder in Korrekturen der Runde davor: Neben dem Teil schnitt ein stehender Fräser weiter ohne Rückfrage (B-224), und nach „Stopp“ startete `M3` die Spindel mit einer fremden Drehzahl (B-225). Eine vierte, kleine Runde sah nur diese Korrekturen an und fand auch darin noch gefährliche Lücken, zwei bei der Spindel (B-235, B-236) und zwei bei den Profilen (B-228, B-229). Statt sie einzeln zu schließen, sind beide Regeln jetzt einfacher: Bei stehender Spindel fragt der Startdialog nach jedem Vorschub zur Seite oder nach unten, und im Assistenten gehört jede Antwort fest zu einem Stand des Textes. Auch deren Nachprüfung fand noch vier gefährliche Lücken: ein stehender Fräser mit Radiuskorrektur in einer Schleife und eine alte Drehzahl nach `M73` (B-241, B-242), ein Entwurf mit den Werten von vor der Korrektur und ein „aktivieren“, das still verfiel (B-245, B-246). Seitdem vergleicht ein Test die Prüfung der Spindel an 800 zufälligen Programmen mit dem Interpreter von LinuxCNC. Eine weitere Nachprüfung fand noch drei: eine Drehzahl, die für zwei Werkzeuge zugleich galt (B-247), ein „aktivieren“, das etwas anderes aktivierte als das Geprüfte (B-251), und eine Ablehnung außer Sicht (B-252). Die letzte fand noch sehr seltene Wege zu einer fremden Drehzahl (B-260 bis B-262) und Meldungen, die nach dem Aktivieren in die Irre führten (B-256 bis B-258). Auch die fünfte fand noch vier gefährliche: Wer den Simulator nannte, bewegte vielleicht die echte Maschine (B-263), eine Absage verschwand durch ein anderes Fenster (B-265), nach einem getippten Unterprogramm stand die Spindel ohne ein Wort (B-268), und nach `M72` drehte ein Fräser verkehrt herum (B-269). Statt genauer sind auch diese Regeln jetzt streng: Ändert sich die Profildatei, entscheidet immer ein Mensch, und ein Werkzeugwechsel in einem Unterprogramm geht in MDI nicht. Die sechste fand noch einen Fehler, der jeden Tag vorkommt und nie aufgefallen war: Ein Tippfehler in MDI schaltet die Spindel aus, und niemand sagte es (B-270). Die Frage nach der Profildatei folgt seitdem einer einzigen, strengen Regel: Ist etwas anders oder nicht zu erkennen, bleibt die Steuerung aus (B-274, B-276). Die siebte fand noch zwei seltene Wege daran vorbei: einen Start ohne Terminal (B-278) und eine zweite Installation, die die eigene Datei vergaß (B-279). Bei der Spindel fand sie in den Korrekturen nichts mehr, wohl aber zwei Lücken, die es immer schon gab: In MDI galt jede Drehzahl, auch eine, die es an der Spindel nicht gibt (B-282) oder die durch einen Punkt tausendmal zu klein war (B-283). Danach fielen nur noch seltene Wege auf (B-287 bis B-290) und beim Ansehen der Bilder, dass der Schirm den Grund einer Ablehnung meist verschwieg (B-286). Alles ist behoben oder unten einem Paket zugeordnet |
| LP-10 | umgesetzt am 31.12.2026 | Nullpunkte, Werkzeuge und Bezugshöhe gehören jetzt zur Maschine und nicht mehr zum Profil (ADR-0030). Eine Kopie des Profils mit einer Änderung kostet nichts mehr. P09 ist ein Integrationstest und besteht, und `s_offs.py`, `s_profilstart.py` und `e_tt2.py` zeigen keinen verlorenen oder alten Wert mehr, auch nicht nach `kill -9` mitten im Programm. Jede Änderung an einem Nullpunkt steht mit ihrer Ursache im Verlauf und lässt sich zurücknehmen. Nullen nennt sein Koordinatensystem (B-176), und eine Werkzeuglänge rechnet der Service in Maschinenkoordinaten (B-41, B-118). Unabhängige Gegenprüfungen fanden danach weitere Mängel (B-296 bis B-358), gefährlich davon B-296 bis B-298, B-300, B-301, B-303, B-304, B-306, B-309, B-311, B-312, B-320, B-324, B-325, B-327 bis B-331, B-333, B-336 bis B-346 und B-349 bis B-355. Am schwersten wog die Rückfrage bei verschieden hohen Teilen. Dreimal erriet sie, was jemand meint, und dreimal fuhr das Werkzeug trotzdem still ins hohe Teil (B-297, B-306). Jetzt merkt sich der Service jede Stelle, an der gefräst oder genullt wurde, und prüft jede Fahrt des Programms gegen jede davon. Gemessen ist das an nachgebildeten Werkstätten mit zufälligen Teilen, Höhen und Programmen. Auf Werkbänken kam bei 7.945 Starts, 1.201 davon in ein bekanntes Teil, jedes Mal eine Frage. Stehen Teile dicht nebeneinander, blieb etwa jede zwanzigste solche Fahrt ohne Frage (90 von 1.950 und 43 von 784), fast immer weil niemand den Rand des Teils daneben kennt. Die Frage ist also eine Hilfe und kein Schutz. Auf einem großen Tisch kommt sie öfter umsonst. Alle Zahlen und was der Service nicht sehen kann, stehen in ADR-0030. Alles ist behoben oder unten einem Paket zugeordnet |
| LP-11 | umgesetzt am 31.12.2026 | Antasten ist neu gebaut (ADR-0031), am echten LinuxCNC gegen ein gedachtes Teil im Simulator und an der nachgebildeten Karte geprüft, **nie mit einem echten Taster**. P07 ist ein Integrationstest und besteht mit allen neun Abläufen: größte Abweichung unter 0,01 mm, ein „Stopp“ hält die Suche in weniger als 0,2 s an. Messen ändert keinen Nullpunkt, das tut erst ein eigener Knopf. Nebenbei fiel B-359 auf. Zwei unabhängige Prüfer, einer für Service und Echtzeitteil, einer für Bildschirm und Anleitungen, fanden danach B-360 bis B-375 und vier Lücken in den Tests. Ein dritter prüfte nur die Korrekturen und fand B-376 bis B-380 und noch einmal vier Lücken, alle behoben |
| LP-12 | umgesetzt am 01.01.2027 | Probelauf und „Sicher anfahren“ sind neu gebaut (ADR-0032). Im Probelauf hält der Echtzeitteil Z fest. P08 ist ein Integrationstest und besteht: Z bewegt sich um 0,000 mm, im Simulator, an allen drei nachgebildeten Karten und mit dem echten Kartentreiber. **An einer echten Maschine hat es noch niemand gesehen.** Zwei unabhängige Prüfer, einer für Service und Echtzeitteil, einer für Bildschirm und Anleitungen, fanden B-381 bis B-395 und fünf Lücken in den Tests. Die Sperre selbst hielt in jedem Versuch. Die Mängel lagen davor und danach, am gefährlichsten B-382: „Pause“ hielt den Weg zum Programm nicht an. Die Nachprüfung fand B-397 bis B-402, und B-397 steckte in der Korrektur von B-382: Kam die Pause beim letzten Bremsen, begann „Fortsetzen“ das Programm von selbst. Danach war Schluss mit Beispielen: Ein Test drückt „Pause“ jetzt in jedem Takt vor dem Programm, einer vergleicht 250 zufällige Programme Fahrt für Fahrt, und einer lässt Klötze entscheiden, was ganz oben getroffen wird. B-396 fiel beim Durchgehen des Abnahmeblatts auf, und auch das tut seitdem ein Test. Alles ist behoben, und damit ist keine Funktion mehr gesperrt |
| LP-13 | umgesetzt am 02.01.2027 | Die erste Bewegung einer Achse ist ein Schritt von höchstens 1 mm (ADR-0041), eine neue Maschine richtet man am Bildschirm ein, und neun Seiten verlangen an der Maschine echte Signale statt Häkchen (ADR-0042). „Parken und ausschalten“ ist eine Einstellung im Profil, für jede Fräse (ADR-0043, E7). P10 ist ein Integrationstest und besteht. Ein Test spielt jemanden ohne Codekenntnis: Er trägt ein, was im Schaltplan steht, und tut danach nur, was der Bildschirm sagt. Darunter laufen der echte Service und das echte LinuxCNC, nachgebildet ist die Maschine. Dort hängt der Not-Aus an der falschen Klemme, zwei Drähte sind vertauscht, eine Achse läuft verkehrt herum, eine fährt zu weit, und am Anfang verwechselt er die Enden von X. Nach knapp sechs Minuten steht alles richtig im Profil. **An einer echten Maschine hat es noch niemand gesehen.** Zwei unabhängige Prüfer fanden B-403 bis B-432. Am schwersten wog, dass mehrere Seiten grün wurden, ohne etwas zu beweisen: eine verkehrt laufende Achse (B-403), vertauschte Enden (B-405), ein angezweifelter Not-Aus (B-404). B-433 fiel beim Bau dieses Tests auf: In neueren Browsern war danach die ganze Anzeige leer. Ein dritter Prüfer sah die Korrekturen nach und fand B-434 bis B-450, wieder vor allem Nachweise, die keine waren: Ein Not-Aus bewies Endschalter und Drähte (B-434, B-438), und ein zweites Gerät konnte einschalten, kaum dass der letzte Schalter losgelassen war (B-435). Seine zufälligen Inbetriebnahmen laufen jetzt als Test mit. Alles ist behoben |
| LP-14 | umgesetzt am 02.01.2027 | Niemand überschreibt oder löscht mehr, was er nicht gesehen hat, und das prüft der Service selbst (ADR-0044). Die Fallen aus dem Prüfbericht (`fallen.js b`) laufen als Test am echten LinuxCNC mit und ändern keine Datei mehr. Der Editor hat Zeilennummern und eine Suche, auch für Profile. Er zeigt eine gesperrte Zeile und wo ein Programm zum ersten Mal schneidet, und ein Entwurf übersteht das Neuladen der Seite. Ein Knopf im Startdialog beendet Fragen nach Teilen, die längst vom Tisch sind (ADR-0030). Auf einem großen Tisch sinken die unnötigen damit von 85 auf 54 bei 960 Starts. Ein unabhängiger Prüfer fand B-457 bis B-465, ein zweiter sah die Korrekturen nach und fand B-466 bis B-469. Am schwersten wog beide Male der Knopf selbst: Der Dialog fragte nach dem Programm und nannte die Mitte dessen, was es gefräst hat. Hieß jedes Teil `1001.nc` (B-457), stand dort noch das Teil, an dem das zweite Programm weiterarbeitet (B-458), war aus einer Reihe nur das mittlere weg (B-466) oder stand eines gleich daneben (B-467), nahm auch ein aufmerksamer Bediener eine nötige Frage weg. Jetzt fragt er nach dem ganzen Bereich, in dem er danach nicht mehr warnt. 3.400 zufällige Wochen an einer nachgebildeten Werkbank, auch mit Reihen von Teilen, mit lauter gleichen Namen und mit zweiten Nullpunkten, spielen jemanden durch, der genau dort nachsieht. Ob etwas getroffen wird, entscheiden allein die Klötze, und keine nötige Frage blieb aus. Alles ist behoben |

Hinweise aus LP-1 für die nächsten Pakete:

- LinuxCNC startet in einem Container nur mit dem Recht `IPC_OWNER`. Der Auftrag
  „Umgebung, Modelle und Mesa-Karten" zeigt, ob die Umgebung taugt, und muss immer grün sein.
- Mit behobenem Start (B-23, B-24) bestehen Meilenstein 9 und 2 seit LP-2. Seit LP-3
  bestehen auch 4 und 5.
- `service/tests/hal/bench.py` führt kurze Skripte ohne den Service am echten
  LinuxCNC aus. Taster- und Kartenmodell liegen daneben. Das Kartenmodell startet
  mit den Vorgabewerten des Treibers: Fehlen im HAL die Pulszeiten, bricht
  LinuxCNC wie an der echten Karte die erste Fahrt ab (B-21, für LP-9).
- Wer geschützten Code ersetzt, passt `tools/mutation_check.py` an.
- Für LP-4: Der Interpreter der Vorschau liest Werkzeugdaten aus dem Speicher
  eines laufenden LinuxCNC. Fehlt es, stürzt der Prozess beim ersten `T` ab. Der
  getrennte Vorschauprozess muss diesen Fall als Fehlermeldung auffangen.

Hinweise aus LP-2 für die nächsten Pakete:

- **Ein verspäteter Takt darf nicht sofort nachgeholt werden.** Der Prototyp tat das.
  Zwei Wechsel in einer Millisekunde sieht der Echtzeitteil nicht: Das Lebenszeichen
  fiel aus, und die Maschine ließ sich nach einem Hänger nicht mehr einschalten.
- **Der HAL-Baustein `watchdog` überwacht nichts, solange er nicht scharf ist, und
  behält dabei seine Freigabe.** Das Handbuch behauptet das Gegenteil. Die Kette hat
  deshalb ein zusätzliches Tor, und nur eine ausgelöste Kette wird neu geschärft.
- **`motion.feed-inhibit` hält nur Programme an.** Einen Jog hält `motion.jog-stop`
  an, eine Referenzfahrt nichts von beidem. Die Prototypen maßen nur Programme.
- **systemd darf nur den Service selbst beenden** (`KillMode=process`). Sonst stirbt
  nach einem Absturz auch der Echtzeitteil, die Achsen enden ohne Rampe, und seine
  Ausgänge bleiben stehen, wie sie waren.
- LP-4: Eine Vorschau gibt es nur bei bereiter Steuerung. Ohne die Werkzeugdaten eines
  laufenden LinuxCNC stürzte der Service mit dem Interpreter ab.
- LP-5: Tausend leere Verbindungen verbrauchen alle Dateinummern des Service. Die
  Aufsicht übersteht das, neue Verbindungen und die Diagnose nicht. Die Zahl der
  Verbindungen je Gerät braucht eine Grenze.
- LP-5: Holt niemand die Meldungen von LinuxCNC ab, bleibt `milltask` stehen, sobald ihr
  Puffer voll ist, und die Steuerung fällt aus. Das Abholen darf also nie enden (B-33). Seit
  LP-4 hat der Puffer Platz für Tausende statt für 25.
- LP-9: `release.card` und `release.drives` melden `null`. Ihre Signale gehören als
  weitere Eingänge an das Tor in `core/machine/release_chain.py`.
- LP-9: Bei einer Mesa-Karte fragt der Service jeden Eingang mit einem eigenen
  `halcmd` ab. Der Maschinenprozess kann sie im Takt mitlesen.
- LP-10: Laufordner und Protokoll liegen noch unter `~/.xoriancnc/`, die Nullpunkte in
  `runtime/<Profil>/xoriancnc.var`.

Hinweise aus LP-3 für die nächsten Pakete:

- LP-4: Die Vorschau läuft weiter im Service und blockiert ihn. Die Achsen betrifft das
  nicht mehr, Anzeige und Antworten schon. LinuxCNC bindet seine Werkzeugdaten nur beim
  ersten Statusabruf eines Prozesses ein. Der Service holt das vor jeder Vorschau nach.
  Nach einem Neustart der Steuerung prüft sie trotzdem gegen die Werkzeuge des vorigen
  Laufs. Erst ein eigener Prozess je Vorschau behebt das.
- LP-4: LinuxCNC liest die Programmdatei bei jedem Start neu von der Platte. Die
  Laufkopie muss also schon beim Laden geöffnet werden.
- LP-4: Die Vorschau zeigt die Spitze des Werkzeugs. Die Startprüfung gegen den Verfahrweg
  braucht zusätzlich die Längenkorrektur, die beim Start gilt.
- LP-4: Steht eine Achse genau am Ende ihres Verfahrwegs, lehnt LinuxCNC durch Rundung
  manchmal eine Bewegung ab, die dort beginnt. Die Startprüfung muss Grenzfälle melden,
  nicht nur Überschreitungen.
- LP-5: Alle neun Nullpunktsysteme stehen schon im Vertrag und in der Auswahl. Ein
  Ereignis, das dem Vertrag widerspricht, beendet die Verteilung nicht mehr.
- LP-6: Der Werkzeugwechsel hängt schon an den HAL-Pins, jede Anforderung hat eine Nummer, und
  eine Bestätigung gilt nur für einen Wechsel. Der Dialog hat kein Tastenkürzel mehr (B-16).
  Es fehlen `TOOL_CHANGE_QUILL_UP` und `tool_change.confirm`.
- LP-10: LinuxCNC arbeitet mit einer Kopie der Nullpunkte im Speicher, der Service sichert
  sie laufend (`core/parameter_file.py`). Ein gesetzter Nullpunkt gilt damit sofort in der
  Vorschau und übersteht einen Absturz. Es fehlen Verlauf, Rücknahme und Rückfrage.
- LP-10: Eine Strecke messen geht ohne Rückfrage nur auf einem Umweg, in einem freien
  Koordinatensystem wie G59. Ein Knopf, der sich eine Stelle merkt und den Abstand dazu zeigt,
  ersparte ihn und jedes `G92`.
- LP-10: `G10 L1` ändert die Werkzeuglänge in LinuxCNC, die Oberfläche zeigt weiter die alte.
  Seit LP-8 fragt der Startdialog danach (B-132). Das Zurücklesen der Tabelle muss es auch zeigen.
- LP-11: Ein Ablauf im Maschinenprozess ist ein Generator in `operations.py`. Scheitert
  er, hält `_conduct` die Maschine an, das gilt auch für jeden neuen.

Hinweise aus LP-4 für die nächsten Pakete:

- **Der Interpreter hält Sperren, die `milltask` braucht.** Endet er mit der Sperre der
  Werkzeugdaten in der Hand, fällt nach 0,6 s die Steuerung aus. Der Prototyp P11 teilte sie
  mit der laufenden Steuerung und hätte beim Abbruch nach 15 s die Maschine anhalten können.
  Wer künftig etwas aus LinuxCNC in einem eigenen Prozess benutzt, muss ihn abschotten wie
  `core/preview/interpreter.py`.
- **Nachtrag zu LP-3:** Gibt ein Programm viele Meldungen am Stück aus, konnte die Steuerung
  beim Start ausfallen, im Versuch etwa jedes dreißigste Mal. LinuxCNC wartete auf Platz im
  Meldungspuffer, der Maschinenprozess auf die Antwort von LinuxCNC. Der Puffer ist jetzt
  500-mal so groß, und ein Test stellt den Augenblick gezielt her.
- LP-5: Fortschritt und Restzeit stehen im Status und sind `null`, wenn sie unbekannt sind.
- LP-5: Schreibt ein Programm selbst `G64` ohne `P`, rundet LinuxCNC jede Ecke, so weit es will. In
  vier Beispielprogrammen von LinuxCNC waren es im Versuch 0,3 bis 2 mm. Das steht nur in der
  Anleitung, die Startprüfung könnte es sagen.
- LP-6: Werkzeugwechsel zählen nicht zur Restzeit. Der Dialog kann sie aus der
  Werkzeugliste der Startprüfung ankündigen.
- LP-7: Der Startdialog verdeckt den Stopp-Knopf noch wie jeder Dialog, schließt sich aber,
  sobald ein Programm läuft. Mit der Tabulatortaste erreicht man die Knöpfe dahinter.
- LP-7: In „Ausführen" steht „Stopp" jetzt ganz oben und bewegt sich nicht mehr. Bei 1280×800
  ist er ohne Scrollen zu sehen, bei 1024×600 nicht: Positionsanzeige und Navigation nehmen
  zu viel Höhe, und bei 1280 px verdeckt die Navigation die Umschalter der Positionsanzeige.
- LP-7: Der Editor hält die Seite bei 100 000 Zeilen 1 s beim Öffnen und 0,2 bis 0,5 s je Taste
  an. Steht „Stopp" in jeder Ansicht, braucht er eine Größengrenze oder einen eigenen Aufbau.
- LP-8: Gefährlicher G-Code wird beim Prüfen, in der Vorschau und in MDI gesperrt
  (`core/unsafe_code.py`), hochladen lässt er sich noch. Befehle in Namen von
  Unterprogrammen (B-73) waren im Konzept nicht vorgesehen.
- **LinuxCNC führt Nullpunkt, Werkzeuglänge und modale G-Codes doppelt.** Der Status nennt,
  was ausgeführt ist, der Interpreter rechnet mit seinem eigenen Stand. Nach jedem Abbruch
  gehen beide auseinander (B-81). Wer im Maschinenprozess einen Ablauf abbricht (LP-6, LP-11,
  LP-12), verlässt sich auf den Abgleich in `core/machine/offsets.py`. Nach jedem Programm
  gelten `G21` und `G90`.
- **Was die Vorschau meldet, ist nur so gut wie das Modul `gcode`.** Es kennt die Achslage nur
  nach Geraden, weiß nichts von `M61` und beendet ein Programm bei `M99`. Der Vorschauprozess
  gleicht das aus und vergleicht seine Rechnung mit der des Interpreters. Für jeden Befehl, den
  ein Paket neu benutzt, gehört trotzdem ein Vergleich mit der gefahrenen Bahn in
  `tests/test_checked_path.py`.
- **LinuxCNC lässt Wege im Vorschub aus**, die beim Werkzeugwechsel, bei `M66`, `G38` und
  `G10 L0` noch warten (B-86). LP-6, LP-11 und LP-12 schreiben solche Befehle nie in den Satz
  einer Bewegung.
- **LinuxCNC nimmt mehr in das nächste Programm mit, als man denkt.** Was genau, steht in
  [`steuerung.md`](../service/steuerung.md) unter „Für Entwickler". Wer einen neuen Befehl
  zulässt, sieht zuerst nach, ob er dort hingehört.
- LP-5: Die Oberfläche zeigt nirgends, ob gerade `G20` oder `G91` gilt. In der MDI-Ansicht
  gehören die modalen G-Codes in die Anzeige, der Status nennt sie schon (`active_gcodes`).
- Idee für später: Der Maschinenprozess prüft im Lauf nur, ob die Achsen im geprüften Bereich
  bleiben. Er könnte die Lage auch mit der Bahn der Vorschau vergleichen und schon bei der
  ersten Abweichung halten.
- LP-5: Meldungen eines Programms sind auf zehn je Sekunde begrenzt, 32 offene Kommandos je
  Verbindung sind das Höchste. Beides ersetzt keine Grenze für die Zahl der Verbindungen.
- LP-10: Der Zeitpunkt, zu dem ein Nullpunkt gesetzt wurde, gilt nur bis zum Neustart der
  Steuerung und gehört in den Verlauf. Der Service kennt die Werkzeuglängen aus dem Speicher
  von LinuxCNC und damit auch `G10 L1`. Nur die Werkzeugtabelle in der Oberfläche zeigt weiter
  die alte Länge.
- LP-10: Ein nie erreichtes `G10` für ein anderes Nullpunktsystem, `G28.1` oder `G30.1` bleibt nach
  einem Stopp gespeichert. Seit LP-8 fragt der Startdialog danach (B-128). Der Verlauf muss solche
  Änderungen auch zeigen und zurücknehmen können.
- LP-10: Ist der Arbeitsspeicher voll, sichert LinuxCNC seine Nullpunkte nicht und merkt es
  nicht. Der Service lehnt dann jede Startprüfung ab und behält die letzte gute Fassung. Der
  Verlauf muss diesen Fall anzeigen.
- LP-11: Nach einem `G38` ist der Weg unbekannt. Die Startprüfung verlangt dafür eine
  Bestätigung, eigene Antastabläufe brauchen sie nicht.
- LP-14: „Prüfen" im Editor speichert nicht mehr, und vor dem Überschreiben einer fremden
  Änderung kommt eine Rückfrage. Es fehlt die Rückfrage beim Hochladen. Den Wechsel der Ansicht
  übersteht ein Entwurf seit LP-7. *Erledigt.*
- LP-15 (erledigt): Fehlt dem Browser WebGL, sagt die Vorschau das. Im neuen Fenster zeichnet sie auch ohne Grafikkarte. Mit
  einer echten hat es noch niemand gesehen.

Hinweise aus LP-5 für die nächsten Pakete:

- **Ein neues Statusfeld** kommt zuerst in den Vertrag, dann mit `add_field`
  (`core/status_fields.py`) in den Status. Nur so nimmt es bei einem Fehler kein anderes mit. Für die Oberfläche ist jedes
  Feld eines, das fehlen kann: Der Typ zwingt dazu, und was daran hängt, ist dann gesperrt.
- **Eine Meldung sagt, was war, der Status, was ist.** Wer auf den Bediener wartet, trägt sich in
  `pending` ein und verlässt sich nicht darauf, dass eine Meldung ankommt.
- **Eine neue Schleife im Service** läuft in `_repeat` und endet mit keinem Fehler.
- **Klicks gibt es nicht für jeden Finger.** Liegt schon einer auf dem Bildschirm, meldet der
  Browser den zweiten nur als Druck. Das fiel erst im echten Browser auf, die Tests der
  Oberfläche bilden es nur nach. Was anhält, benutzt deshalb `StopButton`.
- LP-6: Der offene Wechsel steht mit Nummer und Werkzeug in `pending`, der Dialog folgt ihm. Ein
  eigenes Feld `tool_change` braucht es nicht mehr. `tool_change.confirm` löst dann `event.ack` ab,
  das bis dahin bleibt.
- LP-7: Die Tafel „Keine Verbindung zur Maschine" hat ihren eigenen Stopp-Knopf und deckt alles
  andere zu. Der Hinweis „Stopp nicht zugestellt" steht am oberen Rand, unlesbare Angaben am
  unteren. Der feste Rahmen muss beiden Platz lassen.
- LP-7: `tools/mutation_check.py` kennt nur den Service. Für die Oberfläche liefen in LP-5 einmalig
  341 eingebaute Fehler. Von den ersten 157 bemerkte zuerst kein Test 27, von 65 zweier
  Prüfer keiner 40. Das gehört ab LP-7 in die CI.
- LP-7: Bei 1024 × 600 beginnt „Stopp" unter „Ausführen" erst bei 603 Pixeln, also unter dem
  Bildrand. Der feste Rahmen aus LP-7 behebt das für jede Ansicht. Ist der Bildschirm niedriger
  als etwa 260 Pixel, deckt der Balken zur ausgefallenen Steuerung die Navigation zu.
- LP-7: Jeder Dialog steckt in `Dialog`, jede Tafel in `StopPanel`, und was etwas bestätigt, wartet
  mit `useSettled` (ADR-0034). Von B-43 ist damit erledigt: Kein Dialog wählt die Bestätigung vor,
  und Tasten fahren nur, wenn jemand es einschaltet. Offen ist die Rückfrage vor der Referenzfahrt.
- LP-7: Ist die Liste der Koordinatensysteme aufgeklappt, schließt der erste Druck auf „Maschine
  ausschalten" nur die Liste. Neun Knöpfe statt der Liste beheben das. Und wer in der
  Bahnvorschau eine Maustaste hält, erreicht mit der anderen keinen Knopf.
- LP-8: Verlangt der Service eine Anmeldung, sagt er es jetzt von sich aus (`access.required`).
  Vorher nimmt er nur die Anmeldung an, höchstens 2048 Zeichen, und prüft je Gerät eine PIN auf
  einmal in einem eigenen Thread. Die Grenze von 32 Verbindungen gilt je Adresse: Geräte hinter
  einem gemeinsamen Zugang zählen als eines.
- LP-10: `tool.table.update` ersetzt die ganze Tabelle, ohne zu fragen, auf welchem Stand der
  Bediener war. Zwei Geräte überschreiben einander so weiterhin (B-95). Das Kommando braucht den
  Stand, von dem es ausgeht.
- LP-13: Zur Inbetriebnahme gehört, den Bremsweg an der Maschine zu messen, aus dem Eilgang und
  auf einem Bogen. Er ist zwei- bis viermal so lang, wie die Beschleunigung im Profil erwarten
  lässt (B-94).
- LP-9: Die Eingänge einer Mesa-Karte liest der Service noch mit `halcmd`. Hängt das, hält es ihn
  jedes Mal eine Viertelsekunde auf, danach versucht er es 1 s lang nicht wieder. Im
  Maschinenprozess entfällt das.
- LP-9: Ist ein Eingang nicht lesbar, fehlt `io` ganz, statt „nicht betätigt" zu melden.
- LP-9: Unter 20 mm/s² bremst ein Bogen länger, als der Service auf die Antwort eines Stopps wartet
  (10 s), unter 13 mm/s² länger, als er beim Beenden wartet (15 s). Die Profilprüfung muss so
  kleine Beschleunigungen ablehnen.
- LP-9: Die Freigabekette lässt den Achsen 0,15 s zum Bremsen, für jede Maschine gleich. Eine
  schwere steht dann noch lange nicht (B-94). Das Profil braucht dafür einen eigenen Wert,
  abgewogen gegen den Weg, den sie ohne Aufsicht noch fährt.

Hinweise aus LP-6 für die nächsten Pakete:

- **`HoldButton`** ist für alles, was Spindel oder Achsen in Gang setzt, während eine Hand in der
  Maschine sein kann. Ein Klick oder eine Taste ersetzt das Halten nicht.
- **Ein Prüfskript kann einen Wechsel nicht mehr mit einem Klick bestätigen.** Es muss den Knopf
  eine Sekunde halten, siehe `ui/tests/pointer.ts`.
- **Was im Browser geschieht, zeigt nur der Browser.** Dass ein Finger beim Loslassen auf das klickt,
  was inzwischen darunterliegt, fiel in keinem Test auf, erst am nachgestellten Telefon.
- LP-9: Ein Profil gilt nur, wenn die Null der Z-Achse oben liegt. Der Assistent (LP-13) muss die
  Grenzen gleich so eintragen.
- LP-10: Welches Werkzeug steckt, vergisst LinuxCNC bei jedem Neustart. Die Startprüfung sagt es
  nur, wenn die Längenkorrektur gilt. Das Werkzeug gehört wie der Nullpunkt zu den Daten der
  Maschine und nach einem Neustart bestätigt.
- LP-11: Nach dem Bestätigen eines Wechsels wäre der Augenblick, die Länge zu messen. Gemessen wird
  immer für das Werkzeug, mit dem LinuxCNC rechnet. Nach einem abgebrochenen Wechsel ist das
  vielleicht nicht das, das steckt (B-104).
- LP-7: Nach „Stopp" steht noch 0,3 bis 0,4 s „Programm läuft" da, obwohl die Achsen schon stehen.
- LP-7: Verschwindet der Wechseldialog, während der Fokus der Tastatur darin auf „Programm stoppen"
  lag, hält die nächste Taste nichts an. Mit Maus oder Finger wirkt der stehen gebliebene Knopf.
- LP-7: Von 438 absichtlichen Fehlern in der Oberfläche bemerken die Tests 437, der übrige ändert
  nichts. Die Liste liegt noch nicht im Repository: In der CI kostete sie je Lauf etwa 25 Minuten.
  LP-7 ändert die meisten Ansichten und entscheidet, ob sie dazukommt.
- LP-7: Verschwindet eine Tafel oder ein Dialog von selbst, bleibt „Stopp" daraus 2 s stehen
  (B-106). Das gilt für jeden `StopButton` von selbst. Ein eigener roter Knopf daneben hätte es nicht.

Hinweise aus LP-7 für die nächsten Pakete:

- **Wer eine Ansicht baut**, nimmt `Pane`, `Softkey`, `Dialog` und die Token aus `tokens.css`. Die
  Regeln stehen in [`bildschirmstruktur.md`](../ui/bildschirmstruktur.md).
- **Was fährt, solange jemand hält, darf nicht an der Taste hängen.** Sie kann sich unter dem Finger
  ändern. Der Totmann im Maschinenprozess hilft dagegen nicht, denn die Oberfläche erneuert ja weiter.
- **Vier Prüfungen gibt es jetzt für die Oberfläche:** Tests in jsdom, eingebaute Fehler
  (`npm run test:faults`), den echten Browser mit nachgestelltem Service und den echten Browser am
  LinuxCNC-Simulator. Was sich drücken lässt, gehört in den Browser, denn jsdom ordnet nichts an und
  kennt weder Finger noch `inert`.
- **Was der Browser außerhalb der Seite zeichnet, sieht kein Test:** Menüs, Blasen für Passwörter und
  Downloads, Listen. Geprüft hat sie ein Agent mit einem echten Fenster und einer echten Maus. Alles davon
  schluckt den nächsten Druck, auch einen auf „Stopp".
- **Ein Finger trifft, was der Browser für das Nächste hält**, nicht, was genau darunterliegt. Eine Lücke
  zwischen zwei Tasten ist deshalb kein Abstand. `elementFromPoint` kennt das nicht, nur eine echte Berührung.
- **Ein eingebauter Fehler, der die Seite nur zerbricht, beweist nichts.** Die Fehlerliste der Oberfläche fragt
  deshalb zuerst den TypeScript-Compiler, und der rote Test muss ein zweites Mal rot werden.
- LP-8: Das Repository ist öffentlich und nennt im Prüfbericht jede offene Lücke. B-19, B-35 und
  B-37 sind damit bekannt, bevor sie geschlossen sind. Der Port 5005 von LinuxCNC (B-111) ist seit LP-7 zu.
  Auf `main` und in jeder gewöhnlichen Installation ist er weiter offen.
- LP-9: Die Referenzfahrt achtet unterwegs auf keine Grenze (B-08). Der Maschinenprozess wacht seit LP-7 über
  jeden Abschnitt (B-107), und um den Schalter herum enden sie nach 25 mm. Löst der Schalter aber nie aus,
  fährt die Achse bis zu ihrem Anschlag, spätestens nach dem ganzen Verfahrweg ist Schluss. Dafür braucht es
  die Endschalter. Mit Öffnern (E3) sieht ein abgerissener Draht wie ein ausgelöster Schalter aus.
- LP-9: Nach der Referenzfahrt steht jede Achse 1 mm vor ihrem Schaltpunkt. Hat der Schalter mehr Schaltweg,
  bleibt er ausgelöst, die Rückfrage kommt jedes Mal, und niemand sieht mehr nach. Der Abstand gehört ins Profil.
- LP-9: Hängen mehrere Schalter einer Achse am selben Eingang, weiß die Software nicht, an welchem Ende die Achse
  steht. Das muss das Profil sagen, und die Rückfrage muss es nennen.
- LP-9: Steht eine Achse auf ihrem Endschalter, lässt sich die Maschine nicht einschalten, und niemand kann die
  Achse wieder wegfahren, außer von Hand. LinuxCNC kennt dafür `override_limits`. Gebraucht wird ein Weg, der nur
  vom Schalter weg führt.
- LP-9: Schaltet ein Referenzschalter, ohne dass etwas fährt, ist sein Draht lose. Das merkt heute nur die offene
  Rückfrage auf einem einzelnen Gerät und die Referenzfahrt selbst. Es gehört in den Maschinenprozess, der die
  Schalter immer sieht, auch nach der Referenzfahrt. Das finge auch den Rest von B-116.
- LP-15 (erledigt): Der Kiosk braucht einen Bildschirm ab 1280 × 800 und soll Vergrößern und Zurückwischen im
  Browser abschalten, ebenso die Blase für Downloads. Die Dateiauswahl beim Hochladen verdeckt „Stopp", dort braucht es einen anderen
  Weg, etwa eine eigene Liste der Dateien auf dem USB-Stick. `diagnostics.simulated_io` im Profil liest niemand,
  und ob aiohttp (Apache-2.0) neben LinuxCNC (nur GPL 2) weitergegeben werden darf, ist offen
  (`docs/lizenzen.md`).

Hinweise aus LP-8 für die nächsten Pakete:

- **Kein Recht aus einer Adresse.** Wer einen neuen Weg in den Service baut, muss nichts dafür tun: Die
  Prüfung von Herkunft und Rechnername sitzt vor der Verteilung, und ein Test ruft jeden Weg mit fremder
  Herkunft auf. Was ein Beobachter lesen darf, ist einzeln freizugeben.
- **Was Fremde auslösen können, darf nichts Unbegrenztes tun:** keine Zeile ins Protokoll je Versuch
  (`FaultLog.note`), keine Berechnung in der Hauptschleife, keine offene Verbindung ohne Grenze.
- Der Schlüssel überlebt einen Neustart des Service absichtlich. Sonst stünde der Bediener nach einem Absturz
  ohne „Stopp" da.
- LP-9: `[network]` in alten Profilen hat keine Wirkung mehr und entfällt mit Profil 2.
- LP-9: Eigene HAL-Zeilen gelten nur für Profile mit einer Karte und kommen aus `/etc/xoriancnc/custom.hal`.
  Gelaufen sind sie bisher nur am Simulator, beim Generat der Karte ist nur der Text geprüft.
- LP-15 (erledigt): `rtapi_app` lädt mit Systemrechten Module aus jedem Ordner, auch `../../../tmp/x.so`. Wer das Konto
  `xorian` hat, hat damit den Rechner. Erst zwei Konten schließen das: eines für den Service, eines für
  LinuxCNC. Der Socket dazwischen gehört dann beiden.
- LP-15 (erledigt): Das neue Kioskfenster muss die Startseite oder den Schlüssel lesen können. Chromium als Snap darf es
  nicht. `update.sh` baut seit LP-8 neben der laufenden Fassung und tauscht erst, wenn die Maschine ein
  zweites Mal ruht. Den Weg zurück gibt es seit LP-15, und die Skripte sind durch `deploy/installer/` ersetzt. Wer daran
  etwas ändert, prüft es mit `service/tests/test_installer.py`: Dort fällt an jeder Stelle der Strom aus.
- LP-15 (erledigt): Die Skripte des Kiosks liegen im Ordner des Repositorys. Nach einem gescheiterten Update gelten schon die neuen,
  obwohl noch die alte Fassung läuft. Sie müssen sich mit ihr vertragen, bis auch sie mitgetauscht werden. Dann kann
  ein Stromausfall sie auch nicht mehr leeren (B-127).
- **Was der Bildschirm der Maschine braucht, darf an nichts anderem hängen.** Volle Platte, ungültiges Profil,
  gestörtes Netz, ein alter Link im selben Fenster: Jedes davon nahm der Maschine im Versuch das „Stopp".
- LP-10: Sind zwei verschieden hohe Teile aufgespannt, fragt die Startprüfung nur nach einem abgebrochenen Lauf, ob Z hoch
  genug steht (B-130). Endete das vorige Programm dicht über dem hohen Teil, fährt eines für das flache hinein. Merkt sich
  der Service, in welcher Höhe das vorige zur Seite fuhr und von welchem Nullpunkt aus, kann er auch dann fragen.
- LP-10: Wer nach einem Programm vergisst, G55 zu wählen, nullt in G54 und verstellt das erste Teil (B-176). Mit dem Verlauf
  der Nullpunkte kann der Service nachfragen, wenn derselbe seit dem letzten Start an zwei weit entfernten Stellen gesetzt
  worden ist.
- LP-10: Ein Knopf, der eine Achse auf eine Zahl statt auf 0 setzt, ersparte an jeder Kante eine Zeile in MDI
  (`G10 L20 P0 X-3`) und damit eine Frage im Startdialog.
- LP-10: Die Startprüfung weiß nicht, mit welcher Länge Z gesetzt wurde, und fragt deshalb (B-119). Merkt sich der
  Service zu jedem Nullpunkt Werkzeug und Korrektur, kann er es selbst entscheiden. *Entschieden in LP-10: Er fragt
  weiter. Wer den Fräser wechselt und unter derselben Nummer weiterarbeitet, brächte die Frage sonst zum Schweigen, und
  genau dann ist sie nötig ([ADR-0030](../adr/ADR-0030-daten-gehoeren-zur-maschine.md), Verworfen).*
- LP-14: Zwei Fenster mit demselben Entwurf eines Profils: Seit LP-9 liest die Seite ihn vor dem Speichern und lehnt ab,
  wenn er inzwischen anders lautet (B-228). Zwischen Lesen und Speichern bleiben einige Millisekunden. Ganz dicht ist es
  erst, wenn der Service vergleicht: `GET` nennt eine Kennung des Textes, und `PUT` schickt sie mit. *Erledigt (ADR-0044).*
- LP-14: Ein Kommentar mit `<`, etwa `(Vorschub so < 500)`, gilt beim Speichern manchmal als gesperrter Befehl. Der
  Editor soll die Stelle zeigen und sagen, was hilft. *Erledigt. Die Sperre selbst ist unverändert.*
- LP-15 (erledigt): Stürzt die Seite im Kiosk ab oder bleibt sie auf einer Fehlerseite stehen, fehlt „Stopp". `kiosk-session.sh`
  merkt das an `operators` in der Health-Antwort und öffnet das Fenster nach 20 bis 40 s neu. Das neue Kioskfenster muss
  das auch tun, und schneller. Solange ein zweites Fenster am selben Rechner offen ist, bemerkt es niemand. Die Blase für
  Downloads rät außerdem zu Esc, und das ist hier „Stopp".
- LP-15 (erledigt, niemand wartet mehr darauf): `network-online.target` verzögert den Start ohne Netz um bis zu zwei Minuten. Für das Zusehen ist es nicht mehr
  nötig, der Service versucht es alle 30 s. Die Karte am Netzwerkkabel braucht es vielleicht noch.
- LP-15 (erledigt): Der Treiber der Karte schreibt Firewall-Regeln und schaltet IPv6 an der Netzwerkkarte ab. Die Regeln
  gehen mit den neuen Einschränkungen von systemd, ausprobiert ohne Karte. IPv6 gab es in der Prüfumgebung
  nicht.

Hinweise aus LP-9 für die nächsten Pakete:

- **Wer eine Karte ergänzt,** schreibt je eine Zeile in `config/cards.py`, `core/mesa_cards.py` und
  `tests/hal/card_model.py` und beschreibt sie in `tests/hal/card_server.c`. `test_mesa_hal.py`, `test_mesa_machine.py`
  und `test_mesa_driver.py`, der mit dem echten Treiber, laufen dann von allein auch mit ihr. Vorher im
  Quelltext des Treibers nachsehen, ob ihre Eingänge stehen bleiben können, ohne dass die Karte es meldet, wie bei der
  7i76E.
- **Was eine Verdrahtung tut, zeigt erst, wer sie durchrechnet.** `tests/hal/netlist.py` spielt eine erzeugte HAL-Datei
  Takt für Takt ab, ohne LinuxCNC. Drei gefährliche Fehler an der Spindel standen vorher in Zeilen, die jeder Test nur
  gelesen hatte. Ein neuer Baustein im Generator braucht dort auch seine Rechnung.
- **Eine Zeit aus der Freigabekette ist nie eine feste Zahl.** Sie kommt aus dem Profil. Tests nehmen sie von
  `release_timing`, der Prüfstand löst die Kette mit `Rig.trip_the_chain` aus.
- LP-10: Welche Warnungen zum Profil jemand bestätigt hat, wird beim Aktivieren geprüft, aber nicht gespeichert. Kommt nach
  einem Update eine neue dazu, steht sie unter „Diagnose“, gefragt wird niemand. Das gehört zu den Profilständen.
- LP-10: Übernimmt jemand die geänderte Datei vom Start, entsteht ein Profil mit neuem Namen (B-263). Werkzeuge und
  Nullpunkte des bisherigen kommen nicht mit. Beim Umzug auf die neuen Ordner sollte der Service sie anbieten.
- LP-10: Ändert jemand das aktive Profil von Hand in der Ablage, zeigt „Konfiguration“ die neuen Werte samt
  Funktionstests, und die Maschine arbeitet mit den alten. Im Status fehlt, mit welchem Stand die Steuerung läuft.
- LP-10: Mit `--runtime-directory` hat seit B-231 jedes Profil seinen eigenen Ordner. Nullpunkte und Werkzeuge von davor
  liegen eine Ebene höher, und niemand sagt es. Beim Umzug auf die neuen Ordner sind sie zu übernehmen.
- LP-10: Ein Entwurf mit beschädigter Datei lässt sich in der Oberfläche weder öffnen noch ersetzen. Es bleibt nur ein
  anderer Name.
- LP-11: Das Profil nimmt noch jeden Vorschub fürs Antasten an, auch 100000 mm/min. Was ein Taster verträgt, folgt aus
  dem Bremsweg nach der Berührung und daraus, wie weit er nachgibt. Das zweite fehlt im Profil.
- LP-13 (erledigt): Der Assistent kannte nur Name, Karte und Adresse. Klemmen, Kontakte und Zeiten trug man in den Text
  ein, und die Vorlage dafür lag nur im Repository.
- LP-13 (erledigt): „Parken und ausschalten“.
- LP-13 (erledigt): Schaltet ein Referenzschalter, ohne dass etwas fährt, merkte das nur die offene Rückfrage auf einem
  einzelnen Gerät (Hinweis aus LP-7). Jetzt betätigt jemand in der Inbetriebnahme jeden Schalter und zieht jeden Draht.
- LP-15 (erledigt): Die Karte braucht einen eigenen Netzwerkanschluss mit fester Adresse. Einrichten tut ihn
  `sudo xoriancnc card-port`.
- LP-17: Portalfräsen mit zwei Motoren an einer Achse sind häufig und gehen noch nicht. Bisher ist im Code jedes Gelenk
  genau eine Achse.
- **Ein Drehgeber an der Spindel** fehlt im Profil. Bis dahin sperrt die Startprüfung an einer Karte `G33`, `G33.1`, `G76`
  und `G95`.

Hinweise aus LP-10 für die nächsten Pakete:

- **Was zur Maschine gehört, liegt an einer Stelle,** unter `~/.xoriancnc/machines/<Maschine>/`. Wer dort etwas ergänzt,
  schreibt es über `core/machine_notes.py` und nicht in eine eigene Datei. Zum Profil gehört nur, was jemand von Hand
  einträgt.
- LP-11: Ein angetasteter Nullpunkt gehört in den Verlauf, mit eigenem Grund neben „Knopf“ und „MDI“, und `probe.apply`
  nennt sein Nullpunktsystem wie `wcs.zero_axis`. Eine gemessene Werkzeuglänge speichert sich nur mit `based_on`.
- LP-11: Neben dem Messtaster gibt es jetzt den Weg von Hand, gegen die Bezugshöhe. Beide müssen dieselbe Länge
  ergeben, sonst passen alte und neue Werkzeuge nicht zueinander. Das gehört in die Abnahme.
- LP-13 (erledigt): Wer den Namen der Maschine ändert, begann mit leeren Daten. Jetzt fragt das Aktivieren, ob es
  dieselbe ist, und nimmt sie dann mit.
- LP-15 (erledigt): Zum Sichern genügen `machines/`, `profiles/` und `programs/`. Beim Zurückholen fragt der Startdialog einmal nach
  jedem Nullpunkt, wenn die Achsen im Profil inzwischen anders sind.
- Später: Eine Bildschirmtastatur gibt es nicht, auch nicht seit LP-15. Bekommt der Kiosk eine, braucht sie für Zahlen ein Minus. An einer Kante ist die Zahl beim
  Nullen meist negativ.
- LP-16: Welches Nullpunktsystem frei ist und welches Programm zuletzt wo gefräst hat, steht im Statusfeld `origins`.
  Ein Auftrag soll es nennen, statt immer G54 zu nehmen.
- LP-14: Der Startdialog fragt nach einem höheren Teil auch dann noch einmal, wenn es längst abgespannt ist.
  Ein Knopf „Tisch ist leer“ nähme ihm diese Fragen auf einmal ab. Er darf nur das Gedächtnis der Teile leeren und nie
  behaupten, dort sei Luft. *Erledigt. Er heißt „Hier steht keines mehr“ und nennt vorher jeden Bereich, in dem nachzusehen ist
  ([ADR-0030](../adr/ADR-0030-daten-gehoeren-zur-maschine.md)).*
- LP-17: Ein zweiter Motor an einer Achse gehört zu dem, wovon Maschinenkoordinaten abhängen
  (`measured_with` in `core/machine_data.py`).

Hinweise aus LP-11 für die nächsten Pakete:

- LP-13 (erledigt): Eine Seite für Taster und Messtaster, und die Stelle des Messtasters kommt auf Knopfdruck aus dem
  Istwert.
- Offen: Wie weit eine Achse nach einer Berührung wirklich noch fährt, misst man an der Maschine. Ist es mehr als gerechnet,
  stimmt die Beschleunigung im Profil nicht. Das steht in der Checkliste. Die Inbetriebnahme könnte es selbst messen,
  sinnvoll ist das erst mit Zahlen einer echten Maschine (nach F3).
- Eine Länge gleich nach dem Werkzeugwechsel zu messen, mitten im Programm, gibt es nicht. Sie bräuchte einen eigenen Ablauf
  im Wechsel, und die Startprüfung kennt die Länge dann erst im Lauf.
- LinuxCNC lädt keinen Baustein zweimal. `timedelay` gehört jetzt der Steuerung und fehlt eigenen HAL-Zeilen.

Hinweise aus LP-12 für die nächsten Pakete:

- Offen: Die Checkliste beginnt den Probelauf mit einer Messuhr an der Z-Achse
  ([Abschnitt „Probelauf und ‚Sicher anfahren‘“](../service/hardware-inbetriebnahme.md#probelauf-und-sicher-anfahren)). Eine
  Seite der Inbetriebnahme könnte denselben Versuch führen. Das ist erst sinnvoll, wenn er an einer echten Maschine einmal
  von Hand gelungen ist.
- LP-14 (erledigt): Wo ein Programm zum ersten Mal schneidet, kennt die Vorschau jetzt (`first_cut`). Der Editor könnte die Stelle zeigen.
- LP-16: Ein Auftrag soll die Laufart vorschlagen, aber nie wählen. „Sicher anfahren“ ist der richtige Vorschlag, sobald
  mehrere Teile aufgespannt sind.
- LP-17: Der Baustein `z_lock.py` hält genau ein Gelenk fest. Hat Z zwei Motoren, braucht jedes seine Sperre, und beide müssen
  zugleich frei werden.
- LP-18: Mit einem Glasmaßstab an Z bekommt LinuxCNC im Probelauf weiter den gedachten Istwert. Der Maßstab gehört dann vor
  die Sperre, und die Anzeige der wirklichen Lage liest ihn.
- LinuxCNC lädt keinen Baustein zweimal. `mux4`, `sum2` und `wcomp` gehören jetzt der Steuerung und fehlen eigenen
  HAL-Zeilen.

Hinweise aus LP-13 für die nächsten Pakete:

- **Wer im Profil etwas ergänzt,** trägt es an drei Stellen ein: im Schema, auf einer der Seiten unter
  `ui/src/features/profile/` und, wenn sich an der Maschine zeigen muss, ob es stimmt, in `core/commissioning/items.py`. Dort
  steht auch, von welchen Werten ein Nachweis abhängt.
- **Ein Test kann jetzt eine ganze Fräse bedienen,** mit Händen an Schaltern und Drähten (`service/tests/hal/card_mill.py`).
  Er fand zehn Mängel, die kein anderer Test bemerkt hatte, zuletzt B-433. Neue Abläufe an der Maschine gehören dort hinein.
- **Ein grünes Ergebnis braucht einen Test, der es mit der falschen Maschine versucht.** Alle Tests liefen durch, und die
  Prüfer bekamen trotzdem eine verkehrt laufende Achse nachgewiesen. Gefehlt hatte jemand, der zweimal drückt, zurückfährt,
  aufhört und wiederkommt. Den gibt es jetzt: `test_commissioning_runs.py` würfelt Fräsen, Fehler im Plan und
  Ungeschicklichkeiten, und am Ende muss jedes Profil zur Maschine passen.
- **Eine Nachbildung darf nichts melden, was das Echte nicht meldet.** Eine Sperre war im Test grün und an der Maschine
  wirkungslos, weil nur die Nachbildung das Feld füllte (B-446).
- LP-14 (erledigt): Den Text eines Profils ändert seit LP-13 der Service, und Kommentare bleiben stehen (`config/profile_text.py`).
  Der Expertenmodus speichert ihn schon unverändert. Es fehlt, dass zwei Fenster mit demselben Entwurf sich nicht
  überschreiben.
- LP-15 (erledigt): Nachweise liegen mit den übrigen Notizen unter `machines/`. Wer das sichert, sichert sie mit. Beim
  Zurückspielen gelten die von heute, nicht die aus der Datei.
- LP-17: Der Einrichtbetrieb fährt genau ein Gelenk. Hat eine Achse zwei Motoren, muss er beide zugleich bewegen, und Drehrichtung
  und Maßstab sind je Motor nachzuweisen, **bevor** das Portal fest verschraubt ist.

Abweichungen von diesem Konzept: Die Vorschau teilt mit der laufenden Steuerung nichts, auch
keine Werkzeugdaten, und geht deshalb auch ohne sie. Die Verfahrgrenzen in LinuxCNC haben
0,0001 mm Luft. Der Socket überträgt ganze Pakete
(`SOCK_SEQPACKET`) statt Zeilen. Es gibt einen zweiten Ablehnungsgrund
`control_starting`. Ohne Antwort gilt die Steuerung 0,2 s nach dem
Abschalten der Freigabekette als ausgefallen und wird beendet. Bei jedem Start prüft ein Selbsttest die Freigabekette. Der Maschinenprozess
überwacht zusätzlich, ob LinuxCNC den Not-Aus bemerkt und der Echtzeitteil rechnet. Die
Nachrichtenversion bleibt 1, bis das erste Mal eine Oberfläche getrennt vom Service
ausgeliefert wird. Den Jog erneuert ein eigenes Kommando `jog.renew`, damit eine
verspätete Erneuerung nie eine Bewegung beginnt. Programme und Werkzeugtabelle lassen
sich auch ausgeschaltet laden. Die Referenz verwirft zusätzlich der Maschinenprozess,
weil `VOLATILE_HOME` nicht jeden Fall abdeckt. Das Alter der Werte prüft auch der Service: Jedes
Kommando nennt, von wann die Anzeige davor war. Gedrückte Jog-Knöpfe und Kommandos aus einem
langsamen Netz verfallen damit, ohne dass jemand der Oberfläche vertrauen muss. Im
Werkzeugwechsel ist kein Knopf vorgewählt, auch „Programm stoppen“ nicht: Eine Leertaste zum
Rollen brach sonst das Programm ab.

### 7.2 Die Pakete

**LP-0 Sofort sperren**

1. Ablehnungsgrund `not_available` im Vertrag und als deutscher Text.
2. `program.start` mit `dry_run: true` und alle `probe.*` außer `probe.abort`
   ablehnen, die Knöpfe ausgrauen.
3. Hinweis im README: „Nicht mit angeschlossenen Motoren betreiben.“

*Dateien:* `docs/api/`, `core/commands.py`, `ui/src/i18n/de.ts`, `README.md`.
*Fertig, wenn* ein Test je Kommando die Ablehnung zeigt.

**LP-1 Testfundament und CI**

1. CI nach dem Entwurf im Prüfbericht (8.5), Wächter und `mutanten.py` nach
   `tools/`.
2. `docs/api/` wird einzige Quelle der Schemata.
3. Taster- und Kartenmodell nach `service/tests/hal/` übernehmen, sauber
   geschrieben.
4. README-Schnellstart berichtigen, Projektbericht mit Datum und Verweis auf den
   Prüfbericht versehen.

*Fertig, wenn* die CI läuft und die vier Integrationstests **rot** sind, nicht
übersprungen.

**LP-2 Maschinenprozess und Freigabekette**

1. ADR-0023 und ADR-0024.
2. Neues Paket `core/machine/`: Takt und Socket, Überwachung, HAL-Pins,
   Start aus dem Service.
3. INI vollständig, `DISPLAY` zeigt auf den Maschinenprozess.
4. Freigabekette als gemeinsamer Baustein beider Generatoren.
5. Protokoll, Health und `link.linuxcnc` aus echten Signalen,
   `control.restart`.
6. Profilaktivierung als Vorgang im Hintergrund.

*Dateien:* neu `core/machine/`, `core/simulator.py` (Start, Stopp und Generator
herauslösen), `xoriand/app.py`. *Vorlage:* `maschine.py`, `gegenstelle.py`.
*Fertig, wenn* P01, P02 und P06 als Integrationstests bestehen und Meilenstein 9
grün ist.

**LP-3 Zustand, Kommandos, Totmann, Stopp**

1. ADR-0025, Tabellen aus 4.4 und 4.5 nach `docs/service/zustandsmaschine.md`.
2. Zustandsmodell als reine Funktion: Statuswerte hinein, `activity` heraus.
   Getestet mit aufgezeichneten echten Statusfolgen.
3. Abläufe für Einschalten, Referenzfahrt, MDI, Schritt und Stopp-Leiter.
4. Alle Kommandos in den Maschinenprozess umziehen. Alten Probelauf, altes
   Antasten und jedes `wait_complete()` **löschen**.
5. Programmende mit Grund, Rückkehr auf Manuell.
6. Totmann mit 0,5 s Frist, Erneuerung alle 0,15 s.
7. `VOLATILE_HOME` nach Profil.

*Dateien:* `core/machine/`, `core/commands.py`, `core/state_machine.py`,
`docs/api/`. *Vorlage:* `maschine.py`. *Fertig, wenn* P03, P04 und P10 als
Integrationstests bestehen, Meilenstein 2 und 4 grün sind und jede Operation
einzeln scheitern darf, ohne dass die Maschine weiterfährt.

**LP-4 Vorschau, Laufkopie, Startprüfung**

1. ADR-0026.
2. Vorschau in eigenen Prozess mit Zeit-, Speicher- und Punktgrenze, Ergebnis
   zwischenspeichern.
3. Laufkopie beim Laden, Original frei bearbeitbar.
4. `program.check` und Startdialog nach Abschnitt 5 E.
5. Fortschritt und Restzeit aus der Bewegungsliste.

*Dateien:* `core/preview.py`, `core/program_store.py`, `api/status_stream.py`,
`ui/src/views/execute-view.tsx`. *Vorlage:* `p_vorschau.py`. *Fertig, wenn* P11
besteht, ein Start mit veralteter Kennung abgelehnt wird und eine zwölffache
Schleife stetig steigenden Fortschritt zeigt.

**LP-5 Status, Meldungen, Messwerte**

1. Statusaufbau mit Fehlerfang je Teil, `invalid`, `sent_at`, neun
   Nullpunktsysteme.
2. Eigene Warteschlange je Client, WebSocket-Ping.
3. Meldungsspeicher mit Nummern, Schwere und Nachlieferung.
4. Prüfung der Umrichterwerte.
5. Alterung in der Oberfläche: grau nach 0,5 s, gesperrt nach 2 s.

*Dateien:* `api/status_stream.py`, `core/modbus.py`, `ui/src/state/`. *Fertig,
wenn* `s_g591.py`, `s_slow.py haengt` und `d_fakes.py` aus dem Prüfbericht keinen
Stillstand mehr zeigen.

**LP-6 Werkzeugwechsel**

1. ADR-0027.
2. HAL-Pins in beiden Generaten, `TOOL_CHANGE_QUILL_UP = 1`.
3. `tool_change` im Status, `tool_change.confirm`.
4. Neuer Dialog ohne Tastenkürzel.

*Dateien:* Generatoren, `core/machine/`,
`ui/src/components/tool-change-dialog.tsx`. *Vorlage:* `p_wechsel.py`. *Fertig,
wenn* P05 besteht und Meilenstein 5 grün ist. **Danach F1 bewerten.**

**LP-7 Bildschirm und Bedienung**

1. Fester Rahmen nach dem Entwurfsbild.
2. Regeln für Dialoge, Tastatur, Referenzfahrt, Jog-Geschwindigkeit, Diagnose.
3. Zeilenanzeige nur für den sichtbaren Teil.
4. Browsertests gegen den Simulator, neue Entwicklungsabhängigkeit mit
   ADR-Eintrag.

*Dateien:* `ui/src/app.tsx`, `ui/src/components/`, `ui/src/views/`,
`ui/src/styles/global.css`. *Fertig, wenn* „Stopp“ bei 1280 × 800 in jeder Ansicht
und über jedem Dialog sichtbar ist, `browser/fallen.js a` und `c` nichts mehr
auslösen und 1 MiB G-Code in unter 1 s erscheint.

**LP-8 IT-Sicherheit**

1. ADR-0028.
2. Prüfung von Herkunft und Rechnername vor jeder Anfrage.
3. Schlüsseldatei für das Kioskfenster, Rechte nur noch darüber.
4. LAN nur Beobachten, eigenes Geheimnis, Sperre, Verschlüsselung.
5. Dateischreibende G-Code-Kommentare ablehnen, `custom_hal` aus der
   Schnittstelle entfernen.
6. Entwicklungsabhängigkeiten aktualisieren.

*Dateien:* `api/access.py`, `api/status_stream.py`, `core/program_store.py`,
`config/profile.py`. *Fertig, wenn* `s_sec.py`, `s_lan.py`, `s_proxy.py` und
`s_akt.py hal` nur noch Ablehnungen zeigen.

**LP-9 Profil 2 und Mesa-Generator** (braucht E1 bis E6)

1. ADR-0029, Schema für Profil 2, Umstellung alter Profile.
2. Datentabelle je Karte, für 7i76E, 7i95 und 7i96S.
3. Generator mit allen Schutzketten, Antriebszeiten, Spindel, Referenzfahrt.
   „Parken und ausschalten“ kommt erst mit LP-13: Es hängt daran, wie Z gegen Absinken
   gesichert wird (E7), und ein langes Werkzeug träfe zuerst auf.
4. Profilprüfung mit Rechnung in der Meldung, Warnungen mit Bestätigung.
5. Kartenerkennung per UDP.
6. Alte Vorlage und altes Testprofil ersetzen.

*Dateien:* `docs/api/profile.schema.json`, `config/profile.py`, Mesa-Generator,
`core/profile_manager.py`, `profiles/vorlage-mesa.toml`. *Vorlage:* `karten.py`,
`karte.py`, `p_mesa.py`. *Fertig, wenn* P13 als Integrationstest besteht und
`d_profil.py` nur noch sinnvolle Profile durchlässt. **Danach F2 bewerten.**

**LP-10 Nullpunkte, Werkzeuge, Profilstände**

1. ADR-0030, Kennung der Maschine (umgesetzt mit ihrem Namen), neue Ordner, Übernahme vorhandener Daten.
2. Sichern nach jeder Änderung, Verlauf, Rücknahme, Bestätigung nach Absturz.
3. Werkzeugtabelle zurücklesen und vergleichen.
4. Profilstände, Vergleich der Datei beim Start.
5. Werkzeuglänge aus Position im Service, gegen eine gemerkte feste Höhe (B-118). Feste Schreibweise
   aller Zahlen.

*Dateien:* `core/tool_table.py`, `core/profile_manager.py`, `xoriand/app.py`,
`ui/src/views/tools-view.tsx`. *Vorlage:* `p_nullpunkt.py`. *Fertig, wenn* P09
besteht und `s_offs.py`, `s_profilstart.py` und `e_tt2.py` keinen verlorenen oder
alten Wert mehr zeigen.

**LP-11 Antasten und Werkzeuglänge**

1. ADR-0031.
2. Suchfahrt, Schutzfahrt und Abheben als Bausteine, dann die sechs Zyklen und
   das Kalibrieren.
3. Tastermodell auch im Simulator einschalten, die gerechnete Suchfahrt entfällt.
4. Dialoge mit Skizze, wo der Taster vorher stehen muss.

*Dateien:* `core/probe.py`, `core/machine/`, `ui/src/components/probe-dialog.tsx`.
*Vorlage:* `maschine.py`, `taster.py`, `p_antasten.py`. *Fertig, wenn* P07 mit
allen Zyklen besteht: Abweichung unter 0,01 mm, Abbruch unter 0,2 s.

**LP-12 Probelauf mit Z-Sperre**

1. ADR-0032.
2. Sperre im HAL beider Generatoren, dazu Ablauf Sperren und Lösen.
3. `mode: z_locked`, Anzeige aus `z_lock`.

*Dateien:* Generatoren, `core/machine/`, `ui/src/views/execute-view.tsx`.
*Vorlage:* `gegenstelle.py` (HAL), `p_probelauf.py`. *Fertig, wenn* P08 besteht:
Z bewegt sich in allen neun Fällen um weniger als 0,001 mm.

**LP-13 Einrichtbetrieb und Assistent**

1. Kommandos `setup.*`, eigene Seite, Anzeige.
2. Assistentenseiten nach Abschnitt 5 N mit Protokoll, umgesetzt als neun.
3. `docs/service/hardware-inbetriebnahme.md` neu schreiben.

*Dateien:* `core/machine/`, `ui/src/views/setup-view.tsx`,
`ui/src/views/configuration-view.tsx`. *Vorlage:* `p_referenz.py`. *Fertig, wenn*
eine Person ohne Codekenntnis mit der Kartenattrappe alle Seiten schafft und
eine Seite ohne echtes Signal nicht weitergeht. **Danach F3 bewerten.**

**LP-14 Editor und Expertenmodus**

1. Prüfen ohne Speichern, Rückfrage vor jedem Überschreiben, ungespeicherter Text
   bleibt.
2. Expertenmodus speichert den Text unverändert.

*Dateien:* `ui/src/views/program-view.tsx`, `ui/src/views/configuration-view.tsx`.
*Fertig, wenn* `browser/fallen.js b` keine Datei mehr verändert. *Umgesetzt, der Nachweis heißt jetzt
`machine.spec.ts`, „Fallen aus dem Prüfbericht“.*

**LP-15 Installation, Kiosk, Update, Sicherung**

1. ADR-0033.
2. Installation für Ubuntu 26.04, die alles Nötige selbst einrichtet.
3. Kioskfenster, `cage`, `greetd`, getrennte systemd-Einheiten.
4. Update mit Versionsordnern und Rückweg, Sicherung und Rückspielen.
5. Aufräumen: toter Code, ein Lockfile, Lizenzangaben.

*Dateien:* `deploy/`, `core/backup.py`, `core/machine/starter.py`, `docs/service/installation.md`, `docs/lizenzen.md`.
*Vorlage:* `kiosk.py`. *Fertig, wenn* Installation, Update, abgebrochenes Update
und Rückkehr zur alten Version in einer frischen virtuellen Maschine gelingen.
**Danach F4 bewerten.**

**LP-16 Schnittstelle für KI-Agenten** (braucht E13)

1. ADR-0038, Begriffe „Vorbereiten" und „Auftrag", Vertrag für Rolle und Auftrag.
2. Stufe A: Rolle im Service, MCP-Server mit fünf Werkzeugen, Prüfung für einen gedachten Nullpunkt.
3. Stufe B: Auftragsblatt in der Oberfläche, Einrichten Schritt für Schritt.
4. Stufe C: Vorlage und Postprozessor für Fusion, Musterteile, erstes echtes Teil nach F3.

*Dateien:* `docs/api/`, `api/access.py`, `api/status_stream.py`, `core/program_store.py`, `ui/src/views/program-view.tsx`,
neuer Ordner `agent/`. *Fertig, wenn* ein Agent, der nur das [Wiki](../wiki/README.md) kennt, am Simulator aus einer
Zeichnung einen Auftrag vorbereitet, den ein Mensch ohne Nacharbeit startet, und wenn jedes Kommando, das etwas
bewegt, für ihn abgelehnt wird.

**LP-17 Zwei Motoren an einer Achse** (Zusatzpaket, unabhängig von allen nach LP-13)

Viele Portalfräsen bewegen das Portal links und rechts mit je einem Motor. LinuxCNC nennt jeden davon ein Gelenk, und
beide zusammen sind eine Achse. Läuft einer allein, verzieht sich das Portal. Darum geht es bei jedem Schritt.

1. ADR-0039. Profil: ein zweiter Antrieb je Achse mit eigenen Klemmen, eigener Drehrichtung und eigenem
   Referenzschalter. Die Prüfung verlangt gleiche Schritte je Millimeter.
2. Generator: zwei Gelenke für eine Achse, für den Simulator und für jede Karte mit genug Antrieben. Fällt ein Antrieb
   aus oder meldet er eine Störung, nimmt die Freigabekette **beiden** im selben Takt die Freigabe.
3. Referenzfahrt: beide Seiten fahren zusammen an, jede hält an ihrem eigenen Schalter, und das Portal steht danach
   gerade. Wie weit die beiden Schalter auseinanderliegen, misst der Assistent. Zuletzt fahren sie nur gemeinsam. Mit
   nur einem Schalter fahren beide immer zusammen, und das Portal wird nicht gerade gestellt.
4. Joggen, Grenzen, Wegfahren vom Endschalter und Anzeige gelten weiter für die Achse. Diagnose und Meldungen nennen
   die Seite.
5. Wiki: Wann das eine Maschine braucht, und wie man die Drehrichtungen prüft, bevor das Portal fest verschraubt ist.

*Dateien:* `config/profile.py`, `core/configuration.py`, `core/mesa_cards.py`, `core/machine/operations.py`,
`docs/api/profile.schema.json`. *Fertig, wenn* am echten LinuxCNC mit nachgebildeter Karte kein Ablauf, kein „Stopp“,
kein Endschalter und keine Störung je nur eine Seite bewegt, ausgenommen das Geradestellen in der Referenzfahrt.

**LP-18 Glasmaßstäbe an den Achsen** (Zusatzpaket, unabhängig von allen nach LP-13)

Ein Glasmaßstab misst, wo die Achse wirklich steht. Bisher weiß die Steuerung nur, wohin sie den Motor geschickt hat.
Zwei Stufen, und die erste ist auch ohne die zweite nützlich:

1. ADR-0040. Vorher zu klären: Welche Karte hat Eingänge für Maßstäbe und für welche Signale. In der Kartentabelle
   steht bisher keine damit. Dazu, wo die Referenzmarken liegen.
2. **Stufe A, überwachen.** Die Achsen fahren wie bisher. Weicht der Maßstab weiter ab, als im Profil steht, halten alle
   an, und die Meldung nennt Achse und Abweichung. Verlorene Schritte fallen damit sofort auf. Ein abgezogenes Kabel oder
   ein stehender Maßstab ist ebenfalls eine Störung und nie „keine Abweichung“.
3. **Stufe B, regeln.** Die Karte fährt, bis der Maßstab die Stelle meldet, das gleicht Umkehrspiel und Wärme aus. Ein
   Maßstab, der falsch herum zählt, ließe die Achse davonlaufen. Deshalb gibt der Assistent Stufe B erst frei, wenn die
   Achse in Stufe A einmal langsam über den ganzen Weg gefahren ist und Richtung und Maß stimmten.
4. Referenzfahrt auf die Marke des Maßstabs, genauer als jeder Schalter.
5. Anzeige: Ist-Position vom Maßstab, in der Diagnose dazu die Abweichung je Achse.

*Dateien:* wie LP-17, dazu das Kartenmodell in `service/tests/hal/`. *Fertig, wenn* am echten LinuxCNC mit nachgebildeter
Karte verlorene Schritte, ein stehender, ein springender und ein falsch herum zählender Maßstab die Achse jedes Mal
anhalten, bevor sie weiter abweicht, als das Profil erlaubt.

---

## 8. Tests und Freigabe

| Stufe | Voraussetzung | Nachweis | Was der Betreiber selbst tut |
|---|---|---|---|
| **F1** Simulator | LP-1 bis LP-6, alle Integrationstests grün | CI, Nachprüfung durch einen unabhängigen Agenten | Einschalten, Referenzfahrt, Joggen, zwei Programme, Werkzeugwechsel, Stopp in jeder Lage |
| **F2** Elektrik ohne Motorleistung | LP-7 bis LP-9, E1 bis E6 entschieden | P13 mit der echten Karte wiederholt, soweit ohne Motoren möglich | Assistent Seite 1 bis 3: Karte, Not-Aus, jeder Schalter mit Drahtprobe |
| **F3** Achsen ohne Werkzeug | LP-10 bis LP-13, Z gegen Absinken gesichert (E7) | Protokoll des Assistenten | Seite 4 bis 8, dazu Not-Aus und Ausfälle in langsamer Fahrt mit gemessenem Auslauf |
| **F4** Zerspanen | LP-14, LP-15, keine offenen S1 und S2 | erneute Prüfung nach dem Prüfkonzept | Abnahme von F1 bis F3, dann Luftlauf, dann weiches Material |

**F1** nimmt der Betreiber ab, siehe [Abnahme F1](abnahme-f1.md).

**F2: noch nicht, aber die Software ist so weit.** P13 besteht mit einer nachgebildeten Karte, und seit LP-13 führen die
Seiten 1 bis 3 der Inbetriebnahme durch den Versuch. Es fehlt der Durchgang an einer echten Karte, für jeden Kartentyp
einzeln, nach dem ersten Abschnitt der
[Checkliste](../service/hardware-inbetriebnahme.md#karte-und-verdrahtung-motoren-stromlos-f2). Die Motoren bleiben dabei
stromlos.

**F3 nach LP-13: noch nicht, aber auch dafür ist die Software so weit.** Einrichtbetrieb, Nachweise, Referenzfahrt,
Nullpunkte, Antasten und Probelauf sind da und am echten LinuxCNC mit nachgebildeter Karte geprüft. Davor muss F2
bestanden und Z gegen Absinken gesichert sein (E7), und zwar mechanisch: „Parken und ausschalten“ hilft bei Not-Aus und
Stromausfall nicht.

Eine Freigabe ersetzt keine Sicherheitsabnahme. Ob die Maschine sicher ist,
entscheidet eine qualifizierte Person an der Hardware.

---

## 9. Risiken und offene Punkte

### 9.1 Risiken

| Risiko | Gegenmittel |
|---|---|
| **Nichts ist an Hardware geprüft.** Karte, Antriebe und Schalter waren nachgebildet | Freigabe nur stufenweise, Messungen durch den Assistenten, Nachprüfung mit der echten Karte vor F2 |
| **Auslauf der Achsen ist unbekannt.** Der Simulator kennt keine Massen. „Steht“ heißt dort: keine Schritte mehr | Auslauf und Absinken bei Not-Aus messen, bevor die Geschwindigkeit steigt (Checkliste, Schritt 8) |
| **Abschalten ohne vollständige Bremsung.** Bei 3000 mm/min hatte die Achse beim Abschalten je nach Lauf noch 1 bis 6 mm/s. Beim Joggen gibt es die Vorstufe nicht, sie wirkt laut Handbuch nur auf Programme | Danach gilt immer: neu referenzieren. Jog-Grenze im Profil niedrig halten |
| **Fehlauslösung der Freigabekette** auf einem überlasteten Rechner | Gemessen höchstens 71 ms bei doppelter Überlast, Grenzen 150 und 300 ms. Längster Takt steht in der Diagnose und im Protokoll |
| **LP-2 und LP-3 ersetzen den Kern des Service** | Zuerst die CI (LP-1). Alte Funktionen werden gelöscht, nicht parallel gepflegt. Die Prototypen zeigen den Zielzustand |
| **Neue LinuxCNC-Version ändert Felder oder Startablauf** | Version beim Start prüfen, unbekannte ablehnen. Eine neue Version erst nach grüner CI zulassen |
| **Z sinkt stromlos ab** | Nur Mechanik hilft (E7) |
| **Kiosk nur ohne Grafikkarte erprobt** | In LP-15 zuerst auf dem echten Rechner anzeigen lassen, 3D-Vorschau messen |

### 9.2 Was erprobt ist und was nicht

Von den 22 S1-Befunden ist die Lösung bei 18 erprobt, bei 1 teilweise und bei
3 nur entworfen (B-10, B-16, B-17: Statusstrom, Dialog und Bildschirmrahmen). Über
alle 65 Befunde sind es 28 erprobt, 7 teilweise, 30 Entwurf.

„Erprobt“ heißt: am echten LinuxCNC im Simulator vorgeführt. „Entwurf“ heißt: Die
Lösung ist beschrieben, aber noch nicht gebaut. Das betrifft vor allem
Oberfläche, Datenhaltung, Netzwerk und Installation, also gewöhnliche
Softwarearbeit ohne offene technische Frage.

### 9.3 Nur an der Maschine zu klären

- Pulszeiten, Störungsausgang und Freigabe der CL57Y-Antriebe
- Sollwerteingang, „Drehzahl erreicht“ und Registeradressen des S3a
- Nummer der Eingänge an den Schraubklemmen der gewählten Karte
- Auslauf jeder Achse, Absinken von Z, Hochlaufzeit der Spindel
- Echtzeitverhalten des Rechners unter Last
- Prellen und Wiederholgenauigkeit des Tasters

---

## 10. Rückverfolgung aller Befunde

Die Spalte „Lösung“ nennt den Abschnitt in Kapitel 5. „behoben“ heißt: umgesetzt und am
LinuxCNC-Simulator nachgewiesen, nicht an einer Maschine.

| Nr. | Stufe | Befund | Lösung | Paket | Nachweis | Stand |
|---|---|---|---|---|---|---|
| B-01 | S1 | Probelauf fährt auf volle Tiefe, Abheben nach dem Antasten fällt aus | I, J | LP-11, LP-12 | P07, P08 | behoben |
| B-02 | S1 | Antasten sucht in die falsche Richtung | I | LP-11 | P07 | behoben |
| B-03 | S1 | Während der Suchfahrt wirkt kein Stopp der Software | B, I | LP-3, LP-11 | P07 | behoben |
| B-04 | S1 | Werkzeuglänge hat das falsche Vorzeichen | I | LP-11 | P07 | behoben |
| B-05 | S1 | Längenmessung fährt nicht zum Messtaster | I | LP-11 | P07 | behoben |
| B-06 | S1 | Z-Antasten legt den Nullpunkt um den Kugelradius zu tief | I | LP-11 | P07 | behoben |
| B-07 | S1 | Zweites Referenzkommando lässt eine Achse weglaufen | D | LP-3 | P04 | behoben |
| B-08 | S1 | Referenzfahrt überfährt den Endschalter | K | LP-9 | P10, `test_mesa_machine.py` | behoben |
| B-09 | S1 | Ausfall von LinuxCNC bleibt unbemerkt, Stopp wirkt nicht | A, C | LP-2 | P01, P02 | behoben |
| B-10 | S1 | Anzeige friert unbemerkt ein | F | LP-5 | – | behoben |
| B-11 | S1 | Totmann versagt, wenn der Service ausgelastet ist | B | LP-3, LP-4 | P03, P11 | behoben |
| B-12 | S1 | Scheitert ein Jog-Kommando, stoppt nichts mehr | B, C | LP-3 | P02, P03 | behoben |
| B-13 | S1 | Ausschalten bleibt aus oder kommt zu spät | C | LP-2 (vorgezogen) | P02 | behoben |
| B-14 | S1 | Fahrendes Programm erscheint als pausiert oder als bereit | D | LP-3 | P04 | behoben |
| B-15 | S1 | Werkzeugwechsel wird nie erkannt | G | LP-3, LP-6 | P05 | behoben |
| B-16 | S1 | Enter setzt das Programm fort, auch auf „Programm stoppen“ | G, L | LP-6 | – | behoben (vorgezogen) |
| B-17 | S1 | Stopp-Knopf nur in einer Ansicht und dort nicht sichtbar | L | LP-7 | `frame.spec.ts` | behoben |
| B-18 | S1 | Kennzeichnung „PROBELAUF“ verschwindet sofort | J | LP-3, LP-12 | P08 | behoben |
| B-19 | S1 | Jede offene Webseite kann die Maschine fahren | M | LP-8 | `machine-access.spec.ts`, `test_access.py` | behoben |
| B-20 | S1 | Nach Not-Aus gilt die abgesunkene Z-Achse als referenziert | D, K | LP-3 | P10 | behoben |
| B-21 | S1 | Mesa-Generat ohne Schutz- und Zeitwerte | C, K | LP-9 | P13, `test_mesa_machine.py` | behoben |
| B-22 | S1 | Spindel kann nach einem Probelauf durch „Achse nullen“ anlaufen | J | LP-3, LP-12 | P08 | behoben |
| B-23 | S2 | Maschine lässt sich nicht einschalten (`EMCIO` fehlt) | A | LP-2 | P01 | behoben |
| B-24 | S2 | Start bricht nach 15 Sekunden ab | A | LP-2 | P01 | behoben |
| B-25 | S2 | Nach jedem Programmlauf ist die Bedienung gesperrt | D | LP-3 | P04 | behoben |
| B-26 | S2 | Mesa-HAL nicht ladbar, Pinmodell passt nicht zu den Karten | K | LP-9 | P13, `test_mesa_hal.py` | behoben |
| B-27 | S2 | Kommandos werden angenommen und wirken nicht | D | LP-3 | P04 | behoben |
| B-28 | S2 | Not-Aus im Programm wird als „Programm abgeschlossen“ gemeldet | D | LP-3 | P04 | behoben |
| B-29 | S2 | Zuletzt gesetzter Nullpunkt fehlt in Vorschau und nach Absturz | E, H | LP-3, LP-10 | P09, `test_zero_history_live.py`, `test_parameter_file.py` | behoben (nach einem Ausfall fragt der Startdialog in jedem Nullpunktsystem einmal) |
| B-30 | S2 | Profilwechsel leert Nullpunkte und Werkzeugtabelle | H | LP-10 | `test_machine_data.py`, `test_app.py` | behoben (beides gehört zur Maschine, erkannt an ihrem Namen) |
| B-31 | S2 | Geänderte Profildatei wirkt nach dem ersten Start nicht | H | LP-9 | `test_app.py`, `test_runtime_supervisor.py` | behoben (die Steuerung bleibt aus, bis jemand entscheidet, welches Profil gilt) |
| B-32 | S2 | Antasten liefert praktisch nie ein Ergebnis | I | LP-11 | P07 | behoben |
| B-33 | S2 | Meldungen gehen verloren oder bleiben für alle hängen | F | LP-5 | – | behoben |
| B-34 | S2 | Ein unsinniger Umrichterwert legt die Oberfläche lahm | F | LP-5 | – | behoben |
| B-35 | S2 | LAN-Freigabe: PIN und Rollen schützen kaum | M | LP-8 | `test_network_access.py` | behoben |
| B-36 | S2 | Laufendes Programm lässt sich löschen | E | LP-4 | `test_program_start.py` | behoben |
| B-37 | S2 | Profile und G-Code können Befehle und Dateien einschleusen | M | LP-4, LP-8 | `test_program_store.py`, `test_custom_hal.py`, `test_starter.py`, `test_system_units.py` | behoben, der Weg über `rtapi_app` mit LP-15 |
| B-38 | S2 | Vorschau eines Endlosprogramms füllt den Speicher | B | LP-4 | P11 | behoben |
| B-39 | S2 | Expertenmodus verwirft Eingaben | L | LP-9, LP-14 | `configuration-view.test.tsx`, `machine.spec.ts` | behoben (Zeichen für Zeichen seit LP-9, B-194, der Editor mit Zeilennummern und Suche mit LP-14) |
| B-40 | S2 | Programmeditor überschreibt ohne Rückfrage | L | LP-7, LP-14 | `test_unseen_text.py`, `program-view.test.tsx`, `machine.spec.ts` | behoben (auch beim Hochladen, und der Service lehnt es selbst ab) |
| B-41 | S2 | Werkzeuglänge kann als 0 übernommen werden | H | LP-10 | `test_tool_table.py`, `test_tools_live.py` | behoben (die Länge rechnet der Service gegen eine Bezugshöhe) |
| B-42 | S2 | Werkzeugwechsel-Dialog verschwindet nach fünf Meldungen | F | LP-5 | – | behoben |
| B-43 | S2 | Tastatur und Referenzfahrt ohne Rückfrage lösen Bewegung aus | L | LP-5, LP-7 | `setup-view.test.tsx`, `frame-behaviour.spec.ts` | behoben |
| B-44 | S2 | Großes Programm legt die Oberfläche lahm | L | LP-4 (vorgezogen) | `program-source.test.tsx` | behoben |
| B-45 | S2 | Inbetriebnahme-Checkliste ist nicht durchführbar | L, N | LP-7, LP-13 | P10, `test_setup_mode_live.py`, `card.spec.ts` | behoben (Einrichtbetrieb, jede Prüfung mit Nachweis, Checkliste neu) |
| B-46 | S2 | Drahtbruch an Not-Aus- und Endschaltern bleibt unbemerkt | K | LP-9 | P13, `test_mesa_machine.py` | behoben |
| B-47 | S2 | Update kann eine laufende Bewegung abbrechen | O | LP-8 (vorgezogen), LP-15 | `test_installer.py`, `installation_check.py` | behoben |
| B-48 | S3 | `update.sh` scheitert immer an Git | O | LP-8 (vorgezogen), LP-15 | `test_installer.py`, `installation_check.py` | behoben (auf der Maschine gibt es keine Kopie von git mehr) |
| B-49 | S3 | Installation nach Anleitung gelingt nicht | O | LP-8, LP-15 | P14, `test_screen.py`, `installation_check.py` | behoben (in einer frischen virtuellen Maschine, vom Installieren bis zum Bild auf dem Schirm) |
| B-50 | S3 | Der Dienst schreibt kein Protokoll | A | LP-2 | – | behoben |
| B-51 | S3 | Not-Aus und veraltete Werte fallen nicht auf | L | LP-7 | `frame.test.tsx`, `diagnostics-view.test.tsx` | behoben |
| B-52 | S3 | Profilprüfung lässt Unsinn durch | K | LP-9 | `test_profile.py` | behoben |
| B-53 | S3 | Assistent führt nicht zu einem lauffähigen Mesa-Profil | N | LP-13 | `card.spec.ts` | behoben (vom leeren Profil bis zur nachgewiesenen Maschine) |
| B-54 | S3 | Kartenerkennung meldet immer „nicht erreichbar“ | K | LP-9 | `test_card_detection.py` | behoben |
| B-55 | S3 | Aktivierung blockiert lange und meldet Falsches | A | LP-2 | – | behoben |
| B-56 | S3 | Alte Antastergebnisse bleiben unbegrenzt gültig | I | LP-11 | `test_probe_commands.py` | behoben |
| B-57 | S3 | Sehr kleine Zahlen machen G-Code ungültig | H | LP-10 | `test_tool_table.py`, `test_tools_live.py`, `test_operations.py` | behoben (immer sechs Nachkommastellen) |
| B-58 | S3 | Mitgelieferte Schemata sind unvollständig | P | LP-1 | – | behoben |
| B-59 | S3 | Keine automatische Prüfung (CI) | P | LP-1 | Prüfbericht 8.5 | behoben |
| B-60 | S3 | Tests übersehen die Hälfte der Fehler und schützen falsche | P | LP-1 | – | behoben |
| B-61 | S3 | Schnellstart und Projektbericht stimmen nicht | P | LP-1 | – | behoben |
| B-62 | S3 | Fortschritt und Restzeit sind bei Schleifen falsch | E | LP-4 | P15 | behoben |
| B-63 | S3 | Neue Werkzeugtabelle kommt gelegentlich nicht an | H | LP-10 | `test_tools_live.py` | behoben (100 Tabellen direkt nach einer abgelehnten Zeile kamen alle an) |
| B-64 | S4 | 23 Meldungen zu Entwicklungsabhängigkeiten | M | LP-8 | `dependencies.yml` | behoben |
| B-65 | S4 | Texte, toter Code, Lizenzhinweise | L, O | LP-7, LP-15 | `messages.test.tsx`, `test_starter.py` | behoben (aiohttp läuft nie im selben Prozess wie LinuxCNC, siehe [Lizenzen](../lizenzen.md)) |
| B-66 | **S1** | Ein Schritt nach minus fährt nach plus | D | LP-3 | Meilenstein 2 | behoben |
| B-67 | **S1** | Programm beginnt in einem anderen Zustand als seine Vorschau | E | LP-3 | `test_program_run.py` | behoben |
| B-68 | **S1** | Gehaltener Jog läuft nach dem Loslassen weiter | B, L | LP-3 | `continuous-jog.test.tsx` | behoben |
| B-69 | **S1** | Nach Einzelschritten liest LinuxCNC hinter dem Programmende weiter | D | LP-3 | `test_program_run.py` | behoben |
| B-70 | **S1** | Nach einem Programmfehler drehen Spindel und Pumpe weiter | D | LP-3 | `test_program_run.py` | behoben |
| B-71 | S2 | Jede Vorschau schreibt in die Nullpunktdatei der laufenden Steuerung | B | LP-4 | `test_preview_process.py` | behoben |
| B-72 | S2 | Vorschau rechnet mit fremden Werkzeugen und vom falschen Ort aus | E | LP-4 | `test_program_start.py` | behoben |
| B-73 | **S1** | G-Code führt beliebige Befehle des Rechners aus, schon in der Vorschau | M | LP-4 | `test_program_start.py` | behoben |
| B-74 | S2 | Bögen, die über den Verfahrweg ragen, starten | E | LP-4 | `test_program_start.py` | behoben |
| B-75 | **S1** | Zweiter Start in G55 fährt mit G54 | E | LP-4 | `test_program_start.py` | behoben (Warnung) |
| B-76 | S2 | `G53 G0 Z0` scheitert bei jedem zehnten Nullpunkt mitten im Programm | E | LP-4 | `test_program_start.py` | behoben |
| B-77 | S2 | Die 3D-Vorschau baut sich bei jeder Zeile neu auf und hält den Browser an | L | LP-4 | `preview-canvas.test.tsx` | behoben |
| B-78 | S2 | Programmansicht zeigt nach einem Upload den alten Text, „Speichern“ vernichtet den neuen | L | LP-4 | `program-view.test.tsx` | behoben |
| B-79 | S2 | Der Editor speichert einen Entwurf in ein anderes Programm | L | LP-4 | `program-view.test.tsx` | behoben |
| B-80 | S2 | „Stopp“ springt genau beim Start bis zu 87 Pixel weit | L | LP-4 | `execute-view.test.tsx` | behoben |
| B-81 | **S1** | Nach einem Stopp rechnet LinuxCNC mit anderem Nullpunkt, anderer Werkzeuglänge oder Einheit, als angezeigt wird, oder relativ statt absolut | D | LP-4 | `test_after_an_abort.py` | behoben |
| B-82 | S2 | Die Vorschau zeigt nach einem Werkzeugwechsel, bei `M61`, `M99` und manchen vollen Kreisen eine andere Bahn, als die Maschine fährt | E | LP-4 | `test_checked_path.py` | behoben |
| B-83 | S2 | Die Vorschau rechnet Werte, die von einem früheren Programm übrig sind, als 0 | E | LP-4 | `test_checked_path.py` | behoben (Warnung) |
| B-84 | S2 | Eine Meldung, die LinuxCNC mitten im Umlaut abschneidet, lässt den Leser abstürzen | F | LP-4 | `test_program_run.py` | behoben |
| B-85 | S2 | Speichern auf einer langsamen Platte hält jeden Stopp auf | D | LP-4 | `test_program_http.py` | behoben |
| B-86 | **S1** | LinuxCNC lässt einen Weg im Vorschub aus, der im Satz eines `M6` oder `M66` oder vor einem `G10 L0` steht | E | LP-4, LP-6 | `test_checked_path.py` | behoben (Start gesperrt) |
| B-87 | **S1** | Nach einem Stopp in `M98 … L` wiederholt das nächste Programm falsch oft | E | LP-4 | `test_checked_path.py` | behoben (Start gesperrt) |
| B-88 | **S1** | Bei `G64 P` lässt LinuxCNC volle Umdrehungen eines Bogens aus und sticht geradeaus ein | E | LP-4 | `test_checked_path.py` | behoben (Start gesperrt) |
| B-89 | **S1** | LinuxCNC fährt Splines anders als gezeigt oder gar nicht | E | LP-4 | `test_checked_path.py` | behoben (Start gesperrt) |
| B-90 | S2 | Nach Not-Aus im Lauf und Ausschalten gilt ein Nullpunkt, den das Programm nie erreicht hat | D | LP-4 | `test_control_start.py` | behoben |
| B-91 | S2 | LinuxCNC rundet jede Ecke, so weit es will, und die Vorschau zeigt sie scharf | E | LP-4 | `test_checked_path.py` | behoben |
| B-92 | S2 | LinuxCNC lässt einen vollen Kreis nach einem Halbkreis je nach Rundung aus | E | LP-4 | `test_checked_path.py`, `test_arcs.py` | behoben (Start gesperrt) |
| B-93 | **S1** | Mit `G41` oder `G42` lässt LinuxCNC volle Kreise aus, eine Helix wird zum Stich | E | LP-4 | `test_checked_path.py` | behoben (Start gesperrt) |
| B-94 | S2 | „Stopp“ schaltet eine Maschine, die lange bremst, mitten im Bremsen aus | B | LP-5 | `test_heavy_machine.py` | behoben |
| B-95 | S2 | „Werkzeug anlegen“ ersetzt nach einem Verbindungsabriss die ganze Werkzeugtabelle | L | LP-5 | `tools-view.test.tsx` | behoben. Seit LP-10 lehnt auch der Service ab, wenn sich die Tabelle geändert hat, seit der Bediener sie vor sich hatte |
| B-96 | **S1** | Ein Doppelklick bestätigt auch den nächsten Werkzeugwechsel, ungelesen | L | LP-5 | `press-guard.test.tsx` | behoben |
| B-97 | **S1** | Ein gehaltener Jog fährt an einer trägen Leitung nach dem Loslassen weiter | B | LP-5 | `test_command_stream.py` | behoben |
| B-98 | S2 | Hängt die Festplatte, fährt ein Programm nach dem Ende des Service weiter | B | LP-5 | `test_app.py` | behoben |
| B-99 | **S1** | „Stopp“ wirkt nicht, solange ein anderer Finger den Bildschirm berührt | L | LP-5 | `stop-button.test.tsx` | behoben |
| B-100 | **S1** | Pfeiltasten bewegen eine Achse, während man eine Liste oder einen Regler bedient | L | LP-5 | `setup-view.test.tsx` | behoben |
| B-101 | S2 | Mit zwei Fingern vergrößert liegt „Stopp“ außerhalb des Bildschirms | L | LP-5 | `safety-styles.test.ts` | behoben |
| B-102 | S3 | Ein Doppeltipp bestätigt Rückfragen ungelesen | L | LP-5 | `press-guard.test.tsx` | behoben |
| B-103 | S3 | „Stopp“ mit der Leertaste wirkt erst beim Loslassen | L | LP-5 | `stop-button.test.tsx` | behoben |
| B-104 | S2 | Nach einem abgebrochenen Werkzeugwechsel fährt das nächste Programm mit dem falschen Werkzeug, und niemand fragt | G | LP-6 | `test_tool_change.py` | behoben |
| B-105 | **S1** | Nach `G40` ohne Weg fährt Z vor dem Werkzeugwechsel schräg nach oben, in die fertige Kontur | E | LP-6 | `test_tool_change.py`, `test_checked_path.py` | behoben (Start erst nach Rückfrage) |
| B-106 | **S1** | Ein Druck auf „Programm stoppen“ geht verloren, wenn der Dialog im selben Augenblick verschwindet | L | LP-6 | `connection.test.tsx` | behoben |
| B-107 | **S1** | Steht eine Achse auf ihrem Referenzschalter oder klemmt er, fährt die Referenzfahrt andersherum los, bis zum doppelten Verfahrweg | K | LP-7 | `test_homing.py`, `test_homing_watch.py`, `test_commands.py`, `setup-view.test.tsx` | behoben (Start erst nach Rückfrage, dann überwacht) |
| B-108 | S2 | Eine Lücke in der Reihenfolge der Referenzfahrt lässt Achsen aus, ohne Meldung | K | LP-7 | `test_profile.py` | behoben |
| B-109 | **S1** | Wischen oder Antippen stellt Vorschub und Spindel auf bis zu 200 % | L | LP-7 | `override-slider.test.tsx`, `frame-hands.spec.ts` | behoben |
| B-110 | S2 | Eine gehaltene Eingabetaste führt eine MDI-Zeile mehrmals aus | L | LP-7 | `mdi-history.test.tsx`, `frame-hands.spec.ts` | behoben |
| B-111 | **S1** | LinuxCNC selbst nimmt aus dem Netz Kommandos an, ohne PIN und am Service vorbei | M | LP-7 | `test_control_start.py` | behoben |
| B-112 | **S1** | F7, Strg+F und Strg+P legen etwas vom Browser über „Stopp“ | L | LP-7 | `browser-keys.test.ts` | behoben |
| B-113 | S2 | Ein zweites „Fortsetzen“ auf einer trägen Leitung überfährt das nächste `M0` | L | LP-7 | `execute-view.test.tsx`, `test_command_stream.py` | behoben |
| B-114 | S2 | Nach einem Abriss sagt niemand, dass eine MDI-Zeile vielleicht schon gefahren ist | L | LP-7 | `mdi-history.test.tsx` | behoben |
| B-115 | S2 | Ein spätes Speichern oder Hochladen tauscht das gewählte Programm aus | L | LP-7 | `program-view.test.tsx` | behoben |
| B-116 | **S1** | Mit einem losen Referenzschalter gilt eine Achse als referenziert und steht ganz woanders, ohne Meldung | K | LP-7 | `test_homing.py`, `test_homing_watch.py` | weitgehend behoben (höchstens 5 % bleiben, gerechnet) |
| B-117 | S2 | Nach einem Not-Aus mitten in „Alle Achsen referenzieren“ lässt sich die Maschine erst nach einem Neustart des Service wieder einschalten | K | LP-7 | `test_homing.py`, `test_operations.py` | behoben |
| B-118 | S2 | Die von Hand übernommene Werkzeuglänge hängt vom gewählten Koordinatensystem ab, und die Oberfläche sagt es nicht | H | LP-10 | `test_tool_table.py`, `test_tools_live.py`, `machine.spec.ts` | behoben (gerechnet wird in Maschinenkoordinaten) |
| B-119 | **S1** | Ein Programm ohne `G43` fährt um die ganze Werkzeuglänge zu tief, wenn Z mit Längenkorrektur gesetzt ist, und niemand fragt. Nach jedem Neustart und bei Eilgängen fiel es erst der Gegenprüfung auf | E | LP-8 | `test_program_start.py`, `test_program_check.py`, `test_preview.py` | behoben (Start erst nach Rückfrage) |
| B-120 | **S1** | `G88` hält in der Tiefe und fährt danach seitwärts weiter, `G87` sticht neben der Bohrung ein, `G74` und `G84` kehren die Spindel ohne Kopplung um | E | LP-8 | `test_preview.py`, `test_program_check.py` | behoben (`G87`, `G88` gesperrt, sonst Rückfrage) |
| B-121 | **S1** | Ein neuer Start nach „Stopp“ im Werkstück zieht den Fräser im Eilgang quer hindurch, und niemand fragt | E | LP-8 | `test_program_start.py`, `test_approach.py` | behoben (Rückfrage nach jedem abgebrochenen Lauf, sonst soweit am Programm zu erkennen) |
| B-122 | S3 | Unter `G20` steht der Vorschub 25-mal zu klein auf dem Bildschirm | F | LP-8 | `test_status_truth.py`, `test_readings.py` | behoben |
| B-123 | **S1** | Meldung und Startdialog raten nach einem abgebrochenen Wechsel nur zu `M61`. Dann gilt die Länge des alten Werkzeugs weiter | G | LP-8 | `test_operations.py`, `test_program_check.py` | behoben |
| B-124 | **S1** | Ein „Stopp“ lässt `G52` und `G92` stehen. Der nächste Start fährt um so viel versetzt, auch in der Tiefe, und niemand fragt | E | LP-8 | `test_known_zero_points.py`, `test_zero_questions.py` | behoben (Rückfrage) |
| B-125 | S2 | Endet die letzte Anmeldung des Kontos `xorian`, löscht das System LinuxCNC nach 10 s den gemeinsamen Speicher, auch mitten im Programm | O | LP-8 | `test_system_units.py` | behoben (seit LP-15 meldet sich unter keinem der Konten mehr jemand an) |
| B-126 | S2 | Bekommt der Rechner einen anderen Namen, zeigt der Kiosk nur noch einen Hinweis von Chromium, ohne „Stopp“ | O | LP-8 | `test_screen.py` | behoben (seit LP-15 zeigt ein eigenes Fenster die Seite) |
| B-127 | S2 | Fällt bis zu 36 s nach dem Holen einer neuen Fassung der Strom aus, sind die Skripte leer, mit denen der Bildschirm startet, und kein Update geht mehr | O | LP-8 | `test_installer.py`, `installation_check.py` | behoben, seit LP-15 ohne Rest: Umgeschaltet wird mit einem einzigen Umbenennen ([Anleitung](../service/installation.md#update)) |
| B-128 | **S1** | Ein Programm verstellt mit `G10` einen Nullpunkt oder seine Drehung, mit `G28.1` die Stelle für `G28`. Nach „Stopp“ und Programmende bleibt das so, und niemand fragt | E | LP-8 | `test_known_zero_points.py`, `test_zero_points.py` | behoben (Rückfrage) |
| B-129 | **S1** | „auf 0 setzen“ rechnet eine übrig gebliebene Verschiebung mit ein. Nimmt das nächste Programm sie zurück, fräst es um so viel daneben | E | LP-8 | `test_known_zero_points.py`, `test_operations.py` | behoben |
| B-130 | **S1** | Nach einem abgebrochenen Lauf im hohen Teil fährt ein Programm für ein flacheres mitten hindurch, ohne Frage | E | LP-8 | `test_known_zero_points.py`, `test_approach.py` | behoben (Rückfrage, bis Z einmal ganz oben war) |
| B-131 | **S1** | Geht ein Bohrzyklus nach einem Werkzeugwechsel oder in `G55` weiter, sticht er mit falscher Länge oder falschem Nullpunkt ein, ohne Frage | E | LP-8 | `test_checked_path.py`, `test_preview.py` | behoben (Rückfrage) |
| B-132 | **S1** | Ändert ein Programm mit `G10 L1` eine Werkzeuglänge, rechnet auch das nächste damit. Die Werkzeugtabelle zeigt weiter die alte, und niemand fragt | E | LP-8 | `test_program_start.py`, `test_program_check.py` | behoben (Rückfrage) |
| B-133 | S2 | `M3` ohne `S` nimmt die Drehzahl des vorigen Programms, auch die eines viel kleineren Fräsers, und niemand fragt | E | LP-8 | `test_program_start.py`, `test_preview.py` | behoben (Rückfrage) |
| B-134 | **S1** | Eine Längenkorrektur mit `G43.1 X…` gilt nach dem Programm weiter. Das nächste fährt um so viel daneben, und niemand fragt | E | LP-8 | `test_program_start.py`, `test_preview.py` | behoben (Rückfrage) |
| B-135 | **S1** | Nach `T3 M6` gilt noch die Länge von T1. „Z auf 0 setzen“ rechnet damit, und mit `G43 H3` fährt T3 danach um den Unterschied zu tief | E | LP-8 | `test_operations.py`, `test_known_zero_points.py` | behoben (gesperrt, in MDI Rückfrage) |
| B-136 | **S1** | „Länge übernehmen“ rechnet eine übrig gebliebene Verschiebung mit ein. Mit der falschen Länge in der Tabelle fährt das Werkzeug zu tief | F | LP-8 | `tools-view.test.tsx`, `test_readings.py` | behoben (gesperrt, solange eine gilt) |
| B-137 | **S1** | Ein kleines Programm, das Z nur einen Millimeter hebt, löscht nach einem Abbruch die Warnung, dass der Fräser noch im Teil steckt | E | LP-8 | `test_operations.py`, `test_known_zero_points.py` | behoben |
| B-138 | **S1** | Die Startprüfung verfolgt jeden Nullpunkt einzeln und übersieht, was erst zusammen zählt, etwa einen, der nur mit seiner Verschiebung stimmt | E | LP-8 | `test_comparison.py`, `test_checked_path.py`, `test_known_zero_points.py` | behoben (Vergleich der Wege) |
| B-139 | **S1** | „auf 0 setzen“ in `G55` nimmt auch eine Verschiebung zurück, die der Bediener selbst gesetzt hat. Ein Teil, das er in `G54` mit `G92` genullt hat, liegt dann daneben | E | LP-8 | `test_operations.py`, `test_known_zero_points.py` | behoben |
| B-140 | **S1** | `G10 L20 Z0` gleich nach `G92 Z0` setzt keinen neuen Nullpunkt. Nimmt `G52 Z0` die Verschiebung zurück, fährt ein Werkzeug ohne `G43` um seine Länge zu tief, ohne Frage | E | LP-8 | `test_zero_height.py` | behoben (Rückfrage) |
| B-141 | S2 | `update.sh` rät, beide Dienste anzuhalten, und lehnt dann eine Installation von vor LP-8 ab. Die Maschine bleibt ohne Bildschirm | O | LP-8 | `test_installer.py` | behoben |
| B-142 | S3 | Kommt eine neue Fassung halb an, bleiben neue Dateien leer, oder `install.sh` und `update.sh` verweisen aufeinander. Einen Ordner mit fremdem Besitzer lehnt `install.sh` als „unvollständig“ ab | O | LP-8 | `test_installer.py` | behoben |
| B-143 | S2 | Der Ausweg nach einem Stromausfall führt nicht hinaus: `install.sh` rät, den Ordner umzubenennen, in dem das laufende Programm liegt. Fehlt danach das Netz, bleibt die Maschine ohne Bildschirm. Und die Befehle der Anleitung lehnt git bei einer Installation von vor LP-8 ab | O | LP-8 | `test_installer.py` | behoben |
| B-144 | S2 | Fehlt den Skripten nach dem Kopieren des Ordners das Recht zum Ausführen, richtet `install.sh` alles ein, und der Kiosk startet nie. Sind die Rechte nur anders, scheitert jedes Update an „lokalen Änderungen“ | O | LP-8 | `test_installer.py` | behoben |
| B-145 | **S1** | Beim verlangten Wechsel setzt jemand das Werkzeug ein und drückt dann „Stopp“, weil Z noch nicht genullt ist. LinuxCNC rechnet weiter mit der Länge des alten, und das neue fährt um den Unterschied zu tief | E | LP-8 | `test_tool_change.py`, `test_operations.py` | behoben (gesperrt, in MDI Rückfrage) |
| B-146 | **S1** | Hat ein Programm den Nullpunkt verstellt und tippt der Bediener danach `G52 X60`, gilt der falsche Ort als gewollt, und niemand fragt. Wer mit `G52` arbeitet, wird dagegen jedes Mal unnötig gefragt | E | LP-8 | `test_program_runner.py`, `test_zero_points.py`, `test_known_zero_points.py` | behoben |
| B-147 | S2 | Selten: Beim Nullen gilt ein Versatz zur Seite (`G43.1`), eine Länge aus `G10 L1` oder bei negativer Länge gar keine, oder ein zweites Gerät prüft im selben Augenblick. Danach liegt der Nullpunkt daneben | E | LP-8 | `test_operations.py`, `test_program_runner.py` | behoben (gesperrt, Rückfrage oder Hinweis) |
| B-148 | **S1** | Wer mit `G52` in zwei Schraubstöcken arbeitet: Derselbe Betrag im zweiten zählt nicht, und Nullen im zweiten gilt als Zurücknehmen im ersten. Das nächste Programm bohrt 60 mm daneben, ohne Frage. Im gedrehten System macht `G52 Y20` auch eine Verschiebung in X bekannt | E | LP-8 | `test_known_zero_points.py`, `test_program_runner.py`, `test_zero_points.py` | behoben (Gedächtnis neu gefasst) |
| B-149 | **S1** | Ändert sich beim Nullen in MDI keine Zahl, weil das Werkzeug schon auf der angezeigten Null steht, fällt eine Verschiebung aus einem Programm nicht auf. Ebenso wenig, was ein gescheiterter Start verstellt hat, während die letzte Zeile des Bedieners noch zählte. Und in gedrehten Systemen wandert die Null auf Wegen, die niemand nennt | E | LP-8 | `test_operator_model.py`, `test_known_zero_points.py`, `test_zero_points.py` | behoben (Rückfrage) |
| B-150 | S2 | „Git kann den Ordner nicht lesen“ holt die Fassung von `main`, solange LP-8 noch auf seinem Zweig liegt. Der Kiosk öffnet danach eine Seite ohne Zugang. Nach `git pull` von Hand und einem Stromausfall scheitert jedes weitere Update, selten löscht der Rat `git reset --hard` das ganze Programm. Zweimal eingegeben, nimmt der Tauschbefehl den Bestand von git ganz weg | O | LP-8 | `test_installer.py` | behoben |
| B-151 | **S1** | Am einen Gerät tippt jemand `G52 X60`, am anderen drückt gleich danach jemand einen Knopf, und LinuxCNC lehnt ihn ab. Die Verschiebung ist damit vergessen. Nimmt das nächste Programm sie zurück, bohrt es 60 mm daneben, ohne Frage | E | LP-8 | `test_known_zero_points.py`, `test_program_runner.py`, `test_zero_points.py` | behoben |
| B-152 | **S1** | Bricht ein „Stopp“ eine MDI-Zeile vor ihrem Ende ab (`G4 P1 G92.1`), gilt sie trotzdem als ausgeführt. Die Verschiebung, die sie zurücknehmen sollte, bleibt und zählt als bekannt | E | LP-8 | `test_known_zero_points.py`, `test_operations.py`, `test_zero_points.py` | behoben (Rückfrage) |
| B-153 | S3 | Wer die Anzeige zum Messen mit `G92 X0` nullt und mit `G92.1` zurückgeht, wird trotzdem gefragt, und der Rat ist, den richtigen Nullpunkt neu zu setzen. Drei andere Sätze nennen das falsche Koordinatensystem oder raten zu etwas, das nichts ändert | E | LP-8 | `test_known_zero_points.py`, `test_zero_questions.py`, `test_operator_model.py` | behoben |
| B-154 | **S1** | Selten: Der Bediener nullt in MDI, solange noch eine Verschiebung aus einem Programm gilt, bestätigt das im Startdialog und nimmt sie danach zurück. Die Null liegt um so viel tiefer, ohne Frage. Oder das Programm arbeitet in zwei Koordinatensystemen, und der Dialog nennt nur die Verschiebung für alle, nicht, was in einem davon noch woanders liegt. Bestätigt, fragt danach niemand mehr | E | LP-8 | `test_known_zero_points.py`, `test_zero_points.py`, `test_zero_questions.py`, `test_operator_model.py` | behoben (Rückfrage, vollständiger Satz) |
| B-155 | S2 | Ist der Zweig, dem eine Installation folgt, in `main` übernommen, meldet `update.sh` jedes Mal Erfolg und holt nie wieder etwas. Fällt der Strom beim Wechseln des Zweigs oder nach `git pull` von Hand aus, führt die Anleitung nicht mehr heraus | O | LP-8 | `test_installer.py` | behoben, `update.sh` wechselt von selbst zu `main` und verwirft dabei nichts Eigenes |
| B-156 | S2 | Selten: Fällt beim Wechseln der Fassung von Hand der Strom aus, ist `require-rest.sh` leer und hält jede Maschine für ruhend. Das nächste Update startet den Dienst mitten in der Fahrt neu | O | LP-8 | `test_installer.py` | behoben (abgelehnt) |
| B-157 | **S1** | Wechselt ein Programm das Koordinatensystem (`G55`), hält die Vorschau die Verschiebung des Bedieners für eine des Programms. Hat er sie einmal bestätigt, fragt danach niemand mehr nach ihr. Das nächste Programm bohrt 60 mm daneben und 4 mm zu tief | E | LP-8 | `test_preview.py`, `test_checked_path.py`, `test_operator_model.py` | behoben |
| B-158 | **S1** | `G92.1` gilt immer als Ende einer Messung. Es nimmt aber auch das eigene `G52 X60` von davor zurück, oder den Nullpunkt, mit dem er schon gefräst hat. Das nächste Programm bohrt bis 60 mm daneben und 5 mm zu tief, ohne Frage. Kommt sie doch, rät sie zum falschen Betrag oder verschweigt, dass ein Programm den Nullpunkt verstellt hat | E | LP-8 | `test_known_zero_points.py`, `test_zero_points.py`, `test_zero_questions.py`, `test_program_runner.py`, `test_operator_model.py` | behoben (Rückfrage, vollständiger Satz) |
| B-159 | **S1** | Eine in MDI getippte Verschiebung zählt nur für das Koordinatensystem, das gerade gilt, und nach jedem Programm ist das G54. Wer in G55 arbeitet und `G52 X60 Z-3` tippt, bestätigt sie dort. Das nächste Programm für G54 fährt 60 mm daneben und 3 mm zu tief, ohne Frage. Bei zwei Schraubstöcken löscht der Rat für den einen, was für den anderen galt | E | LP-8 | `test_known_zero_points.py`, `test_zero_points.py`, `test_program_runner.py`, `test_comparison.py`, `test_operator_model.py` | behoben (eine Frage je Koordinatensystem nach jeder getippten Verschiebung) |
| B-160 | **S1** | Auch nach B-158 nimmt `G92.1` das eigene `G52` auf manchen Wegen ohne Frage zurück: in einem anderen Koordinatensystem gemessen, zweimal getippt oder nach einer abgebrochenen Zeile. Der Dialog nennt manchmal die Beträge eines älteren `G92` oder verschweigt eine Achse. Was ein Programm mit `G92.3` zurückholt, zählt als seine eigene Verschiebung. Und wer nach einem Programm für G55 dem Rat folgt, den Nullpunkt neu zu setzen, überschreibt den für G54 | E | LP-8 | `test_known_zero_points.py`, `test_zero_questions.py`, `test_program_runner.py`, `test_preview.py`, `test_checked_path.py`, `test_operator_model.py` | behoben |
| B-161 | **S1** | Wer `G52 X60 Z4` eingibt und dann etwas misst, bevor er zum ersten Mal startet, verliert es mit `G92.1` ohne ein Wort. Das Programm bohrt 60 mm daneben und 4 mm zu tief. Ebenso nach einem abgebrochenen Startdialog, in einem anderen Koordinatensystem gemessen oder mit `G92 X0 Y0 Z0` genullt | E | LP-8 | `test_known_zero_points.py`, `test_zero_points.py`, `test_program_runner.py`, `test_operator_model.py` | behoben (bleibt vermerkt, bis er den Nullpunkt wieder sieht) |
| B-162 | **S1** | Räumt ein bestätigtes Programm am Ende mit `G92.1` auf und fährt dann noch zur Seite, gilt das Aufgeräumte als gesehen. Dasselbe Programm noch einmal bohrt am selben Teil 60 mm daneben und 4 mm zu tief, ohne Frage. Auch in Achsen, die das bestätigte Programm gar nicht fährt, gelten Nullpunkt und Verschiebung danach als gesehen | E | LP-8 | `test_known_zero_points.py`, `test_zero_points.py`, `test_program_runner.py`, `test_preview.py`, `test_operator_model.py` | behoben |
| B-163 | S2 | Ohne Vorschau weiß niemand, in welchem Koordinatensystem ein Programm arbeitet. Trotzdem gilt danach alles als bestätigt, was der Dialog nannte, und das nächste fährt in G54 still daneben. Der Dialog rät außerdem, die Nullpunkte aller neun Systeme neu zu setzen | E | LP-8 | `test_known_zero_points.py`, `test_zero_points.py`, `test_program_runner.py`, `test_zero_questions.py`, `test_operator_model.py` | behoben (fragt bei jedem Start) |
| B-164 | S2 | Nach einem Update zählt die alte Notiz über die Nullpunkte manchmal nicht mehr. Dann gilt alles als bekannt, auch was ein Programm verstellt hat: G54 lag still 45 mm daneben | E | LP-8 | `test_parameter_file.py`, `test_zero_points.py`, `test_known_zero_points.py`, `test_operator_model.py` | behoben (eine Frage je Koordinatensystem) |
| B-165 | **S1** | Was der Bediener in einem Zug tippt, gilt als eins. Er tippt `G52 X60 Z4` für das zweite Teil und danach `G92.1`, um „ein altes `G92`“ aufzuräumen. Damit ist auch sein `G52` weg, und das Programm bohrt ohne Frage am ersten Teil, 60 mm daneben und 4 mm zu tief. Ebenso, wenn dazwischen ein zweites Gerät tippt oder jemand ein anderes Programm lädt | E | LP-8 | `test_known_zero_points.py`, `test_zero_points.py`, `test_program_runner.py`, `test_operator_model.py` | behoben (jede getippte Verschiebung ist eine Frage, auch zurückgenommen) |
| B-166 | **S1** | Er fräst das zweite Teil mit `G52 X60 Z4`, nullt danach das nächste erste, während die Verschiebung noch gilt, und tippt für das zweite dieselbe Zeile. Sie ändert nichts, und das Programm bohrt ohne Frage noch einmal ins erste Teil | E | LP-8 | `test_known_zero_points.py`, `test_zero_points.py`, `test_zero_questions.py`, `test_operator_model.py` | behoben (Rückfrage, und der Satz sagt, dass die Verschiebung dort schon galt) |
| B-167 | **S1** | Ein Programm für G55 fährt zuerst in G54 nach oben oder parkt am Ende dort. Danach gilt auch G54 als gesehen, mit allem, was dort verschoben oder verstellt ist, und das nächste Programm für G54 bohrt still 60 mm daneben. Wer den falschen Schraubstock genullt hat, wird aus demselben Grund nicht gefragt. Und nimmt ein Programm die Verschiebung zurück, bevor es fräst, gilt sie trotzdem als gesehen | E | LP-8 | `test_known_zero_points.py`, `test_preview.py`, `test_zero_points.py`, `test_program_runner.py`, `test_operator_model.py` | behoben (gesehen ist nur, was gefräst wurde) |
| B-168 | S2 | Nach jedem Programm gilt G54. Wer dann am Teil für G55 mit `G92 X0 Y0 Z0` nullt, hat G54 genullt. Der Dialog sagt, alles sei verschoben, aber nicht, dass die Null in G55 woanders liegt. Er verschweigt auch, dass eine Verschiebung nach `M30` bleibt, dass `G52` und `G92` einander ersetzen und dass ein aus Versehen neu gesetzter Nullpunkt nicht mehr stimmt | E | LP-8 | `test_known_zero_points.py`, `test_zero_questions.py`, `test_operator_model.py` | behoben (der Satz sagt es) |
| B-169 | **S1** | Mit dem Start gilt alles als gesehen, was der Dialog nannte. Der Bediener bestätigt, das Werkzeug fährt woandershin als gedacht, und er drückt „Stopp“. Beim nächsten Druck auf „Start“ fährt es ohne Frage wieder dorthin. Stoppt er, bevor es zum zweiten Schraubstock kommt, bohrt das nächste Programm dort still daneben | E | LP-8 | `test_known_zero_points.py`, `test_zero_points.py`, `test_program_runner.py`, `test_operations.py`, `test_operator_model.py` | behoben (gesehen ist erst, was bis zu seinem Ende lief) |
| B-170 | **S1** | `G52 X0 Y30` ist für das zweite Teil bestätigt. Mit `G52 X0` nimmt der Bediener es zurück. Das betrifft nur X, Y bleibt um 30 mm verschoben, und das Programm bohrt ohne Frage noch einmal im zweiten Teil | E | LP-8 | `test_known_zero_points.py`, `test_zero_points.py`, `test_program_runner.py`, `test_operator_model.py` | behoben (mit einer Verschiebung von vorher startet nichts mehr, ADR-0037) |
| B-171 | **S1** | Er tippt `G52 X60 Z4` für das zweite Teil und nullt danach am ersten mit den Knöpfen. Damit gilt alles als gesehen. Er rechnet weiter mit der Verschiebung, und das Programm bohrt ohne Frage am ersten | E | LP-8 | `test_known_zero_points.py`, `test_zero_points.py`, `test_program_runner.py`, `test_operator_model.py` | behoben (ein Knopf schließt diese Frage nur, wenn der Dialog davor gesagt hat, dass Programme ohne sie fahren) |
| B-172 | **S1** | Ein Programm nullt mit `G92` am Teil, und das bleibt nach `M2` stehen. Jemand räumt in MDI mit `G92.1` auf. Weil der Bediener von der Verschiebung nichts wissen konnte, fragt niemand, und das nächste Programm bohrt beim alten Nullpunkt | E | LP-8 | `test_known_zero_points.py`, `test_zero_points.py`, `test_program_runner.py`, `test_operator_model.py` | behoben (auch jedes Zurücknehmen fragt) |
| B-173 | **S1** | `G91 G10 L2 P1 Y-0.2` meint an anderen Steuerungen „0,2 mm weiter“. LinuxCNC setzt den Nullpunkt auf −0,2. Weil der Bediener die Zeile selbst eingegeben hat, gilt sie als bekannt, und das Programm bohrt 100 mm daneben. Ebenso `P0`, das anderswo alle Koordinatensysteme meint | E | LP-8 | `test_known_zero_points.py`, `test_zero_points.py`, `test_program_runner.py`, `test_operator_model.py`, `test_typed_line.py` | behoben (jede getippte Zeile mit `G10` fragt) |
| B-174 | S2 | Nach `G92 Z0` tippt er `G52 Z-1`. Der Dialog sagt nicht, dass das zweite das erste ersetzt hat und die Null wieder am alten Teil liegt | E | LP-8 | `test_known_zero_points.py` | entfällt (mit keiner von beiden startet etwas) |
| B-175 | S2 | Ein Programm nähert sich in G54 in zwei Schritten (`G0 Z18`, `G1 Z12`) und fräst dann in G55. Das zählte als Schnitt, und G54 galt mit allem, was dort verstellt ist, als gesehen | E | LP-8 | `test_preview.py`, `test_known_zero_points.py`, `test_operator_model.py` | behoben (gefräst hat es dort nur, wenn es bis auf seine Null kommt) |
| B-176 | S2 | Nach jedem Programm gilt G54. Wer für das Teil in G55 nullt und das Wählen vergisst, setzt G54 neu. Startet er danach das Programm für G54, fragt niemand: Er hat den Nullpunkt gerade selbst gesetzt, nur für ein anderes Teil | E | LP-10 | `setup-view.test.tsx`, `test_commands.py`, `machine.spec.ts` | behoben (Nullen nennt sein Nullpunktsystem. Sind mehrere in Benutzung, fragt die Oberfläche jedes Mal, ohne Vorgabe) |
| B-177 | **S1** | Der Bediener tippt `G55 G1 X60` und stoppt die Fahrt. G55 gilt da schon und zählt als gewählt. Ein Programm, das selbst keines wählt, bohrt dort ohne Frage. Wer meint, „Stopp“ nehme die ganze Zeile zurück, hat das Teil in G54 liegen | E | LP-8 | `test_known_zero_points.py`, `test_zero_points.py`, `test_program_runner.py`, `test_operator_model.py` | behoben (die Prüfung vergleicht mit beiden) |
| B-178 | **S1** | Das Schruppen nullt selbst mit `G92 X0 Y0 Z0` am Teil von heute und räumt danach auf, oder jemand nimmt es zurück, wie der Dialog rät. Das Schlichten für dasselbe Teil bohrt ohne Frage beim Nullpunkt von gestern, 50 mm daneben und 5 mm zu tief. Ebenso nach einer Datei, in der nur `G52 X60` steht | E | LP-8 | `test_preview.py`, `test_checked_path.py`, `test_known_zero_points.py`, `test_zero_points.py`, `test_program_runner.py`, `test_operator_model.py` | behoben (ein Programm, das selbst nullt, zählt wie eine getippte Zeile) |
| B-179 | **S1** | Beide Nullpunkte sind fraglich, und G55 gilt. Der Dialog rät „G54 wählen, ihn neu setzen“ und zu G55 nur „ihn neu setzen“. Wer beides der Reihe nach tut, setzt G54 am zweiten Schraubstock, und das Programm für G54 bohrt dort | E | LP-8 | `test_zero_questions.py`, `test_program_runner.py`, `test_operator_model.py` | behoben (bei mehreren Fragen nennt jeder Rat sein System) |
| B-180 | S2 | G55 ist gewählt, und an den Kanten tippt jemand `G10 L20 P1 X-3`, so stand es im Wiki. `P1` ist aber G54. Das Programm für G55 bohrt ohne Frage am alten X und Y | E | LP-8 | `test_known_zero_points.py`, `test_zero_points.py`, `test_program_runner.py`, `test_operator_model.py` | behoben (die Zeile fragt auch in dem System, das gilt, und im Wiki steht `P0`) |
| B-181 | S2 | `G52 X60` gilt noch aus einem gestoppten Programm. Jemand nullt das neue Teil in MDI mit `G10 L20` und tippt dann `G92.1`, wie der Dialog rät. Das schiebt die Null um 60 mm. In der nächsten Frage stand nur „X um −10 mm“, und das passte zum neuen Teil | E | LP-8 | `test_known_zero_points.py`, `test_zero_points.py`, `test_operator_model.py` | behoben (die Sperre warnt davor, und danach gilt der Nullpunkt als unklar) |
| B-182 | S2 | Nimmt ein Programm eine Verschiebung von vorher selbst zurück, zeigte der Startdialog den Nullpunkt trotzdem mit ihr. Und der Hinweis „Dieses Programm fährt ohne sie“ klang, als führen andere mit ihr | E | LP-8 | `test_known_zero_points.py`, `test_program_runner.py`, `test_zero_questions.py` | behoben (der Dialog zeigt den Nullpunkt immer ohne Verschiebung) |
| B-183 | **S1** | Ein Programm tastet relativ an (`G91 G38.2 Z-20`), nullt mit `G92 Z0` und räumt auf. Das nächste bohrt ohne Frage beim Nullpunkt von gestern, 5 mm zu tief. Und weil die Antastfahrt als Fräsen zählte, galt ein verstelltes G54 als gesehen | E | LP-8 | `test_preview.py`, `test_operator_model.py`, `test_known_zero_points.py` | behoben (jedes `G92` eines Programms zählt, Antasten ist kein Fräsen) |
| B-184 | **S1** | Ein Programm endet mit `G52 X60` und `G0 Z20`, für das zweite Teil. Nach `G92.1`, wie geraten, bohrt das nächste ohne Frage noch einmal im ersten | E | LP-8 | `test_preview.py`, `test_operator_model.py`, `test_known_zero_points.py` | behoben (es zählt, ob es unter der Verschiebung noch fräst) |
| B-185 | S2 | Ein Programm fährt in G54 nur an und nullt dann selbst. Danach galt auch die Höhe von G54 als gesehen | E | LP-8 | `test_preview.py`, `test_operator_model.py` | behoben (gesehen ist je Achse nur, womit es fräst) |
| B-186 | **S1** | Fallen an den Klemmen der 7i76E die 24 V aus, bleiben alle Eingänge stehen, wie sie waren: Not-Aus frei, Endschalter frei. Die Karte arbeitet weiter und meldet nichts, die Achsen fahren | K | LP-9 | `test_mesa_machine.py`, `test_mesa_hal.py` | behoben (die Freigabekette achtet auf die Leitung zu den Klemmen) |
| B-187 | S2 | Antwortet die Karte nicht mehr, behalten ihre Pins den letzten Wert, und der Treiber spricht nie wieder mit ihr. Die Diagnose zeigte „Not-Aus-Kette: geschlossen“ und „Antriebe: in Ordnung“, und „Steuerung neu starten“ gab es nicht | K | LP-9 | `test_operations.py`, `test_mesa_machine.py` | behoben (fällt die Karte aus, ist die Steuerung ausgefallen) |
| B-188 | S2 | `M4` an einer Spindel, die nur rechts herum kann, und Gewinde oder `G95` ohne Drehgeber nimmt LinuxCNC an. Es zeigt eine laufende Spindel und wartet ohne Ende, oder der Fräser steht still im Material | K | LP-9 | `test_program_check.py`, `test_commands.py`, `test_mesa_hal.py` | behoben (die Startprüfung sperrt, MDI lehnt ab) |
| B-189 | S2 | Beim Start haben die Antriebe meist noch keinen Strom, denn der Not-Aus ist gedrückt. Dann gibt die Freigabekette nicht frei, und der Selbsttest kann nicht zeigen, dass sie wieder abschaltet | C, K | LP-9 | `test_operations.py`, `test_mesa_machine.py` | behoben (der Beweis folgt vor dem ersten Einschalten) |
| B-190 | **S1** | „Vom Endschalter wegfahren“ ging nur vor der ersten Referenzfahrt aller Achsen. Danach stand die Achse, die Maschine war an, und LinuxCNC achtete nicht auf den ausgelösten Schalter | K | LP-9 | `test_operations.py`, `test_mesa_machine.py` | behoben (vorher in den Gelenkbetrieb, und nach jedem Fehlschlag wieder aus) |
| B-191 | **S1** | „Alle Achsen“, X und Y ohne Referenzschalter, „Stopp“ während Z sucht: Danach galten X und Y als referenziert, wo sie standen. Wer anhielt, weil X nicht an ihrer Marke stand, bekam genau diese Referenz | K | LP-9 | `test_operations.py`, `test_mesa_machine.py` | behoben (nur der Maschinenprozess setzt sie, nach allen anderen) |
| B-192 | **S1** | Die oberen Endschalter von X, Y und Z in Reihe, und nur X steht darauf: Der Dialog sagte „Z steht auf einem Endschalter“ und fuhr Z 5 mm nach unten | K | LP-9 | `test_operations.py`, `test_mesa_machine.py`, `setup-view.test.tsx` | behoben (der Dialog sagt, dass er es nicht weiß, und es ist nur 1 mm) |
| B-193 | **S1** | Liefen die Antriebe nach dem Not-Aus noch hoch, fuhr die Achse erst 3,4 s nach dem Loslassen des Knopfs los | K | LP-9 | `test_operations.py` | behoben (nach 1 s fährt sie nicht mehr, der Knopf ist noch einmal zu halten) |
| B-194 | **S1** | Im Expertenmodus schrieb jedes Speichern die Angaben des Assistenten in den Text. Aus einem Profil für eine Karte wurde so still eines für den Simulator, samt „gültig“ | K, N | LP-9 (aus LP-14 vorgezogen) | `configuration-view.test.tsx` | behoben (der Text ist das Profil, der Assistent liest ihn nur) |
| B-195 | S2 | Fällt ein Antrieb aus, während sich die Freigabekette beweist, galt der Beweis. Mit einem überbrückten Watchdog ging die Maschine danach an | C | LP-9 | `test_operations.py` | behoben (nur ein ungestörter Beweis zählt) |
| B-196 | **S1** | Der gerechnete Hochlauf der Spindel kannte keine Drehrichtung und keinen Halt. Bei `M4` aus `M3` begann der Vorschub sofort statt nach 2 s, bei `G84` fuhr Z heraus, während sie noch hineindrehte, und nach `M5 G4 P0.2 M3` lief sie erst mit 3360 statt 24000 U/min | K | LP-9 | `test_mesa_logic.py`, `test_mesa_machine.py` | behoben (zwei Rechnungen mit Vorzeichen, die langsamere zählt) |
| B-197 | **S1** | An einem Relais hing die Wartezeit am `S` des Programms: Mit `S100` begann der Vorschub nach 35 ms statt nach 4 s. Ohne `S` blieb die Spindel stehen, und er begann sofort | K | LP-9 | `test_mesa_logic.py`, `test_program_check.py`, `test_commands.py` | behoben (ein Relais kennt eine Drehzahl, ohne Drehzahl startet nichts, und der Vorschub steht) |
| B-198 | **S1** | Nach `M49` oder `M51 P0` bremste die Freigabekette nicht mehr, sie schaltete nur noch ab. Eine schwere Achse fuhr noch mit 73 mm/s, als sie ihre Freigabe verlor. LinuxCNC hängt `feed-inhibit` und `jog-stop` an den Schalter des Spindelreglers | C, K | LP-9 | `test_release_chain.py`, `test_mesa_logic.py`, `test_operations.py` | behoben (dazu `feed-hold`, der Regler vor jedem Jog wieder ein, `M53 P0` gesperrt) |
| B-199 | **S1** | Wie weit eine Achse hinter ihrem Referenzschalter noch fährt, rechnete niemand nach. Aus 3000 mm/min sind es bei 200 mm/s² 6,4 mm, und dahinter kommt vielleicht der Anschlag | K | LP-9 | `test_profile.py` | behoben (über 1 mm eine Warnung mit Weg und Rat) |
| B-200 | S2 | Der Umrichter meldet nach einem neuen Wert noch kurz den alten als erreicht, und LinuxCNC fragt nur, bis es einmal gilt. X fuhr 16 mm weit mit falscher Drehzahl | C, K (100 ms sind angenommen) | LP-9 | `test_mesa_logic.py`, `test_mesa_machine.py` | behoben (gerechnet und gemeldet, beides zählt) |
| B-201 | S2 | Meldet die Spindel ihre Drehzahl, aber keine Störung, warnte niemand. Bleibt sie im Schnitt stehen, fahren die Achsen weiter, und das Programm endet als „fertig“ | K | LP-9 | `test_profile.py` | behoben (Warnung) |
| B-202 | S2 | Scheiterte der Start an der Karte, standen in der Oberfläche 20 Zeilen Pinliste und kein Grund | K | LP-9 | `test_control.py`, `test_linuxcnc_messages.py` | behoben (die Meldung nennt fehlende 24 V, falsche Karte oder keine Antwort) |
| B-203 | S2 | `pulse_ns = 5` statt 5000 ging durch die Prüfung. Der Antrieb erkennt solche Pulse nicht, der Motor steht, und die Anzeige läuft | K | LP-9 | `test_profile.py` | behoben (mindestens 100) |
| B-204 | S2 | Hängt an einer 7i76E die Freigabe der Spindel nicht an `spinena`, bleibt die Spannung für die Drehzahl 0 | N ([Entwickler der Karten](https://forum.linuxcnc.org/27-driver-boards/50856-spindle-drive-7i76e)) | LP-9 | `test_mesa_hal.py`, `test_profile.py` | behoben (die Klemme schaltet immer mit) |
| B-205 | S2 | Der Regler für die Drehzahl ging bis 0 %. Die Spindel bliebe mitten im Schnitt stehen, und der Vorschub liefe weiter. Eine Drehzahl, die es an der Spindel nicht gibt, ersetzte LinuxCNC still | C | LP-9 | `test_program_check.py`, `frame.test.tsx` | behoben (der Regler endet bei 50 %, der Startdialog fragt) |
| B-206 | S2 | Wer mm je Schritt statt Schritte je mm eintrug, dessen Profil galt. Der Motor stünde, und die Anzeige liefe. Ebenso galten eine Karte unter `8.8.8.8`, der Service fragte dort sogar nach ihr, und ein Verfahrweg von 1 km | K | LP-9 | `test_profile.py`, `test_profile_management.py` | behoben (mindestens ein Schritt je mm, nur Adressen im eigenen Netz, Grenzen für Weg, Geschwindigkeit und Beschleunigung) |
| B-207 | **S1** | Nach „Stopp“ in einem langen Programm lief die Spindel weiter. Stand sie gerade, etwa bei `M0`, lief sie dadurch an. LinuxCNC nennt nach jedem Abbruch noch einmal die Drehzahl, mit der Richtung eines `M3`, das es schon gelesen hat | K | LP-9 | `test_spindle_model.py`, `test_mesa_machine.py`, `test_operations.py` | behoben (Strom nur, wenn LinuxCNC sie auch eingeschaltet hat, danach `M5`) |
| B-208 | **S1** | `M4` an einer Spindel mit Takt und Richtung, ohne eigenen Ausgang dafür: Sie stand, die Anzeige sagte „links, 12000“, und der Vorschub wartete ohne Ende. Bei `G84` steckt der Bohrer im Loch | K | LP-9 | `test_mesa_logic.py`, `test_spindle_model.py` | behoben |
| B-209 | S2 | Meldet der Umrichter seine Drehzahl, stand nach einem „Stopp“ die nächste Zeile mit `G1` ohne Ende still. Im Stand meldet er nichts, und LinuxCNC merkt sich das Warten | K | LP-9 | `test_mesa_logic.py`, `test_mesa_machine.py` | behoben (die Meldung zählt nur, solange die Spindel Strom hat) |
| B-210 | **S1** | „Alle Achsen“ ein zweites Mal, X, Y und Z ohne Referenzschalter: Nur X bekam ihre neue Stelle, die anderen behielten still die alte. Sobald alle Achsen referenziert sind, wechselt LinuxCNC von selbst die Betriebsart und lehnt den Rest ab | K | LP-9 | `test_operations.py`, `test_mesa_machine.py` | behoben (die alte Referenz verfällt, bevor die neue beginnt) |
| B-211 | **S1** | „Stopp“ gleich nach „Vom Endschalter wegfahren“, bevor die Achse losfuhr: Die Maschine blieb an, und LinuxCNC achtete nicht auf den ausgelösten Endschalter | K (in 29 von 100 Versuchen) | LP-9 | `test_operations.py`, `test_mesa_machine.py` | behoben (die Maschine geht dann aus) |
| B-212 | S2 | End- und Referenzschalter an einem Eingang, Not-Aus, während X beim Referenzieren darauf steht: Der Dialog bot das Wegfahren an, der Service lehnte es jedes Mal ab | K | LP-9 | `test_mesa_logic.py`, `test_mesa_machine.py` | behoben |
| B-213 | **S1** | Fehlte nach einem Werkzeugwechsel das `M3`, schob die Maschine einen stehenden Fräser durch das Teil, und niemand fragte. Umgekehrt sperrte die Prüfung gute Programme: `M3` und `S12000` in zwei Zeilen, oder `S0` am Ende | K | LP-9 | `test_preview.py`, `test_program_check.py`, `test_program_runner.py` | behoben (die Prüfung sieht am Vorschub nach, ob sich die Spindel dreht) |
| B-214 | S2 | `G96 S200` galt als 200 U/min. LinuxCNC rechnet die Drehzahl dann aus dem Abstand zu X0, bei X1 wären es über 30000 | K | LP-9 | `test_preview.py`, `test_program_check.py`, `test_commands.py` | behoben (gesperrt) |
| B-215 | S2 | In MDI ging `M[53] P0` durch und nahm den Achsen die geregelte Bremse. Was ein berechneter Befehl bedeutet, sah keine der Regeln | K | LP-9 | `test_commands.py`, `test_preview.py` | behoben (G- und M-Befehle nur als Zahl) |
| B-216 | S3 | Ein Tippfehler in der eigenen Verdrahtung hieß „24 V?“ oder „Firmware“, die Datei nannte niemand. Und ein offenes `halrun` hätte der Aufräumer nach dem gescheiterten Start mit beendet | K | LP-9 | `test_linuxcnc_messages.py`, `test_mesa_hal.py`, `test_control.py` | behoben |
| B-217 | S2 | Zu einem gültigen Profil für eine Karte, das nur anders geschrieben war, zeigte der Assistent „Simulator“. „Simulator“ und zurück machte aus einer 7i95 still eine 7i76E | K | LP-9 | `profile-text.test.ts`, `configuration-view.test.tsx` | behoben (er sagt, was er nicht lesen kann, und rät nicht) |
| B-218 | S2 | Zurück zum vorigen Profil führte kein Knopf. Wer dessen Namen eintippte, überschrieb es beim Prüfen mit dem Versuch. „Gültig“ stand auch unter Text, den jemand während der Prüfung geändert hatte, und bestätigte Warnungen galten beim nächsten Profil weiter | K | LP-9 | `test_profile_management.py`, `configuration-view.test.tsx` | behoben (was einmal galt, ist schreibgeschützt, und „Wieder verwenden“ holt es zurück) |
| B-219 | S3 | Nach einem Not-Aus, während der Vorschub auf die Spindel wartete, brach die nächste Fahrt nach 0,3 mm ab. LinuxCNC meldete dabei nur, worauf die alte gewartet hatte | K | LP-9 | `test_operations.py`, `test_mesa_machine.py` | behoben |
| B-220 | S2 | Beim allerersten Start galt das genannte Profil sofort, auch wenn Endschalter fehlten. Die Warnungen dazu bekam niemand zu lesen | K | LP-9 | `test_app.py` | behoben (es wird ein Entwurf, und die Steuerung bleibt aus, bis jemand sie bestätigt) |
| B-221 | S2 | Luden die Profile langsam, nahm der erste Entwurf der Liste den Platz eines schon geprüften ein. „Gültig“ blieb stehen, und aktiv wurde der falsche. Die Taste sagte nicht, welches Profil sie meint | K | LP-9 | `configuration-view.test.tsx` | behoben |
| B-222 | S2 | War der Vermerk über die Profile beschädigt, ließ sich danach auch das richtige überschreiben, auf Dauer | K | LP-9 | `test_profile_management.py` | behoben (dann sind alle schreibgeschützt) |
| B-223 | S2 | Beim Wechsel auf ein anderes Profil galt im Assistenten manches weiter: „Hardware-Not-Aus ist geprüft“, „Das passt.“ zu einer anderen Karte, und die Endschalter der laufenden Maschine standen neben dem Entwurf | K | LP-9 | `configuration-view.test.tsx` | behoben |
| B-224 | **S1** | B-213 war nur zum Teil behoben: Ging es neben dem Teil im Eilgang auf Schnitttiefe oder hob das Programm den Fräser nur ein Stück, schnitt er mit stehender Spindel, und niemand fragte. X fuhr am echten LinuxCNC 55 mm im Vorschub | K | LP-9 | `test_preview.py`, `test_program_start.py` | behoben (es zählt die größte Höhe, aus der das Programm zu einem Schnitt hinabfährt; von 4460 gewürfelten Programmen, die am Materialmodell mit stehender Spindel schneiden, blieb keines still) |
| B-225 | **S1** | Nach „Stopp“ oder Not-Aus genügte `M3` in MDI, und die Spindel lief mit einer fremden Drehzahl: aus dem Programm davor oder aus einer Zeile, die LinuxCNC schon gelesen hatte, 18000 statt 6000 U/min | K | LP-9 | `test_operations.py`, `test_mesa_machine.py` | behoben (danach gilt keine Drehzahl mehr, zu jedem `M3` gehört ein `S`) |
| B-226 | S3 | `S0` in MDI bei laufender Spindel: Der nächste Vorschub wartete ohne Ende. Umgekehrt war nach jedem Neustart ein Programm gesperrt, das sein `S` erst nach einem Eilgang nennt | K | LP-9 | `test_commands.py`, `test_preview.py`, `test_program_check.py` | behoben |
| B-227 | S3 | `M+53 P0` ging an den Regeln vorbei, in MDI und im Programm. `M19` kannte keine Regel: Die Spindel stand, und das Programm fuhr weiter. Ein beendetes `halrun`, das niemand abholt, sperrte die Steuerung | K | LP-9 | `test_preview.py`, `test_commands.py`, `test_control.py` | behoben |
| B-228 | S2 | Wer nach den Warnungen des ersten Starts die Datei berichtigte, bestätigte danach trotzdem den alten Entwurf, mit falschen Schritten je Millimeter und alten Verfahrwegen. „--check“ sagte „passt“. „Steuerung neu starten“ half nicht, obwohl der Bildschirm genau das riet, und auch eine noch offene Seite holte den alten Text zurück | K | LP-9 | `test_app.py`, `test_runtime_supervisor.py`, `configuration-view.test.tsx` | behoben (bis jemand den Entwurf ändert, zählt die Datei. Danach sagt jede Meldung, dass sie anders lautet) |
| B-229 | S2 | Im Assistenten hingen „Not-Aus ist geprüft“, der Richtungstest und die Endschalter der Maschine am Namen des Profils statt an seinem Text. Neben geänderten Schritten je Millimeter galten sie weiter, ebenso nach einem Neustart der Steuerung | K | LP-9 | `configuration-view.test.tsx` | behoben (jede Antwort und jeder Haken gehört fest zu einem Stand des Textes) |
| B-230 | S3 | Zu `Meine_Fraese.toml` sagte „--check“ „passt“. Danach blieb die Steuerung aus, und die Liste der Profile war leer | K | LP-9 | `test_app.py` | behoben (die Meldung nennt einen Namen, der geht) |
| B-231 | S2 | Mit `--runtime-directory` nahm ein neues Profil nach dem nächsten Start Nullpunkte und Werkzeuge des vorigen | K | LP-9 | `test_runtime_supervisor.py` | behoben (jedes Profil hat dort seinen Ordner) |
| B-232 | S2 | Kam die Antwort auf „Entwurf speichern“ spät, galt der Name danach für einen anderen Entwurf, der inzwischen offen war. Der vorige ließ sich so ohne Frage überschreiben, ebenso jeder, solange die Liste der Profile fehlte | K | LP-9 | `configuration-view.test.tsx` | behoben |
| B-233 | S3 | Ein Wechsel der Ansicht oder ein Druck auf ein anderes Profil verwarf alles, was noch nicht gespeichert war. Zum Richtungstest des aktiven Profils führte kein Weg | K | LP-9 | `configuration-view.test.tsx`, `frame.test.tsx` | behoben (der Text bleibt, und vor dem Verwerfen fragt die Seite) |
| B-234 | S3 | Zweimal „Weiter“ übersprang „Achsen & Antriebe“ samt der Prüfung. Zweimal „aktivieren“ meldete „fehlgeschlagen“ neben „ist aktiv“. Ein `TODO` hinter einem Wert, den gerade jemand gewählt hatte, sperrte das Profil weiter | K | LP-9 | `configuration-view.test.tsx`, `profile-text.test.ts` | behoben |
| B-235 | **S1** | Auch nach B-224 schnitt ein stehender Fräser noch ohne Rückfrage: wenn das Programm ihn schräg heraushob, mit einem Bogen in XZ, neben dem Teil in zwei Stufen oder wenn es das `M3` erst nach dem Anbohren nannte. Vier Arten, alle am echten LinuxCNC gefahren. Dafür fragte es bei jedem Programm, das ganz oben mit `G1` beginnt | K | LP-9 | `test_preview.py`, `test_program_start.py` | behoben (es fragt bei jedem Vorschub zur Seite oder nach unten, außer ganz oben) |
| B-236 | **S1** | `M72` in MDI schaltete die Spindel mit der Drehzahl eines früheren Programms ein, 18000 U/min, auch nach „Stopp“ und Not-Aus. Was `M70` sich merkt, überlebt das Programm | K | LP-9 | `test_operations.py`, `test_mesa_machine.py` | behoben (jeder Lauf endet mit `M71`) |
| B-237 | S2 | Nannte ein Programm nach dem Werkzeugwechsel kein neues `S`, lief der große Fräser so schnell wie der kleine davor, und niemand fragte | K | LP-9 | `test_preview.py`, `test_program_check.py`, `test_program_start.py` | behoben (der Startdialog fragt) |
| B-238 | S3 | Hinter einem Relais sperrte seit B-225 jeder Lauf das nächste `M3` und jedes Programm ohne `S`, obwohl das `S` dort nichts ändert | K | LP-9 | `test_operations.py`, `test_mesa_hal.py`, `test_mesa_machine.py` | behoben |
| B-239 | S3 | Nach „Stopp“ bei stehender Maschine galt ein getipptes `S` weiter, und `M3` allein schaltete die Spindel wieder ein | K | LP-9 | `test_operations.py`, `test_mesa_machine.py` | behoben |
| B-240 | S2 | Seit B-225 fuhr die erste getippte Zeile mit `G1` nach einem Lauf erst Sekunden später los, um den ganzen Hochlauf der Spindel verspätet, obwohl sie aus war | K | LP-9 | `test_spindle_model.py`, `test_mesa_machine.py`, `test_after_an_abort.py` | behoben, im Simulator ebenso |
| B-241 | **S1** | Im zweiten Durchgang einer Schleife schnitt mit `G41` oder `G42` ein stehender Fräser ohne Rückfrage. LinuxCNC hält solche Fahrten zurück, und die Prüfung schloss aus der Zeilennummer, ob das `M5` schon galt | K | LP-9 | `test_preview.py`, `test_spindle_truth.py` | behoben (zu jeder Zeile zählt alles, was galt, wenn LinuxCNC sie las) |
| B-242 | **S1** | Endet ein Unterprogramm mit Werkzeugwechsel durch `M73`, gilt wieder die Drehzahl von davor. Das neue Werkzeug schnitt so schnell wie das alte, und niemand fragte | K | LP-9 | `test_preview.py`, `test_spindle_truth.py` | behoben (es entscheidet der Wert, nicht das Wort) |
| B-243 | S2 | War die Spindel beim Start schon von Hand eingeschaltet, hielt ein `S0` im Programm sie an, und der nächste Vorschub wartete ohne Ende. Der Startdialog sagte nichts | K | LP-9 | `test_preview.py`, `test_program_check.py` | behoben |
| B-244 | S2 | Nach `M3 S18000`, `T2 M6` und `M3` in MDI drehte das neue Werkzeug mit 18000 U/min, und niemand fragte | K | LP-9 | `test_operations.py` | behoben (nach einem getippten Wechsel gilt nur eine Drehzahl aus derselben Zeile) |
| B-245 | **S1** | Das erste Profil hatte Warnungen. Wer danach die Datei berichtigte und ohne Neustart den Entwurf aktivierte, bestätigte die alten Schritte je Millimeter, und die Maschine fuhr damit | K | LP-9 | `test_app.py` | behoben (Aktivieren geht erst nach dem Neustart) |
| B-246 | **S1** | „aktivieren“ verfiel still, wenn jemand gleich danach die Ansicht wechselte. Es galt das alte Profil, und die Maschine ließ sich einschalten. Auch wie eine Aktivierung ausging, stand nur unter „Konfiguration“ | K | LP-9 | `configuration-view.test.tsx`, `frame.test.tsx`, `test_runtime_supervisor.py` | behoben (es geht durch, und der Ausgang steht in der Meldungszeile) |
| B-247 | **S1** | Ein `S` in der Zeile des Werkzeugwechsels oder davor galt für beide Werkzeuge als genannt. Kam das große zurück, schnitt es so schnell wie das kleine dazwischen, und niemand fragte | K | LP-9 | `test_preview.py`, `test_spindle_truth.py` | behoben (gemeint ist ein `S` nur für das Werkzeug, das dabei steckt, oder für das nächste, wenn sich noch nichts damit dreht) |
| B-248 | S2 | Stand die Spindel an mehreren Stellen, nannte die Frage nur die erste. Wer sie bestätigte, weil es dort durch die Luft geht, erfuhr vom Schnitt danach nichts | K | LP-9 | `test_preview.py`, `test_program_check.py` | behoben (die Frage nennt auch die weiteren Zeilen) |
| B-249 | S2 | Eine Höhe aus der jetzigen Stellung, mit einer Funktion gleich hinter dem Buchstaben geschrieben (`Z FIX[#5422+5]`), galt als eigene Höhe des Programms. Nach „Stopp“ in der Tasche hob es nur 5 mm ab, und niemand fragte | K | LP-9 | `test_preview.py` | behoben |
| B-250 | S2 | `T2 M6 M3` ohne `S` in MDI: Das neue Werkzeug lief so schnell an wie das vorige. Danach stand die Spindel, `M3` galt aber weiter, und ein `S` allein setzte sie wieder in Gang. Ein `S` in derselben Zeile ging verloren | K | LP-9 | `test_commands.py`, `test_operations.py` | behoben (die Zeile braucht ein `S`, und das gilt dann auch) |
| B-251 | **S1** | „aktivieren“ nannte dem Service nur den Namen. Klemmte die Platte und speicherte jemand inzwischen etwas anderes, liefen die Achsen mit Werten, die niemand aktivieren wollte | K | LP-9 | `test_profile_management.py`, `configuration-view.test.tsx` | behoben (der Auftrag enthält den geprüften Text, und lautet das Profil anders, lehnt der Service ab) |
| B-252 | **S1** | Dass „aktivieren“ scheiterte, stand nur über der Liste, auf einem kleinen Bildschirm außer Sicht, und die nächste Liste löschte es. Wer nichts sah, hielt das neue Profil für aktiv | K | LP-9 | `configuration-view.test.tsx`, `frame.test.tsx` | behoben (es steht immer auch in der Meldungszeile) |
| B-253 | S3 | Antwortete der Service nicht, etwa bei klemmender Platte, blieb unter „Konfiguration“ jede Taste grau, und niemand erfuhr, worauf die Seite wartet | L | LP-9 | `profile-api.test.ts` | behoben (nach 15 Sekunden sagt sie es) |
| B-254 | S2 | Änderte jemand die Datei vom Start, als schon ein Profil galt, sagte es niemand, solange die Steuerung damit startete. In fremder Zeichenkodierung gespeichert, galt sie sogar als unverändert, und B-245 war wieder offen | K | LP-9 | `test_app.py`, `test_runtime_supervisor.py` | behoben, seit B-263 bleibt die Steuerung dann aus |
| B-255 | S4 | Nur im Test: Der Vergleich mit `rs274` stürzte auf GitHub ab, wenn ein Test davor LinuxCNC schon benutzt hatte, und wartete dann bis zur Zeitgrenze von 40 Minuten | P | LP-9 | `test_spindle_truth.py` | behoben (saubere Helfer und eine Frist) |
| B-256 | S2 | Beim zweiten Versuch ging „aktivieren“, oder der Service holte es verspätet nach, und oben stand weiter „ist nicht aktiviert“. Wer das glaubte, arbeitete mit anderen Schritten und Nullpunkten, als er dachte | L | LP-9 | `machine-store.test.ts`, `configuration-view.test.tsx`, `frame.test.tsx` | behoben (was gilt, steht neben der Taste), wann die Meldung verschwindet, regelt B-265 |
| B-257 | **S1** | Stand in der Meldungszeile noch eine ältere, ungelesene Störung, blieb die Absage beim Aktivieren dahinter unsichtbar | L | LP-9 | `messages.test.tsx` | behoben (die Absage geht jeder älteren Störung vor) |
| B-258 | S2 | Dass eine Änderung an der Datei vom Start nicht wirkt, ging verloren: hinter einer älteren Störung, bei langsamer Platte oder nach zwei Starts. Und wer nur den ersten Entwurf weiterentwickelt hatte, las es zu Unrecht und trug die alten Werte wieder ein | K | LP-9 | `test_app.py`, `test_runtime_supervisor.py` | behoben, seit B-263 bleibt die Steuerung dann aus |
| B-259 | S4 | Ein Profil von fast 1 MB ließ sich speichern, aber nicht aktivieren. Eine Seite von vor dem Update bekam dabei keinen Rat | K | LP-9 | `test_profile_management.py` | behoben |
| B-260 | **S1** | Nannte das Programm vor dem Wechsel ein `S` und danach ein eigenes für das neue Werkzeug, holte `M72` oder `M73` das erste zurück. Das Werkzeug schnitt mit 18000 statt 6000 U/min, und niemand fragte | K | LP-9 | `test_preview.py`, `test_spindle_truth.py` | behoben (ein `S` von davor gilt nur, bis das Werkzeug ein eigenes hat) |
| B-261 | **S1** | In MDI: An einem Relais ging die Spindel nach `T2 M6 M3` gleich wieder aus, und das nächste `G1` fuhr mit stehendem Fräser. Und nach `M70`, einem Wechsel und `M72` lief sie mit dem neuen Werkzeug sofort wieder an | K | LP-9 | `test_operations.py`, `test_commands.py` | behoben (am Relais nimmt der Service nichts zurück, und `M70`, `M72`, `M73` gibt es in MDI nicht) |
| B-262 | S2 | Ein `S`, mit dem die Spindel schon beim Warten auf einen Eingang (`M66`) oder von Hand eingeschaltet lief, galt als unbenutzt und damit auch für das nächste Werkzeug | K | LP-9 | `test_preview.py`, `test_program_check.py`, `test_spindle_truth.py` | behoben |
| B-263 | **S1** | Wer beim Start die Datei vom Simulator nannte, um gefahrlos zu probieren, bewegte still die echte Maschine, denn es galt das zuletzt aktivierte Profil. Das stand nur im Terminal. Ebenso wirkte eine geänderte oder andere Profildatei nicht, wenn niemand die Meldung las | K | LP-9 | `test_app.py`, `test_runtime_supervisor.py`, `frame.test.tsx` | behoben (die Steuerung bleibt aus, bis jemand entscheidet, und über den Achsen steht „im Simulator“) |
| B-264 | S2 | Wer nach einer Änderung an der Profildatei irgendein anderes Profil aktivierte oder sie beim letzten Start nicht erreichte, erfuhr nie mehr, dass sie nicht wirkt. Nach einem Update hieß sie dagegen geändert, obwohl nur Zeilenenden anders waren | K | LP-9 | `test_app.py` | behoben (verglichen wird mit dem Stand, als zuletzt jemand entschieden hat, und nur die Werte zählen) |
| B-265 | **S1** | Zwei Fenster, ein Name, zwei Texte: Aktivierte das andere, verschwand die Absage zum eigenen, und neben der Taste stand derselbe Name. Und wer das Profil, das schon gilt, noch einmal aktivieren wollte, las „ist nicht aktiviert“ | L | LP-9 | `machine-store.test.ts`, `configuration-view.test.tsx` | behoben (eine Absage bleibt, bis jemand sie liest oder einen neuen Auftrag gibt, und neben der Taste steht, ob es dieselben Werte sind) |
| B-266 | S2 | Endete der Service, während ein neues Profil startete, lief danach still das alte. War die Platte beim Aktivieren voll, galt das neue nur bis zum nächsten Start | K | LP-9 | `test_app.py`, `test_runtime_supervisor.py` | behoben (der Service vermerkt vorher, worauf er wechselt. Ohne Ausgang fragt der nächste Start, ohne Vermerk geht es nicht) |
| B-267 | S2 | Lehnte der Service nach dem Aktivieren noch etwas anderes ab, verdrängte das die Absage zum Profil | L | LP-9 | `messages.test.tsx`, `machine-store.test.ts` | behoben (beide haben ihren eigenen Platz) |
| B-268 | **S1** | In MDI ein Unterprogramm mit Werkzeugwechsel gerufen: War die Drehzahl für beide gleich, schaltete der Service die Spindel wieder aus und sagte nichts, das nächste `G1` fuhr mit stehendem Fräser. Mit zwei Wechseln darin lief der zweite Fräser so schnell wie der erste. Und nach `M3` ohne `S` wartete der nächste Vorschub ohne Ende | K | LP-9 | `test_commands.py`, `test_operations.py` | behoben (solche Aufrufe gehen nur in einem Programm, und schaltet der Service die Spindel aus, sagt er es) |
| B-269 | **S1** | `M72` und `M73` holen auch `M3` oder `M4` zurück: Ein Fräser schnitt links herum, seine Drehzahl stimmte, niemand fragte. Schalteten sie die Spindel aus, nannte der Dialog die Stelle nicht, nur eine frühere. Und nach einer berechneten Drehzahl zeigte er auf die Zeile, in der die richtige steht | K | LP-9 | `test_preview.py`, `test_program_check.py`, `test_spindle_truth.py` | behoben (die Richtung zählt je Werkzeug wie die Drehzahl, jedes Ausschalten zählt, und der Vergleich mit LinuxCNC prüft jede genannte Zeile) |
| B-270 | **S1** | Nach einem Tippfehler in MDI hält LinuxCNC alles an, auch eine laufende Spindel. Die Antwort nannte nur den Fehler, und das nächste `G1` fuhr mit stehendem Fräser. Ebenso nach jedem anderen Vorgang, der so scheitert | K | LP-9 | `test_operations.py`, `test_after_an_abort.py` | behoben (die Antwort beginnt mit „Die Spindel ist dabei ausgegangen“) |
| B-271 | S2 | `M66` wartet, bevor sein Satz `M5` oder `M6` ausführt. In `M66 M5` drehte das alte Werkzeug noch, seine Drehzahl galt aber als unbenutzt und damit auch für das nächste | K | LP-9 | `test_preview.py`, `test_spindle_truth.py` | behoben |
| B-272 | S2 | Hinter einem Relais mit Drehrichtung drehte das neue Werkzeug nach einem getippten Unterprogramm mit `M73` links herum, obwohl dort `M3` steht | K | LP-9 | `test_commands.py` | behoben (auch dort gehen solche Aufrufe nur in einem Programm) |
| B-273 | **S1** | Drückte jemand auf „aktivieren“, schrieb der Service zuerst auf die Platte und prüfte erst dann, ob die Maschine aus ist. Klemmte die Platte, kam ein „Stopp“ in dieser Zeit bis zu 8 s zu spät an | K | LP-9 | `test_runtime_supervisor.py` | behoben (die Prüfung kommt vor allem anderen) |
| B-274 | S2 | Fehlte die Datei vom Start, war sie gesperrt oder antwortete sie eine Sekunde lang nicht, galt sie als unverändert. Eine offene Frage war damit vergessen, und die Maschine lief still mit den alten Werten | K | LP-9 | `test_app.py`, `test_runtime_supervisor.py` | behoben (auch dann bleibt die Steuerung aus, bis jemand entscheidet) |
| B-275 | S2 | War „Konfiguration“ schon offen, fehlte in der Liste der Entwurf, den die Störung nennt. Wer das bisherige Profil für seine berichtigte Datei hielt, aktivierte wieder die alten Werte, und danach fragte niemand mehr | H | LP-9 | `configuration-view.test.tsx` | behoben (jeder neue Grund lädt die Liste neu) |
| B-276 | S2 | Wer im Terminal zum zweiten Mal den Simulator nannte und beim ersten Mal das Profil der Karte gewählt hatte, bewegte still die echte Maschine. Und was vor dem Update in der Datei geändert war, sagte niemand | K | LP-9 | `test_app.py` | behoben (im Terminal zählt jedes Mal, was dort steht, und nach dem Update fragt der erste Start) |
| B-277 | S3 | Bei jedem Update mit eigener Datei hieß es zu Unrecht, die Steuerung starte nicht. Jeder Wechsel zwischen Maschine und Simulator legte ein weiteres Profil ohne Werkzeuge und Nullpunkte an. Ohne Schreibrecht in der Ablage startete der Service gar nicht | K | LP-9 | `test_app.py`, `configuration-view.test.tsx` | behoben |
| B-278 | S2 | Ohne Terminal gestartet, etwa mit `nohup`, aus einem Skript oder durch einen KI-Agenten, hielt sich der Service für den Dienst. Galt das Profil einer Karte, bewegte sich still die echte Maschine, obwohl der Simulator genannt war | K | LP-9 | `test_app.py` | behoben (als Dienst zählt nur noch, wen systemd selbst gestartet hat) |
| B-279 | S2 | Nach manchem Update rät `update.sh` zu `install.sh`. Ohne `XORIAN_PROFILE` nannte der Dienst danach wieder den Simulator. Wer später seine eigene Datei berichtigte, fuhr still mit den alten Werten weiter | K | LP-9 | `test_installer.py` | behoben (`install.sh` übernimmt Datei und Konto aus dem Dienst, der schon eingerichtet ist) |
| B-280 | S3 | Antwortete die Profildatei beim allerersten Start nicht, etwa auf einem Stick, wartete der Service ohne Ende, und kein Bildschirm sagte, warum | K | LP-9 | `test_app.py` | behoben (auch hier gilt die Grenze von 3 s) |
| B-281 | S3 | Kam die Antwort auf eine alte Frage nach den Profilen zuletzt an, ersetzte sie die neue Liste. Der Entwurf, den die Störung nennt, fehlte dann wieder, und ein verspäteter Fehler löschte die ganze Liste | K | LP-9 | `configuration-view.test.tsx` | behoben (es zählt nur die Antwort auf die letzte Frage) |
| B-282 | S2 | Eine Drehzahl außerhalb des Profils nahm MDI an, und LinuxCNC drehte still mit der nächsten: `S500` an einer Spindel ab 6000 U/min mit 6000. Im Programm fragt danach der Startdialog, in MDI niemand, auch nicht bei einer berechneten oder in einem gerufenen Unterprogramm | K | LP-9 | `test_commands.py` | behoben (MDI nimmt nur Zahlen, die das Profil hat) |
| B-283 | S2 | `S12.000` sind für LinuxCNC 12 U/min. Nennt das Profil keine kleinste Drehzahl, wie in der Vorlage, fragte danach niemand, weder in MDI noch der Startdialog. Der Fräser bräche beim ersten Vorschub ab | K | LP-9 | `test_commands.py`, `test_program_check.py` | behoben (höchstens ein Vierhundertstel der größten Drehzahl gilt immer als Versehen) |
| B-284 | S3 | Kommt nach `M3` zuerst eine Pause (`M0`, `M66`) und erst dann das `S`, dreht das Werkzeug darin mit der letzten Drehzahl aus MDI, und niemand fragte. Wartet ein Satz zweimal, sah die Prüfung nur das zweite Mal | K | LP-9 | `test_preview.py`, `test_spindle_truth.py` | behoben |
| B-285 | S2 | Das Wiki riet, einen Aufruf ans Ende der Datei zu schreiben und sie zu starten. Steht darin auch ein Hauptprogramm, fräst es los, und der Aufruf kommt nie dran | K | LP-9 | Durchsicht | behoben (der Aufruf gehört in eine eigene Datei) |
| B-286 | S3 | Den genauen Grund einer Ablehnung zeigte der Schirm nur in vier Fällen, obwohl der Service ihn immer dazu schickt. Zu einer Drehzahl, die MDI nicht nimmt, stand dort „Diese Funktion ist in dieser Version gesperrt", zu einer unlesbaren Werkzeugtabelle „Das Kommando konnte nicht ausgeführt werden" | K | LP-9 | `messages.test.tsx`, `tools-view.test.tsx`, `machine.spec.ts` | behoben (der Satz des Service geht vor, das Wichtige steht vorn) |
| B-287 | S2 | Nach einer Drehzahl, die es an der Spindel nicht gibt, fragte der Startdialog nur, wenn das Programm sie selbst eingeschaltet hatte und dann schnitt. Lief sie schon von Hand, schnitt `S500` mit 6000. Auch `S30.000` an einer Spindel bis 24000 fiel nicht auf, und holte `M73` nach einem `S0` den Stand vom Start zurück, drehte sie wie zuletzt in MDI | K | LP-9 | `test_preview.py`, `test_program_check.py`, `test_spindle_truth.py` | behoben (es zählt jede Drehzahl, die das Programm nennt) |
| B-288 | S3 | Berechnet ein Satz eine Drehzahl und wartet darin (`S[900+1] M1`), während die Radiuskorrektur Fahrten zurückhält, hielt die Startprüfung die alte Drehzahl für die berechnete. Sie fragte dann nach dem falschen Grund oder nannte das nächste Werkzeug nicht | K | LP-9 | `test_preview.py` | behoben |
| B-289 | S2 | Wer ein Werkzeug von Hand einsetzt und es in MDI mit `M61` nennt, wie es das Wiki zeigt, durfte danach `M3` ohne `S` eingeben. Das neue drehte so schnell wie das alte, und niemand fragte | K | LP-9 | `test_operations.py`, `test_commands.py`, `test_tool_change.py` | behoben (es zählt wie `M6`) |
| B-290 | S3 | Rechnet ein Satz eine Drehzahl aus, wartet dabei, und gleich danach holt `M72` oder `M73` die alte zurück, erfuhr die Startprüfung sie nie. Hat die Spindel sie nicht, drehte sie in der Pause still mit der nächsten | K | LP-9 | `test_preview.py`, `test_program_check.py` | behoben (danach fragt der Startdialog) |
| B-291 | S2 | Eine Werkzeuglänge, die ein Programm mit `G10 L1` gesetzt hat, galt nur bis zum nächsten Neustart. Danach rechnete LinuxCNC ohne ein Wort wieder mit der alten aus der Tabelle, auch wenn Z inzwischen mit der neuen gesetzt war | E | LP-10 | `test_tool_table.py`, `test_control_start.py` | behoben (LinuxCNC beginnt mit denselben Maßen, und die Tabelle zeigt beide) |
| B-292 | S2 | Endet ein Programm dicht über einem hohen Teil, fuhr das nächste für ein flacheres daneben mit `G0 Z5` mitten hinein, ohne Frage | E | LP-10 | `test_program_start.py`, `test_work_place.py` | behoben (Rückfrage, siehe B-297) |
| B-293 | S2 | Ändert jemand das aktive Profil mit einem Editor, zeigte „Konfiguration“ die neuen Werte samt Funktionstests, und die Maschine fuhr mit den alten. Nach dem nächsten Einschalten galten die neuen, und niemand hatte sie bestätigt | H | LP-10 | `test_app.py`, `configuration-view.test.tsx` | behoben (die Steuerung bleibt aus, bis jemand das Profil geprüft und aktiviert hat) |
| B-294 | S2 | Kennt eine neue Fassung zum aktiven Profil eine Warnung, die es vorher nicht gab, stand sie nur unter „Diagnose“. Bestätigt hatte sie niemand | H | LP-10 | `test_app.py` | behoben (ebenso) |
| B-295 | S3 | Liegen zwei Dialoge übereinander, schienen die Tasten des unteren durch den oberen, mitten in dessen Text. Ein Druck darauf traf nichts | L | LP-10 | `safety-styles.test.ts` | behoben |
| B-296 | S2 | Hat ein Programm ein Werkzeug mit `G10 L1` vermessen, und jemand legte danach ein anderes an, änderte oder löschte eines, ging die alte Länge des vermessenen nebenbei mit. Die gemessene war weg, auch wenn Z schon damit genullt war, und niemand fragte. Gemessen: 6,25 mm zu tief | E | LP-10 | `test_tool_table.py`, `tools-view.test.tsx` | behoben (zuerst ist zu entscheiden, welche Maße gelten) |
| B-297 | S2 | Die Frage nach dem höheren Teil (B-292) verglich nur die Höhe der Nullpunkte und ob Z einmal ganz oben war. Sie kam nicht, wenn das erste Programm mit `G53 G0 Z0` endete, wenn seit dem Einschalten noch keines lief, nach einem „Stopp“ während des Startens, nach dem Nullen am hohen Teil und wenn beide Nullpunkte auf dem Tisch liegen. Und ihr Rat, nur Z hochzufahren, führte 15 mm tief ins hohe Teil. Umgekehrt fragte sie bei zwei Schraubstöcken mit 0,05 mm Unterschied jedes Mal | E | LP-10 | `test_work_place.py`, `test_program_start.py`, `test_program_runner.py` | behoben, seit B-306 mit einer neuen Regel |
| B-298 | S2 | Geht nach einem Update jemand zur alten Fassung zurück, arbeitet damit weiter und aktualisiert wieder, galten still die Nullpunkte und Werkzeuge vom ersten Update. Ebenso, wer den Namen der Maschine im aktiven Profil von Hand änderte | H | LP-10 | `test_machine_data.py`, `test_runtime_supervisor.py` | behoben (übernommen wird einmal, und noch einmal nur, was die alte Fassung danach geändert hat) |
| B-299 | S3 | Scheitert das Aktivieren eines Profils mit geänderter Achse, läuft das vorige wieder, aber seine Bezugshöhe war weg, jeder Nullpunkt galt als unsicher, und zurücknehmen ließ sich nichts mehr. Dasselbe geschah, wenn nur das Verfahrende ohne Schalter anders war, und vorher stand es nirgends | H | LP-10 | `test_parameter_file.py`, `test_machine_data.py` | behoben (es zählt erst, wenn die Steuerung damit lief, nur wenn sich eine Stelle wirklich verschiebt, und es steht vor dem Aktivieren als Warnung da) |
| B-300 | S2 | Die Bezugshöhe blieb gültig, obwohl die Länge ihres Werkzeugs falsch war und berichtigt wurde, und auch, wenn Z von Hand neu referenziert. Jedes danach gemessene Werkzeug hatte denselben Fehler: Mit 5 mm zu kurzer Länge fährt es 5 mm zu tief | H | LP-10 | `test_tool_table.py`, `test_commands.py` | behoben (dann lehnt der Service ab, bis sie neu gemerkt ist) |
| B-301 | S2 | Hat jemand das aktive Profil von Hand geändert, verglich der Expertenmodus die geänderte Datei mit sich selbst: „Keine Abweichung zum aktiven Profil“, während die Maschine mit anderen Werten arbeitete | H | LP-10 | `test_profile_management.py`, `configuration-view.test.tsx` | behoben (verglichen wird mit dem Wortlaut, der aktiviert wurde) |
| B-302 | S3 | Wird ein Werkzeugwechsel abgebrochen, bevor nach dem Einschalten jemand gesagt hat, was steckt, hieß es nach dem nächsten Start „zuletzt T1“, obwohl T2 steckte | E | LP-10 | `test_tool_table.py` | behoben |
| B-303 | S2 | Zwei Fenster: Stellte eines das Koordinatensystem um, sprang die Wahl im offenen Dialog zum Nullen des anderen mit, und „Nullpunkt setzen“ verstellte das falsche Teil. Meldete eines „nichts“ in der Spindel, verschwand das im anderen angetippte Werkzeug vom Bildschirm, und „So ist es“ schickte es trotzdem | L | LP-10 | `setup-view.test.tsx`, `tools-view.test.tsx` | behoben (eine Wahl bleibt, wie sie ist, und was zur Wahl stand, bleibt stehen) |
| B-304 | S2 | Beim Nullen mit einer Zahl war die vorgegebene 0 nicht markiert. Wer links von ihr tippte und „-3“ schrieb, bekam „-30“ und konnte das bestätigen | L | LP-10 | `setup-view.test.tsx` | behoben |
| B-305 | S3 | Eine gemessene Strecke sprang ohne Hinweis auf 0, wenn ein anderes Fenster neu maß, und kam nach dem Verlust der Referenz von selbst wieder. Nach dem Nullen zeigten die Istwerte weiter die Strecke | L | LP-10 | `frame.test.tsx` | behoben |
| B-306 | S2 | Auch die Regel aus B-297 fuhr noch still ins hohe Teil, je 35 mm unter seine Oberkante: Sie kannte nur das letzte Teil und hielt jedes am selben Nullpunkt für das eigene. So nach dem Parken am Programmende, morgens nach der Referenzfahrt, mit dem hohen Teil zwischen zwei flachen, wenn das Programm selbst zum Wechselplatz fährt, wenn Z für das flache am hohen gesetzt ist und mit Werkzeugen ohne Länge. Zum Teil hatte er vorher genau den Rat des Dialogs befolgt. Eine erste Korrektur hielt noch alles für ein Teil, was von einem Nullpunkt aus gefräst ist: Wer danach nur an einem von zweien fräste oder nullte, räumte das andere vom Tisch | E | LP-10 | `test_work_place.py`, `test_program_runner.py`, `test_program_start.py` | behoben (der Service merkt sich jedes Teil, jede Stelle daran für sich, und prüft jede Fahrt des Programms gegen alle, ADR-0030) |
| B-307 | S3 | Dieselbe Regel fragte bei gleich hohen Teilen ohne Grund, bei zwei Schraubstöcken in einem Programm und bei zwei Seiten im selben Schraubstock vor jedem Stück. Wer immer dasselbe bestätigt, liest nicht mehr | E | LP-10 | `test_work_place.py` | behoben (Rückzug und Starthöhe zählen nicht, und nach einem bestätigten Lauf bis zum Ende fragt derselbe Weg nicht mehr) |
| B-308 | S3 | Verstellte ein Programm Z, und danach nullte jemand X, nannte der Startdialog für Z den Falschen: „Zuletzt geändert von Hand“ | E | LP-10 | `test_zero_history.py`, `test_zero_questions.py` | behoben (jede Achse hat ihre eigene Ursache) |
| B-309 | S2 | Wer zur alten Fassung zurückging, dort nur ein Nullpunktsystem wählte und wieder aktualisierte, hatte ohne Frage die Nullpunkte vom Tag des ersten Updates. Es stand nur im Protokoll. Ging die Uhr des Rechners nach, verfiel umgekehrt still, was er mit der alten eingerichtet hatte | H | LP-10 | `test_machine_data.py`, `test_parameter_file.py`, `test_runtime_supervisor.py` | behoben (es zählt, was die alte Fassung geändert hat, nicht die Uhr, eine Meldung sagt es, und jeder Nullpunkt wird einmal bestätigt) |
| B-310 | S3 | Wer mit „Länge aus Z-Position“ beim Bezugswerkzeug nur nachsah und 0,03 mm danebenlag, machte die Bezugshöhe ungültig | H | LP-10 | `test_tool_table.py` | behoben |
| B-311 | S2 | Hat ein Programm ein Werkzeug vermessen, Z ist damit genullt, und dann wählt jemand „Maße der Tabelle“, fuhr das nächste Programm um den Unterschied zu tief, gemessen 6,25 mm, und niemand sagte etwas. Ebenso nach jeder anderen Länge, die nach dem Nullen kürzer eingetragen wird | E, H | LP-10 | `test_zeroed_with.py`, `test_program_runner.py`, `test_tools_live.py`, `tools-view.test.tsx` | behoben (der Service merkt sich, mit welcher Länge Z genullt ist, und fragt vor dem Start) |
| B-312 | S2 | Fuhr ein anderes Fenster Z weg, während „Bezugshöhe merken“ offen war, stand das nirgends. Jedes danach gemessene Werkzeug war um diesen Weg zu kurz und fuhr zu tief | L | LP-10 | `tools-view.test.tsx` | behoben (Hinweis und kurze Sperre wie beim Nullen; bei „Länge aus Z-Position“ fehlte die Sperre noch, siehe B-320) |
| B-313 | S3 | „Werkzeug speichern“ tat scheinbar nichts, wenn es die Nummer schon gab oder die Tabelle veraltet war: Die Absage stand außerhalb des Bildes | L | LP-10 | `tools-view.test.tsx` | behoben (sie rollt ins Bild; für die anderen Dialoge siehe B-321) |
| B-314 | S3 | Im Wiki stand noch, Werkzeuge und Nullpunkte gehörten zum Profil und seien nach dem Aktivieren neu anzulegen. Nach den Abnahmeschritten für zwei Teile galt weiter G55, ohne dass es dastand | Text | LP-10 | keiner, reiner Text | behoben |
| B-315 | S3 | Rest von B-305: Maß das andere Fenster von genau derselben Stelle aus, etwa beide Male gleich nach der Referenzfahrt, sprangen die Istwerte doch wieder vom Werkstück auf die Strecke | L | LP-10 | `frame.test.tsx` | behoben |
| B-316 | S3 | Verfiel die Bezugshöhe, weil Z von Hand neu referenziert ist, hieß es „Noch ist keine gemerkt“ | L | LP-10 | `tools-view.test.tsx` | behoben (der Satz nennt, wann sie verfällt) |
| B-317 | S3 | Zweimal „Werkzeug speichern“ auf einer langsamen Leitung: Gespeichert war, und in Rot stand, die Tabelle habe sich inzwischen geändert | L | LP-10 | `tools-view.test.tsx` | behoben (solange es unterwegs ist, ist der Knopf gesperrt) |
| B-318 | S3 | Löschte jemand die Datei des aktiven Profils, sagte „Konfiguration“: „Zurzeit gilt noch kein Profil. Die Steuerung bleibt aus“, während die Maschine bereit war zu fahren | H, L | LP-10 | `test_profile_management.py`, `configuration-view.test.tsx` | behoben (es steht mit „Datei fehlt“ in der Liste, und ein Entwurf daraus holt den aktivierten Wortlaut zurück) |
| B-319 | S3 | Schaltete ein anderes Fenster die Maschine aus, war „Nullpunkt setzen“ grau, ohne dass der Dialog den Grund nannte | L | LP-10 | `setup-view.test.tsx` | behoben |
| B-320 | S2 | Rest von B-312: Fuhr ein anderes Fenster Z weg, während jemand „Länge aus Z-Position“ drücken wollte, nahm die Taste 2 ms nach dem Halt die Länge von dort, gemessen 31 statt 30 mm. Der Hinweis lag bis 1024 × 600 unter den Knöpfen. Wer danach Z mit diesem Werkzeug nullt, fährt mit allen anderen zu tief | L | LP-10 | `tools-view.test.tsx`, `frame.spec.ts` | behoben (die Taste wartet, bis Z 0,7 s steht, und der Hinweis rollt ins Bild) |
| B-321 | S3 | Rest von B-313: Auch unter „Vergleichen“, „Was steckt?“, „Bezugshöhe“ und beim Zurücknehmen einer alten Änderung stand die Absage auf kleinen Bildschirmen außer Sicht. Der gelbe Pfeil über den Knöpfen verdeckte sie selbst dann, wenn sie ins Bild rollte | L | LP-10 | `tools-view.test.tsx`, `origins-dialog.test.tsx`, `frame.spec.ts` | behoben (der Browsertest misst es auf neun Größen nach) |
| B-322 | S3 | Ließ sich die Datei des aktiven Profils nicht lesen oder war sie leer, bot „Konfiguration“ den aktivierten Wortlaut nicht an, obwohl der Vertrag und die Störungshilfe es versprachen. Lag die Datei vom Start mit genau diesem Wortlaut daneben, hieß es, sie laute anders | H, L | LP-10 | `test_profile_management.py`, `test_app.py`, `configuration-view.test.tsx` | behoben (wie bei einer fehlenden Datei) |
| B-323 | S3 | Wer X, Y und Z nullte und ein Programm startete, das genau dort mit `G1 Z-1` oder einem Bogen beginnt, wurde ohne Grund gefragt, ob dort noch ein anderes Teil steht | H | LP-10 | `test_work_place.py`, `test_checked_path.py` | behoben (es steht dort schon an seinem Teil) |
| B-324 | S2 | Führte ein Programm im Eilgang genau auf die Stelle hinab, an der eben jemand Z genullt hatte, und fräste erst danach, schwieg die Startprüfung | H | LP-10 | `test_work_place.py` | behoben |
| B-325 | S2 | Ein Programm für zwei Teile, erst das hohe in G54, dann `G55` und `G0 Z5`: Schon der erste Lauf fuhr ohne Frage 35 mm tief durch das hohe, das er eben gefräst hatte. Nach dem ersten eigenen Schnitt zählte das eigene Teil nicht mehr. Und umgekehrt galt eine Höhe, die für das flache genannt war, auch auf dem Weg zum hohen | E | LP-10 | `test_work_place.py`, `test_program_start.py` | behoben (mit jedem Nullpunkt beginnt ein neuer Weg, und was am vorigen gefräst ist, steht noch da) |
| B-326 | S3 | Beginnt eine Rampe oder Wendel kurz über dem Teil, wie bei fast jedem CAM, wusste der Service danach nicht mehr, wie hoch das Teil ist. Jedes Bohrprogramm, das niedriger darüber fuhr, fragte ohne Grund, bei gleich hohen Einzelstücken 1,8-mal je Teil | H | LP-10 | `test_work_place.py` | behoben (sie zählt nur mit ihrem Ende) |
| B-327 | S2 | Wer nur G54 benutzt, das hohe Teil stehen lässt und es für ein flaches daneben neu nullt, nahm das hohe damit vom Tisch. Das zweite Stück des flachen fuhr vom Parkplatz 35 mm tief hindurch, in 56 von 160 nachgestellten Abläufen. Mit einem Messerkopf reichte dessen Bahn bis über den Platz daneben | E | LP-10 | `test_work_place.py`, `test_program_start.py` | behoben (in keinem der 160) |
| B-328 | S2 | Stand die Spitze beim Nullen von Z auf dem Tisch neben dem hohen Teil, hielt der Service den Tisch für dessen Oberseite. Ein flaches, das zuerst dran war, fuhr 35 mm tief hindurch | E | LP-10 | `test_work_place.py`, `test_program_start.py` | behoben (stand sie für X oder Y höher als für Z, weiß niemand, wie hoch es ist) |
| B-329 | S2 | Wer am hohen Teil Z statt X drückte und es gleich zurücknahm, hatte dem Service trotzdem dessen Oberseite falsch gezeigt. Das nächste Programm fuhr 25 mm tief hinein | H | LP-10 | `test_work_place.py`, `test_program_runner.py` | behoben |
| B-330 | S2 | War ein Weg bestätigt, während dort nichts stand, blieb er frei, auch wenn später ein neues hohes Teil dort lag: auf dem Tisch genullt und gleich in voller Tiefe umfräst. Wie hoch es ist, zeigte dann kein Schnitt, und der Weg führte 35 mm tief hindurch | E | LP-10 | `test_work_place.py`, `test_program_start.py` | behoben (frei bleibt er nur, wenn die Oberseite bekannt ist) |
| B-331 | S2 | Ohne Länge in der Werkzeugtabelle galten Höhen weiter, die mit dem vorigen Fräser gemessen sind. War der neue 20 mm länger und nur ein Nullpunkt neu gesetzt, fuhr er 10 mm tief ins andere Teil | E | LP-10 | `test_work_place.py`, `test_program_start.py` | behoben (nur was jemand gleich nacheinander nullt, gilt als mit demselben Fräser gemessen) |
| B-332 | S3 | Kam ein flacheres Einzelstück in denselben Schraubstock, galten die Bohrungen des vorigen weiter. Drei kleine Programme je Teil fragten zusammen 1,7- bis 2,0-mal, nie mit Grund. Und wer immer dasselbe bestätigt, liest nicht mehr | H | LP-10 | `test_work_place.py` | behoben (noch 0,07- bis 0,09-mal) |
| B-333 | S2 | Der Service merkte sich 20 Teile, und jede Kopie in einem Nest zählte. Nach drei Nestern zu acht war das hohe Teil vergessen, und der nächste Weg führte 45 mm tief hindurch | H | LP-10 | `test_work_place.py` | behoben (jetzt 60, und wenn er etwas vergisst, fragt er danach einmal) |
| B-334 | S3 | Zwei Schraubstöcke im Wechsel, 20 mm auseinander: Fuhr das Bohrprogramm niedriger als das nebenan, fragte er bei jedem Stück, weil zwischen zwei eigenen Bohrungen ja ein fremdes Teil stehen könnte. Dass ein Programm davor dort alles gefräst hatte, wusste er nicht | H | LP-10 | `test_work_place.py` | behoben |
| B-335 | S3 | Mit 20 bekannten Teilen brauchte die Vorschau für 200.000 Sätze 14,9 s. Bei 15 s bricht sie ab, und dann ist nichts mehr geprüft | H | LP-10 | gemessen | behoben (für jede Fahrt schließt er zuerst aus, was weit weg ist) |
| B-336 | S2 | Wer am nächsten Teil nur Z nullte und X und Y vergaß, oder am höheren nur X und Y und Z vergaß, startete ohne Frage. Das Programm fuhr dann am alten Teil oder zu tief am neuen. In beiden Fällen hatte er die Spitze eben erst woanders oder höher stehen | H | LP-10 | `test_work_place.py`, `test_program_check.py` | behoben (beides ist eine Frage) |
| B-337 | S2 | Wer G54 an einem Teil ganz genullt hatte und es dann am Nachbarn neu nullte, Z zuerst oder an derselben Leiste, nahm das erste damit vom Tisch: Der Service hielt beide Berührungen für ein Teil. Das Programm für das flache fuhr dann 35 mm tief durch das hohe | H | LP-10 | `test_work_place.py` | behoben (jedes Teil hat seine eigene Ausdehnung und sein eigenes Z) |
| B-338 | S2 | Lag gestern eine große Platte auf dem Tisch oder war die Opferplatte mit eigenem Nullpunkt geplant, hielt der Service heute das hohe Teil für so groß wie sie. Wer dann am flachen daneben fräste, nahm es damit vom Tisch, und das nächste Programm fuhr 35 mm tief hinein. Ebenso bei zwei Rohteilen, die in einem Zug geplant waren | H | LP-10 | `test_work_place.py` | behoben (ein altes Teil macht das neue nicht größer, und von einem großen Rechteck ist nur weg, was höchstens 50 mm neben dem neuen liegt) |
| B-339 | S2 | Ab dem 31. Schnitt an einem Nullpunkt wuchs jeder weitere mit dem nächstgelegenen zusammen, auch quer über den Tisch. Das hohe Teil dazwischen galt dann als eigenes, und niemand fragte | H | LP-10 | `test_work_place.py` | behoben (zwei wachsen nur zusammen, wenn sie nah beieinanderliegen) |
| B-340 | S2 | Ein bestätigter Weg blieb für dasselbe Programm frei, auch wenn es dort selbst wieder gefräst hatte: dieselbe Datei in beiden Schraubstöcken, oder ein Trockenlauf ohne Teile und danach mit. Es fuhr dann 35 mm tief durch sein eigenes Teil von eben | H | LP-10 | `test_work_place.py` | behoben (frei bleibt nur der Weg über das eigene Teil, bevor es daran fräst) |
| B-341 | S2 | Ein schmales hohes Teil zwischen zwei flachen galt als ersetzt, sobald G54 für die flachen neu genullt war | H | LP-10 | `test_work_place.py` | behoben (liegt dort die Ecke eines anderen, steht es noch da) |
| B-342 | S2 | Ein Messerkopf fährt beim Überlauf über den Nachbarn. Weil dessen Bohrungen unter der Bahn lagen, galt er als ersetzt, und der Schnitt ging 40 mm tief durch ihn | H | LP-10 | `test_work_place.py` | behoben (der Überlauf zählt nicht als eigenes Teil) |
| B-343 | S2 | Liegt der Nullpunkt auf dem Tisch und schneidet ein Programm eine 20 mm dicke Platte in einem Zug durch, hielt der Service den Tisch für ihre Oberseite. Das Programm für eine dünne daneben fuhr 15 mm tief hinein | H | LP-10 | `test_work_place.py` | behoben für Platten, für die der Fräser mehr als 20 mm hinabgeht. Darunter steht es bei den Grenzen in ADR-0030 |
| B-344 | S2 | Nach einem „Stopp“ fragte der Dialog nur, ob der Fräser noch im Teil steckt. Dass das geänderte Programm weiter hinten durch ein hohes fährt, verschwieg er | H | LP-10 | `test_program_check.py` | behoben (er fragt nach beidem) |
| B-345 | S2 | Nach einem Stromausfall fragt der Dialog einmal nach dem ganzen Tisch. Trat diese Frage hinter eine andere zurück, etwa bei `G92 Z0`, galt sie trotzdem als beantwortet | H | LP-10 | `test_program_check.py`, `test_program_runner.py` | behoben (es zählt nur, was im Dialog stand) |
| B-346 | S2 | Ein bestätigter Weg galt auch 5 mm daneben noch als frei. Führte er 2 mm am hohen Teil vorbei, war das zu viel | H | LP-10 | `test_work_place.py` | behoben (höchstens 2 mm) |
| B-347 | S3 | Fährt ein Programm zuerst an einen festen Platz zum Werkzeugwechsel, riet der Dialog, X und Y vorher über das eigene Teil zu stellen, und fragte danach dasselbe wieder. Haben zwei Programme an einem Teil gefräst, nannte er manchmal das, das gerade starten sollte | H | LP-10 | `test_work_place.py`, `test_program_check.py` | behoben (Rat „im Programm oder im CAM“, und es gilt das Programm, dessen Höhe zählt) |
| B-348 | S3 | Wer zuerst alle Teile nullt und dann das flache bohrt, wurde von Loch zu Loch gefragt, obwohl das andere Teil 80 mm weit weg ist | H | LP-10 | `test_work_place.py` | behoben (zwischen zwei eigenen Schnitten steht das eigene Teil, solange niemand in der Nähe an einem anderen genullt hat) |
| B-349 | S2 | Liegt G55 auf dem Boden einer Tasche, an derselben Ecke wie G54, galt das hohe Teil nach der Gravur dort als ersetzt durch ein flaches. Das nächste Programm fuhr 13 mm tief in den Rand der Tasche | H | LP-10 | `test_work_place.py` | behoben (ein tieferer Nullpunkt an derselben Ecke ist ein zweiter am selben Teil) |
| B-350 | S2 | Wer ein Teil umspannte oder von einem zweiten Nullpunkt aus bohrte, nahm ihm damit seinen Rand: Der Service kannte danach nur noch die Bohrungen. Ein Messerkopf am Teil daneben lief beim Überlauf ohne Frage in das hohe hinein | H | LP-10 | `test_work_place.py` | behoben (was höchstens 50 mm neben den neuen Schnitten liegt, geht auf das neue über, aber nur als „so weit reicht es wohl“. Beim ersten Versuch galt es als eigener Grund, und das nächste Programm fuhr 35 mm tief durch ein anderes hohes darauf) |
| B-351 | S2 | Endete die eigene Bahn mitten in dem, was am Nachbarn gefräst ist, galt sie als Schnitt am eigenen Teil und war keine Frage. Und wo ein Messerkopf beim Überlauf hinkam, galt der Nachbar als ersetzt, mit nur einem Nullpunktsystem ganz | H | LP-10 | `test_work_place.py` | behoben (ein Schnitt durch bekannte Stellen eines anderen ist eine Frage, und ein Überlauf ersetzt nichts) |
| B-352 | S2 | Ein bestätigter Weg zum eigenen Teil blieb auch dann frei, wenn er mitten hindurchführte, etwa nach einem Trockenlauf ohne Teile | H | LP-10 | `test_work_place.py` | behoben (frei bleibt er nur, solange er über allem liegt, was das Programm dort fräst) |
| B-353 | S2 | B-338 war nur mit mehreren Nullpunktsystemen behoben. Mit nur G54 oder nach einer einzigen Planbahn nahm ein Teil auf der großen Platte das andere weiter mit vom Tisch | H | LP-10 | `test_work_place.py` | behoben |
| B-354 | S2 | Ragt das schmale hohe Teil aus B-341 vorn heraus, liegt seine Ecke nicht zwischen den beiden flachen. Dann galt es weiter als ersetzt | H | LP-10 | `test_work_place.py` | behoben (es zählt auch, wo daran gefräst oder berührt ist) |
| B-355 | S2 | Zählt Z vom Tisch und fährt ein Programm neben der Platte im Eilgang bis dicht über ihn hinab, galt der Tisch als ihre Oberseite | H | LP-10 | `test_work_place.py` | behoben, wenn der Fräser dabei mehr als 20 mm hinabgeht, wie B-343 |
| B-356 | S3 | Unnötige Fragen: nach dem Umspannen nach der ersten Seite, beim Planen mit einem breiten Messerkopf nach dem Teil davor oder dahinter, beim zweiten Programm auf einer langen Platte und bei zwei Teilen mit Z auf dem Tisch bei jedem Stück | H | LP-10 | `test_work_place.py` | behoben |
| B-357 | S3 | In einer Serie aus zwei Schraubstöcken, links hoch und geplant, rechts flach, fragte der Dialog rechts bei jedem Start. Für ihn reichte das linke Teil durch das rechte hindurch | H | LP-10 | `test_work_place.py` | behoben (durch das eigene Teil reicht kein anderes, und eine Kontur zeigt, wo ein geplantes endet) |
| B-358 | S3 | Auf einem großen Tisch, auf dem jedes Stück woanders liegt, fragte der Dialog nach Teilen, an deren Stelle längst ein anderes steht. Mit den Korrekturen B-351 und B-353 wuchs das auf zwei von drei Starts. Das fiel erst beim letzten Nachmessen auf | H | LP-10 | `test_work_place.py` | behoben (zwei Teile stehen nie an derselben Stelle. Ein Test zählt jetzt, wie oft auf so einem Tisch umsonst gefragt wird) |
| B-359 | S2 | Berührte der Taster beim Joggen etwas, hielt LinuxCNC die Achse ohne Rampe an. Ein Schrittmotor kann das nicht: Sie liefe nach und fiele mit einem Schleppfehler aus oder verlöre Schritte | I | LP-11 | `test_probing_live.py` | behoben (die Achse bremst mit Rampe, und mit dem Taster joggt sie nur so schnell, wie er nachgeben kann) |
| B-360 | S2 | Nach dem Übernehmen einer gemessenen Länge rechnete LinuxCNC mit der alten weiter, bis jemand das Werkzeug neu nannte. Der Bildschirm sagte Z 15, und die Spitze stand 18 mm tief in der Platte | H | LP-11 | `test_probing_live.py`, `test_tool_table.py` | behoben (sie gilt sofort. Ist Z mit genau diesem Werkzeug und der alten Länge genullt, bleibt die alte, und eine Warnung sagt es) |
| B-361 | S2 | Ein Wechsel auf den Taster war offen oder abgebrochen, und die Steuerung startete neu. Danach wusste niemand mehr, dass er stecken kann, und die Spindel drehte sich mit ihm | G | LP-11 | `test_control_start.py` | behoben (was stecken kann, steht in den Notizen, bis jemand nachsieht) |
| B-362 | S2 | Drückte jemand im Augenblick der Berührung eine zweite Achse, lief sie mit voller Geschwindigkeit weiter, in 2 von 22 Versuchen 18 mm am Teil entlang | I | LP-11 | `test_probing.py` | behoben (in jedem Takt hält der Maschinenprozess an, was schneller ist als erlaubt. Nachgemessen: höchstens 0,93 mm) |
| B-363 | S2 | Ein Fräsprogramm ohne `M3`, wie es zu einer Spindel mit eigenem Schalter gehört, startete mit dem Taster darin und drückte ihn wie einen Fräser in das Teil | I | LP-11 | `test_program_check.py`, `test_checked_path.py` | behoben (der Start ist gesperrt) |
| B-364 | S2 | Nach „Stopp“ drückt der Taster vielleicht noch gegen das Teil. Zwölf Schritte zu 1 mm in dieselbe Richtung fuhren ihn 12 mm hinein, und auf dem Bildschirm stand nichts davon | I | LP-11 | `test_probing_live.py` | behoben (in diese Richtung geht es nicht weiter, und in der Titelzeile steht, warum) |
| B-365 | S2 | Ein Werkzeug, das ganz oben noch tiefer hängt, als der Messtaster hoch ist, fuhr im Eilgang seitlich in ihn hinein | I | LP-11 | `test_probing_live.py` | behoben (laut Tabelle zu lang: abgelehnt. Sonst endet es auf dem letzten Stück im Suchgang) |
| B-366 | S2 | Bohrer, Senker und V-Nutfräser, die breiter sind als die Tastfläche, standen beim Messen mit der Spitze daneben und kamen bis zu 8 mm zu kurz heraus | I | LP-11 | `test_probe_commands.py` | behoben (der Dialog fragt, wo das Werkzeug am tiefsten ist) |
| B-367 | S3 | Meldet kein Umrichter die Drehzahl, fuhr gleich nach `M5` ein noch drehender Fräser auf den Messtaster | I | LP-11 | `test_probe_commands.py` | behoben (er wartet so lange, wie die Spindel zum Hochlaufen braucht) |
| B-368 | S3 | Stand der Taster schon neben der Außenecke, streifte die Kugel sie nur. X lag bis zu 1,4 mm daneben, und niemand erfuhr es | I | LP-11 | `test_probe_commands.py` | behoben (dann gilt keine der beiden Kanten) |
| B-369 | S3 | Solange sich das Signal des Tasters nicht gezeigt hatte, suchte er zwar nicht, joggte aber so schnell wie sonst. Ohne Stecker hielte ihn dabei nichts an | I | LP-11 | `test_probing.py` | behoben (bis dahin 120 mm/min) |
| B-370 | S2 | Verfiel ein Ergebnis, während jemand „Nullpunkt setzen“ drücken wollte, lag unter dem Finger plötzlich „Antasten starten“, und die Achsen fuhren los | L | LP-11 | `probing-dialog.test.tsx`, `frame.spec.ts` | behoben (das Ergebnis bleibt stehen, nur nicht mehr zum Übernehmen) |
| B-371 | S2 | War der Messtaster dauernd ausgelöst, etwa mit gerissenem Draht, hielt eine Berührung des Tasters nichts mehr an, weder beim Joggen noch in MDI noch im Programm. Gemessen: 36 mm in das Teil | I | LP-11 | `test_probing_live.py`, `test_probe_signal.py` | behoben (jeder hat seine eigene Flanke, und eine zweite Berührung beginnt für LinuxCNC neu) |
| B-372 | S3 | Ein Doppelklick auf eine Skizze wählte die Richtung gleich mit, in die der Taster fährt | L | LP-11 | `frame.spec.ts` | behoben (der nächste Schritt nimmt erst nach 0,7 s einen Druck an) |
| B-373 | S3 | „Werkzeuglänge messen“ nannte nicht, welches Werkzeug gemessen wird. Wer eines einsetzte und das Nennen vergaß, trug seine Länge bei dem davor ein | L | LP-11 | `probing-dialog.test.tsx` | behoben (es steht auf der Taste, darüber mit seiner Länge) |
| B-374 | S3 | Galt nach einer Zeile in MDI `G7`, setzten Nullen und Übernehmen in X den halben Wert und sagten, es habe nicht geklappt | D | LP-11 | `test_probing_live.py` | behoben |
| B-375 | S3 | Nach jedem Antasten galt `G64` ohne `P`, und eine getippte Bahn rundete ihre Ecken beliebig | D | LP-11 | `test_probing_live.py` | behoben (die Toleranz gilt danach wieder) |
| B-376 | S2 | Wohin eine Berührung ging, sagte das letzte Kommando statt der Fahrt. Nach einer Zeile in MDI war keine Richtung gesperrt, und zwölf Schritte gingen 12 mm in das Teil. Nach einem Umkehren war es die falsche. Riss das Kabel, während Z nach oben fuhr, blieb nur der Weg nach unten | I | LP-11 | `test_probing_live.py`, `test_contact_model.py` | behoben (es zählt der Weg der letzten 60 ms, nach oben geht es immer, und solange etwas anliegt, fährt nichts Getipptes und kein Programm) |
| B-377 | S2 | Eine kürzere Werkzeuglänge galt sofort, obwohl Z mit der längeren genullt war: in zwei kleinen Schritten, mit Z in einem anderen System oder nach `G10 L20` in MDI. Der Bildschirm zeigte Z 5, und die Spitze stand 4 mm im Teil | H | LP-11 | `test_probing_live.py`, `test_zeroed_with.py` | behoben (sie wartet, bis jemand sagt, was steckt, und danach steht am Istwert, dass beides nicht passt) |
| B-378 | S2 | Stand der Taster beim Einschalten neben dem Teil, endete die erste Referenzfahrt von X an ihm, und die zweite schob ihn 45 mm daran entlang | I | LP-11 | `test_probing_live.py`, `setup-view.test.tsx` | behoben (sie fragt, und der Dialog rät, zuerst Z nach oben zu fahren) |
| B-379 | S3 | Hatte der Taster im Profil inzwischen eine andere Nummer, oder wusste die Steuerung nach einem Neustart noch gar nichts, hielt sie ihn nicht für möglich, und `M3` ging durch | G | LP-11 | `test_machine_notes.py` | behoben (er kann stecken, bis jemand nachsieht) |
| B-380 | S3 | Waren beide ausgelöst, nannte der Bildschirm den falschen. Und nach einem Neustart bat er, den Taster anzutippen, obwohl das erst zählt, wenn jemand gesagt hat, dass er steckt | L | LP-11 | `setup-view.test.tsx`, `protocol.test.ts` | behoben |
| B-381 | S2 | Nach „Stopp“ im Probelauf standen X und Y nach 0,07 s, aber der Service wartete mit der Antwort, bis LinuxCNC die gedachte Achse nach oben geholt hatte. Mit 10 % Eilgang hieß es so lange „Stopp nicht bestätigt, Not-Aus benutzen!“, und bei null endete es nie | J | LP-12 | `test_dry_run.py`, `test_dry_run_live.py`, `machine.spec.ts` | behoben (bestätigt ist, sobald alles steht, und für die gedachte Achse zählt kein Regler) |
| B-382 | S2 | „Pause“ war auf dem Weg zum Programm bedienbar und wurde abgelehnt. X und Y fuhren weiter, und 3 s später drehte die Spindel | J | LP-12 | `test_dry_run.py`, `test_dry_run_live.py`, `machine.spec.ts` | behoben (sie hält in jeder Laufart an, was wegen „Start“ fährt) |
| B-383 | S3 | Nach „Stopp“ im Probelauf stand die zuletzt gelesene Zeile da, nicht die, in der er hielt, und es gab keinen Fortschritt | J | LP-12 | `test_dry_run.py` | behoben |
| B-384 | S3 | Auf dem Telefon und auf hochkant gehaltenen Tablets stand nach einem Probelauf nur „12 / 12“ da, nichts von „Nur geprobt“ | L | LP-12 | `frame.spec.ts` | behoben (ohne Restzeit steht dort, wie es um das Programm steht) |
| B-385 | S3 | Bei einem Programm mit `G91` riet der normale Start zu „Sicher anfahren“, und dort riet der Dialog zum normalen Start | J | LP-12 | `test_run_mode.py` | behoben (er rät nur, was auch geht) |
| B-386 | S3 | Auf einem schmalen Bildschirm war von der Meldung zum Werkzeug nur „Hier verlangt das Programm T1…“ zu lesen | L | LP-12 | `test_dry_run.py` | behoben („Nicht wechseln“ steht vorn) |
| B-387 | S3 | Auf einem quer gehaltenen Telefon lag „Nach oben muss das Werkzeug jetzt frei sein“ halb unter einem Streifen, und starten ließ es sich trotzdem | L | LP-12 | `frame.spec.ts` | behoben |
| B-388 | S3 | Gleich nach „Probelauf starten“ stand 0,3 s lang „Programm läuft“ da. Und fiel die Steuerung im Probelauf aus, hieß es, das Teil sei nicht fertig | L | LP-12 | `dry-run.test.tsx`, `test_run_mode.py` | behoben |
| B-389 | S2 | Wer nach einem abgebrochenen Probelauf bei ausgeschalteter Maschine eine neue Werkzeuglänge eintrug, las „so rechnet die Steuerung ab sofort“. Mit der Referenzfahrt galt wieder die alte, und die Spitze stand 15 mm zu tief | J | LP-12 | `test_dry_run.py`, `test_dry_run_live.py` | behoben (die Länge von vorher gilt genau einmal wieder) |
| B-390 | S2 | Mit dem Taster in der Spindel ging „Sicher anfahren“. X fuhr 255 mm mit ihm, schneller als er joggen darf, bevor das Programm den Fräser verlangte | J | LP-12 | `test_run_mode.py`, `test_dry_run_live.py` | behoben (gesperrt wie der Probelauf) |
| B-391 | S2 | Verglichen war nur der erste Schnitt. Merkte sich ein Programm mit `#5420` oder `G28.1` die Stelle vom Start, lag nach „Sicher anfahren“ ein späterer Schnitt 90 mm daneben | J | LP-12 | `test_cuts.py`, `test_first_cut.py`, `test_dry_run_live.py` | behoben (verglichen wird jede Fahrt im Vorschub) |
| B-392 | S2 | Ein langes Werkzeug reicht auch ganz oben noch in ein hohes Teil. Der Service kannte das Teil und seine Höhe, riet zu „Sicher anfahren“, und die Spitze fuhr 20 mm unter der Oberkante hindurch | J | LP-12 | `test_first_cut.py`, `test_dry_run_live.py` | behoben (danach fragt der Dialog in jeder Laufart, und er rät dann außen herum) |
| B-393 | S2 | `G38.3` endet im Probelauf ohne Berührung und ohne Fehler. Mit `G10 L20` machte ein Programm daraus einen Nullpunkt, und die nächste Zeile fuhr 15 mm in das Teil | J | LP-12 | `test_run_mode.py`, `test_dry_run_live.py` | behoben (ein Programm, das antastet, bekommt keinen Probelauf) |
| B-394 | S3 | Stand das Werkzeug in der Spindel nicht in der Tabelle, ging nach einem Probelauf nichts mehr, weder MDI noch Nullen noch „Was steckt?“ | J | LP-12 | `test_dry_run.py`, `test_dry_run_live.py` | behoben (vorher gesperrt, danach gilt die Spindel als leer) |
| B-395 | S3 | Stand Z schon ganz oben, war ein Programm mit `G53 G0 Z0` und `G92 Z100` als Probelauf gesperrt, von weiter unten aus nicht | J | LP-12 | `test_first_cut.py` | behoben |
| B-396 | S3 | Ist Z noch nie genullt, liegt der Nullpunkt an der Spindelnase. Der Service hielt ihn für die Oberkante des Teils und fragte nach „Stopp“ mitten in der Abnahme, ob das eigene Teil bis dort hinaufreicht | J | LP-12 | `test_first_cut.py`, `test_tool_change.py` | behoben (kommt keine Spitze je bis zum Nullpunkt hinauf, sagt er nichts über das Teil) |
| B-397 | S2 | Kam „Pause“ beim letzten Bremsen vor dem ersten Schnitt, begann „Fortsetzen“ das Programm in LinuxCNC von selbst. Im Einzelsatz drehte die Spindel, und es fräste los, statt vor der ersten Zeile zu halten, in 22 von 24 Versuchen | J | LP-12 | `test_dry_run.py`, `test_dry_run_live.py` | behoben (in die Betriebsart für das Programm geht es erst nach „Fortsetzen“) |
| B-398 | S2 | Beginnt ein Programm mit einer Suche genau dort, wo das Werkzeug steht, etwa auf einer Antastplatte, tastete es nach „Sicher anfahren“ 100 mm daneben, 5 mm unter der Oberkante des Teils | J | LP-12 | `test_first_cut.py`, `test_cuts.py`, `test_dry_run_live.py` | behoben (Suchfahrten zählen beim Vergleich mit) |
| B-399 | S2 | Verglichen war nur, wo ein Schnitt endet. Begann ein späterer dort, wo das Werkzeug beim Start stand, zog er sich quer über das Teil | J | LP-12 | `test_first_cut.py`, `test_dry_run_live.py` | behoben |
| B-400 | S2 | Fräste ein Programm ein hohes Teil mit einem kurzen Fräser und fuhr danach mit einem langen ganz oben darüber, reichte der 20 mm hinein, und niemand fragte. Im Probelauf ebenso, wenn von Anfang an der lange steckt | J | LP-12 | `test_first_cut.py`, `test_run_mode.py`, `test_dry_run_live.py` | behoben (auch das eigene Teil zählt) |
| B-401 | S3 | Wer gleich nach „Start“ pausierte, sah danach weder Fortschritt noch Restzeit. Der Service hielt den Lauf schon für beendet | J | LP-12 | `test_dry_run.py`, `test_dry_run_live.py` | behoben (angenommen ist ein Start erst, wenn der Status den Lauf nennt) |
| B-402 | S3 | Hat an einem Teil nur jemand genullt, hieß es auch 120 mm daneben „über eine Stelle, an der zuletzt jemand genullt hat“ | J | LP-12 | `test_run_mode.py` | behoben (vielleicht über das Teil) |
| B-403 | S1 | Auf der Seite „Drehrichtung“ zeigte der Pfeil die Summe aller Schritte. Nach zwei vor und einem zurück war die ehrliche Antwort „wie der Pfeil“, und eine verkehrt laufende Achse galt als nachgewiesen. Die Referenzfahrt danach fuhr 399 mm ins falsche Ende | N | LP-13 | `test_commissioning_axes.py`, `card.spec.ts` | behoben (gefragt ist nur nach dem letzten Schritt, vorgewählt ist 1 mm) |
| B-404 | S1 | Wer einen Punkt mit „Noch einmal“ anzweifelte und dabei einen Fehler fand, behielt den alten Nachweis. „Alles ist nachgewiesen“ stand grün über „Not-Aus: Eingang 16 statt 0“, und die Maschine ließ sich einschalten | N | LP-13 | `test_commissioning.py`, `commissioning.test.tsx` | behoben (das alte Ergebnis gilt sofort nicht mehr, vorher fragt die Seite) |
| B-405 | S1 | Niemand sagte, welches Ende „X minus“ ist, und niemand prüfte es. Waren beide verwechselt, fuhr „Vom Endschalter wegfahren“ 5 mm tiefer hinein | N | LP-13 | `test_commissioning_axes.py`, `card.spec.ts` | behoben (der Bildschirm nennt das Ende in Worten, und jede Achse fährt selbst auf jeden ihrer Schalter. Bis dahin nur 1 mm) |
| B-406 | S1 | Parken ging mit einem Werkzeug, dessen Länge niemand gemessen hatte: 0 mm zählte als kurz. Es stand danach bei Z −95 | N | LP-13 | `test_parking.py`, `test_profile.py` | behoben (abgelehnt. Ein Werkzeug darf nur stecken, wenn ab der Spindelnase gemessen ist, und das ist zu bestätigen) |
| B-407 | S1 | Eine Achse, die von Hand referenziert, bekam ihre Referenz ohne jeden Nachweis und fuhr danach mit voller Geschwindigkeit in eine unbekannte Richtung | N | LP-13 | `test_commissioning.py`, `test_setup_commands.py` | behoben (auch von Hand erst nach Seite 1 bis 4, Drehrichtung, Maßstab und Schaltern dieser Achse) |
| B-408 | S1 | Referenzfahrt, Jog und Parken gingen mit ungeprüftem Maßstab. Bei einem Viertel der Schritte fährt die Achse viermal so weit und so schnell | N | LP-13 | `test_commissioning.py` | behoben (wie B-407) |
| B-409 | S1 | Die Seite „Referenzfahrt“ verlangte eine Hand am Endschalter einer fahrenden Achse und sagte nicht, an welchem. Und X suchte, während Z noch unten stand | N | LP-13 | `test_commissioning_axes.py` | behoben (keine Hand an der Achse mehr, Z ist zuerst dran. In der Checkliste zieht eine zweite Person den Draht im Schaltschrank) |
| B-410 | S1 | Ein zweites Gerät konnte einschalten und referenzieren, während am ersten jemand laut Auftrag die Hände in der Maschine hatte. Seine Antworten zählten unter dem Namen des anderen | N | LP-13 | `test_commissioning.py`, `test_setup_mode.py`, `test_setup_commands.py` | behoben (so lange schaltet niemand ein, und die Prüfung gehört dem Gerät, das sie begonnen hat) |
| B-411 | S1 | Beim Not-Aus schlug die Seite die Klemme vor, die sich zuletzt änderte, also oft die Störungsmeldung eines Antriebs. Auf der Taste stand eine andere Nummer als die, die ins Profil kam | N | LP-13 | `test_commissioning.py`, `commissioning.test.tsx`, `card.spec.ts` | behoben (erst sein eigener Draht zeigt, welche es ist. Die Nummer auf der Taste geht mit der Antwort mit) |
| B-412 | S2 | Die Anleitung schickte erst am Schluss zur Checkliste. Den Not-Aus zu messen, die Nocken anzusehen und den Umrichter ohne Motor zu prüfen, gehört davor. Ohne Strom an den Antrieben kam Seite 3 nicht weiter | N | LP-13 | [Eine Maschine einrichten](../wiki/neue-maschine.md) | behoben |
| B-413 | S1 | Bei einer Spindel am Relais verlangte die Seite eine kleine Drehzahl und startete mit 24.000 | N | LP-13 | `test_setup_commands.py`, `commissioning.test.tsx` | behoben (kein Feld, sondern „läuft sofort mit voller Drehzahl“) |
| B-414 | S1 | „Zwei Motorphasen tauschen“ stand da ohne ein Wort vom Abschalten, über einer eingeschalteten Maschine | N | LP-13 | `test_commissioning_axes.py` | behoben (zuerst im Umrichter umkehren, sonst vom Netz trennen und die Entladezeit abwarten) |
| B-415 | S2 | Ein Schalter an einer Klemme, die laut Profil frei ist, wurde nie gefunden, in 28 von 28 Fällen. Die Nachbildung ließ dort Strom fließen und verdeckte es | N | LP-13 | `test_commissioning.py`, `mesa_rig.py` | behoben |
| B-416 | S2 | Meldeten sich zwei Eingänge zugleich, zählte der verlangte, oder der andere wurde vorgeschlagen | N | LP-13 | `test_commissioning.py` | behoben (dann zählt keiner, und die Seite nennt beide) |
| B-417 | S2 | „Weiter prüfen“ sprang zu einem schon berichtigten Punkt zurück und warf seine Berichtigung weg. Ein Neustart löschte alle | N | LP-13 | `test_commissioning.py`, `test_machine_notes.py` | behoben (sie liegen bei der Maschine, und die Seite geht weiter) |
| B-418 | S2 | „Z ohne Strom“ galt als nachgewiesen, auch wenn das Profil das Gegenteil sagte. 0,1 mm in zehn Sekunden hieß „bleibt stehen“ | N | LP-13 | `test_commissioning_axes.py` | behoben (30 s, und alles zählt, was zu sehen ist) |
| B-419 | S2 | Mit Spiel in der Spindel und 0,2 mm Vorlauf kam ein Maßstab mit 2 % Fehler heraus und galt danach als nachgewiesen | N | LP-13 | `test_commissioning_axes.py` | behoben (2 mm Vorlauf in derselben Richtung) |
| B-420 | S2 | Lief die Spindel nur links herum falsch, riet die Seite zum Tausch der Motorkabel. Danach lief sie rechts herum falsch, und das galt als nachgewiesen | N | LP-13 | `test_commissioning_axes.py` | behoben (stimmt rechts, geht es um den Befehl für links) |
| B-421 | S2 | Als Nachweis für das Netzwerkkabel zählte jeder Ausfall der Karte. Und ein Endschalter galt als geprüft, während nur eine andere Achse fuhr | N | LP-13 | `test_pins.py`, `test_mesa_driver.py`, `test_commissioning_axes.py` | behoben (die Steuerung unterscheidet jetzt „antwortet nicht“ von „hat sich abgeschaltet“) |
| B-422 | S2 | Ab Seite 1 verdeckte die rote Meldung vom absichtlich abgezogenen Kabel jede spätere Ablehnung. Man drückte, und nichts geschah | N | LP-13 | `commissioning.test.tsx`, `messages.test.tsx` | behoben (sie steht auf der Seite selbst) |
| B-423 | S2 | Der „Halt am Endschalter“ führte auf zwei Wegen in eine Schleife, aus der kein Hinweis half | N | LP-13 | `test_commissioning_axes.py` | behoben (durch B-405 ersetzt) |
| B-424 | S2 | „Angaben“ öffnete von selbst den Simulator oder einen alten Entwurf. Fremde Verfahrwege standen grün als „vollständig“ da | N | LP-13 | `configuration-view.test.tsx` | behoben (erst wählt jemand, was er ändern will) |
| B-425 | S2 | „Zurücknehmen“ gleich nach dem Tippen nahm zwei Änderungen zurück, die zweite unsichtbar auf einer anderen Seite | N | LP-13 | `profile-form.test.tsx` | behoben |
| B-426 | S2 | „Entwurf mit diesen Werten“ überschrieb ungespeicherte Angaben ohne Frage | N | LP-13 | `configuration-view.test.tsx` | behoben |
| B-427 | S2 | „24.000“ Umdrehungen wurden 24, und die Prüfung nahm es an | N | LP-13 | `format.test.ts`, `profile-form.test.tsx` | behoben (abgelehnt, mit Erklärung) |
| B-428 | S2 | Das Feld für die Pulszeiten rechnet in µs, die Fehlermeldung nannte Nanosekunden und bestätigte so den Fehler | N | LP-13 | `profile-form.test.tsx` | behoben |
| B-429 | S2 | Trat ein, was die Seiten „Maßstab“ und „Z ohne Strom“ herausfinden sollen, war die Messuhr zerdrückt | N | LP-13 | Text | behoben (zuerst 1 mm mit dem Lineal, unter Z gar keine) |
| B-430 | S3 | Fehlende Auswahl war nicht gelb, „Entwurf speichern“ zeigte keine Wirkung, und mit F1 bis F6 ging eine getippte Zahl verloren | N | LP-13 | `profile-form.test.tsx`, `frame.test.tsx` | behoben |
| B-431 | S3 | Sätze und Namen, die nicht stimmten, ein Doppeldruck, der die nächste Seite gleich mit begann, und auf dem Telefon lag der Auftrag 2500 Pixel über dem Rand | N | LP-13 | `commissioning.test.tsx`, `test_wiki.py` | behoben |
| B-432 | S2 | Parken begann mit einem Regler auf 0 %, und Z fuhr hinab, sobald ihn jemand aufdrehte. Dazu kleinere Lücken: der Weg nach dem Schalter, der letzte Draht einer Seite, ein früherer Name der Maschine | N | LP-13 | `test_parking.py`, `test_commissioning.py`, `test_machine_data.py` | behoben |
| B-433 | S2 | In neueren Browsern war nach dem ersten Auftrag der Inbetriebnahme die ganze Anzeige leer, „Stopp“ eingeschlossen. Ein Rollbefehl liefert dort einen Wert zurück, und React hielt ihn für etwas anderes | N | LP-13 | `crash-guard.test.tsx`, `frame-behaviour.spec.ts`, `card.spec.ts` | behoben (und zerbricht die Anzeige doch einmal, sagt sie, was noch anhält, und kommt von selbst wieder) |
| B-434 | S1 | Ging die Maschine an einem Endschalter nicht aus, verlangte der Bildschirm sofort den Not-Aus. Wer das tat, hatte damit nachgewiesen, dass der Endschalter wirkt | N | LP-13 | `test_commissioning_axes.py` | behoben (es zählt nur, was binnen einer halben Sekunde bei geschlossener Kette geschieht) |
| B-435 | S1 | Kaum war der letzte Schalter losgelassen, konnte ein zweites Gerät einschalten, mit der Hand noch in der Maschine. Ebenso, sobald das Tablet einschlief oder die Steuerung neu startete | N | LP-13 | `test_commissioning_hands.py`, `test_setup_commands.py`, `test_runtime_supervisor.py`, `card.spec.ts` | behoben (gesperrt, bis jemand „Prüfen beenden“ drückt. So lange gilt auch kein anderes Profil) |
| B-436 | S1 | „Z ohne Strom“: Wer ausschaltete statt den Not-Aus zu drücken, maß an einer Z, die längst unten lag. „Hält von selbst“ kam ins Profil, und vor dem Absinken warnte danach nichts mehr | N | LP-13 | `test_commissioning_axes.py` | behoben (dann beginnt die Messung von vorn) |
| B-437 | S1 | Fiel die Karte während der Fahrt aus, standen im Status nur Platzhalter, und der Referenzschalter galt als nachgewiesen | N | LP-13 | `test_commissioning_hands.py`, `test_commissioning_axes.py` | behoben (ohne Steuerung zählt nur das Netzwerkkabel) |
| B-438 | S1 | Den Not-Aus einmal gedrückt und entriegelt, und vier Drähte galten als geprüft, die niemand angefasst hatte | N | LP-13 | `test_commissioning_hands.py` | behoben (so lange zählt nichts, und danach wartet der Service, bis die Antriebe wieder laufen) |
| B-439 | S2 | Lag der Finger beim Beginnen schon auf dem Schalter, stimmte „Jemand drückt ihn gerade“ beim zweiten Druck, und aus dem richtigen Öffner wurde ein Schließer | N | LP-13 | `test_commissioning_hands.py`, `commissioning.test.tsx` | behoben (gefragt ist nach dem, was gerade ist, und ins Profil kommt es erst in Ruhe) |
| B-440 | S2 | Nach „umgekehrt ins Profil“ kam sofort der nächste Schalter dran, während der erste noch gedrückt war. Hingen beide an einem Eingang, galt der zweite mit dem Loslassen als nachgewiesen | N | LP-13 | `test_commissioning_hands.py` | behoben |
| B-441 | S2 | Blieb von zwei Schaltern einer ausgelöst, begann die Prüfung von vorn mit Werten aus zwei verschiedenen Augenblicken | N | LP-13 | `test_commissioning_hands.py` | behoben |
| B-442 | S2 | Die Seite „Schalter“ begann auch mit gedrücktem Not-Aus. Nach dem Entriegeln bot sie dessen Eingang als Endschalter an | N | LP-13 | `test_commissioning_hands.py` | behoben (wie B-438) |
| B-443 | S2 | Mit gedrücktem Not-Aus oder einem Taster, der schon im Schrank lag, verlor die Seite am Ende Nachweise, und niemand sagte warum | N | LP-13 | `test_commissioning_hands.py` | behoben (sie nennt vorher, was sich noch meldet) |
| B-444 | S2 | Auf „Ja, wie der Pfeil“ folgte später „Andersherum“. Beides blieb stehen, und im Entwurf waren die Enden vertauscht | N | LP-13 | `test_commissioning_corrections.py` | behoben (mit der Drehrichtung fällt weg, was auf ihr beruhte) |
| B-445 | S2 | Wer einen Wert von Hand änderte, zu dem noch eine Berichtigung wartete, sah in der Inbetriebnahme gar nichts mehr | N | LP-13 | `test_commissioning_corrections.py` | behoben (die Berichtigung verfällt) |
| B-446 | S2 | Beim Maßstab ließ sich die Messuhr schon nullen, während die Achse noch fuhr. Aus 800 Schritten je mm wurden 851. Die Sperre dagegen fragte nach etwas, das nur die Nachbildung im Test meldete | N | LP-13 | `test_setup_commands.py` | behoben |
| B-447 | S2 | Dass die Enden einer Achse vertauscht sind, stand schon unter „zu berichtigen“, und „Vom Endschalter wegfahren“ fuhr trotzdem tiefer hinein | N | LP-13 | `test_commissioning_corrections.py`, `test_setup_commands.py` | behoben (abgelehnt, mit dem Rat, sie von Hand wegzudrehen) |
| B-448 | S2 | Mehrere Berichtigungen zusammen ergaben ein ungültiges Profil, und weiter kam niemand | N | LP-13 | `test_commissioning_corrections.py` | behoben (was im Weg ist, weicht vorläufig aus) |
| B-449 | S2 | Ohne Referenzschalter kam Z zuletzt an ihre Enden. X und Y fuhren, während das Werkzeug noch unten hing | N | LP-13 | `test_commissioning_axes.py` | behoben |
| B-450 | S3 | Kleinigkeiten: das Ende stand beim Hinstellen nicht in Worten da, ein Hinweis blieb stehen, eine falsche Berichtigung ließ sich nicht verwerfen, und mit gültiger Referenz endete die Fahrt auf den Schalter an der Softwaregrenze | N | LP-13 | `commissioning.test.tsx`, `test_commissioning_axes.py` | behoben |
| B-451 | S2 | Seit sich die Seite nach einem Fehler von selbst neu lädt (LP-13), war ein ungespeicherter Entwurf danach weg, und niemand hatte gefragt | L | LP-14 | `tab-draft.test.tsx`, `frame-behaviour.spec.ts` | behoben |
| B-452 | S2 | „Löschen“ nahm auch, was inzwischen ein anderer unter dem Namen gespeichert hatte, und ging schon, bevor zu sehen war, was dort steht | L | LP-14 | `program-view.test.tsx`, `test_unseen_text.py` | behoben |
| B-453 | S2 | Zwischen dem Lesen und dem Speichern lag ein Augenblick, in dem ein zweites Gerät speichern konnte. Dessen Stand war dann ohne Frage weg | L | LP-14 | `test_unseen_text.py` | behoben (der Service vergleicht und speichert in einem Schritt) |
| B-454 | S2 | Kam die Antwort auf „Löschen“ erst nach einer Weile, sprang die Auswahl zurück auf das geladene Programm, obwohl längst ein anderes gewählt war | L | LP-14 | `program-view.test.tsx` | behoben |
| B-455 | S3 | Eine Datei mit Leerzeichen oder Umlauten im Namen, so wie sie aus dem CAM kommt, lehnte der Service ab, und niemand half weiter | L | LP-14 | `program-name.test.ts`, `program-view.test.tsx` | behoben (die Seite schlägt einen Namen vor) |
| B-456 | S3 | Ein Fehler im Text eines Profils nannte seine Zeile nur auf Englisch, und die Taste daneben führte in ein Formular, in dem er nicht steht | L | LP-14 | `configuration-view.test.tsx`, `test_profile.py` | behoben |
| B-457 | **S1** | Wer jedes Teil `1001.nc` nennt und immer G54 nimmt, las im Startdialog eine einzige Zeile für mehrere frühere Teile. Dachte er an eines und hielt den Knopf, waren alle vergessen, und in das, das noch dastand, fuhr das Werkzeug ohne Frage | L | LP-14 | `test_other_parts.py`, `other-parts.test.tsx` | behoben (jedes hat seine Zeile) |
| B-458 | **S1** | Kommt ein zweites Programm mit eigenem Nullpunkt an dasselbe Teil, stand es unter dem Namen des ersten in der Liste und sah nach einem aus, das längst weg ist | L | LP-14 | `test_other_parts.py`, `other-parts.test.tsx` | behoben (von Anfang an angekreuzt, mit Erklärung) |
| B-459 | S2 | Nach dem Vergessen prüft der Dialog noch einmal, und die Haken waren weg. Dieselbe Zeile stand leer da, darunter der Knopf, der sie vergisst | L | LP-14 | `other-parts.test.tsx` | behoben |
| B-460 | S2 | Entwürfe von Profilen ließen sich löschen, obwohl sie inzwischen jemand geändert hatte, und wer gar keine Fassung nannte, löschte alles | L | LP-14 | `test_unseen_text.py`, `configuration-view.test.tsx` | behoben |
| B-461 | S2 | Brach beim Öffnen eines Programms kurz die Verbindung ab, galt es als unlesbar, und „Löschen“ nahm danach, was auch immer dort stand | L | LP-14 | `program-view.test.tsx` | behoben |
| B-462 | S2 | Lehnte der Service eine Datei oder ein Speichern ab, während der Bediener schon in einer anderen Ansicht war, erfuhr er es nie. Danach lud er das alte Programm und hielt es für das neue | L | LP-14 | `program-view.test.tsx` | behoben (es steht in der Meldezeile) |
| B-463 | S2 | In einem gedrehten Koordinatensystem mit `G52` oder `G92` nannte der Editor den ersten Schnitt an der falschen Stelle | L | LP-14 | `test_first_cut.py`, `test_preview_process.py` | behoben |
| B-464 | S2 | Auf kleinen Bildschirmen blieb neben Hinweis und Suche eine einzige Zeile Text. In die Suchfelder passten zwei Buchstaben, und was die Suche fand, lag unter dem Rand | L | LP-14 | `frame.spec.ts`, `frame-configuration.spec.ts` | behoben |
| B-465 | S3 | Kleinigkeiten: Ein getippter Name mit Umlaut wurde nur abgelehnt, ein zweiter Druck auf „Speichern“ hielt den ersten für eine fremde Änderung, was jemand anderes schon gelöscht hatte, blieb in der Liste, und fehlte am Ende eines Profils eine Klammer, stand keine Zeile da | L | LP-14 | `program-name.test.ts`, `program-view.test.tsx`, `test_profile.py` | behoben |
| B-466 | **S1** | Ein Programm fräst eine Reihe von Teilen von einem Nullpunkt aus, und nur das mittlere kommt weg. Der Dialog nannte die Mitte der Reihe. Dort stand wirklich nichts mehr, und nach dem Knopf fuhr das nächste Programm ohne Frage in das linke | L | LP-14 | `test_other_parts.py`, `other-parts.test.tsx` | behoben (gefragt ist nach dem ganzen Bereich) |
| B-467 | **S1** | Zwei Teile sind in einem Zug geplant, das rechte bekommt noch ein eigenes Programm und kommt dann weg. Das linke gilt seitdem als ersetzt, und in der Liste stand nur der Platz des rechten. Nach dem Knopf warnte vor dem linken niemand mehr | L | LP-14 | `test_other_parts.py` | behoben (der Bereich reicht 50 mm weiter, so weit wie die Warnung) |
| B-468 | S2 | Blieb auf „Speichern“ die Antwort aus, waren die Tasten danach für immer grau, auch als die Verbindung wieder da war, und niemand erfuhr, warum | L | LP-14 | `program-api.test.ts`, `program-view.test.tsx` | behoben (nach 15 s sagt es die Seite) |
| B-469 | S3 | Kleinigkeiten: Dass ein Programm nicht gelöscht ist, erfuhr in einer anderen Ansicht niemand, nach einer verlorenen Antwort galt der eigene Text als fremde Änderung, in einer schmalen Meldezeile war nur der Name zu lesen, und warum ein Text fehlt, verschwand wieder, sobald die Liste kam | L | LP-14 | `program-view.test.tsx` | behoben |
| B-470 | S2 | Ubuntu Server spielt Sicherheitsupdates von selbst ein und startet danach die Dienste neu, die etwas davon benutzen. Das trifft auch den Service, mitten im Programm. Gleich nach dem ersten Start sperrt es damit außerdem die Pakete, und wer genau dann installierte, kam nicht weiter | O | LP-15 | `test_installer.py`, `test_system_units.py`, `installation_check.py` | behoben (beides ist abgeschaltet, aktualisiert wird bei ausgeschalteter Maschine, und die Installation wartet, bis Ubuntu fertig ist) |
| B-471 | S2 | Die Seite meldete „geladen“, das Fenster hielt sich für gezeichnet, und auf dem Bildschirm war nichts zu sehen, auch kein „Stopp“. Braucht ein Bild länger als 100 ms, hört Qt auf zu zeichnen | O | LP-15 | `test_screen.py`, `screen_check.py` | behoben (das Fenster fotografiert den Bildschirm und sieht nach) |
| B-472 | S2 | War am selben Rechner ein zweites Fenster offen, bemerkte niemand, dass der Bildschirm der Maschine abgestürzt war | O | LP-15 | `test_health_and_static_hosting.py`, `test_installer.py` | behoben (nur das eigene Fenster zählt als Bildschirm) |

B-66 bis B-472 stehen nicht im Prüfbericht. Sie fielen erst bei LP-3 bis LP-15 auf, B-67 bis
B-70, B-78 bis B-91, B-93 bis B-185, B-190 bis B-290, B-296 bis B-358, B-360 bis B-450 und B-457 bis B-469 fast alle durch die unabhängige Gegenprüfung, B-92 durch zufällige
Programme, B-177 durch das Modell des Bedieners, B-433 durch den Testdurchgang an der nachgebildeten Karte. Der Quelltext auf `main` hat dieselben Fehler. Nur B-94, B-105, B-106, B-123, B-139, B-141 bis
B-144, B-150, B-155 und B-156 kamen erst mit der Umsetzung, durch die Stopp-Leiter aus LP-3, die Fahrt nach oben aus LP-6, den
Schutz der Seite aus LP-5, die Meldungen aus LP-6 und den Umbau von Nullen, Installation und Update aus LP-8.
B-137, B-138, B-140, B-146, B-148, B-149, B-151 bis B-154, B-157 bis B-185, B-241 bis B-243, B-247 bis B-249, B-260, B-262, B-269, B-271, B-284 und B-287 bis B-290 sind Lücken in
Rückfragen, die es auf `main` gar nicht gibt. B-186 bis B-189 fielen bei LP-9 im Quelltext des Kartentreibers und am nachgebildeten Aufbau
auf, B-190 bis B-193, B-195 bis B-197, B-199 bis B-204, B-206 bis B-212, B-214 bis B-216, B-220, B-224, B-228, B-232, B-235, B-238, B-240, B-245, B-246, B-250, B-251, B-255 bis B-259, B-261, B-264, B-265, B-267, B-268, B-272 bis B-279, B-281 und B-285 kamen erst mit LP-9, B-296 bis B-358 mit LP-10, B-360 bis B-380 mit LP-11, B-381 bis B-402 mit LP-12, B-403 bis B-451 mit LP-13, B-457 bis B-459, B-463 und B-466 bis B-468 mit LP-14, B-471 mit LP-15, B-198
steckt seit LP-2 in der Freigabekette, B-219 seit LP-3 im Maschinenprozess, B-222 und B-230 seit LP-8 in der Profilablage. Auf
`main` lief gar keine Karte (B-26).

- **B-66:** Der Service machte für „minus" Geschwindigkeit *und* Weg negativ, LinuxCNC nimmt
  die Richtung aber nur aus der Geschwindigkeit. Betroffen waren alle schrittweisen Jogs.
- **B-67:** Ein `G91` oder `G20` aus einer MDI-Zeile oder einem gestoppten Programm galt beim
  nächsten Start weiter. Im selben Programm fuhr Z so nach Stopp und neuem Start doppelt so
  tief. Außerdem zeichnete die Vorschau Sätze mit Schrägstrich, die Maschine übersprang sie.
- **B-68:** Ein Kontextmenü oder NumLock verschluckt das Loslassen. Die Achse fuhr bis ans
  Ende ihres Verfahrwegs.
- **B-69:** „Weiter" nach dem Ausschalten des Einzelsatzes fuhr, was hinter `M2` noch stand.
- **B-70:** Die Anzeige sagte „bereit", während die Spindel lief.
- **B-71:** Der Interpreter schreibt beim Einlesen alle Parameter zurück. Ein Nullpunkt, den
  der Bediener im selben Augenblick setzte, konnte so verschwinden.
- **B-72:** LinuxCNC zählt Werkzeuge nach ihrer Zeile in der Tabelle, die Vorschau verstand
  die Zahl als Tasche. Mit T5 in Tasche 12 und T7 in Tasche 3 zeigte sie T1 und T2. Außerdem
  begann sie am Maschinennullpunkt statt an der Achslage: Ein relativer Weg am Anfang endete
  woanders.
- **B-73:** LinuxCNC gibt den Namen in `o<…> call` an eine Shell. Im Versuch legte ein
  Programm so eine Datei an, einmal beim Betrachten der Vorschau und einmal im Lauf.
- **B-74:** LinuxCNC prüft nur das Ende eines Bogens. Im Versuch fuhr X 2 mm über den
  Verfahrweg und brach dort ab, danach galt die Achse als nicht referenziert.
- **B-75:** `M2` und `M30` stellen auf `G54` zurück. Dasselbe Programm fuhr beim ersten Start
  nach X 70, beim zweiten nach X 20.
- **B-76:** Nullpunkt und Werkzeuglänge heben sich beim Rechnen nicht genau auf. Lag das
  Ergebnis in der 15. Stelle über der Grenze, blieb das Programm vor dem Werkzeugwechsel stehen.
- **B-77:** Bei 20 000 Zeilen stand der Browser nach jeder Zeile 0,85 s, und mit ihm der
  Stopp-Knopf. Jetzt sind es zwei Bilder, auch bei 300 000 Zeilen.
- **B-78:** Hervorgehoben war „G1 X90 (Tiefe 5)", gefahren wurde Tiefe 25. Wer den Text dann
  ohne jede Änderung speicherte, überschrieb die neue Fassung mit der alten.
- **B-79:** Es genügte, beim Bearbeiten ein anderes Programm in der Liste anzutippen.
- **B-80:** Beim Start lud die Vorschau neu, und der Fortschritt erschien. Beides stand über
  dem Knopf und änderte dabei seine Höhe.
- **B-81:** Der Interpreter liest weit voraus. Ein Abbruch setzt ihn auf den Stand einer
  früheren Bewegung zurück, der Status behält den neuen. Nach „Stopp" im Spindelhochlauf stand
  `G55` in der Anzeige, das nächste Programm fuhr in `G54`, im Versuch 100 mm daneben. Ein nie
  erreichtes `G20` machte aus getippten 3 mm eine Fahrt auf 76 mm.
- **B-82:** LinuxCNC fragt nach einem Wechsel, wo die Achsen stehen. Das Vorschaumodul nennt
  dafür das Ende der letzten Geraden, in deren Nullpunkt und Einheit. Danach lagen relative
  Wege im Versuch 30 mm daneben, und Zollprogramme mit einem Wechsel zeigte es außerhalb der
  Maschine. `M61` wechselt das Werkzeug, ohne dass die Vorschau davon erfährt: Z fuhr 40 mm
  tiefer als gezeigt. Und liegt das Ende eines vollen Kreises 0,02 mm weiter außen, fährt
  LinuxCNC ihn, die Vorschau zeigte ihn nicht. Auch Splines begann sie am falschen Ort.
- **B-83:** Ein Programm, das `#100` nur unter einer Bedingung setzt, fuhr nach X 120 statt wie
  geprüft nach X 30. Bis LP-4 gab es auch keine Prüfung, die davor hätte warnen können.
- **B-84:** LinuxCNC schneidet nach 254 Byte ab. Fällt der Schnitt in ein „ä", liefert das
  Python-Modul ein kaputtes Ergebnis, und der Prozess endet beim Zugriff. Auf `main` war das
  der Service, seit LP-3 der Maschinenprozess samt Freigabe.
- **B-85:** Programme, Werkzeugtabelle und Profile speicherte der Service in derselben
  Schleife, die auch „Stopp" annimmt. Wartet die Platte 2 s, wartet der Stopp mit.
- **B-86:** LinuxCNC hält einen Weg im Vorschub zurück, bis der nächste kommt. Fragt es
  dazwischen die Maschine nach ihrer Lage, vergisst es ihn. Die Achse blieb im Versuch bei
  `T5 M6 G1 Z-5` auf Z -30 stehen, und der nächste Eilgang begann in dieser Tiefe.
- **B-87:** LinuxCNC merkt sich, wie viele Wiederholungen noch fehlen, und vergisst es weder beim
  Stopp noch beim Laden. Das nächste Programm hob Z viermal statt sechsmal an, und sein Eilgang
  fuhr 4 mm tiefer als geprüft.
- **B-88:** Mit einer Bahntoleranz ersetzt LinuxCNC kurze Bögen durch Geraden und achtet dabei
  nur auf die letzte Umdrehung. Aus drei Umdrehungen hinab wurde ein Stich 6 mm in die Tiefe.
- **B-89:** Gerade Splines teilt LinuxCNC durch null und lässt sie aus. Der nächste Eilgang fuhr
  im Versuch bis 9,5 mm neben der geprüften Bahn.
- **B-90:** Nach einem Abbruch schreibt LinuxCNC seinen vorausgelesenen Stand in die Datei mit den
  Nullpunkten. Not-Aus und danach den Rechner ausschalten genügte: Am nächsten Morgen lag X 60 mm
  daneben, und die Anzeige nannte den neuen Wert, als wäre nichts gewesen.
- **B-91:** `G64` ohne Toleranz ist die Vorgabe von LinuxCNC. Bei 3000 mm/min fehlten an einer
  rechtwinkligen Ecke 1,5 mm, eine V-Nut wurde 0,55 mm zu flach.
- **B-92:** Eine Bohrung in Halbkreisen hinab und unten ein voller Kreis: In einem gedrehten
  Nullpunktsystem fehlte im Versuch einer von zwanzig dieser Kreise, ohne jede Meldung. Das
  nächste Werkzeug hätte dort volles Material vorgefunden.
- **B-93:** Mit Radiuskorrektur setzt LinuxCNC den Anfang eines Bogens aus dem Weg davor und sein
  Ende aus dem Bogen selbst zusammen. Weil das Programm gerundete Zahlen enthält, passen beide
  nicht genau aufeinander. Von 360 schräg angefahrenen vollen Kreisen fehlten 164, und aus einer
  Helix wurde ein Stich senkrecht nach unten. Endete ein Programm mit `%` statt mit `M2`, fehlten
  außerdem die letzten Schnitte.
- **B-94:** LinuxCNC bremst je nach Bahn nur mit der halben oder viertel Beschleunigung, die
  Stopp-Leiter rechnete mit der ganzen. Mit 50 mm/s² gingen bei jedem Stopp aus dem Eilgang
  Schritte und Referenz verloren. Jetzt wartet sie, solange die Maschine langsamer wird.
- **B-95:** Riss die Verbindung ab, während die Tabelle geladen wurde, war sie in der Oberfläche
  leer. Aus zwölf Werkzeugen wurde so das eine neue, samt der Längen aller anderen.
- **B-97:** Der Totmann misst, wann eine Erneuerung ankommt. Verzögert die Leitung alles gleich,
  kommt auch das Loslassen zu spät: bei 1,7 s fuhr X noch 1,9 s und 90 mm. Ein gehaltener Jog
  verlangt jetzt eine Anzeige, die höchstens 0,5 s alt ist.
- **B-98:** Service und Dateizugriffe teilten sich acht Threads. Hingen alle an der Platte, wartete
  auch das Ende des Service: Nach `systemctl stop` fuhr X noch 14 s.
- **B-99:** Für jeden weiteren Finger meldet der Browser keinen Klick, und sobald der erste die Seite
  verschiebt, auch keinen Zeiger mehr. Ein Daumen, der 16 Pixel verrutschte, machte „Stopp" für
  die andere Hand taub, und das Programm fuhr weiter.
- **B-100:** Der erste Druck auf „Pfeil ab" wählte ein anderes Koordinatensystem, die Liste verlor
  den Fokus, der zweite fuhr Y. Das Fahren mit Tasten muss jetzt jemand einschalten, und es endet,
  sobald er etwas anderes berührt oder rollt.
- **B-104:** LinuxCNC fragt nie nach dem Werkzeug, das es schon in der Spindel glaubt. Hatte der
  Bediener T2 eingesetzt und stoppte erst dann, rechnete es weiter mit T1. Begann das nächste
  Programm mit T1, fuhr T2 ohne Rückfrage mit dessen Länge.
- **B-105:** Nach `G40` hält LinuxCNC den Punkt aus dem Programm für die Lage der Maschine. Sie steht
  aber noch um den Fräserradius daneben. Auf dem Weg nach oben vor `M6` holte es das nach: Y fuhr mit
  einem 20-mm-Fräser 10 mm in die Kontur, im Eilgang und mit stehender Spindel. Dasselbe geschieht
  mit jedem `G0 Z…` nach `G40`, auch ohne LP-6. Die Startprüfung fragt jetzt nach beidem.
- **B-106:** 50 ms nach dem Bestätigen ist der Dialog weg, und die Seite nahm 2 s lang nur Knöpfe an,
  die anhalten. Von 17 Drücken auf die Stelle, wo eben noch „Programm stoppen" lag, hielt keiner an.
- **B-107:** LinuxCNC fährt eine Achse von ihrem Schalter zuerst weg, langsam, aber bis zum doppelten
  Verfahrweg. Klemmte der Schalter von Z, fuhr sie 240 mm nach unten. Die Rückfrage vor dem Start genügte
  nicht: Löste der von X erst aus, während Z noch fuhr, fuhr X danach 800 mm verkehrt herum. Ebenso, wenn er
  klemmte, sobald X ihn gefunden hatte.
- **B-108:** Mit den Nummern 0, 1 und 3 in `HOME_SEQUENCE` blieb die dritte Achse stehen, und LinuxCNC
  meldete nichts.
- **B-109:** Der Regler des Browsers springt dorthin, wo man ihn berührt. Ein Finger, der „Stopp" knapp
  verfehlte, stellte den Vorschub auf 190 %.
- **B-111:** Die Datei für die Verbindungen, die LinuxCNC mitbringt, öffnet den TCP-Port 5005 auf allen
  Netzwerkkarten. Ein fremder Prozess, der nur Adresse und Port kannte, schaltete im Versuch die Spindel ein
  und fuhr die Achsen auf X 120. Im Protokoll des Service stand davon nichts.
- **B-112:** F7 liegt neben F6. Chromium fragt dann, ob es die „Tastaturnavigation" einschalten soll. Von 20
  Drücken auf „Stopp" hielt keiner an, ein laufendes Programm fuhr weiter, und auch das erste Esc schloss nur
  die Frage. Nach Strg+P war es ebenso, nach Strg+F deckte die Suchleiste drei Viertel von „Stopp" zu.
- **B-113:** Nach dem Halten zeigte die Seite nichts an. Wer es für misslungen hielt, hielt noch einmal. Bei
  0,6 s Verzögerung je Richtung kam das zweite „Fortsetzen" erst beim nächsten `M0` an.
- **B-114:** `G91 G0 X10` lief, die Antwort ging mit der Verbindung verloren. Danach stand die Zeile da wie
  neu, und Enter fuhr noch einmal 10 mm.
- **B-115:** `a.ngc` speichern, verwerfen, `b.ngc` bearbeiten: Kam die Antwort erst dann, hieß der Entwurf
  plötzlich `a.ngc`, und „Speichern" überschrieb es damit.
- **B-116:** LinuxCNC misst den Schaltpunkt zweimal und vergleicht die Messungen nicht. Löste ein loser Schalter
  unterwegs zweimal aus, stand „Bereit" da, X auf 0,00 und wirklich auf 162,64 mm. Um so viel lagen auch die
  Verfahrgrenzen daneben.
- **B-117:** LinuxCNC hält eine Achse nach dem Ausgehen weiter für unterwegs und gibt dann keine einzige Referenz
  her. Der Service wollte sie vor dem Einschalten verwerfen und scheiterte jedes Mal daran.
- **B-118:** „Aktuelle Z-Position als Länge übernehmen" nimmt die Höhe im gewählten Koordinatensystem. Wer
  zwischendurch einen Nullpunkt setzt und dann ein weiteres Werkzeug übernimmt, bekommt eine Länge, die nicht zu
  den übrigen passt. Aufgefallen ist es beim Schreiben des Wikis, durchgespielt am LinuxCNC-Simulator. Seit LP-10 rechnet
  der Service in Maschinenkoordinaten, gegen eine gemerkte Bezugshöhe.
- **B-119:** Wer Z nach der Anleitung im Wiki setzt, hat die Länge eingeschaltet. Steht am Anfang des Programms ein
  `G49`, wie in vielen, senkt das die Spitze um die ganze Länge. Mit einem einzigen Werkzeug sagte die Startprüfung
  dazu nichts, denn der Nullpunkt könnte ja ohne Länge gesetzt sein. Jetzt fragt sie.
- **B-120:** LinuxCNC schreibt in seiner [Anleitung](https://www.linuxcnc.org/docs/html/gcode/g-code.html), `G87` und
  `G88` seien nicht umgesetzt und ihr Verhalten nicht festgelegt. Im Versuch hielt `G88` unten an, damit jemand Z von
  Hand hebt. Joggen geht dort nicht, und nach „Fortsetzen" fuhr die Achse im Eilgang in der Bohrung zur Seite.
- **B-121:** Das Programm beginnt dort, wo die Achsen stehen. Vor `M6` fährt Z von selbst nach oben. Beginnt es aber mit
  `G0 X… Y…`, geht es quer durchs Teil. Wo das Werkstück ist, weiß die Prüfung nicht. Sie vergleicht, wie hoch das
  Programm selbst zur Seite fährt, sobald es eine Höhe gewählt hat. Tut es das nie, kann sie nichts sagen. Nach einem
  abgebrochenen Lauf fragt sie deshalb immer, wenn es in dieser Höhe losfährt, außer Z steht ganz oben.
- **B-122:** LinuxCNC nennt die Zahl hinter dem `F` so, wie sie dasteht. Bei `G20 F10` stand „10 mm/min" da statt 254.
- **B-123:** `M61 Q3` sagt nur, welches Werkzeug steckt. Welche Länge gilt, ändert erst `G43 H3`. Dieselbe Lücke stand in
  der ersten Fassung des Wikis, dort fiel sie einem unabhängigen Prüfer auf.
- **B-124:** LinuxCNC nimmt eine Verschiebung nie von selbst zurück, auch nicht bei `M2`. Ein Programm, das in Lagen
  fräst und jede mit `G52 Z…` tiefer legt, begann nach einem Stopp in der dritten um zwei Lagen zu tief: `G0 Z5` endete
  bei −3, dann ging es im Eilgang quer durchs Teil. Zuerst merkte sich der Service nur die Verschiebung vom letzten
  Start. Damit galt sie schon als bekannt, wenn ein Programm sie selbst zurücknahm und niemand gefragt worden war. Jetzt
  merkt er sich, was der Bediener selbst gesetzt oder bestätigt hat.
- **B-125:** Dienst und Kiosk laufen unter demselben Konto. Stürzt die grafische Sitzung ab, war das dessen letzte
  Anmeldung. Danach räumt `logind` auf (`RemoveIPC`), und LinuxCNC endet mitten in der Bewegung.
- **B-126:** Chromium schreibt den Namen des Rechners an sein Profil und hält es danach für das eines fremden Rechners.
- **B-127:** Nachgestellt auf einem Dateisystem, dem an 200 Stellen der Strom ausfiel. Mit `git pull` wie bisher war danach
  fast jedes Mal auch der Bestand von git selbst unbrauchbar. Nimmt das Update einen halben Stand zurück, muss auch
  das auf die Platte, bevor es den Vermerk darüber löscht: Sieben Sekunden später waren sonst wieder 57 Dateien leer.
- **B-128:** LinuxCNC liest weit voraus und behält auch `G10`-Zeilen, die das Programm nie erreicht hat. Sogar ein
  Start, den es wegen eines Fehlers weiter hinten ablehnt, verstellt vorher schon Nullpunkte.
- **B-129:** Der Dialog riet damals sogar zu `G92.1`. Danach lag der frisch gesetzte Nullpunkt um die Verschiebung daneben.
- **B-130:** 15 mm über einem Teil, das 40 mm flacher ist, sind 25 mm tief in dem, in dem der Fräser noch steckt.
- **B-131:** Ein Satz wie `X20` bohrt weiter, ohne Z noch einmal zu nennen. Die Vorschau rechnete die Bahn richtig, sah
  dem Satz aber nicht an, dass es dort auf Länge und Nullpunkt ankommt. Dieselbe Lücke gab es nach `G10 L20 P1 Z0` und
  `G92 Z0` in einem Programm, das danach nach `G55` wechselt. Gefunden haben sie Tausende zufällig erzeugter Programme.
- **B-132:** Mit `G10 L1 P5 Z14` statt der 50 mm aus der Tabelle fuhr das nächste Programm 36 mm zu tief. Beim Start
  des ersten fragte der Dialog zwar, aber nur, weil er dessen eigene Bahn nicht prüfen kann.
- **B-133, B-134:** Gefunden beim Durchmessen von allem, was LinuxCNC von einem Programm zum nächsten behält. Was sonst
  noch bleibt, stellt der Maschinenprozess vor jedem Start zurück.
- **B-135:** Manche CAM-Programme holen am Ende wieder das erste Werkzeug, ohne `G43`. Wer danach das nächste Teil nullt,
  tut es mit der Länge des letzten. Im Versuch ging es 20 mm zu tief.
- **B-138:** Fünf Wege daran vorbei: ein Nullpunkt, den jemand mit `G92` oder trotz `G52` gesetzt hat und bei dem das
  nächste Programm die Verschiebung zurücknimmt, `G91` in einem gedrehten System, `G92` oder `G10 L20 P0` vor der Wahl
  des Systems, `M72`, ein berechnetes `P`. Dreimal hatte die Startprüfung dafür neue Regeln bekommen, und jedes Mal fand
  die nächste Gegenprüfung weitere Wege. Jetzt liest sie das Programm zweimal und vergleicht, wohin es fährt (ADR-0026).
- **B-146, B-148, B-149:** Am Simulator bohrte das nächste Programm bei X 215 oder 110 statt 170. Die erste Lösung schloss
  aus geänderten Zahlen, was der Bediener getan hatte, und das geht nicht: Zweimal derselbe Betrag oder ein Nullen an
  derselben Stelle ändern keine. Der Prüfer hatte dagegen ein eigenes Modell geschrieben. Auf 40 000 Folgen fand es dort
  13 stille Fälle. Die neue Lösung besteht ein erweitertes auf 450 000 Folgen aus Knöpfen, MDI-Zeilen, Programmen,
  gescheiterten Starts und Neustarts, auch in gedrehten Systemen, ohne stillen Fall und ohne unnötige Frage. Ein
  kleinerer Lauf davon gehört jetzt zu den Tests (`test_operator_model.py`).
- **B-150:** Nachgestellt unter echtem systemd und mit echten Stromausfällen. Die Anleitung nennt jetzt den Zweig, prüft vor
  dem Tauschen, ob der neue Bestand zu dieser Fassung passt, und `update.sh` räumt leere Dateien von git selbst weg.
- **B-151, B-152:** Am Simulator ging es bis 72 ms nach der ersten Zeile schief, danach lehnt schon der Service ab. Wie es
  ausging, sagt jetzt der Maschinenprozess: ob er mit einem Kommando gar nicht erst begonnen hat (`begun`) und welche
  MDI-Zeile zuletzt bis zu ihrem Ende lief (`finished_command`). Bis dahin ist unklar, was sie setzen sollte.
- **B-153, B-154:** Das Modell kennt jetzt auch gestoppte, abgelehnte und gescheiterte Kommandos, ein zweites Gerät und das
  Messen mit `G92`. Es liest jeden Satz des Dialogs, folgt seinem Rat und prüft, ob die Frage danach weg ist. Beide
  Fälle von B-154 hatte niemand sonst bemerkt.
- **B-155, B-156:** Der Prüfer spielte die Anleitung unter echtem systemd Zeile für Zeile durch und nahm dabei den Strom
  weg. Die erste Lösung nahm an, GitHub lösche einen übernommenen Zweig. In diesem Repository gibt es sie alle noch.
- **B-157:** Am echten Interpreter gemessen: Bei jedem Wechsel des Systems nennt LinuxCNC auch die Verschiebung noch
  einmal, unverändert. Test und Modell wussten das nicht und rechneten so, wie es gemeint war. Jetzt melden die Testhilfen
  dasselbe wie LinuxCNC, und 60 zufällige Programme laufen durch den echten Interpreter gegen das Modell.
- **B-158:** Woran der Bediener nach `G92.1` denkt, ist nicht zu wissen. Als Messen gilt es nur noch, wenn er zwischen
  `G92` und `G92.1` nichts anderes tut. Sonst nennt der Satz beide Entfernungen, zur Stelle von `G92` und zu der davor.
  Zur Gegenprobe lief auch das eigenständige Modell des Prüfers gegen die neue Regel.
- **B-159, B-160:** Achtmal fand der Prüfer Lücken, jedes Mal andere. Das lag nicht an der einzelnen Regel, sondern
  daran, dass alle erraten wollten, was der Bediener beim Tippen meint. Jetzt merkt sich der Service je Nullpunkt nur
  noch die Verschiebung, mit der er ihn zuletzt gesehen hat, und die, die er seither getippt hat. Ohne Frage startet
  ein Programm nur, wenn es mit beiden denselben Weg fährt. Das kostet eine Frage nach jedem `G52` und `G92`. Das Modell
  ist dafür neu geschrieben. Es liest aus jedem Satz heraus, wo die Null in jedem Koordinatensystem liegt, und
  vergleicht das mit LinuxCNC. Dabei fielen noch vier Lücken auf, darunter `G52 X60` und danach `G10 L2 P1 X150`.
- **B-161, B-162:** Beide standen so in der Regel selbst. Das Modell benutzte dieselbe und konnte sie deshalb nicht
  finden. Jetzt denken darin zwölf Bediener verschieden. Der eine meint eine Verschiebung nur für das System, das gerade
  gilt, der andere für das, in dem er arbeitet, der dritte für alle. Der eine weiß, dass `G92.1` auch sein `G52`
  mitnimmt, der andere nicht. Fragt der Dialog nichts, muss die Null für alle zwölf dort liegen, wo das Programm hinfährt.
  Das neue Modell fand selbst noch vier Fälle, die niemand bemerkt hatte: Eine Messung löschte den Zweifel nach einer
  abgebrochenen Zeile. Der Dialog riet zu einer Verschiebung aus zwei Zeilen, die nie zusammen galten. Und Achsen, die das
  bestätigte Programm nicht fuhr, galten als gesehen, auch in einem gedrehten System.
- **B-163, B-164:** Wo der Service nicht weiß, was der Bediener gesehen hat, gilt jetzt nichts als bekannt. Das kostet
  ohne Vorschau eine Frage bei jedem Start und nach manchem Update eine je Koordinatensystem.
- **B-165 bis B-167:** Auch die Regel nach der neunten Prüfung machte noch drei Ausnahmen, damit der Dialog seltener
  fragt, und in jeder steckte ein stiller Fall. Jetzt gibt es keine mehr. Das kostet Fragen: eine nach dem Messen mit
  `G92`, zwei bei einem Programm, das die Verschiebung im Kopf zurücknimmt, und eine bei jedem Start, solange ein
  Programm in einem offenen Koordinatensystem nur fährt. Wer mit den Knöpfen nullt, merkt davon nichts. Im Modell denken
  jetzt 24 Bediener verschieden, auch solche, für die `G52` und `G92` zusammen zählen oder `G52` mit dem Ausschalten
  endet. Diese Vorstellungen schrieb der Prüfer auf, nicht wer die Regel gebaut hat.
- **B-169:** Fiel beim Umbau auf, nicht dem Prüfer: Wenn „gesehen“ nur zählt, was gefräst wurde, darf ein gestopptes
  Programm nicht zählen. Der Maschinenprozess nennt jetzt neben der letzten MDI-Zeile auch das letzte Programm, das bis zu
  seinem Ende lief (`finished_command`). Dabei zeigte eine Messung am echten LinuxCNC noch etwas: `M98 P100` in MDI ruft
  ein Unterprogramm des geladenen Programms auf. Auch das zählt jetzt als mögliche Verschiebung.
- **B-170 bis B-174:** Die elfte Gegenprüfung fand die nächsten vier stillen Wege, und keiner lag an einem Fehler im Code:
  Er tat, was die Regel sagte. Zugleich zählte der Prüfer mit, wie oft der Dialog fragt: an einem Tag mit `G52` für zwei
  Teile vor 10 von 11 Starts, mit den Knöpfen vor keinem von 13. Eine Regel, die errät oder nachfragt, was jemand mit
  einer Verschiebung meint, wird also nie fertig, und ihre Fragen liest bald niemand mehr. Deshalb startet jetzt kein
  Programm mehr mit einer von vorher (ADR-0037). Das nimmt eine Möglichkeit weg, die LinuxCNC bietet. Dafür kann sich
  jeder merken, von wo ein Programm fährt, und der Code dazu ist um ein Drittel kürzer. Der Stand davor bleibt in der
  Versionsgeschichte (`d5f764f`), falls der Betreiber anders entscheidet.
- **B-177:** Das Modell ist für die neue Regel neu geschrieben. 33 Bediener denken darin verschieden: Jeder verbindet mit
  einer Verschiebung eines von drei Koordinatensystemen und hat dazu eine von elf Vorstellungen, wie es anderswo ist. Bei
  jedem Start ohne Frage muss die Null für alle dort liegen, wo das Programm fährt. Außerdem führt das Modell selbst Buch,
  weshalb gefragt werden darf, liest jeden Satz nach und folgt jedem Rat. Bis es über 120 000 gespielte Tage nichts mehr
  meldete, fand es diesen einen Fehler und zwei Sätze, die nicht stimmten oder deren Rat nicht half.
- **B-178 bis B-182:** Die zwölfte Gegenprüfung fand keinen Weg mehr, auf dem ein Programm mit einer Verschiebung von
  vorher losfährt: nicht auf 20 gezielten Wegen, nicht nach 15 Neustarts und nicht an 177 gewürfelten Tagen am echten
  LinuxCNC. Übrig waren die Ränder der Regel. Nullen kann auch ein Programm, und ein Rat gilt nur, solange das System
  gilt, für das er gedacht ist. Das Modell hatte beides nicht gesehen: Darin nullte kein Programm, und wer einem Rat
  folgte, wählte von selbst das richtige System. Jetzt tun die Bediener darin wörtlich und der Reihe nach, was dasteht,
  und es sind 39. Beim Umbau fand es noch zwei Lücken: Ein Programm, das dort nullt, wo schon ein Nullpunkt liegt,
  hinterließ keine Frage. Und zwei unklare Nullpunkte hoben sich auf, wenn ein Programm nur von ihrem Abstand abhing.

---

## 11. Anhang

### 11.1 Prototypen

Alle liefen am echten LinuxCNC 2.9.4 unter Ubuntu 26.04, je Lauf eine eigene
Instanz. Die wirkliche Achslage kommt dabei direkt aus dem HAL, nicht aus dem
geprüften Programm.

| Nr. | Frage | Skript | Ausgabe |
|---|---|---|---|
| P01 | Startet und endet LinuxCNC sauber, auch nach hartem Absturz? | `p_start.py` | `P01_*.txt` |
| P02 | Steht die Maschine, wenn ein Teil ausfällt oder ein Stopp nicht wirkt? | `p_wachhund.py`, `p_leiter.py` | `P02_*.txt` |
| P03 | Wirkt der Totmann, wenn der Service blockiert? | `p_totmann.py` | `P03_totmann.txt` |
| P04 | Sagt das Zustandsmodell die Wahrheit? | `p_zustand.py` | `P04_*.txt` |
| P05 | Wartet der Werkzeugwechsel wirklich? | `p_wechsel.py` | `P05_werkzeugwechsel.txt` |
| P06 | Welches Kommando taugt als Lebenszeichen? | `p_ruf.py` | `P06_lebenszeichen.txt` |
| P07 | Misst das neue Antasten richtig, und lässt es sich abbrechen? | `p_antasten.py`, `taster.py` | `P07_*.txt` |
| P08 | Bleibt Z im Probelauf wirklich stehen? | `p_probelauf.py` | `P08_*.txt` |
| P09 | Überlebt ein Nullpunkt den Absturz? | `p_nullpunkt.py` | `P09_nullpunkt.txt` |
| P10 | Referenz nach dem Ausschalten, Einrichtbetrieb, Endschalter | `p_referenz.py` | `P10_referenz.txt` |
| P11 | Lässt sich die Vorschau begrenzen? | `p_vorschau.py` | `P11_vorschau.txt` |
| P12 | Welche G-Code-Kommentare schreiben Dateien? | `p_dateien.py` | `P12_dateien.txt` |
| P13 | Lädt das neue Mesa-Generat, und wirken seine Schutzfunktionen? | `p_mesa.py`, `karten.py`, `karte.py` | `P13_*.txt` |
| P14 | Läuft die Oberfläche als Wayland-Kiosk, und weist sie Fremdes ab? | `kiosk.py` | `P14_kiosk.txt`, [Bild](bilder/kiosk-wayland.jpg) |
| P15 | Stimmen Fortschritt und Restzeit auch in Schleifen? | `p_restzeit.py` | `P15_restzeit.txt` |

`maschine.py` ist der Maschinenprozess, `gegenstelle.py` spielt den Service und
enthält die HAL-Verdrahtung. Zum Wiederholen: Umgebung wie im Prüfbericht
(Abschnitt 8.2), die Skripte nach `~/proto`, dann zum Beispiel

```bash
cd ~/xoriancnc && PYTHONPATH=~/proto:~/pruefung .venv/bin/python ~/proto/p_wachhund.py task_tot
```

`alle.sh` listet jeden Aufruf mit seinen Argumenten.

### 11.2 Verworfene Alternativen

| Idee | Warum nicht |
|---|---|
| Die 65 Stellen einzeln reparieren | Totmann, Stopp und Status blieben voneinander abhängig. Mindestens B-03, B-09 und B-11 lassen sich so nicht lösen |
| LinuxCNC-Aufrufe nur in einen Thread verlegen | Hilft nicht, die LinuxCNC-Bibliothek hält den ganzen Prozess an. Genau das ist der heutige Zustand |
| Totmann ganz in den Echtzeitteil | Möglich, aber aufwendig. Die Freigabekette deckt dieselben Ausfälle ab und braucht nur fertige Bausteine |
| Maschinenprozess in C++ oder Rust | Bei 20 ms Takt unnötig, gemessen reicht Python. Er bleibt klein genug, um ihn später zu ersetzen |
| Status und Pins über `halcmd` lesen | rund 3 ms je Pin, im Mesa-Profil 36 ms je Statusabfrage. Als HAL-Teilnehmer liest der Maschinenprozess 32 Pins in 0,02 ms |
| Probelauf mit Anhebung | siehe Abschnitt 5 J |
| Kiosk mit Chromium als Snap | eigene Update-Regeln, abgeschotteter Datenordner, öffnet jede Webseite |
| Fertige Oberfläche wie AXIS statt XorianCNC | Für die Inbetriebnahme der Elektrik ausdrücklich empfohlen (Abschnitt 5 N), als Ersatz nicht gefragt |

### 11.3 Abweichungen vom Prüfbericht

| Prüfbericht | Konzept | Grund |
|---|---|---|
| Probelauf über externen Z-Versatz | Z im Echtzeitteil festhalten | Eine feste Anhebung schützt nur, wenn sie größer ist als die Programmtiefe |
| Referenzverlust nur für Z | für alle Achsen ohne Rückmeldung | Die Karte zählt Schritte, stromlose Achsen lassen sich verschieben |
| `LOGOPEN` und `LOGAPPEND` sperren | auch `PROBEOPEN` | schreibt ebenfalls Dateien (P12) |
| systemd-Einschränkungen allgemein | `NoNewPrivileges` nur für den Service | der Echtzeitteil braucht Systemrechte |
| Karte offen gelassen | 7i76E empfohlen | die 7i95 hat keinen Analogausgang und zu wenige Ausgänge |
| Pakete AP-0 bis AP-16 | LP-0 bis LP-15 | Maschinenprozess kommt vor dem Zustandsmodell, das darin lebt |
