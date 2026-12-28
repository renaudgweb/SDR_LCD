#!/usr/bin/env python3
"""Dessin des deux écrans. `python3 ui.py` génère maquette.png avec des valeurs d'exemple."""
import math
import time

from PIL import Image, ImageDraw, ImageFont

FONTS = "/usr/share/fonts/truetype/"


def font(size, style="Bold"):
    return ImageFont.truetype(f"{FONTS}liberation/LiberationSansNarrow-{style}.ttf", size)


HUGE, H1, H2, H3, TITLE, SMALL, TINY = (font(s) for s in (112, 33, 27, 23, 17, 15, 14))
UNIT, DATE, LABEL = (font(s, "Regular") for s in (20, 17, 13))
OLED_BIG, OLED_SMALL = font(24), ImageFont.truetype(FONTS + "dejavu/DejaVuSansCondensed.ttf", 10)

BG, FG, DIM, OLD, LINE = "#0A0E13", "#F4F7FA", "#8C9AA8", "#5B6875", "#22303C"
GREEN, ORANGE, RED, BLUE = "#3DDC84", "#FFB020", "#FF5A4F", "#35C2FF"
POINTS = ("N", "NE", "E", "SE", "S", "SO", "O", "NO")

# zones du TFT comparées et renvoyées séparément : bandeau, vitesse, boussole, altitude, position
ZONES = ((0, 0, 320, 31), (0, 31, 200, 162), (200, 31, 320, 162), (0, 162, 113, 240), (113, 162, 320, 240))


def duration(seconds):
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


def view(gps):
    """Réduit l'état du GPS à ce qui s'affiche : si deux vues sont égales, il n'y a rien à redessiner."""
    state, now = gps.state, gps.now()
    lat, lon, alt = gps.pos or (None,) * 3
    return dict(
        state=state,
        label={"fix": f"FIX {gps.fix}D", "off": "GPS DÉBRANCHÉ"}.get(state, "SIGNAL PERDU" if gps.pos else "RECHERCHE"),
        date=f"{now:%d/%m/%Y}", time=f"{now:%H:%M:%S}",
        speed=round(gps.speed), head=None if gps.head is None else round(gps.head) % 360,
        alt="--" if alt is None else f"{alt:.0f} m",
        lat="--" if lat is None else f"{abs(lat):.5f}° {'N' if lat >= 0 else 'S'}",
        lon="--" if lon is None else f"{abs(lon):.5f}° {'E' if lon >= 0 else 'O'}",
        age=None if state == "fix" else duration(time.monotonic() - gps.last_fix),
        acc=f"±{max(1, round(gps.acc))} m" if gps.acc < 1000 else ">1 km",
        used=sum(u for _, u in gps.sats), seen=gps.seen, sats=gps.sats[:16])


