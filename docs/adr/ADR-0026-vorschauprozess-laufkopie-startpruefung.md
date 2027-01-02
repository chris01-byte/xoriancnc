# ADR-0026: Vorschau im eigenen Prozess, Laufkopie und Startprüfung

- Status: angenommen
- Datum: 2026-12-24
- Beziehungen: ergänzt ADR-0006 und ADR-0013, ändert ADR-0020 (die Arbeitskopie entfällt).
  Behebt B-36, B-38, B-44, B-62, B-71 bis B-80, B-82, B-83, B-86 bis B-89, B-92 und B-93,
  dazu die Reste von B-11 und B-29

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
| Rechenzeit | 15 s, gezählt wird nur die eigene |
| Dauer | 25 s, danach gilt der Rechner als überlastet |
| Speicher | 600 MiB |
| Bahn | zwei Millionen Punkte |
| Priorität | niedriger als alles andere |

Der Service reicht die fertige Vorschau als Datei weiter, ohne sie zu lesen. Er merkt sich
die letzten Ergebnisse. Eines gilt, solange Programm, Nullpunkte, Werkzeuge und Startlage
gleich sind. Auch einen Fehler im Programm merkt er sich, einen überlasteten Rechner nicht.

Startprüfung, Anzeige des geladenen Programms und Bibliothek haben je einen eigenen Platz.
So wartet eine Startprüfung nie auf ein Endlosprogramm, das jemand nur ansehen wollte. Zum
geladenen Programm zählt nur der neueste Auftrag, ältere bricht der Service ab.

**Die Vorschau beginnt dort, wo das Programm begänne:** mit der Solllage der Achsen, dem
Nullpunktsystem, dem Werkzeug in der Spindel und seiner Längenkorrektur. Ein Programm, das
mit einem relativen Weg anfängt oder eine Achse nicht nennt, führe sonst woandershin. Die
Werkzeuglängen kommen aus dem Speicher von LinuxCNC: `G10 L1` ändert sie dort, ohne dass die
Tabelle des Service davon weiß. Die gemessene Lage taugt nicht, sie liegt an jeder
wirklichen Achse ein paar Mikrometer daneben. Die Solllage zählt auf neun Stellen: Auf sechs
gerundet fehlte in der Vorschau ein voller Kreis, mit dem ein Programm gleich nach dem Setzen des
Nullpunkts begann, und die Überwachung hielt die Maschine an.

Nullpunkt, Länge und modale G-Codes bekommt der Interpreter mit denselben Zeilen vorgegeben, mit
denen der Maschinenprozess LinuxCNC vor dem Start abgleicht (ADR-0025). Was nur in der
Parameterdatei steht, zählt nicht: Nach einem getippten `#5221=77` war X 87 geprüft und X 10
gefahren.

**Unterwegs erfährt der Interpreter, was im Betrieb LinuxCNC antwortet.** Nach einem
Werkzeugwechsel und vor einem Spline fragt er, wo die Achsen stehen, beim Wechsel der
Einheit nach der Werkzeuglänge. Das Vorschaumodul kennt nur das Ende der letzten Geraden, im
damaligen Nullpunkt und in der damaligen Einheit. Relative Wege nach einem Bogen, eine Länge
in der Zeile des Wechsels und Zollprogramme gingen deshalb woandershin (B-82). Der
Vorschauprozess trägt beides nach.

Dafür muss er vorher wissen, was ein Satz bewirkt, und vieles davon meldet LinuxCNC der
Vorschau nicht, etwa `T`, `M66` oder `G20`. Es liest deshalb eine Abschrift: Sätze, auf die
es ankommt, enden dort mit einer Marke in einem Kommentar, und die meldet es, bevor es den
Satz ausführt.

**Der Vorschauprozess vergleicht seine Rechnung mit der des Interpreters:** die
Werkzeuglänge nach jeder Zeile, die Lage nach jedem Werkzeugwechsel und vor jedem Spline.
Stimmt etwas nicht überein, gibt es keine Vorschau statt einer falschen.

**Werte von früher sind zuerst keine Zahlen.** Ein Parameter wie `#100` behält seinen Wert
über Programme hinweg. Ob ein Programm ihn setzt, bevor es ihn liest, hängt von Bedingungen
und Schleifen ab. Am Text allein ist das nicht zu erkennen: Geprüft war X 30, gefahren wurde
X 120 (B-83). In der Parameterdatei der Vorschau steht deshalb für alles, was von früher
übrig sein kann, `nan`. Liest das Programm so einen Wert, bricht LinuxCNC selbst an dieser
Zeile ab. Dann folgt ein zweiter Durchgang mit gewöhnlichen Werten, und die Startprüfung
verlangt eine Bestätigung. Ebenso behandelt wird `#<_value>`, das Ergebnis des letzten
Unterprogramms. Was auf diesem Weg nicht geht, findet der Vorschauprozess im Text: Messwerte
von `G38` und `M66`, `EXISTS[…]` und Zustände der Maschine wie `#<_rpm>`.

**In Unterprogrammen stimmt die Zeile.** Scheitert dort etwas, nennt LinuxCNC den Aufruf, und
die Warnung galt dem falschen Parameter. Der Vorschauprozess liest das Programm dann noch
einmal, mit einer Meldung vor jeder Zeile.

### Laufkopie

Beim Laden entsteht eine Kopie mit Prüfsumme. Nur sie öffnet LinuxCNC. Das Original darf
jederzeit bearbeitet oder gelöscht werden, der Status sagt dann, dass es von der geladenen
Fassung abweicht. Die Laufkopie liegt im Arbeitsspeicher: LinuxCNC liest sie während des
Laufs, und eine stockende Festplatte hielte die Maschine an (ADR-0024).

Stehen Leerzeilen vor dem ersten `%`, rückt es in der Laufkopie in Zeile 1. LinuxCNC zählt
sonst erst ab dort, und jede Zeile, die es nennt, wäre eine andere.

