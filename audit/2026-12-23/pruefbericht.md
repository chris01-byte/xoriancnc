# Prüfbericht XorianCNC

| | |
|---|---|
| Prüfgegenstand | `github.com/chris01-byte/xoriancnc`, `main`, Commit `0ffe55654ca9b3b5d03d47290ae1543fb925db6c` (bei Prüfende unverändert) |
| Grundlage | Prüfkonzept XorianCNC vom 23.12.2026 |
| Prüftag | 23.12.2026 |
| Prüfer | externer KI-Agent, nicht an der Entwicklung beteiligt |
| Umgebung | Ubuntu 26.04 mit LinuxCNC 2.9.4 (Simulator), Chromium. Eine Mesa-Karte gab es nur als selbst geschriebene Software-Attrappe. **Nichts wurde an Hardware geprüft.** |
| Produktivcode | unverändert; hinzugekommen ist nur der Ordner `audit/2026-12-23/` |

## Inhalt

1. [Ergebnis auf einer Seite](#1-ergebnis-auf-einer-seite)
2. [Freigabeempfehlung](#2-freigabeempfehlung)
3. [Befunde](#3-befunde)
4. [Bekannte Befunde VB-01 bis VB-25](#4-bekannte-befunde-vb-01-bis-vb-25)
5. [Abdeckung der Prüfbereiche](#5-abdeckung-der-prüfbereiche)
6. [Behebungsplan](#6-behebungsplan)
7. [Verbesserungen](#7-verbesserungen)
8. [Anhang](#8-anhang)

---

## 1. Ergebnis auf einer Seite

**Die Software darf in diesem Stand keine Motoren bewegen.** Am Simulator
startet sie ohne Eingriff gar nicht. Umgeht man die beiden Startfehler, laufen
viele Einzelteile ordentlich. An den entscheidenden Stellen halten aber gerade
die Schutzfunktionen nicht, was Dokumentation und Oberfläche versprechen.

65 Befunde: **22 × S1** (Gefahr), **25 × S2** (schwer), 16 × S3, 2 × S4. Alle
25 bekannten Befunde sind bestätigt, 40 Befunde sind neu.

### Antworten auf die vier Fragen

1. **Läuft die Software am echten Simulator wie beschrieben?** Nein. Jeder
   Start scheitert nach 15 Sekunden (B-23, B-24). Mit Umgehung funktionieren
   Einschalten, Referenzfahrt, Joggen, MDI und genau ein Programmlauf. Danach
   lehnt der Service jede weitere Bewegung ab, bis man ihn neu startet (B-25).
   Werkzeugwechsel, Probelauf und Antasten funktionieren nicht.
2. **Was könnte an der Maschine gefährlich werden?** 22 Befunde der Stufe S1.
   Die wichtigsten stehen unten. Gemeinsam ist ihnen: Die Software glaubt
   ihrer eigenen Annahme statt dem, was LinuxCNC wirklich tut.
3. **Weitere Schwachstellen?** *IT-Sicherheit:* Jede Webseite, die auf dem
   Maschinenrechner offen ist, kann die Achsen fahren (B-19). *Betrieb:* Der
   Dienst schreibt keinerlei Protokoll (B-50), und die beschriebene
   Installation passt zu keiner Ubuntu-Version (B-49). *Wartbarkeit:* Von 42
   absichtlich eingebauten Fehlern bemerkte die Testsuite 21 (B-60).
   *Bedienung:* Der Stopp-Knopf liegt selbst auf einem Full-HD-Bildschirm
   außerhalb des sichtbaren Bereichs (B-17).
4. **Was zuerst beheben?** Erst Start und CI am echten LinuxCNC, dann das
   Statusmodell und der Stopp-Weg, dann Referenzfahrt und Mesa-Generator,
   zuletzt Antasten und Probelauf. Beide Funktionen bis dahin sperren. Der
   Plan steht in Abschnitt 6.

### Die fünf wichtigsten Befunde in einfacher Sprache

1. **Stopp und Anzeige können ins Leere gehen (B-09, B-10, B-11).** Stürzt ein
   LinuxCNC-Prozess ab, fährt die Maschine weiter. Die Oberfläche zeigt
   „Verbunden“ und eine alte Position, „Stopp“ und „Ausschalten“ werden als
   angenommen gemeldet und bewirken nichts. Ist der Service beschäftigt, lief
   eine Achse nach dem Loslassen der Taste noch 13 Sekunden und 328 mm weiter.
2. **Die Referenzfahrt kann in den Anschlag fahren (B-07, B-08).** Wer während
   der Referenzfahrt noch einmal auf „Achse X referenzieren“ drückt, lässt eine
   andere Achse über ihre Grenze hinaus weiterlaufen. Fehlt das Signal des
   Referenzschalters, überfährt die Achse auch den Endschalter.
3. **Probelauf und Antasten tun das Gegenteil des Versprochenen (B-01, B-02,
   B-03).** Der Probelauf fährt auf volle Tiefe. Der Taster fuhr 40 mm in die
   falsche Richtung, und solange er fährt, wirkt kein Stopp der Software.
4. **Die Werkzeuglänge wird falsch herum gemessen (B-04).** Ein 15 mm längeres
   Werkzeug bekommt einen 15 mm kleineren Wert. Es fährt dann 30 mm zu tief.
5. **Werkzeugwechsel ohne Sicherheit (B-15, B-16).** Der Service erkennt einen
   Werkzeugwechsel nie. Käme der Dialog, setzte Enter das Programm fort, selbst
   wenn der Knopf „Programm stoppen“ ausgewählt ist.

### Was nachweislich gut ist

- Loslassen einer Jog-Taste stoppt im Normalfall nach rund 100 ms (1,4 bis
  1,6 mm bei 25 mm/s), Verbindungsabbruch ebenso, ausbleibende Erneuerung nach
  0,94 s.
- Die Vorschaubahn stimmt für Bögen, Zoll, Unterprogramme, `G41` und
  Nullpunktdrehung auf 0,05 mm genau mit der gefahrenen Bahn überein.
- Die Spindelsperre des Probelaufs hielt an der Attrappe in 400 Abtastungen.
- Der Umrichter wird nur gelesen, nie beschrieben. Ausfall und Rückkehr der
  Verbindung werden richtig erkannt.
- Datei- und Profilnamen sind gegen Pfadtricks gesichert, Dateien werden
  unteilbar geschrieben, im Repository liegen keine Zugangsdaten.
- Normales Beenden räumt vollständig auf, der Rückfall auf das alte Profil
  funktioniert.

---

## 2. Freigabeempfehlung

| Freigabestufe | Empfehlung | Grund |
|---|---|---|
| F1 Bedienung am Simulator | **nein** | Alle vier Integrationstests scheitern im Original. Offene S1/S2 in P1, P2 und P5, darunter B-07, B-09 bis B-14, B-23 bis B-25. |
| F2 Elektrik ohne Motorleistung | **nein** | Das erzeugte Mesa-HAL ist nicht ladbar, das Pinmodell erreicht die Klemmen beider Karten nicht (B-26). Ein gerissener Draht am Not-Aus-Eingang bleibt je nach Profil unbemerkt (B-46). |
| F3 Achsen fahren ohne Werkzeug | **nein** | 22 offene S1. Vor allem B-07, B-08, B-09, B-11, B-20, B-21. |
| F4 Zerspanen | **nein** | 22 offene S1, 25 offene S2. |

Für **F1** genügen die Arbeitspakete AP-1 bis AP-6 aus Abschnitt 6. Bis zur
Behebung empfehle ich drei Sofortmaßnahmen:

1. Probelauf, alle Antastzyklen und die Längenmessung im Service ablehnen.
2. Einen Hinweis ins `README.md`: „Nicht mit angeschlossenen Motoren
   betreiben.“
3. Auf dem Entwicklungsrechner keinen Browser mit fremden Seiten neben dem
   laufenden Service öffnen.

Diese Empfehlung ersetzt keine Sicherheitsabnahme. Ob die Maschine sicher ist,
entscheidet eine qualifizierte Person an der Hardware.

---

## 3. Befunde

**Aussage:** *nachgewiesen* = ausgeführt, Ausgabe liegt bei. *Begründet* = der
Code oder die LinuxCNC-Quelle lässt keinen anderen Schluss zu. *Verdacht* =
offen. Ein Zusatz nennt die Art des Nachweises: **L** am echten LinuxCNC 2.9.4,
**A** am echten LinuxCNC mit Attrappe der Mesa-Karte, **B** im echten Browser
gegen den echten Simulator, **D** mit Stellvertretern oder außerhalb von
LinuxCNC.

Alle L-, A- und B-Nachweise ab B-25 und alle S1-Nachweise liefen mit der
Testkorrektur aus Anhang A des Prüfkonzepts, weil der Service sonst nicht
startet. Skripte liegen in `skripte/`, Ausgaben in `ausgaben/`, Bilder in
`bilder/`. Wie man sie startet, steht in Abschnitt 8.2.

**Begriffe,** die weder im Prüfkonzept (Abschnitt 3) noch in `docs/glossar.md`
stehen:

- *Service:* das Programm zwischen Bildschirm und LinuxCNC, der eigentliche
  Kern von XorianCNC.
- *Interpreter:* der Teil von LinuxCNC, der das Programm Zeile für Zeile
  einliest. Er ist der Bewegung meist weit voraus.
- *`milltask`:* der Hauptprozess von LinuxCNC. Er nimmt Kommandos an.
- *Stellvertreter:* Testcode des Projekts, der LinuxCNC nachahmt
  (`service/tests/fakes.py`).
- *Attrappe:* mein Programm, das LinuxCNC eine Mesa-Karte vorspielt
  (`skripte/hm2stub.py`).

### 3.1 Übersicht

| Nr. | Stufe | Befund | Bezug | Aussage |
|---|---|---|---|---|
| B-01 | S1 | Probelauf fährt auf volle Tiefe, Abheben nach dem Antasten fällt aus | VB-03, VB-05 | nachgewiesen (L) |
| B-02 | S1 | Antasten sucht in die falsche Richtung | VB-04 | nachgewiesen (A) |
| B-03 | S1 | Während der Suchfahrt wirkt kein Stopp der Software | neu | nachgewiesen (L, A) |
| B-04 | S1 | Werkzeuglänge hat das falsche Vorzeichen | neu | nachgewiesen (L) |
| B-05 | S1 | Längenmessung fährt nicht zum Messtaster | neu | nachgewiesen (A) |
| B-06 | S1 | Z-Antasten legt den Nullpunkt um den Kugelradius zu tief | neu | nachgewiesen (D) |
| B-07 | S1 | Zweites Referenzkommando lässt eine Achse weglaufen | neu, VB-11 | nachgewiesen (L) |
| B-08 | S1 | Referenzfahrt überfährt den Endschalter | neu | nachgewiesen (A) |
| B-09 | S1 | Ausfall von LinuxCNC bleibt unbemerkt, Stopp wirkt nicht | neu | nachgewiesen (L) |
| B-10 | S1 | Anzeige friert unbemerkt ein | VB-08 | nachgewiesen (L, B) |
| B-11 | S1 | Totmann versagt, wenn der Service ausgelastet ist | neu | nachgewiesen (L) |
| B-12 | S1 | Scheitert ein Jog-Kommando, stoppt nichts mehr | VB-09 | nachgewiesen (D) |
| B-13 | S1 | Ausschalten bleibt aus oder kommt zu spät | VB-10 | nachgewiesen (D) |
| B-14 | S1 | Fahrendes Programm erscheint als pausiert oder als bereit | VB-07 | nachgewiesen (L, B) |
| B-15 | S1 | Werkzeugwechsel wird nie erkannt | VB-06 | nachgewiesen (L) |
| B-16 | S1 | Enter setzt das Programm fort, auch auf „Programm stoppen“ | neu | nachgewiesen (B) |
| B-17 | S1 | Stopp-Knopf nur in einer Ansicht und dort nicht sichtbar | neu | nachgewiesen (B) |
| B-18 | S1 | Kennzeichnung „PROBELAUF“ verschwindet sofort | VB-25 | nachgewiesen (L) |
| B-19 | S1 | Jede offene Webseite kann die Maschine fahren | VB-15 | nachgewiesen (L) |
| B-20 | S1 | Nach Not-Aus gilt die abgesunkene Z-Achse als referenziert | neu | begründet, Verhalten nachgewiesen (L) |
| B-21 | S1 | Mesa-Generat ohne Schutz- und Zeitwerte | VB-13 | begründet, teils nachgewiesen (A) |
| B-22 | S1 | Spindel kann nach einem Probelauf durch „Achse nullen“ anlaufen | neu | nachgewiesen (A), derzeit verdeckt |
| B-23 | S2 | Maschine lässt sich nicht einschalten (`EMCIO` fehlt) | VB-01 | nachgewiesen (L) |
| B-24 | S2 | Start bricht nach 15 Sekunden ab | VB-02 | nachgewiesen (L) |
| B-25 | S2 | Nach jedem Programmlauf ist die Bedienung gesperrt | neu | nachgewiesen (L, B) |
| B-26 | S2 | Mesa-HAL nicht ladbar, Pinmodell passt nicht zu den Karten | VB-12 | nachgewiesen (L), teils begründet |
| B-27 | S2 | Kommandos werden angenommen und wirken nicht | VB-11 | nachgewiesen (L) |
| B-28 | S2 | Not-Aus im Programm wird als „Programm abgeschlossen“ gemeldet | neu | nachgewiesen (L) |
| B-29 | S2 | Zuletzt gesetzter Nullpunkt fehlt in Vorschau und nach Absturz | neu | nachgewiesen (L) |
| B-30 | S2 | Profilwechsel leert Nullpunkte und Werkzeugtabelle | neu | nachgewiesen (L) |
| B-31 | S2 | Geänderte Profildatei wirkt nach dem ersten Start nicht | VB-20 | nachgewiesen (L) |
| B-32 | S2 | Antasten liefert praktisch nie ein Ergebnis | neu | nachgewiesen (L, A, D) |
| B-33 | S2 | Meldungen gehen verloren oder bleiben für alle hängen | neu | nachgewiesen (L, D) |
| B-34 | S2 | Ein unsinniger Umrichterwert legt die Oberfläche lahm | neu | nachgewiesen (D) |
| B-35 | S2 | LAN-Freigabe: PIN und Rollen schützen kaum | VB-18 | nachgewiesen (L) |
| B-36 | S2 | Laufendes Programm lässt sich löschen | VB-16 | nachgewiesen (L) |
| B-37 | S2 | Profile und G-Code können Befehle und Dateien einschleusen | VB-19 | nachgewiesen (L) |
| B-38 | S2 | Vorschau eines Endlosprogramms füllt den Speicher | neu | nachgewiesen (L) |
| B-39 | S2 | Expertenmodus verwirft Eingaben | neu | nachgewiesen (B) |
| B-40 | S2 | Programmeditor überschreibt ohne Rückfrage | neu | nachgewiesen (B) |
| B-41 | S2 | Werkzeuglänge kann als 0 übernommen werden | neu | nachgewiesen (B) |
| B-42 | S2 | Werkzeugwechsel-Dialog verschwindet nach fünf Meldungen | neu | nachgewiesen (B) |
| B-43 | S2 | Tastatur und Referenzfahrt ohne Rückfrage lösen Bewegung aus | neu | nachgewiesen (B) |
| B-44 | S2 | Großes Programm legt die Oberfläche lahm | neu | nachgewiesen (B) |
| B-45 | S2 | Inbetriebnahme-Checkliste ist nicht durchführbar | neu | nachgewiesen (A, D) |
| B-46 | S2 | Drahtbruch an Not-Aus- und Endschaltern bleibt unbemerkt | neu | nachgewiesen (A) |
| B-47 | S2 | Update kann eine laufende Bewegung abbrechen | neu | begründet |
| B-48 | S3 | `update.sh` scheitert immer an Git | VB-17 | nachgewiesen (D) |
| B-49 | S3 | Installation nach Anleitung gelingt nicht | VB-21 | nachgewiesen (D), teils Verdacht |
| B-50 | S3 | Der Dienst schreibt kein Protokoll | neu | nachgewiesen (Code) |
| B-51 | S3 | Not-Aus und veraltete Werte fallen nicht auf | neu | nachgewiesen (B) |
| B-52 | S3 | Profilprüfung lässt Unsinn durch | neu | nachgewiesen (D, L) |
| B-53 | S3 | Assistent führt nicht zu einem lauffähigen Mesa-Profil | neu | begründet |
| B-54 | S3 | Kartenerkennung meldet immer „nicht erreichbar“ | VB-14 | nachgewiesen (D) |
| B-55 | S3 | Aktivierung blockiert lange und meldet Falsches | neu | nachgewiesen (L) |
| B-56 | S3 | Alte Antastergebnisse bleiben unbegrenzt gültig | neu | nachgewiesen (D) |
| B-57 | S3 | Sehr kleine Zahlen machen G-Code ungültig | neu | nachgewiesen (L) |
| B-58 | S3 | Mitgelieferte Schemata sind unvollständig | neu | nachgewiesen (D) |
| B-59 | S3 | Keine automatische Prüfung (CI) | VB-22 | nachgewiesen (D) |
| B-60 | S3 | Tests übersehen die Hälfte der Fehler und schützen falsche | VB-23 | nachgewiesen (D) |
| B-61 | S3 | Schnellstart und Projektbericht stimmen nicht | neu | nachgewiesen (L) |
| B-62 | S3 | Fortschritt und Restzeit sind bei Schleifen falsch | neu | nachgewiesen (L) |
| B-63 | S3 | Neue Werkzeugtabelle kommt gelegentlich nicht an | neu | nachgewiesen (L) |
| B-64 | S4 | 23 Meldungen zu Entwicklungsabhängigkeiten | VB-24 | nachgewiesen (D) |
| B-65 | S4 | Texte, toter Code, Lizenzhinweise | neu | nachgewiesen (Code) |

### 3.2 Stufe S1: Gefahr

Pfade ohne Zusatz liegen unter `service/src/`.

### B-01 Probelauf fährt auf volle Tiefe, Abheben nach dem Antasten fällt aus
- Stufe: S1 | Aussage: nachgewiesen (L) | Bereich: P3 | Bezug: VB-03, VB-05
- Ort: `core/simulator.py`, `program_start` (Zeile 770) und `probe_retract` (Zeile 652)
- Soll: ADR-0020 und Oberfläche: „Probelauf (Z angehoben, Spindel aus)“. ADR-0019: Nach jedem Kontakt und bei Abbruch wird abgehoben.
- Ist: LinuxCNC lehnt die Zeile `G91 G0 Z10 G90 M5` ab („Two g codes used from same modal group“). Tiefster Punkt war Z = −20,00 statt −10,00. Beim Abheben blieb X bei 20,00 statt 18,00. Dahinter steckt ein zweiter Fehler: Auch eine gültige Zeile würde nur einmal hochfahren, das Programm fährt danach seine eigenen Höhen an.
- Nachstellen: `nachstellen.py probelauf` und `abheben`; `ausgaben/n_probelauf.txt`, `n_abheben.txt`
- Auswirkung an der Maschine: Ein stehendes Werkzeug fährt im Eilgang oder Vorschub ins Werkstück, obwohl die Vorschau eine angehobene Bahn zeigt. Nach dem Antasten bleibt der Taster gedrückt stehen.
- Empfehlung: Probelauf sofort sperren. Neu bauen über den externen Z-Versatz von LinuxCNC (Bewertung der Varianten in Abschnitt 5, P3). Abheben in getrennten Zeilen senden und das Ergebnis prüfen.
- Abnahme: Integrationstest am echten LinuxCNC: Der tiefste Punkt liegt um die Anhebung über dem programmierten, auch bei `G53`, `G28`, `G55`, `G92` und `G43`. Vorlage: `skripte/e_eoffset.py`.

### B-02 Antasten sucht in die falsche Richtung
- Stufe: S1 | Aussage: nachgewiesen (A) | Bereich: P3 | Bezug: VB-04
- Ort: `core/simulator.py`, `_probe_contact_with_linuxcnc` (Zeile 696 bis 717)
- Soll: Glossar: Suchweg ist der „maximal zulässige Weg eines Antastzyklus bis zum Kontakt“, gefahren in die gewählte Richtung.
- Ist: `G38.2 X30` heißt bei der üblichen Einstellung G90 „fahre auf X = 30“. Von X = 120 aus, Richtung plus, Suchweg 30 mm, fuhr die Achse 40 mm zurück bis X = 79,8 und wäre bis 30 weitergefahren. Schaltet man vorher von Hand auf G91, stimmt die Richtung.
- Nachstellen: `m_probe.py kante` (Gegenprobe `relativ`), `e_gil.py`; `ausgaben/mp_k.txt`, `mp_r.txt`, `gil.txt`
- Auswirkung an der Maschine: Der Taster fährt quer durch den Arbeitsraum, bei großen Koordinaten hunderte Millimeter, und trifft Spannmittel oder Werkstück von der falschen Seite. Danach meldet die Oberfläche fälschlich „Endschalter oder aktives Signal“.
- Empfehlung: Ziel als absolute Koordinate im aktiven Nullpunktsystem berechnen oder G91, G38.2 und G90 getrennt senden. G90 muss auch nach Abbruch wieder gelten.
- Abnahme: Test mit Attrappe: aus mehreren Startpunkten und beiden Richtungen bleibt der Weg höchstens so lang wie der Suchweg und zeigt in die gewählte Richtung.

### B-03 Während der Suchfahrt wirkt kein Stopp der Software
- Stufe: S1 | Aussage: nachgewiesen (L, A) | Bereich: P2, P3 | Bezug: neu
- Ort: `core/simulator.py`, Zeile 713 bis 717 (`wait_complete`); `core/probe.py`, `_contact` (Zeile 272 bis 285)
- Soll: Zustandsmaschine: `probe.abort` „bricht einen laufenden G38-Schritt sofort ab“. Oberfläche: „Der Abbruch bleibt jederzeit verfügbar.“
- Ist: Der gesamte Service stand 7,0 s beziehungsweise 8,0 s still. Ein nach 1 s fälliger Abbruch wurde erst nach 7,1 s ausgeführt, als die Fahrt vorbei war. Grund: Die LinuxCNC-Funktion `wait_complete()` gibt den Python-Interpreter nicht frei (`emcmodule.cc` 2.9.4, Zeile 212 bis 233 und 1384 bis 1387). Der eigene Thread, in dem sie läuft, hilft deshalb nicht. Laut Code dauert die Blockade bis zu 60 s.
- Nachstellen: `e_gil.py`, `m_probe.py kante`; `ausgaben/gil.txt`, `mp_k.txt`
- Auswirkung an der Maschine: Solange der Taster fährt, sind Abbruch, Stopp, Ausschalten und Anzeige tot. Es bleibt nur der Hardware-Not-Aus.
- Empfehlung: LinuxCNC nie blockierend abwarten, sondern Kommando senden und den Status abfragen. Dauerhaft alle LinuxCNC-Aufrufe in einen eigenen Prozess legen (AP-3).
- Abnahme: `probe.abort` 0,5 s nach Start hält die Achse innerhalb von 0,2 s an. Keine Lücke im Status-Stream über 0,3 s.

### B-04 Werkzeuglänge hat das falsche Vorzeichen
- Stufe: S1 | Aussage: nachgewiesen (L) | Bereich: P3 | Bezug: neu
- Ort: `core/probe.py`, `tool_length` (Zeile 259 bis 261)
- Soll: Meilenstein 10: Längenberechnung gegen die Referenzhöhe, Eintrag in die Werkzeugtabelle für `G43`.
- Ist: Gerechnet wird `Referenzhöhe − Kontakthöhe`. Ein längeres Werkzeug berührt den Taster weiter oben, bekommt also einen kleineren Wert. Gemessen: 30 mm langes Werkzeug → 170, 45 mm langes Werkzeug → 155. Der Test `test_probe_result_math_compensates_tip_and_calculates_centres` schreibt den Fehler fest und scheitert an der richtigen Formel.
- Nachstellen: `e_len.py`; `ausgaben/len.txt`, `mutanten.txt`
- Auswirkung an der Maschine: Wird mit dem kurzen Werkzeug der Nullpunkt gesetzt, fährt das 15 mm längere Werkzeug mit `G43` 30 mm zu tief.
- Empfehlung: `Kontakthöhe − Referenzhöhe` rechnen. Im Glossar und Profilschema festlegen, was die Referenzhöhe ist: die Maschinenhöhe, bei der die Spindelnase ohne Werkzeug den Taster auslösen würde.
- Abnahme: Zwei Werkzeuge mit bekannter Differenz messen: Die Tabelle zeigt dieselbe Differenz mit demselben Vorzeichen, und beide Spitzen erreichen mit `G43` dieselbe Höhe.

### B-05 Längenmessung fährt nicht zum Messtaster
- Stufe: S1 | Aussage: nachgewiesen (A) | Bereich: P3 | Bezug: neu
- Ort: `core/probe.py`, Zeile 148 bis 161; `config/profile.py`, Zeile 582 bis 603
- Soll: Das Profil nennt die Lage des Messtasters (`position_machine_mm`), Meilenstein 10 verspricht eine geführte Längenvermessung.
- Ist: Die Lage wird nur auf Plausibilität geprüft und nie benutzt. Im Versuch stand die Achse bei X = 10, Y = 20 (Messtaster: 350/250) und tastete genau dort nach unten.
- Nachstellen: `m_probe.py laenge`; `ausgaben/mp_l.txt`
- Auswirkung an der Maschine: Das Werkzeug fährt mit Antastvorschub auf Werkstück, Schraubstock oder Tisch und drückt bis zum Ende des Suchwegs, weil dort nichts auslöst.
- Empfehlung: Fester Ablauf: Z ganz nach oben, dann X/Y über den Messtaster, dann suchen. Mindestens den Start verweigern, wenn X/Y nicht über dem Messtaster steht.
- Abnahme: Start an beliebiger Stelle: Die Suchfahrt beginnt erst über der Messtasterposition, und Z steht vorher oben.

### B-06 Z-Antasten legt den Nullpunkt um den Kugelradius zu tief
- Stufe: S1 | Aussage: nachgewiesen (D, geometrisches Modell) | Bereich: P3 | Bezug: neu
- Ort: `core/probe.py`, Zeile 100 bis 108
- Soll: Radiuskorrektur „nach Antastrichtung“ (Meilenstein 10).
- Ist: Der Kugelradius wird auch in Z abgezogen. Bei einer Fläche auf −50,0 mm und einer 4-mm-Kugel kam −52,0 heraus. In X und Y ist die Korrektur richtig, weil dort die Kugelmitte zählt. In Z berührt die Kugel mit ihrer Unterseite, und auf die bezieht sich die Tasterlänge. Die Länge des Tasters selbst kommt weder in der Rechnung noch in der Anleitung vor.
- Nachstellen: `d_geo.py`; `ausgaben/geo.txt`
- Auswirkung an der Maschine: Jeder Schnitt geht um den Kugelradius zu tief, hier 2 mm.
- Empfehlung: In Z keinen Radius abziehen. Tasterlänge als Werkzeug führen und beim Setzen des Nullpunkts berücksichtigen. Bis dahin Z aus dem Kantenzyklus nehmen.
- Abnahme: `d_geo.py` liefert für die Z-Fläche −50,0.

### B-07 Zweites Referenzkommando lässt eine Achse weglaufen
- Stufe: S1 | Aussage: nachgewiesen (L, mit Gegenprobe) | Bereich: P2 | Bezug: neu, Ursache wie VB-11
- Ort: `core/simulator.py`, `home_axis` (Zeile 507 bis 513), `_machine_busy` (Zeile 1433 bis 1441)
- Soll: Zustandsmaschine: `axis.home` nur im Leerlauf.
- Ist: Während der Referenzfahrt meldet der Service „bereit“, alle Referenzknöpfe bleiben bedienbar. Ein zweites Kommando „Achse X“ schickt `teleop_enable(0)` und `home(0)`. Y blieb danach in der Referenzfahrt hängen und fuhr mit 10 mm/s immer weiter: nach 38 s stand sie bei 379,7 mm, die Grenze liegt bei 300. Ich habe den Versuch dann beendet. `jog.stop` hält sie nicht an, `program.stop` und `machine.disable` schon. Gegenprobe: Ohne `teleop_enable(0)` läuft nichts weg.
- Nachstellen: `e_homing3.py x 1.2 nichts`, `e_run.py`; `ausgaben/home_x.txt`, `r1.txt` bis `r4.txt`
- Auswirkung an der Maschine: Ein ungeduldiger zweiter Druck genügt. Eine Achse fährt mit Referenzgeschwindigkeit in den mechanischen Anschlag. Endschalter helfen nicht (B-08).
- Empfehlung: „Beschäftigt“ aus der tatsächlichen Bewegung ableiten (Referenzfahrt je Gelenk, Achse in Position, Warteschlange), nicht aus dem Interpreter. Solange etwas fährt, nur Stopp und Ausschalten annehmen.
- Abnahme: Zweites Referenzkommando während der Fahrt wird mit `busy` abgelehnt. Alle Achsen enden referenziert.

### B-08 Referenzfahrt überfährt den Endschalter
- Stufe: S1 | Aussage: nachgewiesen (A, mit Gegenprobe) | Bereich: P4 | Bezug: neu
- Ort: `core/simulator.py`, `_render_ini` (Zeile 1063), `_mesa_warnings` (Zeile 1240 bis 1249)
- Soll: LinuxCNC-Handbuch: `HOME_IGNORE_LIMITS = YES` ist für den Fall gedacht, dass es keinen eigenen Referenzschalter gibt und der Endschalter dessen Aufgabe übernimmt.
- Ist: Der Generator setzt den Wert immer auf `YES`. Im Versuch mit gerissenem Referenzschalter-Draht löste der obere Z-Endschalter aus, die Achse fuhr weiter und stand 60 mm dahinter, als ich abbrach. Gegenprobe mit `NO`: Halt genau am Endschalter, Meldung „joint 2 on limit switch error“. Fehlt der Referenzschalter im Profil, warnt der Service nur, wenn die Achse gar keine Schalter hat.
- Nachstellen: `m_home.py ohne` und `gegenprobe`; `ausgaben/mh_o.txt`, `mh_g.txt`
- Auswirkung an der Maschine: Drahtbruch, falsche Richtung oder vergessener Schalter führen bei der ersten Referenzfahrt in den Anschlag.
- Empfehlung: `NO`, sobald Referenz- und Endschalter getrennt sind. Für jede Mesa-Achse entweder einen Referenzschalter verlangen oder ausdrücklich „Referenzieren ohne Schalter“ (Suchgeschwindigkeit 0).
- Abnahme: Mit gerissenem Referenzschalter-Draht hält die Achse am Endschalter an, die Maschine schaltet ab und nennt den Grund.

### B-09 Ausfall von LinuxCNC bleibt unbemerkt, Stopp wirkt nicht
- Stufe: S1 | Aussage: nachgewiesen (L) | Bereich: P1, P5 | Bezug: neu
- Ort: `core/simulator.py`, `start` (nach dem Start keine Überwachung), Zeile 380, 416 und 417 (`"linuxcnc": "connected"` fest eingetragen), `program_stop`, `disable`
- Soll: `docs/service/kiosk-betrieb.md`: Health liefert 503, wenn LinuxCNC getrennt ist. `status.schema.json` kennt `linuxcnc: disconnected`.
- Ist: *Absturz im Betrieb:* Der Taskprozess `milltask` wurde bei X = 39,5 beendet. Die Achse fuhr weiter auf 59,6, 99,7, 204 und 244 mm und danach zurück. Die Anzeige blieb bei 39,4 mm, „verbunden“. `program.stop` wurde nach 5,0 s und `machine.disable` nach 15,0 s als angenommen gemeldet, beide ohne Wirkung. Der Verbindungsstatus, auf dem auch Health beruht, blieb „connected“. *Neustart nach Absturz:* Werden alle Prozesse beendet und startet der Dienst neu, wie systemd es tut, meldet Health „ready“ und die Oberfläche „Maschine ein“, X = 100, obwohl kein LinuxCNC läuft. Der Dienst liest liegengebliebenen Speicher der toten Instanz. *Nur der Dienst stirbt* (ohne systemd): LinuxCNC läuft weiter, der neue Dienst hängt sich an die alte Instanz, auch wenn das Profil inzwischen anders ist (Grenze 360 im Profil, 400 in LinuxCNC).
- Nachstellen: `e_crash2.py`, `s_stop.py leiche` und `fremd`; `ausgaben/crash2.txt`, `crash_task.txt`, `leiche.txt`, `fremd.txt`
- Auswirkung an der Maschine: Der Bediener sieht eine stehende Maschine, während sie fährt. Die beiden Knöpfe, auf die er sich verlässt, tun nichts.
- Empfehlung: Prozess und Lebenszeichen überwachen, jedes Kommando auf Bestätigung prüfen. Bei Ausfall Status auf „getrennt“ setzen, nichts mehr annehmen und LinuxCNC samt Echtzeitteil beenden, damit der Watchdog der Karte die Ausgänge abschaltet. Vor jedem Start Sperrdatei und Speicher räumen.
- Abnahme: `milltask` im Lauf beenden: Innerhalb von 1 s zeigt die Oberfläche „LinuxCNC ausgefallen“, Health liefert 503, die Achsen stehen, `program.stop` meldet einen Fehler statt „angenommen“.

### B-10 Anzeige friert unbemerkt ein
- Stufe: S1 | Aussage: nachgewiesen (L, B) | Bereich: P5 | Bezug: VB-08
- Ort: `api/status_stream.py`, `_stream_status` (Zeile 353 bis 389); `core/simulator.py`, `_wcs` (Zeile 1580 bis 1588); `ui/src/state/websocket-client.ts`
- Soll: AGENTS.md §2.6: Die Oberfläche zeigt den Zustand der Maschine. Statusstrom mit 10 Hz.
- Ist: Ein einziger Fehler beendet den Statusstrom, die Verbindung bleibt offen. Mit `G59.1` im Programm kamen 0 statt 20 Nachrichten in 2 s, die Achse fuhr von 14,8 auf 34,9 mm, die Anzeige stand auf 0. Im Browser zeigte sie auch nach 6 s „Verbunden, Maschine ein, 0.000“, tatsächlich stand X bei 80 (Bild `10-eingefroren.jpg`). Wer die Seite neu lädt, kommt gar nicht mehr hinein und hat keinen Stopp-Knopf mehr. `G59.1` bis `G59.3` sind gültige Befehle, ein Programm darf sie enthalten.
- Nachstellen: `s_g591.py`, `browser/frieren.js`; `ausgaben/g591.txt`, `browser_frieren.txt`
- Auswirkung an der Maschine: Der Bediener verlässt sich auf eine alte Position und fährt von Hand in eine Kollision.
- Empfehlung: Fehler je Abfrage abfangen, als Störung melden und weitersenden. Alle neun Nullpunktsysteme zulassen. Die Oberfläche muss Werte nach etwa 0,5 s ohne Nachricht deutlich als veraltet kennzeichnen und nach 2 s sperren.
- Abnahme: Bei erzwungenem Statusfehler erscheint spätestens nach 1 s ein unübersehbarer Hinweis, Stopp bleibt erreichbar, nach Ende des Fehlers läuft die Anzeige weiter.

### B-11 Totmann versagt, wenn der Service ausgelastet ist
- Stufe: S1 | Aussage: nachgewiesen (L, mit Gegenprobe) | Bereich: P2, P6 | Bezug: neu
- Ort: `core/commands.py`, `_stop_after_timeout` (Zeile 802 bis 811); `core/preview.py`, `render_with_context` (Zeile 218 bis 260)
- Soll: `README.md`: Joggen endet spätestens nach dem Totmann-Timeout von einer Sekunde. Oberfläche: „beim Loslassen wird sofort gestoppt.“
- Ist: Totmann, Kommandos, Status und Vorschau teilen sich einen Python-Prozess. Während die Vorschau eines Programms mit reiner Rechenschleife lief, dauerten Antworten im Mittel 5,7 s, höchstens 9,8 s. Ein losgelassener Jog fuhr noch 13,2 s und 328 mm weiter und hielt erst an der Softwaregrenze. Ohne diese Last: 0,10 s und 1,4 mm. Eine Vorschau darf auch die Rolle „Beobachten“ anfordern.
- Nachstellen: `s_jog.py blockiert` (Gegenprobe `normal`, `abriss`), `s_loop.py rechnen`; `ausgaben/j_b.txt`, `j_n.txt`, `j_a.txt`, `loop_r.txt`
- Auswirkung an der Maschine: Die Achse fährt nach dem Loslassen weiter, bis eine Grenze kommt.
- Empfehlung: Vorschau in einen eigenen Prozess mit Zeit- und Speichergrenze. Den Totmann dorthin legen, wo ihn nichts aufhält: in einen eigenen kleinen Prozess oder als Überwachung im HAL.
- Abnahme: Unter voller Last (Vorschau, 20 Clients, große Datei) endet ein nicht erneuerter Jog in höchstens 1,2 s.

### B-12 Scheitert ein Jog-Kommando, stoppt nichts mehr
- Stufe: S1 | Aussage: nachgewiesen (D) | Bereich: P2 | Bezug: VB-09
- Ort: `core/commands.py`, `_dispatch` (Zeile 595 bis 601), `_stop_axes` (Zeile 813 bis 832)
- Soll: Ein Jog endet immer, spätestens durch den Totmann.
- Ist: Zwei Wege führen zum gleichen Ergebnis. (a) Bei der Erneuerung wird der Totmann-Timer zuerst gelöscht. Scheitert dann das Kommando, gibt es keinen neuen. Auch nach der vierfachen Zeit kam kein Stopp. (b) Scheitert der Stopp des Totmanns einmal, wird er nie wiederholt, auch nicht bei Verbindungsverlust. Es erscheint keine Meldung.
- Nachstellen: `d_fakes.py`; `ausgaben/d_fakes.txt`. Am echten LinuxCNC ließ sich der Fehler durch kurzes Anhalten des Taskprozesses nicht auslösen (`j_s.txt`).
- Auswirkung an der Maschine: Die Achse fährt bis zur Softwaregrenze weiter, obwohl der Service sie für gestoppt hält.
- Empfehlung: Timer erst nach erfolgreichem Kommando ersetzen. Stopp wiederholen, nach dem zweiten Fehlversuch alles abbrechen und die Maschine ausschalten. Achse erst austragen, wenn sie steht.
- Abnahme: `failing_operations = {"jog_start"}` und `{"jog_stop"}`: In beiden Fällen folgt innerhalb der Totmannzeit ein erfolgreicher Stopp oder das Ausschalten, dazu eine Meldung.

### B-13 Ausschalten bleibt aus oder kommt zu spät
- Stufe: S1 | Aussage: nachgewiesen (D) | Bereich: P2 | Bezug: VB-10
- Ort: `core/commands.py`, `_dispatch`, Zweig `machine.disable` (Zeile 570 bis 578), `_abort_probe` (Zeile 738 bis 753); `core/simulator.py`, `disable` (Zeile 500 bis 505)
- Soll: Zustandsmaschine: `machine.disable` bricht in jedem Zustand alle Bewegungen ab und schaltet dann aus.
- Ist: (a) Wirft das vorherige Stoppen des Programms einen Fehler, wird das Ausschalten übersprungen. (b) Läuft ein Antastzyklus, wartet das Ausschalten auf dessen Ende (2,8 s im Versuch) und lässt vorher noch eine Abhebebewegung fahren. Der Test `test_machine_disable_waits_for_probe_abort_and_retract` verlangt dieses Verhalten sogar.
- Nachstellen: `d_fakes.py`; `ausgaben/d_fakes.txt`
- Auswirkung an der Maschine: Wer ausschaltet, erwartet Stillstand. Stattdessen bleibt die Maschine an oder bewegt sich noch einmal.
- Empfehlung: Ausschalten zuerst und bedingungslos senden, Aufräumen danach. Jeder Schritt einzeln abgesichert.
- Abnahme: Für jede der Operationen in `fakes.py` einzeln: Schlägt sie fehl, wird `disable` trotzdem innerhalb von 0,1 s gesendet, und danach folgt keine Bewegung.

### B-14 Fahrendes Programm erscheint als pausiert oder als bereit
- Stufe: S1 | Aussage: nachgewiesen (L, B) | Bereich: P2, P5 | Bezug: VB-07
- Ort: `core/simulator.py`, `_program_state` (Zeile 1642 bis 1659), `_machine_busy`
- Soll: `running` heißt fahrend, `paused` heißt angehalten.
- Ist: Der Service deutet den Zustand des Interpreters als Zustand der Maschine. Hat LinuxCNC das Programm fertig eingelesen, zeigt er „pausiert“, obwohl die Achsen fahren. „Pause“ ist dann gesperrt, „Fortsetzen“ angeboten (Bild `07-laeuft.jpg`). Drückt man „Fortsetzen“, und auch nach jedem `M0`, zeigt er „geladen, bereit“, während die Achsen weiterfahren. Dann nimmt er Dateiersatz, Löschen und Änderungen der Werkzeugtabelle mitten im Lauf an, und `update.sh` sähe keinen Grund zu warten. *Einschränkung zu VB-07:* Bei langen Programmen stimmen Anzeige und Pause, solange noch gelesen wird. Betroffen sind kurze Programme und das Ende jedes Programms.
- Nachstellen: `nachstellen.py pause`, `e_m0.py`, `s_put.py`, `s_put2.py`; `ausgaben/n_pause.txt`, `m0.txt`, `put.txt`, `put2.txt`
- Auswirkung an der Maschine: Der Bediener greift bei „pausiert“ oder „bereit“ in eine laufende Maschine.
- Empfehlung: Zustand aus mehreren Quellen bilden: Betriebsart, `paused` von LinuxCNC, Bewegungswarteschlange, Achse in Position.
- Abnahme: Von Start bis Stillstand zeigt der Service bei kurzen und langen Programmen `running`. Pause wirkt jederzeit. Nach `M0` und Fortsetzen gilt dasselbe.

### B-15 Werkzeugwechsel wird nie erkannt
- Stufe: S1 | Aussage: nachgewiesen (L) | Bereich: P2, P3 | Bezug: VB-06
- Ort: `core/simulator.py`, `pending_tool_change_number` (Zeile 821 bis 836), Zeile 1646, `_render_ini` (Zeile 1011), `_render_mesa_hal`
- Soll: `docs/api/README.md`: Bei `M6` hält der Lauf an, der Service fordert den Wechsel an und wartet auf die Quittung.
- Ist: Vier Ursachen, jede für sich genügt. (1) Die Simulatorbibliothek quittiert selbst, ein Programm mit zwei `M6` lief ohne Aufforderung durch. (2) Der Service liest das Statusfeld `tool_prepped`. Das gibt es in LinuxCNC 2.9.4 nicht, es heißt `pocket_prepped`. (3) Er wartet auf den Interpreterzustand „WAITING“, LinuxCNC meldet beim Warten auf `M6` aber „READING“. (4) Im Mesa-Generat sind die Pins für Vorbereitung und Wechsel unverbunden. Ohne Selbstquittung blieb das Programm stehen, Anzeige „läuft“, kein Dialog, Quittung unmöglich, nur Stopp half.
- Nachstellen: `nachstellen.py werkzeug`, `e_m6.py`, `e_attr.py`; `ausgaben/n_werkzeug.txt`, `m6.txt`, `attr.txt`
- Auswirkung an der Maschine: Mit dem heutigen Mesa-Generat bleibt die Maschine ohne Erklärung stehen. Übernimmt man die Verdrahtung des Simulators, fräst sie mit dem falschen Werkzeug weiter.
- Empfehlung: Wechsel über die HAL-Pins `tool-change` und `tool-changed` führen, in beiden Generaten gleich. Die Selbstquittung im Simulator abschalten. Nicht nur den Feldnamen berichtigen: Ein früh vorgewähltes `T2` löste dann mitten in der Fahrt eine falsche Aufforderung aus (`e_t2.py berichtigt`, `ausgaben/t2b.txt`).
- Abnahme: Integrationstest Meilenstein 5 besteht am echten LinuxCNC. Ohne Quittung bewegt sich nach `M6` nichts.

### B-16 Enter setzt das Programm fort, auch auf „Programm stoppen“
- Stufe: S1 | Aussage: nachgewiesen (B) | Bereich: P11 | Bezug: neu
- Ort: `ui/src/components/tool-change-dialog.tsx`, Zeile 53 bis 71
- Soll: `docs/ui/tastenkuerzel.md`: Für „Programm stoppen“ gibt es bewusst kein Kürzel, damit nichts versehentlich ausgelöst wird.
- Ist: Eine Tastenabfrage auf der ganzen Seite fängt jedes Enter ab. War „Programm stoppen“ ausgewählt und Enter gedrückt, ging `event.ack` hinaus, das Programm läuft also weiter. Dasselbe geschieht, wenn noch der Knopf „Diagnose“ ausgewählt ist. Der Dialog holt sich den Fokus nicht.
- Nachstellen: `browser/fallen.js a`; `ausgaben/browser_fallen_a.txt`
- Auswirkung an der Maschine: Jemand will stoppen, stattdessen laufen Spindel und Achsen an, während eine Hand am Werkzeug ist. Heute verdeckt durch B-15.
- Empfehlung: Seitenweite Abfrage entfernen. Fokus auf den Dialog setzen, dort auf „Programm stoppen“. Fortsetzen nur durch eine bewusste Handlung, etwa langes Drücken.
- Abnahme: Browsertest: Enter auf „Programm stoppen“ sendet `program.stop`. Enter außerhalb des Dialogs sendet nichts.

### B-17 Stopp-Knopf nur in einer Ansicht und dort nicht sichtbar
- Stufe: S1 | Aussage: nachgewiesen (B) | Bereich: P11 | Bezug: neu
- Ort: `ui/src/views/execute-view.tsx`, Zeile 85 bis 92; `ui/src/styles/global.css` (Statusleiste nicht angeheftet)
- Soll: ADR-0013: `program.stop` ist der „schnelle, in jedem Zustand erlaubte Sicherheitsweg“. Bildschirmstruktur: dauerhaft sichtbarer Rahmen.
- Ist: „Stopp“ gibt es nur unter „Ausführen“. Dort liegt der Knopf 1076 bis 1124 Pixel unter dem oberen Rand, ist also bei 1280 × 800, 1366 × 768 und 1920 × 1080 erst nach Scrollen zu sehen. Beim Scrollen verschwindet die Statusleiste. In „Programm“ (dort startet man MDI-Bewegungen), „Werkzeuge“ und „Diagnose“ gibt es weder Stopp noch Ausschalten.
- Nachstellen: `browser/fallen.js a`, `browser/ablauf.js`; `ausgaben/browser_fallen_a.txt`, `browser_ablauf.txt`; Bild `07-laeuft.jpg`
- Auswirkung an der Maschine: Bei einer drohenden Kollision vergehen Sekunden mit Suchen und Scrollen.
- Empfehlung: Fester Rahmen mit großem Stopp-Knopf in jeder Ansicht, auch über Dialogen. Rest der Seite scrollt darunter.
- Abnahme: Browsertest: In jeder Ansicht, mit offenem Dialog und bei 1280 × 800 liegt „Stopp“ vollständig im sichtbaren Bereich.

### B-18 Kennzeichnung „PROBELAUF“ verschwindet sofort
- Stufe: S1 | Aussage: nachgewiesen (L) | Bereich: P2, P3 | Bezug: VB-25
- Ort: `core/commands.py`, `drain_error_messages` (Zeile 304 bis 314)
- Soll: ADR-0020: Ein Probelauf ist „im Status und in der Statusleiste unübersehbar“.
- Ist: Jede Meldung aus LinuxCNC löscht die Kennzeichnung. Die abgelehnte Zeile aus B-01 löst das immer aus, die Kennzeichnung war nie zu sehen. Auch eine harmlose Zeile `(MSG,Bitte Spannung pruefen)` im Programm löscht sie und unterdrückt zusätzlich die Meldung am Programmende.
- Nachstellen: `e_dry.py`, `e_msg.py`; `ausgaben/dry.txt`, `msg.txt`
- Auswirkung an der Maschine: Der Bediener kann Probelauf und echten Lauf nicht unterscheiden.
- Empfehlung: Kennzeichnung an den Lauf binden, nicht an das Ausbleiben von Meldungen. LinuxCNC-Meldungen nach Art trennen (Fehler, Hinweis, Text).
- Abnahme: Programm mit `(MSG,…)`: Kennzeichnung bleibt bis zum Ende, die Abschlussmeldung kommt.

### B-19 Jede offene Webseite kann die Maschine fahren
- Stufe: S1 | Aussage: nachgewiesen (L) | Bereich: P6 | Bezug: VB-15
- Ort: `api/status_stream.py`, `_handle_connection` (Zeile 280), alle HTTP-Wege (Zeile 178 bis 196); `api/access.py`, `initial_role`
- Soll: ADR-0021: nur Bediener am Kiosk oder angemeldete Geräte.
- Ist: Eine WebSocket-Verbindung mit der Herkunft `http://boese.example` bekam die Rolle „Bedienen“ und fuhr die X-Achse von 0 auf 5 mm. HTTP prüft den Rechnernamen nicht (`Host`), damit funktioniert der Umweg über DNS-Rebinding: Lesen, Hochladen und Löschen von Programmen gelangen. Eine einfache fremde Anfrage erreicht auch die Profilaktivierung.
- Nachstellen: `s_sec.py`; `ausgaben/sec.txt`
- Auswirkung an der Maschine: Eine geöffnete Webseite oder Werbeanzeige auf dem Maschinenrechner kann Achsen und Spindel bewegen. Über B-37 kann sie sich dauerhaft einnisten.
- Empfehlung: Herkunft und Rechnername gegen eine feste Liste prüfen, für WebSocket und HTTP. Schreibende Anfragen nur mit Sitzungsschlüssel, auch von localhost.
- Abnahme: Verbindung mit fremder Herkunft wird vor dem ersten Status abgewiesen. Anfragen mit fremdem `Host` liefern 403.

### B-20 Nach Not-Aus gilt die abgesunkene Z-Achse als referenziert
- Stufe: S1 | Aussage: begründet; das Verhalten der Software ist nachgewiesen (L) | Bereich: P2, P4 | Bezug: neu
- Ort: `core/simulator.py`, `_render_ini` (kein `VOLATILE_HOME`); `config/profile.py`
- Soll: LinuxCNC-Handbuch: `VOLATILE_HOME` ist für jede Achse richtig, die ohne Strom ihre Lage nicht hält.
- Ist: Nach Not-Aus mitten im Programm und erneutem Einschalten blieben alle Achsen „referenziert“. Laut Betreiber sinkt die 20 kg schwere Z-Achse ohne Strom ab. Die Karte zählt nur ausgegebene Schritte und merkt davon nichts. Weder Profil noch Checkliste erwähnen das Absinken.
- Nachstellen: `e_estop.py`; `ausgaben/estop.txt`
- Auswirkung an der Maschine: Die Steuerung rechnet mit der alten Höhe. Die nächste Fahrt „in sicherer Höhe“ geht durch das Werkstück. Schon das Absinken selbst kann Werkzeug, Werkstück oder Hände treffen.
- Empfehlung: Profilfeld je Achse „hält stromlos ihre Lage: ja/nein“ und daraus `VOLATILE_HOME = 1`. In die Checkliste: Z vor dem Ausschalten abstützen oder absetzen, Gewichtsausgleich vor der ersten Inbetriebnahme.
- Abnahme: Nach Not-Aus ist Z „nicht referenziert“, und Programmstart wird mit `not_homed` abgelehnt.

### B-21 Mesa-Generat ohne Schutz- und Zeitwerte
- Stufe: S1 | Aussage: begründet (LinuxCNC-Quelltext 2.9.4), unverbundene Pins nachgewiesen (A) | Bereich: P4 | Bezug: VB-13
- Ort: `core/simulator.py`, `_render_mesa_hal` (Zeile 1100 bis 1224), `_mesa_diagnostic_snapshot` (Zeile 391 bis 417); `docs/api/profile.schema.json`
- Soll: ADR-0015: Der Generator erfindet keine Werte, das Profil beschreibt die Maschine vollständig.
- Ist: Es fehlt an fünf Stellen:
  - *Schrittgenerator:* Beschleunigung und Pulszeiten sind nicht gesetzt. Dann gelten die Vorgaben 1 mm/s² und 163,8 µs je Halbpuls (bei 100 MHz Takt). Das begrenzt X auf 572 mm/min, das Beispielprofil verlangt 3000. Mit nachgebildeten Vorgaben brach schon die erste Referenzfahrt nach 0,5 s mit Schleppfehler ab.
  - *Antriebsstörung:* `amp-fault-in` ist unverbunden, das Profil kennt kein solches Feld. Meldet ein CL57Y-Antrieb eine Störung, fahren die anderen Achsen weiter. Einen Freigabeausgang gibt es für Schrittantriebe auch nicht.
  - *Spindel erreicht Drehzahl:* `at-speed` ist unverbunden und steht fest auf wahr. Der Vorschub beginnt, während die Spindel noch hochläuft.
  - *Watchdog:* Die Karte schaltet nach 5 ms ohne Signal ab. Der Service wertet weder das noch Paketfehler aus. Die Oberfläche meldet „HostMot2 verbunden“, solange sich die Pins lesen lassen.
  - *Schrittverlust:* Als Rückmeldung dient die Zahl der ausgegebenen Schritte. Verlorene Schritte bleiben unbemerkt.
- Nachstellen: `m_step.py`, `m_misc.py`; `ausgaben/mstep.txt`, `mmisc.txt`, `mesa-7i95_erzeugt.hal`
- Auswirkung an der Maschine: Im günstigen Fall bewegt sich nichts, im ungünstigen verliert die Steuerung unbemerkt die Lage oder taucht mit zu langsamer Spindel ein.
- Empfehlung: Profil um Antriebszeiten, Störungseingang, Freigabeausgang und Drehzahlmeldung (oder Hochlaufzeit) ergänzen. Watchdog und Paketfehler anzeigen und als Störung behandeln.
- Abnahme: Attrappentest: Störungssignal einer Achse hält alle Achsen an und erscheint in der Oberfläche. Vorschub beginnt erst nach `at-speed`.

### B-22 Spindel kann nach einem Probelauf durch „Achse nullen“ anlaufen
- Stufe: S1 | Aussage: nachgewiesen (A), derzeit durch B-25 verdeckt | Bereich: P3 | Bezug: neu
- Ort: `core/simulator.py`, `mdi_execute` (Zeile 592 bis 599)
- Soll: Die Spindelsperre des Probelaufs endet durch eine bewusste Handlung des Bedieners.
- Ist: Jede MDI-Zeile öffnet die Sperre, auch das Setzen eines Nullpunkts. Endet ein Programm ohne `M5` oder `M2` (zum Beispiel nur mit `%`), steht der Spindelbefehl noch auf „ein“. Die Sperre hielt die Spindel fest, nach „Achse X nullen“ ging der Freigabeausgang an. Heute lehnt der Service das Nullen nach einem Lauf ab (B-25). Sobald das behoben ist, wird die Falle scharf.
- Nachstellen: `m_gate.py`; `ausgaben/mgate.txt`
- Auswirkung an der Maschine: Die Spindel läuft an, während der Bediener am Werkstück einen Nullpunkt setzt.
- Empfehlung: Nach jedem Probelauf den Spindelbefehl löschen (`M5`) und die Sperre nur öffnen, wenn der Befehl nachweislich aus ist. Zusammen mit B-25 beheben.
- Abnahme: Attrappentest: Probelauf eines Programms ohne `M5`, danach nullen und joggen: Der Freigabeausgang bleibt aus.

### 3.3 Stufe S2: Schwer

### B-23 Maschine lässt sich nicht einschalten
- Stufe: S2 | Aussage: nachgewiesen (L) | Bereich: P1 | Bezug: VB-01
- Ort: `core/simulator.py`, `_render_ini` (Zeile 1007 bis 1008)
- Soll: Erzeugte INI ist vollständig.
- Ist: Im Abschnitt `[EMCIO]` fehlt `EMCIO = io`. LinuxCNC startet, bleibt aber im Not-Aus. Der Statusabruf scheitert am Nullpunktindex 0.
- Nachstellen: `e_vb01_02.py nur_vb02`; `ausgaben/vb01.txt`
- Auswirkung an der Maschine: keine Funktion. Dieselbe INI gilt auch für Mesa.
- Empfehlung: Eintrag ergänzen. INI-Abschnitte in einem Test gegen die Beispiele aus dem LinuxCNC-Paket vergleichen.
- Abnahme: Integrationstest Meilenstein 9 besteht ohne Testkorrektur.

### B-24 Start bricht nach 15 Sekunden ab
- Stufe: S2 | Aussage: nachgewiesen (L) | Bereich: P1 | Bezug: VB-02
- Ort: `core/simulator.py`, `start` (Zeile 241 bis 291), `_wait_until_ready` (Zeile 943 bis 968)
- Soll: `README.md`, Schnellstart.
- Ist: Die Statusverbindung entsteht, bevor LinuxCNC bereit ist, und wird nie erneuert. Der Schnellstart endet nach 15,5 s mit Exit-Code 2. Achtung bei der Behebung: Wer nur auf einen lesbaren Status wartet, wie die Testkorrektur, verbindet sich nach einem Absturz mit altem Speicher (B-09).
- Nachstellen: `e_vb01_02.py nur_vb01`; `ausgaben/vb02.txt`
- Auswirkung an der Maschine: keine Funktion.
- Empfehlung: Verbindung bei jedem Versuch neu aufbauen. Bereit ist LinuxCNC erst, wenn der eigene Prozess lebt, ein Kommando bestätigt wurde und der Status sich ändert.
- Abnahme: Zehn Starts hintereinander gelingen, auch wenn vorher eine Instanz mit `kill -9` beendet wurde.

### B-25 Nach jedem Programmlauf ist die Bedienung gesperrt
- Stufe: S2 | Aussage: nachgewiesen (L, B) | Bereich: P2 | Bezug: neu
- Ort: `core/state_machine.py` (erlaubte Betriebsarten `manual`, `mdi`); `core/simulator.py`, `program_start`
- Soll: Bediener-Ablauf in `docs/ui/bildschirmstruktur.md`; Zustandsmaschine: Programmstart aus `manual` oder `mdi`.
- Ist: Nach dem Lauf bleibt LinuxCNC im Automatikbetrieb. Kein Kommando des Service schaltet zurück. Jog, MDI, Referenzfahrt, Nullen, Antasten und ein zweiter Programmstart werden mit `wrong_mode` abgelehnt. Das gilt auch nach Stopp, Not-Aus sowie Aus- und Einschalten (Bild `09-nach-dem-lauf.jpg`).
- Nachstellen: `e_auto.py`, `browser/ablauf.js`; `ausgaben/auto.txt`, `browser_ablauf.txt`
- Auswirkung an der Maschine: Nach dem ersten Werkstück geht nichts mehr. Das Werkzeug lässt sich nicht einmal freifahren. Nur ein Neustart des Dienstes hilft, danach muss neu referenziert werden.
- Empfehlung: Nach Programmende, Stopp und Störung kontrolliert auf Manuell schalten, sobald alles steht. Vorher B-22 beheben.
- Abnahme: Integrationstest: Programm zweimal hintereinander starten, dazwischen joggen und nullen.

### B-26 Mesa-HAL nicht ladbar, Pinmodell passt nicht zu den Karten
- Stufe: S2 | Aussage: Ladefehler nachgewiesen (L), Pinmodell begründet | Bereich: P4 | Bezug: VB-12
- Ort: `core/simulator.py`, `_render_mesa_hal` (Zeile 1100 bis 1224), `_input_pin` (Zeile 1270); `docs/api/profile.schema.json`
- Soll: ADR-0015: vollständige HAL-Datei aus dem Profil.
- Ist: `trivkins`, `motmod` und `hostmot2` werden nicht geladen, LinuxCNC meldet `function 'motion-command-handler' not found`. Weitere Hürden dahinter: Der Pin heißt `in_not` statt `in-not`. `is_output` gibt es nur an freien GPIO-Pins, nicht an Pins eines Schrittgenerators (`ioport.c`, Zeile 316 bis 345). Vor allem erreicht das Profil die Klemmen der Karten nicht: Die Feldeingänge der 7i95 laufen gemultiplext über `inmux.00.input-NN`, Ein- und Ausgänge, Spindelsollwert und Spindelfreigabe der 7i76e über `7i76.0.0.…`. Das Profil kennt nur `gpio`-Nummern und PWM-Kanäle. Mit den beiden Ladebefehlen und ohne `hm2`-Zeilen lädt der Rest.
- Nachstellen: `m_load.py`; `ausgaben/ml_o.txt`, `ml_h.txt`, `ml_m.txt`
- Auswirkung an der Maschine: Die Karte startet nicht. Endschalter, Not-Aus-Rückmeldung und Taster lassen sich nicht zuordnen.
- Empfehlung: Je Karte ein eigenes Klemmenmodell mit den Bezeichnungen vom Gehäuse, dazu eine geprüfte Vorlage je Karte und Firmware.
- Abnahme: Das erzeugte HAL lädt ohne Nachbearbeitung mit einer Attrappe, die nur die echten Pins der jeweiligen Karte anbietet.

### B-27 Kommandos werden angenommen und wirken nicht
- Stufe: S2 | Aussage: nachgewiesen (L) | Bereich: P2 | Bezug: VB-11
- Ort: `core/simulator.py`, `_machine_busy` (Zeile 1433 bis 1441), alle `_call_command`-Aufrufe ohne Ergebnisprüfung
- Soll: Zustandsmaschine: nur im Leerlauf.
- Ist: Bei schrittweisem Verfahren und Referenzfahrt meldet der Service „bereit“. Währenddessen gesendete Kommandos (`wcs.zero_axis`, `mdi.execute`, `program.start`, weitere Schritte) bekamen „angenommen“, LinuxCNC verwarf sie. Der Nullpunkt blieb unverändert, von drei Schritten zu 4 mm wurde einer gefahren. Nur eine englische Zeile in der Meldungsliste weist darauf hin. Auch „Maschine einschalten“ bei gedrücktem Not-Aus wird angenommen, die Maschine bleibt aus.
- Nachstellen: `e_busy.py`, `e_estop.py`; `ausgaben/busy.txt`, `estop.txt`
- Auswirkung an der Maschine: Der Bediener glaubt, der Nullpunkt sei gesetzt, und startet mit dem alten.
- Empfehlung: Wie B-07. Zusätzlich jedes Kommando auf Bestätigung prüfen und erst dann „angenommen“ antworten.
- Abnahme: Alle genannten Kommandos liefern während einer Bewegung `busy`.

### B-28 Not-Aus im Programm wird als „Programm abgeschlossen“ gemeldet
- Stufe: S2 | Aussage: nachgewiesen (L) | Bereich: P2 | Bezug: neu
- Ort: `core/commands.py`, `_observe_program_completion` (Zeile 496 bis 519)
- Soll: `program_finished` nur am Programmende.
- Ist: Der Service meldet jeden Übergang aus dem Lauf als Ende. Nach Not-Aus mitten im Programm erschien „Programm ‚p.ngc' wurde beendet“ als Hinweis. Eine Warnung, dass das Teil unfertig ist, gab es nicht.
- Nachstellen: `e_estop.py`; `ausgaben/estop.txt`
- Auswirkung an der Maschine: Ein halbfertiges Teil gilt als fertig. Beim Neustart fährt das Programm von vorn in bereits bearbeitetes oder stehengebliebenes Material.
- Empfehlung: Ende, Abbruch durch Bediener und Abbruch durch Störung als eigene Ereignisse führen, mit letzter Zeile. Nach Störung vor dem Neustart eine Bestätigung verlangen.
- Abnahme: Not-Aus, Endschalter und Stopp im Lauf liefern je ein eigenes Ereignis, keines davon `program_finished`.

### B-29 Zuletzt gesetzter Nullpunkt fehlt in Vorschau und nach Absturz
- Stufe: S2 | Aussage: nachgewiesen (L) | Bereich: P8 | Bezug: neu
- Ort: `core/simulator.py`, `preview_context` (Zeile 438 bis 460), `zero_wcs_axis`
- Soll: ADR-0006: „Die Vorschau zeigt garantiert die Interpretation, die auch die Maschine ausführt.“
- Ist: Die Vorschau liest die Parameterdatei von LinuxCNC. Dort steht eine Nullpunktänderung erst nach dem nächsten Befehl. Nach X, Y und Z nullen zeigte die Vorschau X und Y richtig, Z aber bei −1 statt −31 mm. Beendet ein Absturz oder Stromausfall alles in diesem Moment, ist der Wert verloren: Z stand nach dem Neustart wieder auf dem alten Stand (0 statt −20).
- Nachstellen: `s_zero.py`, `s_offs.py`; `ausgaben/zero.txt`, `offs.txt`
- Auswirkung an der Maschine: Die Vorschau täuscht über die Höhe. Nach einem Ausfall fährt das Programm auf eine alte Z-Höhe.
- Empfehlung: Aktuelle Versätze aus dem Status an die Vorschau übergeben. Nach jeder Nullpunktänderung das Schreiben erzwingen und prüfen. Nach dem Start zeigen, welche Nullpunkte gelten, und bestätigen lassen.
- Abnahme: Direkt nach dem Nullen von Z stimmt die Vorschau, und ein sofortiges `kill -9` verliert keinen Wert.

### B-30 Profilwechsel leert Nullpunkte und Werkzeugtabelle
- Stufe: S2 | Aussage: nachgewiesen (L) | Bereich: P9 | Bezug: neu
- Ort: `xoriand/app.py`, `_runtime_directory_for` (Zeile 412 bis 419); `core/tool_table.py`
- Soll: `docs/service/zustandsmaschine.md`: kontrollierte Aktivierung mit Rückfall. Vom Verlust der Daten steht dort nichts.
- Ist: Nullpunkte und Werkzeuge liegen je Profilname in einem eigenen Ordner. Das aktive Profil ist schreibgeschützt, jede Änderung braucht also einen neuen Namen und beginnt mit leeren Daten. Nach einer Kopie mit nur einer geänderten Geschwindigkeit war G54 auf 0/0/0 und die Werkzeugtabelle leer, ohne Hinweis.
- Nachstellen: `s_offs.py`; `ausgaben/offs.txt`
- Auswirkung an der Maschine: Das Programm startet am Maschinennullpunkt statt am Werkstück.
- Empfehlung: Werkzeuge und Nullpunkte je Maschine speichern, nicht je Profilname. Beim Wechsel anzeigen, was übernommen wird.
- Abnahme: Nach Aktivierung einer Kopie sind Werkzeuge und G54 bis G59.3 unverändert oder der Wechsel verlangt eine ausdrückliche Bestätigung.

### B-31 Geänderte Profildatei wirkt nach dem ersten Start nicht
- Stufe: S2 (Konzept: S3) | Aussage: nachgewiesen (L) | Bereich: P9, P12 | Bezug: VB-20
- Ort: `core/profile_manager.py`, `initialize` (Zeile 171 bis 190)
- Soll: `docs/projektbericht.md`: „`profiles/uhpc-mill.toml` ausfüllen“. `--profile` wählt das Profil.
- Ist: Beim ersten Start wird das Profil kopiert. Danach zählt nur noch die Kopie. Eine auf 360 mm verkürzte X-Grenze in derselben Datei und ein anderes `--profile` blieben wirkungslos, LinuxCNC fuhr weiter mit 400. Es gab keinen Hinweis.
- Nachstellen: `s_profilstart.py`; `ausgaben/profilstart.txt`
- Auswirkung an der Maschine: Der Bediener senkt Geschwindigkeit oder Weg, die Maschine fährt mit den alten Werten. Deshalb stufe ich höher ein als das Konzept.
- Empfehlung: Abweichung beim Start erkennen und den Start verweigern oder nachfragen. Aktives Profil mit Name und Änderungsdatum in der Oberfläche zeigen.
- Abnahme: Start mit geänderter Datei bricht mit klarer Meldung ab.

### B-32 Antasten liefert praktisch nie ein Ergebnis
- Stufe: S2 | Aussage: nachgewiesen (L, A, D) | Bereich: P3 | Bezug: neu
- Ort: `core/simulator.py`, `probe_contact` (Zeile 610 bis 642), `_probe_contact_from_hardware` (Zeile 690 bis 694); `core/probe.py`, Zeile 109 bis 147
- Soll: Abnahmekriterien Meilenstein 10.
- Ist: *Simulator:* Die Suchfahrt wird nur gerechnet, die Achse bewegt sich nicht. Der zweite, feine Schritt sucht deshalb vom Ausgangspunkt nur 4 mm weit. Ab 20 mm Startlage und 50 mm Auslösepunkt kam „kein Kontakt“. *Mesa-Weg:* Selbst mit richtiger Richtung scheitert der zweite Schritt („Probe is already tripped“), weil nicht abgehoben wird (B-01). *Außenecke:* Nach dem Kontakt in X fährt der Taster parallel zur Seite und erreicht die zweite Fläche nie. Der Zyklus taugt nur für Innenecken, das steht nirgends. *Bohrung:* Y wird neben der Wand statt in der Mitte getastet. *Genauigkeit:* Verwendet wird die Position nach dem Abbremsen, nicht die beim Kontakt. Bei 300 mm/min waren das 0,09 mm Unterschied.
- Nachstellen: `e_len.py`, `m_probe.py relativ`, `d_geo.py`; `ausgaben/len.txt`, `mp_r.txt`, `geo.txt`
- Auswirkung an der Maschine: Funktion unbrauchbar. Bei Außenecken fährt der Taster ins Leere oder in Spannmittel.
- Empfehlung: Zyklen neu schreiben: echte Suchfahrt auch im Simulator (Taster im HAL nachbilden, wie `skripte/hm2stub.py`), `probed_position` verwenden, Innen- und Außenecke trennen, Bohrung nach X erst mittig stellen.
- Abnahme: Alle Zyklen laufen gegen einen im HAL nachgebildeten Quader und eine Bohrung, Abweichung höchstens 0,01 mm.

### B-33 Meldungen gehen verloren oder bleiben für alle hängen
- Stufe: S2 | Aussage: nachgewiesen (L, D) | Bereich: P5 | Bezug: neu
- Ort: `api/status_stream.py`, `_publish_events` (Zeile 486 bis 498), `_broadcast` (Zeile 526 bis 533)
- Soll: ADR-0002: Fehler, Werkzeugwechsel und Ergebnisse erreichen alle Oberflächen.
- Ist: (a) Nimmt ein Gerät keine Daten mehr an, etwa ein eingeschlafenes Tablet, warten alle anderen mit. Mit vollem Sendepuffer kam bei der Kiosk-Verbindung nur eine von drei Fehlermeldungen an, die übrigen erst nach Trennen des Geräts. Der Status lief weiter, es fällt also nicht auf. (b) Eine einzige nicht schemakonforme Meldung beendet die Verteilung für immer. (c) Ist niemand verbunden, werden Meldungen abgeholt und verworfen. Auch „joint 2 following error“ ist dann weg, ein Protokoll gibt es nicht (B-50).
- Nachstellen: `s_slow.py haengt` (mit Gegenprobe), `d_fakes.py`; `ausgaben/slow.txt`, `d_fakes.txt`
- Auswirkung an der Maschine: Der Bediener erfährt nicht, warum die Maschine steht, und sieht keine Aufforderung zum Werkzeugwechsel.
- Empfehlung: Je Client eine eigene begrenzte Warteschlange, bei Überlauf trennen. WebSocket-Heartbeat einschalten. Meldungen im Service speichern und neuen Verbindungen die letzten nachliefern.
- Abnahme: Ein blockierter Client verzögert andere um höchstens 0,5 s. Eine ungültige Meldung beendet nichts. Meldungen ohne Client sind nach dem Verbinden sichtbar.

### B-34 Ein unsinniger Umrichterwert legt die Oberfläche lahm
- Stufe: S2 | Aussage: nachgewiesen (D) | Bereich: P5, P10 | Bezug: neu
- Ort: `core/modbus.py`, `poll_once` und `_record_success` (Zeile 198 bis 284); `docs/api/status.schema.json` (`drive_fault.code` mindestens 0)
- Soll: ADR-0016: Ein fehlerhaftes Modbus-Kabel beeinträchtigt die Bedienung nicht.
- Ist: Fehlercode −1 (Register als `int16` eingetragen): Alle Verbindungen werden getrennt, neue sofort wieder, und die Ereignisverteilung endet dauerhaft. Drehzahl „keine Zahl“ (`float32`): Die Anzeige friert ein wie bei B-10. Fehlerregister „keine Zahl“: Die Abfrage stirbt, die Oberfläche zeigt dauerhaft 12 000 U/min als aktuell.
- Nachstellen: `d_fakes.py`; `ausgaben/d_fakes.txt`
- Auswirkung an der Maschine: Ein falsch eingetragener Datentyp oder gestörtes Kabel nimmt dem Bediener Anzeige und Stopp-Knopf.
- Empfehlung: Messwerte vor der Übernahme prüfen und unplausible als veraltet kennzeichnen. Abfrageschleife gegen jede Ausnahme absichern.
- Abnahme: Für alle Datentypen alle Grenzwerte einspeisen: Anzeige und Ereignisse laufen weiter.

### B-35 LAN-Freigabe: PIN und Rollen schützen kaum
- Stufe: S2 | Aussage: nachgewiesen (L) | Bereich: P6 | Bezug: VB-18
- Ort: `api/access.py`, `initial_role` (Zeile 70 bis 83), `authenticate` (Zeile 85 bis 103)
- Soll: ADR-0021: Rollen, gebremste Fehlversuche.
- Ist: (a) Die Bremse verzögert nur die Antwort. Wer nicht wartet und neue Verbindungen öffnet, schaffte 11 Versuche je Sekunde. Vierstellige PINs sind so in höchstens 15 Minuten durch. (b) Beide Rollen benutzen dieselbe PIN, der Client wählt selbst. Ein Beobachter wurde mit derselben PIN Bediener. (c) Während der Versuche antwortete der Kiosk bis zu 1,0 s später. (d) Neu: Steht ein Proxy für Verschlüsselung auf demselben Rechner, wie es die Anleitung nahelegt, gilt jedes LAN-Gerät als lokal und erhält ohne PIN alle Rechte. (e) PIN und Schlüssel gehen unverschlüsselt durchs Netz.
- Nachstellen: `s_lan.py`, `s_proxy.py`; `ausgaben/lan.txt`, `proxy.txt`
- Auswirkung an der Maschine: Jeder im Netz kann nach kurzer Zeit fahren.
- Empfehlung: Getrennte Geheimnisse je Rolle, Sperre je Gegenstelle und insgesamt, PIN-Prüfung außerhalb der Hauptschleife, mindestens acht Zeichen. „Lokal“ nicht aus der Adresse ableiten. Bis dahin LAN-Freigabe nicht nutzen.
- Abnahme: Nach fünf Fehlversuchen insgesamt 60 s Sperre, unabhängig von der Zahl der Verbindungen. Beobachter-PIN ergibt nie die Rolle Bedienen.

### B-36 Laufendes Programm lässt sich löschen
- Stufe: S2 | Aussage: nachgewiesen (L) | Bereich: P6 | Bezug: VB-16
- Ort: `api/status_stream.py`, `_delete_program` (Zeile 781 bis 792)
- Soll: ADR-0020: Die laufende Datei ist geschützt.
- Ist: Beim Speichern gibt es eine Sperre, beim Löschen nicht (Antwort 204 im Lauf). Durch die falsche Laufanzeige (B-14) lässt sich auch die Speichersperre umgehen (Antwort 201).
- Nachstellen: `s_put.py`; `ausgaben/put.txt`
- Auswirkung an der Maschine: Der laufende Schnitt ging im Versuch zu Ende, das Programm ist danach aber verloren.
- Empfehlung: Dieselbe Sperre wie beim Speichern. LinuxCNC eine eigene, unveränderliche Kopie der Laufdatei geben.
- Abnahme: Löschen und Ersetzen liefern vom Start bis zum Stillstand 409.

### B-37 Profile und G-Code können Befehle und Dateien einschleusen
- Stufe: S2 | Aussage: nachgewiesen (L), Weg zu Systemrechten begründet | Bereich: P6 | Bezug: VB-19
- Ort: `docs/api/profile.schema.json` (`custom_hal`); `core/simulator.py`, `mdi_execute`; `deploy/install.sh` (Zeile 154), `deploy/update.sh`
- Soll: ADR-0017: Der Dienst läuft ohne besondere Rechte.
- Ist: (a) `custom_hal` mit `loadusr -w cp …` wurde über die API gespeichert und bei der Aktivierung ausgeführt. (b) Neu: Die G-Code-Kommentare `(LOGOPEN,Pfad)` und `(LOG,Text)` schreiben beliebige Dateien des Dienstbenutzers. (c) `install.sh` übergibt das ganze Repository dem Dienstbenutzer, `update.sh` wird daraus als root gestartet. Wer als Dienstbenutzer schreiben kann, bekommt beim nächsten Update Systemrechte. Zusammen mit B-19 reicht dafür eine Webseite. Die Vorschau führt `LOGOPEN` nicht aus, eigene `M100`-Befehle sind nicht erreichbar.
- Nachstellen: `s_akt.py hal`, `s_sec.py`; `ausgaben/hal.txt`, `sec.txt`
- Auswirkung an der Maschine: Übernahme des Steuerungsrechners.
- Empfehlung: `custom_hal` nur über eine Datei zulassen, die root gehört. `LOGOPEN` und `LOGAPPEND` in Programmen und MDI ablehnen. Repository root geben, nur Laufzeitordner dem Dienst.
- Abnahme: Aktivierung eines Profils mit `custom_hal` über HTTP wird abgelehnt. MDI mit `LOGOPEN` ebenso.

### B-38 Vorschau eines Endlosprogramms füllt den Speicher
- Stufe: S2 | Aussage: nachgewiesen (L) | Bereich: P6, P8 | Bezug: neu
- Ort: `core/preview.py`, `render_with_context` (Zeile 218 bis 260), `check_abort` (Zeile 545)
- Soll: Vorschau als Beiwerk, das den Betrieb nicht stört.
- Ist: Ein Programm mit Endlosschleife ist gültig, etwa zum Warmlaufen. Die Vorschau endet dann nie: Der Speicher wuchs in 18 s von 50 auf 618 MiB, alle späteren Vorschauen warten hinter ihr, und der Dienst ließ sich nicht mehr regulär beenden. Dasselbe erreicht man mit winziger Bogentoleranz. Die Oberfläche fordert die Vorschau beim Öffnen von „Ausführen“ selbst an.
- Nachstellen: `s_loop.py endlos`, `boegen`; `ausgaben/loop.txt`, `loop_b.txt`
- Auswirkung an der Maschine: Nach einigen Minuten beendet das Betriebssystem den Dienst, möglicherweise mitten im Schnitt.
- Empfehlung: Eigener Prozess mit Grenzen für Zeit, Speicher und Punktzahl. Kleinste zulässige Toleranz festlegen. Abgebrochene Vorschau als „zu groß oder endlos“ melden.
- Abnahme: Endlosprogramm: Meldung nach höchstens 20 s, Speicher bleibt unter 500 MiB, danach funktioniert die nächste Vorschau.

### B-39 Expertenmodus verwirft Eingaben
- Stufe: S2 | Aussage: nachgewiesen (B) | Bereich: P9 | Bezug: neu
- Ort: `ui/src/views/configuration-view.tsx`, `saveDraft` (Zeile 109 bis 127)
- Soll: ADR-0007: direkte Profilbearbeitung im Expertenmodus.
- Ist: Beim Speichern schreibt die Ansicht Maschinenname, Steuerungstyp, Karte und IP aus den Feldern des Assistenten über den eingegebenen Text. Aus `type = "mesa"`, `ip = "192.168.1.122"` wurde ohne Hinweis wieder `type = "sim"` ohne IP. Nebenbei verschwinden dabei `# TODO`-Vermerke in diesen Zeilen.
- Nachstellen: `browser/fallen.js b`; `ausgaben/browser_fallen_b.txt`
- Auswirkung an der Maschine: Der Bediener aktiviert ein anderes Profil, als er geschrieben hat. Mit falscher IP spricht der Dienst die falsche Karte an.
- Empfehlung: Im Expertenmodus den Text unverändert speichern. Der Assistent liest seine Felder aus dem Text.
- Abnahme: Browsertest: Eingegebener und gespeicherter Text sind Zeichen für Zeichen gleich.

### B-40 Programmeditor überschreibt ohne Rückfrage
- Stufe: S2 | Aussage: nachgewiesen (B) | Bereich: P8 | Bezug: neu
- Ort: `ui/src/views/program-view.tsx`, `beginEditing` (Zeile 125), `checkDraft` (Zeile 157), `saveDraft`
- Soll: ADR-0020: Arbeitskopie schützt vor Verlust.
- Ist: (a) „Bearbeiten“ des geladenen Programms legt die Arbeitskopie jedes Mal neu an und überschreibt eine frühere samt gespeicherter Arbeit. (b) „Prüfen“ speichert zuerst unter dem eingetragenen Namen. Mit dem Namen eines anderen Programms war dessen Inhalt weg. (c) „Speichern unter“ fragt ebenfalls nicht. (d) Ein Wechsel der Ansicht verwirft ungespeicherten Text ohne Warnung. Einen Verbindungsabbruch übersteht er dagegen.
- Nachstellen: `browser/fallen.js b`, `browser/editor.js`; `ausgaben/browser_fallen_b.txt`, `browser_editor.txt`
- Auswirkung an der Maschine: Datenverlust. Ein anderes Programm enthält plötzlich fremden Code und wird beim nächsten Start gefahren.
- Empfehlung: Vor jedem Überschreiben fragen. Prüfen ohne Speichern anbieten. Vorhandene Arbeitskopie öffnen statt ersetzen.
- Abnahme: Browsertest: Beide Fälle lassen die vorhandenen Dateien unverändert.

### B-41 Werkzeuglänge kann als 0 übernommen werden
- Stufe: S2 | Aussage: nachgewiesen (B), Teil zu `G43` begründet | Bereich: P3, P11 | Bezug: neu
- Ort: `ui/src/views/tools-view.tsx`, Zeile 190 bis 203
- Soll: „Aktuelle Z-Position als Länge übernehmen“.
- Ist: Fällt die Verbindung weg, während der Dialog offen ist, springt der angebotene Wert von −23,4 auf 0 mm und lässt sich übernehmen. Außerdem nimmt die Funktion die Arbeitsposition: Bei aktiver Längenkorrektur ist die Werkzeuglänge darin schon abgezogen, das Ergebnis ist falsch. Eine Warnung gibt es nicht.
- Nachstellen: `browser/laenge.js`; `ausgaben/browser_laenge.txt`
- Auswirkung an der Maschine: Falsche Länge in der Tabelle, Werkzeug fährt zu tief.
- Empfehlung: Wert vom Service berechnen lassen. Ohne Verbindung oder bei aktiver Korrektur sperren.
- Abnahme: Browsertest: Ohne Status ist der Knopf gesperrt.

### B-42 Werkzeugwechsel-Dialog verschwindet nach fünf Meldungen
- Stufe: S2 | Aussage: nachgewiesen (B) | Bereich: P5, P11 | Bezug: neu
- Ort: `ui/src/state/machine-store.ts`, Zeile 92
- Soll: `docs/api/README.md`: Der offene Wechsel bleibt sichtbar, bis er quittiert ist.
- Ist: Die Oberfläche merkt sich nur die letzten fünf Meldungen. Nach fünf weiteren war der Dialog weg, der Wechsel aber noch offen. Aus demselben Grund zeigt das „Fehlerprotokoll“ höchstens fünf Einträge.
- Nachstellen: `browser/fallen.js a`; `ausgaben/browser_fallen_a.txt`
- Auswirkung an der Maschine: Die Maschine wartet, ohne dass jemand weiß, worauf.
- Empfehlung: Offene Quittungen getrennt führen, am besten als Teil des Status.
- Abnahme: 100 Meldungen nach dem Wechsel: Dialog bleibt.

### B-43 Tastatur und Referenzfahrt ohne Rückfrage lösen Bewegung aus
- Stufe: S2 | Aussage: nachgewiesen (B) | Bereich: P11 | Bezug: neu
- Ort: `ui/src/views/setup-view.tsx`, Zeile 72 und 123 bis 142; `ui/src/components/confirm-dialog.tsx`, Zeile 25
- Soll: `docs/ui/bildschirmstruktur.md`: Start und Referenzfahrt nur mit ausdrücklicher Bestätigung. `tastenkuerzel.md`: keine Kürzel bei offenem Dialog.
- Ist: (a) „Alle Achsen referenzieren“ fährt sofort los. (b) Bei offenem Antastdialog lösen Pfeil- und Bildtasten weiter Bewegung aus, „Bild ab“ fuhr Z nach unten. (c) Der Startdialog wählt „Programm starten“ vor. Wer Enter auf „Start“ 0,4 s hält, öffnet ihn und bestätigt ihn im selben Zug.
- Nachstellen: `browser/fallen.js c`, `browser/ablauf.js`; `ausgaben/browser_fallen_c.txt`, `browser_ablauf.txt`
- Auswirkung an der Maschine: Ungewollte Fahrt mit dem Taster am Werkstück oder ungewollter Programmstart.
- Empfehlung: Rückfrage vor der Referenzfahrt. Kürzel bei jedem offenen Dialog aus. Vorauswahl auf „Abbrechen“, Tastenwiederholung ignorieren.
- Abnahme: Browsertests für alle drei Fälle.

### B-44 Großes Programm legt die Oberfläche lahm
- Stufe: S2 | Aussage: nachgewiesen (B) | Bereich: P8, P11 | Bezug: neu
- Ort: `ui/src/views/program-view.tsx`, `ProgramSource` (Zeile 314 bis 338)
- Soll: Programme bis 1 MiB sind erlaubt.
- Ist: Ein Programm mit 807 KiB (52 000 Zeilen) brauchte 22 bis 24 s bis zur Anzeige, erzeugte 260 000 Seitenelemente, danach reagierte der Browser über eine Minute nicht. Die Vorschau rechnete 12,7 s, blockierte den Service aber nicht. Gemessen ohne Grafikkarte auf vier Prozessorkernen.
- Nachstellen: `browser/ausfall.js`, `s_loop.py gross`; `ausgaben/browser_ausfall.txt`, `loop_g.txt`
- Auswirkung an der Maschine: Während die Seite hängt, ist kein Knopf bedienbar, auch nicht Stopp.
- Empfehlung: Nur sichtbare Zeilen zeichnen.
- Abnahme: 1 MiB erscheint in unter 1 s, Knöpfe reagieren in unter 0,1 s.

### B-45 Inbetriebnahme-Checkliste ist nicht durchführbar
- Stufe: S2 | Aussage: nachgewiesen (A, D) | Bereich: P4 | Bezug: neu
- Ort: `docs/service/hardware-inbetriebnahme.md`; `core/state_machine.py`, Zeile 85 bis 97; `ui/src/views/setup-view.tsx`, Zeile 36
- Soll: Checkliste: erst jede Achse mit niedrigstem Vorschub kurz verfahren und die Richtung prüfen, dann referenzieren.
- Ist: (a) Joggen ist erst nach der Referenzfahrt erlaubt (`not_homed`). Die allererste Bewegung ist damit die Referenzfahrt mit ungeprüfter Richtung und ausgeschalteten Endschaltern (B-08). (b) Die Oberfläche joggt fest mit 500 mm/min. Die UHPC-Vorlage begrenzt auf 100 mm/min, dann wird jeder Jog abgelehnt. (c) Auch der Richtungstest des Assistenten setzt die Referenzfahrt voraus und bewegt 0,01 mm, das sieht niemand. (d) Es fehlen: Absinken der Z-Achse, Drahtbruchprobe, Kontrolle der Skalierung mit Messuhr, erster Lauf mit abgekuppelten Motoren, Verhalten der Achsen beim Auslösen des Not-Aus.
- Nachstellen: `m_home.py normal`, `d_profil.py`; `ausgaben/mh_n.txt`, `dprof.txt`
- Auswirkung an der Maschine: Wer der Liste folgt, kommt nicht weiter und lässt den sichersten Schritt aus.
- Empfehlung: Einrichtbetrieb vorsehen: langsamer Jog einzelner Gelenke ohne Referenz, begrenzt auf kleine Wege und wenige mm/s. Jog-Geschwindigkeit einstellbar machen. Checkliste neu schreiben, Entwurf in Abschnitt 8.6.
- Abnahme: Eine Person ohne Codekenntnis arbeitet die Liste am Simulator mit Attrappe vollständig ab.

### B-46 Drahtbruch an Not-Aus- und Endschaltern bleibt unbemerkt
- Stufe: S2 | Aussage: nachgewiesen (A) | Bereich: P4 | Bezug: neu
- Ort: `docs/api/profile.schema.json` (`input_signal`); `config/profile.py`; `service/tests/fixtures/mesa-7i95.toml`
- Soll: Sicherheitsrelevante Eingänge als Öffner, stromlos heißt Störung.
- Ist: Das Profil kennt nur `invert` und erklärt nicht, welche Einstellung sicher ist. Im einzigen vollständigen Mesa-Beispiel gilt der stromlose Not-Aus-Eingang als „frei“: Die Maschine ließ sich einschalten, mit Strom meldete sie Not-Aus. Ein gerissener Draht bleibt so unbemerkt. Bei den Endschaltern des Beispiels ist Y sicher verdrahtet, X und Z nicht. Eine Warnung gibt es nicht.
- Nachstellen: `m_misc.py`; `ausgaben/mmisc.txt`
- Auswirkung an der Maschine: Der Not-Aus selbst bleibt Hardware. Die Steuerung merkt aber nicht, dass er gedrückt ist, und Endschalter fallen still aus.
- Empfehlung: Im Profil „Öffner“ oder „Schließer“ statt `invert`. Schließer für Not-Aus ablehnen, bei Endschaltern warnen. Beispiel berichtigen.
- Abnahme: Profil mit Schließer am Not-Aus wird abgewiesen. Attrappentest „alle Eingänge stromlos“ ergibt Not-Aus.

### B-47 Update kann eine laufende Bewegung abbrechen
- Stufe: S2 | Aussage: begründet, falscher Zustand nachgewiesen (L) | Bereich: P12 | Bezug: neu
- Ort: `deploy/update.sh`, Zeile 29 bis 57
- Soll: ADR-0017: Update nur im sicheren Leerlauf.
- Ist: Geprüft wird einmal am Anfang und nur der Programmzustand, nicht Jog, Referenzfahrt, MDI oder Antasten. Während eines fahrenden Programms kann dort „loaded“ stehen (B-14, gemessen). Bis zum Neustart vergehen Minuten für Bau und Installation, in denen ein LAN-Bediener ein Programm starten kann. Scheitert der Bau der Oberfläche, liegt neuer Servicecode auf der Platte und wird beim nächsten Neustart mit alter Oberfläche gestartet. Einen Weg zurück beschreibt die Anleitung nicht.
- Nachstellen: Code; Zustand: `ausgaben/put.txt`
- Auswirkung an der Maschine: Abbruch mitten in der Bewegung.
- Empfehlung: Maschine muss aus sein, Prüfung unmittelbar vor dem Neustart wiederholen, Bedienung vorher sperren. Neue Version in eigenem Ordner bauen und umschalten, alte behalten.
- Abnahme: Update bei eingeschalteter Maschine wird verweigert. Abgebrochener Bau lässt die alte Version unverändert lauffähig.

### 3.4 Stufe S3: Mittel

### B-48 `update.sh` scheitert immer an Git
- Stufe: S3 | Aussage: nachgewiesen (D) | Bereich: P12 | Bezug: VB-17
- Ort: `deploy/update.sh`, Zeile 51
- Soll: `docs/service/kiosk-betrieb.md`, Abschnitt Update.
- Ist: `git pull` läuft als root in einem Ordner des Dienstbenutzers: „fatal: detected dubious ownership“. Danach startet nur der Kiosk wieder.
- Nachstellen: `ausgaben/installation.txt`
- Auswirkung an der Maschine: keine, aber Fehlerbehebungen kommen nicht an.
- Empfehlung: Nicht mit `safe.directory` umgehen, das öffnet den Weg aus B-37. Repository root geben.
- Abnahme: Update in einer Wegwerf-Maschine gelingt zweimal hintereinander.

### B-49 Installation nach Anleitung gelingt nicht
- Stufe: S3 | Aussage: nachgewiesen (D) bis auf die mit „Verdacht“ markierten Punkte | Bereich: P12 | Bezug: VB-21
- Ort: `docs/service/kiosk-betrieb.md`; `deploy/install.sh` (Zeile 143); `deploy/kiosk-session.sh` (Zeile 15); `deploy/systemd/xorian-kiosk.service` (Zeile 16)
- Soll: Installation auf Ubuntu 24.04 mit einem Befehl.
- Ist: Ubuntu 24.04 hat kein LinuxCNC-Paket. Ubuntu 26.04 hat eines, aber im Paketarchiv keine X11-Sitzung des Standard-Desktops mehr (`ubuntu-xorg`, `gnome-xorg`), auf der der Kiosk aufbaut. Keine der beiden Versionen erfüllt also beide Voraussetzungen. Außerdem: Das LinuxCNC-Paket legt keine Gruppe `realtime` an, `install.sh` bricht deshalb ab. `unclutter` aus Ubuntu kennt die verwendeten Optionen nicht, der Mauszeiger bleibt sichtbar. Chromium gibt es nur als Snap. *Verdacht:* Das Snap darf nicht in `/var/lib/xoriancnc/chromium` schreiben, und GDM legt die X11-Berechtigung nicht unter `/home/xorian/.Xauthority` ab. Beides verhinderte den Kiosk-Start; zu klären auf einer Maschine mit GDM.
- Nachstellen: `ausgaben/installation.txt`
- Auswirkung an der Maschine: keine.
- Empfehlung: Zielplattform neu festlegen (ADR-0017 anpassen). Naheliegend: Ubuntu 26.04 mit einem schlanken Wayland-Kiosk ohne GNOME. Debian 13 wäre eine Alternative, die habe ich nicht geprüft. Voraussetzungen im Skript installieren statt nur prüfen.
- Abnahme: Installation in einer frischen virtuellen Maschine ohne Zusatzwissen, Kiosk erscheint nach Neustart.

### B-50 Der Dienst schreibt kein Protokoll
- Stufe: S3 | Aussage: nachgewiesen (Code) | Bereich: P1, P12 | Bezug: neu
- Ort: gesamter Service (kein Aufruf von `logging`); `core/simulator.py`, Zeile 258 bis 264 (Ausgaben von LinuxCNC nach `DEVNULL`); `core/commands.py`, Zeile 281
- Soll: `docs/service/kiosk-betrieb.md`: Diagnose mit `journalctl`.
- Ist: Kein Kommando, kein Fehler, kein Zustandswechsel wird aufgezeichnet. Ausnahmen werden zu `internal_error` ohne Ursache. Startet LinuxCNC nicht, steht der Grund nur in der verworfenen Ausgabe.
- Nachstellen: `grep -rn logging service/src`; Vergleich `ausgaben/ml_h.txt` (Grund) mit der Meldung des Dienstes („exited during startup with exit code 1“)
- Auswirkung an der Maschine: Nach einem Vorfall lässt sich nicht klären, was geschah.
- Empfehlung: Kommandos mit Ergebnis, Zustandswechsel, Meldungen und Ausnahmen protokollieren. LinuxCNC-Ausgabe ins Journal leiten.
- Abnahme: Jedes abgelehnte und jedes gescheiterte Kommando ist mit Zeit, Client und Ursache im Journal.

### B-51 Not-Aus und veraltete Werte fallen nicht auf
- Stufe: S3 | Aussage: nachgewiesen (B) | Bereich: P11 | Bezug: neu
- Ort: `ui/src/components/status-bar.tsx`; `ui/src/styles/global.css`, Zeile 177 bis 189; `ui/src/views/diagnostics-view.tsx`
- Soll: Zustände auf Entfernung erkennbar; Codekommentar: Die Frische der Messwerte „darf nie verborgen werden“.
- Ist: „Not-Aus aktiv“ steht in derselben kleinen weißen Schrift wie „Maschine ein“. Am auffälligsten ist das grüne „Verbunden“ (Bild `01-not-aus.jpg`). Drehzahl und Referenzstatus werden abgeschnitten, der Zusatz „veraltet“ ist nie zu sehen. In der Diagnose leuchtet „Not-Aus-Rückmeldung“ grün, wenn der Not-Aus *nicht* gedrückt ist, und ausgelöste Endschalter leuchten ebenfalls grün. Bei getrennter Verbindung steht dort „Die Maschine kann weiterhin über ihre Hardware bedient werden“, ein Handrad gibt es aber nicht.
- Nachstellen: `browser/fallen.js a`; Bilder `01`, `08`, `12`
- Auswirkung an der Maschine: Der Zustand ist aus zwei Metern nicht zu erkennen.
- Empfehlung: Großes Zustandsfeld mit Farbe, Symbol und Wort: Not-Aus, aus, bereit, läuft, wartet, Störung. Messwerte ohne Abschneiden. Diagnose mit „ausgelöst“ und „frei“ statt „aktiv“.
- Abnahme: Drei Personen erkennen in einem Bild aus zwei Metern den Zustand richtig, auch in Graustufen.

### B-52 Profilprüfung lässt Unsinn durch
- Stufe: S3 | Aussage: nachgewiesen (D, L) | Bereich: P9 | Bezug: neu
- Ort: `config/profile.py`, `_validate_semantics` (Zeile 420 bis 469)
- Soll: Nur sinnvolle Profile starten.
- Ist: Angenommen wurden: Z referenziert nach unten, Z referenziert zuletzt, 10⁹ mm/min, 5000 mm Probelauf-Anhebung bei 120 mm Weg, 100 000 mm/min Antastvorschub, Skalierung 0,0001, Schrittkanal 31, GPIO 200, Achse ohne Referenzschalter, `8.8.8.8` als Karten-IP. Bei Referenzfolgen mit Lücken (5, 6, 3) nimmt der Service die Referenzfahrt an, und es passiert ohne Meldung nichts. Bei 2, 2, 0 referenziert nur Z.
- Nachstellen: `d_profil.py`, `e_seq.py`; `ausgaben/dprof.txt`, `seq1.txt`, `seq2.txt`
- Auswirkung an der Maschine: Tippfehler kommen bis an die Antriebe.
- Empfehlung: Grenzwerte je Karte, lückenlose Folge ab 0, Z zuerst und nach oben, Vorschübe höchstens so groß wie die Achsgeschwindigkeit, Rechenprobe der Schrittfrequenz. Ungewöhnliches als Warnung mit Bestätigung.
- Abnahme: Jeder genannte Wert wird abgewiesen oder verlangt eine Bestätigung.

### B-53 Assistent führt nicht zu einem lauffähigen Mesa-Profil
- Stufe: S3 | Aussage: begründet | Bereich: P9 | Bezug: neu
- Ort: `ui/src/views/configuration-view.tsx`
- Soll: `README.md`: „geführter Einrichtungsassistent“. ADR-0007: Verfahrwege, Pins, Skalierung, Endschalter und Spindel werden Schritt für Schritt eingegeben.
- Ist: Eingeben lassen sich nur Name, Steuerungstyp, Karte und IP. Achsen, Endschalter und Spindel bestehen aus je einem Kästchen „wurde geprüft“. Alles andere bleibt TOML von Hand. Beim aktiven Profil lässt sich „Weiter“ nicht benutzen, weil es schreibgeschützt ist. Der Richtungstest fährt 0,01 mm nur in X und lässt den Vorschub danach auf 10 % stehen.
- Nachstellen: Code
- Auswirkung an der Maschine: Ein ungeprüftes Häkchen ersetzt die Prüfung.
- Empfehlung: Felder für alle Pflichtwerte mit Einheit und Skizze, Live-Prüfung je Schalter, Richtungstest je Achse mit sichtbarem Weg. Bis dahin Umfang in der Anleitung ehrlich beschreiben.
- Abnahme: Ein Mesa-Profil entsteht vollständig ohne Expertenmodus und wird vom Service als gültig erkannt.

### B-54 Kartenerkennung meldet immer „nicht erreichbar“
- Stufe: S3 | Aussage: nachgewiesen (D) | Bereich: P4 | Bezug: VB-14
- Ort: `core/profile_manager.py`, `_mesa_tcp_reachable` (Zeile 495 bis 501)
- Soll: ADR-0018: vorsichtige Auskunft über Erreichbarkeit.
- Ist: Der Service versucht TCP auf Port 27181, die Karten sprechen dort UDP (`hm2_eth.c`, Zeile 451 und 671). Ein Gegenüber, das nur auf UDP hört, galt als nicht erreichbar.
- Nachstellen: `d_rest.py`; `ausgaben/rest.txt`
- Auswirkung an der Maschine: Fehlersuche an der falschen Stelle.
- Empfehlung: Kartennamen per UDP lesen, wie LinuxCNC es tut.
- Abnahme: Nachgebildete Karte wird mit Namen erkannt.

### B-55 Aktivierung blockiert lange und meldet Falsches
- Stufe: S3 | Aussage: nachgewiesen (L) | Bereich: P9 | Bezug: neu
- Ort: `xoriand/app.py`, `activate_profile` (Zeile 322 bis 383)
- Soll: ADR-0018: Rückfall, ehrliche Antwort.
- Ist: Startet das neue Profil nicht, antwortet der Service 15 bis 16 s auf nichts. Danach greift der Rückfall, das funktioniert. Scheitert auch er, meldet die Schnittstelle trotzdem „das vorherige Profil wurde wiederhergestellt“, die Oberfläche zeigt nach dem Feld `rollback` immerhin den richtigen Text. Der Dienst läuft dann ohne LinuxCNC weiter, systemd greift nicht ein.
- Nachstellen: `s_akt.py fehlstart`, `doppelt`; `ausgaben/akt1.txt`, `akt2.txt`
- Auswirkung an der Maschine: keine Bewegung möglich, Ursache unklar.
- Empfehlung: Start nebenläufig, Text passend zum Ergebnis, bei doppeltem Fehlschlag Dienst mit Fehlercode beenden.
- Abnahme: Beide Fälle liefern zutreffende Texte, Health antwortet durchgehend.

### B-56 Alte Antastergebnisse bleiben unbegrenzt gültig
- Stufe: S3 | Aussage: nachgewiesen (D) | Bereich: P3 | Bezug: neu
- Ort: `core/commands.py`, `_probe_results` (Zeile 243, 735), `_apply_probe_result` (Zeile 755)
- Soll: Übernahme des eben gemessenen Ergebnisses.
- Ist: Ein Ergebnis ließ sich nach Aus- und Einschalten und neuer Referenzfahrt noch übernehmen, auch von einem anderen Client. Die Oberfläche bietet das nicht an, die Schnittstelle erlaubt es.
- Nachstellen: `d_rest.py`; `ausgaben/rest.txt`
- Auswirkung an der Maschine: Nullpunkt aus einer früheren Aufspannung.
- Empfehlung: Ergebnis verfällt bei Ausschalten, Referenzfahrt, Nullpunktwechsel und nach zehn Minuten.
- Abnahme: Übernahme danach liefert `not_found`.

### B-57 Sehr kleine Zahlen machen G-Code ungültig
- Stufe: S3 | Aussage: nachgewiesen (L) | Bereich: P3 | Bezug: neu
- Ort: `core/simulator.py`, `_number_text` (Zeile 1354)
- Soll: Jede übernommene Zahl kommt an.
- Ist: Werte unter 0,0001 werden in Exponentialschreibweise geschrieben (`X1.42e-14`). LinuxCNC lehnt die ganze Zeile ab, auch Y blieb unverändert. Der Service meldete „angenommen“ und löschte das Ergebnis. Selten, tritt nahe am Maschinennullpunkt auf.
- Nachstellen: `e_soft.py`; `ausgaben/soft.txt`
- Auswirkung an der Maschine: Nullpunkt wird nicht gesetzt, der Bediener glaubt es aber.
- Empfehlung: Feste Schreibweise mit sechs Nachkommastellen für G-Code.
- Abnahme: Werte von 10⁻¹⁵ bis 10⁶ ergeben gültige Zeilen.

### B-58 Mitgelieferte Schemata sind unvollständig
- Stufe: S3 | Aussage: nachgewiesen (D) | Bereich: P7 | Bezug: neu (Hinweis im Konzept)
- Ort: `api/contracts/` (es fehlen `access`, `health`, `profile-management`)
- Soll: Paket funktioniert auch ohne Repository daneben.
- Ist: In der beschriebenen Installation fällt es nicht auf, weil der Service die Schemata im Repository findet. Außerhalb davon scheitert der erste Health-Abruf (`FileNotFoundError`). Damit wartet der Kiosk vergeblich, LAN-Anmeldung und Profilliste scheitern ebenso.
- Nachstellen: `ausgaben/schemata.txt`
- Auswirkung an der Maschine: keine.
- Empfehlung: Eine Quelle, beim Bauen kopieren. Test, der beide Ordner vergleicht.
- Abnahme: Test schlägt an, sobald ein Schema fehlt oder abweicht.

### B-59 Keine automatische Prüfung (CI)
- Stufe: S3 | Aussage: nachgewiesen (D) | Bereich: P13 | Bezug: VB-22
- Ort: Repository (kein `.github/`)
- Soll: AGENTS.md §5: Der Vertrag wird in CI geprüft.
- Ist: Es gibt keine. Übersprungene Tests gelten als Erfolg: Ohne LinuxCNC meldet `pytest -m linuxcnc` „4 skipped“ und Exit-Code 0. Pull Request 1 war als Entwurf markiert, weil genau dieser Test fehlte, und wurde trotzdem übernommen.
- Nachstellen: `ausgaben/ci_waechter.txt`
- Auswirkung an der Maschine: Fehler wie B-23 bleiben unbemerkt.
- Empfehlung: Entwurf in Abschnitt 8.5, mit einem Wächter, der übersprungene Tests als Fehler wertet.
- Abnahme: Ein Pull Request mit übersprungenem Integrationstest wird rot und lässt sich nicht zusammenführen. Die Sperre selbst bietet GitHub für private Repositories erst ab dem Tarif Pro (Abschnitt 8.5).

### B-60 Tests übersehen die Hälfte der Fehler und schützen falsche
- Stufe: S3 | Aussage: nachgewiesen (D) | Bereich: P13 | Bezug: VB-23
- Ort: `service/tests/`
- Soll: AGENTS.md §5: sicherheitsrelevante Wege sind getestet.
- Ist: Von 42 absichtlichen Fehlern bemerkte die Testsuite 21. Unbemerkt blieben unter anderem: Abheben fährt ins Werkstück, Referenzfahrt in Gegenrichtung, Spindelsperre im Probelauf offen, Not-Aus als „aus“ angezeigt. Umgekehrt scheitern Tests an drei *richtigen* Korrekturen (Werkzeuglänge, Anhebung, Pinname). Die Stellvertreter bilden ein LinuxCNC nach, das es so nicht gibt (Tabelle in Abschnitt 5, P13).
- Nachstellen: `mutanten.py`; `ausgaben/mutanten.txt`
- Auswirkung an der Maschine: Grüne Tests täuschen Sicherheit vor.
- Empfehlung: Sicherheitswege gegen echtes LinuxCNC testen. Stellvertreter aus einem aufgezeichneten echten Status speisen.
- Abnahme: `mutanten.py` meldet mindestens 38 von 42.

### B-61 Schnellstart und Projektbericht stimmen nicht
- Stufe: S3 | Aussage: nachgewiesen (L) | Bereich: P14 | Bezug: neu
- Ort: `README.md`, Abschnitt Entwicklung; `docs/projektbericht.md`; `docs/service/offene-punkte.md`; `docs/api/README.md`
- Soll: Anleitung führt zum Ziel.
- Ist: Der Schnellstart bricht zuerst mit „UI build missing“ ab, der Bau der Oberfläche wird erst später und für einen anderen Zweck erwähnt. Der Projektbericht nennt den Stand „Simulator-grün“ und die Vorschau „garantiert“. `offene-punkte.md` nennt keinen der 25 bekannten Befunde. Laut API-Beschreibung liefert die Vorschau Werkstückkoordinaten, tatsächlich sind es Maschinenkoordinaten ohne Werkzeuglänge.
- Nachstellen: `ausgaben/schnellstart_ohne_ui.txt`, `pv1.txt`
- Auswirkung an der Maschine: Falsche Erwartung an den Reifegrad.
- Empfehlung: Schnellstart berichtigen, Projektbericht mit Datum und Verweis auf diesen Bericht versehen.
- Abnahme: Eine fremde Person kommt mit dem README ohne Rückfrage zum laufenden Simulator.

### B-62 Fortschritt und Restzeit sind bei Schleifen falsch
- Stufe: S3 | Aussage: nachgewiesen (L) | Bereich: P8 | Bezug: neu
- Ort: `core/commands.py`, `_program_progress` (Zeile 997), `_remaining_seconds` (Zeile 1003)
- Soll: ADR-0020 und Oberfläche: Schätzung der Restzeit.
- Ist: Beide rechnen mit der Zeilennummer. Bei einer zwölffachen Schleife pendelte der Fortschritt zwischen 42 und 58 %, die Restzeit stand 16 s lang bei 5 bis 10 s.
- Nachstellen: `e_single.py`; `ausgaben/single.txt`
- Auswirkung an der Maschine: Der Bediener verschätzt sich, wann er wieder da sein muss.
- Empfehlung: Gefahrenen Weg gegen die Vorschaubahn rechnen oder bei Rücksprüngen „unbekannt“ zeigen.
- Abnahme: Schleifenprogramm: Fortschritt steigt stetig, Abweichung der Restzeit unter 20 %.

### B-63 Neue Werkzeugtabelle kommt gelegentlich nicht an
- Stufe: S3 | Aussage: nachgewiesen (L), Ursache offen | Bereich: P3 | Bezug: neu
- Ort: `core/simulator.py`, `apply_tool_table` (Zeile 808 bis 819)
- Soll: Nach „angenommen“ gilt die neue Tabelle.
- Ist: Wurde die Tabelle unmittelbar nach einer abgelehnten MDI-Zeile geändert, wirkte in 1 von 8 Fällen noch der alte Wert. Mit 20 ms Abstand 0 von 8, ohne vorherigen Fehler 0 von 8. Im Normalfall stimmten Tabelle, Datei und `G43` in drei von drei Runden überein.
- Nachstellen: `e_tt2.py`, `e_tt.py`; `ausgaben/tt2.txt`, `tt.txt`, `len.txt`
- Auswirkung an der Maschine: Sehr selten eine alte Werkzeuglänge.
- Empfehlung: Nach dem Laden die Tabelle aus LinuxCNC zurücklesen und vergleichen.
- Abnahme: 100 Änderungen direkt nach einem Fehler, alle wirksam oder ehrlich abgelehnt.

### 3.5 Stufe S4: Gering

### B-64 23 Meldungen zu Entwicklungsabhängigkeiten
- Stufe: S4 | Aussage: nachgewiesen (D) | Bereich: P6 | Bezug: VB-24
- Ort: `ui/package-lock.json`
- Soll: Keine bekannten Schwachstellen.
- Ist: 2 kritisch (`vite`, `cross-spawn`), 8 hoch, 13 mittel, alle nur beim Entwickeln und Bauen. Im Betrieb 0. Python-Laufzeit ebenfalls 0 (`pip-audit`).
- Nachstellen: `npm audit`, `pip-audit`
- Auswirkung an der Maschine: keine. Den Entwicklungsserver nicht im Netz freigeben.
- Empfehlung: Mit CI regelmäßig aktualisieren.
- Abnahme: `npm audit` ohne kritische und hohe Meldungen.

### B-65 Texte, toter Code, Lizenzhinweise
- Stufe: S4 | Aussage: nachgewiesen (Code) | Bereich: P7, P11, P14 | Bezug: neu
- Ort: mehrere
- Soll: Ein Begriff je Sache, vollständige Texte, gepflegte Nebendateien.
- Ist: Statusfeld „Beschäftigt: Bereit“. Bei 1366 Pixeln Breite ragen die Knöpfe „Absolut“ und „Restweg“ unter das Nachbarfeld (Bild `09`). Für `forbidden` und `profile_invalid` fehlt ein deutscher Text. LinuxCNC-Meldungen erscheinen englisch. „Home“ steht fest im Code. Toter Code: `placeholder-view.tsx`, `_preview_tool_table`, `edge_wcs_value`, `simulated_io`. Zwei Lockfiles, `install.sh` nutzt pnpm, die Prüfung npm. `LICENSE` enthält den GPL-Text nicht. `docs/lizenzen.md` führt `websockets` als Testwerkzeug, es ist aber eine Laufzeitabhängigkeit. `aiohttp` steht unter Apache-2.0, das gilt als nur mit GPL ab Version 3 vereinbar. Bei Weitergabe des Gesamtsystems liefe es praktisch auf GPL-3 hinaus. ADR-0004 verlangt Tastenkürzel für jede Aktion, es gibt sie nur fürs Joggen.
- Nachstellen: Code; `ausgaben/dprof.txt`
- Auswirkung an der Maschine: keine.
- Empfehlung: Gesammelt aufräumen. Lizenzfrage vor einer Weitergabe rechtlich klären.
- Abnahme: Prüfliste abgehakt.

---

## 4. Bekannte Befunde VB-01 bis VB-25

Alle 25 sind **bestätigt**, keiner ist widerlegt oder behoben. Die Spalte
„Nachweis“ zeigt links die Art aus dem Konzept, rechts meine (L, A, B, D wie in
Abschnitt 3, C = nur aus dem Code).

| Nr. | Ergebnis | Stufe Konzept → Prüfer | Nachweis | Befund | Bemerkung |
|---|---|---|---|---|---|
| VB-01 | bestätigt | S2 → S2 | L → L | B-23 | |
| VB-02 | bestätigt | S2 → S2 | L → L | B-24 | |
| VB-03 | bestätigt | S1 → S1 | L → L | B-01 | |
| VB-04 | bestätigt | S1 → S1 | L → A | B-02 | jetzt im echten Mesa-Weg gezeigt |
| VB-05 | bestätigt | S1 → S1 | L → L | B-01 | |
| VB-06 | bestätigt, erweitert | S1 → S1 | L → L | B-15 | zwei weitere Ursachen: Statusfeld gibt es nicht, falscher Wartezustand |
| VB-07 | bestätigt, eingeschränkt | S1 → S1 | L → L, B | B-14 | gilt erst, wenn das Programm fertig eingelesen ist |
| VB-08 | bestätigt, erweitert | S1 → S1 | D → L, B | B-10 | nach Neuladen der Seite gar kein Zugang mehr |
| VB-09 | bestätigt, erweitert | S1 → S1 | D → D | B-12 | auch ein gescheiterter Totmann-Stopp wird nie wiederholt; am echten LinuxCNC ließ er sich nicht auslösen |
| VB-10 | bestätigt, erweitert | S1 → S1 | D → D | B-13 | Ausschalten wartet zusätzlich auf Antastzyklen |
| VB-11 | bestätigt, erweitert | S2 → **S1** und S2 | L → L | B-07, B-27 | führt auch zur weglaufenden Achse |
| VB-12 | bestätigt, erweitert | S2 → S2 | L, C → L, C | B-26 | Pinmodell erreicht die Klemmen beider Karten nicht |
| VB-13 | bestätigt, präzisiert | S1 → S1 | C → C, A | B-21 | mit den Vorgabewerten bricht schon die erste Fahrt ab |
| VB-14 | bestätigt | S3 → S3 | C → D | B-54 | |
| VB-15 | bestätigt, erweitert | S1 → S1 | D → L | B-19 | Achse tatsächlich gefahren, HTTP ebenfalls offen |
| VB-16 | bestätigt | S2 → S2 | D → L | B-36 | |
| VB-17 | bestätigt | S3 → S3 | D → D | B-48 | |
| VB-18 | bestätigt, erweitert | S2 → S2 | C → L | B-35 | gemessen, dazu die Proxy-Falle |
| VB-19 | bestätigt, erweitert | S2 → S2 | C → L | B-37 | Befehl ausgeführt, dazu `LOGOPEN` |
| VB-20 | bestätigt | S3 → **S2** | C → L | B-31 | geänderte Grenzen wirken nicht |
| VB-21 | bestätigt, erweitert | S3 → S3 | D → D | B-49 | auch Ubuntu 26.04 erfüllt die Voraussetzungen nicht |
| VB-22 | bestätigt | S3 → S3 | D → D | B-59 | |
| VB-23 | bestätigt, erweitert | S3 → S3 | L → L, D | B-60 | weitere Tests, die Fehler festschreiben |
| VB-24 | bestätigt | S4 → S4 | D → D | B-64 | |
| VB-25 | bestätigt | S1 → S1 | D → L | B-18 | Kennzeichnung war nie zu sehen |

### Vermutungen, die sich nicht bestätigt haben

Diese Punkte habe ich verdächtigt, geprüft und verworfen:

- *Beenden lässt Prozesse zurück.* Nein, zehn von zehn Zyklen sauber
  (`z10.txt`).
- *Eine kurze Stockung von LinuxCNC (1,2 s) hebelt den Totmann aus.* Nein, Halt
  nach 1,3 s (`j_s.txt`).
- *Die Vorschau eines Endlosprogramms mit Bewegungen legt den Totmann lahm.*
  Nein, Halt nach 1,2 s (`loop.txt`). Betroffen sind nur reine Rechenschleifen.
- *Schnelle Schritte hintereinander überfahren die Softwaregrenze.* Nein
  (`busy.txt`).
- *Joggen, MDI oder Programmstart während der Referenzfahrt sind möglich.*
  Nein, auch nicht bei einer erneuten Referenzfahrt (`homejog.txt`). Nur ein
  zweites Referenzkommando geht durch (B-07).
- *Zwei gleichzeitige Profilaktivierungen starten zwei LinuxCNC.* Nein
  (`akt3.txt`).
- *Schon die Vorschau kann Dateien schreiben.* Nein (`sec.txt`).
- *MDI mit Zeilenumbruch schleust eine zweite Zeile ein.* Nein, LinuxCNC lehnt
  ab (`rest2.txt`).
- *Ein früh programmiertes `T2` löst heute eine falsche Wechselaufforderung
  aus.* Nein, weil gar keine kommt (`t2a.txt`). Nach einer halben Korrektur
  schon (`t2b.txt`).

---

## 5. Abdeckung der Prüfbereiche

Alle Pflichtbereiche sind geprüft. „Offen“ nennt, was ich nicht prüfen konnte.

### P1 Lauffähigkeit (Pflicht): geprüft

- **Zehnmal starten und beenden?** Mit Testkorrektur ja, Beenden dauert etwa
  0,5 s, es bleibt nichts zurück. Im Original gelingt kein Start.
- **Nach einem Absturz von LinuxCNC?** Er wird nicht bemerkt, weder im Betrieb
  noch beim Neustart des Dienstes (B-09).
- **INI vollständig?** Verglichen mit den 14 Beispielen aus `sim/axis`
  (`ini.txt`). Funktional fehlt der Inhalt von `[EMCIO]`. Alles Übrige betrifft
  die LinuxCNC-eigene Bildschirmoberfläche. Für Mesa fehlen zusätzlich die Werte
  aus B-08, B-20 und B-21.
- **Folge von `DEVNULL`?** Der Grund eines Fehlstarts geht verloren (B-50).
- **Manuelle Abläufe aus `docs/tasks/`:** Bedienen und Programmlauf gelingen mit
  Testkorrektur, Werkzeugwechsel, Probelauf und Antasten nicht.
- **Kriterium erfüllt?** Nein. Im Original bestehen 0 von 4 Integrationstests,
  mit Testkorrektur 1 von 4 (Meilenstein 9).
- **Offen:** Echtzeitkernel, Dauerlauf über Stunden.

### P2 Bewegung, Stopp, Zustandsmaschine (Pflicht): geprüft

- **Führen die Stopp-Wege immer zum Stillstand?** Nein: B-03, B-09, B-12, B-13.
  Im ungestörten Betrieb ja.
- **Verbotene Kommandofolgen?** Gefährlich ist das zweite Referenzkommando
  (B-07). Während einer Referenzfahrt werden Jog, MDI und Start abgelehnt,
  während eines Dauer-Jogs zusätzlich Referenzfahrt und Nullen (`homejog.txt`,
  `jogfolge.txt`). Während eines *schrittweisen* Jogs werden Nullen, MDI, Start
  und weitere Schritte angenommen, wirken aber nicht (B-27). MDI direkt nach dem
  Loslassen funktioniert richtig.
- **Zwei Bediener?** Eine fahrende Achse gehört dem, der sie gestartet hat.
  Stoppen darf jeder, das ist richtig so.
- **Beschreibt die Prüftabelle in `zustandsmaschine.md` LinuxCNC?** Nein, sie
  vergleicht den Code mit seiner eigenen Tabelle. Dass „läuft“, „bereit“ und
  „Werkzeugwechsel“ bei LinuxCNC anders aussehen, kann sie nicht zeigen.
- **Wiederanlauf nach Not-Aus?** Erst nach Neustart des Dienstes (B-25), dann
  von Zeile 1. Die Referenz gilt weiter, auch für Z (B-20).
- **Verfahrgrenzen gegen veraltete Positionen?** Ja, der Service rechnet mit der
  Position beim Eintreffen. LinuxCNC hält die Grenze trotzdem ein.
- **Verzögerungen,** alle gemessen:

| Vorgang | Dauer |
|---|---|
| Loslassen bis Stillstand (1500 mm/min) | 0,10 s, höchstens 1,6 mm |
| Verbindung reißt ab | 0,10 s |
| Verbindung hängt, keine Erneuerung mehr | 0,94 s, 22 mm |
| Gewöhnliches Kommando, so lange antwortet der Service auf nichts anderes | 20 bis 95 ms |
| Statusabfrage mit Mesa-Profil | 36 ms in jedem 100-ms-Takt |
| Kommando, wenn LinuxCNC tot ist | 5 s, Ausschalten 15 s |
| Suchfahrt beim Antasten | 7 bis 8 s, laut Code bis 60 s |
| Vorschau mit reiner Rechenschleife | bis 9,8 s je Antwort, ohne Ende |
| Profilaktivierung mit Fehlstart | 15 bis 16 s |

- **Offen:** Verhalten unter Echtzeitkernel und Dauerlast.

### P3 Probelauf, Antasten, Werkzeuge (Pflicht): geprüft

**Welche Umsetzung des Probelaufs wäre sicher?** Drei Varianten, zwei davon am
echten LinuxCNC mit 10 mm Anhebung gefahren. „Ja“ heißt: Der tiefste Punkt lag
10 mm höher.

| Variante | einfach | `G55` | `G53` | `G28` | `G92` | `G43` | Bewertung |
|---|---|---|---|---|---|---|---|
| Nullpunkt um 10 mm versetzen | ja | **nein** | **nein** | ja | **nein** | ja | ungeeignet: versagt bei Programmen mit eigenem Nullpunkt |
| Externer Z-Versatz über HAL (`axis.z.eoffset`) | ja | ja | ja | ja | ja | ja | **empfohlen** für den Neubau |
| Auf die Funktion verzichten | | | | | | | **empfohlen** als Sofortmaßnahme |

Belege: `eoff1.txt` bis `eoff3.txt`, `enul.txt`, `enul2.txt`. Beim externen
Versatz ist dreierlei zu beachten:

1. `OFFSET_AV_RATIO` muss in `[AXIS_Z]` stehen.
2. Erst freigeben, dann zählen. In falscher Reihenfolge lag Z nach jedem Lauf
   10 mm *tiefer* (`eoff_falsche_reihenfolge.txt`). Vor dem Start deshalb den
   Istwert `axis.z.eoffset` prüfen.
3. Höchster Punkt des Programms plus Anhebung muss unter der oberen Z-Grenze
   bleiben, sonst nicht starten.

- **Bleibt die Spindel im Probelauf aus?** An der Attrappe ja, 400 von 400
  Abtastungen, auch beim Start. Der kurze Moment, in dem `mdi_execute` die
  Sperre öffnet, ist nur gefährlich, wenn der Spindelbefehl noch steht (B-22).
  Am Simulator gibt es keine Sperre, dort dreht die Spindel im Probelauf.
- **Position beim Kontakt oder nach dem Abbremsen?** Nach dem Abbremsen (B-32).
- **Vorzeichen, Radius, Länge, `G43`?** X und Y richtig, Z falsch (B-06), Länge
  falsch (B-04), `G43` selbst wirkt richtig.
- **Fährt die Längenmessung zum Messtaster?** Nein (B-05).
- **Ersetzt der simulierte Taster die Suchfahrt?** Ja, durch eine Rechnung.
  Dadurch blieben Richtung, Weg, Abbruch, Abheben und Blockade ungetestet, also
  alles Gefährliche.
- **Stimmen Tabelle, Datei und Vorschau überein?** Ja, bis auf B-63.
- **Offen:** `G38` und Werkzeugwechsel mit externem Versatz, echter Taster.

### P4 Mesa-Generator und Inbetriebnahme (Pflicht): geprüft, nur Struktur und Ladbarkeit

- **HAL ohne `hm2`-Zeilen laden:** scheitert. Mit zwei ergänzten Ladebefehlen
  gelingt es (B-26).
- **Passt das Pinmodell?** Zu keiner der beiden Karten (B-26).
- **Referenzfahrt ohne Schalter:** Die Achse fährt durch den Endschalter (B-08).
- **Kabelbruch:** Wirkung hängt am Feld `invert`, es gibt keine Warnung (B-46).
- **Absinkende Z-Achse:** nicht berücksichtigt (B-20).
- **Checkliste:** nicht durchführbar (B-45), Entwurf in Abschnitt 8.6.
- **Offen:** alles an echter Karte, Firmware und Verdrahtung. Die Attrappe habe
  ich selbst geschrieben, sie beweist nichts über die Hardware.

### P5 Status-Stream und Ausfallverhalten (Pflicht): geprüft

| Ausfall | Was der Bediener sieht | In Ordnung? |
|---|---|---|
| Service beendet | „Verbindung unterbrochen“, Positionen „—“ | ja |
| LinuxCNC abgestürzt | alles normal, Position eingefroren | **nein**, B-09 |
| Fehler in einer Statusabfrage | alles normal, Position eingefroren | **nein**, B-10 |
| Status verletzt das Schema | Verbindung wird getrennt, jede neue ebenso | **nein**, B-34 |
| Netz weg, ohne dass die Verbindung schließt | eingefroren ohne Hinweis, der Jog stoppt aber | **nein**, B-10 |
| Browser-Tab versteckt, Fokus verloren oder Tab geschlossen | Jog stoppt sofort (`browser_tab.txt`, Verstecken und Fokusverlust nachgestellt) | ja |
| Ein anderes Gerät nimmt nichts mehr an | Meldungen fehlen | **nein**, B-33 |

- **Woran erkennt man eine veraltete Position?** Gar nicht.
- **Kann ein Fehler die Meldungen dauerhaft beenden?** Ja (B-33).
- **Gehen Meldungen verloren, wenn niemand verbunden ist?** Ja (B-33).

### P6 IT-Sicherheit (Pflicht): geprüft

- **Herkunft, DNS-Rebinding, fremde Anfragen:** ungeschützt (B-19).
- **Rollen:** Kommandos, Schreiben und Profile sind geschützt. Die Vorschau darf
  auch „Beobachten“ anfordern und damit B-11 und B-38 auslösen. Health ist ohne
  Anmeldung lesbar und nennt den Programmzustand.
- **Pfade und Links:** Fünf Pfadtricks wurden abgewiesen (`sec.txt`),
  symbolische Links prüft ein Unit-Test.
- **Überlast:** 20 Clients sind kein Problem (Antwort höchstens 43 ms, ein
  Drittel eines Prozessorkerns, `last.txt`). Die Vorschau ist eines (B-11,
  B-38).
- **G-Code auf dem Rechner:** kann Dateien schreiben, aber keine Programme
  starten (B-37).
- **Dienst:** läuft ohne Systemrechte. `xoriand.service` nutzt aber keine der
  üblichen Einschränkungen wie `NoNewPrivileges` oder `ProtectSystem`.
- **Abhängigkeiten:** im Betrieb 0 Meldungen, in der Entwicklung 23 (B-64).
- **Bedrohungsmodell:** Abschnitt 8.4.

### P7 API-Vertrag (Soll): Stichproben

- Acht Schemata sind in Dokumentation und Paket gleich, drei fehlen im Paket
  (B-58). Der Service prüft jede Statusnachricht vor dem Senden selbst.
- Nicht eng genug (`dprof.txt`): Leerzeichen und Zeilenumbruch als MDI, Jog mit
  10⁻³⁰⁰ mm/min, Schritte von 10¹² mm. Spätere Prüfungen fangen das ab.
- In `protocol.ts` sind Meldungsnamen und Ablehnungsgründe beliebiger Text. Ein
  neuer Wert fällt dort nicht auf.
- `docs/api/README.md` beschreibt die Vorschaukoordinaten falsch (B-61).
- **Offen:** Vergleich aller Felder.

### P8 Programme, Vorschau, Restzeit (Soll): Stichproben

- **Vorschau gegen gefahrene Bahn:** elf Programme (`pv1.txt` bis `pv6.txt`).
  Bögen in allen Ebenen, Schraubenlinie, Zoll, `G92`, `G28`, `G41`,
  Nullpunktwechsel, Drehung, Unterprogramm mit Schleife: höchstens 0,043 mm
  Abweichung bei 0,05 mm Toleranz. Bei `G43` zeigt die Vorschau die
  Werkzeugspitze, der Unterschied ist genau die Werkzeuglänge. Direkt nach einer
  Nullpunktänderung ist sie falsch (B-29).
- **Fortschritt und Restzeit in Schleifen:** falsch (B-62).
- **807 KiB G-Code:** Vorschau 12,7 s, Anzeige 22 bis 24 s (B-44).
- **Editor:** Der Text übersteht einen Verbindungsabbruch, aber keinen Wechsel
  der Ansicht (B-40).
- **Offen:** Unterprogramme in eigenen Dateien.

### P9 Profile, Assistent, Aktivierung (Soll): Stichproben

- **Fehler erzwungen:** Scheitert der Start, greift der Rückfall. Scheitert auch
  er, bleibt der Dienst ohne LinuxCNC und meldet Falsches (B-55).
- **Prüfungen streng genug?** Nein (B-52). Vertauschte Grenzen, Skalierung 0 und
  offene `TODO` werden abgewiesen.
- **Führt der Assistent zum lauffähigen Profil?** Nein (B-53, B-39).
- **Offen:** Fehler beim Speichern *nach* erfolgreichem Start.

### P10 Modbus-Telemetrie (Soll): Stichproben

- Mit dem echten `pymodbus` über eine nachgebildete serielle Leitung geprüft
  (`modbus.txt`). Verstummt die Gegenstelle, gelten die Werte nach 1,2 s als
  veraltet, die Rückkehr wird erkannt, die Bedienung läuft weiter.
- Vorzeichen und Skalierung stimmen an den Grenzwerten, die Byte-Reihenfolge
  prüft ein Unit-Test. Unsinnige Werte legen aber die Oberfläche lahm (B-34).
- **Schreibzugriff auf den Umrichter:** keiner, benutzt wird nur Funktionscode 3.
- **Offen:** echter Adapter, Registeradressen des S3a.

### P11 Bedienoberfläche (Soll): Stichproben

- Vollständiger Ablauf im Browser gegen den echten Simulator, Bilder in
  Abschnitt 8.8.
- **Stopp in jeder Ansicht?** Nein (B-17).
- **Zustände aus zwei Metern?** Nein (B-51).
- **Touch:** Alle Knöpfe sind mindestens 48 Pixel hoch. Zu klein sind die
  Kästchen „Einzelsatz“ und „Probelauf“ (24 Pixel) und das MDI-Feld (22 Pixel).
- **Enter im Werkzeugwechsel:** B-16.
- **Texte:** bis auf Kleinigkeiten zentral in `de.ts` (B-65).
- **Offen:** Handschuhe, Mehrfachberührung, Versuch mit farbfehlsichtigen
  Personen.

### P12 Installation und Betrieb (Soll): teilweise

- Geprüft: Trockenlauf, Voraussetzungen, Paketlage, einzelne Schritte des
  Updates (B-47 bis B-49).
- **Datensicherung:** weder vorgesehen noch beschrieben. Profile, Werkzeuge,
  Nullpunkte und Programme liegen unter `~/.xoriancnc/` des Dienstbenutzers.
- **Offen:** die echte Installation mit systemd, Anmeldung und Kiosk. Dafür
  fehlte eine Maschine mit Bildschirmsitzung.

### P13 Testqualität (Pflicht): geprüft

**42 absichtliche Fehler eingebaut, 21 bemerkt** (`mutanten.txt`).

Sicherheitsrelevante Tests einzeln. **V** = prüft Verhalten der Servicelogik,
**S** = vergleicht den Code mit sich selbst, **F** = schreibt einen Fehler fest,
**W** = wirkungslos.

| Test | Art | Bemerkung |
|---|---|---|
| `test_dry_run_lifts_z_and_sends_m5_before_auto` | F | verlangt die ungültige Zeile (B-01) |
| `test_maps_waiting_program_to_paused` | F | fahrend gilt als pausiert (B-14) |
| `test_maps_a_waiting_m6_to_tool_change_and_reports_effective_correction` | F | Statusfeld gibt es nicht (B-15) |
| `test_maps_mdi_m6_to_tool_change_without_an_open_program` | F | wie zuvor |
| `test_probe_result_math_compensates_tip_and_calculates_centres` | F | falsches Vorzeichen (B-04) |
| `test_tool_length_is_written_only_after_explicit_probe_apply` | F | Ablauf richtig, erwarteter Wert falsch (B-04) |
| `test_machine_disable_waits_for_probe_abort_and_retract` | F | Ausschalten muss warten (B-13) |
| `test_generates_deterministic_mesa_hal_with_limits_and_estop` | F | falscher Pinname `in-not` (B-26) |
| `test_rejects_wcs_values_missing_from_the_api_contract` | F | verlangt den Fehler, der die Anzeige einfriert (B-10) |
| `test_websocket_disconnect_stops_owned_jog_immediately` | W | prüft erst nach dem Beenden des Servers, und der stoppt ohnehin |
| `test_documented_permission_matrix_matches_the_state_machine` | S | Tabelle gegen Code, nicht gegen LinuxCNC |
| `test_maps_enable_disable_homing_and_jog_to_linuxcnc` | S | abgeschriebene Befehlsliste, enthält den Auslöser von B-07 |
| `test_maps_program_lifecycle_to_linuxcnc` | S | abgeschriebene Befehlsliste |
| `test_maps_mdi_wcs_and_overrides_to_linuxcnc` | S | abgeschriebene Befehlsliste |
| `test_mesa_generator_wires_a_profiled_probe_input` | S | der Pin ist kein Feldeingang der 7i95 (B-26) |
| `test_simulator_probe_uses_the_configured_virtual_trigger` | S | prüft die Rechnung, nicht die Suchfahrt |
| `test_dry_run_is_explicit_lifts_z_and_is_visible_in_status` | S | Anhebung ist nur ein Vermerk im Stellvertreter |
| `test_probe_abort_is_always_available_and_retracts` | V | Suchfahrt dauert hier keine Zeit, sagt nichts über B-03 |
| `test_jog_motion_limits_are_checked_before_the_adapter` | V | Dauer-Jog an der Endlage fehlt |
| `test_continuous_jog_blocks_other_motion_commands` | V | Schritt-Jog und Referenzfahrt fehlen (B-07, B-27) |
| `test_machine_disable_aborts_the_program_before_disabling` | V | nur ohne Teilfehler (B-13) |
| `test_safety_actions_report_adapter_failures` | V | verlangt eine Fehlermeldung, nicht den Stillstand |
| `test_program_error_suppresses_a_finished_event` | V | jede Meldung gilt als Fehler (B-18) |
| `test_running_program_cannot_be_replaced_but_loaded_program_reloads` | V | Löschen fehlt (B-36) |
| `test_wrong_pin_is_delayed_more_after_each_attempt` | V | nur ein Versuch nach dem anderen (B-35) |
| `test_m6_request_requires_matching_ack_and_resumes` | V | Ablauf richtig, Auslöser kommt nie (B-15) |
| `test_health_endpoint_reports_ready_and_disconnected_linuxcnc` | V | „getrennt“ ist vorgegeben, das echte Programm meldet es nie (B-09) |
| `test_update_refuses_a_running_program_before_any_system_mutation` | V | nur der Zustand `running` (B-47) |

Ohne Einwand (alle V): `test_timeout_stops_a_continuous_jog`,
`test_disconnect_stops_the_continuous_jog_of_its_owner`,
`test_machine_disable_stops_jog_before_disabling`,
`test_program_stop_is_available_in_estop`,
`test_program_stop_is_available_while_m6_is_waiting`,
`test_unknown_m6_tool_stops_the_waiting_program`,
`test_state_machine_rejects_machine_actions_before_the_adapter`,
`test_status_snapshot_marks_service_owned_continuous_jog_as_busy`,
`test_probe_rejects_an_already_active_signal_with_a_clear_message`,
`test_probe_no_contact_stops_without_a_second_search_or_wcs_change`,
`test_probe_limit_stops_the_cycle_without_further_motion`,
`test_probe_routes_are_rejected_by_the_state_machine_before_motion`,
`test_observer_command_is_forbidden_but_localhost_is_operator`,
`test_lan_config_requires_a_private_deploy_file`,
`test_activation_blocker_rejects_enabled_machine_and_running_program`.

**Wo weicht `fakes.py` vom echten LinuxCNC ab?**

| Annahme im Test | LinuxCNC 2.9.4 |
|---|---|
| Statusfeld `tool_prepped` | gibt es nicht, es heißt `pocket_prepped` |
| Warten auf `M6` = Zustand WAITING | READING |
| Programm fährt = READING | nur beim Einlesen, danach WAITING, nach Fortsetzen IDLE |
| Referenzfahrt und Schritt sind sofort fertig | dauern Sekunden, weitere Kommandos stören oder verfallen |
| Suchfahrt kehrt sofort zurück | hält den ganzen Prozess an |
| Gescheiterter Befehl wirft einen Fehler | kehrt oft ohne Fehler zurück, bei totem LinuxCNC erst nach 5 s |
| Ungültiger G-Code fällt beim Senden auf | die Meldung kommt später und getrennt |

**CI-Entwurf:** Abschnitt 8.5.

### P14 Architektur, Wartbarkeit, Dokumentation (Kann): Stichproben

- **Sieben Regeln aus `AGENTS.md`:** 1, 2, 3, 6 und 7 sind eingehalten. Gegen
  Regel 4 (Sicherheit nie im Frontend) verstößt der Richtungstest des
  Assistenten: Weg, Tempo und 10 % Vorschub legt allein die Oberfläche fest.
  Regel 5 leidet unter den unvollständigen Schemakopien (B-58).
- **`simulator.py` (1819 Zeilen)** sinnvoll aufteilen in: Generator Simulator,
  Generator Mesa, Prozess und Überwachung, Statusübersetzung,
  Bewegungsbefehle, Antasten. Der Name täuscht, die Datei steuert auch die echte
  Maschine.
- **Toter Code, Lockfiles, Lizenz:** B-65.

---

## 6. Behebungsplan

### 6.1 Reihenfolge

Jedes Paket ist so geschnitten, dass ein Coding-Agent es einzeln umsetzen kann.
Fertig ist es, wenn die Abnahmen der genannten Befunde am echten LinuxCNC
bestehen und ein Mensch jede Änderung an einem Sicherheitsweg gelesen hat.

| Paket | Inhalt | Befunde | Braucht vorher |
|---|---|---|---|
| **AP-0** Sofort | Probelauf, Antasten und Längenmessung sperren, Warnhinweis | entschärft B-01 bis B-06 | – |
| **AP-1** Start und CI | Start reparieren, CI mit echtem LinuxCNC, Schnellstart berichtigen | B-23, B-24, B-58, B-59, B-60, B-61 | – |
| **AP-2** Statusmodell | „Fährt“, „pausiert“, „bereit“ aus echten Signalen, Rückkehr auf Manuell | B-07, B-14, B-18, B-20, B-22, B-25, B-27, B-28 | AP-1 |
| **AP-3** LinuxCNC-Anbindung | eigener überwachter Prozess, Vorschau getrennt, Protokoll | B-03, B-09, B-11, B-38, B-50, B-55 | AP-1 |
| **AP-4** Stopp-Weg | Stopp und Ausschalten bedingungslos | B-12, B-13 | AP-3 |
| **AP-5** Status und Meldungen | fehlertoleranter Strom, veraltete Werte sichtbar, nichts geht verloren | B-10, B-33, B-34, B-42 | AP-1 |
| **AP-6** Werkzeugwechsel | echtes Warten auf die Quittung, sicherer Dialog | B-15, B-16 | AP-2 |
| | **→ F1 neu bewerten** | | |
| **AP-7** Bildschirm | Zustand und Stopp immer sichtbar, Rückfragen, große Dateien | B-17, B-43, B-44, B-51 | AP-5 |
| **AP-8** IT-Sicherheit | Herkunft, Rollen, PIN, eingeschleuste Befehle, Dateirechte | B-19, B-35, B-36, B-37, B-64 | AP-1 |
| **AP-9** Referenz und Schalter | Endschalter wirksam, Öffner und Schließer, strenge Profilprüfung | B-08, B-46, B-52 | AP-2 |
| **AP-10** Mesa-Generator | Klemmenmodell je Karte, Zeiten, Störungseingang, Kartenerkennung | B-21, B-26, B-54 | AP-6, AP-9 |
| | **→ F2 neu bewerten** | | |
| **AP-11** Daten | Nullpunkte, Werkzeuge, Profile dauerhaft und eindeutig | B-29, B-30, B-31, B-63 | AP-3 |
| **AP-12** Antasten und Länge | Zyklen neu, gegen nachgebildeten Taster | B-01 (Abheben), B-02, B-04, B-05, B-06, B-32, B-41, B-56, B-57 | AP-2, AP-3 |
| **AP-13** Probelauf | Neubau mit externem Z-Versatz | B-01 | AP-2, AP-10 |
| **AP-14** Einrichtbetrieb | langsamer Jog ohne Referenz, neue Checkliste, Assistent | B-45, B-53 | AP-9, AP-10 |
| | **→ F3 neu bewerten** | | |
| **AP-15** Editor und Anzeige | kein stilles Überschreiben, Expertenmodus, Restzeit | B-39, B-40, B-62 | AP-1 |
| **AP-16** Betrieb | Zielplattform, Installation, Update mit Rückweg, Aufräumen | B-47, B-48, B-49, B-65 | AP-8 |
| | **→ F4 erst, wenn der Betreiber F1 bis F3 abgenommen hat** | | |

**Warum so?** Ohne AP-1 lässt sich keine Behebung prüfen. AP-2 und AP-3
beseitigen acht der 22 S1-Befunde und sind die Grundlage für AP-4, AP-6 und
AP-9 bis AP-14. Wer vorher Einzelstellen flickt, macht die Arbeit doppelt.

### 6.2 Einzelheiten für die Umsetzung

**AP-0.** *Dateien:* `core/commands.py`, `docs/api/`, `ui/src/i18n/de.ts`, `README.md`.
`program.start` mit `dry_run: true` und alle `probe.*` außer `probe.abort` mit
eigenem Grund ablehnen. *Fertig, wenn* die Kommandos abgelehnt werden und die
Oberfläche den Grund auf Deutsch zeigt.

**AP-1.** *Dateien:* `core/simulator.py` (`_render_ini`, `start`, `_wait_until_ready`),
`service/tests/test_linuxcnc_integration.py`, `api/contracts/`, `README.md`, neu
`.github/workflows/`. Entwurf der CI in Abschnitt 8.5. Den Test zu Meilenstein 2
an die heutige Statusquelle anpassen. *Fertig, wenn* Meilenstein 2 und 9
bestehen. Meilenstein 4 und 5 bleiben bis AP-2 und AP-6 rot. Rot lassen, nicht
überspringen.

**AP-2.** *Dateien:* `core/simulator.py` (`_program_state`, `_machine_busy`, `home_axis`,
`program_start`, `mdi_execute`), `core/commands.py`
(`_observe_program_completion`, `drain_error_messages`), `docs/api/`. LinuxCNC
liefert alles Nötige: `task_mode`, `paused`, `task_paused`, `queue`, `inpos` und
`joint[n].homing`. Innerhalb des Pakets zuerst B-22, dann B-25, sonst wird aus
einem verdeckten Fehler eine anlaufende Spindel. *Fertig, wenn* Meilenstein 4
besteht und zwei Programme nacheinander laufen.

**AP-3.** *Dateien:* `core/simulator.py`, `core/preview.py`, `xoriand/app.py`, neuer ADR zu
ADR-0001. Ein eigener Prozess hält als einziger die Verbindung zu LinuxCNC und
trägt auch den Totmann. Jede Anfrage hat eine Zeitgrenze, Stopp überholt alles.
Er überwacht `milltask` und den Echtzeitteil. Die Vorschau bekommt einen zweiten
Prozess mit Grenzen für Zeit und Speicher. Nirgends blockierend auf LinuxCNC
warten. *Fertig, wenn* `s_jog.py blockiert` nach höchstens 1,2 s steht und
`e_crash2.py` den Ausfall innerhalb von 1 s meldet.

**AP-4.** *Dateien:* `core/commands.py` (`_dispatch`, `_stop_axes`, `_stop_after_timeout`,
`_abort_probe`), `core/simulator.py` (`disable`). Eine gemeinsame Stopp-Funktion
für alle Wege: senden, Stillstand prüfen, wiederholen, sonst ausschalten und
melden. `test_machine_disable_waits_for_probe_abort_and_retract` ersetzen, er
verlangt den Fehler. *Fertig, wenn* jede Operation in `fakes.py` einzeln
scheitern darf und trotzdem abgeschaltet wird.

**AP-5.** *Dateien:* `api/status_stream.py`, `core/modbus.py`, `ui/src/state/`,
`docs/api/`. Alle neun Nullpunktsysteme in den Vertrag aufnehmen,
`test_rejects_wcs_values_missing_from_the_api_contract` ersetzen. *Fertig, wenn*
`s_g591.py`, `s_slow.py haengt` und `d_fakes.py` keinen Stillstand mehr zeigen.

**AP-6.** *Dateien:* `core/simulator.py` (`_render_ini`, `_render_mesa_hal`,
`pending_tool_change_number`), `ui/src/components/tool-change-dialog.tsx`. Den
Wechsel über `iocontrol.0.tool-change` und `tool-changed` führen, nicht über
Statusfelder erraten. Die Selbstquittung von `basic_sim.tcl` durch eigene
Signale ersetzen. *Fertig, wenn* Meilenstein 5 besteht und `e_t2.py` keine
falsche Aufforderung zeigt.

**AP-7.** *Dateien:* `ui/src/app.tsx`, `ui/src/components/status-bar.tsx`,
`confirm-dialog.tsx`, `ui/src/views/`, `ui/src/styles/global.css`. Browsertests
gegen den Simulator einführen, Vorlagen in `skripte/browser/`. Das ist eine neue
Entwicklungsabhängigkeit, also ADR-Eintrag. *Fertig, wenn* „Stopp“ in jeder
Ansicht und über jedem Dialog sichtbar ist.

**AP-8.** *Dateien:* `api/access.py`, `api/status_stream.py`, `config/profile.py`,
`core/profile_manager.py`, `deploy/`. *Fertig, wenn* `s_sec.py`, `s_lan.py`,
`s_proxy.py` und `s_akt.py hal` nur noch Ablehnungen zeigen.

**AP-9.** *Dateien:* `docs/api/profile.schema.json`, `config/profile.py`,
`core/simulator.py` (`_render_ini`, `_input_pin`, `_mesa_warnings`),
`service/tests/fixtures/mesa-7i95.toml`, `profiles/uhpc-mill.toml`. *Fertig,
wenn* `m_home.py ohne` am Endschalter stehen bleibt und `d_profil.py` nur noch
sinnvolle Profile durchlässt.

**AP-10.** *Dateien:* `core/simulator.py` (`_render_mesa_hal`), `docs/api/profile.schema.json`,
`core/profile_manager.py`. Klemmen je Karte als Datentabelle führen, nicht im
Code. `skripte/hm2stub.py` so erweitern, dass sie nur Pins anbietet, die die
Karte wirklich hat. *Fertig, wenn* `m_load.py original` ohne Nachhilfe lädt und
`m_step.py` ohne Schleppfehler fährt. Die Wirkung an der echten Karte prüft der
Betreiber.

**AP-11.** *Dateien:* `xoriand/app.py` (`_runtime_directory_for`), `core/tool_table.py`,
`core/profile_manager.py` (`initialize`), `core/simulator.py`
(`preview_context`, `zero_wcs_axis`, `apply_tool_table`). *Fertig, wenn*
`s_zero.py`, `s_offs.py`, `s_profilstart.py` und `e_tt2.py` keinen verlorenen
oder alten Wert mehr zeigen.

**AP-12.** *Dateien:* `core/probe.py`, `core/simulator.py` (`probe_contact`,
`probe_retract`, `_number_text`), `ui/src/views/tools-view.tsx`. Den Taster im
HAL nachbilden, damit auch der Simulator wirklich sucht. *Fertig, wenn* alle
Zyklen einen nachgebildeten Quader, eine Bohrung und zwei Werkzeuge auf 0,01 mm
genau messen und jeder Abbruch in 0,2 s wirkt.

**AP-13.** *Dateien:* `core/simulator.py`, `core/preview.py`, ADR-0020 ergänzen. Hinweise in
Abschnitt 5, P3. *Fertig, wenn* alle sechs Fälle aus `e_eoffset.py` als
Integrationstest angehoben fahren und die Spindel aus bleibt.

**AP-14.** *Dateien:* `core/state_machine.py`, `docs/api/command.schema.json`,
`ui/src/views/setup-view.tsx`, `configuration-view.tsx`,
`docs/service/hardware-inbetriebnahme.md`. Entwurf der Checkliste in Abschnitt
8.6. *Fertig, wenn* eine Person ohne Codekenntnis die Liste am Simulator mit
Attrappe vollständig abarbeitet.

**AP-15.** *Dateien:* `ui/src/views/program-view.tsx`, `configuration-view.tsx`,
`core/commands.py` (`_program_progress`, `_remaining_seconds`). *Fertig, wenn*
`browser/fallen.js b` keine Datei mehr verändert.

**AP-16.** *Dateien:* `deploy/`, `docs/service/kiosk-betrieb.md`, ADR-0017 anpassen. Dazu
Sicherung und Rückspielen von Profilen, Werkzeugen, Nullpunkten und Programmen
beschreiben. *Fertig, wenn* Installation, Update und Rückkehr zur alten Version
in einer frischen virtuellen Maschine gelingen.

### 6.3 Fragen an den Betreiber

Sie haben die Prüfung nicht aufgehalten, bestimmen aber den Umbau.

| Nr. | Frage | Betrifft | Mein Vorschlag |
|---|---|---|---|
| 1 | Welche Karte wird es, 7i95 oder 7i76E? | AP-10 | nur eine unterstützen, die andere später |
| 2 | Bekommt jede Achse einen eigenen Referenzschalter, getrennt vom Endschalter, alle als Öffner? | AP-9 | ja |
| 3 | Wird der Störungsausgang der CL57Y-Antriebe verdrahtet? | AP-10 | ja, eine Störung muss alle Achsen anhalten |
| 4 | Woher weiß die Steuerung, dass die Spindel ihre Drehzahl hat: Klemme am Umrichter oder feste Wartezeit? | AP-10 | Klemme |
| 5 | Kommt der Gewichtsausgleich vor der ersten Bewegung von Z? | F3 | ja, sonst Z vor jedem Ausschalten abstützen |
| 6 | Wird der Probelauf wirklich gebraucht? | AP-13 | erst nach dem Antasten entscheiden |
| 7 | Soll vom Tablet aus bedient oder nur beobachtet werden? | AP-8 | nur beobachten |
| 8 | Zielplattform Ubuntu 26.04 mit einfachem Wayland-Kiosk? | AP-16 | ja |
| 9 | Wird GitHub Pro genutzt? Nur dann lassen sich Tests als Pflicht vor dem Zusammenführen einstellen (Abschnitt 8.5). | AP-1 | ja |
| 10 | Soll das Projekt weitergegeben werden? Dann vorher die Lizenzfrage aus B-65 klären. | AP-16 | – |

---

## 7. Verbesserungen

Keine Fehler, sondern Vorschläge.

| Vorschlag | Nutzen | Aufwand | Empfehlung | Betroffener ADR |
|---|---|---|---|---|
| LinuxCNC-Anbindung als eigener Prozess (Kern von AP-3) | hoch | groß | jetzt | ergänzt ADR-0001, die drei Schichten bleiben |
| Kartenattrappe und nachgebildeten Taster als feste Testausrüstung übernehmen (`skripte/hm2stub.py`) | hoch | klein | jetzt | ADR-0009, ADR-0015 |
| Startdialog mit Prüfung: Bahn gegen Verfahrweg, geltender Nullpunkt, Werkzeug und Länge auf einen Blick | hoch | klein | jetzt | ADR-0020 |
| Vom LAN aus nur beobachten, bedienen nur am Kiosk | hoch | klein | jetzt | ändert ADR-0021 |
| Kiosk mit einfachem Wayland-Fenster statt GNOME und X11 | hoch | mittel | jetzt, mit AP-16 | ändert ADR-0017 |
| Meldungen dauerhaft speichern und als Datei ausgeben | mittel | klein | jetzt, mit AP-3 | ADR-0002 |
| `simulator.py` aufteilen (Abschnitt 5, P14) | mittel | mittel | jetzt, mit AP-3 | – |
| Sicherung und Rückspielen aller Betreiberdaten in der Oberfläche | hoch | klein | später, vor F4 | ADR-0018 |
| Handrad mit eigenem Zustimmtaster, direkt über HAL | hoch | mittel | später, vor F3 sinnvoll | ADR-0004 |
| Programmstart zusätzlich mit einem Taster an der Maschine bestätigen | hoch | mittel | später | neuer ADR |
| Arbeitsraum und aktuelle Werkzeugposition in der 3D-Ansicht | mittel | klein | später | ADR-0006 |
| Wiedereinstieg ab einer Zeile nach einem Abbruch | mittel | groß | später | neuer ADR |
| Umrichter-Drehzahl aus Modbus als Freigabe für den Vorschub | gering | klein | verwerfen, der Kanal ist ausdrücklich keine Freigabe | widerspräche ADR-0016 |

---

## 8. Anhang

### 8.1 Umgebung

| Bestandteil | Version |
|---|---|
| System für LinuxCNC | Ubuntu 26.04 als eigenes Dateisystem (chroot), Benutzer `pruefer` ohne Sonderrechte, kein Echtzeitkernel |
| LinuxCNC | Paket `linuxcnc-uspace` 1:2.9.4-2ubuntu4, dazu die Quellen zur Marke `v2.9.4` zum Nachlesen |
| Service | Python 3.14.4, aiohttp 3.14.5, jsonschema 4.26.0, pymodbus 3.16.3, pyserial 3.5, referencing 0.37.0, websockets 15.0.1, pytest 8.4.2, ruff 0.17.8 |
| Oberfläche | Node.js 22.24.0, npm 10.9.9, Chromium über Playwright 1.63.0 |
| Rechner | virtuelle Maschine, vier Prozessorkerne, 15 GiB Speicher, keine Grafikkarte |

**Ausgangslage aus Abschnitt 7 des Konzepts:** in jedem Punkt bestätigt. Service
173 Tests bestanden und 4 übersprungen, Oberfläche 44 Tests in 19 Dateien,
Formatierung, Linting und Typprüfung ohne Befund, Build 813 kB, `npm audit` 0
Meldungen im Betrieb und 23 in der Entwicklung. Die Integrationstests verhalten
sich wie dort beschrieben (`integrationstest_original_*.txt`,
`integrationstest_testkorrektur_*.txt`).

### 8.2 Skripte und Ausgaben

Alles liegt unter `audit/2026-12-23/`. Welcher Befehl welche Ausgabe erzeugt
hat, steht in [`ausgaben/BEFEHLE.md`](ausgaben/BEFEHLE.md).

| Skripte | Womit sie prüfen |
|---|---|
| `nachstellen.py`, `testkorrektur.py` | aus Anhang A und B des Prüfkonzepts |
| `e_*.py` | Service-Code direkt am echten LinuxCNC |
| `s_*.py` | Dienst als eigener Prozess, angesprochen über WebSocket und HTTP |
| `m_*.py` | Mesa-Profil am echten LinuxCNC, `hm2stub.py` spielt die Karte |
| `d_*.py` | ohne LinuxCNC, mit den Stellvertretern des Projekts oder eigener Gegenstelle |
| `browser/*.js` | Chromium gegen den laufenden Dienst |
| `mutanten.py`, `ci_waechter.py` | Testqualität und CI |

Zum Wiederholen braucht es ein Ubuntu 26.04 mit `linuxcnc-uspace`, einen Benutzer
`pruefer`, das Repository unter `/home/pruefer/xoriancnc` mit einer virtuellen
Umgebung `.venv` (`--system-site-packages`) und die Skripte unter
`/home/pruefer/pruefung`. Dann zum Beispiel als `pruefer`:

```bash
cd ~/xoriancnc && PYTHONPATH=~/pruefung .venv/bin/python ~/pruefung/e_homing3.py x 1.2 nichts
```

Immer nur eine LinuxCNC-Instanz auf einmal starten. Für parallele Läufe habe ich
jede in einen eigenen Namensraum gesetzt (`umgebung/iso.sh`, `umgebung/lab.sh`).
Die Browser-Skripte enthalten Pfade meiner Umgebung, die anzupassen sind.

### 8.3 Zusagen der Dokumentation und was daraus wurde

| Zusage | Quelle | Ergebnis |
|---|---|---|
| Schnellstart führt zum laufenden Simulator | README | nein, B-23, B-24, B-61 |
| Jog endet spätestens nach einer Sekunde | README | ja im Normalfall, nein unter Last, B-11 |
| Jog endet bei Verbindungsabbruch | README | ja |
| Jede Sicherheitsentscheidung fällt im Service | AGENTS.md | überwiegend, siehe P14 |
| `linuxcnc` nur in `core/` | AGENTS.md | ja |
| Kein Auswerten von G-Code in der Oberfläche | AGENTS.md | ja, nur Einfärben |
| Vertrag wird in CI geprüft | AGENTS.md | nein, B-59 |
| Vorschau zeigt, was die Maschine fährt | ADR-0006 | Form ja, Höhe nach dem Nullen nein, B-29 |
| Einrichtung Schritt für Schritt | ADR-0007 | nein, B-53 |
| `M6` wartet auf die Quittung | ADR-0014 | nein, B-15 |
| Offener Wechsel erscheint nach Neuladen wieder | ADR-0014 | Ablauf ja, Auslöser fehlt |
| Generator erzeugt vollständiges Mesa-HAL | ADR-0015 | nein, B-26 |
| Doppelt belegte Pins werden abgewiesen | ADR-0015 | ja |
| Vorlage mit offenen `TODO` startet nicht | Projektbericht | ja (`zusagen.txt`) |
| Umrichter wird nur gelesen | ADR-0016 | ja |
| Gestörter Umrichter behindert die Bedienung nicht | ADR-0016 | bei Ausfall ja, bei unsinnigen Werten nein, B-34 |
| Health erkennt fehlendes LinuxCNC | ADR-0017 | nach einem Absturz nein, B-09 |
| Update nur im sicheren Leerlauf | ADR-0017 | nein, B-47 |
| Installation mit einem Skript | kiosk-betrieb.md | nein, B-49 |
| Rückfall auf das alte Profil | ADR-0018 | ja |
| Antasten: schnell, abheben, fein | ADR-0019 | nein, B-01, B-32 |
| Messung und Übernahme sind getrennt | ADR-0019 | ja |
| Taster schon gedrückt: Zyklus startet nicht | ADR-0019 | ja |
| Start verlangt eine ausdrückliche Wahl zum Probelauf | ADR-0020 | ja |
| Probelauf mit angehobener Bahn und stehender Spindel | ADR-0020 | Bahn nein, B-01. Spindel nur an der Attrappe |
| Probelauf ist unübersehbar gekennzeichnet | ADR-0020 | nein, B-18 |
| Laufende Datei ist geschützt | ADR-0020 | beim Speichern teils, beim Löschen nein, B-36 |
| LAN nur mit PIN-Datei, Modus 0600 | ADR-0021 | ja (`zusagen.txt`) |
| Beobachter kann nicht bedienen | ADR-0021 | Kommandos ja, die Rolle ist aber frei wählbar, B-35 |
| Stopp wirkt in jedem Zustand | Zustandsmaschine | nein, B-03, B-09 |
| Ausschalten bricht zuerst ab, schaltet dann aus | Zustandsmaschine | nein bei Fehlern, B-13 |
| Rückfrage vor Referenzfahrt und Start | docs/ui | Start ja, Referenzfahrt nein, B-43 |
| Dauerhaft sichtbarer Rahmen | docs/ui | nein, B-17 |
| Tastenkürzel für jede Aktion | ADR-0004 | nein, B-65 |

### 8.4 Bedrohungsmodell

| | Kiosk ohne Netz | Kiosk mit Internetzugang | Freigabe im LAN |
|---|---|---|---|
| Wer greift an? | Person am Gerät, fremdes Programm vom USB-Stick | zusätzlich jede geöffnete Webseite | zusätzlich jedes Gerät im Netz |
| Womit? | G-Code mit `LOGOPEN`, Endlosprogramm, Profil mit `custom_hal` | WebSocket ohne Herkunftsprüfung, DNS-Rebinding | PIN durchprobieren, mitlesen, Proxy-Falle, Vorschau als Beobachter |
| Was droht? | Dateien und Rechte des Rechners, Dienst fällt aus | Achsen fahren ohne Bediener, Angreifer nistet sich ein | Fremde fahren die Maschine, Totmann wird lahmgelegt |
| Was schützt heute? | Pfadprüfung, Dienst ohne Systemrechte | nichts | PIN-Datei, Rollenprüfung je Kommando |
| Zuerst beheben | B-37, B-38 | B-19 | B-35, B-19, B-11 |
| Empfehlung | so betreiben | erst nach AP-8 | bis nach AP-8 ausgeschaltet lassen |

### 8.5 Entwurf einer CI mit echtem LinuxCNC

`ci_waechter.py` aus diesem Bericht nach `tools/` übernehmen, dann als
`.github/workflows/pruefung.yml`:

```yaml
name: pruefung
on: [push, pull_request]
jobs:
  service:
    runs-on: ubuntu-latest
    container: ubuntu:26.04
    steps:
      - run: apt-get update && apt-get install -y --no-install-recommends ca-certificates git procps psmisc python3 python3-venv python3-pip linuxcnc-uspace
      - uses: actions/checkout@v4
      - run: useradd -m pruefer && chown -R pruefer .
      - run: su pruefer -c 'python3 -m venv --system-site-packages .venv && .venv/bin/pip install "./service[dev]"'
      - run: su pruefer -c 'cd service && ../.venv/bin/python -m ruff check . && ../.venv/bin/python -m ruff format --check . && ../.venv/bin/python -m pytest -m "not linuxcnc"'
      - run: su pruefer -c 'cd service && ../.venv/bin/python -m pytest -m linuxcnc --junitxml=linuxcnc.xml'
      # Vier Integrationstests müssen gelaufen sein. Übersprungen heißt Fehler.
      - run: python3 tools/ci_waechter.py service/linuxcnc.xml 4
  ui:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with: { node-version: 22 }
      - run: npm ci && npm test && npm run lint && npm run format:check && npm run build
        working-directory: ui
      - run: shellcheck deploy/*.sh
```

**Erprobt:** Die Schritte des Auftrags `service` liefen in einem frischen Klon
unter Ubuntu 26.04 durch (`ci_entwurf.txt`). Die vier Integrationstests scheitern
dort erwartungsgemäß, bis AP-1 erledigt ist. Ohne LinuxCNC endet `pytest` mit 0,
der Wächter mit 1 (`ci_waechter.txt`). **Nicht erprobt:** die Datei selbst auf
GitHub.

**Damit ein Fehler das Zusammenführen wirklich verhindert,** müssen beide
Aufträge für `main` als Pflichtprüfung eingetragen sein. GitHub bietet das für
private Repositories erst ab dem Tarif Pro. Für dieses Repository meldete die
Schnittstelle am Prüftag: „Upgrade to GitHub Pro or make this repository public
to enable this feature.“ Öffentlich machen empfehle ich vor AP-8 nicht. Ohne Pro
warnt die CI nur, verhindern kann sie nichts.

### 8.6 Entwurf einer durchführbaren Inbetriebnahme-Checkliste

Setzt AP-9, AP-10 und AP-14 voraus. Zwei Personen, eine davon am Not-Aus. Eine
qualifizierte Person muss die Liste vor der ersten Anwendung freigeben.

1. **Stromlos:** Z-Achse mechanisch abstützen. Gewichtsausgleich vorhanden?
2. **Not-Aus:** Drücken. Die Motoren müssen nachweislich stromlos sein. Dann den
   Draht der Rückmeldung abziehen: Die Oberfläche muss Not-Aus zeigen.
3. **Schalter:** Jeden von Hand betätigen, dann seinen Draht abziehen. Beides muss
   als „ausgelöst“ erscheinen, an der richtigen Achse und Seite.
4. **Drehrichtung:** Motoren abgekuppelt. Im Einrichtbetrieb jede Achse 1 mm
   bewegen und die Richtung prüfen.
5. **Maßstab:** Motoren ankuppeln, 10 mm mit höchstens 100 mm/min fahren, mit der
   Messuhr nachmessen. Erst X, dann Y, zuletzt Z mit der Stütze knapp darunter.
6. **Endschalter in Fahrt:** Langsam fahren und den Schalter von Hand auslösen.
   Die Achse muss sofort stehen.
7. **Referenzfahrt:** Jede Achse einzeln und langsam. Beim ersten Versuch den
   Endschalter von Hand auslösen, sie muss stehen bleiben. Dann vollständig, Z
   zuerst.
8. **Not-Aus in Fahrt:** Bremsweg und Absinken von Z messen und aufschreiben. Nach
   dem Einschalten muss Z „nicht referenziert“ sein.
9. **Ausfälle:** In langsamer Fahrt nacheinander das Netzwerkkabel der Karte
   ziehen, den Dienst beenden und LinuxCNC beenden. Jedes Mal müssen alle Achsen
   stehen und die Oberfläche den Grund nennen.
10. **Antriebsstörung:** Störungsausgang eines Antriebs auslösen. Alle Achsen
    müssen stehen.
11. **Spindel ohne Werkzeug:** Drehrichtung, Drehzahlmeldung, Not-Aus.
12. **Erst dann** normale Geschwindigkeit, ein Programm in der Luft, danach
    weiches Material.

Zu jedem Schritt Datum, Name, Messwert und Ergebnis aufschreiben. Nach jeder
Änderung an Verdrahtung oder Profil wieder bei Schritt 2 beginnen.

### 8.7 Anmerkungen zum Prüfkonzept

Das Konzept hat sich bewährt. Alle 25 Vorbefunde halten der Nachprüfung stand,
und die vier Suchmethoden aus Abschnitt 9 tragen. Für die nächste Fassung schlage
ich vor:

1. **VB-06:** zwei Ursachen ergänzen. Wer nur die Pins verdrahtet, behebt den
   Fehler nicht. Wer nur das Statusfeld berichtigt, erzeugt falsche
   Aufforderungen.
2. **VB-07:** einschränken. Bei langen Programmen stimmen Anzeige und Pause, bis
   LinuxCNC alles eingelesen hat.
3. **VB-13:** „Mögliche Folge: Schrittverluste“ ist zu milde. Mit den Vorgaben des
   Treibers folgt die Achse gar nicht.
4. **Abschnitt 7, „Was nachweislich funktioniert“:** Zwei Einträge brauchen einen
   Zusatz. Der Programmlauf gelingt genau einmal (B-25), der Totmann nur bei
   unbelastetem Service (B-11).
5. **Anhang A, Testkorrektur:** Sie hält auch den Speicher einer abgestürzten
   LinuxCNC-Instanz für bereit (B-09). Als Vorlage für die Behebung taugt sie
   nicht, das gehört dazugeschrieben.
6. **Abschnitt 5, Aufräumbefehl:** Getrennte Namensräume sind sicherer und
   erlauben parallele Läufe (`umgebung/iso.sh`).
7. **Freigabestufen:** F1 sollte „Stopp in jeder Ansicht erreichbar“ verlangen, F2
   eine Drahtbruchprobe, F3 die Schritte 8 und 9 aus Abschnitt 8.6. Die
   absinkende Z-Achse verdient einen eigenen Punkt.
8. **Zielplattform:** Das Konzept nennt das fehlende Paket in Ubuntu 24.04.
   Umgekehrt fehlt in 26.04 die Bildschirmgrundlage des Kiosks (B-49).
9. **CI:** Die geforderte Sperre setzt GitHub Pro voraus (Abschnitt 8.5).
10. **Ablageort:** Dieser Bericht liegt auf dem Branch
    `claude/hopeful-maxwell-tedi6s` statt auf `audit/<datum>`. Dieser Name war
    mir vorgegeben.

### 8.8 Bilder

Alle in `bilder/`, aufgenommen im Browser gegen den echten Simulator.

| Datei | Zeigt |
|---|---|
| [`01-not-aus.jpg`](bilder/01-not-aus.jpg) | Not-Aus aktiv, kaum zu erkennen (B-51) |
| [`02-referenziert.jpg`](bilder/02-referenziert.jpg) | nach Einschalten und Referenzfahrt |
| [`03-programm.jpg`](bilder/03-programm.jpg) | Programm hochgeladen, MDI |
| [`04-nullen.jpg`](bilder/04-nullen.jpg) | Rückfrage vor dem Nullen |
| [`05-vorschau.jpg`](bilder/05-vorschau.jpg) | Programm geladen, Vorschau |
| [`06-startdialog.jpg`](bilder/06-startdialog.jpg) | Rückfrage vor dem Start |
| [`07-laeuft.jpg`](bilder/07-laeuft.jpg) | Achsen fahren, „Pause“ gesperrt, „Fortsetzen“ angeboten (B-14) |
| [`08-diagnose.jpg`](bilder/08-diagnose.jpg) | „Not-Aus-Rückmeldung“ grün, obwohl kein Not-Aus gedrückt ist (B-51) |
| [`09-nach-dem-lauf.jpg`](bilder/09-nach-dem-lauf.jpg) | nach dem Lauf ist alles außer Ein und Aus gesperrt (B-25) |
| [`10-eingefroren.jpg`](bilder/10-eingefroren.jpg) | „Verbunden“, X = 0, tatsächlich X = 80 (B-10) |
| [`11-kein-zugang.jpg`](bilder/11-kein-zugang.jpg) | nach dem Neuladen kein Zugang (B-10) |
| [`12-getrennt.jpg`](bilder/12-getrennt.jpg) | Dienst beendet, Positionen „—“ |
