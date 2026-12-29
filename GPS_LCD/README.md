# GPS_LCD : affichage GPS sur TFT ILI9341 + OLED SH1106

![Aperçu des deux écrans](maquette.png)

Clé u-blox 8 → `gps.py` (lecture, pertes de signal) → `ui.py` (dessin) → `main.py` (écrans).
`tft.c` réutilise, sans le modifier, le pilote [Raspberry-ili9325](https://github.com/nopnop2002/Raspberry-ili9325),
à cloner à côté de ce dossier. Autres dépendances : pyserial, Pillow, luma.oled et wiringPi.
Sur un système 64 bits, activer dans son `tft_lib.c` les deux `delayMicroseconds` commentés, avec la valeur 1 :
sans cette pause, les impulsions sont trop courtes pour l'écran (déjà fait par [pilote.patch](../PILOTE_TFT/pilote.patch)).

## Installation

Dans `~/Documents/SDR_LCD/GPS_LCD` (sinon, adapter `User` et `WorkingDirectory` dans `gps-display.service`) :

```bash
make
sudo install -m 644 gps-display.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now gps-display
```

## Utilisation

| Besoin | Commande |
|---|---|
| Voir l'état / le journal | `systemctl status gps-display` / `journalctl -u gps-display -f` |
| Mettre à jour | `git pull && make && sudo systemctl restart gps-display` |
| Recompiler le module TFT | `make` |
| Tester sans matériel | `python3 test_gps.py` |
| Aperçu des écrans (`maquette.png`) | `python3 ui.py` |

Réglages en tête de `gps.py` : `MIN_SPEED` (vitesse affichée 0 en dessous), `STALE` (délai avant « signal perdu »).

Un seul programme à la fois peut lire la clé ou dessiner sur les écrans. Démarrer `gps-display` arrête les affichages
habituels (services `lcd-display` et `oled-display`), et inversement. Pour que le choix tienne aussi
au redémarrage du Pi :

```bash
# Passer à l'affichage GPS
sudo systemctl disable --now lcd-display oled-display && sudo systemctl enable --now gps-display

# Revenir aux affichages habituels
sudo systemctl disable --now gps-display && sudo systemctl enable --now lcd-display oled-display
```

## Licence

[MIT](../LICENSE). Le pilote Raspberry-ili9325 n'est pas inclus et n'est pas couvert par cette licence.