### Startprüfung

`program.check` rechnet die Vorschau vom jetzigen Stand aus und liefert Befunde:

| Befund (`code`) | Folge |
|---|---|
| `travel_exceeded`: Die Bahn verlässt den Verfahrweg einer Achse | Start gesperrt |
| `tool_missing`: Ein Werkzeug steht nicht in der Tabelle, auch das schon eingesetzte | Start gesperrt |
| `unsafe_code`: Das Programm schreibt Dateien oder führt Befehle aus | Start gesperrt |
| `unsupported_code`: `M53 P0` (ADR-0024), `M61`, `M99` im Hauptprogramm, `M98` mit `L`, `M100` bis `M199`, `M6` ohne `T`, `G10 L0`, Splines (`G5` bis `G5.3`), Drehzyklen (`G70` bis `G72`), die unfertigen Bohrzyklen `G87` und `G88`, mehrere Umdrehungen in einem Bogen bei `G64 P`, ein voller Kreis nach bestimmten Halbkreisen, ein voller Kreis, den LinuxCNC bei `G41` oder `G42` auslässt, ein Vorschub im selben Satz wie `M6` oder `M66`, ein berechneter Befehl wie `M#1`, kein Programmende, `%` bei eingeschalteter Radiuskorrektur | Start gesperrt |
| `spindle_unable`: Laut Profil kann die Spindel nicht links herum laufen oder keine Achse in ihrem Takt führen, oder sie soll mit der Drehzahl 0 laufen (ADR-0029) | Start gesperrt |
| `probe_in_spindle`: Das Programm dreht die Spindel, während der Taster darin steckt oder noch stecken kann (ADR-0031) | Start gesperrt |
| `tool_length_zero`: LinuxCNC rechnet mit der Länge 0, weil sie in der Tabelle fehlt oder laut Steuerung kein Werkzeug steckt, und es kommt auf sie an | bestätigen |
| `tool_length_mismatch`: Ein Werkzeug arbeitet mit der Länge eines anderen, oder das `H` ist falsch | bestätigen |
| `tool_length_unused`: Das Programm rechnet ohne Werkzeuglänge, obwohl das Werkzeug laut Tabelle eine hat oder laut Steuerung keines steckt | bestätigen |
| `tool_data_differs`: LinuxCNC rechnet bei einem benutzten Werkzeug mit anderen Maßen, als in der Werkzeugtabelle stehen | bestätigen |
| `tool_length_changed`: Z ist mit einem Werkzeug genullt, mit dem LinuxCNC seither kürzer rechnet (ADR-0030) | bestätigen |
| `tool_table_changed`: Das Programm ändert Werkzeuglängen mit `G10 L1` | bestätigen |
| `tool_change_aborted`: Der letzte Werkzeugwechsel wurde abgebrochen, und LinuxCNC fragt nicht noch einmal nach dem Werkzeug (ADR-0027) | bestätigen |
| `low_start`: Das Programm fährt zur Seite, bevor es selbst eine Höhe wählt, und will danach höher sein. Nach einem abgebrochenen Lauf: Es hebt Z nicht zuerst ganz nach oben. Eine Fahrt führt tiefer an einem anderen Teil vorbei, als dort Luft war (ADR-0030) | bestätigen |
| `zero_from_position`: Das Programm legt seinen Nullpunkt dorthin, wo die Maschine beim Start steht | bestätigen |
| `slanting_move`: X und Y fahren mit, obwohl der Satz keine von beiden nennt, meist nach `G40` (ADR-0027) | bestätigen |
| `slanting_move_in_air`: Dasselbe über dem Werkstück | Hinweis |
| `wcs_changed`: Das Programm arbeitet in einem anderen Nullpunktsystem, als der Bediener erwartet | bestätigen |
| `shift_active`: Es gilt eine Verschiebung (`G52`, `G92`), oder das Programm holt eine ausgesetzte zurück, und es führe damit woandershin als ohne sie (ADR-0037) | Start gesperrt |
| `shift_ignored`: Es gilt eine, und das Programm fährt trotzdem ohne sie | Hinweis |
| `shift_changed`: Seit der Bediener den Nullpunkt zuletzt gesehen hat, hat jemand in MDI eine Verschiebung eingegeben oder zurückgenommen, oder ein Programm hat selbst genullt (ADR-0037) | bestätigen |
| `origin_changed`: Ein Nullpunkt, eine Drehung oder eine Stelle für `G28` oder `G30` liegt anders, als der Bediener sie zuletzt gesehen hat, oder das ist unklar | bestätigen |
| `probing`: Das Programm tastet an, die Bahn danach ist unbekannt | bestätigen |
| `tapping`: Gewinde mit `G33.1`, die Achse fährt tiefer als programmiert | bestätigen |
| `tapping_cycle`: Gewinde mit `G74` oder `G84`, Spindel und Achse sind nicht gekoppelt | bestätigen |
| `spindle_off`: Das Programm fährt im Vorschub, während die Spindel steht, etwa nach `M6` ohne neues `M3` oder nach `M72` | bestätigen |
| `spindle_speed_unset`: Die Spindel läuft, ohne dass das Programm ein `S` genannt hat, oder nach einem Werkzeugwechsel mit dem oder in der Richtung des Werkzeugs davor | bestätigen |
| `spindle_speed_limited`: Das Programm verlangt eine Drehzahl, die es an dieser Spindel nicht gibt (ADR-0029) | bestätigen |
| `unset_parameter`: Das Programm liest einen Wert, den es nicht selbst gesetzt hat | bestätigen |
| `preview_failed`: Keine Vorschau, nichts davon ist geprüft | bestätigen |

