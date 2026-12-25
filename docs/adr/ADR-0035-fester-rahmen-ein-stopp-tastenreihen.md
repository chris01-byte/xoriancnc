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

SAFETY: Nach einem Druck auf „Stopp" nimmt die Seite 0,7 s lang nur noch an, was anhält. Wer in der
Aufregung weiterdrückt und danebentrifft, löst nichts aus. Der Platz direkt darunter hält ebenfalls
an oder ist leer.

Bis die Maschine den Stopp ausgeführt hat, steht auf dem Knopf „Hält an". Kommt er nicht an, sagt
das ein Hinweis unter der Kopfzeile, über allem anderen (ADR-0034).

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
| `activity` nicht lesbar | Nicht lesbar | rot |
| `failed` | Störung | rot |
| `estop` | Not-Aus | rot |
| `starting` | Steuerung startet | neutral |
| `off` | Maschine aus | neutral |
| `tool_change` | Werkzeugwechsel | blau |
| `homing` | Referenzfahrt | grün |
| `jogging` | Joggen | grün |
| `program_paused` | Pause | gelb |
| `program` | Programm läuft | grün |
| `moving` | Vorgang läuft | grün |
| `idle`, nicht alle Achsen referenziert | Nicht referenziert | gelb |
| `idle` | Bereit | neutral |

Die Farben bedeuten, was sie an Maschinen nach IEC 60204-1 bedeuten: Rot Gefahr oder Störung, Gelb
ungewöhnlich, Grün in Betrieb, Blau „der Bediener muss etwas tun", alles andere neutral. Zeichen und
Wort sagen dasselbe, damit niemand auf die Farbe angewiesen ist. Die zweite Zeile sagt, was zu tun
ist.

### Tastenreihen

Was sich in einer Ansicht tun lässt, liegt rechts am Rand auf acht festen Plätzen. Eine Taste wechselt
ihren Platz nie, auch nicht, wenn sie gerade nicht geht.

SAFETY: Oben hält an, unten setzt in Gang. Direkt unter „Stopp" liegt „Pause", „Maschine
ausschalten" oder nichts, „Start" und „Maschine einschalten" ganz unten, so weit weg wie möglich.

### Bewegungen brauchen eine Absicht

- **Referenzfahrt:** Eine Rückfrage nennt Reihenfolge und Richtung aus dem Profil, etwa „1. Z nach
  oben, 2. X und Y nach minus" (B-43).
- **Joggen:** Es gibt ein Tastenkreuz statt zwei. Auf jeder Taste steht, was sie tut: ein Schritt oder
  dauernd. Die Geschwindigkeit ist wählbar, 10, 50 oder 100 % der Grenze aus dem Profil, je Achse.
  Nach jedem Einschalten steht sie wieder auf 10 % (B-45). SAFETY: Solange eine Achse „Dauernd" fährt,
  lässt sich beides nicht umstellen, und das Loslassen beobachtet das Fenster, nicht die Taste. Im Versuch
  wurde aus der gehaltenen Taste durch einen Mausklick „1 mm". Die wusste nichts mehr vom Loslassen, und
  die Achse fuhr weiter.
- **Koordinatensystem:** neun Tasten statt einer Liste.

SAFETY: Listen des Browsers gibt es nirgends mehr. Solange eine aufgeklappt ist, schließt der nächste Druck
sie nur, auch wenn er „Stopp" galt. Alles, was zur Wahl steht, hat eine eigene Taste (`Choice`). Bleibt die
Dateiauswahl beim Hochladen: Das Fenster gehört dem Betriebssystem, und solange es offen ist, erreicht kein
Druck die Seite. Der Kiosk braucht dafür einen anderen Weg (LP-15).

### Tasten

Kürzel gibt es für „Stopp" (Esc) und für die Ansichten (F1 bis F6), nicht für Bewegungen und
Bestätigungen. Esc hält immer an, auch in einem Textfeld, und bricht zugleich jede Rückfrage ab. So
ist es auch in AXIS, der Oberfläche von LinuxCNC. Das Fahren mit Pfeiltasten bleibt, muss aber weiter
eigens eingeschaltet werden (ADR-0034). Die Tasten tun dann dasselbe wie das Tastenkreuz.

### Meldungen

Die Meldungszeile zeigt die neueste Warnung oder Störung, bis jemand sie gelesen hat, sonst die neueste
Meldung. Ein abgelehntes Kommando steht dort zuerst. Ein Druck darauf öffnet die ganze Liste.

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
Zustand, neben jedem Dialog und auf jeder Bildschirmgröße ganz zu sehen und zu treffen ist, und dass die
wichtigsten Abläufe am echten LinuxCNC gehen. Playwright ist nur ein Werkzeug zum Testen (Apache-2.0)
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
