#!/bin/bash
# Images de démarrage (facultatives, dans ~/Images), puis état du Pi (etat.py).
# Lancé par lcd-display depuis le dossier du pilote.
image() {  # affichée 10 secondes
  [ -f "$1" ] || return
  ./image.sh "$1"
  sleep 10
}
image ~/Images/SigIntLogo.png
image ~/Images/splash.png
image ~/Images/calypso-92363_1280.jpg
exec python3 -u ../PILOTE_TFT/etat.py