Dazu kommen der Bereich jeder Achse, der Nullpunkt, von dem aus das Programm fährt, mit dem
Zeitpunkt seiner letzten Änderung, die Werkzeuge und die geschätzte Dauer. Eine Verschiebung ist
dabei nie eingerechnet, denn mit einer von vorher fährt keines (B-182).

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
- **Was der Bediener kennt.** Ein Programm kann alles verstellen, wovon aus LinuxCNC eine Stelle
  misst: das gewählte Nullpunktsystem, jeden Nullpunkt samt Drehung (`G10 L2`, `G10 L20`), eine
  Verschiebung (`G52`, `G92`) und die Stellen für `G28` und `G30`. Nach einem „Stopp" bleibt alles
  so stehen, sogar was LinuxCNC erst vorausgelesen hatte. `M2` stellt auf `G54` zurück, den Rest
  lässt auch `M2` stehen. Wer ein Teil in Lagen fräst und jede mit `G52 Z…` tiefer legt, begann
  nach einem Stopp in der dritten um zwei Lagen zu tief, und `G0 Z5` endete im Werkstück (B-124).

  Mit einer Verschiebung von vorher startet deshalb kein Programm mehr (ADR-0037). Für alles andere
  merkt sich der Service, was der Bediener kennt (`core/zero_points.py`), und fragt, sobald ein
  Programm von etwas anderem ausginge.

  Einer Zahl in LinuxCNC sieht niemand an, von wem sie stammt. Deshalb kündigt jedes Kommando vorher
  an, was der Bediener damit setzt, der Knopf von sich aus, eine MDI-Zeile liest der Service
  (`core/typed_line.py`). Alles andere war ein Programm. Mit dem Absenden eines Starts endet seine
  letzte Handlung, auch wenn LinuxCNC ihn ablehnt: Bis zum Fehler hat es alles schon gelesen und
  behalten.

  Zu jedem Nullpunkt, je System und je Achse, merkt sich der Service, wo ihn der Bediener zuletzt
  *gesehen* hat, und bis zu drei Vermerke:

  | Vermerk | Er entsteht |
  |---|---|
  | *eingegeben oder gelesen* | wenn jemand ihn in MDI mit `G10` setzt, auch auf dieselbe Zahl. `G91 G10 L2 P1 Y-0.2` meint an anderen Steuerungen „0,2 mm weiter", und LinuxCNC setzt die Zahl (B-173). Nennt die Zeile ein anderes System als das, das gerade gilt, bekommen beide den Vermerk: Manche schreiben immer `P1` und meinen das, in dem sie arbeiten (B-180). Oder wenn der Dialog ihn verstellt genannt und danach dort niemand gefräst hat |
  | *vielleicht verschoben* | in allen Systemen zugleich, sobald jemand in MDI eine Verschiebung setzt oder zurücknimmt, auch wenn sich dabei nichts ändert. Ebenso, wenn der Zeile nicht anzusehen ist, ob sie es tut: `M98 P100` ruft ein Unterprogramm hinter dem `M2` des geladenen Programms auf (B-165, B-166, B-172). Und sobald ein Programm startet, das selbst nullt, siehe unten |
  | *unklar* | wenn beim Nullen eine Drehung aus einem Programm oder der Versatz eines anderen Werkzeugs galt, wenn er in MDI mit `G10 L20` nullt, während eine Verschiebung gilt (LinuxCNC rechnet sie ein, und sobald sie weg ist, liegt er daneben, B-181), wenn das Nullen nicht bis zu seinem Ende kam, und nach einem Update, wenn die Notiz fehlt |

  **Ohne eine Frage startet ein Programm nur, wenn keiner der Nullpunkte, die es benutzt, einen Vermerk
  hat und jeder dort liegt, wo der Bediener ihn zuletzt gesehen hat.**

  **Ein Programm, das selbst nullt, zählt wie eine getippte Zeile.** Das Schruppen beginnt mit
  `G92 X0 Y0 Z0` am Teil von heute und räumt am Ende auf. Das Schlichten für dasselbe Teil tut es
  nicht und bohrte ohne ein Wort beim Nullpunkt von gestern (B-178). Deshalb bekommt nach jedem `G92`
  eines Programms jede Achse darin den Vermerk, gleich wo das Werkzeug dabei stand und ob es danach
  aufräumt. Zuerst nahm die Prüfung davon aus, was an einem Nullpunkt hing. Dann blieb still, wer relativ
  antastet und mit `G92 Z0` nullt (B-183). Dasselbe geschieht nach `G52 X[#5420]`, also „hier ist null“,
  und wenn ein Programm am Ende eine Verschiebung stehen lässt, unter der es nicht mehr fräst, etwa mit
  `G52 X60` und `G0 Z20` (B-184). Eigene Kopien mit `G52` zählen nicht. Mit `G92` gemacht, fragen sie bei
  jedem Start. Ohne Vorschau genügt, dass im Text `G52`, `G92` oder ein Unterprogramm vorkommt.

  Gesehen hat er ihn, wenn er ihn mit dem Knopf „auf 0 setzen" dorthin legt, wo das Werkzeug steht.
  Nur dass eine Verschiebung eingegeben war, nimmt der Knopf nicht zurück: Wer `G52 X60` tippt und dann
  am ersten Teil nullt, rechnet vielleicht weiter mit ihr (B-171). Hat ihm der Dialog davor gesagt,
  dass Programme ohne sie fahren, weiß er es.

  Gesehen hat er ihn auch, wenn ein Programm dort fräst, das er im Startdialog bestätigt hat. Dafür
  gilt:

  - **Erst, wenn es bis zu seinem Ende lief.** Er bestätigt, das Werkzeug fährt woandershin als
    gedacht, und er drückt „Stopp". Beim nächsten Druck auf „Start" führe es sonst ohne ein Wort
    wieder dorthin. Oder er stoppt, bevor es zum zweiten Schraubstock kommt, und das nächste Programm
    bohrt dort still daneben (B-169). Ob es zu Ende lief, sagt `finished_command` im Status. Bis dahin
    hat er es nur gelesen. Räumt danach jemand auf, liegt der Nullpunkt wieder, wo er ihn zuletzt sah,
    und vielleicht rechnet er mit dem, was im Dialog stand. Also fragt der auch dann.
  - **Wo es fräst.** Fährt ein Programm in G54 nur nach oben und fräst dann in G55, sagt das über das
    Teil in G54 nichts. Danach lief eines für G54 still 4 mm zu tief (B-167). Gefräst hat es in einem
    System, wenn es dort im Vorschub tiefer kommt, als es dort schon einmal stand, und dabei
    mindestens bis auf seine Null (B-175). Vorschub allein genügt nicht: Manches fährt mit `G1 Z20` an
    oder parkt mit `G1 X0 Y0`. Kommt es in keinem System so tief, genügt „tiefer", und kommt es auch das
    nirgends, zählt jede Fahrt im Vorschub: Irgendwo fräst es wohl, vielleicht in der Höhe, auf die es
    jemand von Hand gestellt hat. Ebenso zählt für die Frage, ob es in einem anderen System arbeitet
    als zuletzt der Bediener, nur, wo es fräst. Wo es selbst genullt hat, zählt kein Nullpunkt, und er
    hat dort auch keinen gesehen. Ebenso wenig in einer Achse, die nur beim Anfahren dort stand, und
    beim Antasten (B-183, B-185).
  - **Je Achse.** Bohrt es nur in Z, hat er nach X und Y nicht gesehen. Das nächste fuhr dort 45 mm
    daneben, ohne eine Frage (B-162).
  - **Nur, was sich vergleichen ließ.** Ohne Vorschau weiß niemand, worin ein Programm arbeitet. Der
    Service fragt dann nach allem, was anders ist, und danach ist nichts davon bekannt (B-163).

  Angekündigt ist noch nicht ausgeführt. Der Maschinenprozess sagt, was daraus wurde:

  | Was daraus wurde | Danach zählt |
  |---|---|
  | gar nicht begonnen (`begun: false`), etwa weil die Maschine beschäftigt ist | weiter, was davor war. Es kann noch unterwegs sein: In einem Fenster tippt jemand `G52 X60`, und im zweiten drückt gleich danach einer einen Knopf (B-151) |
  | bis zu seinem Ende ausgeführt. Für eine MDI-Zeile sagt das nicht ihre Antwort, sondern erst `finished_command` im Status | was er damit gesetzt hat |
  | gescheitert, mit einer Meldung, und nichts hat sich geändert | weiter, was davor war |
  | gescheitert, und etwas hat sich geändert, gestoppt oder ohne Antwort: `G4 P1 G92.1`, und in der Pause drückt jemand „Stopp" (B-152) | die Vermerke. Mit den Knöpfen ist der Nullpunkt danach *unklar* |

  Ob eine Zeile zu Ende kam und welche Nullpunkte gelten, liest der Service aus demselben Status. Aus
  zwei Fenstern kann im selben Augenblick etwas kommen. An den Zahlen wäre nicht zu sehen, wer davon was
  gesetzt hat. Bis das erste seine Antwort hat, lehnt der Service das zweite ab.

  In einem gedrehten System hängen X und Y beide an jeder der zwei Zahlen. Nennt eine Zeile mit
  `G10 L2 P1 X161` nur eine, wandert auch Y, und beide bekommen den Vermerk. Der Knopf setzt dagegen nur
  die gedrehte Achse, für die er da ist (B-149).

  Der Satz im Dialog sagt, um wie viel ein Nullpunkt verstellt ist, was daran unklar ist, um welche
  Verschiebungen es ging und in welchem System das Programm vielleicht nur fährt. Und er rät zu etwas,
  nach dem es dort fährt, wo der Bediener es will, ohne dieselbe Frage noch einmal. Fragt der Dialog
  nach mehr als einem, nennt jeder Rat sein System: Nach „G54 wählen, ihn neu setzen" gilt G54, und ein
  bloßes „ihn neu setzen" für G55 überschrieb es (B-179). Das alles prüft ein
  Test, der Tage an der Maschine auswürfelt (`tests/test_operator_model.py`). Darin arbeiten viele
  zugleich, die dasselbe tippen und jeder etwas anderes dabei denken: Einer hält `G52` und `G92` für
  zwei Verschiebungen, einem endet jede mit `M30`, einer liest `G10 L2 P0` wie an seiner alten Maschine,
  und einem gilt weiter, was ein Programm selbst genullt hat.
  Startet ein Programm ohne eine Frage, muss die Null dort liegen, wo sie jeder von ihnen erwartet.
