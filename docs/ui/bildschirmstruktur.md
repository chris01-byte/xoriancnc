# Bildschirm

So ist die Oberfläche aufgebaut, und so verhält sie sich. Warum, steht in
[ADR-0035](../adr/ADR-0035-fester-rahmen-ein-stopp-tastenreihen.md). Das Aussehen regelt
[`gestaltung.md`](gestaltung.md), die Tasten nennt [`tastenkuerzel.md`](tastenkuerzel.md).

Touch und Maus sind gleichwertig (ADR-0004), nichts geht nur mit dem Mauszeiger darüber. Auch mit der Tastatur
lässt sich die Maschine bedienen, außer bei dem, was eine Sekunde zu halten ist: ein Werkzeug bestätigen und
„Fortsetzen".

## Der feste Rahmen

Die Seite selbst rollt nie. Was hier steht, steht in jeder Ansicht an derselben Stelle.

| Bereich | Inhalt |
|---|---|
| oben links | **Zustandsfeld:** was die Maschine tut, mit Farbe, Zeichen und Wort. Die zweite Zeile sagt, was zu tun ist |
| oben Mitte | geladenes Programm mit Stand, Satz, Restzeit und Fortschritt, darunter die **Meldungszeile** |
| oben rechts | **„Stopp"** |
| links | **Istwerte** mit Restweg und Referenz, in der Titelzeile „im Simulator“, wenn sich nichts Wirkliches bewegt (B-263), und „verschoben“, solange `G52` oder `G92` gilt, darunter Werkzeug (T), Vorschub (F), Spindel (S) und Eilgang (G0) mit ihren Overrides, darunter die aktiven G-Funktionen |
| Mitte | die gewählte Ansicht |
| rechts | senkrechte Tastenreihe: was sich in dieser Ansicht tun lässt |
| unten | waagerechte Tastenreihe: die sechs Ansichten, dazu Uhr und Umschalter hell/dunkel |

**„Stopp"** hält alles an: Programm, MDI, Joggen, Referenzfahrt. Es gibt genau eines, es ist nie gesperrt,
und nichts verdeckt es. Es wirkt beim Drücken, nicht erst beim Loslassen. Bis die Maschine es ausgeführt
hat, steht „Hält an" darauf. „Stopp" ist kein Not-Aus: Es braucht Software, Netz und LinuxCNC. Den Not-Aus
zeigt die Oberfläche nur an, auslösen kann sie ihn nicht. Zwei Ausnahmen gibt es: Solange beim Hochladen die
Dateiauswahl des Betriebssystems offen ist, erreicht kein Druck die Seite, auch keiner auf „Stopp". Und
„Protokoll speichern" zeigt die Blase des Browsers für Downloads, die der nächste Druck nur schließt
(beides für LP-15 vorgemerkt).

**Wer nur zusieht,** im Netz also jeder, sieht statt „Stopp" den Satz, dass Anhalten nur an der Maschine geht,
und keine Tasten der Maschine. Das gilt vom ersten Augenblick an, auch vor der Anmeldung. Die Uhr mit dem
Umschalter hell/dunkel und die Meldungsliste bleiben.

**Die Anmeldung** heißt am Rechner „Kein Zugang" und verlangt den Zugangsschlüssel oder die ganze Adresse, im Netz
„Zusehen" und verlangt das Kennwort. Eine Sperre zählt sie herunter. Wartet ein Stopp auf die Anmeldung, steht
der Hinweis darauf in ihr, nicht über ihr: Auf kleinen Bildschirmen rollt dann alles zusammen.

**Das Zustandsfeld** nennt in der zweiten Zeile auch, was gerade nicht zu lesen ist, und ob die Spindel dreht,
ausläuft oder gemessen steht. Dreht sie, während die Maschine aus ist, steht die Warnung davor vor allem anderen.
An der Stelle eines fehlenden Werts steht „—".

**Im Probelauf** steht „Probelauf" neben dem Programm, genau so lange, wie der Echtzeitteil Z festhält (ADR-0032). Im
Zustandsfeld steht es ebenso lange, nur in der Pause heißt es dort „Pause" und darunter „Z gesperrt". Ist das Programm
zu Ende, steht da „Z wird entsperrt", bis LinuxCNC die gedachte Achse zurückgeholt hat. Die Istwerte nennen in Z groß,
was das Programm verlangt, und darunter, wo die Achse wirklich steht. Unter dem Werkzeug, das steckt, steht das, womit
das Programm rechnet, und bei der Spindel „gesperrt". Danach heißt das Programm „Nur geprobt" und nicht „Fertig". Auf
dem Telefon ist daneben nur für zwei Angaben Platz: Gibt es keine Restzeit, steht dort statt ihr, wie es um das Programm
steht.

