# Meilenstein 7: Modbus-RTU-Spindelüberwachung (S3a)

> **Überholt, kein Auftrag mehr.** Dieser Text ist vom Juli 2026 und bleibt nur als Zeitdokument stehen. Was heute
> gilt, steht im [Wiki](../wiki/README.md) und in den [Entscheidungen](../wiki/referenz/entscheidungen.md), was noch
> kommt, im [Lösungskonzept](../loesungskonzept/loesungskonzept.md).

Aufgabe für einen KI-Agenten (Claude Code). Vorher verbindlich lesen:
`AGENTS.md`, ADR-0001–0015, `docs/api/`, `docs/service/
hardware-inbetriebnahme.md`, `docs/glossar.md`.

## Leitgedanke (SICHERHEIT)

Modbus ist ein **Komfort- und Anzeigekanal, niemals ein Sicherheitskanal.**
Not-Aus, Spindelfreigabe und alle sicherheitsrelevanten Signale bleiben
hartverdrahtet (Mesa/Not-Aus-Kette, siehe M6). Ein Ausfall der
Modbus-Verbindung darf den Maschinenbetrieb nicht blockieren — er macht
Werte als veraltet kenntlich und erzeugt eine Warnung. Der Agent
entwickelt und testet ausschließlich gegen eine simulierte Modbus-Quelle.

## Kontext

Spindelantrieb: S3a-AC-Servoumrichter, RS485 (CN3), am Steuerrechner über
einen isolierten USB-RS485-Adapter (FTDI). Gelesen werden zyklisch:
Ist-Drehzahl, Motorstrom, Umrichtertemperatur, Fehler-/Statuscode.
Steuerbefehle über Modbus sind AUSSERHALB des Umfangs.

## Anforderungen — Service

1. **Vertragserweiterung** (separater Commit + ADR): `spindle`-Teilbaum im
   Status-Stream um `rpm_actual`, `current_a`, `temp_c`, `drive_fault`
   (Code + Klartext) und `stale` (bool) erweitern; neues Ereignis
   `spindle_drive_fault` (severity `warning`/`error`, kein requires_ack).
2. **Profilerweiterung `[spindle.modbus]`:** Gerätepfad (dokumentiert:
   stabiler `/dev/serial/by-id/…`-Pfad), Baudrate, Parität, Slave-ID,
   Abfrageintervall, sowie eine **Registerkarte** (Registeradresse,
   Datentyp, Skalierung, Einheit je Messgröße) — als Profilbestandteil,
   damit andere Umrichter ohne Codeänderung anbindbar sind. Eine
   dokumentierte S3a-Beispiel-Registerkarte liegt der UHPC-Vorlage bei,
   ausdrücklich als `# TODO: gegen Handbuch prüfen` markiert — keine
   erfundenen Registeradressen als Tatsachen ausgeben.
3. **Anbindung:** Entwurfsentscheidung per ADR — eigener Poller im
   Service (z. B. pymodbus) oder mb2hal-Integration über den Generator;
   Kriterien: Testbarkeit ohne Hardware, Fehlerbehandlung, Latenz.
   Timeout-/Ausfallverhalten: nach N Fehlversuchen `stale: true`,
   Warn-Ereignis einmalig (kein Ereignis-Sturm), automatische
   Wiederaufnahme.
4. **Simulierte Quelle:** `sim.toml` erhält eine simulierte
   Spindeltelemetrie (plausible Werte, injizierbare Fehlercodes und
   Ausfälle für Tests).
5. **Tests:** Registerdekodierung (Datentypen, Skalierung, Vorzeichen),
   stale-Übergang und Wiederaufnahme, Fehlercode ⇒ genau ein Ereignis,
   Schema-Validierung des erweiterten Streams, Profil-Fehlfälle
   (unbekannter Datentyp, Intervall ≤ 0).

## Anforderungen — UI

6. **Statusleiste:** zeigt `rpm_actual` neben dem Sollwert; bei
   `stale: true` deutlich als veraltet gekennzeichnet (kein stilles
   Einfrieren alter Werte — # SAFETY-Kommentar).
7. **Diagnose-Ansicht:** Spindel-Panel mit Strom, Temperatur, Status/
   Fehlercode in Klartext, Verbindungszustand des Modbus-Kanals im
   `link`-Bereich; Umrichterfehler erscheinen im Ereignislog.
8. **Tests:** stale-Darstellung, Fehlercode-Anzeige, Panel mit
   Fake-Stream.

## Rahmenbedingungen

Wie etabliert (Vertrag zuerst; ADR je Entscheidung/Abhängigkeit inkl.
Lizenz; Branch `agent/meilenstein-7-*`; PR „Ready for review"; Lockfile;
beide Suiten, Linting, Format, `tsc --strict` ohne Befunde). Zusätzlich:
`docs/service/hardware-inbetriebnahme.md` um einen Modbus-Abschnitt
erweitern (Verdrahtung A/B, Terminierung, by-id-Pfad ermitteln,
Erstverbindung prüfen über Diagnose-Ansicht).

## Abnahmekriterien

- Simulator: Statusleiste zeigt plausible Ist-Drehzahl; injizierter
  Ausfall ⇒ stale-Kennzeichnung + genau eine Warnung; Wiederaufnahme
  ⇒ Kennzeichnung verschwindet; injizierter Fehlercode ⇒ Klartext in
  Diagnose und Ereignislog.
- Maschinenbetrieb (Jog, Programmlauf) bleibt bei getrenntem Modbus
  vollständig funktionsfähig.
- Beide Testsuiten grün, Linting/Format/tsc ohne Befunde.

## Ausdrücklich außerhalb des Umfangs

Modbus-Schreibzugriffe/Spindelsteuerung, Drehzahlregelung über Modbus,
ATC-Pneumatik, Antasten, Konfigurations-Assistent, Kiosk-Deployment,
jede Echthardware-Verifikation (macht der Mensch nach Checkliste).
