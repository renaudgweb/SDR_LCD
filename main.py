#!/usr/bin/env python3
"""Affichage GPS temps réel : navigation sur le TFT ILI9341, réception sur l'OLED SH1106."""
import atexit
import ctypes
import signal
import sys
import time
from pathlib import Path

from luma.core.interface.serial import spi
from luma.oled.device import sh1106
from PIL import Image, ImageChops

import ui
from gps import GPS

HERE = Path(__file__).resolve().parent
PIN_CONF = HERE.parent / "Raspberry-ili9325" / "pin.conf"
FULL_REFRESH = 60  # s : renvoi complet, pour effacer un éventuel parasite sur le bus du TFT


class TFT:
    def __init__(self):
        self.lib = ctypes.CDLL(str(HERE / "tft.so"))
        self.lib.tft_blit.argtypes = [ctypes.c_int] * 4 + [ctypes.c_char_p]
        if self.lib.tft_init(str(PIN_CONF).encode()):
            sys.exit(f"TFT : initialisation impossible (vérifier {PIN_CONF} et le groupe gpio)")
        self.shown, self.full_at = None, 0

    def show(self, im):
        """N'envoie que le rectangle modifié de chaque zone."""
        now = time.monotonic()
        if self.shown is None or now > self.full_at:
            self.full_at = now + FULL_REFRESH
            self.blit(im, (0, 0, 320, 240))
        else:
            for x0, y0, x1, y1 in ui.ZONES:
                box = ImageChops.difference(im.crop((x0, y0, x1, y1)), self.shown.crop((x0, y0, x1, y1))).getbbox()
                if box:
                    self.blit(im, (x0 + box[0], y0 + box[1], x0 + box[2], y0 + box[3]))
        self.shown = im

    def blit(self, im, box):
        # le pilote est en portrait avec l'axe vertical retourné : le paysage s'obtient par simple transposition
        x0, y0, x1, y1 = box
        self.lib.tft_blit(y0, x0, y1 - y0, x1 - x0, im.crop(box).transpose(Image.Transpose.TRANSPOSE).tobytes())

    def clear(self):
        self.blit(Image.new("RGB", (320, 240)), (0, 0, 320, 240))


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # pour éteindre proprement les écrans à l'arrêt
    tft = TFT()  # avant l'OLED : le pilote TFT configure aussi GPIO24, qui sert à l'OLED
    atexit.register(tft.clear)
    oled = sh1106(spi())  # luma l'efface lui-même en sortie
    gps, last = GPS(), None
    while True:
        gps.poll()
        v = ui.view(gps)
        if v != last:
            tft.show(ui.tft(v))
            oled.display(ui.oled(v))
            last = v


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
