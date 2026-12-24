# ADR-0026: Vorschau im eigenen Prozess, Laufkopie und Startprüfung

- Status: angenommen
- Datum: 2026-12-24
- Beziehungen: ergänzt ADR-0006 und ADR-0013, ändert ADR-0020 (die Arbeitskopie entfällt).
  Behebt B-36, B-38, B-44, B-62, B-71 bis B-80, B-82 und B-83, dazu die Reste von B-11 und
  B-29

## Kontext

Ein Programm startete ungeprüft. Ob es in den Verfahrweg passt, ob seine Werkzeuge in der
Tabelle stehen und welcher Nullpunkt gilt, zeigte sich erst beim Fräsen. Die geladene Datei
ließ sich im Lauf löschen. Fortschritt und Restzeit rechneten mit der Zeilennummer und
waren in Schleifen falsch.

Die Vorschau lief im Service. Ein Endlosprogramm blockierte ihn und füllte den Speicher.
Am echten LinuxCNC 2.9.4 zeigten sich weitere Folgen:

- Sie schrieb bei jedem Aufruf in die Parameterdatei der laufenden Steuerung.
- Sie teilte sich mit LinuxCNC die Werkzeugdaten und deren Sperre. Endet ein Prozess, der
  diese Sperre gerade hält, steht `milltask`, und nach 0,6 s fällt die Steuerung aus. Eine
  Vorschau nach Ablauf einer Frist zu beenden, hätte also die Maschine angehalten.
- Hatte die Werkzeugtabelle Lücken in den Taschennummern, nahm sie falsche Werkzeuge.
- LinuxCNC deutet den Namen eines Unterprogramms (`o<…>`) wie eine Shell. Ein Programm kann
  so beliebige Befehle des Rechners ausführen, auch schon in der Vorschau.

## Entscheidung

### Jede Vorschau bekommt einen eigenen Prozess

Er teilt mit LinuxCNC nichts: weder Status noch HAL noch Werkzeugdaten. Parameterdatei,
INI und Werkzeugtabelle bekommt er als eigene Kopien. Deshalb darf er jederzeit enden, auch
hart, und braucht kein laufendes LinuxCNC.

| Grenze | Wert |
|---|---|
| Rechenzeit | 15 s |
| Speicher | 600 MiB |
| Bahn | zwei Millionen Punkte |
| Priorität | niedriger als alles andere |

Der Service reicht die fertige Vorschau als Datei weiter, ohne sie zu lesen. Er merkt sich
die letzten Ergebnisse, auch Fehlschläge. Ein Ergebnis gilt, solange Programm, Nullpunkte,
Werkzeuge und Startlage gleich sind. Zum geladenen Programm zählt nur der neueste Auftrag,
ältere bricht er ab. Sonst hielte ein Endlosprogramm nach jedem geänderten Nullpunkt 15 s
lang einen Platz besetzt, und die Startprüfung käme erst danach an die Reihe.

**Die Vorschau beginnt dort, wo das Programm begänne:** mit der Solllage der Achsen, dem
Nullpunktsystem, dem Werkzeug in der Spindel und seiner Längenkorrektur. Ein Programm, das
mit einem relativen Weg anfängt oder eine Achse nicht nennt, führe sonst woandershin. Die
Werkzeuglängen kommen aus dem Speicher von LinuxCNC: `G10 L1` ändert sie dort, ohne dass die
Tabelle des Service davon weiß. Die gemessene Lage taugt nicht, sie liegt an jeder
wirklichen Achse ein paar Mikrometer daneben.

**Unterwegs erfährt der Interpreter, wo die Achsen stehen.** Nach jedem Werkzeugwechsel
fragt er danach. LinuxCNC antwortet aus dem Betrieb, das Vorschaumodul kennt nur das Ende
der letzten Geraden, im damaligen Nullpunkt und in der damaligen Einheit. Relative Wege
nach einem Bogen, eine Länge in der Zeile des Wechsels und Zollprogramme gingen deshalb
woandershin (B-82). Der Vorschauprozess trägt die Lage nach.

**Werte von früher findet ein zweiter Durchgang.** Ein Parameter wie `#100` behält seinen
Wert über Programme hinweg. Ob ein Programm ihn setzt, bevor es ihn liest, hängt von
Bedingungen und Schleifen ab. Am Text allein ist das nicht zu erkennen: Geprüft war X 30,
gefahren wurde X 120 (B-83). Benutzt ein Programm Parameter, liest es der Vorschauprozess
deshalb zweimal, einmal mit anderen Werten für alles, was von früher übrig sein kann.
Unterscheiden sich Bahn, Vorschub, Drehzahl oder Werkzeug, verlangt die Startprüfung eine
Bestätigung.

