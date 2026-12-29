"""Fond du radar : tuiles de la carte et espaces aériens choisis dans config.ini."""
import configparser
import gzip
import json
import math
import os
import threading
import time
import urllib.request
from collections import namedtuple
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance

import ui

CONFIG = Path(__file__).resolve().parent / "config.ini"
CACHE = Path.home() / ".cache" / "radar-lcd"
KEEP = 30 * 86400  # s : âge maximal d'une tuile avant de la redemander (OpenStreetMap exige au moins 7 jours)
AREAS_KEEP = 7 * 86400  # s : idem pour les espaces aériens, republiés au moins tous les 28 jours (cycle AIRAC)
RETRY = 60         # s d'attente après un échec
AGENT = "RadarLCD/1.0 (Raspberry Pi)"  # OpenStreetMap refuse les programmes qui ne s'identifient pas
EARTH = 40075.0    # km, tour de la Terre
COLORS = {"CTR": "#FF4FA3", "TMA": "#B79CFF", "RMZ": "#FFE45C"}

Back = namedtuple("Back", "home image mapped complete")  # mapped : contient la carte ; complete : rien n'a échoué


def mercator(pos):
    """(latitude, longitude) -> (x, y) entre 0 et 1, dans la projection des cartes web."""
    return (pos[1] + 180) / 360, (1 - math.asinh(math.tan(math.radians(pos[0]))) / math.pi) / 2


def pixel(home, reach, radius):
    """Taille d'un pixel de l'écran dans le repère de mercator()."""
    return reach / radius / (EARTH * math.cos(math.radians(home[0])))


def download(url):
    request = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(request, timeout=10) as r:
        data = r.read()
        return gzip.decompress(data) if r.headers.get("Content-Encoding") == "gzip" else data


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_bytes(data)
    os.replace(part, path)


def fresh(path, keep):
    return path.exists() and time.time() - path.stat().st_mtime < keep


