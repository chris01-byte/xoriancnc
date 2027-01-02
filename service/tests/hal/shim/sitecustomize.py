"""Stellt diesen Ordner an die erste Stelle, in jedem Python-Prozess dieser Umgebung.

``PYTHONPATH`` allein genügt nicht: Das Startskript von LinuxCNC setzt die Systempakete davor.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
