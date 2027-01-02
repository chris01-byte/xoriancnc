# Sicherheit

*[Zur Startseite des Wikis](README.md)*

Eine Fräse kann Finger abtrennen. Diese Seite sagt ehrlich, was die Software dagegen tut, und was sie nicht
kann.

- [Das Wichtigste](#das-wichtigste)
- [Was die Software tut](#was-die-software-tut)
- [Wenn ein Teil ausfällt](#wenn-ein-teil-ausfällt)
- [Was die Software nicht sieht](#was-die-software-nicht-sieht)
- [Zugang: Wer darf die Maschine bewegen?](#zugang-wer-darf-die-maschine-bewegen)
- [Bekannte Grenzen](#bekannte-grenzen)

## Das Wichtigste

> [!CAUTION]
> **Der Not-Aus muss Hardware sein.** Er trennt die Antriebe vom Strom, ohne Rechner, Netz oder Software. XorianCNC zeigt ihn an und kann ihn
> weder auslösen noch ersetzen.

- **Alles hier ist nur im Simulator geprüft.** Zahlen in dieser Doku stammen von dort. An der Maschine ist
  jede einzeln zu messen.
- **„Stopp“** ist bequem und schnell, aber es braucht Software. Bei Gefahr immer der Not-Aus.
- Diese Software ersetzt keine Schutzhaube, keine Prüfung durch eine Fachperson und keine Risikobeurteilung.

## Was die Software tut

| Schutz | Was er verhindert |
|---|---|
| **Eine Stelle entscheidet.** Jedes Kommando prüft der Maschinenprozess gegen das, was die Maschine gerade tut | Ein Druck zur falschen Zeit bewegt nichts |
| **„Stopp“ geht immer,** solange die Steuerung läuft. Es hält die Achsen an und schaltet die Spindel aus | Man muss nicht erst den richtigen Zustand haben |
| **Stopp-Leiter:** Wirkt das Anhalten nicht, folgt von allein die nächste, härtere Stufe | Ein hängendes LinuxCNC lässt die Achsen nicht weiterfahren |
| **Totmann:** Ein gehaltener Jog endet, wenn die Oberfläche ihn 0,5 s lang nicht erneuert | Eine Achse fährt nicht weiter, wenn Browser oder Netz hängen |
| **Freigabekette im Echtzeitteil:** Fehlt das Lebenszeichen 0,15 s, bremst sie. Sobald jede Achse stehen kann, schaltet sie ab, im Simulator nach 0,48 s. Meldet die Karte oder ein Antrieb eine Störung, schaltet sie sofort ab | Auch ein Absturz der Steuerung hält die Achsen an und schaltet die Spindel aus. Eine Referenzfahrt endet dabei ohne Bremsen, mit dem Abschalten |
| **Nachweis vor dem ersten Strom:** An einer Karte lässt sich eine neue Maschine erst einschalten, wenn die Steuerung Not-Aus und jeden Schalter [wirklich gesehen hat](neue-maschine.md#was-ohne-nachweis-nicht-geht) | Ein vertauschter Endschalter fällt nicht erst auf, wenn eine Achse an ihm vorbeifährt |
| **Einrichtbetrieb:** Die allererste Bewegung einer Achse ist ein Schritt von höchstens 1 mm, je Druck einer | Ein Antrieb, der verkehrt herum läuft, zeigt sich nach 1 mm und nicht im Anschlag |
| **Referenz erst nach Nachweis:** An einer Karte sucht eine Achse ihre Referenz erst, wenn sie gezeigt hat, wohin und wie weit sie fährt, und langsam auf jeden ihrer Schalter gefahren ist | Die erste lange Fahrt geht in die richtige Richtung, und der Endschalter am Ende sitzt wirklich dort |
| **Solange jemand in die Maschine fasst,** weil die Inbetriebnahme es verlangt, schaltet niemand ein, auch kein anderes Gerät. Frei wird sie erst, wenn jemand sagt, dass er fertig ist, auch wenn sein Tablet inzwischen schläft | Wer einen Draht abzieht, sieht nicht, dass am Bildschirm jemand drückt |
| **Endschalter** halten jede Fahrt an, auch die Referenzfahrt. Weg vom Schalter geht es danach nur langsam und nur in die andere Richtung | Eine Achse fährt nicht in ihren Anschlag |
| **Drahtbruch:** An Öffnern sieht ein abgerissener Draht aus wie ein ausgelöster Schalter. Wo das Profil etwas anderes vorsieht, muss man es bestätigen | Ein Schutz, der nicht mehr wirkt, bleibt nicht unbemerkt |
| **Drehzahl:** Der Vorschub wartet, bis die Spindel sie erreicht hat, gemeldet oder gerechnet. Fehlt im Programm das `M3`, fragt der Startdialog | Der Fräser fährt nicht mit stehender Spindel ins Teil |
| **Referenz verfällt beim Ausschalten** | Eine von Hand verschobene Achse fährt nicht an die falsche Stelle |
| **Startprüfung:** Ohne sie startet kein Programm | Wege außerhalb des Verfahrwegs und fehlende Werkzeuge sperren den Start. Nach einem vergessenen `G43`, einem unbekannten Werkzeug und einem Start aus der Tiefe fragt sie, soweit das Programm es erkennen lässt. Entscheiden muss ein Mensch |
| **Laufkopie:** Gefahren wird die Fassung, die geprüft wurde | Eine Änderung an der Datei wirkt nicht mitten im Lauf |
| **Probelauf:** Der Echtzeitteil hält Z ganz oben fest, und Spindel und Kühlung bleiben aus. Nichts im Programm kommt daran vorbei | Ob ein Programm an der richtigen Stelle arbeitet, zeigt sich, ohne dass etwas eintaucht |
| **Halten statt Tippen** beim Werkzeugwechsel und bei „Fortsetzen“ | Ein Versehen setzt die Spindel nicht in Gang |
| **Parken vor dem Ausschalten,** wenn es im Profil steht: Z fährt erst dorthin, wo nichts unter ihr liegt | Eine schwere Achse ohne Bremse sinkt nicht ins Teil. Bei Not-Aus und Stromausfall hilft das nicht |
| **Alte Werte verschwinden** nach 2 s | Niemand verlässt sich auf eine eingefrorene Anzeige |
| **Zerbricht die Anzeige selbst,** steht da, dass nur noch der Not-Aus anhält, und sie kommt von selbst wieder | Niemand steht vor einem leeren Bildschirm ohne „Stopp“ |

Einzelheiten: [Freigabekette](../adr/ADR-0024-freigabekette-im-hal.md),
[Zustandsmodell und Stopp-Leiter](../adr/ADR-0025-zustandsmodell-und-kommandos-im-maschinenprozess.md),
[was wann erlaubt ist](../service/zustandsmaschine.md).

## Wenn ein Teil ausfällt

Gemessen im Simulator bei 1500 mm/min:

| Es fällt aus | Die Achsen stehen nach | Weg |
|---|---|---|
| Browser oder Netz, beim gehaltenen Jog | 0,5 s, hinter einer trägen Leitung bis 0,7 s, dazu der Bremsweg | 12 mm |
| Browser oder Netz, im Programm | **gar nicht,** das Programm läuft weiter | – |
| Service | 0,15 s | 2 mm |
| LinuxCNC | 0,25 bis 0,35 s | 5 bis 7,5 mm |
| Maschinenprozess | 0,05 bis 0,25 s | 1 bis 5 mm |

Dass ein Programm ohne Browser weiterläuft, ist Absicht: Ein plötzlicher Halt mitten im Schnitt kann Werkzeug
und Teil zerstören.

## Was die Software nicht sieht

- **Spannmittel und Rohteil.** Eine Bahn durch den Schraubstock fällt in keiner Prüfung auf.
- **Das Werkzeug, das wirklich steckt.** Sie kennt nur die Nummer, die ein Mensch bestätigt hat.
- **Ob die Längen in der Werkzeugtabelle stimmen.** Sie rechnet mit dem, was dort steht.
- **Ob Vorschub und Drehzahl zum Werkstoff passen.**
- **Ob ein Mensch in der Maschine steht.**
- **Ob Z ohne Strom hängen bleibt.** Sicher davor schützt nur eine Bremse oder ein Gewichtsausgleich.
- **Ob jemand nach der Inbetriebnahme umgeklemmt hat.** Danach den Punkt selbst noch einmal prüfen.

Deshalb ein neues Programm in drei Schritten fahren, jedes Mal die Regler für **Vorschub und Eilgang** auf 10 bis 20 %
und eine Hand am Not-Aus. Der Regler für den Vorschub allein bremst `G0` nicht.

1. **Als [Probelauf](programme.md#probelauf).** Z bleibt ganz oben, und man sieht, ob X und Y stimmen.
2. **In der Luft.** Z dort auf 0 setzen, wo die Spitze höher über dem Werkstück steht, als das Programm tief geht, und
   normal starten. So sieht man auch die Tiefe. Danach Z neu einrichten.
3. **Im Werkstück.**

## Zugang: Wer darf die Maschine bewegen?

| | Am Rechner der Maschine | An einem Gerät im Netz |
|---|---|---|
| Darf | bedienen | nur zusehen, auch nicht anhalten |
| Braucht | den Zugangsschlüssel, der Bildschirm der Maschine hat ihn von allein | ein Kennwort, und die Freigabe muss eingerichtet sein |
| Verbindung | bleibt im Rechner | verschlüsselt |

- **Eine Webseite im selben Browser** kann die Maschine nicht bewegen. Der Service nimmt nur Anfragen seiner
  eigenen Seite an.
- **Profile und Programme** können auf dem Rechner nichts ausführen und keine Dateien schreiben.
- **Fünf verschiedene falsche Kennwörter** sperren den Zugang im Netz für eine Minute, danach jedes Mal doppelt
  so lang. Ein Gerät, das schon angemeldet war, kommt danach von selbst wieder hinein. Den Bildschirm der
  Maschine betrifft das nie.

Warum es so gebaut ist, steht in
[ADR-0028](../adr/ADR-0028-rechte-ueber-schluessel-im-netz-nur-beobachten.md).

## Bekannte Grenzen

| Grenze | Wann sie fällt |
|---|---|
| Nichts ist an einer Maschine geprüft | mit den Freigabestufen F2 bis F4, siehe [Inbetriebnahme](inbetriebnahme.md#der-weg-zur-echten-maschine) |
| Die Ansteuerung der Mesa-Karte lief bisher nur mit dem echten Treiber und einer nachgebildeten Karte | mit der Freigabestufe F2 |
| Der Probelauf zeigt nicht, wie tief ein Programm geht, und X und Y fahren dabei wirklich | bleibt so |
| Antasten und Längen messen lief noch nie mit einem echten Taster. Ob seine Kugel rund läuft und wie weit er wirklich nachgibt, weiß die Software nicht | mit der Freigabestufe F3 |
| Die Installation lief bisher nur in virtuellen Maschinen, ohne echte Grafikkarte und ohne Mesa-Karte | mit der Freigabestufe F2 |
| Wer das Konto des Service übernimmt, kann die Maschine bedienen. An den Rechner kommt er nicht | bleibt so |

Was die Prüfung im Dezember 2026 fand und was davon behoben ist, steht im
[Lösungskonzept, Abschnitt 10](../loesungskonzept/loesungskonzept.md#10-rückverfolgung-aller-befunde).
