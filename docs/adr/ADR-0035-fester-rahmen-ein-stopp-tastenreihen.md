# ADR-0035: Fester Rahmen, ein „Stopp", Tastenreihen

- Status: angenommen
- Datum: 2026-12-25
- Beziehungen: ändert ADR-0004 (Tastenkürzel) und ADR-0034 (Tafeln und stehen bleibende Knöpfe),
  ergänzt ADR-0027 (Dialog zum Werkzeugwechsel). Behebt B-17, B-51 und den Rest von B-43. Das
  Aussehen regelt ADR-0036

## Kontext

„Stopp" gab es nur unter „Ausführen", und auf kleinen Bildschirmen musste man auch dort erst
rollen (B-17). Not-Aus stand so klein da wie jede andere Angabe (B-51).

Weil „Stopp" auf der Seite nicht immer zu sehen war, bekam nach und nach alles, was die Seite
verdeckte, ein eigenes: die Tafel „Keine Verbindung", der Hinweis „Stopp nicht zugestellt", der
Werkzeugwechsel. Damit verschwand „Stopp" aber auch wieder von selbst, und in LP-5 und LP-6 fand
jede Nachprüfung einen neuen Fall, in dem ein Druck darauf ins Leere ging, etwas anderes auslöste
oder ein laufendes Programm grundlos abbrach (B-106).

## Entscheidung

### Der Rahmen steht fest

Die Seite selbst rollt nie. Nur in der Mitte rollt, was nicht hineinpasst.

| Bereich | Inhalt |
|---|---|
| oben links | **Zustandsfeld:** was die Maschine tut, als Farbe, Zeichen und Wort |
| oben Mitte | geladenes Programm mit Satz, Restzeit und Fortschritt, darunter die Meldungszeile |
| oben rechts | **„Stopp"** |
| links | Istwerte, darunter Werkzeug, Vorschub und Spindel mit den Overrides |
| Mitte | die gewählte Ansicht |
| rechts | senkrechte Tastenreihe: was sich in dieser Ansicht tun lässt |
| unten | waagerechte Tastenreihe: die sechs Ansichten |

So teilen auch die Steuerungen den Bildschirm auf, an denen Zerspaner gelernt haben. Wer daran
gearbeitet hat, findet sich zurecht.

### Es gibt genau ein „Stopp"

SAFETY: Es liegt immer an derselben Stelle, ist mindestens 200 × 88 Pixel groß und nie gesperrt.
Kein Dialog, keine Tafel und kein Hinweis verdeckt es, und nichts anderes heißt so. Es hält alles an:
Programm, MDI, Joggen, Referenzfahrt. Damit verschwindet es nie unter einer Hand, die schon
unterwegs ist, und niemand muss suchen.

SAFETY: Ein Druck auf diese Fläche hält an, was der Browser auch als getroffen meldet. Hält jemand in
der Bahnvorschau eine Maustaste, schickt er jede weitere sonst dorthin.

SAFETY: Nach einem Druck auf „Stopp" nimmt die Seite nur noch an, was anhält, mit Finger, Maus und Tastatur,
bis 0,7 s lang niemand mehr drückt, gleich wo. Wer in der Aufregung weiterhämmert und danebentrifft, löst
nichts aus. Zählte nur ein Druck auf „Stopp" selbst, führte der fünfte, 30 Pixel zu tief, die MDI-Zeile aus.
Nach Esc traf sonst die nächste Taste den Knopf, der gerade den Fokus hatte, und auch das Loslassen der
Leertaste drückt noch eine Taste. Weiterschreiben darf man, ausführen nicht.

SAFETY: Direkt unter „Stopp" liegt nur, was ebenfalls anhält, oder nichts. Bis 900 Pixel Breite rollt der
Inhalt darunter hindurch. Dort gehört ein Streifen von 16 Pixeln noch zu „Stopp", auch wenn man es ihm nicht
ansieht. Am Telefon trennt die Meldungszeile. Der Streifen war erst nur leer. Der Browser rückt einen Finger
aber auf die nächste Taste, wenn er nichts trifft, und das war „Zeile ausführen".

Bis die Maschine den Stopp ausgeführt hat, steht auf dem Knopf „Hält an". Kommt er nicht an, sagt
das ein Hinweis unter der Kopfzeile, über allem anderen (ADR-0034). SAFETY: Er liegt neben der Tastenreihe,
nicht auf ihr, denn „Maschine ausschalten" und „Pause" helfen jetzt vielleicht noch. Sein „Gelesen" liegt nie
unter „Stopp": Wer dort weiterdrückt, soll die Warnung nicht ungelesen schließen.