def tft(v):
    im = Image.new("RGB", (320, 240), BG)
    d = ImageDraw.Draw(im)
    live, known = v["state"] == "fix", v["lat"] != "--"
    color = {"fix": GREEN, "lost": ORANGE, "off": RED}[v["state"]]
    val = FG if live else OLD

    d.ellipse((10, 10, 20, 20), fill=color)
    d.text((27, 15), v["label"], font=TITLE, fill=color, anchor="lm")
    d.text((242, 15), v["date"], font=DATE, fill=DIM, anchor="rm")
    d.text((310, 15), v["time"], font=TITLE, fill=FG, anchor="rm")
    d.line((0, 30, 320, 30), fill=LINE)

    d.text((100, 88), str(v["speed"]) if live else "--", font=HUGE, fill=val, anchor="mm")
    d.text((100, 146), "km/h", font=UNIT, fill=DIM, anchor="mm")

    cx, cy, r = 255, 86, 47

    def polar(deg, radius):
        a = math.radians(deg)
        return cx + math.sin(a) * radius, cy - math.cos(a) * radius

    head = v["head"] if live else None
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=LINE, width=2)
    for a in range(0, 360, 30):
        d.line((*polar(a, r - 6), *polar(a, r - 1)), fill=DIM, width=1 if a % 90 else 2)
    d.text((cx, cy - r + 13), "N", font=TINY, fill=RED if live else DIM, anchor="mm")
    d.text((cx, cy + 3), "--" if head is None else f"{head}°", font=H2, fill=val, anchor="mm")
    if head is not None:
        d.polygon([polar(head, r + 7), polar(head - 10, r - 13), polar(head, r - 8), polar(head + 10, r - 13)], fill=BLUE)
        d.text((cx, cy + 25), POINTS[round(head / 45) % 8], font=SMALL, fill=BLUE, anchor="mm")

    d.line((0, 162, 320, 162), fill=LINE)
    d.line((112, 172, 112, 230), fill=LINE)
    d.text((12, 178), "ALTITUDE", font=LABEL, fill=DIM, anchor="lm")
    d.text((12, 209), v["alt"], font=H1, fill=val, anchor="lm")
    title = "POSITION" if live or not known else f"DERNIÈRE POSITION · il y a {v['age']}"
    d.text((124, 178), title, font=LABEL, fill=color if known and not live else DIM, anchor="lm")
    d.text((310, 199), v["lat"], font=H3, fill=val, anchor="rm")
    d.text((310, 223), v["lon"], font=H3, fill=val, anchor="rm")
    return im


def oled(v):
    im = Image.new("1", (128, 64))
    d = ImageDraw.Draw(im)
    d.fontmode = "1"
    if v["state"] == "off":
        d.text((64, 22), "GPS", font=OLED_BIG, fill=1, anchor="mm")
        d.text((64, 48), "clé USB absente", font=OLED_SMALL, fill=1, anchor="mm")
        return im
    live = v["state"] == "fix"
    d.text((0, 9), "Précision" if live else "Recherche", font=OLED_SMALL, fill=1, anchor="ls")
    d.text((127, 9), "Satellites", font=OLED_SMALL, fill=1, anchor="rs")
    d.text((0, 23), v["acc"] if live else v["age"], font=OLED_BIG, fill=1, anchor="lm")
    d.text((127, 23), f"{v['used']}/{v['seen']}", font=OLED_BIG, fill=1, anchor="rm")
    # une barre par satellite reçu, haute selon le signal (0 à 50 dB-Hz) : pleine = utilisé, vide = seulement reçu
    for i, (cn0, used) in enumerate(v["sats"]):
        d.rectangle((i * 8, 63 - max(1, round(min(cn0, 50) / 50 * 27)), i * 8 + 5, 63), fill=int(used), outline=1)
    return im


if __name__ == "__main__":
    fix = dict(state="fix", label="FIX 3D", date="28/12/2026", time="19:15:44", speed=87, head=298, alt="412 m",
               lat="48.85837° N", lon="2.29448° E", age=None, acc="±4 m", used=9, seen=14,
               sats=[(c, True) for c in (42, 40, 38, 37, 33, 31, 29, 27, 25)] + [(c, False) for c in (21, 18, 12, 8)])
    wide = dict(fix, speed=188, head=270, alt="1888 m", lat="48.85837° S", lon="122.29448° O", acc="±188 m", used=22, seen=28)
    lost = dict(fix, state="lost", label="SIGNAL PERDU", age="1:02:42", used=0, seen=5, sats=[(c, False) for c in (17, 14, 11)])
    cold = dict(lost, label="RECHERCHE", age="0:12", lat="--", lon="--", alt="--", head=None)
    off = dict(lost, state="off", label="GPS DÉBRANCHÉ", age="0:42")
    sheet = Image.new("RGB", (5 * 340 + 20, 410), "#2A2F36")
    for i, v in enumerate((fix, wide, lost, cold, off)):
        sheet.paste(tft(v), (20 + i * 340, 20))
        sheet.paste(oled(v).convert("RGB").resize((256, 128), 0), (52 + i * 340, 270))
    sheet.save("maquette.png")
