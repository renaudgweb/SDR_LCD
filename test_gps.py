#!/usr/bin/env python3
"""Vérifie le décodage et les pertes de connexion avec une fausse clé (pseudo-terminal), sans matériel."""
import os
import pty
import time
import tty

import gps
from gps import GPS, PVT, ubx


def nmea(body):
    x = 0
    for c in body.encode():
        x ^= c
    return f"${body}*{x:02X}\r\n".encode()


def pvt(fix=3, ok=1, speed_kmh=87.0, sacc_kmh=1.0, head=298.0, valid=7):
    p = PVT.pack(0, 2026, 12, 28, 18, 15, 44, valid, 0, -500, fix, ok, 0, 9, int(-2.29448e7), int(48.85837e7), 0,
                 412000, 4000, 6000, 0, 0, 0, round(speed_kmh / .0036), round(head * 1e5), round(sacc_kmh / .0036), 0)
    return ubx(1, 7, p.ljust(92, b"\0"))


RMC = nmea("GNRMC,181544.00,A,,,,,,,281226,,,A,V")
SKY = (nmea("GNGSA,A,3,26,16,,,,,,,,,,,3.21,1.97,2.53,1") + nmea("GNGSA,A,3,16,,,,,,,,,,,,3.21,1.97,2.53,4")
       + nmea("GPGSV,1,1,04,02,16,247,,16,64,201,22,26,28,174,27,30,02,335,35,0")
       + nmea("GBGSV,1,1,01,16,10,100,19,0"))

# flux mixte, bruité, découpé octet par octet
g = GPS()
bad = bytearray(pvt(speed_kmh=250)); bad[70] ^= 1
stream = b"\xb5\x00$bruit" + SKY + bytes(bad) + b"\xb5" + pvt() + RMC.replace(b"A,V", b"B,V") + RMC
for i in range(len(stream)):
    g.feed(stream[i:i + 1])
assert g.pos == (48.85837, -2.29448, 412.0) and g.acc == 4 and g.fix == 3, g.pos
assert round(g.speed) == 87 and round(g.head) == 298
assert g.sats == [(27, True), (22, True), (19, True), (35, False)] and g.seen == 5, (g.sats, g.seen)
assert g.now().astimezone(gps.timezone.utc).strftime("%d/%m/%Y %H:%M") == "28/12/2026 18:15"

g.feed(pvt(speed_kmh=3.5, sacc_kmh=3.6, head=40))        # bruit à l'arrêt : vitesse nulle, cap figé
assert g.speed == 0 and round(g.head) == 298
g.feed(pvt(ok=0, fix=0))                                  # fix invalide : la dernière position reste
assert g.pos[0] == 48.85837

# branchement, perte de signal, retour, débranchement, rebranchement
gps.STALE, gps.RETRY = 0.4, 0.1
link = f"/tmp/fausse-cle-gps-{os.getpid()}"


def plug():
    m, s = pty.openpty()
    tty.setraw(m); tty.setraw(s)
    os.symlink(os.ttyname(s), link)
    return m, s


def unplug(m, s):
    os.unlink(link); os.close(m); os.close(s)


def run(g, seconds, m=None, data=b""):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if data:
            os.write(m, data)
        g.poll()
        time.sleep(0.02)
    return g.state


g = GPS(link)
assert run(g, 0.3) == "off"
m, s = plug()
try:
    assert run(g, 0.5, m, SKY + RMC + pvt()) == "fix"
    assert os.read(m, 8) == gps.POLL_PVT                  # la clé est bien interrogée
    assert run(g, 0.8, m, RMC + pvt(ok=0, fix=0)) == "lost" and g.pos
    assert run(g, 0.3, m, RMC + pvt()) == "fix"
    unplug(m, s)
    assert run(g, 0.5) == "off" and g.pos and not g.sats
    m, s = plug()
    assert run(g, 0.5, m, RMC + pvt()) == "fix"
finally:
    unplug(m, s)
print("test_gps : OK")
