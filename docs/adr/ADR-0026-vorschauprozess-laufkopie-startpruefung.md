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
| `unsupported_code`: `M61`, `M99` im Hauptprogramm, `M98` mit `L`, `M100` bis `M199`, `M6` ohne `T`, `G10 L0`, Splines (`G5` bis `G5.3`), Drehzyklen (`G70` bis `G72`), die unfertigen Bohrzyklen `G87` und `G88`, mehrere Umdrehungen in einem Bogen bei `G64 P`, ein voller Kreis nach bestimmten Halbkreisen, ein voller Kreis, den LinuxCNC bei `G41` oder `G42` auslässt, ein Vorschub im selben Satz wie `M6` oder `M66`, ein berechneter Befehl wie `M#1`, kein Programmende, `%` bei eingeschalteter Radiuskorrektur | Start gesperrt |
| `tool_length_zero`: LinuxCNC rechnet mit der Länge 0, weil sie in der Tabelle fehlt oder laut Steuerung kein Werkzeug steckt, und es kommt auf sie an | bestätigen |
| `tool_length_mismatch`: Ein Werkzeug arbeitet mit der Länge eines anderen, oder das `H` ist falsch | bestätigen |
| `tool_length_unused`: Das Programm rechnet ohne Werkzeuglänge, obwohl das Werkzeug laut Tabelle eine hat oder laut Steuerung keines steckt | bestätigen |
| `tool_data_differs`: LinuxCNC rechnet bei einem benutzten Werkzeug mit anderen Maßen, als in der Werkzeugtabelle stehen | bestätigen |
| `tool_table_changed`: Das Programm ändert Werkzeuglängen mit `G10 L1` | bestätigen |
| `tool_change_aborted`: Der letzte Werkzeugwechsel wurde abgebrochen, und LinuxCNC fragt nicht noch einmal nach dem Werkzeug (ADR-0027) | bestätigen |
| `low_start`: Das Programm fährt zur Seite, bevor es selbst eine Höhe wählt, und will danach höher sein. Nach einem abgebrochenen Lauf: Es hebt Z nicht zuerst ganz nach oben | bestätigen |
| `zero_from_position`: Das Programm legt seinen Nullpunkt dorthin, wo die Maschine beim Start steht | bestätigen |
| `slanting_move`: X und Y fahren mit, obwohl der Satz keine von beiden nennt, meist nach `G40` (ADR-0027) | bestätigen |
| `slanting_move_in_air`: Dasselbe über dem Werkstück | Hinweis |
| `wcs_changed`: Das Programm arbeitet in einem anderen Nullpunktsystem, als der Bediener erwartet | bestätigen |
| `shift_changed`: Eine Verschiebung (`G52`, `G92`), die gilt oder die es zurücknimmt, führt es woandershin, als der Bediener erwartet | bestätigen |
| `origin_changed`: Ein Nullpunkt, eine Drehung oder eine Stelle für `G28` oder `G30`, die ein anderes Programm verstellt hat, führt es woandershin | bestätigen |
| `probing`: Das Programm tastet an, die Bahn danach ist unbekannt | bestätigen |
| `tapping`: Gewinde mit `G33.1`, die Achse fährt tiefer als programmiert | bestätigen |
| `tapping_cycle`: Gewinde mit `G74` oder `G84`, Spindel und Achse sind nicht gekoppelt | bestätigen |
| `spindle_speed_unset`: Die Spindel läuft an, ohne dass das Programm vorher ein `S` nennt | bestätigen |
| `unset_parameter`: Das Programm liest einen Wert, den es nicht selbst gesetzt hat | bestätigen |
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
- **Was der Bediener kennt.** Ein Programm kann alles verstellen, wovon aus LinuxCNC eine Stelle
  misst: das gewählte Nullpunktsystem, jeden Nullpunkt samt Drehung (`G10 L2`, `G10 L20`), eine
  Verschiebung (`G52`, `G92`) und die Stellen für `G28` und `G30`. Nach einem „Stopp" bleibt alles
  so stehen, sogar was LinuxCNC erst vorausgelesen hatte. `M2` stellt auf `G54` zurück, den Rest
  lässt auch `M2` stehen. Wer ein Teil in Lagen fräst und jede mit `G52 Z…` tiefer legt, begann
  nach einem Stopp in der dritten um zwei Lagen zu tief, und `G0 Z5` endete im Werkstück (B-124).

  Der Service merkt sich deshalb, welche Nullpunkte der Bediener kennt (`core/zero_points.py`).
  Einer Zahl in LinuxCNC sieht niemand an, von wem sie stammt. Deshalb kündigt jedes Kommando
  vorher an, was der Bediener damit setzt, der Knopf von sich aus, eine MDI-Zeile liest der Service
  (`core/typed_line.py`). Nur das kennt er danach. Alles andere war ein Programm, und er kennt es
  erst, wenn er es im Startdialog bestätigt. Was eine Zeile nicht verrät, etwa ein Unterprogramm aus
  einer anderen Datei, gilt als unbekannt. Mit dem Absenden eines Starts endet seine letzte
  Handlung, auch wenn LinuxCNC ihn ablehnt: Bis zum Fehler hat es alles schon gelesen und behalten.

  Angekündigt ist noch nicht ausgeführt. Der Maschinenprozess sagt, was daraus wurde:

  | Was daraus wurde | Danach zählt |
  |---|---|
  | gar nicht begonnen (`begun: false`), etwa weil die Maschine beschäftigt ist | weiter, was davor war. Es kann noch unterwegs sein: Ein Gerät tippt `G52 X60`, und an einem zweiten drückt gleich danach jemand einen Knopf (B-151) |
  | bis zu seinem Ende ausgeführt. Für eine MDI-Zeile sagt das nicht ihre Antwort, sondern erst `finished_command` im Status | was er damit gesetzt hat |
  | gescheitert, mit einer Meldung | weiter, was davor war. Hat sich trotzdem etwas davon geändert, ist genau das unklar |
  | gestoppt oder ohne Antwort: `G4 P1 G92.1`, und in der Pause drückt jemand „Stopp" (B-152) | alles unklar, was er damit setzen wollte. Dieselbe Zeile noch einmal bis zum Ende genügt |

  Ob eine Zeile zu Ende kam und welche Nullpunkte gelten, liest der Service aus demselben Status.
  Zwei Geräte können im selben Augenblick etwas setzen. An den Zahlen wäre nicht zu sehen, wer davon
  was gesetzt hat. Bis das erste seine Antwort hat, lehnt der Service das zweite ab.

  LinuxCNC kennt nur eine Verschiebung für alle Nullpunktsysteme. Der Bediener denkt an eines davon,
  und das muss nicht das sein, das gerade gilt: Nach jedem Programm stellt `M2` auf `G54`. Mit `G92`
  nullt er, oder er misst nur. `G92.1` nimmt auch ein `G52` zurück, das er vergessen hat. An anderen
  Steuerungen sind `G52` und `G92` zwei verschiedene Verschiebungen, und `M30` hebt `G52` auf. Was er
  beim Tippen meint, steht nicht in der Zeile. Zehn Gegenprüfungen fanden in jeder Regel, die es
  erraten oder eine Ausnahme machen wollte, eine Lücke, durch die ein Programm ohne eine Frage
  danebenfuhr (zuletzt B-161 bis B-169).

  Deshalb rät der Service nicht mehr, und es gibt keine Ausnahme. Zu jedem Nullpunkt, je System und
  je Achse, merkt er sich die Zahl und dazu:

  | Vermerk | Er entsteht | Er endet |
  |---|---|---|
  | die Verschiebung, mit der er ihn zuletzt *gesehen* hat | wenn er ihn dorthin legt, wo das Werkzeug steht (Knopf, `G10 L20`), oder wenn ein bestätigtes Programm bis zu seinem Ende lief, das dort *fräst*, und zwar mit dem, was beim Start gilt | wenn er ihn wieder sieht |
  | *offen* | sobald danach jemand in MDI eine Verschiebung setzt, für **alle** Systeme zugleich | wenn er ihn wieder sieht |

  **Ohne eine Frage startet ein Programm nur, wenn keiner der Nullpunkte offen ist, die es benutzt,
  und wenn sie dort liegen, wo er sie zuletzt gesehen hat.** Sonst fragt der Dialog. Bestätigt er und
  läuft das Programm bis zu seinem Ende, ist der Vermerk geschlossen.

  Jede Zeile zählt, die eine Verschiebung setzt:

  - auch wenn er sie gleich wieder zurücknimmt. Er tippt `G52 X60 Z4` und räumt mit `G92.1` „ein altes
    `G92`" auf. Dann ist auch sein `G52` weg, und er weiß es nicht (B-165). Wer mit `G92` misst, wird
    deshalb danach einmal gefragt. Früher galt, was in einem Zug getippt war, als eins. Das ließ sich
    nicht halten: Dazwischen kann ein zweites Gerät tippen oder jemand ein anderes Programm laden.
  - auch wenn sie nichts ändert. Er nullt das nächste erste Teil, während `G52 X60 Z4` noch gilt, fräst
    es und tippt dieselbe Zeile für das zweite noch einmal. Die Null liegt aber dort, wo er genullt hat,
    und das Programm bohrt noch einmal im ersten Teil (B-166).
  - auch wenn sie gescheitert, gestoppt oder ohne Antwort geblieben ist und sich dabei etwas geändert
    haben kann. Dann ist dazu *unklar*, was gilt, und der Dialog sagt das.
  - auch wenn ihr nicht anzusehen ist, ob sie eine setzt. `M98 P100` in MDI ruft ein Unterprogramm auf,
    das hinter dem `M2` des geladenen Programms steht, und darin kann ein `G52` stehen.

  Nur wer eine Verschiebung zurücknimmt, wo er keine kennt, ändert nichts an dem, was er weiß. Sonst
  bekäme eine zweite Frage, wer dem Rat des Dialogs folgt und mit `G92.1` aufräumt, was ein Programm
  stehen ließ.

  Gesehen hat er nur, was wirklich gefräst wurde:

  - **Erst, wenn das Programm bis zu seinem Ende lief.** Er bestätigt, das Werkzeug fährt woandershin
    als gedacht, und er drückt „Stopp". Beim nächsten Druck auf „Start" führe es sonst ohne ein Wort
    wieder dorthin. Oder er stoppt, bevor es zum zweiten Schraubstock kommt, und das nächste Programm
    bohrt dort still daneben (B-169). Ob es zu Ende lief, sagt `finished_command` im Status. Nach einem
    „Stopp" fragt der Dialog noch einmal dasselbe. Dass er etwas *nur gelesen* hat, merkt sich der
    Service eigens. Räumt danach jemand auf, liegt der Nullpunkt wieder, wo er ihn zuletzt sah.
    Vielleicht rechnet er aber mit dem, was im Dialog stand. Also fragt der auch dann, bis dort jemand
    nullt oder ein Programm bis zu seinem Ende fräst.
  - **Wo es fräst.** Fährt ein Programm in G54 nur nach oben und fräst dann in G55, sagt das über das
    Teil in G54 nichts. Danach lief eines für G54 still 4 mm zu tief (B-167). Ebenso zählt für die
    Frage, ob es in einem anderen System arbeitet als zuletzt der Bediener, nur, wo es fräst. Gefräst
    hat es in einem System, wenn es dort im Vorschub tiefer kommt, als es dort schon einmal stand.
    Vorschub allein genügt nicht: Manches fährt mit `G1 Z20` an oder parkt mit `G1 X0 Y0`. Nicht zählt,
    was in einem System zur Seite fährt, während die Höhe aus einem anderen oder aus der Maschine
    stammt. Kommt ein Programm in keinem System tiefer, zählt jede Fahrt im Vorschub, denn irgendwo
    fräst es wohl, vielleicht in der Höhe, auf die es jemand von Hand gestellt hat.
  - **Mit dem, was beim Start gilt.** Nimmt es selbst die Verschiebung zurück, bevor es fräst, sagt das
    nichts über das nächste, das sie nicht zurücknimmt. Er bestätigt eines mit `G92.1` im Kopf und
    denkt, seine Verschiebung gelte danach weiter. Der Vermerk bleibt deshalb offen. Beim nächsten Mal
    gilt beim Start keine mehr, das sagt ihm der Dialog, und danach ist es erledigt. Oder er liest,
    dass es sie zurücknimmt, und rechnet ab da mit keiner. Holt ein späteres Programm sie mit `G92.3`
    zurück, liegt die Null, wo er sie einmal sah. Auch dann ist der Vermerk deshalb offen.
  - **Je Achse.** Bohrt es nur in Z, hat er nach X und Y nicht gesehen. Das nächste fuhr dort 45 mm
    daneben, ohne eine Frage (B-162).
  - **Nicht, was am Ende übrig ist.** Manches räumt am Schluss mit `G92.1` auf und fährt dann noch zur
    Seite. Gesehen hat er es mit der Verschiebung (B-162).
  - **Nur, was sich vergleichen ließ.** Ohne Vorschau weiß niemand, worin ein Programm arbeitet. Der
    Service fragt dann nach allem, was anders ist, und zwar bei jedem Start, und danach ist nichts
    davon bekannt. Vorher galt G54 als bestätigt, und gearbeitet hat das Programm in G55 (B-163).
    Es zählt wie ein gestopptes: Gelesen hat er es.

  Weiter gilt:

  - Beginnt LinuxCNC neu, während eine Verschiebung gilt, ist alles offen, was sie verschiebt. An
    anderen Steuerungen endet sie mit dem Ausschalten. Nur von einer, die ein Programm stehen ließ und
    nach der noch niemand gefragt hat, weiß der Bediener nichts, und dann endet für ihn auch keine.
  - Den Betrag zählt er von dem Nullpunkt aus, den er kennt. Hatte ein Programm den verstellt, bohrte
    das nächste 45 mm daneben, ohne eine Frage (B-146).
  - Unter einer Verschiebung genullt, liegt die Null dort, wo er steht, auch wenn ein Programm sie
    stehen ließ. Fällt sie weg, liegt die Null woanders, und die Prüfung fragt (B-129, B-154).
  - Mit `G10 L2` nennt er die Zahl des Nullpunkts. Ob er die bisherige Verschiebung dazurechnet, weiß
    niemand. Kannte er ihn verschoben, ist er danach offen.
  - Steht er auf der angezeigten Null und tippt `G92 X0`, ändert sich nichts. Hat ein Programm den
    Nullpunkt dorthin verstellt, ist er danach *unklar*, siehe unten.
  - Holt ein Programm mit `G92.3` eine ausgesetzte zurück und er bestätigt das, ist es danach offen. Was
    er im Dialog gelesen hat, damit rechnet er vielleicht.

  Vier Preise hat das. Wer mit `G92` misst, bekommt eine Frage. Ein Programm, das eine Verschiebung im
  Kopf zurücknimmt, fragt zweimal statt einmal. Eines, das in einem offenen System nur fährt, fragt bei
  jedem Start, bis dort jemand nullt oder fräst. Und nach einem „Stopp" kommt eine Frage, die schon
  beantwortet war, noch einmal.

  Für den Dialog merkt sich der Service je System die letzten drei verschiedenen Verschiebungen, die
  seither eingegeben worden sind, jede als Ganzes, X, Y und Z zusammen. Achse für Achse gemerkt, riet
  der Dialog zu `G52 X60 Y30` aus zwei Zeilen, die nie zusammen galten. Ob er fragt, hängt davon nicht
  ab. Fällt eine vierte heraus, fehlt sie nur im Satz.

  Der Satz im Dialog sagt für jedes System, in dem das Programm fährt, wo die Null liegt, zu Beginn und
  am Ende, und nennt auch eine Verschiebung, mit der er vielleicht rechnet und die es nicht mehr gibt.
  Er sagt, was nach dem Programm davon noch gilt, denn vielleicht fräst jemand gleich danach das nächste
  Teil. Er sagt, dass `G52` und `G92` einander ersetzen, in welchem System ein `G92` die Null gezeigt
  hat und in welchem System das Programm nur im Eilgang fährt. Und er rät zu etwas, nach dem das
  Programm dort fährt, wo er es will. All das liest ein Test aus dem Satz heraus und vergleicht es mit
  dem, was LinuxCNC tut (`tests/test_operator_model.py`).

  Fährt ein Programm teils mit der Verschiebung und teils ohne sie, und gilt sie danach noch, fragt der
  Dialog bei jedem Start. Das tut eines mit `G92.2` und später `G92.3`.

  In welchen Systemen ein Programm mit der Verschiebung vom Start arbeitet, sagt die Vorschau.
  LinuxCNC nennt ihr die Verschiebung aber auch bei jedem Wechsel des Systems noch einmal,
  unverändert. Eine eigene des Programms ist sie nur, wenn der Satz sie nennt oder ihr Wert ein
  anderer wird. Sonst galt sie nach einer Bestätigung für G55 als zurückgenommen, und niemand fragte
  mehr (B-157). Holt das Programm mit `G92.3` oder `M72` zurück, was `G92.2` ausgesetzt hat, ist es
  wieder die vom Start (B-160). Nach `G52` und `G92.1` tut `M72` das nicht.

  Galt beim Nullen die Drehung aus einem Programm oder der Versatz eines anderen Werkzeugs, ist der
  Nullpunkt danach *unklar*. Ebenso, wenn seine Zeile mit einem Wert rechnet, den er nicht kennt
  (`#5221`). Das ist eigens vermerkt, denn an der Zahl ist es nicht immer zu sehen (B-149). Beim
  Vergleich der Wege liegt ein unklarer Nullpunkt sicher woanders, und so fragt die Prüfung, sobald
  ein Programm ihn benutzt. Bestätigt er, kennt er ihn nur in den Achsen, die dieses Programm fährt.

  Zweimal macht auch er selbst ihn unklar. Dreht er ein System, dessen Null verschoben ist, wandert
  sie: LinuxCNC dreht um den Nullpunkt, nicht um die Null. Und in einem gedrehten System hängen X und
  Y beide an jeder der zwei Zahlen. Nennt er mit `G10 L2 P1 X161` nur eine, wandert auch Y. Mit dem
  Werkzeug genullt (`G10 L20`), setzt LinuxCNC dagegen nur die gedrehte Achse, die er nennt.