Nur wer nichts anhalten darf, sieht statt des Knopfs, warum: ein Beobachter und jemand, der sich erst
anmelden muss. Ein „Stopp", das nichts bewirkt, wäre schlimmer als keines.

### Dialoge liegen unter der Kopfzeile

Zustand, „Stopp" und, wo der Platz reicht, die Istwerte bleiben neben jedem Dialog zu sehen. Alles andere
ist so lange gesperrt, auch für die Tastatur. Liegen zwei übereinander, lässt sich nur der oberste bedienen.
Nimmt ein Dialog der Seite den Fokus, dann nie dem „Stopp".

Der Werkzeugwechsel hat keinen eigenen Knopf zum Abbrechen mehr. Er sagt, dass „Stopp" abbricht.

### Das Zustandsfeld sagt, was ist und was zu tun ist

Die erste zutreffende Zeile gilt. Alles steht im Status des Service, die Oberfläche schließt nichts.

| Bedingung | Wort | Farbe |
|---|---|---|
| Anmeldung verlangt | Anmeldung nötig | neutral |
| Werte älter als 2 s | Keine Verbindung | rot, gestreift |
| `activity` oder `link` nicht lesbar | Nicht lesbar | rot |
| `failed` | Störung | rot |
| `estop` | Not-Aus | rot |
| `starting` | Steuerung startet | neutral |
| `off` | Maschine aus | neutral |
| `tool_change` | Werkzeugwechsel | blau |
| `homing` | Referenzfahrt | grün |
| `jogging` | Joggen | grün |
| `program_paused` | Pause | gelb |
| `program`, `z_lock` gesetzt | Probelauf | grün |
| `program`, `mode` ist `z_locked` und `z_lock` nicht gesetzt, oder `safe_approach` vor dem ersten Satz | Vorgang läuft | grün |
| `program` | Programm läuft | grün |
| `moving` | Vorgang läuft | grün |
| `idle`, `homed` nicht lesbar | Nicht lesbar | gelb |
| `idle`, nicht alle Achsen referenziert | Nicht referenziert | gelb |
| `idle` | Bereit | neutral |

Die Farben bedeuten, was sie an Maschinen nach IEC 60204-1 bedeuten: Rot Gefahr oder Störung, Gelb
ungewöhnlich, Grün in Betrieb, Blau „der Bediener muss etwas tun", alles andere neutral. Zeichen und
Wort sagen dasselbe, damit niemand auf die Farbe angewiesen ist. Die zweite Zeile sagt, was zu tun
ist, was sich bewegt oder was gerade nicht zu lesen ist.

Was die Spindel tut, sagt die zweite Zeile immer mit, wenn sich etwas bewegen kann:

| Von LinuxCNC | Umrichter misst Drehung | misst Stillstand | misst nichts Aktuelles |
|---|---|---|---|
| eingeschaltet | Spindel dreht | Spindel ein, aber steht | Spindel ein |
| ausgeschaltet | Spindel läuft noch aus | Spindel steht | Spindel aus oder im Auslauf |

SAFETY: „Spindel steht" heißt es also nur, wenn es gemessen ist, und zwar nach dem letzten Ein- oder
Ausschalten (ADR-0027). Ausgeschaltet läuft sie noch aus, aus 24000 U/min mehrere Sekunden lang. Nach
„Not-Aus", „Maschine aus", einem Ausfall und ohne Referenz steht deshalb „Vorsicht, die Spindel dreht noch"
da, vor allem anderen, auch vor dem, was sich nicht lesen lässt. Dann greift jemand hinein. Nimmt der Not-Aus
dem Umrichter den Strom, fehlt der Messwert: Dann heißt es „Spindel aus oder im Auslauf".

SAFETY: Was sich nicht lesen lässt, meldet nur diese Zeile und nicht mehr ein Balken über der Ansicht. Der
schob am Telefon alle Tasten nach unten. Verschwand er von selbst, lag „Z minus", wo eben noch „Z plus" war.
Ausführlich steht es in der Diagnose. Neutral bleibt das Feld dann nicht, es wird gelb. Was fährt, behält
seine Farbe.

### Tastenreihen

Was sich in einer Ansicht tun lässt, liegt rechts am Rand auf acht festen Plätzen. Eine Taste wechselt
ihren Platz nie, auch nicht, wenn sie gerade nicht geht. Eine Ausnahme: Wer in „Programm" einen Text
bearbeitet, bekommt dafür eigene Tasten. Keine davon bewegt etwas.

SAFETY: Oben hält an, unten setzt in Gang. Direkt unter „Stopp" liegt „Pause", „Maschine
ausschalten" oder nichts, „Start" und „Maschine einschalten" ganz unten, so weit weg wie möglich.

### Bewegungen brauchen eine Absicht

