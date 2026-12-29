// Envoi d'une zone d'image au TFT ILI9341 en réutilisant, sans le modifier, le pilote de ../Raspberry-ili9325
#include <stdio.h>   // requis par fontx.h
#include <stdint.h>
#include <stdbool.h>
#include <unistd.h>
#include <wiringPi.h>
#include "tft_lib.h"
#include "driver/ili9341.h"

static TFT_t dev;

int tft_init(char *pin_conf) {
	if (access(pin_conf, R_OK) != 0 || wiringPiSetup() == -1) return -1;
	lcdInterface(&dev, pin_conf);
	lcdReset(&dev);
	ili9341_lcdInit(&dev, 240, 320, 0, 0);
	return 0;
}

// Pixels RGB 24 bits, ligne par ligne, dans le repère natif de l'écran (portrait 240x320)
void tft_blit(int x, int y, int w, int h, const uint8_t *rgb) {
	lcdWriteCommandByte(&dev, 0x2A);
	lcdWriteDataWord(&dev, x);
	lcdWriteDataWord(&dev, x + w - 1);
	lcdWriteCommandByte(&dev, 0x2B);
	lcdWriteDataWord(&dev, y);
	lcdWriteDataWord(&dev, y + h - 1);
	lcdWriteCommandByte(&dev, 0x2C);
	for (int i = w * h; i > 0; i--, rgb += 3)
		lcdWriteDataWord(&dev, rgb565_conv(rgb[0], rgb[1], rgb[2]));
}
