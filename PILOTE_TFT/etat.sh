#!/bin/bash
# Images de démarrage (facultatives, dans ~/Images), puis état du Pi (etat.py).
# Lancé par lcd-display depuis le dossier du pilote.
image() {  # fichier, durée d'affichage en secondes
  [ -f "$1" ] || return
  ./image.sh "$1"
  sleep "$2"
}
image ~/Images/SigIntLogo.png 15
image ~/Images/splash.png 30
image ~/Images/calypso-92363_1280.jpg 300
exec python3 -u ../PILOTE_TFT/etat.py
