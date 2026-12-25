# Glossar XorianCNC

Verbindliche Begriffe für Code, API und UI-Texte (AGENTS.md §3).
Spalte „API/Code" = englischer Bezeichner, Spalte „UI" = deutscher Anzeigetext.

| Begriff (UI)             | API/Code            | Bedeutung |
|--------------------------|---------------------|-----------|
| Achse                    | `axis`              | Physische Bewegungsachse (X, Y, Z). |
| Antasten                 | `probe`             | Werkstück-/Kantenposition mit Taster ermitteln. |
| Bedienen                 | `operator`          | LAN-Rolle mit vollständigem, weiterhin service-seitig geprüftem Bedienumfang. |
| Abheben                  | `retract`           | Kontrollierte Gegenbewegung nach einem Antastkontakt oder Abbruch. |
| Abgleich                 | `align`             | Nach jedem Lauf rechnet der Interpreter von LinuxCNC wieder mit dem, was der Status nennt (ADR-0025). |
| Alter der Werte          | `sent_at`, `seen_at` | Zeit seit der Messung, nicht seit der Ankunft. Ab 0,5 s sind Werte grau, ab 2 s wird nur noch angehalten (ADR-0034). |
| Aktivierung              | `activate`          | Kontrolliertes Übernehmen eines vollständig validierten Maschinenprofils. |
| Assistent                | `wizard`            | Geführte Einrichtung (ADR-0007). |
| Auto-Modus               | `mode: auto`        | Programmausführung. |
| Bahnplaner               | `planner`           | Teil von LinuxCNC, der aus den Bewegungen eines Programms den Weg der Achsen rechnet (ADR-0026). |
| Bahntoleranz             | `G64 P`             | So weit darf die Maschine an einer Ecke neben der programmierten Bahn fahren. Ohne Angabe 0,05 mm (ADR-0025). |
| Bereitschaft              | `health`            | HTTP-Schnappschuss, ob Service und LinuxCNC für den Kiosk bereit sind. |
| Befund                   | `finding`           | Einzelnes Ergebnis der Startprüfung. Es sperrt den Start oder verlangt eine Bestätigung (ADR-0026). |
| Beschäftigt              | `busy`              | Ablehnungsgrund: Die Maschine ist nicht bereit, sie tut gerade etwas anderes. |
| Bereit                   | `activity: idle`    | Nichts bewegt sich, nichts steht aus, Betriebsart Manuell. Nur dann nimmt die Maschine neue Aufgaben an. |
| DRO (Positionsanzeige)   | `dro`               | Digitale Anzeige der Achspositionen. |
| Diagnose                 | `diagnostics`       | Reine Anzeige kuratierter I/O-, Link- und Ereignisinformationen. |
| Entwurf                  | `draft`             | Gespeicherter, noch nicht aktivierter Profil-Zwischenstand. |
| Eilgang                  | `rapid`             | Positionierbewegung ohne Zerspanung (G0). |
| Fahrbereich              | `axis_range`        | Wie weit ein Programm jede Achse bewegt, in Maschinenkoordinaten. Er muss im Verfahrweg liegen. |
| Einzelsatz               | `single_block`      | Programm satzweise abarbeiten. |
| Endschalter              | `limit_switch`      | Hardware-Schalter am Achsende. |
| Ereignis                 | `event`             | Nachricht des Service, dass etwas geschehen ist. Was gerade gilt, steht nur im Status. |
| Erkennung                | `detect`            | Lesende Bestimmung von Steuerungstyp, Erreichbarkeit und Firmware. |
| Fehler                   | `error`             | Zustand/Meldung, die den Betrieb stoppt oder verhindert. |
| Freigabe                 | `lan_access`        | Bewusste LAN-Öffnung mit PIN-Hash in der lokalen Deploy-Konfiguration. |
| Freigabekette            | `release`           | Schaltung im Echtzeitteil, die Achsen und Spindel nur bei laufendem Lebenszeichen freigibt (ADR-0024). |
| Geprüfter Bereich        | `checked_range`     | Fahrbereich aus der Startprüfung. Verlässt eine Achse ihn im Lauf, hält das Programm an (ADR-0025). |
| Gesperrte Funktion       | `unavailable_functions` | Funktion, die der Service wegen eines bekannten Sicherheitsmangels in jedem Zustand ablehnt. |
| Handrad                  | `mpg` / `pendant`   | Manuelles Jog-Rad, via HAL angebunden. |
| HAL                      | `hal`               | Hardware Abstraction Layer von LinuxCNC (Signalverdrahtung). |
| HostMot2                 | `hostmot2`          | LinuxCNC-Treiberfamilie für Mesa-FPGA-Karten. |
| I/O-Signal               | `io`                | Beobachteter Ein- oder Ausgang, etwa Endschalter oder Spindelfreigabe. |
| Link                     | `link`              | Beobachteter Verbindungszustand von Service, LinuxCNC oder HostMot2. |
| Mesa-Karte               | `mesa`              | Geschlossene Ethernet-Steuerungskarte für LinuxCNC. |
| Messtaster               | `toolsetter`        | Fester Taster an einer bekannten Maschinenposition zur Werkzeuglängenvermessung. |
| Joggen                   | `jog`               | Manuelles kontinuierliches oder inkrementelles Verfahren einer Achse. |
| Kommando                 | `command`           | UI→Service-Anfrage mit `id` und Antwort. |
| Konfiguration            | `configuration`     | Hauptansicht mit Assistent + Expertenmodus. |
| Kiosk                    | `kiosk`             | Vollbild-Bedienoberfläche am lokalen Maschinenrechner. |
| Laufkopie                | `run_copy`          | Unveränderliche Kopie eines Programms, angelegt beim Laden. Nur sie öffnet LinuxCNC (ADR-0026). |
| Laufordner               | `run_directory`     | Ordner eines Starts mit INI, HAL, Werkzeugtabelle und Ausgabe von LinuxCNC. |
| Lebenszeichen            | `heartbeat`         | Wechselndes Signal des Maschinenprozesses, alle 20 ms, nur nach einem gelungenen Takt. |
| Maschinennull            | `machine_zero`      | Punkt, an dem alle Maschinenkoordinaten 0 sind. Bei Z liegt er oben (ADR-0027). |
| Maschinenprofil / Profil | `profile`           | TOML-Beschreibung einer Maschine (ADR-0003). |
| Maschinenprozess         | `machine_process`   | Eigener Prozess, der LinuxCNC überwacht und das Lebenszeichen gibt (ADR-0023). |
| Meldung                  | `message`           | Ereignis, das der Bediener lesen soll, mit Nummer, Zeit, Schwere und Herkunft. Die letzten 50 bekommt jeder, der sich verbindet (ADR-0034). |
| MDI                      | `mdi`               | Manual Data Input — einzelne G-Code-Zeile manuell ausführen. |
| Marke                    | `mark`              | Zeichen am Ende eines Satzes in der Abschrift, die eine Vorschau liest. Daran erkennt sie, welcher Satz als nächster kommt (ADR-0026). |
| Modale G-Codes           | `modes`             | G-Codes, die gelten, bis ein anderer ihrer Gruppe sie ablöst: Ebene, Einheit, absolut oder relativ, Vorschubart. |
| Modbus-RTU                | `modbus`            | Lesender RS485-Komfortkanal für Umrichtertelemetrie, kein Sicherheitskanal. |
| Motorstrom                | `current_a`         | Vom Umrichter gemessener Motorstrom in A. |
| Nullpunkt                | `origin` / `zero`   | Werkstücknullpunkt eines WCS. |
| Nicht lesbar             | `invalid`           | Feld des Status, das gerade fehlt, weil es sich nicht lesen lässt. Alle anderen gelten weiter (ADR-0034). |
| Not-Aus                  | `estop`             | Hardware-Notabschaltung; UI spiegelt nur den Zustand. |
| Offene Bestätigung       | `pending`           | Worauf die Maschine wartet, bis jemand bestätigt, etwa ein Werkzeugwechsel. Steht im Status. |
| Original                 | `source`            | Gespeichertes Programm, aus dem eine Laufkopie entstand. Es darf sich danach ändern. |
| Override                 | `override`          | Prozentuale Anpassung von Vorschub/Eilgang/Spindeldrehzahl. |
| Programm                 | `program`           | G-Code-Datei. |
| Probelauf                | `dry_run`, `z_locked` | Bewusst gewählter Programmlauf mit festgehaltener Z-Achse und gesperrter Spindel. Bis LP-12 gesperrt. |
| Protokoll                | `log`               | Aufzeichnung von Kommandos, Zustandswechseln, Meldungen und Störungen, eine Datei je Monat. |
| Beobachten               | `observer`          | LAN-Rolle für Status- und Vorschauanzeige ohne Maschinenkommando. |
| Referenzfahrt            | `homing`            | Achsen auf definierte Maschinenposition fahren. |
| Restweg                  | `dtg`               | Distance to go — verbleibender Weg des aktuellen Satzes. |
| Satz / Zeile             | `line`              | Einzelne G-Code-Zeile. |
| Simulator                | `sim`               | LinuxCNC ohne Hardware (`profiles/sim.toml`). |
| Solllage                 | `commanded_position` | Wohin LinuxCNC die Achsen zuletzt geschickt hat. Die gemessene Lage weicht davon ab. |
| Spindel                  | `spindle`           | Hauptspindel inkl. Drehzahl/Status. |
| Spindel steht            | `spindle_at_rest`   | Der Umrichter misst unter 5 U/min. Dass sie ausgeschaltet ist, genügt nicht (ADR-0027). |
| Steuerung                | `control`           | LinuxCNC samt Maschinenprozess. Sie startet, ist bereit oder ausgefallen, unabhängig vom Service. |
| Suchweg                  | `max_search_distance_mm` | Maximal zulässiger Weg eines Antastzyklus bis zum Kontakt. |
| Tastspitze               | `probe_tip`         | Kugelförmige Spitze des Tasters; ihr gemessener Durchmesser kompensiert Kantenmessungen. |
| Versätze                 | `offsets`           | Nullpunktsystem, `G92` und Werkzeuglänge zusammen: alles zwischen Programm- und Maschinenkoordinaten. |
| Umrichterfehler           | `drive_fault`       | Vom Spindelumrichter gemeldeter Fehlercode mit Klartext. |
| Umrichtertemperatur       | `temp_c`            | Vom Spindelumrichter gemessene Temperatur in °C. |
| Veraltete Telemetrie      | `stale`             | Letzter bekannter Messwert nach ausgefallener Modbus-Abfrage; keine aktuelle Messung. |
| Stopp-Leiter             | `stop_ladder`       | Reihenfolge der Maßnahmen beim Anhalten. Wirkt eine nicht, folgt von allein die nächste (ADR-0025). |
| Tätigkeit                | `activity`          | Was die Maschine gerade tut, genau ein belegter Wert (ADR-0025). |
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
| Zustandsmaschine         | `state machine`     | Verbindliche Zulässigkeitsprüfung im Service. |

Regeln:
- Neue Fachbegriffe zuerst hier eintragen, dann verwenden.
- UI-Texte verwenden ausschließlich die Spalte „Begriff (UI)".
- API-Feldnamen verwenden ausschließlich die Spalte „API/Code".
