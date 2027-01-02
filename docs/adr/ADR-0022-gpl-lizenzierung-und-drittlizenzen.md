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
GPL-Versionen zulässig bleiben. `LICENSE` enthält den vollständigen Text der
GPLv2, die Erklärung „or later" und das eigene Copyright stehen im README. Bis
zum 25.12.2026 stand in `LICENSE` nur ein Verweis auf den Text. Seit das
Repository öffentlich ist, muss er selbst dabei sein (§ 1 der GPLv2).
`docs/lizenzen.md` fasst die Laufzeitabhängigkeiten und ihre Lizenzhinweise
zusammen; dort stehen keine Lizenztexte Dritter doppelt im Repository.

## Konsequenzen

- Jede weitergegebene, geänderte XorianCNC-Version bleibt unter GPL-kompatiblen
  Bedingungen quelloffen.
- Neue Laufzeitabhängigkeiten müssen vor Aufnahme in ADR und Lizenzübersicht
  geprüft werden.