**Die Meldungszeile** zeigt die neueste ungelesene Störung, dann die neueste ungelesene Warnung, sonst die neueste
Meldung. Ein abgelehntes Kommando verdeckt nie eine ungelesene Störung. Ein Druck öffnet die ganze Liste
und macht damit alles gelesen. Eine Meldung sagt, was war. Worauf die Maschine wartet, sagt das Zustandsfeld.

**Die Regler** folgen nur, wenn jemand ihren Griff zur Seite zieht. Antippen und Wischen verstellen nichts. Mit
der Tastatur ändern Pfeil links und rechts den Wert um 1 %. „Vielleicht T5" neben dem Werkzeug heißt: Ein
Wechsel wurde abgebrochen, und LinuxCNC weiß nicht, was steckt. Das klärt
„Was steckt?" unter „Werkzeuge", mit Nummer und Länge zugleich.

## Was über der Seite liegt

Alles beginnt unter der Kopfzeile. Zustand und „Stopp" bleiben also immer zu sehen.

- **Dialoge** liegen neben den Istwerten. Solange einer offen ist, lässt sich nur der oberste bedienen.
- **„Keine Verbindung zur Maschine"** erscheint, sobald die Werte 2 s alt sind, und deckt alles zu. Kein
  alter Wert ist mehr zu lesen (ADR-0034). Schon ab einer halben Sekunde sind die Werte blass.
- **„Stopp nicht zugestellt", „nicht bestätigt", „nicht ausgeführt"** liegt über allem anderen, nur nicht auf
  der Tastenreihe. Bei der Anmeldung steht es in ihr. „Gelesen" geht erst, wenn 3 s lang niemand gedrückt hat.

In der Ansicht selbst, über ihrem Inhalt, steht „Steuerung ausgefallen" mit Ursache und Neustart.

## Die Ansichten

| Ansicht | Taste | Inhalt |
|---|---|---|
| Einrichten | F1 | Tastenkreuz mit Schrittweite und Geschwindigkeit, Nullpunkte je Achse, neun Koordinatensysteme, Verlauf der Nullpunkte, Strecke messen, Referenzfahrt, Antasten, Einrichtbetrieb, Parken |
| Ausführen | F2 | Bahnvorschau, der laufende Satz mit seinen Nachbarn, Start, Probelauf, Pause, Fortsetzen, Einzelsatz |
| Werkzeuge | F3 | Werkzeugtabelle, Anlegen, Ändern, Löschen, was in der Spindel steckt, Bezugshöhe, Werkzeug messen |
| Programm | F4 | Dateien, Text mit Zeilennummern, Bearbeiten, Prüfen mit der Stelle des ersten Schnitts, Laden, MDI-Eingabe |
| Diagnose | F5 | Schalter, jede Eingangsklemme der Karte, Freigabekette, Verbindungen, Umrichter, Protokoll |
| Konfiguration | F6 | Maschinenprofile, hinter einer Rückfrage: Liste, Angaben Seite für Seite, Expertenmodus, Prüfen und aktivieren, Inbetriebnahme |

Der übliche Weg: Einschalten → Referenzfahrt → Nullpunkte → Werkzeuge → Programm laden → Vorschau ansehen →
Start.

- **Referenzfahrt:** Eine Rückfrage nennt, welche Achse zuerst wohin fährt. Ist ein Referenzschalter schon
  ausgelöst, fährt seine Achse zuerst andersherum. Dann ist erst zu bestätigen, dass sie wirklich darauf steht.
  Geht ein Schalter aus, ohne dass etwas fuhr, ist sein Kabel wohl lose, und die Fahrt beginnt nicht.
- **Joggen:** Auf jeder Taste steht, was ein Druck bewirkt: ein Schritt, oder „Dauernd", solange jemand
  hält. Solange eine Achse so fährt, lassen sich Schrittweite und Geschwindigkeit nicht umstellen. Nach jedem
  Einschalten gilt wieder die kleinste Geschwindigkeit, 10 % der Grenze aus dem Profil.
- **Platz 7 der Tastenreihe** unter „Einrichten“ gehört dem, was es nur je nach Stand der Maschine gibt: Steht eine Achse auf
  ihrem Endschalter, liegt dort „Vom Endschalter wegfahren“, fehlt eine Referenz, „Einrichtbetrieb“, und mit allen
  Referenzen „Parken und ausschalten“, wenn im Profil eine Parkstelle steht.
- **Einrichtbetrieb** (ADR-0041): Das Tastenkreuz bleibt an seinem Platz, „Dauernd“ und die Geschwindigkeit entfallen. Oben
  steht „Nur Endschalter halten an“, daneben, wie weit jede Achse seit dem Einschalten gefahren ist. Solange ein Schritt
  fährt, sind alle Tasten grau. Wer die Ansicht verlässt, beendet ihn.
