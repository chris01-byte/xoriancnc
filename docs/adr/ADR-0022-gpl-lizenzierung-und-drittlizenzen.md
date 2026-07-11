# ADR-0022: GPL-Lizenzierung und Drittlizenzen

**Status:** angenommen

**Datum:** 2026-07-11

## Kontext

XorianCNC bindet den LinuxCNC-Kern über dessen Python-Schnittstelle ein.
LinuxCNC steht unter GPLv2; eine Weitergabe des verbundenen Gesamtsystems muss
deren Copyleft-Bedingungen berücksichtigen.

## Entscheidung

Das Repository wird unter **GNU GPL v2.0 or later** veröffentlicht. Damit ist
die GPLv2-Bindung der LinuxCNC-Anbindung erfüllt, während spätere kompatible
GPL-Versionen zulässig bleiben. `LICENSE` enthält die eindeutige
GPL-2.0-or-later-Erklärung und den Verweis auf den kanonischen GPLv2-Text;
einer Binärweitergabe liegt die vollständige GPL entsprechend bei.
`docs/lizenzen.md` fasst die Laufzeitabhängigkeiten und ihre Lizenzhinweise
zusammen; dort stehen keine Lizenztexte Dritter doppelt im Repository.

## Konsequenzen

- Jede weitergegebene, geänderte XorianCNC-Version bleibt unter GPL-kompatiblen
  Bedingungen quelloffen.
- Neue Laufzeitabhängigkeiten müssen vor Aufnahme in ADR und Lizenzübersicht
  geprüft werden.
