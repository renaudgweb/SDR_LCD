#!/bin/bash
# Installe tous les affichages sur un Raspberry Pi. À relancer après un « git pull » : ce qui est déjà en place est gardé.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
ICI=$PWD
UTILISATEUR=$(id -un)
SOURCES=$HOME/Documents/SDR
SERVICES=/etc/systemd/system
CONFIG=/boot/firmware/config.txt
REDEMARRER=0

titre() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
note() { printf '\033[33m!! %s\033[0m\n' "$*"; }
trap '[ $? = 0 ] || note "Installation interrompue. Corriger, puis relancer ./installer.sh : elle reprendra où elle en était."' EXIT

[ "$(id -u)" != 0 ] || { note "À lancer sans sudo, avec l'utilisateur qui fera tourner les affichages."; exit 1; }
[ -f "$CONFIG" ] || { note "$CONFIG absent : il faut un Raspberry Pi sous Raspberry Pi OS."; exit 1; }
PREMIERE=$([ -e $SERVICES/lcd-display.service ] || echo oui)

titre "Paquets"
sudo apt-get update -q
paquets=(build-essential cmake git pkg-config curl iproute2 imagemagick fonts-liberation-sans-narrow fonts-dejavu-extra
  libsndfile1-dev python3-pip python3-pil python3-numpy python3-serial python3-psutil python3-smbus2 python3-spidev
  python3-rpi-lgpio)
# un décodeur compilé à la main sur ce Pi est gardé
command -v rtl_fm > /dev/null || paquets+=(rtl-sdr librtlsdr-dev)
command -v multimon-ng > /dev/null || paquets+=(multimon-ng)
command -v rtl_433 > /dev/null || paquets+=(rtl-433)
sudo apt-get install -y -q "${paquets[@]}"
pip3 install --user --break-system-packages -q luma.core==2.6.0 luma.oled==3.16.0

titre "wiringPi"
if [ "$(dpkg-query -W -f '${Version}' wiringpi 2> /dev/null)" != 3.20 ]; then
  arch=$(dpkg --print-architecture)
  case $arch in
    arm64) empreinte=85f5965d57adb895b97b3f8b04083613d00964f930cb86822459eae5a97dc804 ;;
    armhf) empreinte=77b66d85109374f82ed5e1da03f7e710b3ec419fd9c39db10c0d66ca1542c055 ;;
    *) note "Processeur $arch non prévu"; exit 1 ;;
  esac
  paquet=$(mktemp -d)
  chmod 755 "$paquet"
  curl -fsSL -o "$paquet/wiringpi.deb" "https://github.com/WiringPi/WiringPi/releases/download/v3.20/wiringpi_3.20_$arch.deb"
  echo "$empreinte  $paquet/wiringpi.deb" | sha256sum -c -
  sudo apt-get install -y -q "$paquet/wiringpi.deb"
  rm -r "$paquet"
fi

# dépôt, version testée, dossier ; un dossier déjà présent est laissé tel quel
telecharger() {
  [ -d "$3" ] && return
  rm -rf "$3.tmp"  # reste d'une installation interrompue
  git clone -q "$1" "$3.tmp"
  git -C "$3.tmp" checkout -q "$2"
  mv "$3.tmp" "$3"
}

# programme attendu, dépôt, version testée, options de cmake
compiler() {
  local dossier=$SOURCES/$(basename "$2" .git)
  command -v "$1" > /dev/null && { echo "$1 : déjà installé"; return; }
  titre "$1 (compilation, quelques minutes)"
  telecharger "$2" "$3" "$dossier"
  cmake -S "$dossier" -B "$dossier/build" "${@:4}" > /dev/null
  cmake --build "$dossier/build" -j 2 > /dev/null
  sudo cmake --install "$dossier/build" > /dev/null
}

titre "Décodeurs absents de Debian"
mkdir -p "$SOURCES"
compiler acarsdec https://github.com/TLeconte/acarsdec.git 339f63eb91a890cfe5b199ad70814cfe86702d1e -Drtl=ON

titre "dump1090"
# le fork renaudgweb/dump1090 remplace la version de MalcolmRobb, puis suit sa branche master
dossier=$SOURCES/dump1090
if [ -d "$dossier" ] && ! git -C "$dossier" remote get-url origin 2> /dev/null | grep -q renaudgweb/dump1090; then
  mv "$dossier" "$dossier.ancien"
  echo "L'ancien dump1090 est remplacé : le dossier $dossier.ancien peut être supprimé."
fi
telecharger https://github.com/renaudgweb/dump1090.git master "$dossier"
git -C "$dossier" pull -q --ff-only || note "dump1090 n'a pas pu être mis à jour : la version présente est gardée."
make -C "$dossier" > /dev/null
sudo install -m 755 "$dossier/dump1090" /usr/local/bin/