- **Parken und ausschalten** (ADR-0043) nennt jeden Weg, bevor etwas fährt, und ist eine Sekunde zu halten.
- **Angaben:** Von selbst geht kein Profil auf. Erst wählt jemand eines in der Liste oder legt ein neues an, vorher sind
  Angaben, Expertenmodus und Prüfung gesperrt. Dann acht Seiten mit Feldern, je Achse nebeneinander. Was das angetippte Feld bedeutet, steht fest darunter und
  schiebt nichts. Ein fehlender Wert ist gelb umrandet und heißt „fehlt“, er wird nie geraten. Jede Änderung rechnet der
  Service in den Text ein, und der Expertenmodus zeigt denselben Text, im selben Editor wie ein Programm.
- **Inbetriebnahme** (ADR-0042): links die Seiten in fester Reihenfolge, in der Mitte groß der Auftrag, lesbar aus zwei
  Schritten Abstand, darunter die Liste der Punkte mit Ergebnis. Die Fahrtasten liegen fest am unteren Rand: Erscheint nach
  einem Schritt die Frage, bleibt jede an ihrem Platz. Lehnt der Service etwas ab, steht der Grund fest über diesen Tasten.
  Weiter geht es, wenn der Service das Signal gesehen hat, nie auf Knopfdruck.
- **Start** öffnet den Startdialog mit dem Ergebnis der Startprüfung (ADR-0026). Sobald feststeht, wo das Programm zum
  ersten Mal schneidet, steht darin die Wahl zwischen „Von hier aus" und „Sicher anfahren". Jede Antwort wird für sich
  geprüft, und der Satz darunter sagt, was zuerst fährt. „Fortsetzen" ist eine Sekunde zu halten.
- **Probelauf** hat eine eigene Taste und öffnet denselben Dialog. Er sagt, dass X und Y wirklich fahren.
- **Nullen:** Der Dialog nimmt eine Zahl, vorgegeben ist 0. Sind mehrere Koordinatensysteme in Benutzung, fragt er jedes
  Mal, welches gemeint ist, und schlägt keines vor. „Nullpunkte“ zeigt alle samt den letzten Änderungen und nimmt eine
  davon zurück.
- **Strecke messen** schaltet die Istwerte auf eine dritte Anzeige um, die hier bei 0 beginnt. An keinem Nullpunkt ändert
  das etwas.
- **Werkzeuglänge:** „Länge aus Z-Position“ rechnet der Service, gegen eine gemerkte Bezugshöhe und in
  Maschinenkoordinaten. Welches Koordinatensystem und welche Längenkorrektur gerade gelten, spielt keine Rolle.
- **Was steckt?** nennt LinuxCNC das Werkzeug in der Spindel samt Länge. Weicht die Tabelle von dem ab, womit LinuxCNC
  rechnet, steht es über ihr.
- **Frühere Teile** (ADR-0030): Fragt der Startdialog nach einem anderen Teil, steht darunter jeder Bereich, in dem der
  Service noch eines vermutet, in Zahlen und in Worten. Wo noch eines steht, kreuzt man an, den Rest vergisst er, wenn
  jemand die Taste eine Sekunde hält. Danach prüft er noch einmal, und die Haken bleiben. Von Anfang an angekreuzt ist, wo
  auch dieses Programm fräst: Dort steht vielleicht dasselbe Teil.
- **Bearbeiten** ändert immer das Original, geladen bleibt die Laufkopie. Ein Entwurf übersteht den Wechsel der Ansicht
  und das Neuladen der Seite (ADR-0044), die MDI-Zeile samt ihrem Verlauf nur den Wechsel. Über 20 000 Zeilen oder 1 MiB
  lässt sich ein Programm nur ansehen und laden: Jede Taste hielte den Browser zu lange an, und mit ihm „Stopp". Neben
  Hinweisen und Suche bleiben immer mindestens fünf Zeilen Text zu sehen. Was eine Suche findet, rollt ins Bild.
- **Überschreiben und Löschen** nennen dem Service die Fassung, die auf dem Bildschirm stand. Steht dort inzwischen etwas
  anderes, lehnt er ab, und die Oberfläche fragt mit Namen und Folge. Das gilt auch beim Hochladen. Kommt die Ablehnung erst,
  wenn schon eine andere Ansicht offen ist, steht sie in der Meldezeile. Kommt 15 Sekunden lang gar keine Antwort, sagt die
  Ansicht das, und die Tasten sind wieder frei.

## Bildschirmgrößen

