# ADR-0014: Persistente Werkzeugtabelle und quittierter Werkzeugwechsel

- Status: angenommen, geändert durch ADR-0034 (die offene Anforderung und die Prüfsumme der Tabelle
  stehen im Status, die Ereignisse `tool_change_request` und `tool_table_changed` entfallen) und
  durch ADR-0027 (`tool_change.confirm` mit Werkzeugnummer statt `event.ack`, Z fährt vorher hoch)
- Datum: 2026-07-11

## Kontext

Werkzeugdaten beeinflussen sowohl die LinuxCNC-Ausführung als auch die
serverseitige Vorschau. Eine Browser-lokale Tabelle würde nach einem Reload
verloren gehen und könnte von der tatsächlich geladenen Korrektur abweichen.
Ein `M6` muss im Simulator zudem sichtbar und sicher bestätigt werden, ohne
eine automatische Werkzeugwechselhardware vorwegzunehmen.

## Entscheidung

Der Machine-Service besitzt eine atomar gespeicherte JSON-Werkzeugtabelle im
Laufzeitverzeichnis. Aus jedem revisionsnummerierten Schnappschuss erzeugt er
die LinuxCNC-Tool-Datei und lädt sie über den LinuxCNC-Kern neu. Dasselbe
Schnappschussobjekt wird dem serverseitigen Vorschau-Interpreter gegeben;
eine Änderung erhöht `preview_revision` und erzeugt ein
`tool_table_changed`-Ereignis.

Bei einem wartenden `M6 Tn` beobachtet der Core den LinuxCNC-
Werkzeugwechselhandshake. Er erzeugt zentral `tool_change_request`; nur
`event.ack` mit dessen Ereignis-ID pulst die LinuxCNC-Quittierung. Eine offene
Anfrage wird an neu verbundene Clients erneut ausgeliefert. `program.stop`
bricht den wartenden Wechsel immer ab.

Als Speicherformat wird JSON verwendet, weil es ohne neue Laufzeitabhängigkeit
vollständig und atomar geschrieben werden kann. Die daraus abgeleitete
LinuxCNC-Datei ist ein internes Laufzeitartefakt und keine zweite Quelle der
Wahrheit.

## Konsequenzen

Die UI verwaltet nur die Darstellung und Formulare des API-Schnappschusses;
sie berechnet weder Korrekturen noch M6-Zustände. Die derzeitige Quittierung
ist für den manuellen Wechsel im Simulator ausgelegt. Automatische
Werkzeugwechsler, reale Antastmessung und Diagnose bleiben ausdrücklich
außerhalb dieser Entscheidung. Der Quittierungs- und Abbruchpfad erhält
`# SAFETY:`-Markierungen und Simulator-Integrationstests.
