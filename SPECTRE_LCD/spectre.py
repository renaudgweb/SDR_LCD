#!/usr/bin/env python3
"""Spectre radio : courbe et cascade sur le TFT ILI9341, signal le plus fort sur l'OLED SH1106.

La clé RTL-SDR est lue directement par librtlsdr. Une bande plus large que ce qu'elle voit d'un coup est
balayée par sauts. Le pilote des écrans est celui de ../GPS_LCD. La bande se choisit dans config.ini.
"""
import configparser
import ctypes
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "GPS_LCD"))
import ui

RATE = 2_400_000    # échantillons par seconde
USABLE = 2_000_000  # Hz exploités par saut : les bords de la bande captée sont atténués
LIMITS = (24, 1766)  # MHz, plage du tuner R820T
DEFAULT = "87.5 - 108"
RETRY = 5           # s entre deux tentatives d'ouverture de la clé
FPS = 5             # images par seconde au plus : le TFT occupe un cœur pendant l'envoi
MIN_PEAK = 10       # dB au-dessus du bruit pour compter comme un signal

W, TOP, AXIS, FALL = 320, 38, 108, 124  # largeur ; haut et bas de la courbe ; haut de la cascade
ZONES = ((0, 0, 320, 20), (0, 20, 320, 109), (0, 109, 320, FALL), (0, FALL, 320, 240))
# noir -> violet -> orange -> jaune pâle, de plus en plus clair
COLORMAP = np.stack([np.interp(np.arange(256), (0, 64, 128, 192, 255), c) for c in (
    (10, 60, 170, 245, 252), (14, 20, 40, 125, 250), (19, 110, 110, 50, 180))], axis=1).astype(np.uint8)


def parse_band(text):
    """« 88 - 108 » en MHz -> (88e6, 108e6), ou None si c'est illisible ou hors de portée de la clé."""
    try:
        lo, hi = (float(v) for v in text.replace(",", ".").split("-"))
    except ValueError:
        return None
    return (lo * 1e6, hi * 1e6) if LIMITS[0] <= lo and hi <= LIMITS[1] and hi - lo >= 0.0999 else None