Ausgelegt ist der Rahmen für 1280 × 800, benutzbar bis 1024 × 600. Fehlt die Höhe, entfallen zuerst die
aktiven G-Funktionen. Bis 900 Pixel Breite rückt alles unter der Kopfzeile untereinander und rollt. „Stopp"
bleibt auch dann oben rechts und ganz zu sehen. Ein Streifen von 16 Pixeln darunter gehört noch zu „Stopp",
damit ein Finger, der etwas zu tief aufsetzt, nicht trifft, was dort durchrollt.

## Regeln für neue Teile

**Stopp und Kopfzeile**

- Ein zweites „Stopp" gibt es nicht, und nichts verdeckt die Kopfzeile. Dialoge baut `Dialog`, er kennt
  seinen Platz im Rahmen selbst.
- Was anhält, ist ein `StopButton`: Er wirkt beim Drücken und ist nie gesperrt. Ausnahme ist „Pause", wenn es
  nichts anzuhalten gibt.
- Was zur Wahl steht, sind Tasten (`Choice`), nie eine Liste des Browsers. Ist die aufgeklappt, schließt der
  nächste Druck sie nur, auch einer auf „Stopp". Dasselbe gilt für Menüs, Rückfragen und Passwortfelder des
  Browsers. `safety-styles.test.ts` lehnt sie ab.
- Ein Fehler, den niemand fängt, leert in React die ganze Seite, und „Stopp" ist weg. Dafür gibt es `CrashGuard`: Er
  sagt, was die Maschine noch anhält, und lädt die Seite neu. Ein Effekt gibt deshalb nur zurück, womit er aufräumt.
  Neuere Browser liefern aus `scrollIntoView` ein Promise, und daran zerbrach sie. ESLint lehnt es ab.
- Große Listen und Bahnen dürfen die Seite nie anhalten, sonst hängt auch „Stopp". Gezeichnet wird nur, was zu
  sehen ist oder sich geändert hat.

**Tasten und Dialoge**

- Was eine Ansicht tun kann, liegt mit `Softkey` auf einem festen der acht Plätze. Oben hält an, unten setzt
  in Gang. Eine Taste verschwindet nicht, wenn sie gerade nicht geht, sie wird grau.
- Was Achsen bewegt oder etwas Unwiederbringliches tut, braucht eine Rückfrage, die sagt, was geschieht.
  Vorgewählt ist darin kein Knopf, und keine gehaltene Taste bestätigt etwas.
- Bestätigen lässt sich erst, was lange genug zu lesen war: `useSettled` nach 0,7 s, `useReadable` nach 2 s,
  wenn etwas von selbst erscheint.
- Setzt ein Druck Spindel oder Achsen in Gang, während eine Hand in der Maschine sein kann, und fragt nichts
  davor zurück, ist er eine Sekunde zu halten: `HoldButton`, in der Tastenreihe `Softkey` mit `onHeld`. Das
  sind der Werkzeugwechsel (ADR-0027) und „Fortsetzen".
- Verschwindet ein Dialog, nimmt die Seite nur an, was anhält, bis dort 0,7 s lang niemand gedrückt hat, und
  2 s lang, wenn er von selbst verschwand (`closesItself`). Nach „Stopp" zählt jeder weitere Druck, auch einer
  daneben. Das gilt auch für Tasten der Tastatur, die etwas auslösen.
- Der Fokus liegt in einem Dialog auf dem Text, nicht auf einem Knopf. So rollen ihn die Pfeil- und Bildtasten.
- Was fährt, solange jemand hält, endet mit dem Loslassen, gleich was inzwischen aus der Taste wurde. Das
  Loslassen beobachtet deshalb das Fenster, nicht die Taste.
- Was von selbst erscheint oder verschwindet, schiebt keine Taste an einen anderen Platz. `frame-configuration.spec.ts`
  misst es an den Fahrtasten der Inbetriebnahme nach. Ein Hinweis zu einem
  Fenster gehört in dessen Titelzeile (`aside` an `Pane`). Geht beides nicht, schützt `useCover(true)` die Seite
  danach.
- Kommt die Antwort auf ein Kommando erst nach einer Weile, gilt sie nur für das, was dann noch offen ist. Sonst
  tauscht ein spätes Speichern das Programm aus, das jemand inzwischen gewählt hat.
- Neue Kürzel trägt `browser-keys.ts` ein. Alles Übrige bekommt der Browser nicht.

**Werte**

- Die Oberfläche zeigt, was der Status sagt, und schließt nichts selbst.
- Ein fehlender Wert sperrt, was von ihm abhängt. Er zählt nie als „nein" oder „null".
- Werte, die sich ändern, stehen in `frame.css` in der Liste für „blass". Sonst sieht ein alter wie ein neuer
  aus.
- Texte folgen dem Glossar und stehen in `ui/src/i18n/de.ts`.