- **Der Vergleich der Wege.** Gilt etwas anders, als der Bediener es kennt, liest der Vorschauprozess
  das Programm noch einmal, und zwar von dem Stand aus, den er kennt (`core/preview/comparison.py`). Wo
  es einen Vermerk gibt, liegt der Nullpunkt dabei sicher woanders. Führen beide Wege die Achsen
  überall an dieselbe Stelle, fragt die Prüfung nichts. Sonst liest er es noch einmal für jede einzelne
  Änderung, als wäre nur sie zurückgenommen. Gefragt wird nach jeder, die den Weg ändert, mit der ersten
  Zeile, in der er sich trennt. Was ein Programm selbst setzt oder zurücknimmt, zählt dadurch von selbst
  nicht, und es gilt auch nicht als bestätigt. Genauso findet die Prüfung, ob es auf eine Verschiebung
  von vorher ankommt: Sie vergleicht mit dem Stand ohne sie. Reicht die Zeit nicht (8 s Rechenzeit) oder
  gibt es gar keine Vorschau, fragt sie nach allem, und das bei jedem Start.
- **Nullpunktsystem.** Wählt ein Programm selbst keines, fährt es in dem, das gerade gilt. Der
  Vergleich geht von dem aus, das der Bediener zuletzt gewählt oder so bestätigt hat. Stoppt er
  `G55 G1 X60` in der Fahrt, gilt G55 schon, und stoppt er `G4 P5 G55` in der Pause, gilt es noch nicht.
  Dann rechnet er mit dem einen oder mit dem anderen, und die Prüfung vergleicht mit beiden (B-177). Außerdem
  fragt die Prüfung, wenn ein Programm in einem anderen arbeitet, als er zuletzt von Hand gewählt
  oder genullt hat, nach der Bestätigung nicht mehr. Hat er seit dem letzten Start beide genullt
  oder arbeitet das Programm auch in seinem, fragt sie nicht. Sonst käme die Frage bei jedem
  Wechsel zwischen zwei Schraubstöcken. Nullt er nach einem Lauf X, Y und Z in dem, das jetzt gilt,
  meint er dieses. Nur eine Achse genügt nicht: Vielleicht glaubt er noch an das vorige.
