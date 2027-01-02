#!/usr/bin/env bash
# Choix des affichages du Pi. Sans argument : ouvre le menu.
# Le choix dure le temps du script : à la sortie, quelle qu'elle soit, lcd-display et oled-display reprennent les écrans.
# Il n'est jamais mis au démarrage du Pi (enable) : même après une coupure de courant, le Pi repart sur ces deux-là.

ICI=$(dirname "$(readlink -f "$0")")
VERROU=/run/lock/ecrans.lock
REFERENCE=(lcd oled)
TOUS=(lcd oled)  # puis les autres services du dépôt installés sur ce Pi
installe() { [ "$(systemctl show -P LoadState "$1-display")" = loaded ]; }
for fichier in "$ICI"/*/*-display.service; do
  nom=$(basename "$fichier" -display.service)
  [[ " ${TOUS[*]} " == *" $nom "* ]] || ! installe "$nom" || TOUS+=("$nom")
done

erreur() { echo "!! $*" >&2; }
etat() { systemctl is-active "$1-display"; }
demarrage() { systemctl is-enabled "$1-display" 2>/dev/null; }

aide() {
  cat <<'FIN'
Usage : ./ecrans.sh [commande]     (Ctrl+C arrête et remet lcd et oled)

  (rien)        menu : choisir les affichages, en changer
  <affichage>   afficher, puis ouvrir le menu ; exemples : radar, lcd, lcd oled
  etat          liste des affichages et de leur état
  stop          arrête le script, même lancé ailleurs, et remet lcd et oled

lcd et oled vont ensemble. Les autres prennent les deux écrans : un seul à la fois.
FIN
}

liste() {
  local i nom
  echo
  for i in "${!TOUS[@]}"; do
    nom=${TOUS[i]}
    printf '  %d  %-9s %-10s %-9s %s\n' $((i + 1)) "$nom" "$(etat "$nom")" "$(demarrage "$nom")" \
      "$(systemctl show -P Description "$nom-display")"
  done
  echo
}

# actifs, et toujours les mêmes 3 secondes plus tard : un service qui plante est relancé sans fin par systemd
verifier() {
  local nom bilan=0 avant
  avant=$(systemctl show -P MainPID "${@/%/-display}")
  sleep 3
  for nom in "$@"; do
    [ "$(etat "$nom")" = active ] || { bilan=1; erreur "$nom-display ne tourne pas : journalctl -u $nom-display -n 20"; }
  done
  [ $bilan = 1 ] || [ "$avant" = "$(systemctl show -P MainPID "${@/%/-display}")" ] ||
    { bilan=1; erreur "redémarrages en boucle : journalctl -n 20 ${*/%/-display}" ; }
  return $bilan
}

# arrête tout sauf les affichages donnés, puis les démarre ; ceux qui tournent déjà ne sont pas relancés
basculer() {
  local nom autres=()
  for nom in "${TOUS[@]}"; do
    [[ " $* " == *" $nom "* ]] || autres+=("$nom-display")
  done
  sudo systemctl stop "${autres[@]}" || erreur "arrêt incomplet des autres affichages"
  sudo systemctl reset-failed "${@/%/-display}" 2>/dev/null  # sinon systemd refuse plus de 5 démarrages en 10 s
  sudo systemctl start "${@/%/-display}" || erreur "démarrage refusé : $*"
  verifier "$@"
}

restaurer() {
  local nom bilan=0
  trap '' INT TERM HUP  # une restauration commencée va au bout
  echo
  echo "Remise en place de lcd-display et oled-display..."
  for nom in "${TOUS[@]}"; do
    if [[ " ${REFERENCE[*]} " == *" $nom "* ]]; then
      [ "$(demarrage "$nom")" = enabled ] || sudo systemctl enable -q "$nom-display"
      [ "$(demarrage "$nom")" = enabled ] || { bilan=1; erreur "$nom-display n'est pas activé au démarrage du Pi"; }
    elif [ "$(demarrage "$nom")" = enabled ]; then
      echo "$nom-display était activé au démarrage du Pi : désactivé, il prendrait les écrans"
      sudo systemctl disable -q "$nom-display" || bilan=1
    fi
  done
  if ! basculer "${REFERENCE[@]}"; then
    echo "Deuxième essai..."
    sudo systemctl restart "${REFERENCE[@]/%/-display}"
    verifier "${REFERENCE[@]}" || bilan=1
  fi
  for nom in "${REFERENCE[@]}"; do
    echo "  $nom-display : $(etat "$nom"), $(demarrage "$nom")"
  done
  [ $bilan = 0 ] || erreur "remise en place incomplète : corriger, puis relancer ./ecrans.sh stop"
  return $bilan
}