### Laufkopie

Beim Laden entsteht eine Kopie mit Prüfsumme. Nur sie öffnet LinuxCNC. Das Original darf
jederzeit bearbeitet oder gelöscht werden, der Status sagt dann, dass es von der geladenen
Fassung abweicht. Die Laufkopie liegt im Arbeitsspeicher: LinuxCNC liest sie während des
Laufs, und eine stockende Festplatte hielte die Maschine an (ADR-0024).

### Startprüfung

`program.check` rechnet die Vorschau vom jetzigen Stand aus und liefert Befunde:

| Befund (`code`) | Folge |
|---|---|
| `travel_exceeded`: Die Bahn verlässt den Verfahrweg einer Achse | Start gesperrt |
| `tool_missing`: Ein Werkzeug steht nicht in der Tabelle, auch das schon eingesetzte | Start gesperrt |
| `unsafe_code`: Das Programm schreibt Dateien oder führt Befehle aus | Start gesperrt |
| `unsupported_code`: `M61`, `M99` im Hauptprogramm, `M100` bis `M199` oder `M6` ohne `T` | Start gesperrt |
| `tool_length_zero`: LinuxCNC rechnet mit der Länge 0, weil sie in der Tabelle fehlt oder laut Steuerung kein Werkzeug steckt | bestätigen |
| `tool_length_mismatch`: Ein Werkzeug arbeitet mit der Länge eines anderen, oder das `H` ist falsch | bestätigen |
| `tool_table_changed`: Das Programm ändert Werkzeuglängen mit `G10 L1` | bestätigen |
| `wcs_changed`: Es gilt ein anderes Nullpunktsystem als zuletzt | bestätigen |
| `probing`: Das Programm tastet an, die Bahn danach ist unbekannt | bestätigen |
| `tapping`: Gewinde mit `G33.1`, beim Umkehren läuft die Spindel nach | bestätigen |
| `unset_parameter`: Die Bahn hängt von einem Wert ab, den das Programm nicht selbst setzt | bestätigen |
| `preview_failed`: Keine Vorschau, nichts davon ist geprüft | bestätigen |

Dazu kommen der Bereich jeder Achse, der geltende Nullpunkt mit dem Zeitpunkt seiner
letzten Änderung, die Werkzeuge und die geschätzte Dauer.

**Ohne gültige Prüfung kein Start.** `program.start` nennt die Kennung der Prüfung und
die bestätigten Befunde. Der Service lehnt ab, wenn ein Befund sperrt oder eine Bestätigung
fehlt. Der Maschinenprozess zählt jedes Kommando, das Lage, Nullpunkt, Werkzeug oder
Programm ändern kann. Er lehnt den Start ab, wenn dieser Zähler (`revision`) nicht mehr
der aus der Prüfung ist. So kann auch ein zweites Bediengerät nichts dazwischenschieben.

Am echten LinuxCNC zeigte sich, warum die Prüfung selbst rechnen muss:

- **Bögen.** LinuxCNC prüft vorab nur ihren Endpunkt. Ragt der Bogen über den Verfahrweg
  hinaus, fährt es los und bricht erst hinter der Grenze ab, gemessen 2 mm. Die Prüfung
  rechnet den äußersten Punkt jedes Bogens genau aus, auch bei Schrauben und Spiralen. Liegt
  das Ende auf dem Strahl des Anfangs, fährt LinuxCNC einen vollen Kreis, auch wenn der
  Halbmesser etwas abweicht.
- **Nullpunktsystem.** `M2` stellt auf `G54` zurück. Wer in `G55` arbeitet und noch einmal
  startet, fährt woandershin. Dafür gibt es `wcs_changed`. Womit zuletzt gearbeitet wurde,
  steht auf der Platte und gilt deshalb auch nach einem Neustart.
- **Werkzeuglänge.** Nach einem Wechsel gilt die Länge des vorigen Werkzeugs weiter, bis das
  Programm `G43` wiederholt. Die Prüfung vergleicht je Werkzeug, um wie viel die Spitze
  tiefer steht, als LinuxCNC rechnet. Bei allen, die im Vorschub fahren, muss das gleich
  viel sein. Ein einzelnes Werkzeug ganz ohne `G43` ist damit in Ordnung: Der Nullpunkt ist
  dann mit ihm gesetzt. Eine eingeschaltete Korrektur dagegen muss immer die des Werkzeugs
  sein.
