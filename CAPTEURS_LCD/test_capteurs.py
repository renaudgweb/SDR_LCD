#!/usr/bin/env python3
"""Vérifie lecture des capteurs, config et cas limites sans matériel. « python3 test_capteurs.py maquette » redessine aussi maquette.png."""
import json
import sys
import time

from PIL import Image

import capteurs
from capteurs import FORGET, OLD, Sensors, readings, ui

# sorties réelles de rtl_433
SALON = '{"model" : "Nexus-TH", "id" : 165, "channel" : 1, "battery_ok" : 1, "temperature_C" : 21.300, "humidity" : 45}'
DEHORS = '{"model" : "Nexus-TH", "id" : 60, "channel" : 2, "battery_ok" : 0, "temperature_C" : -5.200, "humidity" : 80}'
STATION = '{"model" : "Bresser-6in1", "id" : 411042499, "channel" : 0, "battery_ok" : 0, "temperature_C" : 2.700, "humidity" : 96, "wind_max_m_s" : 2.0, "wind_avg_m_s" : 1.0, "wind_dir_deg" : 345, "uvi" : 0.000, "startup" : 1, "flags" : 0, "mic" : "CRC"}'
PNEU = '{"model" : "BMW-GEN5", "type" : "TPMS", "brand" : 3, "id" : "23e136a1", "pressure_kPa" : 227.400, "temperature_C" : 9.000, "flags1" : 1}'
COMPTEUR = '{"model" : "Voltcraft-EC3k", "id" : 48027, "power" : 90.200, "energy" : 754.518, "reset_counter" : 4, "flags" : 8, "mic" : "CRC"}'
THERMOSTAT = '{"model" : "Watts-WFHTRF", "id" : 28082, "pairing" : 0, "temperature_C" : 26.300, "setpoint_C" : 30.400}'

for line, want in ((SALON, ["21,3 °C", "45 %"]), (DEHORS, ["-5,2 °C", "80 %"]), (PNEU, ["9,0 °C", "2,3 bar"]),
                   (STATION, ["2,7 °C", "96 %", "vent 4 km/h", "rafales 7", "UV 0"]), (THERMOSTAT, ["26,3 °C", "réglé à 30,4 °C"]),
                   (COMPTEUR, ["power 90,2", "energy 754,518", "reset_counter 4"]),
                   ('{"temperature_1_C":60,"temperature_2_C":71.5}', ["60,0 °C", "71,5 °C"]),
                   ('{"contact_open":1}', ["ouvert"]), ('{"closed":0,"tamper":0}', ["ouvert"]), ('{"state":"motion"}', ["mouvement"]),
                   ('{"button":2}', ["bouton 2"]), ('{"id":5,"mic":"CRC"}', ["signal reçu"]), ('{"temperature_C":"?"}', ["signal reçu"])):
    assert readings(json.loads(line)) == want, (line, readings(json.loads(line)))

now = time.time()
s = Sensors(433.92, {"165": "Salon"})
assert s.add("bruit") is None and s.add("[1]") is None and s.add('{"id":1}') is None and s.count == 0
assert s.add(PNEU) is None and Sensors(433.92, tyres=True).add(PNEU)["number"] == "23e136a1"  # pneus écartés par défaut
s.add(DEHORS, now - 100)
s.add(SALON, now - 50)
s.add(SALON.replace("21.300", "22.0"), now)
assert s.count == 3 and [x["name"] for x in s.shown(now)] == ["Salon", None]                  # les capteurs nommés d'abord
assert readings(s.shown(now)[0]["data"])[0] == "22,0 °C" and s.last["name"] == "Salon"
s.add('{"model":"Acurite-5n1","id":7,"temperature_C":12.5,"humidity":60}', now)
s.add('{"model":"Acurite-5n1","id":7,"wind_avg_km_h":10,"rain_mm":1.5}', now)                  # mesures en deux messages
assert readings(s.last["data"]) == ["12,5 °C", "60 %", "vent 10 km/h", "pluie 1,5 mm"] and len(s.seen) == 3
s.add('{"model":"Porte","id":8,"state":"open"}', now)
s.add('{"model":"Porte","id":8,"battery_ok":1}', now)
assert readings(s.last["data"]) == ["signal reçu"]                                             # un état passé n'est pas gardé
assert len(s.shown(now + FORGET + 1)) == 1                                                     # oubliés, sauf celui qui a un nom

conf = capteurs.HERE / "test-config.tmp"
try:
    for text, want in (("frequence = 868,3\ngain = 30\npneus = oui\n[noms]\n165 = Salon\n23E136A1 = Voiture\n7 =", (868.3, 30, 0, True, {"165": "Salon", "23e136a1": "Voiture"})),
                       ("frequence = zzz\ngain = 99\ncorrection = 2", (433.92, 40, 2, False, {})), ("", (433.92, 40, 0, False, {}))):
        conf.write_text(f"[capteurs]\n{text}\n")
        assert capteurs.load(conf) == want, (text, capteurs.load(conf))
finally:
    conf.unlink()
assert capteurs.load(capteurs.HERE / "config.exemple.ini")[:4] == (433.92, 40, 0, False)
assert capteurs.command(433.92, 40.0, 0)[:5] == ["rtl_433", "-f", "433920000", "-g", "40"]

full = Sensors(433.92, {"165": "Salon", "60": "Dehors"})
full.state = "on"
for i, line in enumerate((SALON, DEHORS, STATION, THERMOSTAT, COMPTEUR)):
    full.add(line, now - 200 + 30 * i)
full.add('{"model":"Un-Modele-Au-Nom-Vraiment-Tres-Long","id":123456789,"state":"une valeur très longue qui déborde de la tuile"}', now - OLD - 60)
two = Sensors(433.92, {"165": "Salon"})
two.state = "on"
for i in range(8):
    two.add(SALON.replace("165", str(160 + i)), now - 80 + i)
empty, off = Sensors(433.92), Sensors(433.92)
empty.state, off.state = "on", "off"
sheet = Image.new("RGB", (4 * 340 + 20, 410), "#2A2F36")
for i, (x, page) in enumerate(((full, 0), (two, 1), (empty, 0), (off, 0))):
    sheet.paste(capteurs.tft(x, page, now), (20 + i * 340, 20))
    sheet.paste(capteurs.oled(x).convert("RGB").resize((256, 128), 0), (52 + i * 340, 270))
if "maquette" in sys.argv:  # sinon les aperçus suivis par git changeraient à chaque test
    sheet.save(capteurs.HERE / "maquette.png")
print("test_capteurs : OK")