- **Der Vergleich der Wege.** Gilt etwas anders, als der Bediener es kennt, liest der
  Vorschauprozess das Programm noch einmal, und zwar von dem Stand aus, den er kennt
  (`core/preview/comparison.py`), mit der gesehenen Verschiebung. Wo eine andere eingegeben oder etwas
  unklar ist, liegt der Nullpunkt dabei sicher woanders. Führen beide Wege die Achsen überall an
  dieselbe Stelle, fragt die Prüfung nichts. Sonst liest er es noch einmal für jede einzelne Änderung,
  als wäre nur sie zurückgenommen. Gefragt wird nach jeder, die den Weg ändert, mit der ersten Zeile,
  in der er sich trennt. Was ein Programm selbst setzt oder zurücknimmt, zählt dadurch von selbst
  nicht, und es gilt auch nicht als bestätigt. Reicht die Zeit nicht (8 s Rechenzeit) oder gibt es gar
  keine Vorschau, fragt die Prüfung nach allem, und das bei jedem Start.
- **Nullpunktsystem.** Wählt ein Programm selbst keines, fährt es in dem, das gerade gilt. Der
  Vergleich geht von dem aus, das der Bediener zuletzt gewählt oder so bestätigt hat. Außerdem
  fragt die Prüfung, wenn ein Programm in einem anderen arbeitet, als er zuletzt von Hand gewählt
  oder genullt hat, nach der Bestätigung nicht mehr. Hat er seit dem letzten Start beide genullt
  oder arbeitet das Programm auch in seinem, fragt sie nicht. Sonst käme die Frage bei jedem
  Wechsel zwischen zwei Schraubstöcken. Nullt er nach einem Lauf X, Y und Z in dem, das jetzt gilt,
  meint er dieses. Nur eine Achse genügt nicht: Vielleicht glaubt er noch an das vorige.
