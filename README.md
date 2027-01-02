# SDR_LCD : radio logicielle et GPS sur deux petits écrans

Affichages pour Raspberry Pi avec un écran TFT ILI9341 (320×240, bus parallèle), un écran OLED SH1106 (128×64, SPI)
et une clé RTL-SDR. Développé et testé sur un Raspberry Pi 3 sous Debian 13 (64 bits).

| Dossier | Affichage | Service |
|---|---|---|
| [RADAR_LCD](RADAR_LCD) | Radar d'avions (1090 MHz), carte et espaces aériens | `radar-display` |
| [SPECTRE_LCD](SPECTRE_LCD) | Spectre radio et cascade, de 24 à 1766 MHz | `spectre-display` |
| [ACARS_LCD](ACARS_LCD) | Messages ACARS des avions (131 MHz) | `acars-display` |
| [APRS_LCD](APRS_LCD) | Messages APRS des radioamateurs (144,8 MHz) | `aprs-display` |
| [CAPTEURS_LCD](CAPTEURS_LCD) | Capteurs sans fil 433 MHz : thermomètres, météo, détecteurs | `capteurs-display` |
| [GPS_LCD](GPS_LCD) | Vitesse, cap, altitude et position d'une clé GPS u-blox 8 | `gps-display` |
| [PILOTE_TFT](PILOTE_TFT) | État du Pi sur le TFT, et correctif du pilote | `lcd-display` |
| [OLED](OLED) | Charge, température, RAM et durée de fonctionnement du Pi sur l'OLED | `oled-display` |

[COMMUN](COMMUN) contient le code partagé par ACARS_LCD, APRS_LCD et CAPTEURS_LCD.

![État du Pi](PILOTE_TFT/maquette.png)
![Système](OLED/maquette.png)
![Radar](RADAR_LCD/maquette.png)
![Spectre](SPECTRE_LCD/maquette.png)
![ACARS](ACARS_LCD/maquette.png)
![APRS](APRS_LCD/maquette.png)
![Capteurs](CAPTEURS_LCD/maquette.png)
![GPS](GPS_LCD/maquette.png)

## Installation

Sur un Raspberry Pi avec Raspberry Pi OS (Debian 13, 64 bits), quels que soient l'utilisateur et le dossier :

```bash
sudo apt install -y git
git clone https://github.com/renaudgweb/SDR_LCD.git ~/Documents/SDR_LCD
~/Documents/SDR_LCD/installer.sh
sudo reboot
```

[installer.sh](installer.sh) installe les paquets, wiringPi, les décodeurs radio, le pilote du TFT et les services, active le
SPI et réserve la clé RTL-SDR. Au démarrage, le Pi affiche son
état sur le TFT (`lcd-display`), sa charge et sa température sur l'OLED (`oled-display`).

À compléter à la main, car rien de personnel n'est dans le dépôt :

- la position du radar, dans `RADAR_LCD/config.ini`, si aucune clé GPS n'est branchée ;
- les images de démarrage, facultatives, dans `~/Images` (noms dans [etat.sh](PILOTE_TFT/etat.sh)).

Le brochage du TFT se règle dans `Raspberry-ili9325/pin.conf`. Il occupe les GPIO de l'I2C et du 1-Wire, qui doivent
rester désactivés. L'OLED est sur le SPI 0, avec le brochage par défaut de luma.oled.

Décodeurs utilisés : [librtlsdr](https://github.com/steve-m/librtlsdr) (spectre et `rtl_fm`),
[multimon-ng](https://github.com/EliasOenal/multimon-ng) (APRS) et [rtl_433](https://github.com/merbanan/rtl_433) (capteurs)
viennent de Debian ; [dump1090](https://github.com/renaudgweb/dump1090) (radar) et
[acarsdec](https://github.com/TLeconte/acarsdec) (ACARS) sont compilés.

## Modifier depuis un autre ordinateur

Modifier, commiter et envoyer depuis l'ordinateur, puis sur le Pi :

```bash
cd ~/Documents/SDR_LCD && git pull && ./installer.sh
```

L'installation garde ce qui est déjà en place, met à jour dump1090 et relance l'affichage en cours. Les réglages
(`config.ini`) sont propres à chaque Pi : git ne les suit pas, et `config.exemple.ini` sert de modèle.

## Utilisation

Un seul programme à la fois peut dessiner sur les écrans et utiliser la clé SDR : démarrer un affichage arrête les autres.

[ecrans.sh](ecrans.sh) permet de choisir l'affichage et d'en changer sans redémarrer. Quand il s'arrête (`stop`, Ctrl+C,
connexion coupée), `lcd-display` et `oled-display` reprennent les écrans et sont réactivés au démarrage du Pi.

```bash
./ecrans.sh            # menu
./ecrans.sh radar      # afficher le radar, puis ouvrir le menu
./ecrans.sh etat       # état de tous les affichages
./ecrans.sh stop       # tout remettre en place, même depuis un autre terminal
```

Sans passer par lui :

```bash
sudo systemctl start radar-display           # afficher maintenant
journalctl -u radar-display -f               # journal

# choisir le radar au démarrage du Pi, à la place des deux affichages habituels
sudo systemctl disable lcd-display oled-display && sudo systemctl enable radar-display
```

Pendant que le radar tourne, sa page web s'ouvre aussi depuis un autre ordinateur du réseau local :
`http://<adresse du Pi>:8080`. Pour sa carte openAIP, mettre la clé d'API dans
`~/Documents/SDR/dump1090/openaip.txt`.
dump1090 ouvre les ports 8080 et 30001 à 30003 sans mot de passe : ne pas les exposer à Internet.

Les réglages sont dans le `config.ini` de chaque dossier. Après une modification, `sudo systemctl restart` suivi du
service. Chaque dossier a son test sans matériel, par exemple `cd RADAR_LCD && python3 test_radar.py`.
Avec `maquette` en plus, il redessine l'aperçu ci-dessus.

## Limites

- Ne pas utiliser la carte ni les espaces aériens pour naviguer.
- La réception de certaines émissions, et surtout l'usage ou la divulgation de leur contenu, peuvent être
  réglementés : se renseigner sur les règles de son pays.

## Licence et crédits

[MIT](LICENSE) pour le code de ce dépôt. Les projets tiers cités ne sont pas inclus et gardent leurs propres conditions ;
`pilote.patch` ne contient que des différences par rapport à Raspberry-ili9325.
Cartes © les contributeurs d'OpenStreetMap et © IGN ; espaces aériens de la FFVP.
