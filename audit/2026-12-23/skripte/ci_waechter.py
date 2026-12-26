"""CI-Wächter: schlägt fehl, wenn Integrationstests fehlen oder übersprungen wurden (junit.xml von pytest)."""
import sys, xml.etree.ElementTree as ET
suite = ET.parse(sys.argv[1]).getroot().find("testsuite")
tests, skipped = int(suite.get("tests")), int(suite.get("skipped"))
if tests < int(sys.argv[2]) or skipped:
    sys.exit(f"Integrationstests unvollständig: {tests} gefunden, {skipped} übersprungen")
print(f"{tests} Integrationstests ausgeführt, keiner übersprungen")
