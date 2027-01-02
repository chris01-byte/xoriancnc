# ADR-0043: „Parken und ausschalten“ als Einstellung im Profil

- Status: angenommen
- Datum: 2027-01-01
- Beziehungen: entscheidet E7 des Lösungskonzepts, ergänzt ADR-0025 (Kommandos) und ADR-0029 (Profil), baut auf
  ADR-0027 (Maschinennull liegt oben) auf

## Kontext

Ohne Strom hält ein Schrittmotor nichts fest. Eine schwere Z-Achse ohne Bremse und ohne Gewichtsausgleich sinkt dann
ab, und das Werkzeug trifft, was darunter liegt. Ob das so ist, hängt an der Maschine. Verhindern kann es nur ihre
Mechanik, die Software kann aber vor dem Ausschalten dorthin fahren, wo es nichts ausmacht (E7).

Der Betreiber hat am 01.01.2027 entschieden: Das kommt, und zwar als Einstellung für jede Fräse.

## Entscheidung

**Zwei Angaben im Profil, beide freiwillig:**

```toml
[axes.z]
holds_without_power = false # Ohne Strom sinkt Z ab.

[parking]
x_mm = 380.0       # Stelle auf dem Tisch. Ohne sie bleiben X und Y, wo sie sind.
y_mm = 20.0
z_mm = -95.0       # Höhe der leeren Spindel, in Maschinenkoordinaten
max_tool_mm = 0.0  # So lang darf ein Werkzeug dabei höchstens sein
```

**`machine.park_and_disable`** fährt Z ganz nach oben, dann X und Y zur Stelle, dann Z langsam hinunter, und schaltet erst
aus, wenn alles steht. Ohne den Abschnitt `parking` gibt es das Kommando nicht.

**Das Werkzeug zählt mit.** SAFETY: Die Höhe gilt für die leere Spindel, und ein langes Werkzeug träfe zuerst auf. Die
Steuerung lehnt ab, bevor sie losfährt,

- wenn es länger ist als `max_tool_mm`, und bei 0 jedes,
- wenn in der Werkzeugtabelle keine Länge steht. 0 mm heißt: Niemand hat es gemessen, und nicht, dass es kurz ist,
- wenn niemand gesagt hat, was steckt.

Verglichen wird mit der Länge aus der Werkzeugtabelle. Das stimmt nur, wenn sie ab der Nase der leeren Spindel gemessen
ist. Woran jemand misst, weiß die Steuerung nicht. Deshalb ist `max_tool_mm` über 0 an einer Karte zu bestätigen.

**Ein Regler auf 0 % hält es auf, bevor es beginnt.** SAFETY: Sonst stünde Z irgendwo auf halbem Weg und führe hinab,
sobald jemand den Regler wieder aufdreht.

**Die Spindel steht, bevor Z hinabfährt.** Die Steuerung schaltet sie zuerst aus und wartet vor dem letzten Stück die
Hochlaufzeit aus dem Profil ab (`spindle.spinup_s`). Eine eigene Zeit zum Auslaufen kennt es nicht. Braucht sie dafür
länger, gehört die längere der beiden Zeiten ins Profil.

**Gelingt es nicht ganz, bleibt die Maschine an,** und eine Meldung sagt, warum. Auch „Stopp“ hält nur an. Auf halbem Weg
auszuschalten wäre genau das, was das Parken verhindern soll.

**„Maschine ausschalten“ bleibt davon getrennt** und schaltet immer sofort ab, ebenso der Not-Aus. Ein Knopf, der erst
noch fährt, wenn es eilt, wäre gefährlich.

**`holds_without_power`** macht aus einer Vermutung eine Angabe. Bisher warnte die Prüfung nur, wenn der Antrieb von Z eine
Freigabe hat. Jetzt gilt: `true` heißt, jemand hat es gemessen, und die Warnung entfällt. Bei `false` steht sie immer
da und nennt das Parken. Die Inbetriebnahme misst es und trägt es ein (ADR-0042).

## Was das nicht kann

- **Bei Not-Aus, Stromausfall und jeder Störung hilft es nicht.** Da bleibt Z, wo es ist, und sinkt ab. Davor schützt nur
  eine Bremse, ein Gewichtsausgleich oder eine Stütze.
- **Es weiß nicht, was auf dem Tisch steht.** Der Dialog sagt, wohin gefahren wird, und der Bediener sieht nach.

## Verworfen

- **Immer parken, wenn jemand ausschaltet.** Siehe oben: Ausschalten muss sofort wirken.
- **Die Parkstelle aus dem letzten Programm ableiten.** Wo etwas frei ist, weiß nur der Mensch.
- **Die Werkzeuglänge herausrechnen und höher parken.** Dann hinge Z genau dort, wo es nicht aufliegt, und sänke ab.
