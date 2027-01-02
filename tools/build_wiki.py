#!/usr/bin/env python3
"""Erzeuge die Nachschlageseiten des Wikis aus Vertrag, Regeln und Texten der Oberfläche.

    python3 tools/build_wiki.py           # schreibt docs/wiki/referenz/
    python3 tools/build_wiki.py --check   # nennt nur, was veraltet ist

Abgeschriebene Tabellen veralten. Diese hier entstehen aus denselben Quellen, die auch Service und
Oberfläche benutzen, und ``service/tests/test_wiki.py`` vergleicht sie bei jedem Pull Request.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

REPOSITORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY / "service" / "src"))

from core.state_machine import (  # noqa: E402
    ANSWERED_BY_THE_SERVICE,
    COMMAND_RULES,
    KEEPS_THE_CHECK_VALID,
    STOPPING_ACTIONS,
)

Schema = Mapping[str, Any]


class Field(NamedTuple):
    """Ein Feld aus dem Vertrag, so wie es in einer Tabelle steht."""

    path: str
    values: str
    required: bool
    text: str


FOLDER = Path("docs/wiki/referenz")
NOTHING = "\N{EN DASH}"
# Solche kleinen Bausteine kommen im Profil oft vor. Sie werden einmal erklärt.
BUILDING_BLOCKS = {
    "input_signal": "Eingang",
    "modbus_register": "Register",
}
# Was eine Aktion braucht, damit das Beispiel zum Vertrag passt.
EXAMPLES: Mapping[str, Mapping[str, object]] = {
    "axis.home": {"axis": "all"},
    "axis.leave_limit": {"axis": "x", "direction": "plus"},
    "jog.start": {"axis": "x", "direction": "plus", "velocity_mm_min": 300},
    "jog.renew": {"axis": "x"},
    "jog.stop": {"axis": "x"},
    "jog.increment": {"axis": "z", "direction": "minus", "distance_mm": 0.1, "velocity_mm_min": 60},
    "setup.step": {"axis": "x", "direction": "plus", "distance_mm": 0.1},
    "spindle.try": {"direction": "cw", "rpm": 6000},
    "wcs.set_active": {"wcs": "g54"},
    "wcs.zero_axis": {"axis": "x", "wcs": "g54", "position_mm": 0},
    "wcs.take_back": {"change": 17},
    "mdi.execute": {"line": "G0 X10 Y20"},
    "override.set": {"target": "feed", "value": 80},
    "program.load": {"name": "nut.ngc"},
    "program.set_single_block": {"enabled": True},
    "program.check": {"mode": "normal"},
    "program.forget_parts": {
        "check_id": "<aus program.check>",
        "parts": [{"program": "halter.ngc", "wcs": "g54"}],
    },
    "program.start": {"check_id": "<aus program.check>", "mode": "normal", "confirmed": []},
    "tool.table.update": {
        "tools": [
            {
                "tool": 1,
                "pocket": 1,
                "type": "end_mill",
                "length_mm": 45.2,
                "diameter_mm": 6.0,
                "comment": "Schaftfräser",
            }
        ],
        "based_on": "0f3c5a7e9b1d2f4a6c8e0b2d4f6a8c0e1d3b5f7a9c2e4d6f8b0a1c3e5d7f9b2a",
    },
    "tool.set_in_spindle": {"tool": 3},
    "tool.length_reference.set": {"tool": 0},
    "tool_change.confirm": {"event_id": "<aus pending>", "tool": 1},
    "probe.edge": {"axis": "x", "direction": "plus"},
    "probe.corner_outside": {"x_direction": "plus", "y_direction": "plus", "distance_mm": 10},
    "probe.corner_inside": {"x_direction": "plus", "y_direction": "plus"},
    "probe.tool_length": {"tool": 1},
    "probe.calibrate_tip": {"diameter_mm": 30},
    "probe.calibrate_toolsetter": {"tool": 1},
    "probe.apply": {"result_id": "<aus probing.result>", "wcs": "g54", "position_mm": {"x": 0}},
    "commissioning.begin": {"page": "switches", "by": "AB"},
    "commissioning.answer": {"proof": "direction.x", "answer": "as_shown"},
    "commissioning.skip": {"proof": "fault.x", "by": "AB", "reason": "Kein Testknopf am Antrieb"},
    "commissioning.discard": {"proof": "switch.x.min"},
}
# Aktionen, deren Antwort in ``data`` etwas mitbringt: Datei und Baustein des Vertrags.
ANSWERS: Mapping[str, tuple[str, str]] = {
    "program.check": ("program.schema.json", "program_check"),
    "tool.table.get": ("tool.schema.json", "tool_table"),
    "tool.table.update": ("tool.schema.json", "tool_table"),
    "tool.length_from_position": ("tool.schema.json", "length_from_position"),
    "wcs.history.get": ("zero.schema.json", "zero_history"),
    "commissioning.get": ("commissioning.schema.json", "document"),
}


_COMMISSIONING = tuple(
    f"commissioning.{name}" for name in ("get", "answer", "skip", "discard", "end")
)


class Contract:
    """Liest die Schemata unter ``docs/api`` und folgt ihren Verweisen."""

    def __init__(self, root: Path) -> None:
        self._documents: dict[str, Schema] = {
            path.name: json.loads(path.read_text("utf-8"))
            for path in sorted((root / "docs" / "api").glob("*.schema.json"))
        }

    def document(self, name: str) -> Schema:
        """Gib ein Schema als Ganzes zurück."""
        return self._documents[name]

    def resolve(self, schema: Schema, home: str) -> tuple[Schema, str, str]:
        """Folge einem Verweis. Heraus kommen Schema, Datei und Name des Bausteins."""
        reference = schema.get("$ref")
        if reference is None:
            return schema, home, ""
        file, _, pointer = str(reference).partition("#")
        file = file or home
        target: Any = self._documents[file]
        for part in pointer.strip("/").split("/"):
            target = target[part]
        resolved, file, name = self.resolve(target, file)
        own = {key: value for key, value in schema.items() if key != "$ref"}
        return {**resolved, **own}, file, name or pointer.rpartition("/")[2]


def render(root: Path = REPOSITORY) -> dict[Path, str]:
    """Baue alle Seiten. Die Schlüssel sind Pfade ab der Wurzel des Repositorys."""
    contract = Contract(root)
    pages = {
        "kommandos.md": _commands(contract, root),
        "status.md": _status(contract),
        "maschinenprofil.md": _profile(contract),
        "ablehnungen-und-meldungen.md": _reasons(contract, root),
        "entscheidungen.md": _decisions(root),
    }
    return {FOLDER / name: text for name, text in pages.items()}


# ---- Kommandos -----------------------------------------------------------------------------------


def _commands(contract: Contract, root: Path) -> str:
    file = "command.schema.json"
    definitions = contract.document(file)["$defs"]
    rules = root / "docs/service/zustandsmaschine.md"
    effects = _table_after(rules, "## Was die Kommandos bewirken")
    lines = [
        *_head("Kommandos", "docs/api/command.schema.json, service/src/core/state_machine.py"),
        "Jedes Kommando geht als JSON über die WebSocket-Verbindung an den Service und bekommt",
        "eine Antwort mit derselben `id`. Vorher ist eine Anmeldung nötig, siehe",
        "[Schnittstelle](../schnittstelle.md). Namen für das, was die Maschine tut (`activity`),",
        "stehen in [Status](status.md#activity), Gründe für eine Ablehnung in",
        "[Ablehnungen und Meldungen](ablehnungen-und-meldungen.md).",
        "",
        "SAFETY: Ein Programm, das Kommandos schickt, bewegt eine echte Maschine. Nur am Simulator",
        "ausprobieren.",
        "",
        "| Kommando | Erlaubt bei | referenziert | Programm geladen | Startprüfung danach |",
        "|---|---|---|---|---|",
    ]
    actions = definitions["request"]["properties"]["action"]["enum"]
    for action in actions:
        lines.append(f"| [`{action}`](#{_anchor(action)}) | {' | '.join(_rule(action))} |")
    lines += [
        "",
        "„Verfällt“ heißt: `program.start` braucht danach eine neue `program.check`.",
    ]
    for action in actions:
        name = "params.empty" if f"params.{action}" not in definitions else f"params.{action}"
        effect = effects.get(action)
        lines += ["", f"## `{action}`", ""]
        if effect is not None:
            lines += [f"{effect[0]}.", "", f"Angenommen heißt: {effect[1]}.", ""]
        if description := definitions[name].get("description"):
            lines += [str(description), ""]
        lines += _table("Parameter", _fields(contract, definitions[name], file))
        example = {
            "v": 1,
            "type": "command",
            "id": "<zufällig>",
            "action": action,
            "params": EXAMPLES.get(action, {}),
        }
        lines += ["```json", json.dumps(example, ensure_ascii=False), "```"]
        if action in ANSWERS:
            home, block = ANSWERS[action]
            answer = contract.document(home)["$defs"][block]
            lines += ["", "Die Antwort trägt in `data`:", ""]
            lines += _table("Feld", _fields(contract, answer, home), needed=False)
    return _text(lines)


def _table(title: str, fields: Iterator[Field], needed: bool = True) -> list[str]:
    """Baue eine Tabelle, mit einer Spalte für die Pflicht, wo jemand die Felder selbst schreibt."""
    rows = _merged(fields)
    if not rows:
        return []
    if not needed:
        lines = [f"| {title} | Werte | Bedeutung |", "|---|---|---|"]
        return [*lines, *(f"| `{row.path}` | {row.values} | {row.text} |" for row in rows), ""]
    lines = [f"| {title} | Werte | Pflicht | Bedeutung |", "|---|---|---|---|"]
    for row in rows:
        lines.append(
            f"| `{row.path}` | {row.values} | {'ja' if row.required else 'nein'} | {row.text} |"
        )
    return [*lines, ""]


def _merged(fields: Iterator[Field]) -> list[Field]:
    """Fasse Zeilen zusammen, die dasselbe Feld in verschiedenen Formen beschreiben."""
    rows: dict[str, Field] = {}
    for field in fields:
        known = rows.get(field.path)
        if known is None:
            rows[field.path] = field
        elif field.values not in known.values.split(" oder "):
            rows[field.path] = known._replace(values=f"{known.values} oder {field.values}")
    return list(rows.values())


def _rule(action: str) -> tuple[str, str, str, str]:
    special = {
        "control.restart": "`failed`",
        "tool.table.get": "immer",
        "wcs.history.get": "immer",
        # An der Maschine ändern sie nichts.
        **dict.fromkeys(_COMMISSIONING, "immer"),
        "commissioning.begin": "immer, solange die Steuerung bereit ist",
    }
    rule = COMMAND_RULES.get(action)
    if rule is None:
        keeps = "verfällt" if action == "control.restart" else "gilt weiter"
        return special[action], "nein", "nein", keeps
    if action in STOPPING_ACTIONS or action == "machine.enable":
        allowed = "immer, solange die Steuerung bereit ist"
    elif action == "override.set":
        allowed = "immer, wenn die Maschine eingeschaltet ist"
    else:
        allowed = ", ".join(f"`{name}`" for name in sorted(rule.allowed))
    keeps_it = KEEPS_THE_CHECK_VALID | ANSWERED_BY_THE_SERVICE
    keeps = "gilt weiter" if action in keeps_it else "verfällt"
    if action == "program.check":
        keeps = "gilt neu"
    return (
        allowed,
        "ja" if rule.requires_homed else "nein",
        "ja" if rule.requires_program else "nein",
        keeps,
    )


# ---- Status --------------------------------------------------------------------------------------


def _status(contract: Contract) -> str:
    file = "status.schema.json"
    data = contract.document(file)["$defs"]["status_data"]
    lines = [
        *_head("Statusfelder", "docs/api/status.schema.json"),
        "Der Service schickt nach der Anmeldung zuerst alle Felder (`full: true`), danach nur",
        "noch, was sich geändert hat. Felder, die gerade nicht lesbar sind, fehlen und stehen in",
        "`invalid`. Die Regeln dazu stehen unter",
        "[Schnittstelle](../schnittstelle.md#den-status-lesen).",
    ]
    for name, schema in data["properties"].items():
        resolved, home, _ = contract.resolve(schema, file)
        lines += ["", f"## `{name}`", ""]
        if description := resolved.get("description"):
            lines += [_linked(str(description)), ""]
        _, *below = _fields(contract, {"properties": {name: resolved}}, home)
        lines += _table("Feld", iter(below), needed=False) or [
            f"Werte: {_values(contract, resolved, home)}"
        ]
    return _text(lines)


# ---- Maschinenprofil -----------------------------------------------------------------------------


def _profile(contract: Contract) -> str:
    file = "profile.schema.json"
    document = contract.document(file)
    lines = [
        *_head("Felder im Maschinenprofil", "docs/api/profile.schema.json"),
        "Ein Profil ist eine TOML-Datei. Wie man eines anlegt, steht in",
        "[Maschinenprofil](../maschinenprofil.md). Diese Seite nennt jedes Feld.",
        "",
        "Für `[axes.y]` und `[axes.z]` gilt dasselbe wie für `[axes.x]`, bei Z kommt eine Regel",
        f"dazu: {document['$defs']['axes']['properties']['z']['description']}",
        "",
    ]
    lines += _profile_section(contract, document, file, "", 2)
    lines += ["", "## Bausteine", ""]
    for name, title in BUILDING_BLOCKS.items():
        block = document["$defs"][name]
        lines += [f"### {title}", "", str(block["description"]), ""]
        lines += _table("Feld", _fields(contract, block, file))
    return _text(lines)


def _profile_section(
    contract: Contract, schema: Schema, file: str, path: str, level: int
) -> list[str]:
    """Beschreibe einen TOML-Abschnitt und darunter die Abschnitte, die in ihm liegen."""
    required = set(schema.get("required", ()))
    rows, sections = [], []
    for name, raw in schema.get("properties", {}).items():
        below, home, block = contract.resolve(raw, file)
        inner = f"{path}.{name}" if path else name
        if inner in {"axes.y", "axes.z"}:
            continue
        need = "ja" if name in required else "nein"
        variants = below.get("oneOf", [])
        if variants:
            for variant in variants:
                chosen, chosen_home, _ = contract.resolve(variant, home)
                kind = chosen["properties"]["type"]["const"]
                heading = f'`[{inner}]` mit `type = "{kind}"`'
                sections.append((heading, need, chosen, chosen_home, inner))
        elif below.get("properties") and block not in BUILDING_BLOCKS:
            sections.append((f"`[{inner}]`", need, below, home, inner))
        else:
            kind = (
                f"[{BUILDING_BLOCKS[block]}](#{BUILDING_BLOCKS[block].lower()})"
                if block in BUILDING_BLOCKS
                else _values(contract, below, home)
            )
            rows.append(f"| `{name}` | {kind} | {need} | {_linked(below.get('description', ''))} |")
    lines: list[str] = []
    if rows:
        lines += ["| Feld | Werte | Pflicht | Bedeutung |", "|---|---|---|---|", *rows]
    for heading, need, below, home, inner in sections:
        lines += ["", f"{'#' * min(level, 4)} {heading}", ""]
        said = "Veraltet." if below.get("deprecated") else f"Pflicht: {need}."
        lines += [" ".join([said, _linked(str(below.get("description", "")))]).strip(), ""]
        lines += _profile_section(contract, below, home, inner, level + 1)
    return lines


# ---- Ablehnungen, Befunde, Ereignisse ------------------------------------------------------------


def _reasons(contract: Contract, root: Path) -> str:
    common = contract.document("common.schema.json")["$defs"]["rejection_reason"]
    finding = contract.document("program.schema.json")["$defs"]["finding_code"]
    events = contract.document("event.schema.json")["properties"]["name"]
    shown = _interface_texts(root, "commandReasons")
    meanings = _meanings(common["description"])
    lines = [
        *_head(
            "Ablehnungen, Befunde und Ereignisse",
            "docs/api/{common,program,event}.schema.json, ui/src/i18n/de.ts",
        ),
        "## Gründe einer Ablehnung",
        "",
        "Lehnt der Service ein Kommando ab, nennt er in `reason` einen dieser Gründe. `message`",
        "sagt es genauer, oft mit der Meldung von LinuxCNC.",
        "",
        "| `reason` | Was die Oberfläche zeigt | Genauer |",
        "|---|---|---|",
    ]
    lines += [
        f"| `{reason}` | {shown.get(reason, NOTHING)} | {meanings.get(reason, '')} |"
        for reason in common["enum"]
    ]
    lines += [
        "",
        "## Befunde der Startprüfung",
        "",
        "Was zu tun ist, steht in [Programme](../programme.md#der-startdialog).",
        "",
        "| `code` | Bedeutung |",
        "|---|---|",
    ]
    found = _meanings(finding["description"])
    lines += [f"| `{code}` | {found.get(code, '')} |" for code in finding["enum"]]
    lines += [
        "",
        "## Ereignisse",
        "",
        "Ein Ereignis sagt, was geschehen ist. Was gerade gilt, steht im [Status](status.md).",
        "",
        "| `name` | Bedeutung |",
        "|---|---|",
    ]
    said = _meanings(events["description"])
    lines += [f"| `{name}` | {said.get(name, '')} |" for name in events["enum"]]
    return _text(lines)


def _meanings(description: str) -> dict[str, str]:
    """Zerlege „name = Bedeutung; name = Bedeutung“, so wie der Vertrag Aufzählungen erklärt."""
    parts = re.split(r"(?:^|[;.]\s+)(?=[a-z_]+ = )", description)
    pairs = (part.split(" = ", 1) for part in parts if " = " in part)
    return {name.strip(): text.strip().rstrip(".") for name, text in pairs}


def _interface_texts(root: Path, block: str) -> dict[str, str]:
    """Lies die Texte eines Abschnitts aus der Sprachdatei der Oberfläche."""
    source = (root / "ui/src/i18n/de.ts").read_text("utf-8")
    start = re.search(rf"^  {block}: \{{$", source, re.MULTILINE)
    if start is None:
        raise ValueError(f"de.ts has no block {block!r}.")
    text = source[start.end() : source.index("\n  },", start.end())]
    return {
        name: value.replace("\\'", "'")
        for name, value in re.findall(r"^\s+(\w+):\s*'((?:[^'\\]|\\.)*)'", text, re.MULTILINE)
    }


# ---- Entscheidungen ------------------------------------------------------------------------------


def _decisions(root: Path) -> str:
    lines = [
        *_head("Architekturentscheidungen", "docs/adr/"),
        "Jede Entscheidung steht mit Grund und verworfenen Wegen in einer eigenen Datei (ADR). Bei",
        "„abgelöst“ gilt die genannte neuere.",
        "",
        "| Nr. | Entscheidung | Datum | Stand |",
        "|---|---|---|---|",
    ]
    for path in sorted((root / "docs/adr").glob("ADR-*.md")):
        text = path.read_text("utf-8")
        title = re.match(r"# ADR-(\d+): (.+)", text)
        status = re.search(r"\*{0,2}Status:\*{0,2}\s*(.+(?:\n(?![-*\n#]).+)*)", text)
        date = re.search(r"Datum:\*{0,2}\s*(\S+)", text)
        if title is None or status is None or date is None:
            raise ValueError(f"{path.name} has no title, status or date.")
        said = re.sub(r"\s+", " ", status.group(1)).strip()
        name = f"[{title.group(2)}](../../adr/{path.name})"
        lines.append(
            f"| {title.group(1)} | {name} | {date.group(1)} | {_moved(said, path, root)} |"
        )
    return _text(lines)


def _moved(text: str, page: Path, root: Path) -> str:
    """Schreibe die Verweise einer Seite so um, dass sie auch aus diesem Ordner stimmen."""

    def from_here(link: re.Match[str]) -> str:
        target = (page.parent / link.group(1)).resolve()
        return "](" + os.path.relpath(target, (root / FOLDER).resolve()).replace(os.sep, "/")

    return re.sub(r"\]\((?!https?:)([^)#]+)", from_here, text)


# ---- Werkzeug ------------------------------------------------------------------------------------


def _fields(contract: Contract, schema: Schema, file: str, path: str = "") -> Iterator[Field]:
    """Nenne die Felder eines Objekts mit Werten und Bedeutung, auch die in ihm verschachtelten."""
    required = set(schema.get("required", ()))
    properties = dict(schema.get("properties", {}))
    alike = [name for name in ("x", "y", "z") if name in properties]
    if len(alike) == 3 and properties["x"] == properties["y"]:
        # Dreimal dasselbe liest niemand. Was Z anders macht, steht dann bei Z.
        shared = properties["x"]
        together = ", ".join(alike) if properties["z"] == shared else "x, y"
        rest = {name: value for name, value in properties.items() if name not in alike}
        properties = {together: shared, **rest}
        if together == "x, y":
            properties["z"] = schema["properties"]["z"]
    for name, raw in properties.items():
        below, home, _ = contract.resolve(raw, file)
        inner = f"{path}.{name}" if path else name
        yield Field(
            inner,
            _values(contract, below, home),
            name.partition(",")[0] in required,
            _linked(str(below.get("description", ""))),
        )
        for variant in (below, *below.get("oneOf", ()), *below.get("anyOf", ())):
            chosen, chosen_home, _ = contract.resolve(variant, home)
            yield from _fields(contract, chosen, chosen_home, inner)
        items = below.get("items")
        if isinstance(items, dict):
            chosen, chosen_home, _ = contract.resolve(items, home)
            yield from _fields(contract, chosen, chosen_home, f"{inner}[]")


def _values(contract: Contract, schema: Schema, file: str) -> str:
    """Beschreibe, welche Werte ein Feld annehmen kann."""
    if "const" in schema:
        return f"`{json.dumps(schema['const'], ensure_ascii=False)}`"
    if "enum" in schema:
        return ", ".join(f"`{json.dumps(v, ensure_ascii=False)}`" for v in schema["enum"])
    for key in ("oneOf", "anyOf"):
        if key in schema:
            kinds = [_values(contract, *contract.resolve(v, file)[:2]) for v in schema[key]]
            return " oder ".join(dict.fromkeys(kinds))
    if "allOf" in schema:
        return _values(contract, *contract.resolve(schema["allOf"][0], file)[:2])
    kinds = schema.get("type", "object")
    names = [kinds] if isinstance(kinds, str) else list(kinds)
    return " oder ".join(_kind(name, schema, contract, file) for name in names)


def _kind(name: str, schema: Schema, contract: Contract, file: str) -> str:
    if name == "null":
        return "`null`"
    if name == "boolean":
        return "`true`, `false`"
    if name == "array":
        items = schema.get("items")
        if not isinstance(items, dict):
            return "Liste"
        below, home, _ = contract.resolve(items, file)
        kind = _values(contract, below, home)
        return "Liste" if kind == "Abschnitt" else f"Liste aus: {kind}"
    if name == "string":
        return f"Text bis {schema['maxLength']} Zeichen" if "maxLength" in schema else "Text"
    if name == "object":
        return "Abschnitt"
    number = "ganze Zahl" if name == "integer" else "Zahl"
    low, high = schema.get("minimum"), schema.get("maximum")
    if "exclusiveMinimum" in schema:
        number += f" über {schema['exclusiveMinimum']}"
        return f"{number}, höchstens {high}" if high is not None else number
    if low is not None and high is not None:
        return f"{number} von {low} bis {high}"
    return f"{number} ab {low}" if low is not None else number


def _linked(text: str) -> str:
    """Schreibe einen Satz des Vertrags so, dass er in eine Tabelle passt."""
    return re.sub(r"\s+", " ", text).replace("|", "\\|")


def _table_after(path: Path, heading: str) -> dict[str, tuple[str, str]]:
    """Lies eine Tabelle mit drei Spalten. In der ersten können mehrere Namen stehen."""
    text = path.read_text("utf-8")
    section = text[text.index(heading) :].split("\n## ", 1)[0]
    rows: dict[str, tuple[str, str]] = {}
    for line in section.splitlines():
        cells = [cell.strip() for cell in line.strip("|").split(" | ")]
        names = re.findall(r"`([a-z_.]+)`", cells[0]) if line.startswith("| `") else []
        for name in names:
            rows[name] = (cells[1].rstrip("."), cells[2].rstrip(" |."))
    return rows


def _head(title: str, source: str) -> list[str]:
    return [
        f"# {title}",
        "",
        f"<!-- Erzeugt von tools/build_wiki.py aus {source}. Nicht von Hand ändern. -->",
        "",
        f"*Erzeugt aus `{source}`. [Zur Startseite des Wikis](../README.md)*",
        "",
    ]


def _anchor(heading: str) -> str:
    """Bilde den Anker so, wie GitHub es tut."""
    kept = re.sub(r"[^\w\- ]", "", heading.lower())
    return kept.replace(" ", "-")


def _text(lines: Sequence[str]) -> str:
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip() + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    """Schreibe die Seiten oder nenne die veralteten."""
    parser = argparse.ArgumentParser(description="Build the reference pages of the wiki.")
    parser.add_argument("--check", action="store_true", help="Only name the outdated pages.")
    check = parser.parse_args(argv).check
    outdated = []
    for name, text in render().items():
        path = REPOSITORY / name
        if path.exists() and path.read_text("utf-8") == text:
            continue
        outdated.append(str(name))
        if not check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    print("\n".join(outdated) if outdated else "Alles aktuell.")
    return 1 if check and outdated else 0


if __name__ == "__main__":
    raise SystemExit(main())
