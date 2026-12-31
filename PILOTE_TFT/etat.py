#!/usr/bin/env python3
"""État du Pi sur le TFT ILI9341 : réseau Wi-Fi, nom, adresse, température et programmes surveillés.

Lancé par etat.sh après les images de démarrage. Le pilote de l'écran est celui de ../GPS_LCD.
"""
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import psutil
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "GPS_LCD"))
import ui

EVERY = 10                 # s entre deux relevés ; seul ce qui a changé est renvoyé à l'écran
WARM, HOT = 60, 80         # °C : orange, puis rouge (à 80 °C le Pi se bride)
PROGRAMS = (("Cat Monitor", r"monitor\.py"), ("Cat TelegramBot", r"bot\.py"))  # nom affiché, recherche pour pgrep -f
ZONES = ((0, 0, 320, 31), (0, 31, 320, 82), (0, 82, 320, 158), (0, 158, 113, 240), (113, 158, 320, 240))


def network():
    """Nom du réseau Wi-Fi connecté, None s'il est inconnu."""
    try:
        out = subprocess.run(["nmcli", "-t", "-e", "no", "-f", "IN-USE,SSID", "device", "wifi", "list", "ifname", "wlan0",
                              "--rescan", "no"], capture_output=True, text=True).stdout
    except OSError:  # pas de NetworkManager
        return None
    return next((line[2:] for line in out.splitlines() if line.startswith("*:")), None) or None


def view():
    """Ce qui s'affiche : si deux vues sont égales, il n'y a rien à redessiner."""
    try:
        temp = round(int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000)
    except OSError:  # le capteur refuse parfois une lecture
        temp = None
    ip = next((a.address for a in psutil.net_if_addrs().get("wlan0", ()) if a.family == socket.AF_INET), None)
    return dict(
        host=socket.gethostname(), date=time.strftime("%d/%m/%Y"), time=time.strftime("%H:%M"), temp=temp,
        ip=ip, ssid=network() if ip else None,
        pids=[subprocess.run(["pgrep", "-f", p], capture_output=True, text=True).stdout.split() for _, p in PROGRAMS])


def fit(text, width, *fonts):
    """La plus grande police où le texte tient, sinon la dernière."""
    return next((f for f in fonts if f.getlength(text) <= width), fonts[-1])


def tft(v):
    im = Image.new("RGB", (320, 240), ui.BG)
    d = ImageDraw.Draw(im)
    color = ui.GREEN if v["ip"] else ui.RED
    d.ellipse((10, 10, 20, 20), fill=color)
    title = (v["ssid"] or "WI-FI") if v["ip"] else "WI-FI DÉCONNECTÉ"
    font = fit(title, 158, ui.TITLE, ui.LABEL)
    if font.getlength(title) > 158:  # jusqu'à 32 caractères : la fin est coupée avant la date
        while font.getlength(title + "…") > 158:
            title = title[:-1]
        title += "…"
    d.text((27, 15), title, font=font, fill=color, anchor="lm")
    d.text((262, 15), v["date"], font=ui.DATE, fill=ui.DIM, anchor="rm")
    d.text((310, 15), v["time"], font=ui.TITLE, fill=ui.FG, anchor="rm")
    d.line((0, 30, 320, 30), fill=ui.LINE)

    d.text((160, 60), v["host"], font=fit(v["host"], 300, ui.H1, ui.H2, ui.H3, ui.TITLE, ui.LABEL), fill=ui.FG, anchor="mm")
    if v["ip"]:
        d.text((160, 114), v["ip"], font=fit(v["ip"], 300, ui.font(52), ui.font(46)), fill=ui.BLUE, anchor="mm")
    else:
        d.text((160, 114), "pas d'adresse", font=ui.H2, fill=ui.OLD, anchor="mm")

    d.line((0, 158, 320, 158), fill=ui.LINE)
    d.line((112, 168, 112, 230), fill=ui.LINE)
    temp = v["temp"]
    color = ui.OLD if temp is None else ui.RED if temp >= HOT else ui.ORANGE if temp >= WARM else ui.GREEN
    d.text((12, 175), "PROCESSEUR", font=ui.LABEL, fill=ui.DIM, anchor="lm")
    d.text((12, 202), "--" if temp is None else f"{temp} °C", font=ui.H1, fill=ui.OLD if temp is None else ui.FG, anchor="lm")
    d.rectangle((12, 224, 100, 229), fill=ui.LINE)
    if temp:  # jauge de 0 à 100 °C
        d.rectangle((12, 224, 12 + round(min(temp, 100) * .88), 229), fill=color)

    d.text((124, 175), "PROGRAMMES", font=ui.LABEL, fill=ui.DIM, anchor="lm")
    for y, (name, _), pids in zip((199, 224), PROGRAMS, v["pids"]):
        color = ui.GREEN if pids else ui.RED
        d.ellipse((124, y - 4, 132, y + 4), fill=color)
        d.text((140, y), name, font=ui.TITLE, fill=ui.FG if pids else ui.OLD, anchor="lm")
        text = "arrêté" if not pids else f"PID {pids[0]}" if len(pids) == 1 else f"{len(pids)} PID"
        d.text((310, y), text, font=ui.LABEL, fill=ui.DIM if pids else ui.RED, anchor="rm")
    return im


def main():
    import atexit

    from main import TFT

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # pour éteindre proprement l'écran à l'arrêt
    ui.ZONES = ZONES
    screen, last = TFT(), None
    atexit.register(screen.clear)
    while True:
        v = view()
        if v != last:
            screen.show(tft(v))
            last = v
        time.sleep(EVERY)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