- **Nullen trotz Verschiebung.** `G10 L20` rechnet mit ein, was noch verschoben ist. Ist die
  Verschiebung weg, liegt der neue Nullpunkt um so viel daneben. Der Knopf „auf 0 setzen" nimmt
  deshalb zuerst die Verschiebung dieser Achse zurück, gleich von wem sie stammt (ADR-0037).
- **Nullen mit dem Versatz eines anderen Werkzeugs.** Nach `T3 M6` gilt noch die Länge von T1.
  Setzt jemand dann Z auf 0, fährt T3 mit `G43 H3` um den Unterschied zu tief, im Versuch 20 mm
  (B-135). Ebenso, wenn er beim Wechsel T3 einsetzt und dann „Stopp" drückt, weil Z noch nicht
  genullt ist: LinuxCNC glaubt weiter an T1 (B-145). Der Maschinenprozess lehnt den Knopf ab,
  solange nicht der Versatz des Werkzeugs gilt, das sicher in der Spindel steckt, auch zur Seite
  (`G43.1 X5`). In MDI geht es, und die Prüfung fragt danach. Gilt gar keine Länge, geht beides: Wer
  ohne `G43` arbeitet, nullt auch so, und wer es vergisst, bleibt mit dem Werkzeug zu hoch. Nur bei
  einer negativen Länge führe es zu tief, dort lehnt er ab.
- **Werkzeuglänge.** Nach einem Wechsel gilt die Länge des vorigen Werkzeugs weiter, bis das
  Programm `G43` wiederholt. Die Prüfung vergleicht je Werkzeug, um wie viel die Spitze
  tiefer steht, als LinuxCNC rechnet. Bei allen, die auf eine Höhe über dem Werkstück fahren,
  muss das gleich viel sein, im Eilgang wie im Vorschub. Ein einzelnes Werkzeug ganz ohne
  `G43` kann richtig sein: Dann ist der Nullpunkt mit ihm gesetzt. Das weiß nur der Bediener,
  deshalb fragt die Prüfung. Eine eingeschaltete Korrektur dagegen muss immer die des
  Werkzeugs sein. Setzt das Programm seinen Nullpunkt selbst auf die Stelle, an der die Spitze
  beim Start steht (`G92 Z0`), ist die Länge dabei gleichgültig. Danach muss der Unterschied
  aber bei jedem Werkzeug derselbe bleiben. Ob eine Null von der Stelle beim Start kommt oder von
  jemandem davor, führt `core/preview/zero_height.py` als Summe mit: `G10 L20 Z0` nach `G92 Z0`
  ändert nichts, und nimmt `G52 Z0` die Verschiebung zurück, gilt wieder der alte Nullpunkt
  (B-140).
- **Verstellte Werkzeuge.** Ändert ein Programm mit `G10 L1`, `L10` oder `L11` ein Werkzeug,
  bleibt auch das. Alle Längen passen dann zueinander, nur zum wirklichen Fräser nicht: Das
  nächste Programm fuhr im Versuch 36 mm zu tief (B-132). Anders als bei Nullpunkten steht hier
  geschrieben, was der Bediener kennt, nämlich in seiner Werkzeugtabelle. Rechnet LinuxCNC mit
  etwas anderem, fragt die Prüfung bei jedem Start, bis jemand die Tabelle speichert. Sie sagt
  auch, dass ein seither damit gesetzter Nullpunkt danach nicht mehr stimmt.