- **Referenzfahrt:** Eine Rückfrage nennt Reihenfolge und Richtung aus dem Profil, etwa „1. Z nach
  oben, 2. X und Y nach minus" (B-43). SAFETY: Von einem Schalter, der schon ausgelöst ist, fährt LinuxCNC
  zuerst weg, also andersherum. Die Rückfrage nennt dann den wirklichen Weg und verlangt, dass jemand
  nachgesehen hat (ADR-0025). Der Haken gilt nur, solange der Schalter zu lesen ist und niemand anderes
  fährt. Geht ein ausgelöster Schalter aus, obwohl nichts fuhr, ist sein Kabel wohl lose, und die Rückfrage
  lässt sich nicht mehr bestätigen: Die Achse führe sonst von ihrem Schalter aus in den Anschlag.
- **Fortsetzen:** Die Taste ist eine Sekunde zu halten. Danach laufen Achsen und Spindel sofort weiter, und
  eine Rückfrage davor gibt es nicht. SAFETY: Bis der Service antwortet, steht „Geht weiter" da, und die Taste
  ist gesperrt. Auf einer trägen Leitung hielt sonst jemand ein zweites Mal, und das Programm lief über das
  nächste `M0` hinweg. Esc beendet jedes Halten.
- **Regler für Vorschub, Spindel und Eilgang:** SAFETY: Sie folgen nur, wenn jemand den Griff zur Seite zieht,
  mindestens doppelt so weit wie nach oben oder unten. Der Regler des Browsers springt dorthin, wo man ihn
  berührt. Ein Wischen über die Seite oder ein Druck knapp neben „Stopp" stellte Vorschub oder Spindel auf
  190 %, ein schräges Wischen über den Griff auf 116 %.
- **MDI:** Solange eine Zeile unterwegs ist, geht keine zweite hinaus, und eine gehaltene Eingabetaste wirkt
  einmal. SAFETY: Auf einer langsamen Leitung fuhr `G91 G0 X10` sonst mehrmals. Reißt die Verbindung ab, bevor
  die Antwort kommt, steht an der Zeile, dass sie vielleicht schon ausgeführt ist.
- **Joggen:** Es gibt ein Tastenkreuz statt zwei. Auf jeder Taste steht, was sie tut: ein Schritt oder
  dauernd. Die Geschwindigkeit ist wählbar, 10, 50 oder 100 % der Grenze aus dem Profil, je Achse.
  Nach jedem Einschalten steht sie wieder auf 10 % (B-45). SAFETY: Solange eine Achse „Dauernd" fährt,
  lässt sich beides nicht umstellen, und das Loslassen beobachtet das Fenster, nicht die Taste. Im Versuch
  wurde aus der gehaltenen Taste durch einen Mausklick „1 mm". Die wusste nichts mehr vom Loslassen, und
  die Achse fuhr weiter. Hinweise dazu stehen in der Titelzeile. Unter dem Tastenkreuz verschoben sie beim
  Kommen und Gehen die Tasten, und wo „Maschine einschalten" lag, war eben noch eine andere.
- **Koordinatensystem:** neun Tasten statt einer Liste. SAFETY: Ein Nullpunkt lässt sich nur setzen, solange
  zu lesen ist, welcher es wäre.

SAFETY: Listen des Browsers gibt es nirgends mehr. Solange eine aufgeklappt ist, schließt der nächste Druck
sie nur, auch wenn er „Stopp" galt. Alles, was zur Wahl steht, hat eine eigene Taste (`Choice`). Bleibt die
Dateiauswahl beim Hochladen: Das Fenster gehört dem Betriebssystem, und solange es offen ist, erreicht kein
Druck die Seite. Der Kiosk braucht dafür einen anderen Weg (LP-15).

SAFETY: Dasselbe gilt für Menüs und Blasen des Browsers. Das Menü der rechten Maustaste öffnet sich nirgends,
auch nicht in Textfeldern. Der Zugangsschlüssel steht in einem gewöhnlichen Textfeld mit verdeckten Zeichen, sonst böte der
Browser an, sie zu speichern, in einer Blase genau auf „Stopp". Eine Ausnahme bleibt: „Protokoll speichern"
in der Diagnose zeigt die Blase für Downloads. Der nächste Druck schließt sie nur (LP-15).

### Tasten

Kürzel gibt es für „Stopp" (Esc) und für die Ansichten (F1 bis F6), nicht für Bewegungen und
Bestätigungen. Esc hält immer an, auch in einem Textfeld, und bricht zugleich jede Rückfrage ab. So
ist es auch in AXIS, der Oberfläche von LinuxCNC. Das Fahren mit Pfeiltasten bleibt, muss aber weiter
eigens eingeschaltet werden (ADR-0034). Die Tasten tun dann dasselbe wie das Tastenkreuz.

