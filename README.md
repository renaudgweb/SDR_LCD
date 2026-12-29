# SDR_LCD : radio logicielle et GPS sur deux petits écrans

Affichages pour Raspberry Pi avec un écran TFT ILI9341 (320×240, bus parallèle), un écran OLED SH1106 (128×64, SPI)
et une clé RTL-SDR. Développé et testé sur un Raspberry Pi 3 sous Debian 13 (64 bits).

| Dossier | Affichage | Service |
|---|---|---|
| [RADAR_LCD](RADAR_LCD) | Radar d'avions (1090 MHz), carte et espaces aériens | `radar-display` |
| [SPECTRE_LCD](SPECTRE_LCD) | Spectre radio et cascade, de 24 à 1766 MHz | `spectre-display` |
| [MESSAGES_LCD](MESSAGES_LCD) | Messages ACARS (avions) et APRS (radioamateurs) | `messages-display` |
| [CAPTEURS_LCD](CAPTEURS_LCD) | Capteurs sans fil 433 MHz : thermomètres, météo, détecteurs | `capteurs-display` |
| [GPS_LCD](GPS_LCD) | Vitesse, cap, altitude et position d'une clé GPS u-blox 8 | `gps-display` |
| [PILOTE_TFT](PILOTE_TFT) | État du Pi sur le TFT, et correctif du pilote | `lcd-display` |
| [OLED](OLED) | Histogramme système sur l'OLED | `oled-display` |

![Radar](RADAR_LCD/maquette.png)
![Spectre](SPECTRE_LCD/maquette.png)
![Messages](MESSAGES_LCD/maquette.png)
![Capteurs](CAPTEURS_LCD/maquette.png)
![GPS](GPS_LCD/maquette.png)

## Installation

Les services supposent l'utilisateur `rengweb` et le dossier `~/Documents/SDR_LCD`. Sinon, adapter `User` et les chemins
`/home/rengweb/…` dans les fichiers `.service` et dans `PILOTE_TFT/pilote.patch`.

```bash
git clone https://github.com/renaudgweb/SDR_LCD.git ~/Documents/SDR_LCD
cd ~/Documents/SDR_LCD
cp RADAR_LCD/config.exemple.ini RADAR_LCD/config.ini

# pilote du TFT, avec le correctif pour les systèmes 64 bits
git clone https://github.com/nopnop2002/Raspberry-ili9325.git
git -C Raspberry-ili9325 checkout 90ebb6e
git -C Raspberry-ili9325 apply ../PILOTE_TFT/pilote.patch
make -C Raspberry-ili9325 ILI9341
make -C GPS_LCD

sudo install -m 644 */*-display.service /etc/systemd/system/
sudo systemctl daemon-reload
```

Le brochage du TFT se règle dans `Raspberry-ili9325/pin.conf`.

**Dépendances** : wiringPi, les polices Liberation et DejaVu, et en Python : Pillow, luma.oled, numpy (spectre) et
pyserial (GPS). Chaque affichage radio a besoin de son décodeur, installé dans le `PATH` :

| Affichage | Décodeur |
|---|---|
| Radar | [dump1090](https://github.com/MalcolmRobb/dump1090) |
| Spectre | [librtlsdr](https://github.com/steve-m/librtlsdr) |
| Messages | [acarsdec](https://github.com/TLeconte/acarsdec), [multimon-ng](https://github.com/EliasOenal/multimon-ng) et `rtl_fm` (librtlsdr) |
| Capteurs | [rtl_433](https://github.com/merbanan/rtl_433) |

`lcd-display` affiche des images à fournir (chemins dans le service) et utilise ImageMagick. `oled-display` utilise
[luma.examples](https://github.com/rm-hull/luma.examples), à cloner dans `OLED/`.

## Utilisation

Un seul programme à la fois peut dessiner sur les écrans et utiliser la clé SDR : démarrer un affichage arrête les autres.

```bash
sudo systemctl start radar-display           # afficher maintenant
sudo systemctl enable radar-display          # afficher aussi au démarrage du Pi (un seul affichage à la fois)
journalctl -u radar-display -f               # journal
```

Les réglages sont dans le `config.ini` de chaque dossier. Après une modification, `sudo systemctl restart` suivi du
service. Chaque dossier a son test sans matériel, par exemple `cd RADAR_LCD && python3 test_radar.py`.

## Limites

- Ne pas utiliser la carte ni les espaces aériens pour naviguer.
- La réception de certaines émissions, et surtout l'usage ou la divulgation de leur contenu, peuvent être
  réglementés : se renseigner sur les règles de son pays.

## Licence et crédits

[MIT](LICENSE) pour le code de ce dépôt. Les projets tiers cités ne sont pas inclus et gardent leurs propres conditions ;
`pilote.patch` ne contient que des différences par rapport à Raspberry-ili9325.
Cartes © les contributeurs d'OpenStreetMap et © IGN ; espaces aériens de la FFVP.