- **Was sonst noch übrig bleibt.** Am echten LinuxCNC gemessen, was ein Programm nach seinem Ende
  hinterlässt: Modale G-Codes und mit `M49` bis `M51` gesperrte Regler stellt der Abgleich vor dem
  Start zurück, ein alter Vorschub gilt nicht weiter. Die letzte Drehzahl galt weiter, und `M3`
  ohne `S` nahm sie (B-133), nach einem Abbruch sogar eine, die LinuxCNC erst vorausgelesen hatte.
  Seit dem 29.12.2026 endet jeder Lauf mit `M5 S0`, danach gilt keine mehr (B-225). Dahinter steht
  `M71`: Was ein Programm sich mit `M70` gemerkt hat, überlebte es sonst, und `M72` in MDI schaltete
  die Spindel wieder ein (B-236). Ein Relais kennt nur eine Drehzahl, dort gilt immer diese (B-238).
  Ein Werkzeugwechsel in MDI nimmt sie ebenso zurück: Sonst drehte `M3` das neue Werkzeug so schnell wie
  das alte, und dort fragt niemand (B-244). `T2 M6 M3` in einer Zeile braucht deshalb gleich ein `S` (B-250).
  Dasselbe gilt für `M61`, wenn die Spindel steht: So nennt man ein von Hand eingesetztes Werkzeug, und `M61 Q2 M3`
  braucht ebenso ein `S` (B-289). Dreht sie schon, war nur die Nummer falsch.
  Steht im geladenen Programm ein Werkzeugwechsel, lässt sich in MDI keines seiner Unterprogramme rufen, seit dem
  30.12.2026. Der Service sah
  vorher erst danach nach, welche Drehzahl übrig war. Einmal ließ er die des alten Werkzeugs gelten, einmal schaltete
  er die Spindel wieder aus, sagte nichts, und das nächste `G1` fuhr mit stehendem Fräser (B-268). In ein Programm
  geschrieben, prüft den Aufruf der Startdialog. Nur hinter einem Relais ohne Drehrichtung geht es: Mit einer holte
  `M73` das `M4` von vorher zurück (B-272).
  An einem Relais bleibt alles, wie es ist: Dort schaltete der Service sie nach `T2 M6 M3` wieder aus, und das
  nächste `G1` fuhr mit stehendem Fräser (B-261). `M70`, `M72` und `M73` gibt es in MDI nicht mehr. Einzeln
  eingegeben haben sie keinen Zweck, und nach einem Wechsel lief die Spindel damit sofort wieder an.
  Auch eine Drehzahl muss dort eine Zahl sein, die das Profil hat, und ruft die Zeile ein Unterprogramm, dann überall in
  der geladenen Datei.
  Sonst nahm LinuxCNC still die nächste, und ein großer Fräser lief mit 6000 statt mit 500 (B-282). `S12.000` sind
  12 U/min. Nennt das Profil keine kleinste Drehzahl, wie in der Vorlage, fiel das auch im Programm nicht auf. Höchstens
  ein Vierhundertstel der größten gilt jetzt immer als Versehen (B-283). So fällt auch `S30.000` an einer Spindel bis
  24000 auf.
  Auch eine Längenkorrektur zur Seite bleibt: Nach `G43.1 X5` fuhr das nächste Programm 5 mm daneben, und die
  Länge passte (B-134). Danach fragt die Prüfung.
- **Stehende Spindel.** Die Prüfung fragt bei jedem Vorschub zur Seite oder nach unten. Frei ist nur,
  was ganz oben an Z bleibt, wo auch die Werkzeuge gewechselt werden. Ein Vorschub ist noch kein
  Schnitt, manche Programme parken so, und dann ist die Frage überflüssig. Aber wie hoch das Teil
  reicht, steht in keinem Programm. Zweimal hat die Prüfung es aus den Höhen im Programm
  geschlossen, und beide Male schnitt ein stehender Fräser ohne Rückfrage (B-224, B-235). Bei den 269
  Beispielen, die LinuxCNC mitbringt, kommt durch die einfache Regel keine einzige Frage dazu.
- **Spindel in Schleifen.** Mit `G41` und `G42` hält LinuxCNC Fahrten zurück und gibt sie alle auf einmal
  frei, auch über ein `M5` hinweg. Zu welchem Durchgang einer Schleife eine gehört, sagt es nicht. Die
  Prüfung schloss es aus der Nummer der Zeile, und im zweiten Durchgang fuhr ein stehender Fräser ohne
  Rückfrage durch das Teil (B-241). Jetzt merkt sie sich zu jeder Zeile alles, was galt, wenn LinuxCNC sie
  las, und beurteilt die Fahrt unter jedem davon. Lieber fragt sie einmal zu viel. `test_spindle_truth.py`
  vergleicht das an 800 zufälligen Programmen mit `rs274`, dem Interpreter von LinuxCNC. Es findet nur, wonach es sieht:
  Dass ein Fräser in einer Pause vor dem ersten `S` mit der letzten Drehzahl aus MDI dreht, fiel erst einem Prüfer auf
  (B-284). Ebenso, dass niemand nach einer unmöglichen Drehzahl fragte, wenn jemand die Spindel schon von Hand
  eingeschaltet hatte. Seitdem zählt jede, die das Programm nennt, ob sich damit etwas dreht oder nicht (B-287). Von 309
  Beispielprogrammen bekamen damit fünf eine Frage mehr, jede zu Recht. Was ein Satz ausrechnet, sagt erst der nächste.
  Hat bis dahin `M72` oder `M73` die alte Drehzahl zurückgeholt, erfährt es niemand, und dann fragt sie danach (B-290).
- **Drehzahl vom Werkzeug davor.** Ein `S` ist für ein Werkzeug gemeint, wenn das Programm es in der Zeile des
  Wechsels nennt oder danach, solange dieses steckt. Eines von vor dem Wechsel gilt, bis das Werkzeug ein eigenes bekommt, und nur, wenn sich noch
  nichts damit gedreht hat. Sonst fragt die Prüfung, sobald die Spindel so läuft. Weder das Wort `M73` zählt,
  das am Ende eines Unterprogramms das alte `S` zurückholt (B-242, B-260), noch was dasselbe Werkzeug früher
  einmal hatte: Ein `S` aus der Zeile des Wechsels galt sonst für beide, und kam das große zurück, lief es wie
  das kleine (B-247). Auch in einer Pause und beim Warten auf einen Eingang (`M66`) dreht sie sich. Läuft sie
  beim Start schon, dreht sich das erste Werkzeug auch ohne `M3` mit dem `S` des Programms (B-262). Für `M3` und
  `M4` gilt dasselbe: `M72` ließ einen Fräser links herum laufen, dessen Drehzahl stimmte (B-269).
- **Mehrere Stellen.** Die Frage nennt, wo es beginnt, und auch die weiteren Zeilen. Vorher stand dort nur die
  erste: Wer sie bestätigte, weil es da durch die Luft geht, erfuhr vom Schnitt danach nichts (B-248). Deshalb
  heißt es „Ab hier“ und „bis zum nächsten M3 oder M4“. Auch wenn `M72` oder `M73` die Spindel ausschaltet, zählt
  das als neue Stelle (B-269). Dazu steht dort, wo sie zuletzt ausging: In einer Schleife kommt das `M5` erst nach
  dem Schnitt, und ohne seine Zeile sah die Frage wie ein Fehlalarm aus. `test_spindle_truth.py` prüft jede genannte
  Stelle, nicht nur, ob überhaupt gefragt wird.
