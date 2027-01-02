# XorianCNC-Wiki

XorianCNC steuert eine CNC-Fräse. Es besteht aus einer neuen Bedienoberfläche und einem Service, der dahinter
arbeitet. Die Bewegung selbst rechnet weiter LinuxCNC, ein ausgereiftes freies Programm.

Dieses Wiki erklärt die Software für Menschen und dient KI-Agenten als Nachschlagewerk.

> [!WARNING]
> **Nur am Simulator benutzen.** An einer echten Maschine ist noch nichts davon geprüft.
> Bitte keine Motoren anschließen. Was bis dahin fehlt, steht unter
> [Inbetriebnahme](inbetriebnahme.md#der-weg-zur-echten-maschine).

![Die Ansicht „Ausführen“ im Simulator](bilder/ausfuehren.png)

## Wo steht was?

| Ich möchte … | Seite |
|---|---|
| XorianCNC zum ersten Mal in Betrieb nehmen | [Inbetriebnahme](inbetriebnahme.md) |
| den Rechner einer Maschine einrichten, aktualisieren oder alles sichern | [Installation](installation.md) |
| an der Oberfläche arbeiten | [Bedienung](bedienung.md) |
| wissen, welchen G-Code ich benutzen kann und was der Startdialog meint | [Programme](programme.md) |
| Nullpunkt und Werkzeuglänge richtig setzen | [Nullpunkte und Werkzeuge](nullpunkte-und-werkzeuge.md) |
| die Maschine selbst messen lassen, wo das Teil liegt und wie lang ein Werkzeug ist | [Antasten](antasten.md) |
| eine Störung verstehen und beheben | [Störungen](stoerungen.md) |
| wissen, was mich schützt und was nicht | [Sicherheit](sicherheit.md) |
| eine eigene Maschine einrichten und an ihr nachweisen, dass alles stimmt | [Eine Maschine einrichten](neue-maschine.md) |
| nachlesen, was die Angaben zu einer Maschine bedeuten | [Maschinenprofil](maschinenprofil.md) |
| verstehen, wie alles zusammenarbeitet | [Aufbau](aufbau.md) |
| ein eigenes Programm anbinden | [Schnittstelle](schnittstelle.md) |
| am Quelltext mitarbeiten | [Entwicklung](entwicklung.md) |
| wissen, wie es zu alldem kam und was noch kommt | [Stand und Geschichte](geschichte.md) |
| eine schnelle Antwort | [Häufige Fragen](haeufige-fragen.md) |

**KI-Agenten** beginnen bei [Für KI-Agenten](fuer-ki-agenten.md).

Begriffe erklärt das [Glossar](../glossar.md).

## Nachschlagen

Diese Seiten entstehen automatisch aus dem Schnittstellen-Vertrag und dem Quelltext. Ein Test prüft bei jeder
Änderung, dass sie stimmen.

| Seite | Inhalt |
|---|---|
| [Kommandos](referenz/kommandos.md) | jedes Kommando mit Parametern, Beispiel und wann es erlaubt ist |
| [Statusfelder](referenz/status.md) | alles, was der Service über die Maschine sagt |
| [Ablehnungen und Meldungen](referenz/ablehnungen-und-meldungen.md) | Ablehnungsgründe, Befunde der Startprüfung, Ereignisse |
| [Maschinenprofil](referenz/maschinenprofil.md) | jedes Feld eines Profils |
| [Entscheidungen](referenz/entscheidungen.md) | alle Architekturentscheidungen mit Stand |

## Welche Quelle gilt?

Widersprechen sich zwei Stellen, gilt die obere:

1. [`AGENTS.md`](../../AGENTS.md): Regeln für alle, die am Projekt arbeiten
2. [`docs/adr/`](referenz/entscheidungen.md): Entscheidungen mit Begründung
3. [`docs/api/`](../api/README.md): der Schnittstellen-Vertrag
4. die übrigen Anleitungen unter `docs/service/` und `docs/ui/`
5. dieses Wiki

Das Wiki fasst zusammen und verweist. Wer etwas ändert, das hier beschrieben ist, ändert die Seite mit. Texte
der Oberfläche stehen hier fett und in Anführungszeichen, zum Beispiel **„Referenzfahrt starten“**. Ein Test
vergleicht sie mit der Sprachdatei, denn eine Anleitung mit falschen Knöpfen hilft niemandem.
