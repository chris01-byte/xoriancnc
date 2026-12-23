"""Maschinenprozess, Freigabekette und ihre Aufsicht im Service (ADR-0023, ADR-0024).

Zwei Programme teilen sich dieses Paket. Der Maschinenprozess läuft als DISPLAY-Programm
von LinuxCNC (``__main__``, ``process``, ``pins``, ``supervision``). Der Service startet und
beobachtet ihn (``control``). Beide benutzen ``channel``. Damit der Maschinenprozess schnell
startet, lädt dieses Paket hier selbst nichts.
"""
