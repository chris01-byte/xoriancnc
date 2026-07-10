# ADR-0008: Python-Laufzeitabhängigkeiten des Machine-Service

- Status: angenommen
- Datum: 2026-07-10

## Kontext

Meilenstein 1 benötigt eine Schema-Validierung nach JSON Schema Draft 2020-12
und einen WebSocket-Server. Die Python-Standardbibliothek enthält für beides
keine vollständige, interoperable Implementierung.

## Entscheidung

`xoriand` verwendet die folgenden Laufzeitabhängigkeiten:

| Paket | Zweck | Lizenz |
|---|---|---|
| `jsonschema` | Validiert Maschinenprofile und Service-Ausgaben gegen den API-Vertrag (Draft 2020-12). | MIT |
| `referencing` | Löst die lokalen Schema-Referenzen nach Draft 2020-12 ohne den veralteten `RefResolver` auf. | MIT |
| `websockets` | Stellt den JSON-Status-Stream über WebSocket bereit. | BSD-3-Clause |

`tomllib` stammt ab Python 3.11 aus der Standardbibliothek und benötigt keine
zusätzliche Abhängigkeit.

## Konsequenzen

Die Versionen werden im `service/pyproject.toml` begrenzt. Die Abhängigkeiten
bleiben auf den Machine-Service beschränkt; die UI erhält weiterhin nur den
definierten WebSocket/JSON-Vertrag.
