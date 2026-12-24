# ADR-0019: Service-geführte Antastzyklen und getrennte Ergebnisübernahme

**Status:** angenommen; Umsetzung seit 2026-12-23 gesperrt (`not_available`),
Ablösung durch LP-11 des [Lösungskonzepts](../loesungskonzept/loesungskonzept.md).
Die alte Umsetzung ist mit ADR-0025 gelöscht

**Datum:** 2026-07-11

## Kontext

Ein Werkstücknullpunkt darf nicht durch eine unkontrollierte Handbewegung
entstehen. Antasten benötigt profilierte Wege, einen beobachtbaren Eingang,
einen jederzeit verfügbaren Abbruch und eine mathematisch nachvollziehbare
Tastspitzenkorrektur. Die Messung darf außerdem nicht automatisch einen WCS
oder die Werkzeugtabelle verändern.

## Entscheidung

Das Profil beschreibt einen optionalen `[probe]`-Block mit Tastspitze,
Signalzuordnung und allen Bewegungswerten. Der Service führt Kanten-, Ecken-,
Bohrungs- und Werkzeuglängenzyklen ausschließlich über den LinuxCNC-
Interpreter aus. Jeder Zyklus besteht aus schnellem Kontakt, Abheben und
feinem Kontakt. Die laufende Operation macht den Service `busy`;
`probe.abort` bleibt der sichere Abbruchweg und veranlasst das Abheben, soweit
die Maschine bewegbar ist.

Ein Ergebnis wird als `probe_result`-Ereignis inklusive verwendeter Parameter
ausgeliefert. Erst `probe.apply` übernimmt ein erfolgreiches Ergebnis in WCS
oder Werkzeugtabelle. Die UI zeigt und bestätigt diese Schritte, berechnet
aber weder die Kompensation noch den Maschinenzustand. Der Simulator hat einen
profildefinierten virtuellen Kontaktpunkt, sodass Kontakt- und No-contact-
Pfade ohne Hardware getestet werden.

Es entstehen keine neuen Laufzeitabhängigkeiten.

## Konsequenzen

- Taster, Endschalter und Hardware-Not-Aus bleiben unabhängige,
  hartverdrahtete Sicherheitsfunktionen; das Statusfeld ist nur Beobachtung.
- Das aktive Signal beim Start, ein fehlender Kontakt und ein Endschalter
  beenden den Zyklus ohne Weiterfahren.
- Der reale Tastertest bleibt Teil der Hardware-Inbetriebnahme und kann nicht
  durch eine erfolgreiche Simulatorprüfung ersetzt werden.