# numéros ou noms -> CHOIX, sans doublon ; refuse ce qui est inconnu ou incompatible
choisir() {
  local mot nom conflits
  CHOIX=()
  for mot in "$@"; do
    nom=${mot%-display}
    [[ ! $mot =~ ^[1-9]$ ]] || nom=${TOUS[mot - 1]}
    [[ -n $nom && " ${TOUS[*]} " == *" $nom "* ]] || { erreur "affichage inconnu : $mot"; return 1; }
    [[ " ${CHOIX[*]} " == *" $nom "* ]] || CHOIX+=("$nom")
  done
  for nom in "${CHOIX[@]}"; do
    conflits=$(systemctl show -P Conflicts "$nom-display")
    for mot in "${CHOIX[@]}"; do
      [[ " $conflits " != *" $mot-display.service "* ]] ||
        { erreur "$nom et $mot utilisent le même écran : choisir l'un ou l'autre"; return 1; }
    done
  done
}

afficher() {
  choisir "$@" || return
  echo "Affichage : ${CHOIX[*]}..."
  basculer "${CHOIX[@]}" && echo "En place : ${CHOIX[*]}"
}

session() {
  exec 9>>"$VERROU" || exit 1
  flock -n 9 || { erreur "déjà lancé (processus $(<"$VERROU")) : utiliser son menu, ou ./ecrans.sh stop"; exit 1; }
  if [ $# -gt 0 ]; then choisir "$@" || exit 1; fi  # une faute de frappe ne doit pas toucher aux écrans
  [ $# -gt 0 ] || [ -t 0 ] || { erreur "le menu demande un terminal"; exit 1; }
  echo $$ > "$VERROU"
  trap 'restaurer || exit 1' EXIT
  trap 'exit 129' HUP
  trap 'exit 130' INT
  trap 'exit 143' TERM

  [ $# = 0 ] || afficher "$@"
  if [ ! -t 0 ]; then  # sans terminal, pas de menu : on attend un signal ou « stop »
    sleep infinity 9>&- &
    trap 'kill $!; restaurer || exit 1' EXIT
    wait
    exit
  fi
  local reponse
  while liste; read -r -p "Affichages (numéros ou noms, ex. « 1 2 »), ou stop : " -a reponse; do
    case "${reponse[0]}" in
      "") ;;
      stop|q) break ;;
      *) afficher "${reponse[@]}" ;;
    esac
  done
}

arreter() {
  exec 9>>"$VERROU" || exit 1
  if ! flock -n 9; then
    echo "Arrêt du script en cours (processus $(<"$VERROU"))..."
    kill "$(<"$VERROU")"
    flock -w 120 9 || erreur "il ne répond pas : remise en place sans l'attendre"
  fi
  restaurer
}

case "$1" in
  aide|-h|--help) aide; exit ;;
  etat) liste; exit ;;
esac
trap '' PIPE  # sortie coupée (ssh, tee) : la remise en place doit continuer
[ "$(id -u)" != 0 ] || { erreur "À lancer sans sudo."; exit 1; }
for nom in "${REFERENCE[@]}"; do
  installe "$nom" || { erreur "$nom-display n'est pas installé : lancer ./installer.sh"; exit 1; }
done
if [ "$1" = stop ]; then
  sudo true || exit 1
  arreter
else
  # sans mot de passe : la remise en place doit pouvoir se faire sans personne au clavier
  sudo -kn true 2>/dev/null || { erreur "sudo demande un mot de passe : la remise en place automatique serait impossible"; exit 1; }
  session "$@"
fi
