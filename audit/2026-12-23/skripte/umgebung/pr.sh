#!/bin/bash
# führt einen Befehl als pruefer im Ubuntu-26.04-chroot aus
exec chroot /opt/u2604 su - pruefer -c "export PYTHONWARNINGS=ignore; $1"
