# ADR-0044: Niemand überschreibt, was er nicht gesehen hat

- Status: angenommen
- Datum: 2027-01-02
- Beziehungen: ergänzt ADR-0018 (Profilverwaltung) und ADR-0026 (Laufkopie)

## Kontext

Der Prüfbericht fand vier Wege, auf denen im Editor eine Stunde Arbeit verschwand (B-40): „Bearbeiten“ legte die
Arbeitskopie jedes Mal neu an, „Prüfen“ speicherte, „Speichern unter“ fragte nicht, und beim Wechsel der Ansicht war der
Text weg. Das ist seit LP-7 behoben. Seit LP-9 liest die Oberfläche vor jedem Speichern, was inzwischen unter dem Namen
steht, und fragt.

Drei Lücken blieben. „Programm hochladen“ ersetzte weiter ohne Frage, was unter diesem Namen stand, und gerade dort heißt
alles `1001.nc`. Zwischen dem Lesen und dem Speichern liegt ein Augenblick, in dem ein anderes Gerät speichern kann. Und
die Regel stand nur in der Oberfläche: Jedes Skript und jeder Agent (LP-16) überschrieb still. An der Maschine heißt das,
dass beim nächsten Laden ein fremdes Programm fährt.

## Entscheidung

**Jeder gespeicherte Text hat eine Fassung,** die Prüfsumme seiner Bytes. Wer ihn liest, bekommt sie mit (Kopf `ETag`).
Wer ihn ersetzt, nennt die, die er gesehen hat (`If-Match`). Steht dort etwas anderes, ändert der Service nichts, antwortet
mit `text_outdated` und nennt die Fassung, die jetzt dort steht. Das gilt für Programme und für Entwürfe von Profilen. Die
Einzelheiten stehen im [Vertrag](../api/README.md#fassung).

**Ohne Angabe wird nur angelegt.** Wer nichts nennt, hat nichts gesehen. Das gilt auch für das Hochladen.

**Löschen ist Ersetzen durch nichts** und verlangt dieselbe Angabe. In der Liste der Profile steht kein Text, aber zu jedem
die Fassung. Und was sich nicht lesen lässt, etwa weil es kein UTF-8 ist, lässt sich trotzdem löschen: Die Ablehnung beim
Lesen nennt seine Fassung. Nur was die Platte selbst nicht hergibt, hat keine. Das geht ohne, denn niemand könnte sie nennen.

**Derselbe Text ist kein Konflikt.** Ging nur die Antwort verloren, gelingt der zweite Versuch.

**Vergleichen und Speichern sind ein Schritt,** und der geschieht im Service. Von zwei Geräten mit derselben Fassung
gewinnt eines, das andere wird gefragt.

**Gefragt wird ein Mensch, mit Namen und Folge.** Nach „Überschreiben“ schickt die Oberfläche genau die Fassung mit, nach
der sie gefragt hat. Kam schon wieder etwas dazwischen, fragt sie noch einmal. Ist der Bediener inzwischen in einer anderen
Ansicht, steht oben in der Meldezeile, dass nichts gespeichert ist. Sonst lüde er danach das alte Programm und hielte es für
das neue.

**Was noch nicht gespeichert ist, übersteht auch ein Neuladen der Seite.** Der Entwurf eines Programms und der eines
Profils liegen im Speicher des Fensters, bis jemand sie speichert oder verwirft. Nötig ist das seit LP-13: Zerbricht die
Anzeige, lädt sie sich von selbst neu, damit „Stopp“ wieder da ist.

## Folgen

- Es gibt keinen Weg mehr, auf dem ein gespeicherter Text ohne Frage verschwindet, auch nicht für fremde Software.
- Ein Skript, das ein Programm aktualisiert, muss es vorher lesen oder mit der Antwort `428` umgehen. Die Köpfe sind die
  aus dem HTTP-Standard, jede Bibliothek kennt sie.
- Wer Dateien am Rechner von Hand in den Ordner kopiert, umgeht den Service. Bemerkt wird das beim nächsten Speichern,
  denn dann passt die Fassung nicht.
- Der Speicher des Fensters endet mit dem Fenster. Nach einem Stromausfall ist ein ungespeicherter Entwurf weg.
- Zum Entwurf eines Profils gehört eine Angabe, sobald jemand ihr Feld verlässt. Was beim Neuladen noch im Feld steht, ohne
  dass es verlassen war, fehlt danach.

## Verworfen

- **Die Datei für alle sperren, solange jemand sie bearbeitet:** Ein Tablet schläft ein, und sie bliebe gesperrt.
- **Die Änderungszeit vergleichen:** Zwei Speicherungen in derselben Millisekunde sähen gleich aus, und eine
  zurückgestellte Uhr genügt für einen Fehler. Die Prüfsumme sagt, worum es geht: ob es derselbe Text ist.
- **Jede ältere Fassung aufheben:** Das hülfe nach einem Irrtum, beantwortet aber nicht, welche gilt. Sichern und
  Zurückspielen kommt mit LP-15.
- **Beide Änderungen zusammenführen:** Bei G-Code entstünde ein Programm, das niemand geschrieben hat.