titre "Pilote du TFT et exemples OLED"
telecharger https://github.com/nopnop2002/Raspberry-ili9325.git 90ebb6ec9afc4e9261e75d258e0573e37f3ffeb7 Raspberry-ili9325
telecharger https://github.com/rm-hull/luma.examples.git e4ea7ee915b75e28a261a5c7aa4c6eb3e24afef4 OLED/luma.examples
# image.sh vient du correctif : s'il est là, le correctif est déjà en place
[ -e Raspberry-ili9325/image.sh ] || git -C Raspberry-ili9325 apply "$ICI/PILOTE_TFT/pilote.patch"
[ -x Raspberry-ili9325/draw ] || make -C Raspberry-ili9325 ILI9341 > /dev/null
make -C GPS_LCD > /dev/null

titre "Système"
if ! grep -q '^dtoverlay=spi0-1cs' "$CONFIG"; then  # SPI avec une seule sélection : l'autre broche sert au TFT
  sudo cp -n "$CONFIG" "$CONFIG.avant-sdr_lcd"
  printf '\n[all]\ndtoverlay=spi0-1cs\n' | sudo tee -a "$CONFIG" > /dev/null
  REDEMARRER=1
fi
if grep -qE '^dtparam=i2c_arm=on|^dtoverlay=w1-gpio' "$CONFIG"; then
  note "I2C ou 1-Wire est actif dans $CONFIG : le TFT utilise les mêmes broches (GPIO 2, 3 et 4). À désactiver."
fi
if [ ! -e /etc/modprobe.d/blacklist-rtlsdr.conf ]; then
  printf '%s\n' "# Clé RTL-SDR : empêcher le pilote TNT de la prendre" "blacklist dvb_usb_rtl28xxu" "blacklist rtl2832" \
    "blacklist rtl2832_sdr" | sudo tee /etc/modprobe.d/blacklist-rtlsdr.conf > /dev/null
  REDEMARRER=1
fi
for groupe in gpio spi dialout plugdev video; do
  getent group $groupe > /dev/null && sudo usermod -aG $groupe "$UTILISATEUR"
done

titre "Réglages et services"
# MESSAGES_LCD a été séparé en ACARS_LCD et APRS_LCD : ses réglages sont repris ici, son service est remplacé plus bas
ancien() { [ ! -e MESSAGES_LCD/config.ini ] || sed -nE "s/^$1 *[=:] *([0-9A-Za-z., -]*).*/\1/p" MESSAGES_LCD/config.ini; }
if [ -e MESSAGES_LCD/config.ini ]; then
  for mode in acars aprs; do
    dossier=${mode^^}_LCD
    [ -e "$dossier/config.ini" ] || sed -E -e "s/^(frequences?) = .*/\1 = $(ancien $mode)/" -e "s/^gain = .*/gain = $(ancien gain)/" \
      -e "s/^correction = .*/correction = $(ancien correction)/" "$dossier/config.exemple.ini" > "$dossier/config.ini"
  done
  echo "Réglages de MESSAGES_LCD repris dans ACARS_LCD et APRS_LCD : le dossier MESSAGES_LCD peut être supprimé."
fi
for exemple in *_LCD/config.exemple.ini; do
  [ -e "${exemple%.exemple.ini}.ini" ] || cp "$exemple" "${exemple%.exemple.ini}.ini"
done
for service in */*-display.service; do
  sed -e "s#/home/rengweb/Documents/SDR_LCD#$ICI#" -e "s/^User=.*/User=$UTILISATEUR/" "$service" | sudo tee "$SERVICES/$(basename "$service")" > /dev/null
done
sudo systemctl daemon-reload
[ -z "$PREMIERE" ] || sudo systemctl enable -q lcd-display oled-display  # ensuite, le choix fait sur ce Pi est gardé
for service in */*-display.service; do
  sudo systemctl try-restart "$(basename "$service")"  # seulement s'il tourne
done

if [ -e $SERVICES/messages-display.service ]; then
  nouveau=acars-display
  [[ $(ancien ecoute) != [Aa][Pp]* ]] || nouveau=aprs-display  # celui qui était écouté en premier
  etat=$(systemctl is-active messages-display || true)
  [ "$(systemctl is-enabled messages-display || true)" != enabled ] || sudo systemctl enable -q $nouveau
  sudo systemctl disable -q --now messages-display
  [[ $etat != activ* ]] || sudo systemctl start $nouveau  # active, ou activating s'il était en train de redémarrer
  sudo rm $SERVICES/messages-display.service
  sudo systemctl daemon-reload
  echo "messages-display est remplacé par acars-display et aprs-display."
fi

titre "Terminé"
[ $REDEMARRER = 0 ] || note "Redémarrer le Pi : sudo reboot"
grep -qE '^position *= *[^ ]' RADAR_LCD/config.ini || echo "Sans clé GPS, indiquer la position du radar dans RADAR_LCD/config.ini."
