#!/usr/bin/env python3
"""Aktualisiere die GDM-Autologin-Werte idempotent und atomar."""

from __future__ import annotations

import configparser
import os
import stat
import sys
import tempfile
from pathlib import Path


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: configure-gdm-autologin.py CONFIG USER", file=sys.stderr)
        return 2
    config_path = Path(argv[1])
    username = argv[2]
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str
    if config_path.exists():
        parser.read(config_path, encoding="utf-8")
    if not parser.has_section("daemon"):
        parser.add_section("daemon")
    parser["daemon"]["AutomaticLoginEnable"] = "True"
    parser["daemon"]["AutomaticLogin"] = username
    parser["daemon"]["WaylandEnable"] = "false"
    mode = stat.S_IMODE(config_path.stat().st_mode) if config_path.exists() else 0o644
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=config_path.parent, delete=False
    ) as temporary:
        parser.write(temporary)
        temporary_path = Path(temporary.name)
    os.chmod(temporary_path, mode)
    os.replace(temporary_path, config_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
