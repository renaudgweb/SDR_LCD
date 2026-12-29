TFT = ../Raspberry-ili9325

tft.so: tft.c $(TFT)/tft_lib.c $(TFT)/fontx.c $(TFT)/driver/ili9341.c
	gcc -O2 -fcommon -fPIC -shared -I$(TFT) -o $@ $^ -lwiringPi -lm
