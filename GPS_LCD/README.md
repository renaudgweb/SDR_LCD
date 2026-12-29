# GPS_LCD : affichage GPS sur TFT ILI9341 + OLED SH1106

![Aperçu des deux écrans](maquette.png)

Clé u-blox 8 → `gps.py` (lecture, pertes de signal) → `ui.py` (dessin) → `main.py` (écrans).
`tft.c` réutilise, sans le modifier, le pilote [Raspberry-ili9325](https://github.com/nopnop2002/Raspberry-ili9325),
avec le correctif [pilote.patch](../PILOTE_TFT/pilote.patch) : sur un système 64 bits, les impulsions sont sinon trop
courtes pour l'écran.

## Installation

Voir le [README principal](../README.md), puis `sudo systemctl start gps-display`.

## Utilisation

| Besoin | Commande |
|---|---|
| Voir l'état / le journal | `systemctl status gps-display` / `journalctl -u gps-display -f` |
| Mettre à jour | `git pull && ../installer.sh` |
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