- **Nach einem Neustart** glaubt LinuxCNC an eine leere Spindel und rechnet ohne Länge, der
  Nullpunkt gilt aber weiter. Dasselbe Programm fuhr am nächsten Tag 51 mm tief statt 1 mm
  (B-119). Gibt es in der Tabelle eine Länge, fragt die Prüfung auch dann. Gibt es keine, fragt
  sie, sobald ein zweites Werkzeug ins Spiel kommt. Was beim Start steckt, zählt mit, auch wenn
  die Steuerung es nach einem Neustart nicht kennt: Mit ihm ist Z vielleicht gesetzt.
- **Start aus der Tiefe.** LinuxCNC beginnt dort, wo das Werkzeug steht. Nach einem „Stopp" in
  der Tasche zieht `G0 X0 Y0` den Fräser quer durchs Teil (B-121). Wie hoch das Teil ist, weiß
  niemand, aber das Programm verrät, wie hoch es selbst sein will: durch seine erste eigene
  Höhe oder durch die, in der es nach dem ersten Schnitt zur Seite fährt. Ein Eilgang hinab
  beweist nur, dass dort Luft ist, wo es danach eintaucht.
- **Nach einem abgebrochenen Lauf** steht der Fräser meist noch im Teil, vielleicht in dem eines
  anderen Programms. Wie hoch das neue fährt, sagt darüber nichts: 15 mm über einem flachen Teil
  sind 25 mm tief in einem, das 40 mm höher ist. Dann fragt die Prüfung immer, außer das Programm
  hebt Z zuerst ganz nach oben. Der Maschinenprozess
  merkt sich das (`run_interrupted`), bis Z ganz oben war oder ein Programm zu Ende gelaufen ist,
  vor dem der Bediener genau das bestätigt hat. Früher genügte eines, das Z einen Millimeter hob
  (B-137). Steht Z ganz oben, fragt sie nie: Mehr als den Rat zu befolgen, Z nach oben zu fahren,
  kann niemand tun.
- **Befehle, nach denen die Vorschau nicht mehr stimmt.** `M61` nennt ein anderes Werkzeug,
  ohne dass seine Länge gilt. `M99` am Ende beginnt auf der Maschine von vorn, in der
  Vorschau nicht. Beides ist gesperrt.
- **Verlorene Wege.** LinuxCNC hält einen Weg im Vorschub zurück, bis der nächste kommt.
  Nach `M6`, `M66` und `G10 L0` fragt es die Maschine nach ihrer Lage und vergisst dabei,
  was noch wartet. Die Achse blieb bei `T5 M6 G1 Z-5` auf Z -30 stehen, und der nächste
  Eilgang begann in dieser Tiefe (B-86). Solche Sätze sind gesperrt. Endet einer mit einem
  Eilgang, etwa `T5 M6 G81 …`, geht nichts verloren, und er bleibt erlaubt.
- **Was LinuxCNC in das nächste Programm mitnimmt.** `M98` mit `L` zählt nach einem Stopp
  dort weiter, wo es war. Das nächste Programm hob Z viermal statt sechsmal an, und sein Eilgang
  fuhr 4 mm tiefer als geprüft (B-87). Punkte eines `G5.2` ohne `G5.3` gehen in dessen ersten Spline ein.
- **Splines.** Gerade lässt LinuxCNC aus und beginnt den nächsten Eilgang an deren Anfang, im
  Versuch 9,5 mm neben der Bahn (B-89). Das Vorschaumodul rechnet Splines außerdem nach einem
  anderen Verfahren als die Maschine. Sie sind gesperrt.
- **Mehrere Umdrehungen in einem Bogen.** Mit `G64 P` ersetzt LinuxCNC kurze Bögen durch
  Geraden und sieht dabei nur die letzte Umdrehung. Aus drei Umdrehungen hinab wurde ein Stich
  6 mm geradeaus nach unten (B-88). Gesperrt ist das nur, wenn die letzte Umdrehung weniger als
  die Toleranz von einer Geraden abweicht, so rechnet auch LinuxCNC. `M72` und das Ende eines
  Unterprogramms mit `M73` holen eine frühere Toleranz zurück, und das Vorschaumodul meldet davon
  nichts. Kommt so etwas vor, zählt deshalb die gröbste, die im Programm steht.
- **Volle Kreise nach einem Halbkreis.** Der Bahnplaner rechnet das Ende eines Halbkreises
  bis zu 0,000006 mm daneben und beginnt dort den nächsten Bogen. Bei einem vollen Kreis fallen
  Anfang und Ende dann nicht mehr zusammen, und je nach letzter Ziffer fährt er nur das winzige
  Stück dazwischen (B-92). Von 2236 Kreisen in zufälligen Mustern fehlten 258.
  `core/preview/arcs.py` führt für jeden Bogen mit, wie weit dessen Ende daneben liegen kann, und
  sperrt nur, was wirklich verloren gehen kann. Die übliche Bohrung (im Halbkreis an die Wand, ein
  voller Kreis, im Halbkreis zurück) bleibt frei, ebenso Halbkreise entlang einer Maschinenachse.
  Verglichen ist das mit dem Quelltext des Planers an 44 Millionen vollen Kreisen und mit den
  2236 am echten LinuxCNC. Keiner davon fehlte ohne Meldung.
