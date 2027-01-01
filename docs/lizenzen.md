# Lizenzen und Laufzeitabhängigkeiten

XorianCNC steht unter GPL-2.0-or-later, siehe ADR-0022. Der vollständige Text
steht in [`LICENSE`](../LICENSE). Die folgende Übersicht ersetzt nicht die
jeweiligen Lizenztexte und Copyright-Hinweise der Distributionen.

| Bestandteil | Zweck | Lizenz |
|---|---|---|
| LinuxCNC | Echtzeitkern, Python-Schnittstelle, HAL und HostMot2 | GPL-2.0-only |
| Python | Service-Laufzeit und Standardbibliothek | PSF-2.0 |
| aiohttp | HTTP- und WebSocket-Server | Apache-2.0 |
| jsonschema, referencing | JSON-Schema-Prüfung | MIT |
| tomlkit | Einzelne Werte im Maschinenprofil ändern, ohne seine Kommentare zu verlieren | MIT |
| websockets | Diagnoseprogramme unter `tools/`, Tests des Vertrags | BSD-3-Clause |
| pymodbus, pyserial | rein lesende Modbus-RTU-Telemetrie | BSD-3-Clause |
| OpenSSL | Verschlüsselung und Zertifikat für das Zusehen im Netz, aus der Distribution | Apache-2.0 |
| React, React DOM, Three.js | Web-Oberfläche und Vorschau | MIT |
| Barlow Semi Condensed | Schrift der Oberfläche, liegt samt Lizenztext unter `ui/src/styles/fonts/` | OFL-1.1 |

Build- und Testwerkzeuge (Vite, TypeScript, Vitest, Playwright, ESLint, Prettier,
pytest und Ruff) sind keine Laufzeitbestandteile des ausgelieferten
Machine-Service. Ihre Lizenzhinweise stehen in den Paketmetadaten, in ADR-0008,
ADR-0012 und ADR-0035.

**Offen vor jeder Weitergabe des Gesamtsystems:** aiohttp steht unter Apache-2.0.
Das gilt als vereinbar mit der GPL ab Version 3, nicht mit Version 2. LinuxCNC
wird nur unter Version 2 weitergegeben. Beide laufen in getrennten Prozessen: Der
Service spricht mit dem Maschinenprozess über einen Socket. Ob das genügt, muss
jemand Rechtskundiges klären, bevor XorianCNC zusammen mit LinuxCNC auf einem
fertigen Rechner oder als Abbild weitergegeben wird (B-65).