SAFETY: Kürzel des Browsers wirken nicht: F1 bis F12 außer F11, dazu alles mit Strg oder Alt, womit er etwas
über die Seite legt oder sie verlässt. F7 liegt neben F6. Chromium fragt dann nach der „Tastaturnavigation",
und keiner von 20 Drücken auf „Stopp" hielt an, nach Strg+P ebenso wenig, nach Strg+F nur die unteren 20 Pixel
des Knopfs. Kopieren, Einfügen, Vergrößern und Neuladen gehen weiter. Drei behält Chromium in einem
gewöhnlichen Fenster für sich: Strg+T, Strg+N und Strg+W öffnen oder schließen ein Fenster. Im Vollbild, also
im Kiosk, bekommt die Seite auch sie.

### Meldungen

Die Meldungszeile zeigt die neueste Störung, die noch niemand gelesen hat, dann die neueste Warnung, sonst die
neueste Meldung. Ein abgelehntes Kommando steht dort mit seiner Uhrzeit, bis eine Warnung danach kommt.
SAFETY: Eine ungelesene Störung verdeckt es nie. Fällt beim Joggen ein Antrieb aus, lehnt der Service die
nächste Erneuerung ab, und „Kommando abgelehnt" stand dort statt des Grundes. Ein Druck darauf öffnet die
ganze Liste.

Warum etwas abgelehnt ist, sagt der Satz des Service. Die eigenen Texte der Oberfläche gelten nur, wo er keinen
schickt. SAFETY: Zuerst stand sein Satz nur bei vier Gründen da. Als MDI Zeilen aus einem fünften ablehnte, las der
Bediener, die Funktion sei „in dieser Version gesperrt" (B-286). Eine Ausnahme bleibt: Ist die Steuerung ausgefallen, steht
der eigene vorn, sonst wäre „Not-Aus drücken" hinter der Ursache abgeschnitten. Die steht groß daneben.

### Große Programme

Gezeichnet werden nur die Zeilen, die zu sehen sind. Bearbeiten lassen sich Programme bis 20 000 Zeilen und
1 MiB. SAFETY: Darüber hängt das Textfeld des Browsers bei jeder Taste zu lange, im Versuch 80 ms bei 40 000
und 200 ms bei 100 000 Zeilen, auch ganz ohne unseren Code. So lange kommt auch kein Druck auf „Stopp" an.

### Kleine Bildschirme

Ausgelegt ist der Rahmen für 1280 × 800, benutzbar bis 1024 × 600. Bis 900 Pixel Breite, etwa am Telefon,
rückt alles unter der Kopfzeile untereinander und rollt. „Stopp" bleibt oben rechts und ist dann mindestens
140 × 80 Pixel groß.

### Geprüft wird im echten Browser

`ui/browser-tests/` prüft mit Playwright, was jsdom nicht kann: dass „Stopp" in jeder Ansicht, in jedem
Zustand, neben jedem Dialog und auf jeder Bildschirmgröße ganz zu sehen und zu treffen ist, was Wischen,
Verfehlen und gehaltene Tasten bewirken, und dass die wichtigsten Abläufe am echten LinuxCNC gehen. Was der
Browser außerhalb der Seite zeichnet, etwa Menüs und Blasen, sieht kein solcher Test. Playwright ist nur ein Werkzeug zum Testen (Apache-2.0)
und liegt in einem eigenen Paket, damit der Maschinenrechner es nicht mitinstalliert.

## Verworfen

- **Mehrere „Stopp", die sich ablösen (ADR-0034, LP-5 und LP-6):** Jede Ablösung war eine neue Lücke.
- **„Stopp" im Dialog zum Werkzeugwechsel behalten:** Er läge dort, wo eben noch der Knopf zum
  Bestätigen war, und verschwände mit dem Dialog.
- **Tastenkürzel für jede Aktion (ADR-0004):** Dieselben Tasten bedienen Listen, Regler und Text.
- **Ein Knopf für Ein und Aus:** Wer zweimal drückt, um sicher auszuschalten, schaltete wieder ein.

## Konsequenzen

- Es entfallen die Tafel „Stopp gedrückt", das 2 s lang stehen bleibende „Stopp", das „Stopp" in der
  Bildmitte und im Hinweis und das Weiterreichen des Fokus.
- Wer eine Ansicht baut, legt ihre Aktionen in die Tastenreihe und verdeckt die Kopfzeile nie.
- Esc verlässt kein Textfeld mehr, sondern hält an. Das steht auf dem Knopf.
- „Stopp" auf dem Bildschirm ist kein Not-Aus. Es braucht Software, Netz und LinuxCNC.
