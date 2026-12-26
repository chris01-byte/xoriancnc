"""CLI-Einstieg für ``python -m xoriand``."""

import faulthandler

from xoriand.app import main

if __name__ == "__main__":
    # Beendet systemd einen Service, der hängt, steht danach im Journal, wo er hing.
    faulthandler.enable()
    raise SystemExit(main())
