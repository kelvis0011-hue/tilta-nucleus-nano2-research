# MicroPython USB_KEY sender for RP2040 (Raspberry Pi Pico / Pico W).
# UNTESTED variant, adapted from Tom-Rfid/jieli-usbkey-unbrick (MIT,
# Copyright (c) 2026 Thomas / Techmelec), file rp2040/usb_key.py.
# The Pi-based sender (pi_usbkey.py) and the PIO+C firmware
# kurogedelic/FM-1-transporter (MIT, tested on WL82) are preferred.
#
# This script ONLY sends the ROM key 0x16EF (D+ = clock, D- = data, MSB first,
# ~50 kHz) for 6 s and then releases both pins.  It writes NOTHING to the device.
#
# Wiring:
#   USB-A end of the data cable -> a PC (the PC is the USB host that will see UBOOT)
#   cut/tapped cable:
#     black GND -> Pico GND (pin 38)
#     green D+  -> [100 Ohm] -> GP6 (pin 9)    D+ = clock
#     white D-  -> [100 Ohm] -> GP7 (pin 10)   D- = data
#     red 5V    -> NOT connected to the Pico (never feed 5 V to a GPIO)
#   Power the Pico from its own USB port (or a separate 5 V source).
#
# Steps: wheel OFF, cable connected, run this script, then switch the wheel ON
# within 6 s. Then on the PC: lsusb   -> expect 4c4a:8057 WL80UBOOT1.00.
# If nothing: try HALF_US = 25, or swap GP6/GP7 (polarity B, unproven), retry.
from machine import Pin
import time

KEY = 0x16EF          # 0001 0110 1110 1111, MSB first
SECONDS = 6
HALF_US = 10          # ~50 kHz; try 25 if nothing is seen

clk = Pin(6, Pin.OUT, value=1)
data = Pin(7, Pin.OUT, value=1)

print(">>> SWITCH THE WHEEL ON NOW (within %d s) <<<" % SECONDS)
t0 = time.ticks_ms()
packets = 0
while time.ticks_diff(time.ticks_ms(), t0) < SECONDS * 1000:
    for i in range(15, -1, -1):
        data.value((KEY >> i) & 1)
        clk.value(0)
        time.sleep_us(HALF_US)
        clk.value(1)
        time.sleep_us(HALF_US)
    packets += 1
    time.sleep_us(4 * HALF_US)

Pin(6, Pin.IN)        # release both lines: the chip takes the USB bus
Pin(7, Pin.IN)
print(packets, "keys sent; lines released")