class Fond:
    def __init__(self, size, radius, config=CONFIG):
        self.size, self.radius = size, radius
        self.ready, self.thread, self.retry_at = {}, None, 0  # ready : portée -> Back
        conf = configparser.ConfigParser(interpolation=None)
        conf.read(config, encoding="utf-8")
        self.conf = conf
        self.name = conf.get("radar", "fond", fallback="aucun").strip()
        self.light = float(conf.get("radar", "luminosite", fallback="0.5").replace(",", "."))
        self.map = conf[self.name] if self.name in conf and self.name != "radar" else None
        if self.map is None and self.name != "aucun":
            print(f"Fond de carte « {self.name} » absent de {config}")
        elif self.map and "{cle}" in self.map["url"] and not self.map.get("cle"):
            print(f"Fond de carte « {self.name} » : clé personnelle manquante dans {config}")
            self.map = None
        areas = conf["espaces"] if "espaces" in conf else {}
        self.areas, self.areas_url, self.types = None, areas.get("url", ""), []  # areas : [type, contour, cadre]
        if areas.get("afficher", "non").strip().lower() in ("oui", "yes", "true", "1"):
            self.types = [t.strip().upper() for t in areas.get("types", "CTR, TMA").split(",") if t.strip()]
        credits = [self.map.get("credit", "") if self.map else "", areas.get("credit", "") if self.types else ""]
        self.credit = " · ".join(c for c in credits if c)

    def get(self, home, reach):
        """Le fond (Back), ou None s'il n'est pas prêt : le téléchargement ne bloque jamais le radar."""
        if not (self.map or self.types) or not home:
            return None
        done = self.ready.get(reach)
        busy = self.thread and self.thread.is_alive()
        if (not done or done.home != home or not done.complete) and not busy and time.monotonic() >= self.retry_at:
            self.thread = threading.Thread(target=self.load, args=(home, reach), daemon=True)
            self.thread.start()
        return done

    def load(self, home, reach):
        im, mapped, complete = Image.new("RGB", (self.size,) * 2, ui.BG), False, True
        if self.map:
            try:
                im, mapped = self.build(home, reach), True
            except (OSError, ValueError) as e:
                print(f"Fond de carte « {self.name} » : {e}")
                complete = False
        if self.types:
            try:
                self.areas = self.areas or self.load_areas()
                im = self.draw_areas(im, home, reach)
            except (OSError, ValueError, LookupError, TypeError) as e:
                print(f"Espaces aériens : {e!r}")
                complete = False
        self.ready[reach] = Back(home, im, mapped, complete)
        if not complete:
            self.retry_at = time.monotonic() + RETRY

    def build(self, home, reach):
        unit = pixel(home, reach, self.radius)
        z = round(-math.log2(256 * unit))
        z = min(max(z, self.map.getint("zoom_min", 0)), self.map.getint("zoom_max", 19))
        world = 256 * 2 ** z                      # côté de la carte du monde, en pixels de tuile
        half = self.size / 2 * unit * world
        cx, cy = (c * world for c in mercator(home))
        x0, y0, x1, y1 = (int(v // 256) for v in (cx - half, cy - half, cx + half, cy + half))
        im = Image.new("RGB", ((x1 - x0 + 1) * 256, (y1 - y0 + 1) * 256))
        for x in range(x0, x1 + 1):
            for y in range(max(y0, 0), min(y1, 2 ** z - 1) + 1):
                im.paste(self.tile(z, x % 2 ** z, y), ((x - x0) * 256, (y - y0) * 256))
        left, top = cx - half - x0 * 256, cy - half - y0 * 256
        im = im.resize((self.size,) * 2, Image.Resampling.LANCZOS, (left, top, left + 2 * half, top + 2 * half))
        return ImageEnhance.Brightness(im).enhance(self.light)

    def tile(self, z, x, y):
        # ponytail: cache jamais purgé, quelques dizaines de tuiles pour un radar fixe ; à purger si on voyage avec
        path = CACHE / self.name / str(z) / str(x) / str(y)
        keep = not self.map.get("cle")            # la licence d'une carte à clé peut interdire le stockage
        if keep and fresh(path, KEEP):
            return Image.open(path).convert("RGB")
        url = self.map["url"].format(z=z, x=x, y=y, cle=self.map.get("cle", ""))
        try:
            data = download(url)
            im = Image.open(BytesIO(data)).convert("RGB")  # lève OSError si ce n'est pas une image
        except OSError:
            if keep and path.exists():            # hors ligne : une vieille tuile vaut mieux que rien
                return Image.open(path).convert("RGB")
            raise
        if keep:
            save(path, data)
        return im

    def load_areas(self):
        """Contours des types choisis, réduits à l'utile : le fichier d'origine pèse 8 Mo."""
        # ponytail: âge vérifié au démarrage seulement ; à revérifier en marche si le radar tourne des mois sans arrêt
        path = CACHE / f"espaces-{'-'.join(sorted(self.types))}.json"
        if not fresh(path, AREAS_KEEP):
            try:
                found = [[f["properties"]["type"], f["geometry"]["coordinates"][0]]
                         for f in json.loads(download(self.areas_url))["features"]
                         if f["properties"]["type"] in self.types and f["geometry"]["type"] == "Polygon"]
                if not found:
                    raise ValueError(f"aucun espace de type {', '.join(self.types)}")
                save(path, json.dumps(found).encode())
            except (OSError, ValueError, LookupError, TypeError):
                if not path.exists():             # hors ligne : l'ancienne version vaut mieux que rien
                    raise
        areas = []
        for kind, ring in json.loads(path.read_bytes()):
            points = [mercator((lat, lon)) for lon, lat in ring]
            xs, ys = zip(*points)
            areas.append((kind, points, (min(xs), min(ys), max(xs), max(ys))))
        return areas

    def draw_areas(self, im, home, reach):
        zoom = 2                                  # dessin en double taille puis réduit : traits lissés
        unit, (hx, hy), mid = pixel(home, reach, self.radius) / zoom, mercator(home), self.size * zoom / 2
        half = mid * unit
        layer = Image.new("RGBA", (self.size * zoom,) * 2)
        # les CTR en dernier, au-dessus des TMA
        for kind, points, (x0, y0, x1, y1) in sorted(self.areas, key=lambda a: (a[0] == "CTR", a[0] == "TMA")):
            if x1 < hx - half or x0 > hx + half or y1 < hy - half or y0 > hy + half:
                continue
            xy = [(mid + (x - hx) / unit, mid + (y - hy) / unit) for x, y in points]
            color = COLORS.get(kind, ui.DIM)
            if kind == "CTR":
                tint = Image.new("RGBA", layer.size)
                ImageDraw.Draw(tint).polygon(xy, fill=color + "38")
                layer.alpha_composite(tint)
            ImageDraw.Draw(layer).line(xy + xy[:1], fill=color, width=3 if kind == "CTR" else 2, joint="curve")
        layer = layer.resize(im.size, Image.Resampling.LANCZOS)
        im.paste(layer, (0, 0), layer)
        return im
