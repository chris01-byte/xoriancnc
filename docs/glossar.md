# Glossar XorianCNC

Verbindliche Begriffe für Code, API und UI-Texte (AGENTS.md §3).
Spalte „API/Code" = englischer Bezeichner, Spalte „UI" = deutscher Anzeigetext.

| Begriff (UI)             | API/Code            | Bedeutung |
|--------------------------|---------------------|-----------|
| Achse                    | `axis`              | Physische Bewegungsachse (X, Y, Z). |
| Achsen im Profil         | `axes`              | Statusfeld: Verfahrweg, Höchstgeschwindigkeit und Referenzfahrt jeder Achse, so wie das aktive Profil sie festlegt. |
| Antasten                 | `probing`           | Mit dem Taster eine Kante, eine Oberfläche, eine Ecke oder die Mitte einer Bohrung finden (ADR-0031). |
| Bedienen                 | `operator`          | Rolle am Bildschirm der Maschine. Sie darf alles, was der Service gerade zulässt (ADR-0028). |
| Abgebrochener Lauf       | `run_interrupted`   | Er endete, bevor sein Programm zu Ende war, etwa durch „Stopp“. Die Startprüfung fragt danach strenger (ADR-0026). |
| Abheben                  | `retract`           | Kurze Fahrt weg vom Teil nach jeder Berührung. |
| Abgleich                 | `align`             | Nach jedem Lauf rechnet der Interpreter von LinuxCNC wieder mit dem, was der Status nennt (ADR-0025). |
| Alter der Werte          | `sent_at`, `seen_at` | Zeit seit der Messung, nicht seit der Ankunft. Ab 0,5 s sind Werte grau, ab 2 s wird nur noch angehalten (ADR-0034). |
| Aktivierung              | `activate`          | Kontrolliertes Übernehmen eines vollständig validierten Maschinenprofils. |
| Assistent                | `wizard`            | Füllt ein Profil Seite für Seite aus. Danach folgt die Inbetriebnahme (ADR-0042). |
| Angaben                  | `values`            | Was in einem Profil steht, Feld für Feld (ADR-0042). |
| Auto-Modus               | `mode: auto`        | Programmausführung. |
| Bahnplaner               | `planner`           | Teil von LinuxCNC, der aus den Bewegungen eines Programms den Weg der Achsen rechnet (ADR-0026). |
| Bahntoleranz             | `G64 P`             | So weit darf die Maschine an einer Ecke neben der programmierten Bahn fahren. Ohne Angabe 0,05 mm (ADR-0025). |
| Bereitschaft              | `health`            | HTTP-Schnappschuss, ob Service und LinuxCNC bereit sind. |
| Befund                   | `finding`           | Einzelnes Ergebnis der Startprüfung. Es sperrt den Start oder verlangt eine Bestätigung (ADR-0026). |
| Bildschirm der Maschine  | `screen`            | Das Fenster am Rechner der Maschine: ein eigenes Programm, das nur die Oberfläche zeigt (ADR-0033). |
| Dauernd                  | `continuous`        | Joggen, solange jemand die Taste hält. Gegenstück: ein Schritt je Druck. |
| Beschäftigt              | `busy`              | Ablehnungsgrund: Die Maschine ist nicht bereit, sie tut gerade etwas anderes. |
| Bekannter Nullpunkt      | `known`             | Dorthin hat der Bediener die Null selbst gelegt, oder er hat sie im Startdialog bestätigt. Führt ein anderer Stand das Programm woandershin, fragt die Startprüfung (ADR-0026). |
| Berichtigung             | `correction`        | Was im Profil anders heißen muss, weil sich an der Maschine etwas anderes gezeigt hat (ADR-0042). |
| Bereit                   | `activity: idle`    | Nichts bewegt sich, nichts steht aus, Betriebsart Manuell. Nur dann nimmt die Maschine neue Aufgaben an. |
| Bezugshöhe               | `length_reference`  | Die gemerkte Höhe, in der die leere Spindel oder ein Werkzeug bekannter Länge einen festen Punkt berührt. Dagegen rechnet der Service jede andere Werkzeuglänge, solange sie stimmt (ADR-0030). |
| Arbeitsplatz             | `work_place`        | Eine Stelle auf dem Tisch, an der ein Programm gefräst oder jemand genullt hat: wo sie liegt, an welchem Nullpunkt und ab welcher Höhe dort Luft war. Führt ein Programm tiefer daran vorbei, fragt die Startprüfung (ADR-0030). |
| Daten der Maschine       | `machine_data`      | Nullpunkte, ihr Verlauf, Werkzeuge, Bezugshöhe und welches Werkzeug steckt. Sie gehören zum Namen der Maschine, nicht zum Profil (ADR-0030). |
| Diagnose                 | `diagnostics`       | Reine Anzeige kuratierter I/O-, Link- und Ereignisinformationen. |
| Entwurf                  | `draft`             | Noch nicht übernommener Stand: ein gespeichertes, nicht aktiviertes Profil oder ein geändertes, noch nicht gespeichertes Programm. |
| Eigene HAL-Zeilen        | `custom_hal`        | Zusätzliche Verdrahtung aus `/etc/xoriancnc/custom.hal`. Nur root kann sie ändern (ADR-0028). |
| Erster Schnitt           | `first_cut`         | Die Stelle, an der ein Programm zum ersten Mal schneidet, soweit man es seiner Bahn ansieht (ADR-0032). |
| Fassung                  | `version`           | Was einen gespeicherten Text ausmacht, als Prüfsumme. Wer ihn ersetzt, nennt die Fassung, die er gesehen hat (ADR-0044). |
| Eilgang                  | `rapid`             | Positionierbewegung ohne Zerspanung (G0). |
| Fahrbereich              | `axis_range`        | Wie weit ein Programm jede Achse bewegt, in Maschinenkoordinaten. Er muss im Verfahrweg liegen. |
| Einzelsatz               | `single_block`      | Programm satzweise abarbeiten. |
| Einrichtbetrieb          | `setup`             | Einzelne Achsen in Schritten bis 1 mm fahren, auch ohne Referenz, mit 2 mm/s. Sonst geht darin nichts (ADR-0041). |
| Endschalter              | `limit_switch`      | Hardware-Schalter am Achsende. |
| Inbetriebnahme           | `commissioning`     | Seite für Seite an der Maschine nachweisen, dass ihr Profil stimmt (ADR-0042). |
| Ereignis                 | `event`             | Nachricht des Service, dass etwas geschehen ist. Was gerade gilt, steht nur im Status. |
| Erkennung                | `detect`            | Lesende Bestimmung von Steuerungstyp, Erreichbarkeit und Firmware. |
| Fehler                   | `error`             | Zustand/Meldung, die den Betrieb stoppt oder verhindert. |
| Klemme                   | `terminal`          | Anschluss an der Mesa-Karte, mit der Nummer, die dort im Handbuch steht (ADR-0029). |
| Netzfreigabe             | `network_access`, `lan_access` | Andere Geräte dürfen zusehen. Eingerichtet wird sie auf dem Rechner in `/etc/xoriancnc/lan-access.toml`, nicht im Profil (ADR-0028). |
| Freigabekette            | `release`           | Schaltung im Echtzeitteil, die Achsen und Spindel nur bei laufendem Lebenszeichen freigibt (ADR-0024). |
| Geprüfter Bereich        | `checked_range`     | Fahrbereich aus der Startprüfung. Verlässt eine Achse ihn im Lauf, hält das Programm an (ADR-0025). |
| Handrad                  | `mpg` / `pendant`   | Manuelles Jog-Rad, via HAL angebunden. |
| HAL                      | `hal`               | Hardware Abstraction Layer von LinuxCNC (Signalverdrahtung). |
| HostMot2                 | `hostmot2`          | LinuxCNC-Treiberfamilie für Mesa-FPGA-Karten. |
| I/O-Signal               | `io`                | Beobachteter Ein- oder Ausgang, etwa Endschalter oder Spindelfreigabe. |
| Istwerte                 | `dro`               | Wo die Achsen gerade stehen, im Werkstück- oder Maschinenkoordinatensystem, mit Restweg. |
| Link                     | `link`              | Beobachteter Verbindungszustand von Service, LinuxCNC oder HostMot2. |
| Mesa-Karte               | `mesa`              | Geschlossene Ethernet-Steuerungskarte für LinuxCNC. |
| Messtaster               | `toolsetter`        | Fester Schalter auf dem Tisch, an dem Werkzeuge vermessen werden. Nicht der Taster in der Spindel. |
| Joggen                   | `jog`               | Manuelles kontinuierliches oder inkrementelles Verfahren einer Achse. |
| Kennwort                 | `password`          | Geheimnis für den Zugang im Netz, mindestens acht Zeichen. |
| Kommando                 | `command`           | UI→Service-Anfrage mit `id` und Antwort. |
| Konfiguration            | `configuration`     | Hauptansicht mit Assistent + Expertenmodus. |
| Kiosk                    | `kiosk`             | Frühere Bezeichnung für den Bildschirm der Maschine. |
| Laufart                  | `run_mode`, `mode`  | Wie ein Programm läuft: normal, als Probelauf oder mit „Sicher anfahren“ (ADR-0032). Jeder Start nennt sie ausdrücklich. |
| Laufkopie                | `run_copy`          | Unveränderliche Kopie eines Programms, angelegt beim Laden. Nur sie öffnet LinuxCNC (ADR-0026). |
| Laufordner               | `run_directory`     | Ordner eines Starts mit INI, HAL, Werkzeugtabelle und Ausgabe von LinuxCNC. |
| Lebenszeichen            | `heartbeat`         | Wechselndes Signal des Maschinenprozesses, alle 20 ms, nur nach einem gelungenen Takt. |
| Lebenszeichen des Service | `lifesign`         | Meldung des Service an systemd, dass seine Ereignisschleife läuft. Bleibt sie 10 s aus, beendet systemd ihn (ADR-0023). |
| Maschinennull            | `machine_zero`      | Punkt, an dem alle Maschinenkoordinaten 0 sind. Bei Z liegt er oben (ADR-0027). |
| Maschine                 | `machine`           | Zu erkennen an ihrem Namen im Profil und daran, ob es der Simulator ist. Zwei Profile mit demselben Namen sind zwei Stände derselben Maschine (ADR-0030). |
| Maschinenprofil / Profil | `profile`           | TOML-Beschreibung einer Maschine (ADR-0003). |
| Maschinenprozess         | `machine_process`   | Eigener Prozess, der LinuxCNC überwacht und das Lebenszeichen gibt (ADR-0023). |
| Meldung                  | `message`           | Ereignis, das der Bediener lesen soll, mit Nummer, Zeit, Schwere und Herkunft. Die letzten 50 bekommt jeder, der sich verbindet (ADR-0034). |
| Meldungszeile            | `message_line`      | Zeile in der Kopfzeile mit der wichtigsten ungelesenen Meldung (ADR-0035). |
| MDI                      | `mdi`               | Manual Data Input — einzelne G-Code-Zeile manuell ausführen. |
| Marke                    | `mark`              | Zeichen am Ende eines Satzes in der Abschrift, die eine Vorschau liest. Daran erkennt sie, welcher Satz als nächster kommt (ADR-0026). |
| Modale G-Codes           | `modes`             | G-Codes, die gelten, bis ein anderer ihrer Gruppe sie ablöst: Ebene, Einheit, absolut oder relativ, Vorschubart. |
| Modbus-RTU                | `modbus`            | Lesender RS485-Komfortkanal für Umrichtertelemetrie, kein Sicherheitskanal. |
| Motorstrom                | `current_a`         | Vom Umrichter gemessener Motorstrom in A. |
| Nullpunkt                | `origin` / `zero`   | Werkstücknullpunkt eines WCS. |
| Nachweis                 | `proof`             | Ein Punkt der Inbetriebnahme, bei dem der Service das Signal wirklich gesehen hat, mit Datum, Name und Messwert (ADR-0042). |
| Nicht lesbar             | `invalid`           | Feld des Status, das gerade fehlt, weil es sich nicht lesen lässt. Alle anderen gelten weiter (ADR-0034). |
| Not-Aus                  | `estop`             | Hardware-Notabschaltung; UI spiegelt nur den Zustand. |
| Offene Bestätigung       | `pending`           | Worauf die Maschine wartet, bis jemand bestätigt, etwa ein Werkzeugwechsel. Steht im Status. |
| Öffner                   | `normally_closed`   | Kontakt, der im Ruhezustand leitet. Ein abgerissener Draht wirkt wie ausgelöst und fällt auf. |
| Original                 | `source`            | Gespeichertes Programm, aus dem eine Laufkopie entstand. Es darf sich danach ändern. |
| Override                 | `override`          | Prozentuale Anpassung von Vorschub/Eilgang/Spindeldrehzahl. |
| Parken und ausschalten   | `park_and_disable`  | Z dorthin fahren, wo es ohne Strom nichts trifft, und erst dann ausschalten (ADR-0043). |
| Parkstelle               | `parking`           | Stelle und Höhe dafür, aus dem Profil. |
| Probezeit                | `trial`             | Die ersten 60 s einer neuen Version. Bewährt sie sich nicht, gilt danach wieder die alte (ADR-0033). |
| Programm                 | `program`           | G-Code-Datei. |
| Probelauf                | `dry_run`, `z_locked` | Laufart, bei der Z ganz oben festgehalten ist. X und Y fahren, Spindel und Kühlmittel bleiben aus, und niemand wechselt Werkzeuge (ADR-0032). |
| Rahmen                   | `frame`             | Was in jeder Ansicht an derselben Stelle steht: Kopfzeile, Istwerte, Tastenreihen (ADR-0035). |
| Protokoll                | `log`               | Aufzeichnung von Kommandos, Zustandswechseln, Meldungen und Störungen, eine Datei je Monat. |
| Beobachten               | `observer`          | Rolle im Netz: Status, Meldungen und das geladene Programm sehen, sonst nichts, auch nicht anhalten (ADR-0028). |
| Referenz von Hand        | `manual`            | Jemand stellt die Achse an ihre Marke und sagt es der Steuerung, statt dass sie einen Schalter sucht. |
| Referenzfahrt            | `homing`            | Achsen auf definierte Maschinenposition fahren. |
| Restweg                  | `dtg`               | Distance to go — verbleibender Weg des aktuellen Satzes. |
| Satz / Zeile             | `line`              | Einzelne G-Code-Zeile. |
| Schließer                | `normally_open`     | Kontakt, der erst beim Auslösen leitet. Ein abgerissener Draht bleibt unbemerkt. |
| Schrittweite             | `step`              | So weit fährt ein Druck beim Joggen: 0,01, 0,1 oder 1 mm. |
| Sicher anfahren          | `safe_approach`     | Laufart, bei der Z zuerst ganz nach oben fährt und X und Y dann über den ersten Schnitt. Erst dort beginnt das Programm (ADR-0032). |
| Sicherung                | `backup`            | Eine Datei mit allem, was an der Maschine eingerichtet ist: Profile, Nullpunkte, Werkzeuge, Nachweise, Programme, Protokoll (ADR-0033). |
| Simulator                | `sim`               | LinuxCNC ohne Hardware (`profiles/sim.toml`). |
| Solllage                 | `commanded_position` | Wohin LinuxCNC die Achsen zuletzt geschickt hat. Die gemessene Lage weicht davon ab. |
| Spindel                  | `spindle`           | Hauptspindel inkl. Drehzahl/Status. |
| Spindelprobe             | `spindle.try`       | Die Spindel läuft ein paar Sekunden ohne Werkzeug und geht von selbst wieder aus. |
| Spindel steht            | `at_rest`, `spindle_at_rest` | Der Umrichter misst unter 5 U/min, und zwar nach dem letzten Ein- oder Ausschalten. Dass sie ausgeschaltet ist, genügt nicht (ADR-0027). |
| Auslauf                  | `at_rest: false`    | Die Spindel ist ausgeschaltet und dreht noch. |
| Starter                  | `starter`           | Kleines Programm unter dem Konto von LinuxCNC. Es startet LinuxCNC, begleitet genau einen Lauf und räumt danach auf (ADR-0033). |
| Störungsmeldung          | `fault`             | Signal eines Antriebs oder des Umrichters, dass er nicht mehr kann. Es hält alle Achsen an. |
| USB-Stick                | `stick`             | Stick am Rechner der Maschine. Lesen und schreiben kann ihn nur der Service. |
| Version                  | `release`           | Ein Stand von XorianCNC, etwa 0.15.0-a1b2c3d4. Jede liegt auf der Maschine in ihrem eigenen Ordner (ADR-0033). Nicht zu verwechseln mit der Fassung eines Textes. |
| Warnung zum Profil       | `profile_warning`   | Erlaubte Angabe mit Folgen, die der Bediener vor dem Aktivieren einzeln bestätigt. |
| Z-Sperre                 | `z_lock`            | Baustein im Echtzeitteil, der Z im Probelauf festhält. Sie löst sich erst, wenn LinuxCNC die Achse wieder dort vermutet, wo sie steht, und die Spindel aus ist (ADR-0032). |
| Zurückgehen              | `rollback`          | Auf die vorige Version umschalten. |
| Zurückspielen            | `restore`           | Die Daten durch die aus einer Sicherung ersetzen. |
| Zweifelhaftes Werkzeug   | `doubtful_numbers`  | Steckt nach einem abgebrochenen Wechsel vielleicht schon, obwohl LinuxCNC noch mit dem vorigen rechnet. |
| Referenzschalter         | `home` / `on_switch` | Schalter, an dem eine Achse ihre Maschinenposition findet. `on_switch` nennt Achsen, die nach Augenschein darauf stehen. |
| Steuerung                | `control`           | LinuxCNC samt Maschinenprozess. Sie startet, ist bereit oder ausgefallen, unabhängig vom Service. |
| Stopp                    | `stop`              | Hält jede Bewegung an: Programm, MDI, Joggen, Referenzfahrt. Es gibt genau einen Knopf dafür (ADR-0035). Kein Not-Aus. |
| Störung                  | `activity: failed`  | Die Steuerung ist ausgefallen. Zustand und Ursache nennt `link`. |
| Suchfahrt                | `search`            | Fahrt mit `G38.3`, die endet, sobald der Taster auslöst. |
| Taster                   | `probe`             | Messgerät mit Kugel, das wie ein Werkzeug in der Spindel steckt (ADR-0031). |
| Nachgeben                | `overtravel_mm`     | So weit weicht ein Taster nach der Berührung aus, ohne Schaden zu nehmen. |
| Antastergebnis           | `probe_result`      | Was ein Ablauf gemessen hat. Zum Nullpunkt wird es erst, wenn der Bediener es übernimmt. |
| Messtaster einrichten    | `calibrate_toolsetter` | Einmal mit einem Werkzeug bekannter Länge messen, wie hoch er steht. Danach misst er alle anderen. |
| Kugel des Tasters        | `tip`, `calibrate_tip` | Kugel am Ende des Tasters. Ihr Durchmesser steht in der Werkzeugtabelle. In einem Ring lässt sich messen, wie groß sie wirkt. |
| Länge des Tasters        | `calibrate_length`  | Gemessen an der Fläche, an der die Bezugshöhe gemerkt ist, nie am Messtaster. |
| Antippen                 | `proven`            | Der Bediener tippt den Taster einmal an, und die Steuerung sieht das Signal kommen und gehen. Vorher sucht sie nicht. |
| Suchweg                  | `max_search_distance_mm` | So weit sucht der Taster höchstens, bis er etwas berührt. |
| Tastfläche               | `plate_diameter_mm` | Obere Fläche des Messtasters, auf die ein Werkzeug drückt. |
| Tiefste Stelle           | `lowest_point`      | Wo ein breites Werkzeug zuerst ankommt: in der Mitte oder außen an den Schneiden. |
| Außenecke, Innenecke     | `corner_outside`, `corner_inside` | Ecke des Teils von außen, oder Ecke einer Tasche von innen. |
| Tastenreihe              | `softkeys`          | Acht feste Plätze rechts am Rand für das, was sich in einer Ansicht tun lässt. Oben hält an, unten setzt in Gang (ADR-0035). |
| Strecke                  | `measured`          | Weg je Achse, seit jemand „Strecke messen“ gedrückt hat. Nullpunkte ändert das nicht (ADR-0030). |
| Verlauf der Nullpunkte   | `zero_history`      | Die letzten 50 Änderungen: wann, wodurch, davor und danach (ADR-0030). |
| Versätze                 | `offsets`           | Nullpunktsystem, `G92` und Werkzeuglänge zusammen: alles zwischen Programm- und Maschinenkoordinaten. |
| Umrichterfehler           | `drive_fault`       | Vom Spindelumrichter gemeldeter Fehlercode mit Klartext. |
| Umrichtertemperatur       | `temp_c`            | Vom Spindelumrichter gemessene Temperatur in °C. |
| Veraltete Telemetrie      | `stale`             | Letzter bekannter Messwert nach ausgefallener Modbus-Abfrage; keine aktuelle Messung. |
| Stopp-Leiter             | `stop_ladder`       | Reihenfolge der Maßnahmen beim Anhalten. Wirkt eine nicht, folgt von allein die nächste (ADR-0025). |
| Tätigkeit                | `activity`          | Was die Maschine gerade tut, genau ein belegter Wert (ADR-0025). |
| Startseite               | `start_page`        | Datei auf dem Rechner, die ein Browserfenster mit dem Zugangsschlüssel zur Oberfläche schickt. |
| Startprüfung             | `program_check`     | Prüfung der Laufkopie gegen Verfahrweg, Werkzeuge und Nullpunkt. Ohne gültige Prüfung kein Start (ADR-0026). |
| Status-Stream            | `status stream`     | Zyklischer Zustands-Push des Service (ADR-0002). |
| Totmann                  | `deadman`           | Hält einen gehaltenen Jog an, wenn die Oberfläche ihn 0,5 s lang nicht erneuert (ADR-0025). |
| Verfahrweg               | `travel`            | Erlaubter Bereich einer Achse laut Maschinenprofil. |
| Vorschub                 | `feed`              | Bearbeitungsgeschwindigkeit (G1/G2/G3). |
| Vorschau                 | `preview`           | Serverseitig berechnete Bahngeometrie (ADR-0006). |
| WCS (Nullpunktsystem)    | `wcs`               | Werkstück-Koordinatensystem (G54–G59). |
| Werkzeug                 | `tool`              | Eintrag der Werkzeugtabelle (Nummer, Länge, Radius). |
| Werkzeugart              | `tool_type`         | Geschlossener technischer Typ eines Werkzeugs. |
| Werkzeugtabelle          | `tool_table`        | Persistenter, vom Service verantworteter Satz von Werkzeugen und Taschen. |
| Werkzeugwechsel          | `tool_change`       | `M6`: Z fährt nach oben, LinuxCNC wartet, bis der Bediener das eingesetzte Werkzeug bestätigt (ADR-0027). |
| Abgebrochener Wechsel    | `aborted_change`    | LinuxCNC rechnet weiter mit dem vorigen Werkzeug, aber vielleicht steckt schon das neue (ADR-0027). |
| Werkzeuglängenkorrektur, kurz Längenkorrektur | `tool_length_offset` | Kompensation der Werkzeuglänge (G43). |
| Werkzeugwechsler (ATC)   | `atc`               | Automatischer Werkzeugwechsler; Magazinplätze in der Werkzeugtabelle. |
| Wortlaut                 | `original`          | Meldung, wie LinuxCNC sie geschrieben hat, wenn der Service sie übersetzt hat. |
| Zugang                   | `entrance`          | Einer der beiden Wege in den Service: am Rechner oder im Netz. Er bestimmt, welches Geheimnis gilt und welche Rolle es gibt (ADR-0028). |
| Zugangsschlüssel, kurz Schlüssel | `access_key` | Zufälliges Geheimnis des Service. Nur wer es kennt, darf bedienen. Es gilt, bis der Rechner neu startet (ADR-0028). |
| Zustandsfeld             | `state_field`       | Feld oben links: was die Maschine tut, mit Farbe, Zeichen und Wort (ADR-0035). |
| Zustandsmaschine         | `state machine`     | Verbindliche Zulässigkeitsprüfung im Service. |

Regeln:
- Neue Fachbegriffe zuerst hier eintragen, dann verwenden.
- UI-Texte verwenden ausschließlich die Spalte „Begriff (UI)".
- API-Feldnamen verwenden ausschließlich die Spalte „API/Code".
