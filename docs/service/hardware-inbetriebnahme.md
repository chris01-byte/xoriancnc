# Hardware-Inbetriebnahme (Mesa)

> Diese Checkliste wird von einer qualifizierten Person an der realen Maschine
> durchgeführt. XorianCNC kann hier keine Hardware- oder Sicherheitsfreigabe
> erteilen; automatisiert geprüft ist ausschließlich der Simulator.

## Vor dem Einschalten

1. Profil, Kartenmodell, IP-Adresse, Pinbelegung, Skalierungen, Verfahrwege
   und Beschleunigungen gegen die reale Maschine prüfen. Alle `# TODO` im
   UHPC-Template müssen durch überprüfte Maschinenwerte ersetzt sein.
2. Diagnose öffnen; sie ist eine Anzeige, kein Freigabeschalter.
3. Not-Aus zuerst prüfen: Der Hardware-Not-Aus muss Energie sicher abschalten
   und die E-Stop-Rückmeldung muss in der Diagnose erwartungsgemäß wechseln.

## Endschalter und erste Bewegung

1. Jeden Endschalter einzeln und **ohne Bewegung** betätigen. In der Diagnose
   den richtigen Achsenkanal (Minimum, Maximum, Referenz) beobachten.
2. Erst danach jede Achse mit niedrigstem sicheren Vorschub kurz verfahren;
   Hand am Hardware-Not-Aus. Bei unerwarteter Richtung sofort stoppen.
3. Richtung für X, Y und Z einzeln bestätigen. Die konfigurierte Begrenzung
   darf erst nach beobachtetem Endschalter-Signal vorsichtig angefahren werden.
4. Referenzfahrt jede Achse einzeln prüfen, anschließend die Reihenfolge der
   kompletten Referenzfahrt. Erst dann normale Geschwindigkeits- und
   Beschleunigungswerte verwenden.

## Abschluss

Dokumentiere Datum, Profilrevision, Prüfergebnis und jede Abweichung. Bei
einem geänderten Pin, Grenzwert oder Antrieb beginnt diese Checkliste erneut.
