#!/usr/bin/env python3

from luma.core.interface.serial import spi
from luma.core.render import canvas
from luma.oled.device import sh1106
from datetime import datetime, timedelta
from time import sleep

serial = spi(device=0, port=0)

device = sh1106(serial)

time = datetime.now() + timedelta(hours=0)
time_line = time.strftime("%d/%m/%y %H:%M:%S")

loop = True

while loop:
    with canvas(device) as draw:
        draw.rectangle(device.bounding_box, outline="white", fill="black")
        draw.text((0, 0), time_line, fill="white")
    sleep(1)
    loop = False