- **Nullen trotz Verschiebung.** `G10 L20` rechnet mit ein, was noch verschoben oder gedreht ist.
  Hebt das nächste Programm es auf, liegt der neue Nullpunkt um so viel daneben. Der Knopf „auf 0
  setzen" nimmt deshalb zuerst die Verschiebung dieser Achse zurück, wenn der Bediener sie nicht
  kennt. Seine eigene bleibt, denn sie wirkt in allen Nullpunktsystemen: Nähme sie der Knopf
  beim Nullen des zweiten Teils zurück, läge das erste daneben (B-139). Wer in MDI nullt, solange
  eine gilt, wird gefragt, sobald sie nicht mehr gilt.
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
  Start zurück, ein alter Vorschub gilt nicht weiter. Die letzte Drehzahl schon, und `M3` ohne `S`
  nimmt sie (B-133). Auch eine Längenkorrektur zur Seite bleibt: Nach `G43.1 X5` fuhr das nächste
  Programm 5 mm daneben, und die Länge passte (B-134). Nach beidem fragt die Prüfung.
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
- Hat ein Programm Nullpunkte verstellt oder der Bediener eine Verschiebung eingegeben, dauert die
  nächste Prüfung länger: ein Durchgang für das, was er kennt, und danach einer für jede einzelne
  Änderung.
