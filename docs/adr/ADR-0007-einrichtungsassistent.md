# ADR-0007: Geführter Einrichtungsassistent statt Konfigurationsdateien-Handarbeit

- Status: angenommen, die Schrittfolge abgelöst durch ADR-0042
- Datum: 2026-07-10

## Kontext

Die Ersteinrichtung ist die größte Hürde bei LinuxCNC (INI/HAL-Handarbeit).
Anforderung: ein vereinfachtes Konfigurationsmenü, das Schritt für Schritt
durch die Einrichtung führt. Die Profilschicht (ADR-0003) liefert dafür das
Fundament: Der Assistent muss nur ein TOML-Profil befüllen.

## Entscheidung

Die UI erhält eine sechste Hauptansicht **„Konfiguration"** mit zwei Modi:

1. **Geführter Modus (Assistent):** Schrittfolge mit Fortschrittsanzeige,
   jederzeit unterbrechbar (Zwischenstand wird als Profilentwurf
   gespeichert), jeder Schritt validiert seine Eingaben, bevor es
   weitergeht. Ergebnis ist immer ein vollständiges, validiertes Profil —
   niemals eine halbe INI.
2. **Expertenmodus:** direkte Profilbearbeitung (TOML) mit Schemaprüfung
   und Diff-Ansicht vor dem Übernehmen.

Schrittfolge des Assistenten (Stufe 1):

1. **Grunddaten** — Maschinenname, Achsen (XYZ), Verfahrwege, Einheiten.
2. **Mesa-Verbindung** — Karte wählen (Stufe 1: die selbst genutzte Karte
   + Simulator), IP prüfen, Karte erkennen und Firmware auslesen.
3. **Achsen & Antriebe** — pro Achse: Anschluss/Pins, Antriebstyp,
   Skalierung (mm/U, Übersetzung), Maximalgeschwindigkeit/-beschleunigung.
   Vorsichtiger Funktionstest mit stark reduzierten Werten und
   Richtungsprüfung („Fährt die Achse in +X? [Ja/Nein → Richtung drehen]").
4. **Endschalter & Referenzfahrt** — Schalterbelegung mit Live-Anzeige
   (Schalter von Hand betätigen, UI zeigt Erkennung), Referenzfahrt-
   Reihenfolge und -Richtung, Testlauf mit reduzierter Geschwindigkeit.
5. **Spindel** — Ansteuerung (analog / Modbus RTU), Drehzahlbereich,
   Rückmeldung; Testlauf mit Freigabe-Abfrage.
6. **Zusammenfassung & Validierung** — vollständige Profilansicht,
   Schemaprüfung, Generierung der LinuxCNC-Konfiguration, Neustart des
   Service gegen das neue Profil.

Sicherheitsprinzip: Jeder Schritt mit Maschinenbewegung verlangt explizite
Bestätigung, nutzt reduzierte Geschwindigkeiten und weist auf den
Hardware-Not-Aus hin. Der Assistent bewegt nie mehrere Achsen gleichzeitig.

## Konsequenzen

- Stufe 1 implementiert den Assistenten schmal (eigene Hardware +
  Simulator), aber die Schrittstruktur, Validierung und Profilentwürfe
  sind von Anfang an da — Stufe 2 fügt Hardware-Varianten hinzu, keinen
  neuen Mechanismus.
- Der Assistent ist ein reiner Profil-Editor mit Führung: Er schreibt
  TOML und ruft Service-Funktionen (Erkennen, Testen, Generieren) über
  die normale API auf — keine Sonderwege.
- Die Bildschirmstruktur wächst von fünf auf sechs Hauptansichten
  (Konfiguration typischerweise hinter einer Bestätigung, um versehentliche
  Änderungen im Alltag zu vermeiden).
