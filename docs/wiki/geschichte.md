# Stand und Geschichte

*[Zur Startseite des Wikis](README.md)*

- [Wo das Projekt steht](#wo-das-projekt-steht)
- [Wie es dazu kam](#wie-es-dazu-kam)
- [Die Pakete](#die-pakete)
- [Wie gearbeitet wird](#wie-gearbeitet-wird)
- [Weiterlesen](#weiterlesen)

## Wo das Projekt steht

**Stand 2. Januar 2027:** Alles läuft mit LinuxCNC 2.9.4 im Simulator, die Ansteuerung der Mesa-Karten mit einer
nachgebildeten Karte. An einer Maschine ist nichts geprüft. Die Freigabestufe F1 (Simulator) kann der Betreiber
abnehmen. F2 (Elektrik, Motoren stromlos) braucht jetzt eine echte Karte, danach folgt F3 (Achsen ohne Werkzeug). Für
beide ist die Software fertig. Siehe [Inbetriebnahme](inbetriebnahme.md#der-weg-zur-echten-maschine).

## Wie es dazu kam

| Wann | Was |
|---|---|
| Juli 2026 | Idee: den ausgereiften Kern von LinuxCNC behalten und alles darüber neu bauen. Zwölf Meilensteine entstehen mit KI-Agenten |
| 23.12.2026 | Eine externe Prüfung findet [65 Mängel](../../audit/2026-12-23/pruefbericht.md), davon 22 der höchsten Stufe. Der Service startet nicht einmal mit echtem LinuxCNC |
| 23.12.2026 | Das [Lösungskonzept](../loesungskonzept/loesungskonzept.md) ordnet die Abhilfe in Pakete |
| seit 23.12.2026 | Umbau, Paket für Paket. Dabei fallen weitere Fehler auf, auch in LinuxCNC selbst |
| 25.12.2026 | Das Repository wird öffentlich, die Oberfläche bekommt ihr heutiges Aussehen |
| 29.12.2026 | Die Software soll zu keiner bestimmten Maschine gehören: Karte, Schalter und Spindel sind Einstellungen im Profil |
| 02.01.2027 | Eine neue Fräse lässt sich am Bildschirm einrichten, ohne eine Datei zu schreiben. Ein Test tut das von Anfang bis Ende, an einer nachgebildeten Maschine mit falsch angeschlossenen Drähten |

**Warum so viele Mängel?** Die ersten Tests liefen gegen Attrappen, nicht gegen echtes LinuxCNC. Was dort grün
war, fuhr in Wirklichkeit anders. Seitdem beweist jede wichtige Zusage ein Test am echten LinuxCNC.

## Die Pakete

| Paket | Inhalt | Stand |
|---|---|---|
| LP-0 | Gefährliche Funktionen sperren | fertig |
| LP-1 | Tests und automatische Prüfung | fertig |
| LP-2 | Start, Überwachung, Freigabekette | fertig |
| LP-3 | Zustand, Kommandos, Totmann, Stopp | fertig |
| LP-4 | Vorschau, Laufkopie, Startprüfung | fertig |
| LP-5 | Status, Meldungen, Alter der Werte | fertig |
| LP-6 | Werkzeugwechsel | fertig |
| LP-7 | Bildschirm und Bedienung | fertig |
| LP-8 | IT-Sicherheit | fertig |
| LP-9 | Mesa-Karten, neues Maschinenprofil | fertig |
| LP-10 | Nullpunkte, Werkzeuge, Profilstände | fertig |
| LP-11 | Antasten und Werkzeuglänge | fertig |
| LP-12 | Probelauf und „Sicher anfahren“ | fertig |
| LP-13 | Einrichtbetrieb, Inbetriebnahme mit Nachweis, Parken | fertig |
| LP-14 | Editor und Expertenmodus | fertig |
| LP-15 | Installation, Bildschirm der Maschine, Update mit Rückweg, Sicherung | fertig |
| LP-16 | KI-Agenten bereiten Aufträge vor | geplant |
| LP-17 | Zwei Motoren an einer Achse (Portalfräsen) | geplant |
| LP-18 | Glasmaßstäbe an den Achsen | geplant |

Einzelheiten, Reihenfolge und Entscheidungen:
[Umsetzungsplan](../loesungskonzept/loesungskonzept.md#7-umsetzungsplan).

## Wie gearbeitet wird

KI-Agenten schreiben Code, Tests und Doku. Der Betreiber entscheidet, was gebaut wird, und nimmt jede Stufe
selbst ab. Nach jedem Paket prüfen andere Agenten nach, die nicht daran mitgeschrieben haben. Auf den
Hauptstand kommt nichts ohne einen Menschen.

## Weiterlesen

- [Prüfbericht](../../audit/2026-12-23/pruefbericht.md): alle Mängel mit Beleg
- [Lösungskonzept](../loesungskonzept/loesungskonzept.md): Plan, Entscheidungen, Stand jedes Befunds
- [Entscheidungen](referenz/entscheidungen.md): warum etwas so gebaut ist
- [Projektbericht](../projektbericht.md) vom Juli 2026, als Zeitdokument