- **Befehle, von denen die Vorschau nichts erfährt.** `M61` nennt ein anderes Werkzeug, ohne
  dass es sich meldet. `M99` am Ende beginnt auf der Maschine von vorn, in der Vorschau
  nicht. Beides ist gesperrt.
- **Namen von Unterprogrammen.** Erlaubt sind Buchstaben, Ziffern, Punkt, Strich und
  Unterstrich. Damit gibt es auch keine Unterprogramme in anderen Dateien: Sie gehörten
  nicht zur Laufkopie. Dieselbe Regel gilt für MDI.

### Fortschritt und Restzeit

Die Vorschau kennt alle Pfade in der Reihenfolge, in der sie gefahren werden, mit Länge
und Zeit. Der Maschinenprozess misst den gefahrenen Weg. Beides zusammen sagt, auf welchem
Pfad die Maschine ist: Die Zeile grenzt ein, der Weg unterscheidet die Durchläufe einer
Schleife. Der Fortschritt geht nie zurück. Ohne Vorschau heißt er „unbekannt".

An sechs aufgezeichneten Läufen lag die Restzeit höchstens 20 % daneben, auch bei einer
Schleife mit einer einzigen Zeile, an der die Zeilennummer allein scheitert. Bei 16 weiteren
Programmen ab 5 s Dauer war die Schätzung 5 bis 22 % zu kurz, darunter Bohrzyklen, Flächen
aus kurzen Sätzen und volle Kreise. Splines (`G5.2`) und Gewinde mit `G33` schätzt sie mehr
als doppelt so lang, wie sie dauern. Verlässt die Maschine ihre Bahn, heißt der Fortschritt
„unbekannt".

Die Oberfläche baut die Bahn nur einmal auf und verschiebt darin Grenzen. Vorher entstand
sie bei jeder Zeile neu, und bei 20 000 Zeilen stand der Browser danach 0,85 s. Aus
demselben Grund zeichnet die Programmansicht nur die sichtbaren Zeilen (B-44).

### Verfahrgrenzen mit etwas Luft

LinuxCNC bekommt die Grenzen des Profils um 0,0001 mm erweitert. Genau an der Grenze lehnte
es sonst jede zehnte Fahrt ab, weil die Summe aus Nullpunkt und Werkzeuglänge in der
15. Stelle rundet. Betroffen war vor allem `G53 G0 Z0`, das Freifahren vor dem
Werkzeugwechsel.

## Konsequenzen

- Vor jedem Start vergeht die Zeit einer Vorschau, bei gewöhnlichen Programmen unter
  0,2 s. Ein Endlosprogramm lässt sich nach 15 s mit einer Bestätigung starten.
- `program.start` verlangt `check_id`, `mode` und `confirmed`. `dry_run` entfällt, der
  Probelauf heißt ab LP-12 `mode: "z_locked"`.
- `PUT` und `DELETE` sind auch im Lauf erlaubt. Ein geladenes Programm wird nicht mehr von
  selbst neu geladen, das entscheidet der Bediener.
- Der Interpreter ist über drei Funktionen aus `libtooldata` und drei Namen aus dem Modul
  `gcode` angebunden, die LinuxCNC nicht als Schnittstelle zusagt. Bei einer neuen Version
  zeigen die Tests, ob sie noch passen. Fehlt einer, gibt es keine Vorschau statt einer
  falschen.
- Programme mit Parametern brauchen zwei Durchgänge und damit die doppelte Zeit. Die 15 s
  gelten für alle Durchgänge zusammen.
- Es entstehen keine neuen Laufzeitabhängigkeiten.

## Verworfen

- **Vorschau mit den Werkzeugdaten der laufenden Steuerung und einer Frist** (so der
  Entwurf im Lösungskonzept): Das Beenden kann die Maschine anhalten, siehe oben.
- **Vergleich der Nullpunkte beim Start:** Er übersähe Änderungen an anderen Systemen, an
  der Werkzeugtabelle und an der Lage. Der Zähler übersieht nichts.
- **Prüfung im Browser:** Sicherheit liegt nie im Frontend.
- **`G55` nach dem Programmende wiederherstellen:** Das wäre bequem, ändert aber, was
  `M2` nach der G-Code-Norm bedeutet. Der Bediener entscheidet nach der Warnung selbst.
