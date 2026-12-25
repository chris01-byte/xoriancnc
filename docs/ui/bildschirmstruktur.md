# Bildschirm

So ist die Oberfläche aufgebaut, und so verhält sie sich. Warum, steht in
[ADR-0035](../adr/ADR-0035-fester-rahmen-ein-stopp-tastenreihen.md). Das Aussehen regelt
[`gestaltung.md`](gestaltung.md), die Tasten nennt [`tastenkuerzel.md`](tastenkuerzel.md).

Touch, Maus und Tastatur sind gleichwertig (ADR-0004). Nichts geht nur mit dem Mauszeiger darüber.

## Der feste Rahmen

Die Seite selbst rollt nie. Was hier steht, steht in jeder Ansicht an derselben Stelle.

| Bereich | Inhalt |
|---|---|
| oben links | **Zustandsfeld:** was die Maschine tut, mit Farbe, Zeichen und Wort. Die zweite Zeile sagt, was zu tun ist |
| oben Mitte | geladenes Programm mit Stand, Satz, Restzeit und Fortschritt, darunter die **Meldungszeile** |
| oben rechts | **„Stopp"** |
| links | **Istwerte** mit Restweg und Referenz, darunter Werkzeug (T), Vorschub (F), Spindel (S) und Eilgang (G0) mit ihren Overrides, darunter die aktiven G-Funktionen |
| Mitte | die gewählte Ansicht |
| rechts | senkrechte Tastenreihe: was sich in dieser Ansicht tun lässt |
| unten | waagerechte Tastenreihe: die sechs Ansichten, dazu Uhr und Umschalter hell/dunkel |

**„Stopp"** hält alles an: Programm, MDI, Joggen, Referenzfahrt. Es gibt genau eines, es ist nie gesperrt,
und nichts verdeckt es. Es wirkt beim Drücken, nicht erst beim Loslassen. Bis die Maschine es ausgeführt
hat, steht „Hält an" darauf. „Stopp" ist kein Not-Aus: Es braucht Software, Netz und LinuxCNC. Den Not-Aus
zeigt die Oberfläche nur an, auslösen kann sie ihn nicht. Eine Ausnahme gibt es: Solange beim Hochladen die
Dateiauswahl des Betriebssystems offen ist, erreicht kein Druck die Seite, auch keiner auf „Stopp".

**Die Meldungszeile** zeigt ein abgelehntes Kommando, sonst die neueste ungelesene Störung oder Warnung,
sonst die neueste Meldung. Ein Druck öffnet die ganze Liste und macht damit alles gelesen. Eine Meldung
sagt, was war. Worauf die Maschine wartet, sagt das Zustandsfeld.

## Was über der Seite liegt

Alles beginnt unter der Kopfzeile. Zustand und „Stopp" bleiben also immer zu sehen.

- **Dialoge** liegen neben den Istwerten. Solange einer offen ist, lässt sich nur der oberste bedienen.
- **„Keine Verbindung zur Maschine"** erscheint, sobald die Werte 2 s alt sind, und deckt alles zu. Kein
  alter Wert ist mehr zu lesen (ADR-0034). Schon ab einer halben Sekunde sind die Werte blass.
- **„Stopp nicht zugestellt", „nicht bestätigt", „nicht ausgeführt"** liegt über allem anderen, auch über
  der Anmeldung. „Gelesen" geht erst, wenn 3 s lang niemand gedrückt hat.

In der Ansicht selbst, über ihrem Inhalt, stehen „Steuerung ausgefallen" mit Ursache und Neustart und
„Nicht lesbar" mit den Angaben, die gerade fehlen. An deren Stelle steht „—".

## Die Ansichten

| Ansicht | Taste | Inhalt |
|---|---|---|
| Einrichten | F1 | Tastenkreuz mit Schrittweite und Geschwindigkeit, Nullpunkte je Achse, neun Koordinatensysteme, Referenzfahrt, Antasten (gesperrt bis LP-11) |
| Ausführen | F2 | Bahnvorschau, der laufende Satz mit seinen Nachbarn, Start, Pause, Fortsetzen, Einzelsatz |
| Werkzeuge | F3 | Werkzeugtabelle, Anlegen, Ändern, Löschen, Länge messen (gesperrt bis LP-11) |
| Programm | F4 | Dateien, Text mit Zeilennummern, Bearbeiten, Prüfen, Laden, MDI-Eingabe |
| Diagnose | F5 | Schalter und Eingänge, Freigabekette, Verbindungen, Umrichter, Protokoll |
| Konfiguration | F6 | Maschinenprofile mit Assistent und Expertenmodus, hinter einer Rückfrage |

