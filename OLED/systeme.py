#!/usr/bin/env python3
"""État du système sur l'OLED SH1106 : charge et sa courbe, durée de fonctionnement, température et RAM.

Les polices sont celles de ../GPS_LCD.
"""
import os
import sys
import time
from collections import deque
from pathlib import Path

import psutil
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "GPS_LCD"))
import ui

EVERY = 5  # s entre deux relevés, un par pixel : la courbe couvre 10 minutes (Linux recalcule la charge toutes les 5 s)
BIG, SMALL = ui.TITLE, ui.OLED_SMALL


def uptime(seconds):
    m = int(seconds) // 60
    h, m = divmod(m, 60)
    j, h = divmod(h, 24)
    return f"{j} j {h} h" if j else f"{h} h {m:02}" if h else f"{m} min"


def view(loads):
    try:
        temp = round(int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000)
    except OSError:  # le capteur refuse parfois une lecture
        temp = None
    ram = psutil.virtual_memory()
    return dict(loads=list(loads), up=uptime(time.time() - psutil.boot_time()), temp=temp, ram=ram.used >> 20, total=ram.total >> 20)


def oled(v):
    im = Image.new("1", (128, 64))
    d = ImageDraw.Draw(im)
    d.fontmode = "1"
    load, temp = v["loads"][-1], "--" if v["temp"] is None else f"{v['temp']}°C"
    load = f"{load:.2f}" if load < 10 else f"{load:.1f}"
    d.text((0, 12), load, font=BIG, fill=1, anchor="ls")
    d.text((127, 12), temp, font=BIG, fill=1, anchor="rs")
    middle = (d.textlength(load, font=BIG) + 127 - d.textlength(temp, font=BIG)) // 2
    d.text((middle, 11), v["up"], font=SMALL, fill=1, anchor="ms")

    # courbe de la charge, la plus récente à droite ; le haut vaut 1, ou le maximum affiché s'il est plus grand
    top = max(1, *v["loads"])
    curve = [(128 - len(v["loads"]) + i, 47 - round(n / top * 30)) for i, n in enumerate(v["loads"])]
    for x, y in curve:
        d.point([(x, below) for below in range(y + 2, 48) if (x + below) % 2 == 0], 1)
    d.line(curve if len(curve) > 1 else curve * 2, fill=1)

    ram = f"{v['ram']} Mo"
    end = 122 - int(d.textlength(ram, font=SMALL))
    d.text((0, 62), "RAM", font=SMALL, fill=1, anchor="ls")
    d.text((127, 62), ram, font=SMALL, fill=1, anchor="rs")
    d.rectangle((26, 54, end, 61), outline=1)
    d.rectangle((26, 54, 26 + round(v["ram"] / v["total"] * (end - 26)), 61), fill=1)
    return im


def main():
    from luma.core.interface.serial import spi
    from luma.oled.device import sh1106

    screen, loads = sh1106(spi()), deque(maxlen=128)  # luma efface lui-même l'écran en sortie
    while True:
        loads.append(os.getloadavg()[0])
        screen.display(oled(view(loads)))
        time.sleep(EVERY)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