- Nach jedem `G52` und `G92` in MDI fragt der Startdialog einmal, auch wenn alles stimmt, und auch,
  wenn es später zurückgenommen ist. Die Knöpfe und `G10 L20` brauchen keine Frage. Das Wiki rät
  deshalb zu ihnen.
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
- **Aus der getippten Zeile schließen, für welches Nullpunktsystem der Bediener verschiebt, ob er mit
  `G92` misst oder nullt und was er mit `G92.1` meint** (so danach umgesetzt): Das sparte Fragen, kostete
  aber immer mehr Regeln, und jede hatte eine Lücke. Nach `G55`, einem Lauf und `M2` zählte ein `G52` für
  G54, gemeint war G55. Wer erst nullte und dann maß, verlor sein `G52` ohne ein Wort (B-151 bis B-162).
- **Prüfung im Browser:** Sicherheit liegt nie im Frontend.
- **Den Zähler von `M98` vor jedem Start zurücksetzen:** Dafür müsste LinuxCNC jedes Mal erst
  ein leeres Programm fahren. Eine Schleife (`o… repeat`) leistet dasselbe ohne diesen Fehler.
- **`G55` nach dem Programmende wiederherstellen:** Das wäre bequem, ändert aber, was
  `M2` nach der G-Code-Norm bedeutet. Der Bediener entscheidet nach der Warnung selbst.