- **Volle Kreise mit Radiuskorrektur.** Bei `G41` und `G42` verschiebt LinuxCNC jeden Bogen um
  den Halbmesser des Fräsers. Den Anfang nimmt es dabei aus dem Weg davor, das Ende aus dem Bogen
  selbst. Weil die Zahlen im Programm gerundet sind, liegen beide eine Spur auseinander, und liegt
  das Ende kurz hinter dem Anfang, bleibt vom vollen Kreis nichts übrig. Aus einer Helix wird ein
  Stich senkrecht nach unten (B-93). Von 360 schräg angefahrenen Kreisen fehlten 164. Die Vorschau
  rechnet mit demselben Interpreter und lässt sie ebenso aus, ein Vergleich der beiden hilft hier
  also nicht. Der Vorschauprozess zählt deshalb mit: Verlangt der Text einen vollen Kreis, muss
  der Interpreter auch einen melden.
- **Ein Ende mitten in der Radiuskorrektur.** Auch dafür hält LinuxCNC Wege zurück, bis der
  nächste kommt. `G40` und `M2` geben sie frei, ein `%` nicht: Die letzten Schnitte fehlten, und
  das Programm hieß „fertig". Gesperrt ist nur dieser Fall.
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
- Der Interpreter ist über drei Funktionen aus `libtooldata`, drei Namen aus dem Modul
  `gcode` und das Modul `interpreter` angebunden. LinuxCNC sagt nichts davon als
  Schnittstelle zu. Bei einer neuen Version zeigen die Tests, ob es noch passt. Fehlt etwas,
  gibt es keine Vorschau statt einer falschen.
- Liest ein Programm Werte von früher, braucht es zwei Durchgänge, mit Unterprogrammen drei. Die
  15 s gelten für alle zusammen.
- Hat ein Programm Nullpunkte verstellt oder jemand in MDI etwas daran eingegeben, dauert die nächste
  Prüfung länger: ein Durchgang für das, was der Bediener kennt, und danach einer für jede einzelne
  Änderung.
- Nach jeder Zeile in MDI, die Nullpunkte setzt oder verschiebt, fragt der Startdialog einmal, auch wenn
  alles stimmt. Die Knöpfe brauchen keine Frage. Das Wiki rät deshalb zu ihnen.
- Ein Programm, das in einem System nur fährt und nicht fräst, fragt danach bei jedem Start, bis dort
  jemand nullt oder ein anderes dort fräst. Und nach einem „Stopp" kommt eine Frage, die schon
  beantwortet war, noch einmal.
- Was der Bediener kennt, steht neben der Parameterdatei auf der Platte. Merkt sich der Service etwas
  Neues, zählt ein älterer Vermerk nicht mehr. Dann ist jeder Nullpunkt unklar, und jedes System kostet
  eine Frage. Vorher galt nach so einem Update alles als bekannt, auch was ein Programm verstellt
  hatte (B-164). Bekannt sind Nullpunkte ohne Vermerk nur, wenn auch LinuxCNC noch nie lief.
- Ein Programm ohne `M2`, `M30` oder `%` am Ende ist gesperrt. LinuxCNC führe es ganz und bräche
  dann mit einem Fehler ab. Vorher war dann gar nichts geprüft.
- Was gesperrt ist, bleibt es auch, wenn die Vorschau später im Programm scheitert. „Nicht
  geprüft" allein ließe sich bestätigen.
- In Zeilen über 245 Byte ist neben der Marke kein Platz mehr. Genügt es nicht, Kommentare und
  Leerzeichen wegzulassen, gibt es keine Vorschau.
- Es entstehen keine neuen Laufzeitabhängigkeiten.

## Verworfen

- **Vorschau mit den Werkzeugdaten der laufenden Steuerung und einer Frist** (so der
  Entwurf im Lösungskonzept): Das Beenden kann die Maschine anhalten, siehe oben.
- **Vergleich der Nullpunkte beim Start:** Er übersähe Änderungen an anderen Systemen, an
  der Werkzeugtabelle und an der Lage. Der Zähler übersieht nichts.
- **Verfolgen, mit welchen Parametern das Programm rechnet** (so zuerst umgesetzt): Der Recorder
  merkte sich je Nullpunkt, Achse und Verschiebung, ob das Programm sie selbst gesetzt hat. Drei
  Gegenprüfungen fanden jedes Mal weitere Wege daran vorbei (B-138): ein Nullpunkt, der nur
  zusammen mit seiner Verschiebung stimmt, relative Wege in einem gedrehten System, `G92` vor der
  Wahl des Systems, `M72`, ein berechnetes `P`. Der Vergleich der Wege braucht keine dieser Regeln.
- **Aus geänderten Zahlen schließen, was der Bediener getan hat** (so zuerst umgesetzt): Was sich
  zwischen zwei Blicken änderte, solange kein Programm lief, galt als sein Werk. Aber derselbe Betrag
  im zweiten System, das Nullen an derselben Stelle und eine Verschiebung, die beim Nullen nur
  mitgeändert wird, sind so nicht zu erkennen. Drei Gegenprüfungen fanden jedes Mal neue stille Fälle
  (B-146, B-148, B-149).
- **Aus der getippten Zeile schließen, was der Bediener mit einer Verschiebung meint, oder ihn danach
  fragen und dann mit ihr starten** (so danach umgesetzt, bis B-169): Das eine sparte Fragen, das andere
  kostete viele, und beides hatte in jeder Fassung eine Lücke. Warum jetzt gar nichts mehr mit einer
  Verschiebung von vorher startet, steht in ADR-0037.
- **Prüfung im Browser:** Sicherheit liegt nie im Frontend.
- **Den Zähler von `M98` vor jedem Start zurücksetzen:** Dafür müsste LinuxCNC jedes Mal erst
  ein leeres Programm fahren. Eine Schleife (`o… repeat`) leistet dasselbe ohne diesen Fehler.
- **`G55` nach dem Programmende wiederherstellen:** Das wäre bequem, ändert aber, was
  `M2` nach der G-Code-Norm bedeutet. Der Bediener entscheidet nach der Warnung selbst.