Der übliche Weg: Einschalten → Referenzfahrt → Nullpunkte → Werkzeuge → Programm laden → Vorschau ansehen →
Start.

- **Referenzfahrt:** Eine Rückfrage nennt, welche Achse zuerst wohin fährt.
- **Joggen:** Auf jeder Taste steht, was ein Druck bewirkt: ein Schritt, oder „Dauernd", solange jemand
  hält. Solange eine Achse so fährt, lassen sich Schrittweite und Geschwindigkeit nicht umstellen. Nach jedem
  Einschalten gilt wieder die kleinste Geschwindigkeit, 10 % der Grenze aus dem Profil.
- **Start** öffnet den Startdialog mit dem Ergebnis der Startprüfung (ADR-0026).
- **Bearbeiten** ändert immer das Original, geladen bleibt die Laufkopie. Ein Entwurf übersteht den Wechsel
  der Ansicht, aber nicht das Neuladen der Seite. Über 20 000 Zeilen oder 1 MiB lässt sich ein Programm nur
  ansehen und laden: Jede Taste hielte den Browser zu lange an, und mit ihm „Stopp".

## Bildschirmgrößen

Ausgelegt ist der Rahmen für 1280 × 800, benutzbar bis 1024 × 600. Fehlt die Höhe, entfallen zuerst die
aktiven G-Funktionen. Bis 900 Pixel Breite rückt alles unter der Kopfzeile untereinander und rollt. „Stopp"
bleibt auch dann oben rechts und ganz zu sehen.

## Regeln für neue Teile

**Stopp und Kopfzeile**

- Ein zweites „Stopp" gibt es nicht, und nichts verdeckt die Kopfzeile. Dialoge baut `Dialog`, er kennt
  seinen Platz im Rahmen selbst.
- Was anhält, ist ein `StopButton`: Er wirkt beim Drücken und ist nie gesperrt. Ausnahme ist „Pause", wenn es
  nichts anzuhalten gibt.
- Was zur Wahl steht, sind Tasten (`Choice`), nie eine Liste des Browsers. Ist die aufgeklappt, schließt der
  nächste Druck sie nur, auch einer auf „Stopp".
- Große Listen und Bahnen dürfen die Seite nie anhalten, sonst hängt auch „Stopp". Gezeichnet wird nur, was zu
  sehen ist oder sich geändert hat.

**Tasten und Dialoge**

- Was eine Ansicht tun kann, liegt mit `Softkey` auf einem festen der acht Plätze. Oben hält an, unten setzt
  in Gang. Eine Taste verschwindet nicht, wenn sie gerade nicht geht, sie wird grau.
- Was Achsen bewegt oder etwas Unwiederbringliches tut, braucht eine Rückfrage, die sagt, was geschieht.
  Vorgewählt ist darin kein Knopf, und keine gehaltene Taste bestätigt etwas.
- Bestätigen lässt sich erst, was lange genug zu lesen war: `useSettled` nach 0,7 s, `useReadable` nach 2 s,
  wenn etwas von selbst erscheint.
- Setzt ein Druck Spindel oder Achsen in Gang, während eine Hand in der Maschine sein kann, ist er eine
  Sekunde zu halten: `HoldButton`. Bisher ist das nur der Werkzeugwechsel (ADR-0027).
- Verschwindet ein Dialog, nimmt die Seite nur an, was anhält, bis dort 0,7 s lang niemand gedrückt hat, und
  2 s lang, wenn er von selbst verschwand (`closesItself`). Nach „Stopp" ist es genauso.
- Was fährt, solange jemand hält, endet mit dem Loslassen, gleich was inzwischen aus der Taste wurde. Das
  Loslassen beobachtet deshalb das Fenster, nicht die Taste.

**Werte**

- Die Oberfläche zeigt, was der Status sagt, und schließt nichts selbst.
- Ein fehlender Wert sperrt, was von ihm abhängt. Er zählt nie als „nein" oder „null".
- Werte, die sich ändern, stehen in `frame.css` in der Liste für „blass". Sonst sieht ein alter wie ein neuer
  aus.
- Texte folgen dem Glossar und stehen in `ui/src/i18n/de.ts`.
