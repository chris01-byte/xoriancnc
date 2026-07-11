# Lizenzen und Laufzeitabhängigkeiten

XorianCNC steht unter [GPL-2.0-or-later](../LICENSE), siehe ADR-0022. Die
folgende Übersicht ersetzt nicht die jeweiligen Lizenztexte und
Copyright-Hinweise der Distributionen.

| Bestandteil | Zweck | Lizenz |
|---|---|---|
| LinuxCNC | Echtzeitkern, Python-Schnittstelle, HAL und HostMot2 | GPL-2.0-only |
| Python | Service-Laufzeit und Standardbibliothek | PSF-2.0 |
| aiohttp | HTTP- und WebSocket-Server | Apache-2.0 |
| jsonschema, referencing | JSON-Schema-Prüfung | MIT |
| websockets | Test-Client für den WebSocket-Vertrag | BSD-3-Clause |
| pymodbus, pyserial | rein lesende Modbus-RTU-Telemetrie | BSD-3-Clause |
| React, React DOM, Three.js | Web-Oberfläche und Vorschau | MIT |

Build- und Testwerkzeuge (Vite, TypeScript, Vitest, ESLint, Prettier, pytest
und Ruff) sind keine Laufzeitbestandteile des ausgelieferten Machine-Service.
Ihre Lizenzhinweise stehen in den Paketmetadaten und ADR-0012 beziehungsweise
ADR-0008.
