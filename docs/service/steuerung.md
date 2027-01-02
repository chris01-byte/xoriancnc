# Steuerung: Start, Überwachung, Neustart

Die Steuerung ist LinuxCNC samt [Maschinenprozess](../adr/ADR-0023-maschinenprozess-als-display-programm.md).
Der Service startet sie im Hintergrund und läuft auch dann weiter, wenn sie fehlt.

## Was der Bediener sieht

| Anzeige | Bedeutung | Was zu tun ist |
|---|---|---|
| Steuerung startet | dauert etwa zwei Sekunden, höchstens 20 je Versuch | warten |
| Störung, darunter „Steuerung ausgefallen" | Ursache steht dabei, alle Werte sind leer | Steht die Maschine nicht: **Not-Aus**. Sonst „Steuerung neu starten", einschalten, referenzieren, **Nullpunkte prüfen** |
| Werte blass, im Zustandsfeld „Werte nicht aktuell" | Sie sind älter als eine halbe Sekunde | warten, meist ist es gleich vorbei |
| Keine Verbindung zur Maschine | Seit 2 s kommt nichts Neues: Netz oder Browser stocken, oder der Service ist beendet. Nur im zweiten Fall hält die Maschine von selbst an, sonst läuft ein Programm weiter. Ein gehaltener Jog endet immer | Soll sie stehen: **Not-Aus** |
| Stopp nicht zugestellt | Der Service hat binnen 1 s nicht gesagt, dass er ihn hat. Steht die Verbindung wieder, wird er nachgeholt, höchstens 60 s nach dem Drücken | **Not-Aus** |
| Kein Zugang | Diese Seite hat den Zugangsschlüssel nicht, etwa in einem neuen Fenster oder nach einem Neustart des Rechners. „Stopp" gibt es hier nicht | Die Seite über die [Startseite](installation.md#wer-bedienen-darf) öffnen. Soll die Maschine stehen: **Not-Aus** |
| Zusehen | Dieses Gerät ist im Netz. Es zeigt alles und kann nichts, auch nicht anhalten | Bedienen nur an der Maschine |
| Stopp nicht bestätigt | Der Service hat ihn, meldet aber seit 5 s keinen Stillstand | **Not-Aus** |
| Nach „Stopp" oder einem Dialog nimmt die Seite kurz nur an, was anhält | Absicht: Wer noch drückt, meinte, was eben noch dort war | loslassen, eine knappe Sekunde warten |
| Nicht lesbar: … | Diese Angaben fehlen, alle anderen stimmen. Der Grund steht im Protokoll | Stopp und Ausschalten gehen. Fehlt die Tätigkeit, ist unbekannt, ob sich etwas bewegt |
| Referenzschalter schon ausgelöst | Die Achse führe zuerst von ihm weg, andersherum als sonst | An der Maschine nachsehen. Steht sie nicht darauf, klemmt er oder ist falsch angeschlossen: **nicht starten** |
| Ein Referenzschalter war eben noch ausgelöst … | Er ging aus, ohne dass etwas fuhr. Wahrscheinlich ist sein Kabel lose | Schalter und Kabel ansehen, dann den Dialog neu öffnen |
| Achse ohne Referenzschalter | Laut Profil referenziert sie von Hand und gilt dort als referenziert, wo sie steht | Nur bestätigen, wenn sie genau an ihrer Marke steht |
| Endschalter ausgelöst: … | Eine Achse steht auf ihrem Endschalter. So lange lässt sich die Maschine nicht einschalten | Unter „Einrichten“ **„Vom Endschalter wegfahren“**. Steht sie nicht darauf, Schalter und Kabel prüfen: Ein abgerissener Draht sieht genauso aus |
| Der Antrieb … meldet eine Störung. Hat er Strom? | Karte und Steuerung arbeiten, der Antrieb nicht | Not-Aus entriegelt? Sonst nachsehen, was der Antrieb anzeigt |
| Die Mesa-Karte antwortet nicht mehr. … | Alle Achsen stehen, und die Steuerung hat sich beendet: Was die Karte zuletzt an Schaltern meldete, gilt nicht mehr | Ihr Netzwerkkabel und ihren Strom prüfen, dann **„Steuerung neu starten“** |
| Die Mesa-Karte hat sich abgeschaltet, oder ihren Klemmen fehlt der Strom. … | Ebenso. Sie antwortet aber noch: Ihr Watchdog hat ausgelöst, weil ein Takt zu spät kam, oder die 24 V an den Klemmen sind weg | Den Strom an den Klemmen prüfen, dann **„Steuerung neu starten“**. Kommt es wieder, ist der Rechner überlastet |
| Die Referenzfahrt ist abgebrochen. … | Ein Referenzschalter löste zu früh aus, klemmt oder war nicht zu finden. Der erste Satz nennt Achse und Grund | An der Maschine nachsehen, dann neu beginnen |

Die Nullpunkte gehören dazu: Fällt der Strom des Rechners in dem Augenblick aus, in dem
sie gesetzt werden, können die letzten 0,3 s fehlen. Danach fragt die Startprüfung in
jedem Nullpunktsystem einmal, ob es noch stimmt (ADR-0030).

Von allein startet nichts neu. Stopp und Ausschalten bleiben auch nach einem
Ausfall anklickbar. Der Service antwortet dann aber ehrlich, dass sie die
Maschine nicht erreicht haben.

## Was bei einem Ausfall geschieht

Gemessen im Simulator, X-Achse mit 1500 mm/min, wahre Achslage aus dem HAL:

| Ausfall | Wer hält an | Achse steht nach | Weg |
|---|---|---|---|
| `milltask` beendet | Freigabekette | 0,25 s | 5 mm |
| `milltask` eingefroren | Freigabekette | 0,2 bis 0,4 s, rechnerisch bis 0,45 s | 4 bis 10 mm |
| Maschinenprozess eingefroren | Freigabekette | 0,25 s | 5 mm |
| Maschinenprozess beendet | LinuxCNC beendet sich, ohne Bremsrampe | 0,05 s | 1 mm |
| Service beendet, auch mit `kill -9` | Maschinenprozess, geregelt | 0,15 s | 2 mm |
| Service eingefroren, nur als Dienst installiert | erst systemd, dann der Maschinenprozess, geregelt | 7,7 bis 10,2 s | bis 255 mm |

Ein eingefrorenes `milltask` fällt erst auf, wenn der Maschinenprozess es das nächste Mal ruft,
alle 0,2 s. Die [Freigabekette](../adr/ADR-0024-freigabekette-im-hal.md) bremst 0,15 s nach
dem letzten Lebenszeichen und nimmt danach die Freigabe weg, sobald jede Achse stehen
kann. Wie lange das dauert, rechnet der Generator aus dem Profil aus (ADR-0029), höchstens
1,15 s, im Simulator 0,48 s. Meldet die Karte oder ein Antrieb eine Störung, nimmt sie die
Freigabe sofort weg. Sie ersetzt keinen Not-Aus und ist **noch an keiner Maschine geprüft**.

**Friert der Service ein, wirkt „Stopp" so lange nicht.** Die Seite zeigt nach 2 s „Keine Verbindung
zur Maschine". Soll sie stehen, hilft nur der **Not-Aus**. systemd wartet 10 s auf ein Lebenszeichen des
Service, das alle 2,5 s kommt. Danach beendet es ihn, und etwa 5 s später ist der Bildschirm wieder da.
Kürzer darf die Frist nicht sein, sonst bräche ein Rechner, der nur stockt, das Programm ab. Wo der
Service hing, steht im Journal. Im Terminal gestartet, etwa für den Simulator, beendet ihn niemand.

Dass die Achsen auch unter systemd bremsen, liegt daran, dass `xorian-machine@.service` nur den Starter
beendet (`KillMode=process`) und der den Maschinenprozess anhalten lässt. Ein `systemctl kill` ohne `--kill-whom=main` tötet
dort auch den Echtzeitteil. Dann bremst niemand mehr, und die Ausgänge bleiben
stehen, bis die Karte selbst abschaltet.