class Band:
    """Découpe une bande en sauts et ramène les raies de FFT à une valeur par colonne de l'écran."""

    def __init__(self, lo, hi):
        self.lo, self.hi, self.px = lo, hi, (hi - lo) / W
        hops = math.ceil((hi - lo) / USABLE - 1e-9)
        step = (hi - lo) / hops
        self.centers = [lo + (i + 0.5) * step for i in range(hops)]
        self.n = min(max(2 ** math.ceil(math.log2(RATE / self.px)), 512), 8192)  # au moins une raie par colonne
        self.count = (131072 if hops == 1 else 32768) // self.n * self.n
        self.window = np.hanning(self.n).astype(np.float32)
        offsets = (np.arange(self.n) - self.n // 2) * RATE / self.n
        self.keep = np.abs(offsets + RATE / self.n / 2) <= step / 2
        column = np.concatenate([(c + offsets[self.keep] - lo) / self.px for c in self.centers])
        self.starts = np.minimum(np.searchsorted(column, np.arange(W)), len(column) - 1)

    def spectrum(self, samples):
        """Puissance en dB par colonne. samples(centre, nombre) fournit les échantillons complexes."""
        parts = []
        for center in self.centers:
            z = samples(center, self.count).reshape(-1, self.n)
            # sans la composante continue, faux signal au centre du saut ; n'efface qu'une porteuse calée à ±20 Hz près
            # (±75 Hz en balayage), alors qu'un émetteur réel ou la clé dérive de plusieurs centaines de Hz
            z = (z - z.mean()) * self.window
            power = np.mean(np.abs(np.fft.fft(z, axis=1)) ** 2, axis=0)
            parts.append(np.fft.fftshift(power)[self.keep])
        return 10 * np.log10(np.maximum.reduceat(np.concatenate(parts), self.starts) + 1e-9)

    def label(self, hz, extra=0):
        """Fréquence en MHz, avec les décimales que la largeur d'une colonne justifie."""
        digits = max(0, round(-math.log10(self.px / 1e6))) + extra
        return f"{hz / 1e6:.{digits}f}".replace(".", ",")

    def ticks(self):
        rough = (self.hi - self.lo) / 5
        unit = 10 ** math.floor(math.log10(rough))
        step = next(m * unit for m in (1, 2, 5, 10) if m * unit >= rough)
        digits = max(0, -math.floor(math.log10(step / 1e6) + 1e-9))
        first = math.ceil(self.lo / step - 1e-9)
        return [(k * step, f"{k * step / 1e6:.{digits}f}".replace(".", ","))
                for k in range(first, math.floor(self.hi / step + 1e-9) + 1)]


class Radio:
    """Clé RTL-SDR. Toute erreur (absente, prise par un autre programme, débranchée) devient OSError."""

    def __init__(self, gain, ppm):
        self.lib, self.dev = ctypes.CDLL("librtlsdr.so.0"), None
        self.lib.rtlsdr_set_center_freq.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        self.gain, self.ppm, self.center = gain, ppm, None

    def open(self):
        dev = ctypes.c_void_p()
        if self.lib.rtlsdr_open(ctypes.byref(dev), 0):
            raise OSError("clé SDR absente ou occupée")
        self.dev, self.center = dev, None
        gains = (ctypes.c_int * 64)()
        count = self.lib.rtlsdr_get_tuner_gains(dev, gains)
        self.check(self.lib.rtlsdr_set_sample_rate(dev, RATE))
        self.check(self.lib.rtlsdr_set_tuner_gain_mode(dev, 1))  # gain fixe : l'automatique changerait à chaque saut
        self.check(self.lib.rtlsdr_set_tuner_gain(dev, min(gains[:max(count, 1)], key=lambda g: abs(g - self.gain * 10))))
        if self.ppm:
            self.check(self.lib.rtlsdr_set_freq_correction(dev, self.ppm))
        self.check(self.lib.rtlsdr_reset_buffer(dev))

    @staticmethod
    def check(code):
        if code:
            raise OSError(f"clé SDR : erreur {code}")

    def read(self, size):
        data, got = (ctypes.c_ubyte * size)(), ctypes.c_int()
        self.check(self.lib.rtlsdr_read_sync(self.dev, data, size, ctypes.byref(got)))
        if got.value != size:
            raise OSError("clé SDR : lecture incomplète")
        return np.frombuffer(data, np.uint8)

    def samples(self, center, count):
        if self.dev is None:
            self.open()
        if center != self.center:
            self.check(self.lib.rtlsdr_set_center_freq(self.dev, round(center)))
            self.center = center
            self.read(4096)  # restes de la fréquence précédente
        raw = self.read(count * 2).astype(np.float32) - 127.4
        return raw.view(np.complex64)

    def close(self):
        if self.dev:
            self.lib.rtlsdr_close(self.dev)
        self.dev = None


class Spectrum:
    """État affiché : courbe lissée, niveau de bruit, cascade."""

    def __init__(self, name, band):
        self.name, self.band, self.db, self.error = name, band, None, None
        self.fall = np.zeros((240 - FALL, W), np.uint8)

    def add(self, db):
        low = float(np.percentile(db, 25))
        reach = max(25.0, float(db.max()) - low + 3)
        if self.db is None:
            self.db, self.low, self.reach = db, low, reach
        self.db = self.db + 0.3 * (db - self.db)
        self.low += 0.1 * (low - self.low)
        self.reach += 0.1 * (reach - self.reach)
        self.fall = np.roll(self.fall, 1, axis=0)
        self.fall[0] = np.clip((db - self.low) / self.reach, 0, 1) * 255

    def peaks(self, count=5, gap=34):
        """[(fréquence, dB au-dessus du bruit, colonne)] des signaux les plus forts, le premier d'abord."""
        found = []
        if self.db is None:
            return found
        for i in np.argsort(self.db)[::-1]:
            if len(found) == count or self.db[i] < self.low + MIN_PEAK:
                break
            a, b = max(0, i - 3), min(W, i + 4)
            if self.db[i] < self.db[a:b].max() or any(abs(i - j) < gap for _, _, j in found):
                continue
            near = np.arange(a, b)[self.db[a:b] > self.db[i] - 10]  # milieu du signal plutôt que sa plus haute raie
            weight = 10 ** (self.db[near] / 10)
            middle = float((near * weight).sum() / weight.sum())
            found.append((self.band.lo + (middle + 0.5) * self.band.px, float(self.db[i]) - self.low, int(i)))
        return found


def tft(s):
    im = Image.new("RGB", (320, 240), ui.BG)
    d = ImageDraw.Draw(im)
    d.ellipse((6, 5, 15, 14), fill=ui.RED if s.error else ui.GREEN if s.db is not None else ui.ORANGE)
    d.text((22, 10), s.name.upper(), font=ui.TITLE, fill=ui.FG, anchor="lm")
    left = 30 + d.textlength(s.name.upper(), font=ui.TITLE)
    span = " – ".join(f"{f / 1e6:.3f}".rstrip("0").rstrip(".").replace(".", ",") for f in (s.band.lo, s.band.hi))
    d.text((left, 10), f"{span} MHz", font=ui.LABEL, fill=ui.DIM, anchor="lm")
    d.text((314, 10), time.strftime("%H:%M"), font=ui.TITLE, fill=ui.FG, anchor="rm")
    if s.error:
        d.text((160, 120), s.error, font=ui.H3, fill=ui.RED, anchor="mm")
        return im
    for hz, text in s.band.ticks():
        x = (hz - s.band.lo) / s.band.px
        d.line((x, TOP, x, AXIS + 3), fill=ui.LINE)
        half = d.textlength(text, font=ui.LABEL) / 2
        d.text((min(max(x, half + 1), W - half - 1), 116), text, font=ui.LABEL, fill=ui.DIM, anchor="mm")
    if s.db is not None:
        y = AXIS - np.clip((s.db - s.low) / s.reach, 0, 1) * (AXIS - TOP)
        curve = list(zip(range(W), y.tolist()))
        d.polygon([(0, AXIS), *curve, (W - 1, AXIS)], fill="#123A52")
        d.line(curve, fill=ui.BLUE)
        for hz, _, x in s.peaks():
            text = s.band.label(hz)
            half = d.textlength(text, font=ui.TINY) / 2
            d.text((min(max(x, half + 1), W - half - 1), y[x] - 9), text, font=ui.TINY, fill=ui.FG, anchor="mm",
                   stroke_width=1, stroke_fill=ui.BG)
    d.line((0, AXIS, W, AXIS), fill=ui.OLD)
    im.paste(Image.fromarray(COLORMAP[s.fall]), (0, FALL))
    return im


def oled(s):
    im = Image.new("1", (128, 64))
    d = ImageDraw.Draw(im)
    d.fontmode = "1"
    best = s.peaks(1)
    if s.error or not best:
        big, small = ("SDR", s.error) if s.error else (s.name.upper(), "aucun signal" if s.db is not None else "démarrage")
        d.text((64, 22), big, font=ui.OLED_BIG, fill=1, anchor="mm")
        d.text((64, 48), small, font=ui.OLED_SMALL, fill=1, anchor="mm")
        return im
    hz, level, _ = best[0]
    d.text((0, 12), s.band.label(hz), font=ui.OLED_BIG, fill=1, anchor="lm")
    d.text((127, 20), "MHz", font=ui.OLED_SMALL, fill=1, anchor="rs")
    d.text((0, 39), "Signal le plus fort", font=ui.OLED_SMALL, fill=1, anchor="ls")
    d.text((127, 39), f"+{level:.0f} dB", font=ui.OLED_SMALL, fill=1, anchor="rs")
    d.rectangle((0, 46, 127, 63), outline=1)
    d.rectangle((2, 48, 2 + round(min(level, 60) / 60 * 123), 61), fill=1)  # pleine échelle : 60 dB
    return im


def number(conf, key, default):
    text = conf.get("spectre", key, fallback="").strip()
    try:
        return float(text.replace(",", ".")) if text else default
    except ValueError:
        print(f"config.ini : {key} « {text} » illisible, {default} utilisé")
        return default


def load(path=HERE / "config.ini"):
    """(nom, bande, gain, correction) ; une bande inconnue ou fausse est signalée et remplacée par la FM."""
    conf = configparser.ConfigParser(interpolation=None)
    conf.read(path, encoding="utf-8")
    name = conf.get("spectre", "bande", fallback="fm").strip()
    text = conf.get("bandes", name, fallback=name)
    limits = parse_band(text)
    if not limits:
        print(f"config.ini : bande « {text} » inconnue ou hors de {LIMITS[0]} à {LIMITS[1]} MHz, FM utilisée")
        name, limits = "fm", parse_band(DEFAULT)
    elif text == name:
        name = "bande"
    return name, Band(*limits), number(conf, "gain", 30), round(number(conf, "correction", 0))


def main():
    import atexit
    import signal

    from luma.core.interface.serial import spi
    from luma.oled.device import sh1106

    from main import TFT

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    ui.ZONES = ZONES  # zones comparées et renvoyées séparément par TFT.show
    screen = TFT()    # avant l'OLED, voir GPS_LCD/main.py
    atexit.register(screen.clear)
    small = sh1106(spi())
    name, band, gain, ppm = load()
    radio, s = Radio(gain, ppm), Spectrum(name, band)
    with ThreadPoolExecutor(1) as pool:  # la clé mesure la ligne suivante pendant que les écrans se dessinent
        screen.show(tft(s))
        small.display(oled(s))
        job = pool.submit(band.spectrum, radio.samples)
        while True:
            until = time.monotonic() + 1 / FPS
            try:
                db = job.result()
                s.error = None
                job = pool.submit(band.spectrum, radio.samples)
                s.add(db)
            except OSError as e:
                if s.error is None:
                    print(e)
                radio.close()
                s = Spectrum(name, band)
                s.error, until = "clé SDR absente ou occupée", time.monotonic() + RETRY
                job = None
            screen.show(tft(s))
            small.display(oled(s))
            time.sleep(max(0, until - time.monotonic()))
            job = job or pool.submit(band.spectrum, radio.samples)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
