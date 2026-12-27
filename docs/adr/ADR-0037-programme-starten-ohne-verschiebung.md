# ADR-0037: Programme starten nur ohne Verschiebung

- Status: angenommen
- Datum: 2026-12-27
- Beziehungen: ändert ADR-0026 (Startprüfung, „Was der Bediener kennt“)

## Kontext

`G52` und `G92` verschieben in LinuxCNC alles, in jedem Nullpunktsystem zugleich. Es gibt nur eine solche
Verschiebung: Das letzte ersetzt in seinen Achsen das davor, und `G92.1` nimmt beides zurück. Sie bleibt nach
`M30` und sogar nach dem Ausschalten. Die [Anleitung von LinuxCNC](https://linuxcnc.org/docs/2.9/html/gcode/coordinates.html)
warnt selbst davor: Nimmt ein Programm sie an seinem Ende nicht zurück, fährt das nächste mit ihr. An anderen
Steuerungen ist das anders. Bei der [TNC 410 von HEIDENHAIN](https://www.manualsdir.com/manuals/798526/heidenhain-tnc-410.html?page=195)
endet eine Nullpunktverschiebung je nach Maschinenparameter mit dem Programm.

Was jemand mit so einer Zeile meint, steht nicht darin. Die Startprüfung versuchte es zuerst zu erraten und
fragte dann nach, wo es nicht zu wissen war (ADR-0026). Elf Gegenprüfungen fanden in jeder Fassung dieser
Regel einen Weg, auf dem ein Programm ohne eine Frage 45 oder 60 mm danebenfuhr (B-124 bis B-174). Die letzte
Fassung fragte außerdem an einem Tag mit `G52` für zwei Teile vor 10 von 11 Starts. Was immer wiederkommt,
liest niemand mehr.

## Entscheidung

**Führe ein Programm mit der Verschiebung, die beim Start gilt, woandershin als ohne sie, ist der Start
gesperrt** (Befund `shift_active`). Der Dialog nennt sie und die Zeile, die sie zurücknimmt: `G92.1`. Woher sie
kommt, spielt keine Rolle, auch nicht, ob sie nur ausgesetzt ist und das Programm sie mit `G92.3` zurückholt.
Ob es auf sie ankommt, sagt der Vergleich der Wege. Ohne Vorschau ist der Start immer gesperrt.

**Im Programm bleibt alles erlaubt.** Setzt es selbst eine, fährt es mit ihr. Nimmt es die vom Start selbst
zurück, bevor es fährt, startet es, und der Dialog weist darauf hin (`shift_ignored`). Lässt es am Ende eine
stehen, sperrt sie den nächsten Start.

**In MDI bleibt sie auch erlaubt.** Zum Messen und zum Fahren von Hand ist sie nützlich.

**Getipptes zählt nie als bekannt.** Setzt eine Zeile in MDI eine Verschiebung, nimmt sie eine zurück oder
setzt sie einen Nullpunkt (`G10`), fragt der nächste Start danach, in jedem Nullpunktsystem, um das es gehen
kann, auch wenn sich keine Zahl geändert hat. Bei `G10` sind das das genannte und das, das gerade gilt: Manche
schreiben immer `P1`. Wer genau die Verschiebung zurücknimmt, die ihm der Startdialog gerade genannt hat, wird
nicht noch einmal gefragt.

**Ein Programm, das selbst nullt, zählt wie getippt.** Setzt es mit `G92` einen Nullpunkt, der an keinem anderen
hängt, also dort, wo das Werkzeug beim Start steht oder wohin es mit `G53` fährt, dann rechnet der Bediener
danach vielleicht damit. Das nächste fräste still beim Nullpunkt von gestern (B-178). Dasselbe gilt für eine
Verschiebung, die es am Ende stehen lässt, ohne selbst mit ihr zu fahren. Eigene Kopien mit `G52` zählen nicht.

**Der Knopf „auf 0 setzen“ nimmt die Verschiebung seiner Achse immer zuerst zurück.** Danach liegt die Null
dort, wo das Werkzeug steht, und bleibt dort.

## Folgen

- Die einfachste Regel, die man sich merken kann: Ein Programm fährt immer von dem Nullpunkt aus, der im
  Startdialog steht. Die Knöpfe kosten keine Frage, Getipptes eine.
- Für ein zweites Teil auf dem Tisch gibt es die anderen Nullpunktsysteme, `G55` bis `G59.3`. Das kostet keine
  Frage. Gemessen wird in einem, das sonst niemand benutzt.
- Wer mit `G92` nullt, muss sich umgewöhnen. Der Dialog sagt, wie es hier geht.
- Ein Programm, das sich auf die Verschiebung eines früheren verlässt, startet nicht mehr. Es muss sie selbst
  setzen.
- Aus der Startprüfung fällt weg, was sie über Verschiebungen wissen musste: mit welcher der Bediener welchen
  Nullpunkt gesehen hat, in welchen Achsen ein Programm mit ihr fährt und in welchen ohne, und die meisten
  Sätze des Dialogs.
- Unbemerkt bleibt, was niemand sehen kann: Wer mit den Knöpfen im falschen System nullt, etwa weil nach dem
  Programmende wieder `G54` gilt, bekommt nur dann eine Frage, wenn das Programm in einem anderen fräst
  (B-176, LP-10). Und nullt ein Programm selbst mit `G10 L20` und schreibt am Ende die alte Zahl zurück,
  sieht das für den Service aus, als wäre nichts gewesen.

## Verworfen

- **Weiter fragen, wo etwas unklar ist** (so umgesetzt bis B-169): Jede Gegenprüfung fand eine neue Vorstellung,
  die jemand von einer Verschiebung haben kann, und die Regeln wurden mit jeder länger.
- **Sie vor jedem Start von selbst zurücknehmen:** Hat jemand mit `G92` am Teil genullt und bestätigt die Frage,
  ohne sie zu lesen, führe das Programm an den alten Nullpunkt. Über eine Sperre kommt niemand hinweg.
- **`G52` und `G92` in MDI verbieten:** Solange kein Programm startet, richten sie nichts an.
- **`DISABLE_G92_PERSISTENCE` in der INI:** LinuxCNC vergisst sie dann nur beim Neustart.