Geregelt heißt: Die Maschine bekommt so lange Zeit, wie sie wirklich bremst. Eine schwere
braucht dafür Sekunden (siehe „Anhalten"), der Service wartet beim Beenden bis zu 15 s darauf.

Stockt der Rechner nur kurz, löst sie ebenfalls aus. Die Steuerung läuft dann
weiter, meldet „Das Lebenszeichen blieb … s aus", und die Maschine muss neu
eingeschaltet und referenziert werden.

Einen Jog hält sie genauso an wie ein Programm. Eine Referenzfahrt endet dagegen ohne
Bremsrampe. Schon ein Stocken von 0,15 s beendet einen Schritt-Jog vor seinem Ziel,
die Oberfläche nennt dann den Grund.

Zwei weitere Meldungen kommen, obwohl kein Prozess gestorben ist:

| Meldung | Bedeutung |
|---|---|
| LinuxCNC hat den Not-Aus nicht bemerkt | Die Not-Aus-Kette war offen, LinuxCNC meldete 0,5 s später noch „ein". Kommt das wieder, die Rückmeldung am Eingang der Karte prüfen: Auch ein kurzer Wackler zählt |
| Der Echtzeitteil von LinuxCNC steht | Er rechnet nicht mehr, seine Ausgänge blieben stehen. Die Steuerung wird deshalb beendet |

## Anhalten

„Stopp" bricht alles ab und meldet sich erst zurück, wenn alle Achsen stehen. Das kann bei einer
schweren Maschine Sekunden dauern: LinuxCNC bremst einzelne Zeilen und Eilgänge nur mit der
halben Beschleunigung aus dem Profil, enge Bögen mit der halben bis zu einem Viertel. Der
**Bremsweg** ist dann zwei- bis viermal so lang wie berechnet. Wie schnell dagegen Not-Aus die
Achsen anhält, bestimmen die Antriebe. Beides vor der ersten Arbeit an der Maschine messen.

Gemessen im Simulator aus 3000 mm/min, vom Kommando bis zum Stillstand:

| Bewegung | 300 mm/s² | 50 mm/s² |
|---|---|---|
| Gerade im Programm | 0,2 s | 1,0 s |
| Eilgang als einzelne Zeile | 0,4 s | 2,0 s |
| enger Kreis im Programm | 0,3 s | 1,9 s |
| einzelner Bogen | 0,7 s | 3,4 s |

Wirkt ein Schritt nicht, folgt von allein der nächste
([ADR-0025](../adr/ADR-0025-zustandsmodell-und-kommandos-im-maschinenprozess.md)):

| Meldung | Was geschehen ist |
|---|---|
| Der Jog der Achse … endet nicht, alles wird abgebrochen | LinuxCNC nahm das Loslassen nicht an |
| Der Abbruch wirkt nicht, die Maschine wird ausgeschaltet | LinuxCNC wurde nach dem Abbruch 0,35 s lang nicht langsamer |
| LinuxCNC hat die Maschine nicht ausgeschaltet | Es reagiert auf nichts mehr. Die Freigabekette hat abgeschaltet, die Steuerung ist ausgefallen |
| LinuxCNC übernimmt Nullpunkt, Werkzeuglänge oder modale G-Codes nicht wie angezeigt | Nach einem Lauf ließ sich LinuxCNC nicht auf den angezeigten Stand bringen. Bis das gelingt, fährt kein Programm und keine MDI-Zeile |
| Achse … angehalten: Der Jog wurde nicht mehr erneuert | Der Totmann: Browser, Netz oder Service haben gestockt. Zum Weiterfahren neu drücken |

Die ersten vier dürfen im Betrieb nie vorkommen. Erscheint eine davon, die Maschine nicht
weiter benutzen, sondern das Protokoll sichern und die Ursache suchen.

**Nach jedem Ausschalten ist eine neue Referenzfahrt nötig**, auch nach Not-Aus und
nachdem die Freigabekette abgeschaltet hat. Stromlose Achsen lassen sich verschieben, und
die Steuerung merkt es nicht.

**Nach jedem Programm gelten wieder Millimeter und absolute Maße** (`G21 G90`), gleich ob es
zu Ende lief oder gestoppt wurde. Auch die Overrides wirken dann wieder. Wer in MDI mit `G20`
oder `G91` arbeitet, tippt es danach neu. Nullpunktsystem, `G92` und Längenkorrektur bleiben
nach einem Stopp, wie die Anzeige sie nennt.

## Programm laden, prüfen, starten

Beim Laden legt der Service eine **Laufkopie** an. Nur sie öffnet LinuxCNC. Das Original
darf danach bearbeitet oder gelöscht werden, auch während es läuft
([ADR-0026](../adr/ADR-0026-vorschauprozess-laufkopie-startpruefung.md)). Die Oberfläche
sagt dann „Original geändert. Gefahren wird die geladene Fassung von …".

„Start" und „Probelauf" prüfen zuerst und fragen dann. Nichts davon bewegt die Maschine:

| Anzeige im Startdialog | Was zu tun ist |
|---|---|
| Achse … fährt bis … mm | Nullpunkt, Werkzeuglänge oder Programm stimmen nicht. Der Start ist gesperrt |
| Werkzeug T… steht nicht in der Werkzeugtabelle | Werkzeug eintragen, neu prüfen |
| Diese Zeile ist gesperrt | Das Programm schreibt Dateien oder führt Befehle des Rechners aus. Zeile entfernen |
| M53 P0 ist gesperrt | Zeile entfernen. Sie schaltet einen Eingang ab, über den der Echtzeitteil die Achsen bei einem Ausfall geregelt bremst |
| M61, M99, M100 bis M199, M6 ohne T, G10 L0, ein berechneter Befehl | Damit fährt die Maschine etwas anderes als die Vorschau, oder sie bricht mitten im Programm ab. Zeile ändern |
| Eine Bewegung im selben Satz wie M6 oder M66 führt LinuxCNC nicht aus | Den Satz teilen: erst der Wechsel, in der nächsten Zeile die Bewegung |
| M98 mit L zählt LinuxCNC nach einem Stopp falsch weiter | `o100 repeat [5]`, Aufruf ohne L, `o100 endrepeat` |
| Splines fährt LinuxCNC anders als programmiert | Im CAM Bögen oder kurze Geraden ausgeben lassen |
| Bei G64 mit P lässt LinuxCNC volle Umdrehungen aus | Jede Umdrehung als eigenen Bogen schreiben |
| Diesen vollen Kreis lässt LinuxCNC je nach Rundung aus | Den Kreis als zwei Halbkreise schreiben. Im CAM: Bögen bis höchstens 180° |
| Mit Radiuskorrektur (G41, G42) lässt LinuxCNC diesen vollen Kreis aus | Den Kreis als zwei Halbkreise schreiben, oder das CAM die Korrektur selbst rechnen lassen |
| Das Programm endet mit % und eingeschalteter Radiuskorrektur | `G40` und `M30` vor das `%` schreiben |
| Die Bohrzyklen G87 und G88 sind in LinuxCNC nicht fertig | Statt `G88` gehen `G85` und `G89`. `G87` als einzelne Wege schreiben |
| Hier endet die Datei ohne M2, M30 oder % | `M2` anhängen |
| Werkzeug T… hat … die Länge 0 | Länge messen und eintragen. Bestätigen nur, wenn der Nullpunkt mit diesem Werkzeug gesetzt ist |
| Laut Steuerung ist kein Werkzeug in der Spindel | So ist es nach jedem Neustart, auch wenn noch eines steckt. Der Nullpunkt gilt aber weiter, und ohne Längenkorrektur fährt das Programm von gestern um die ganze Länge zu tief. Unter „Werkzeuge“ mit „Was steckt?“ nennen, dann neu prüfen |
| Werkzeug T… arbeitet mit der Längenkorrektur … | Nach dem Wechsel gilt noch die Länge des vorigen, im Programm fehlt ein `G43`. Oder hinter `G43` steht das `H` eines anderen |
| Werkzeug T… ist laut Werkzeugtabelle … mm lang, aber das Programm rechnet ohne diese Länge | Im Programm fehlt `G43`, oder ein `G49` schaltet es aus. Bestätigen nur, wenn Z mit genau diesem Werkzeug und ohne Längenkorrektur auf 0 gesetzt ist. Sonst fährt es um die ganze Länge zu tief |
| Das Programm fährt zuerst zur Seite, in der Höhe, in der das Werkzeug jetzt steht … | Steht der Fräser noch im Werkstück, zieht er quer hindurch. [„Sicher anfahren"](#sicher-anfahren) wählen, oder abbrechen, Z nach oben fahren, neu prüfen |
| Z in G54 ist mit T… genullt. Da war es … mm lang, jetzt sind es … mm | Die Länge ist seither um mehr als 0,5 mm kürzer. Ist es noch derselbe Fräser, stimmt entweder die Länge nicht oder der Nullpunkt. Abbrechen, Z mit diesem Werkzeug neu setzen, neu prüfen. Steckt unter der Nummer ein anderer, kürzerer Fräser, bestätigen |
| Hier hat zuletzt „…“ gefräst, oder jemand hat genullt, und dieses Programm fährt daran vorbei | Es kommt dort tiefer, als bisher Luft war. Steht das Teil noch da, [„Sicher anfahren"](#sicher-anfahren) wählen. Von Hand geht es auch: abbrechen, Z **ganz** nach oben und dann X und Y über das eigene Teil fahren, neu prüfen. Nur Z hochzufahren, genügt nicht: Es kommt genau dort wieder herunter. Bleibt die Frage auch danach, oder rät der Dialog zu `G53 G0 Z0`, liegt die Stelle mitten im Programm, und nur dort lässt sich das ändern. Ist das Teil weg, bestätigen. Auf demselben Weg fragt er dann nicht mehr, bis dort wieder jemand fräst oder nullt |
| An einer Kante dieses Teils stand die Spitze beim Nullen höher, als dieses Programm darüber fährt | Vielleicht gilt in Z noch der Nullpunkt vom vorigen, flacheren Teil. Z neu nullen und neu prüfen |
| Hier fährt es über sein eigenes Teil, bevor es daran fräst | Später fährt es dort höher, etwa weil es zwei verschieden hohe Teile fräst. „Sicher anfahren" wählen, oder abbrechen, Z **ganz** nach oben und dann X und Y über das erste Teil fahren, neu prüfen |
| Hier fährt es über ein Teil, an dem es davor selbst gefräst hat | Mit dem nächsten Nullpunkt (`G55`, `G52`) liegt dieselbe Höhe tiefer, und das vorige Teil steht noch da. Im Programm davor mit `G53 G0 Z0` ganz nach oben fahren und neu laden |
| Der Service weiß nicht, was auf dem Tisch steht | Nachsehen, ob auf dem Weg etwas Höheres steht, und bestätigen. Danach kennt er nur, woran seither gefräst oder genullt wird. So ist es beim allerersten Programm, nach einem Update, einem Stromausfall, mit geänderten Achsen und wenn er mehr als 60 Teile kennt |
| Der letzte Lauf ist abgebrochen, und Z war seither nicht ganz oben | Vielleicht steckt der Fräser noch im Werkstück, oder es ragt höher auf, als dieses Programm annimmt. „Sicher anfahren" wählen, oder abbrechen, Z **ganz** nach oben fahren, neu prüfen. Danach fragt niemand mehr |
| Das Programm legt hier seinen Nullpunkt dorthin, wo die Maschine beim Start steht (G92 oder G10 L20) | Bestätigen nur, wenn die Spitze jetzt genau dort steht, wo der Nullpunkt sein soll. Nach einem „Stopp" ist das nie so |
| Der letzte Werkzeugwechsel wurde abgebrochen | LinuxCNC rechnet mit dem vorigen Werkzeug und fragt nicht danach. Nachsehen, was steckt, und es unter „Werkzeuge“ mit „Was steckt?“ nennen. Dann neu prüfen |
| Zuletzt galt G55, jetzt gilt G54 | Jedes Programmende stellt auf G54 zurück, ein „Stopp" nicht. Das richtige System wählen, neu prüfen |
| Das Programm arbeitet in G54, von Hand gewählt oder gesetzt ist zuletzt G55 | Das Programm wählt sein System selbst. Liegt das Teil dort, wo G55 gesetzt ist, abbrechen und das Programm ändern oder G54 setzen. Steht dort „nur aus Versehen neu gesetzt“: Wer nach dem Programmende vergessen hat, G54 zu wählen, hat G55 verstellt. Dann beide neu setzen |
| Jetzt gilt G55, nicht G54. Beim Wechseln gab es eine Fehlermeldung, oder jemand hat es gestoppt | Scheitert `G55 G0 X500` an der Grenze oder stoppt jemand die Fahrt, gilt G55 trotzdem. Das richtige System wählen, neu prüfen |
| Es gilt eine Verschiebung um … (G52 oder G92), aus MDI oder von einem früheren Programm | **Start gesperrt** (ADR-0037). In MDI `G92.1` eingeben und neu prüfen. Wer mit `G92` genullt hat, in MDI oder mit einem Programm, oder unter der Verschiebung mit `G10 L20`, nullt danach noch einmal: LinuxCNC hat sie eingerechnet, und ohne sie liegt der Nullpunkt um so viel daneben. Ein zweites Teil bekommt ein eigenes Koordinatensystem, etwa G55 |
| Eine Verschiebung um … ist mit G92.2 nur ausgesetzt, und G92.3 im Programm holt sie zurück | **Start gesperrt.** In MDI `G92.1` eingeben, neu prüfen |
| Es gilt eine Verschiebung um …. Dieses Programm fährt ohne sie, und kein anderes startet mit ihr | Nur ein Hinweis: Es nimmt sie selbst zurück oder setzt eine eigene. In der Zeile „Nullpunkt“ steht, wovon es ausgeht |
| In MDI oder von einem Programm ist eine Verschiebung um … gesetzt oder zurückgenommen worden | Programme fahren immer ohne, von dem Nullpunkt aus, den der Satz nennt. Auch was ein Programm mit `G92` selbst genullt hat, gilt nur in ihm. Liegt das Teil dort, bestätigen. Sonst den Nullpunkt mit den Knöpfen neu setzen, neu prüfen |
| Vielleicht hat jemand in MDI oder ein Programm eine Verschiebung gesetzt | Ebenso. Um wie viel, weiß der Service nicht: Sie war 0, es war ein Unterprogramm mit `M98`, ein Programm ohne Vorschau, oder es ist der erste Start nach einem Update |
| In G54 fährt dieses Programm vielleicht nur, ohne zu fräsen | Es fährt dort hoch, an oder zur Seite. Bestätigen genügt für diesen Start. Vom Teil hat dabei niemand etwas gesehen, deshalb kommt die Frage wieder, bis dort jemand nullt oder ein Programm fräst |
| Der Nullpunkt G54 ist verstellt | Ein früheres Programm oder eine Zeile in MDI hat ihn geändert (`G10`). Stimmt er so, bestätigen. Sonst neu setzen, neu prüfen. Ist er gedreht, zuerst die Zeile eingeben, die der Satz nennt, danach X und Y neu setzen |
| Der Nullpunkt G54 liegt in …, wo er zuletzt genullt oder gefräst wurde | Dazwischen stand in einem Startdialog etwas anderes, oder jemand hat in MDI eine Zeile mit `G10` eingegeben, für dieses System oder während es galt. Wer mit etwas anderem rechnet, setzt ihn neu, neu prüfen. Stimmt er, bestätigen |
| Ob der Nullpunkt G54 in … stimmt, ist unklar | Beim Nullen galt eine Verschiebung, eine Drehung aus einem Programm oder die Länge eines anderen Werkzeugs, es kam nicht bis zu seinem Ende, oder es ist der erste Start nach einem Update. Dann kommt die Frage in jedem Nullpunktsystem einmal. Neu setzen, neu prüfen |
| Die Stelle, an die G28 fährt, ist verstellt | Ein früheres Programm enthielt `G28.1`. An die richtige Stelle fahren und in MDI `G28.1` eingeben |
| Das Programm tastet an, oder es ändert die Werkzeugtabelle | Der Weg danach ist nicht geprüft |
| Das Programm benutzt den Parameter #…, ohne ihn vorher zu setzen | Geprüft ist die Bahn für 0, gefahren wird mit dem Wert eines früheren Programms. Besser jeden Wert im Programm setzen, bevor er gelesen wird |
| Ab hier fährt das Programm im Vorschub, und die Spindel steht | Es fehlt ein `M3`, meist nach einem Werkzeugwechsel: `M6` schaltet sie aus. Wo sie zuletzt ausging, steht dabei, in einer Schleife oft weiter unten. Ergänzen, neu laden. Bestätigen nur, wenn das Werkzeug keine Spindel braucht, etwa ein Schleppmesser oder ein Taster, oder wenn es bis zum nächsten `M3` nur durch die Luft geht |
| Ab hier dreht die Spindel mit …, genannt vor dem letzten Werkzeugwechsel | Für das neue Werkzeug nennt das Programm kein `S`: ergänzen. Oder `M72` oder `M73` holt das alte zurück: `M3 S…` hinter das `M72` oder hinter den Aufruf des Unterprogramms schreiben. Neu laden |
| Ab hier dreht die Spindel in der Richtung, die vor dem letzten Werkzeugwechsel galt | Ebenso: `M72` oder `M73` holt auch `M3` oder `M4` zurück |
| Ab hier fährt das Programm im Vorschub, bevor es die Spindel einschaltet | Dasselbe am Anfang. Hat die Spindel einen eigenen Schalter, sie einschalten und bestätigen. Läuft sie beim Prüfen schon, fragt niemand |
| Hier dreht sich die Spindel mit T99, dem Taster, oder: vielleicht steckt noch T99, der Taster | **Start gesperrt** (ADR-0031). Den Fräser einsetzen und unter „Werkzeuge", „Was steckt?" nennen, dann neu prüfen. Steht im Programm ein `M6` auf den Taster, gehört vor das nächste `M3` ein Wechsel auf den Fräser |
| Hier fährt das Programm im Vorschub, und die Spindel soll mit S0 laufen, oder: zurzeit gilt keine Drehzahl | Der Start ist gesperrt, denn sie bliebe stehen. Zu `M3` ein `S` ergänzen. Nach jedem Start der Steuerung, nach jedem Programm und nach „Stopp" gilt keine mehr, nach einem Werkzeugwechsel in MDI, auch mit `M61`, nur eine, die in derselben Zeile steht. An einer Spindel, die sich nur ein- und ausschalten lässt, gilt `rpm_max`, bis jemand `S0` eingibt |
| G96 rechnet die Drehzahl aus dem Abstand zu X0 | Der Start ist gesperrt. Das ist für Drehmaschinen. `G97` und `S` in U/min schreiben |
| M19 dreht die Spindel an eine feste Stelle | Der Start ist gesperrt. Dafür bräuchte sie einen Drehgeber. Die Zeile weglassen |
| Langsamer oder schneller als … läuft diese Spindel laut Profil nicht | LinuxCNC nimmt still die nächste erlaubte Drehzahl. Bestätigen nur, wenn sie zum Werkzeug passt |
| `S…` sind für LinuxCNC … U/min, nicht … | `S12.000` sind 12 U/min. Im Programm die Zahl ohne Punkt schreiben, neu laden |
| Welche Drehzahl hier gilt, rechnet erst LinuxCNC aus | Gleich danach war sie nicht mehr zu erkennen, meist weil `M72` oder `M73` die alte zurückholt. Das `S` in eine eigene Zeile davor schreiben, neu laden |
| Diese Spindel lässt sich nur ein- und ausschalten | Die verlangte Drehzahl an der Spindel selbst einstellen, dann bestätigen |
| Gewindebohren (G33.1) | Beim Umkehren läuft die Spindel nach, im Simulator 1,7 mm. Unter dem Gewinde Platz lassen |
| Gewindebohren mit G74 oder G84 | Spindel und Achse sind nicht gekoppelt, und der Regler für den Vorschub wirkt nicht. Nur mit einem Ausgleichsfutter bestätigen |
| Verfahrweg, Werkzeuge und Spindel sind nicht geprüft | Das Programm ist fehlerhaft, endlos oder sehr groß, oder der Rechner ist überlastet. Der Grund steht dahinter. Welche Nullpunkte es benutzt, weiß dann niemand. Deshalb fragt der Dialog bei jedem Start nach allen, die verstellt oder verschoben sind |
| „Sicher anfahren" oder ein Probelauf geht hier nicht: Das Programm zählt von dort aus, wo das Werkzeug beim Start steht | Meist beginnt es mit `G91`, `G92` oder `G10 L20`. Oder es merkt sich die Stelle mit `#5420` oder `G28.1` für später, oder es tastet zuerst genau dort. Von woanders fräste oder tastete es woanders, und im Probelauf läge sein Nullpunkt danach ganz oben. Das Werkzeug von Hand dorthin fahren, wo es beginnen soll, und normal starten |
| „Sicher anfahren" geht hier nicht: Das Programm schneidet nirgends, oder: Ohne Vorschau steht nicht fest, wo es zum ersten Mal schneidet | Von Hand hinfahren und normal starten |
| In der Spindel steckt T99, der Taster, und im Probelauf oder bei „Sicher anfahren" führe er über den Tisch | **Start gesperrt.** Ein anderes Werkzeug einsetzen und unter „Werkzeuge", „Was steckt?" nennen |
| In der Spindel steckt T…, und das steht nicht in der Werkzeugtabelle | Nach einem Probelauf könnte die Steuerung LinuxCNC nicht mehr sagen, was steckt. Das Werkzeug dort eintragen oder unter „Was steckt?" das richtige nennen |
| Hier, oder: auf dem Weg zum ersten Schnitt, fährt das Werkzeug ganz oben über eine Stelle, an der zuletzt … | Höher geht es nicht, und trotzdem reicht die Spitze tiefer, als dort Luft war. Steht das Teil noch da, fährt sie vielleicht hinein. Es wegnehmen, ein kürzeres Werkzeug einsetzen oder von Hand außen herumfahren. Steht es nicht mehr da, bestätigen |
| … fährt das Werkzeug ganz oben über das Teil, an dem dieses Programm fräst | Dasselbe mit dem eigenen Teil: Ein Werkzeug ist so lang, dass es nie ganz darüber hinauskommt, im Probelauf das, das gerade steckt. Ein kürzeres einsetzen oder das Teil tiefer spannen |
| Hier fährt die Achse im Takt der Spindel, und im Probelauf steht sie | `G33`, `G33.1`, `G76` und `G95` gehen im Probelauf nicht. Die Achse wartete ohne Ende |
| Ein Probelauf geht hier nicht: Das Programm tastet an | Z steht dabei oben, und der Taster berührt nichts. Alles, was das Programm daraus rechnet, wäre falsch, auch ein Nullpunkt |
| Seit der Startprüfung hat sich etwas geändert | Jemand hat bewegt, genullt oder geladen, vielleicht an einem zweiten Gerät. Neu prüfen |

**Die Prüfung sagt nichts über Spannmittel, Rohteil und Werkzeugdurchmesser.** Sie rechnet
mit den Zahlen aus Tabelle und Nullpunkt. Sind die falsch, ist es auch ihr Ergebnis.

**Meldet das laufende Programm „Achse … verlässt den geprüften Bereich",** fuhr LinuxCNC
etwas anderes als geprüft und wurde angehalten. Das darf nie vorkommen. Das Programm und das
Protokoll sichern und den Fehler melden.

**Ecken fährt die Maschine auf 0,05 mm genau** und bremst dafür. Wer mehr Tempo braucht, schreibt
`G64 P…` mit einer größeren Bahntoleranz ins Programm. `G64` ohne `P` rundet jede Ecke, so weit
LinuxCNC will, bei 3000 mm/min um 1,5 mm, und die Vorschau zeigt das nicht.

Fortschritt und Restzeit kommen aus der Vorschau. Im Simulator war die Zeit meist 5 bis 20 %
zu kurz, bei Gewinden mit `G33` viel zu lang. Werkzeugwechsel zählen nicht mit, und der Weg zum Anfang des
Programms bei Probelauf und „Sicher anfahren" auch nicht.
Ein endloses Programm hat keinen Fortschritt.

### Sicher anfahren

Die meisten Programme beginnen mit `G0 Z5` und kommen dort herunter, wo das Werkzeug gerade steht. Steht es noch über
dem vorigen Teil, und ist das höher, fährt es hinein. Mit „Sicher anfahren“ im Startdialog fährt die Steuerung vorher
selbst: Z ganz nach oben, dann X und Y über den ersten Schnitt. Erst dort beginnt das Programm
([ADR-0032](../adr/ADR-0032-probelauf-mit-z-sperre-sicher-anfahren.md)). Es ist dasselbe, was man von Hand täte.

- Die Prüfung rechnet dann von dort. Was sie danach noch fragt, liegt mitten im Programm. Eine Ausnahme: Ist das
  Werkzeug so lang, dass es selbst ganz oben noch in ein bekanntes Teil reicht, fragt sie auch nach dem Weg dorthin.
- „Pause" hält auch diesen Weg an, „Fortsetzen" führt ihn weiter.
- Wohin es fährt, steht im Dialog, in den Koordinaten des Programms.
- Nach oben muss das Werkzeug frei sein. Einen T-Nutenfräser erst von Hand aus seiner Nut fahren.

### Probelauf

„Probelauf“ fährt ein Programm ab, ohne zu fräsen: Z fährt ganz nach oben und bleibt dort gesperrt, X und Y fahren
wirklich, Spindel und Kühlmittel bleiben aus. Gesperrt ist Z im Echtzeitteil, nicht im Programm und nicht im Service.

| Was man sieht | Was es heißt |
|---|---|
| „Probelauf" neben dem Programm | Z ist gerade gesperrt. Steht es nicht da, fährt Z wirklich, auch auf dem Weg nach oben davor |
| „Probelauf" oben links | Ebenso. Nur in der Pause steht dort „Pause" und darunter „Z gesperrt" |
| „Z wird entsperrt" | Das Programm ist zu Ende, und es steht alles. LinuxCNC holt noch die Achse zurück, die es sich in der Tiefe vorstellt. Das dauert so lange, wie Z im Eilgang für diesen Weg braucht |
| „Z nur gerechnet", und darunter „gesperrt bei Maschine …" | Groß steht, was das Programm verlangt, klein, wo Z wirklich ist |
| „Programm: T7, Länge …" unter dem Werkzeug | So rechnet das Programm. Gewechselt wird nicht, darüber steht, was steckt |
| „Nur geprobt" | Der Probelauf ist zu Ende. Gefräst ist nichts |

- **Er zeigt nicht, wie tief das Programm geht.** Das zeigt nur die Bahnvorschau.
- **X und Y fahren wirklich.** Was bis zum Werkzeug in seiner höchsten Stellung hinaufreicht, wird getroffen. Ob ein
  längeres darüber hinwegkommt, zeigt er nur, wenn es in der Spindel steckt.
- Nach Werkzeuglängen, Drehzahlen und Höhe fragt sein Dialog nicht. Das kommt beim echten Start, auch wenn der Probelauf
  davor gut ging.
- Pause, Einzelsatz, Regler und „Stopp" wirken wie immer, „Pause" auch schon, während Z nach oben fährt.
- Setzt das Programm selbst einen Nullpunkt, gilt er danach, wie nach einem echten Lauf. Im
  [Verlauf](../wiki/nullpunkte-und-werkzeuge.md#verlauf-ansehen-und-zurücknehmen) lässt er sich zurücknehmen.

Danach sagen diese Meldungen, warum die Maschine aus ist:

| Meldung | Was zu tun ist |
|---|---|
| Die Z-Sperre des Probelaufs ist weg, oder: Z bewegt sich, obwohl der Probelauf es festhält | Etwas verdrahtet Z am Baustein vorbei, meist eigene HAL-Zeilen. Keinen Probelauf mehr starten, bis das gefunden ist |
| Die Z-Sperre hält nicht | Der Echtzeitteil hat nicht geantwortet. Steuerung neu starten, Protokoll sichern |
| Z ließ sich nach dem Probelauf nicht freigeben | Maschine einschalten und referenzieren. Lehnt sie das ab, weil Z noch gesperrt ist, die Steuerung neu starten |

## Werkzeug wechseln

Bei jedem `M6` schaltet LinuxCNC die Spindel aus, fährt Z auf Maschinennull, also ganz nach oben,
und wartet. X und Y bleiben stehen, Kühlmittel läuft weiter, bis das Programm es mit `M9`
ausschaltet. Der Dialog nennt das Werkzeug.

1. Warten, bis dort „Die Spindel steht" steht. LinuxCNC wartet nicht auf ihren Stillstand. Ohne
   Messwerte vom Umrichter weiß es der Dialog nicht, dann selbst nachsehen.
2. Werkzeug einsetzen. Nummer, Art und Durchmesser vergleichen.
3. Hände aus der Maschine nehmen und „T… ist eingesetzt" eine Sekunde halten, mit einem einzelnen
   Finger. Danach laufen Spindel und Achsen sofort an. Steht der Dialog noch, sagt er, warum die
   Bestätigung nicht galt.

| Lage | Was geschieht |
|---|---|
| Das Werkzeug steht noch im Werkstück | Z fährt senkrecht heraus, die Spindel läuft dabei aus. Aus einem Hinterschnitt muss das Programm vor `M6` selbst herausfahren |
| Vor `M6` steht nur `G40` ohne Weg | Z fährt um den Fräserradius schräg nach oben, auch mit einem `G0 Z…` dazwischen. Steht der Fräser noch am Teil, fährt er hinein. Die Startprüfung fragt danach. Liegt die Fahrt über allen Schnitten davor, kommt nur ein Hinweis. `G40` gehört in den Satz, der in X und Y vom Teil wegführt, oder hinter die Fahrt nach oben. Dieselbe Frage kommt nach `G10` mit Drehung (`R`) bei aktivem `G52` oder `G92`. Dort genügt ein Satz mit X und Y davor |
| Das verlangte Werkzeug steckt schon | Z fährt trotzdem nach oben, gefragt wird nicht |
| `T0 M6` | Die Spindel soll leer werden. Gefragt wird auch, wenn sie es schon ist |
| Nach dem Wechsel | Z bleibt oben, bis das Programm es bewegt. Dessen Länge gilt erst mit `G43` |
| „LinuxCNC wartet auf …, nicht auf …" | Die Bestätigung nannte ein anderes Werkzeug. Es bewegt sich nichts |
| Stopp, Not-Aus oder Ausschalten beim Warten | Der Wechsel ist abgebrochen, LinuxCNC rechnet weiter mit dem vorigen Werkzeug oder einer leeren Spindel. Steckt schon das neue, es unter „Werkzeuge“ mit „Was steckt?“ nennen. Sonst fragt die nächste Startprüfung danach |

SAFETY: In MDI ändert `M61` allein nur die Nummer. Die Längenkorrektur bleibt, wie sie war, nach einem Neustart also 0,
und der Fräser fährt um seine Länge zu tief. „Was steckt?“ (`tool.set_in_spindle`) nennt LinuxCNC immer beides.

Im Profil muss die Null der Z-Achse deshalb oben liegen (`travel_max_mm = 0`). Ein anderes Profil
lehnt der Service ab und nennt die richtigen Werte.

## Wenn die Steuerung nicht startet

Die Oberfläche nennt die Ursache und die letzten Zeilen von LinuxCNC. Häufige
Ursachen:

| Meldung | Ursache |
|---|---|
| LinuxCNC ist auf diesem Rechner nicht installiert | Paket `linuxcnc-uspace` fehlt |
| Das Python-Modul von LinuxCNC fehlt | `.venv` ohne `--system-site-packages` angelegt |
| Auf diesem Rechner läuft schon ein anderes LinuxCNC | Es läuft ohne XorianCNC. Der Service beendet es absichtlich nicht |
| Unter … antwortet keine Karte | Karte ohne Strom, Netzwerkkabel ab, falsche Adresse im Profil oder am Netzwerkanschluss dieses Rechners |
| Die Karte antwortet, ihre Klemmen aber nicht | An den Klemmen der 7i76E fehlen die 24 V. Sonst passt die Firmware nicht |
| Es antwortet eine …. Das Profil nennt eine andere Karte | `board` im Profil stimmt nicht |
| In einem Terminal dieses Rechners ist noch „halrun“ offen | Dort `exit` eingeben. Beide benutzen denselben Echtzeitteil und dieselbe Karte |
| Zeile … in /etc/xoriancnc/custom.hal stimmt nicht | Tippfehler in den [eigenen HAL-Zeilen](installation.md#eigene-hal-zeilen), oder ein Pin, den es an dieser Karte nicht gibt |
| … hat sich beim Start beendet (Exit-Code …) | ohne einen der Sätze davor meist ein Fehler in der erzeugten HAL-Datei. Datei und Zeile stehen in der Ausgabe |
| /etc/xoriancnc/custom.hal … | Die Datei ist nicht lesbar, oder andere als root können sie ändern. [So muss sie liegen](installation.md#eigene-hal-zeilen) |
| Die Freigabekette … | Der Selbsttest ist gescheitert. Eigene HAL-Zeilen verdrahten `motion.enable`, `motion.feed-inhibit`, `motion.feed-hold` oder `motion.jog-stop` anders |

Alles zu einem Start liegt in seinem Laufordner
`~/.xoriancnc/runtime/<Profil>/run/<Zeitpunkt in UTC>/`: INI, HAL,
Werkzeugtabelle und `linuxcnc.log`. Laufordner verschwinden nach 30 Tagen, die
letzten fünf bleiben immer.

**Was an der Maschine eingerichtet ist,** liegt nicht dort, sondern unter
`~/.xoriancnc/machines/<Maschine>/` (ADR-0030). Zwei Profile mit demselben Maschinennamen teilen es sich:

| Datei | Inhalt |
|---|---|
| `xoriancnc.var` | Nullpunkte, feste Stellen, Verschiebungen. LinuxCNC arbeitet mit einer Kopie im Speicher, die der Service laufend hierher sichert |
| `xoriancnc.known` | Wo der Bediener jeden Nullpunkt kennt. Danach entscheidet die Startprüfung, ob sie fragt |
| `xoriancnc.history` | Die letzten 50 Änderungen |
| `xoriancnc.notes` | Welches Werkzeug steckt, was auf dem Tisch steht, womit Z genullt ist, die Bezugshöhe, Abweichungen der Werkzeugmaße, das letzte Programm je Nullpunktsystem und für welche Achswerte das alles gilt |
| `xoriancnc.open` | Es gibt sie nur, solange die Steuerung läuft. Steht sie beim Start noch da, ist der Rechner ausgegangen, und jeder Nullpunkt wird einmal bestätigt |
| `xoriancnc.tools.json` | Werkzeugtabelle |

Geschrieben wird davon erst etwas, wenn die Steuerung bereit war. Scheitert ein Start, etwa mit einem neuen Profil,
bleibt alles, wie es war. Lässt sich etwas nicht auf die Platte bringen, steht das über dem Verlauf der Nullpunkte.

In einem Ordner einer Fassung von vor LP-10 (`runtime/<Profil>/`) steht `xoriancnc.taken-over.json`, sobald ihre Daten
übernommen sind. Ändert die alte Fassung danach noch etwas, übernimmt der nächste Start es wieder, und was die Maschine
bis dahin hatte, heißt dann `<Maschine>.before-1`. Das steht in den Meldungen, und jeder Nullpunkt wird einmal bestätigt.

## Meldungen

Die Liste nennt zu jeder Meldung Zeit und Herkunft, die neueste steht oben. Wer sich
verbindet, bekommt die letzten 50, auch die aus der Zeit, in der niemand verbunden war
([ADR-0034](../adr/ADR-0034-status-meldungen-und-alter-der-werte.md)). „Davor fehlen
Meldungen" heißt: Es waren mehr. Alle stehen im Protokoll. Nach einem Neustart des Service
beginnt die Liste neu.

Eine Meldung sagt, was war. Worauf die Maschine wartet, etwa auf ein Werkzeug, steht im
Status. Der Dialog bleibt deshalb stehen, bis jemand den Wechsel bestätigt oder das Programm
stoppt, wie viele Meldungen auch kommen.

„Der Umrichter meldet für … einen unmöglichen Wert": Dieser Wert bleibt leer, die anderen
gelten. Meist stimmen Registeradresse, Datentyp, Skalierung oder Bytefolge im Profil nicht.

## Protokoll

Der Service zeichnet Kommandos mit Absender, Ergebnis und Dauer auf, dazu
Zustandswechsel, Meldungen, Störungen und Anmeldungen. Gescheiterte Anmeldungen
nennt er höchstens alle zehn Sekunden, sonst füllte jemand, der rät, das ganze Protokoll:

- in der Oberfläche unter „Diagnose", auch zum Speichern,
- als Datei je Monat unter `~/.xoriancnc/log/`, eine JSON-Zeile je Eintrag. Beim
  installierten Dienst liegt `~/.xoriancnc` unter `/var/lib/xoriancnc/.xoriancnc`,
- im Systemjournal, dort auch jede Zeile von LinuxCNC:
  `journalctl -u xoriand.service -p warning` zeigt nur Warnungen und Fehler.

## Für Entwickler

| Datei in `service/src/core/machine/` | Aufgabe |
|---|---|
| `release_chain.py`, `release_proof.py` | Freigabekette als HAL-Baustein, und der Beweis, dass sie abschaltet |
| `process.py`, `__main__.py` | Takt, Lebenszeichen und Einstieg des Maschinenprozesses |
| `operations.py` | Kommandos prüfen, ausführen, verfolgen, Stopp-Leiter, Programmende |
| `jogs.py`, `tool_change.py` | gehaltene Jogs mit Totmann, Werkzeugbestätigung |
| `setup_mode.py` | Einrichtbetrieb: wer ihn eingeschaltet hat, wie weit jede Achse darin gefahren ist, wann er endet |
| `z_lock.py`, `dry_run.py` | Z-Sperre als HAL-Baustein, und der Probelauf, der sie verlangt, beobachtet und wieder löst |
| `activity.py`, `readings.py` | Zustandsmodell und Übersetzung der Statuswerte von LinuxCNC |
| `offsets.py` | Abgleich zwischen Status und Interpreter nach jedem Lauf |
| `note_limit.py` | begrenzt die Hinweise eines Programms |
| `driver.py` | der einzige Ort, der LinuxCNC Kommandos gibt |
| `pins.py`, `supervision.py` | HAL-Anschlüsse und Aufsicht über die LinuxCNC-Prozesse |
| `channel.py` | Socket zwischen beiden Seiten |
| `starter.py`, `order.py`, `run_directory.py` | Starter: startet LinuxCNC unter dessen Konto und räumt auf, der Auftrag dazu, Laufordner |
| `control.py` | Beobachtung und Ende im Service |

Die Regeln, was wann erlaubt ist, stehen in `service/src/core/state_machine.py` und gelten
für Service und Maschinenprozess.

| Datei in `service/src/core/` | Aufgabe |
|---|---|
| `program_runner.py` | Laden, prüfen, starten und verfolgen, führt die folgenden zusammen |
| `run_copy.py`, `unsafe_code.py` | Laufkopie, gesperrter G-Code |
| `configuration.py`, `mesa_hal.py`, `mesa_cards.py` | macht aus dem Profil INI und HAL, die HAL für eine Mesa-Karte, wie der Treiber ihre Klemmen nennt |
| `card_detection.py` | fragt eine Karte nach ihrem Namen |
| `backup.py`, `sticks.py` | Sicherung und Zurückspielen, USB-Sticks am Rechner der Maschine |
| `setup_commands.py` | Einschalten, Einrichtbetrieb, Parken und Probelauf der Spindel, und was davon ohne Nachweis nicht geht |
| `commissioning/items.py`, `commissioning/watches.py` | was an dieser Maschine nachzuweisen ist, und worauf der Service dabei achtet |
| `commissioning/record.py`, `commissioning/proof.py` | was nachgewiesen ist, für welche Werte, und was davon abhängt |
| `custom_hal.py` | eigene HAL-Zeilen, nur wenn root allein sie ändern kann |
| `program_check.py`, `route.py` | Befunde der Startprüfung, Ort und Restzeit im Lauf |
| `run_beginning.py` | Wo ein Programm je Laufart beginnt, und ob es von dort dasselbe fräst |
| `zero_points.py`, `zero_questions.py` | Welche Nullpunkte der Bediener kennt, was davon jetzt anders ist, und wie der Startdialog danach fragt |
| `typed_line.py` | Was eine MDI-Zeile an Nullpunkten setzt, und warum es sie hier vielleicht nicht gibt |
| `preview/service.py`, `preview/worker.py` | Auftrag, Grenzen und Zwischenspeicher, der Vorschauprozess selbst |
| `preview/interpreter.py`, `preview/recorder.py`, `preview/timing.py` | Aufruf des Interpreters von LinuxCNC, Bahn, Ausdehnung und Dauer |
| `preview/program_text.py` | Abschrift mit Marken: was der Interpreter nicht verrät und nur im Text steht |
| `preview/comparison.py` | Führt das Programm die Achsen von dem Stand aus, den der Bediener kennt, denselben Weg? |
| `preview/zero_height.py` | Woher die Null in Z kommt: von der Stelle beim Start oder von jemandem davor |

Was ein Profil enthalten darf, steht in `service/src/config/`: `cards.py` (Klemmen je Karte),
`profile.py` (laden und umsetzen), `profile_check.py` (Fehler und Warnungen), `inputs.py` (was an welchem
Eingang hängt), `profile_text.py` (einzelne Werte im Text ändern, Kommentare bleiben stehen).

| Datei in `service/src/api/` | Aufgabe |
|---|---|
| `status_reader.py` | Status einmal je Takt für alle, jedes Feld für sich gelesen und geprüft |
| `outbox.py` | Warteschlange einer Verbindung: Nachrichten der Reihe nach, vom Status nur der neueste |
| `message_store.py` | Meldungen mit Nummer, die letzten 50 zum Nachliefern |
| `status_stream.py` | Verbindungen und ihre Grenzen, Kommandos, Alter der Anzeige |
| `storage_http.py` | HTTP-Wege für Sicherung und USB-Sticks |
| `access.py` | wer hineinkommt und als was: Namen, Herkunft, Rolle, Ausweise |
| `access_key.py`, `network_access.py` | der Zugang am Rechner mit Schlüssel und Startseite, der im Netz mit Kennwort und Sperre |

Wer am Takt arbeitet, muss diese Eigenheiten von LinuxCNC 2.9.4 kennen:

- **Der Echtzeitteil tastet jede Millisekunde ab.** Wechselt ein Signal schneller
  hin und zurück, ist es für ihn nie geschehen. Ein verspäteter Takt wird deshalb
  nicht sofort nachgeholt.
- **Der HAL-Baustein `watchdog` überwacht nichts, solange `enable-in` aus ist, und
  behält dabei seinen Ausgang.** Das Handbuch sagt etwas anderes. Deshalb gibt die
  Kette nur frei, wenn sie zugleich scharf ist, und nur eine ausgelöste Kette wird
  neu geschärft.
- **Ein Kommando an ein totes `milltask` blockiert 5 s** und meldet keinen Fehler.
  Der Maschinenprozess verliert dadurch sein Lebenszeichen, die Kette schaltet ab.
- **Jedes Kommando dauert 20 bis 50 ms**, ein Zustandswechsel bis zu 180 ms. In einem
  Vorgang folgt deshalb auf jedes ein Takt, und Kommandos des Service warten, sobald ein
  Takt 40 ms gedauert hat.
- **Beim Joggen meldet LinuxCNC die ganze Zeit „fertig, in Position".** Nur die
  Geschwindigkeit der Gelenke belegt die Bewegung.
- **Die Richtung eines Schritts steckt allein im Vorzeichen der Geschwindigkeit.** Ein
  negativer Weg dazu dreht sie wieder um (B-66).
- **Im Gelenkbetrieb fährt ein Gelenk auch ohne Referenz,** genau so weit und so schnell wie verlangt. Kein Regler bremst
  es. Ist es referenziert, lässt LinuxCNC einen Schritt über die Verfahrgrenze hinaus ganz weg und sagt nichts. Der
  Service prüft ihn deshalb vorher (ADR-0041).
- **`VOLATILE_HOME` wirkt nur, wenn LinuxCNC selbst ausschaltet.** Schaltet der
  Echtzeitteil ab, bleibt die Referenz stehen. Vor dem Einschalten wird sie deshalb
  ausdrücklich verworfen.
- **Von einem schon ausgelösten Referenzschalter fährt eine Achse zuerst weg**, bis zum doppelten
  Verfahrweg. Anhalten kann sie nur ein Endschalter (B-107), und auch der nur mit `HOME_IGNORE_LIMITS = NO`. In welchem Abschnitt der Referenzfahrt sie ist, sagt
  `joint.N.home-state`. Jeder beginnt mit 0,1 s Wartezeit: 6 (sucht gleich, auch wenn der Schalter schon
  ausgelöst ist), 7 (sucht), 4 (fährt gleich weg), 5 (fährt weg), dann 8 bis 12 (misst ihn langsam nach).
  Bei 8 springt die Koordinate.
- **`override_limits` gilt für alle Endschalter, die gerade ausgelöst sind,** und endet erst mit dem nächsten
  Jog. Beginnt der nie, bleibt es dabei, auch über das Ausschalten hinweg. Noch einmal gesendet, während keiner
  ausgelöst ist, hebt es sich auf.
- **LinuxCNC nimmt `override_limits` nur im Handbetrieb an** und verwirft es sonst, ohne etwas zu sagen. Und nur ein Jog
  im Gelenkbetrieb beendet es. Nach einem Ausschalten mitten in Jog, MDI oder Programm ist LinuxCNC noch in der alten
  Betriebsart. Vorher also `MODE_MANUAL` senden und den Gelenkbetrieb abwarten (B-190).
- **Nach einem Abbruch der Referenzfahrt beginnt LinuxCNC die nächste Nummer in `HOME_SEQUENCE`.** Achsen, die einen
  Schalter suchen, bricht derselbe Abbruch gleich mit ab. Eine ohne Suche ist da schon referenziert. Sie hat deshalb gar
  keine Nummer, und der Maschinenprozess setzt sie selbst (B-191).
- **Zwei Gelenke gleichzeitig einzeln referenzieren geht nicht.** Das zweite Kommando nimmt dem ersten die Aufsicht, und
  es fährt an seinem Schalter vorbei. Zusammen fahren sie nur über `HOME_SEQUENCE`.
- **`motion.feed-inhibit` und `motion.jog-stop` wirken nur, solange der Regler für die Drehzahl eingeschaltet ist.**
  LinuxCNC verknüpft sie bitweise mit dem Schalter von `M51` (`motion/control.c`), wohl ein Versehen. Nach `M49` oder
  `M51 P0` bremst also keiner von beiden. `motion.feed-hold` hängt dagegen an `M53` (B-198).
- **Nach einer neuen Drehzahl fragt LinuxCNC `spindle.0.at-speed` nur, bis es einmal wahr ist,** und zwar vor dem nächsten
  Weg mit Vorschub. Was der Umrichter vorher oder mitten im Schnitt meldet, zählt nicht (B-200). Es fragt auch nach einem
  `S` bei ausgeschalteter Spindel. Dann meldet der Echtzeitteil sofort „erreicht“, auch im Simulator, sonst führe die
  nächste getippte Zeile um den ganzen Hochlauf verspätet (B-240).
- **Mit `G41` und `G42` hält LinuxCNC Fahrten zurück und gibt immer alle auf einmal frei,** auch über ein `M5` hinweg. Das
  Vorschaumodul nennt zu jeder nur die Nummer ihrer Zeile und den Stand von jetzt. In einer Schleife kommt dieselbe
  Nummer mehrmals, und besteht sie aus einem einzigen Satz, ist auch der Stand noch der von davor (B-241).
- **`M72` und `M73` holen auch Spindel, Drehzahl und Drehrichtung zurück,** ohne dass irgendwo ein `S`, `M3` oder `M4`
  steht, und schalten die Spindel ebenso wieder aus (B-242, B-269). Welche Bewegungen
  wirklich in welcher Reihenfolge kommen, zeigt `rs274 -g -t WERKZEUGTABELLE PROGRAMM`.
- **Eine Funktion darf gleich hinter dem Buchstaben stehen:** `S FIX[…]` oder `Z-ABS[…]`. Auch das ist ein berechneter
  Wert (B-249).
- **`M6` schaltet die Spindel immer aus,** auch wenn das Werkzeug schon steckt. In einer getippten Zeile wie `T2 M6 M3`
  läuft sie danach wieder an, mit der Drehzahl des vorigen, wenn dort kein `S` steht (B-250).
- **`M72` schaltet eine gemerkte Spindel sofort wieder ein,** auch wenn seit `M70` ein anderes Werkzeug hineinkam (B-261).
  In MDI lehnt der Service `M70`, `M72` und `M73` deshalb ab, ebenso den Aufruf eines Unterprogramms, solange im
  geladenen Programm ein `M6` oder `M61` steht (B-268, B-289) oder eine Drehzahl, die das Profil nicht hat oder die erst LinuxCNC ausrechnet
  (B-282). Nur hinter einem Relais ohne Drehrichtung geht er immer. In Programmen verfolgt die Startprüfung das alles.
- **Nach einer falschen Zeile hält LinuxCNC alles an,** auch eine von Hand eingeschaltete Spindel. Die Antwort sagt das
  zuerst (B-270).
- **`M66` wartet vor allem anderen in seinem Satz,** nur das `S` gilt schon. In `M66 M5` und `M66 T2 M6` dreht das alte
  Werkzeug dabei noch (B-271).
- **`spindle.0.on` ist auch bei `S0` wahr.** Ob sich die Spindel drehen soll, sagen `forward` und `reverse`. Eine Drehzahl
  außerhalb der Grenzen ersetzt LinuxCNC durch die nächste erlaubte, ohne etwas zu sagen (B-197).
- **Nach einem Fehler spricht der Treiber `hm2_eth` nie wieder mit der Karte**, bis LinuxCNC neu startet. Seine Pins
  bleiben stehen, wie sie waren, ein ausgelöster Schalter sieht dann vielleicht frei aus.
- **An der 7i76E können allein die Eingänge stehen bleiben**, wenn an ihren Klemmen die 24 V fehlen. Der Treiber meldet
  das nur in `sserial.port-0.port_state`: 3 heißt „läuft“, 10 „aufgegeben“. Fehlen sie schon beim Start, legt er die Pins
  der Klemmen gar nicht erst an, und die HAL-Datei lässt sich nicht laden.
- **LinuxCNC öffnet den TCP-Port 5005 auf allen Netzwerkkarten** und nimmt dort Kommandos an, ohne
  Anmeldung (B-111). Geöffnet wird er durch `TCP=5005` in der Datei für die Verbindungen. In der
  erzeugten fehlt das.
- **Eine Lücke in `HOME_SEQUENCE` lässt die Achsen dahinter stehen**, ohne eine Meldung (B-108).
- **Auf einem deutschen Rechner übersetzt LinuxCNC seine Meldungen selbst**, zum Teil falsch. Es
  startet deshalb mit `LC_ALL=C.UTF-8` und ohne `LANGUAGE`, sonst erkennt `linuxcnc_messages.py`
  keine mehr.
- **Eine Fahrt über eine Grenze meldet LinuxCNC dreimal:** für die Achse, für ihr Gelenk und zuletzt
  ohne Grund („invalid params in linear command"). Auf einem langsamen Rechner kommt das Ende einen Takt
  später. Der Bediener bekommt nur, was er seit seinem letzten Kommando noch nicht gelesen hat.
- **Alle Prozesse teilen sich die Werkzeugdaten in `~/.tool.mmap` samt einer Sperre.** Endet
  einer, der sie gerade hält, steht `milltask`, und die Freigabekette schaltet ab. Der
  Vorschauprozess bekommt deshalb einen eigenen Heimatordner.
- **Den Ort dieser Datei merkt sich LinuxCNC beim ersten Zugriff, bis der Prozess endet.** Danach hilft auch ein anderes
  `HOME` nichts mehr, und ein abgespaltener Prozess (`fork`) erbt den alten Ort. Legt er seine Werkzeugdaten an, leert er
  die Datei, und wer sie gerade liest, stürzt mit „Bus error“ ab. Die Vorschau startet deshalb immer als neues Programm
  (B-255).
- **Werkzeuge zählt LinuxCNC nach ihrer Zeile in der Tabelle**, nicht nach der Tasche (B-72).
- **Der Interpreter schreibt die Parameterdatei schon beim Einlesen** und führt Namen von
  Unterprogrammen durch eine Shell (B-71, B-73). Er bekommt nur Kopien, und solche Namen
  sind gesperrt.
- **Nach einem Werkzeugwechsel gilt die Länge des vorigen Werkzeugs weiter**, bis das
  nächste `G43` kommt. Nach `M61` ebenso.
- **Ausgeschaltet übernimmt LinuxCNC im nächsten Takt als Sollwert, was der Antrieb meldet.** Davon lebt das Ende der
  Z-Sperre nach einem Not-Aus: Dann meldet der Baustein wieder die wirkliche Lage, und nach höchstens 2 ms stimmen beide
  überein.
- **Gibt man LinuxCNC seinen eigenen Sollwert als Istwert zurück, merkt es nichts.** Bahn, Dauer und Schleppfehler sind
  dieselben wie im echten Lauf. So steht Z im Probelauf, während das Programm es auf volle Tiefe schickt.
- **`TOOL_CHANGE_QUILL_UP` fährt Z auf Maschinennull**, nicht an die obere Grenze. Für diese Fahrt
  nennt der Status `current_line = -1`, und die Vorschau bekommt die Zeile -1.
- **Ein Werkzeug, das LinuxCNC schon in der Spindel glaubt, verlangt es nie**, eine leere Spindel
  dagegen jedes Mal.
- **Ein Programm, dessen erste Zeile länger als 252 Zeichen ist, öffnet LinuxCNC nicht.** Es
  behält dann das vorige.
- **`G43` mit einem Werkzeug der Länge 0 meldet LinuxCNC als `G49`.**
- **Status und Interpreter sind zweierlei.** `g5x_index` und `tool_offset` nennen, was
  ausgeführt ist, `gcodes` nennt im Stillstand den Stand des Interpreters. Ein Nullpunktsystem,
  mit dem er selbst schon rechnet, übergeht er. `G10 L2 Pn` setzt es trotzdem neu (B-81).
- **`gcodes[0]` ist die Zeilennummer, kein G-Code.** Wer die ganze Liste nach 200 durchsucht,
  hält Zeile 200 für `G20`.
- **Ein Abbruch stellt den Interpreter auf die letzte Bewegung zurück**, auch auf eine aus dem
  vorigen Programm. Endete das mit `G91 G28 Z0`, gilt danach `G91`.
- **Nach `M6`, `M61`, `M66`, `G38` und `G10 L0` vergisst LinuxCNC Wege im Vorschub**, die noch
  auf den nächsten warten (B-86).
- **Mit einer Leerzeile vor dem ersten `%` zählt LinuxCNC die Zeilen erst ab dort.** Die
  Laufkopie rückt es deshalb in Zeile 1.
- **Nach einem Abbruch steht in der Parameterdatei, was LinuxCNC vorausgelesen hatte** (B-90).
  Welche Versätze gelten, sagt der Maschinenprozess mit `machine.offsets`.
- **Beim Beenden schreibt LinuxCNC die Parameterdatei noch einmal**, auch wenn der Service längst
  tot ist und ein neuer schon läuft. Jeder Lauf hat deshalb seinen eigenen Ordner.
- **Stirbt `milltask`, während es den Status schreibt, bleibt dessen Sperre gesetzt.** Wer ihn
  danach liest, wartet. So hing der Maschinenprozess in 6 von 68 Versuchen. Der Service meldet dann
  0,2 s nach dem Abschalten der Kette „Die Steuerung antwortet nicht".
- **Nach „Aus" fällt der Status auf einen früheren Nullpunkt zurück**, manchmal auf den des
  vorigen Programms. Anzeigen und sichern darf man nur `machine.offsets`.
- **Diese Werte überleben auch das Programmende:** der Zähler von `M98 … L` (B-87), Punkte eines
  `G5.2` ohne `G5.3` (B-89), `#<_value>`, `#<_rpm>` und jeder Parameter. Auch der Stand von `M70`: `M72` schaltete danach
  die Spindel ein. Deshalb endet jeder Lauf mit `M71` (B-236). `F` dagegen gilt im nächsten Programm nicht mehr.
- **`G64 P` ersetzt Bögen durch Geraden**, wenn die letzte Umdrehung kurz ist (B-88). `Q0`
  schaltet das ab. `M72` und das Ende eines Unterprogramms mit `M73` holen ein früheres `G64 P`
  zurück, und das Vorschaumodul meldet das nicht.
- **Mit `G41` und `G42` beginnt ein Bogen, wo der Weg davor endet, und endet, wo er selbst
  rechnet.** Ein voller Kreis kann dabei verschwinden (B-93). `interpreter.this` nennt mit
  `program_x` den Punkt, den das Programm meint.
- **Wege für die Radiuskorrektur hält LinuxCNC zurück**, bis der nächste kommt. `G40` und `M2`
  geben sie frei, ein `%` nicht.
- **Der Bahnplaner trifft das Ende eines Halbkreises nicht genau** (B-92). Er bestimmt den Winkel
  mit `acos`, und der ist nahe 180° nur auf 4e-8 rad genau. Nach einer Geraden stimmt die Lage
  wieder. `tests/planner_double.py` rechnet es auf jede Stelle genauso.
- **`stat.tool_table` ist die Tabelle, mit der LinuxCNC rechnet.** In der Datei rundet es auf
  sechs Stellen. Beim Laden steht dort für Augenblicke überall 0. Gelesen wird sie deshalb nur
  in Ruhe.
- **Meldungen schneidet LinuxCNC nach 254 Byte ab, auch mitten im Umlaut.** Das Python-Modul
  liefert dann ein kaputtes Tupel, und der Zugriff darauf beendet den Prozess (B-84). Abgeholt
  werden sie deshalb über `iter()`, dann prüft Python das Ergebnis vorher. Ob es ein Hinweis
  oder ein Fehler war, ist dann verloren, und der Lauf gilt als gescheitert.
- **Passt die Parameterdatei nicht mehr in den Speicher, legt LinuxCNC eine leere an** und
  meldet nichts.
- **Beim Laden der Werkzeugtabelle liest es Zeilen über 255 Byte als zwei.** Kommentare stehen
  deshalb nur in der Tabelle des Service.
- **Bögen prüft LinuxCNC nur an ihrem Ende.** Ragt einer über die Grenze, fährt es los und
  bricht dahinter ab (B-74).
- **An der Verfahrgrenze entscheidet die 15. Stelle.** Die Grenzen in der INI haben deshalb
  0,0001 mm Luft (B-76).
- **`AUTO_RESUME` setzt den Lesezustand der letzten Pause wieder ein.** Nach Einzelschritten
  ist der veraltet, und LinuxCNC liest hinter `M2` weiter. Vor jedem Fortsetzen kommt
  deshalb eine Pause (B-69).
- **Im Einzelsatz sieht eine Verweilzeit aus wie eine Pause.** Zu Ende ist ein Schritt erst,
  wenn `current_line` eine andere Zeile nennt. So entscheidet auch LinuxCNC.
- **Eine stehende Werkzeugbestätigung gilt auch für den nächsten Wechsel.** Dazwischen zieht
  LinuxCNC die Anforderung nur 50 ms lang zurück. Ein Flipflop im Echtzeitteil vergisst die
  Bestätigung deshalb, sobald LinuxCNC sie genommen hat.
- **Eine Fahrt bricht LinuxCNC nur ab, wo eine Berührung beginnt.** Drückt der Taster schon,
  hält ihn nichts mehr an, auch keine Referenzfahrt. Taster und Messtaster führen zu demselben
  Pin, deshalb hat jeder seine eigene Flanke (`core/machine/probe_signal.py`), und solange einer
  ausgelöst ist, fährt nichts Getipptes (B-371, B-376, B-378).
- **Ist der Puffer für Meldungen voll, wartet `milltask` auf den Leser.** Ein Kommando in
  dem Augenblick bleibt hängen, denn auch der Leser wartet dann. Üblich sind 25 Meldungen.
  Die eigene `xoriancnc.nml` im Laufordner hat Platz für Tausende, und jeder Takt holt
  zuerst alle ab.
- **`milltask` wartet bei jedem Schreiben der Parameterdatei auf die Platte.** Sie liegt
  deshalb im Speicher, siehe `core/parameter_file.py`. Steht im Protokoll „Lebenszeichen …
  ausgeblieben, davon … in LinuxCNC", hat etwas anderes es aufgehalten.
- **Ein Fehler im Programm schaltet die Spindel nicht aus**, ein Ende nur mit `%` auch
  nicht (B-70).

| Tests in `service/tests/` | Prüfen |
|---|---|
| `test_status_truth.py` | Status gegen die wirkliche Achslage in 19 Lagen, Referenz nach dem Ausschalten |
| `test_program_run.py` | Startprüfung gegen die gefahrene Bahn, Programmende, Einzelsatz |
| `test_tool_change.py` | Z oben vor jeder Aufforderung, Stillstand bis zur richtigen Bestätigung, jeder Abbruch, Spindel, Zeile und Fortschritt |
| `test_program_start.py` | was die Startprüfung finden muss, veraltete Prüfungen, Laufkopie, gesperrter Code |
| `test_dry_run_live.py` | P08: Z steht im Probelauf, was auch immer im Programm steht, auch nach „Stopp", Not-Aus und Ausfall. Und „Sicher anfahren“ |
| `test_z_lock.py`, `test_dry_run.py`, `test_run_mode.py`, `test_first_cut.py` | ohne LinuxCNC: der HAL-Baustein Takt für Takt, der Ablauf im Maschinenprozess, was der Dialog fragt, und wo ein Programm zum ersten Mal schneidet |
| `test_checked_path.py` | gefahren gegen geprüft, Satz für Satz, auch mit Zufallsprogrammen, dazu das Netz im Lauf |
| `test_after_an_abort.py` | nach Stopp, Not-Aus und Abschalten fährt die nächste Zeile dahin, wo die Anzeige es sagt |
| `test_known_zero_points.py` | ob der Dialog fragt, wenn ein Programm oder eine MDI-Zeile Nullpunkte verstellt hat, und sonst nicht |
| `test_operator_model.py` | dasselbe ohne LinuxCNC mit gewürfelten Abläufen, gegen ein Modell dessen, was der Bediener meint |
| `test_probing_live.py` | jeder Antastablauf gegen ein Teil, dessen Lage feststeht, Joggen und Referenzfahrt am Teil, gerissene Kabel, neue Werkzeuglängen |
| `test_typed_line_truth.py` | welche getippten Zeilen eine Achse bewegen, verglichen mit LinuxCNCs eigenem Interpreter |
| `test_contact_model.py` | ohne LinuxCNC: eine Hand, die am Teil drückt, ohne nachzudenken, und wie weit der Taster dabei hineinkommt |
| `test_preview_process.py`, `test_progress.py` | endlose und abgeschossene Vorschauen im Lauf, Fortschritt und Restzeit |
| `test_stop_ladder.py` | Totmann und Stopp-Leiter, auch wenn LinuxCNC Kommandos überhört |
| `test_heavy_machine.py` | dasselbe an einer Maschine, die Sekunden zum Bremsen braucht |
| `test_release_chain.py`, `test_control_start.py` | Ausfälle, Freigabekette, Starts |
| `test_mesa_machine.py` | eine Fräse mit Mesa-Karte: Störungen, Referenzfahrt, Wegfahren vom Endschalter, Spindel. Statt des Kartentreibers rechnet ein Modell in Python |
| `test_mesa_driver.py` | dieselbe Verdrahtung am unveränderten Kartentreiber. Nachgebildet ist nur die Karte am anderen Ende des Netzwerkkabels, gestartet mit `tests/hal/run_with_card.sh` als root |
| `test_mesa_hal.py`, `test_mesa_logic.py` | ohne LinuxCNC: was in der Verdrahtung steht und was sie tut, Takt für Takt gerechnet |
| `test_operations.py`, `test_machine_process.py`, `test_activity.py`, `test_program_runner.py` | dasselbe ohne LinuxCNC. Die Nachbildung verhält sich wie an 2.9.4 gemessen, die Statusfolgen sind dort aufgezeichnet |

Nach einem Wechsel der LinuxCNC-Version die Statusfolgen mit
`service/tests/hal/record_status.py` neu aufzeichnen.
