"""Lecture de la clé u-blox 8.

La navigation vient de NAV-PVT (UBX), interrogé à chaque seconde : c'est le seul message qui donne
les marges d'erreur en mètres et en km/h. Le détail des satellites vient de GSA/GSV (NMEA).
Aucune configuration n'est écrite dans le récepteur.
"""
import struct
import termios
import time
from datetime import datetime, timedelta, timezone

import serial

PORT = "/dev/serial/by-id/usb-u-blox_AG_-_www.u-blox.com_u-blox_GNSS_receiver-if00"
STALE = 3.0      # s sans fix valide avant « signal perdu »
SILENT = 5.0     # s sans aucun octet avant de considérer la clé absente
RETRY = 2.0      # s entre deux tentatives d'ouverture du port
MIN_SPEED = 2.0  # km/h : en dessous (ou sous la marge d'erreur du récepteur), on affiche 0

PVT = struct.Struct("<IHBBBBBBIiBBBBiiiiIIiiiiiII")
SYSTEM = {"GP": "1", "GL": "2", "GA": "3", "GB": "4"}  # préfixe GSV -> identifiant de système GSA


def ubx(cls, id_, payload=b""):
    body = struct.pack("<BBH", cls, id_, len(payload)) + payload
    a = b = 0
    for x in body:
        a = (a + x) & 255
        b = (b + a) & 255
    return b"\xb5\x62" + body + bytes((a, b))


POLL_PVT = ubx(0x01, 0x07)


def nmea_ok(line):
    body, _, check = line[1:].partition(b"*")
    x = 0
    for c in body:
        x ^= c
    try:
        return int(check[:2], 16) == x
    except ValueError:
        return False


class GPS:
    def __init__(self, port=PORT):
        self.port, self.ser, self.buf = port, None, b""
        now = time.monotonic()
        self.last_rx = self.last_fix = now
        self.retry_at = 0
        self.fix = 0            # 0 aucun, 2 = 2D, 3 = 3D
        self.pos = None         # (lat, lon, altitude) du dernier fix valide
        self.acc = self.speed = 0.0
        self.head = None        # dernier cap fiable, figé à l'arrêt
        self.clock = None       # (heure UTC du GPS, instant monotonic correspondant)
        self.sats = []          # [(C/N0, utilisé)], satellites utilisés d'abord
        self.seen = 0
        self._used, self._cn0 = set(), {}

    # --- port série -----------------------------------------------------------------
    def poll(self):
        """Traite ce qui est arrivé. Bloque 0,2 s au plus et ne lève pas d'erreur si la clé disparaît."""
        now = time.monotonic()
        if self.ser is None:
            if now < self.retry_at:
                time.sleep(0.2)
                return
            self.retry_at = now + RETRY
        try:
            if self.ser is None:
                self.ser = serial.Serial(self.port, 9600, timeout=0.2, write_timeout=1)
                self.buf, self.last_rx = b"", now
            data = self.ser.read(self.ser.in_waiting or 1)
            if data:
                self.last_rx = now
                self.feed(data)
            elif now - self.last_rx > SILENT:
                self.close()
        except (OSError, termios.error):  # SerialException hérite d'OSError
            self.close()

    def close(self):
        if self.ser:
            try:
                self.ser.close()
            except (OSError, termios.error):
                pass
        self.ser = None
        self.sats, self.seen = [], 0

    # --- décodage -------------------------------------------------------------------
    def feed(self, data):
        """Découpe le flux mixte NMEA / UBX ; les octets et trames invalides sont ignorés."""
        self.buf += data
        while self.buf:
            starts = [i for i in (self.buf.find(b"$"), self.buf.find(b"\xb5")) if i >= 0]
            if not starts:
                self.buf = b""
                return
            b = self.buf = self.buf[min(starts):]
            if b[:1] == b"$":
                end = b.find(b"\n")
                if end < 0:
                    if len(b) > 120:  # une trame NMEA fait 82 caractères au plus
                        self.buf = b[1:]
                        continue
                    return
                if nmea_ok(b[:end]):
                    self.buf = b[end + 1:]
                    self.on_nmea(b[1:end].split(b"*")[0].decode("ascii", "replace").split(","))
                else:
                    self.buf = b[1:]
            else:
                if len(b) < 6:
                    if b[1:2] in (b"", b"\x62"):
                        return
                    self.buf = b[1:]
                    continue
                size = struct.unpack_from("<H", b, 4)[0]
                if b[1] != 0x62 or size > 1024:
                    self.buf = b[1:]
                    continue
                if len(b) < size + 8:
                    return
                payload = b[6:6 + size]
                if ubx(b[2], b[3], payload) == b[:size + 8]:
                    self.buf = b[size + 8:]
                    if b[2:4] == b"\x01\x07" and size >= PVT.size:
                        self.on_pvt(payload)
                else:
                    self.buf = b[1:]

    def on_nmea(self, f):
        talker, kind = f[0][:2], f[0][2:]
        if kind == "RMC":  # première trame de chaque seconde : on clôt la précédente
            self.sats = sorted(((c, k in self._used) for k, c in self._cn0.items() if c),
                               key=lambda s: (not s[1], -s[0]))
            self.seen = len(self._cn0)
            self._used, self._cn0 = set(), {}
            if self.ser:
                self.ser.write(POLL_PVT)
        elif kind == "GSA":
            system = f[18] if len(f) > 18 else SYSTEM.get(talker, "1")
            self._used |= {(system, prn) for prn in f[3:15] if prn}
        elif kind == "GSV":
            for i in range(4, len(f) - 3, 4):
                cn0 = int(f[i + 3]) if f[i + 3].isdigit() else 0
                self._cn0[SYSTEM.get(talker, talker), f[i]] = cn0

    def on_pvt(self, payload):
        (_, year, month, day, hour, minute, sec, valid, _, nano, fix, flags, _, _, lon, lat, _, alt,
         hacc, _, _, _, _, speed, head, sacc, _) = PVT.unpack_from(payload)
        now = time.monotonic()
        if valid & 7 == 7:  # date et heure valides, secondes intercalaires résolues
            self.clock = (datetime(year, month, day, hour, minute, min(sec, 59), tzinfo=timezone.utc)
                          + timedelta(microseconds=nano // 1000), now)
        if not (flags & 1 and 2 <= fix <= 4):
            return
        self.fix, self.last_fix = min(fix, 3), now
        self.pos, self.acc = (lat / 1e7, lon / 1e7, alt / 1e3), hacc / 1e3
        kmh = speed * 0.0036
        moving = kmh > max(MIN_SPEED, sacc * 0.0036)
        self.speed = kmh if moving else 0.0
        if moving:
            self.head = head / 1e5 % 360

    # --- état -----------------------------------------------------------------------
    @property
    def state(self):
        now = time.monotonic()
        if self.ser is None or now - self.last_rx > SILENT:
            return "off"
        return "fix" if self.pos and now - self.last_fix < STALE else "lost"

    def now(self):
        """Heure du GPS, prolongée par l'horloge interne entre deux messages ; à défaut, celle du système."""
        if self.clock:
            utc, at = self.clock
            return (utc + timedelta(seconds=time.monotonic() - at)).astimezone()
        return datetime.now().astimezone()
