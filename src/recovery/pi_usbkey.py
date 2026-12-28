#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
#
# JieLi USB_KEY (0x16EF) sender for Raspberry Pi 4 / 5.
# Direction: Tilta Nucleus II Hand Wheel-M (WL82 / AC79NN) recovery bench.
#
# Based on the proven approach of Tom-Rfid/jieli-usbkey-unbrick (MIT,
# Copyright (c) 2026 Thomas / Techmelec): on a Raspberry Pi 4/5 the script
# bit-bangs the key on the USB D+/D- wires (through 100 Ohm resistors) while
# the USB-A end of the same cable stays in the Pi.  It was validated by that
# project on a Pi 5 with M-VAVE SMK-37 Elite and FM-1 (both JieLi WL82).
#
# THIS SCRIPT ONLY SENDS THE ROM KEY AND RELEASES THE LINES.
# It never opens, erases, writes or formats flash / any disk.
# After the release the Pi's own USB host enumerates the chip; success is
#   4c4a:8057  WL80UBOOT1.00  (SCSI disk "WL82 UBOOT1.00", 0 bytes).
# Do NOT mount or format that disk.
#
# Wiring (see ../README.md for the full picture):
#   USB-A (stays in Pi)  <--- cable --->  USB-C (wheel)
#   black GND  -> Pi pin 9  (GND, common)
#   green D+   -> [100 Ohm] -> GPIO17 (pin 11)   D+ = clock
#   white D-   -> [100 Ohm] -> GPIO27 (pin 13)   D- = data
#   red 5V     -> NEVER to any GPIO (it is just the normal USB VBUS wire of the cable)
#
# Usage:
#   python3 pi_usbkey.py --dry-run                 # nothing is driven, prints waveform info
#   sudo python3 pi_usbkey.py                      # wheel OFF, run, then switch wheel ON within 6 s
#   sudo python3 pi_usbkey.py --swap               # polarity B (D- clock, D+ data) - normally NOT needed
#   sudo python3 pi_usbkey.py --half-us 25         # slower clock if 50 kHz is not accepted

import argparse
import subprocess
import sys
import time

USB_KEY_WORD = 0x16EF
DEFAULT_DP = 17   # physical pin 11
DEFAULT_DM = 27   # physical pin 13


def key_bits(word=USB_KEY_WORD):
    """16 bits, MSB first: 0001 0110 1110 1111."""
    return [(word >> i) & 1 for i in range(15, -1, -1)]


def dry_run(args):
    bits = key_bits()
    clk_name, data_name = ("D+", "D-") if not args.swap else ("D-", "D+")
    clk_pin, data_pin = (args.dp, args.dm) if not args.swap else (args.dm, args.dp)
    bit_us = 2 * args.half_us
    packet_us = 16 * bit_us
    gap_us = 4 * args.half_us
    print("USB_KEY dry run (no GPIO touched)")
    print("  key            : 0x%04X = %s (MSB first)" % (USB_KEY_WORD, " ".join(str(b) for b in bits)))
    print("  clock line     : %s -> GPIO%d" % (clk_name, clk_pin))
    print("  data line      : %s -> GPIO%d" % (data_name, data_pin))
    print("  clock half     : %d us low + %d us high = %d us/bit (~%.1f kHz)" %
          (args.half_us, args.half_us, bit_us, 1000.0 / bit_us))
    print("  one key packet : 16 bits = %d us, then %d us gap (repeat)" % (packet_us, gap_us))
    print("  total keying   : %.1f s (~%d packets)" %
          (args.seconds, int(args.seconds * 1_000_000 / (packet_us + gap_us))))
    print("  after release  : wait up to %.1f s for USB 4c4a:8057 (WL80UBOOT1.00)" % args.poll)
    print("  waveform per bit: data is set while clock is low; chip latches on rising edge of clock")
    return 0


def find_chip(lgpio, wanted=None):
    if wanted is not None:
        return wanted, "forced"
    best = None
    for n in range(0, 8):
        try:
            h = lgpio.gpiochip_open(n)
        except Exception:
            continue
        try:
            info = lgpio.gpio_get_chip_info(h)
            label = str(info[2]).lower()
        except Exception:
            label = "?"
        lgpio.gpiochip_close(h)
        if "rp1" in label or "bcm2711" in label or "bcm2835" in label:
            return n, label
        if best is None:
            best = (n, label)
    return best if best else (0, "?")


def poll_lsusb(seconds):
    """Return (found, last_output). Only inspects USB IDs; does not mount anything."""
    deadline = time.time() + seconds
    last = ""
    while True:
        try:
            out = subprocess.run(["lsusb"], capture_output=True, text=True, timeout=5).stdout
            last = out
            low = out.lower()
            if "4c4a:8057" in low:
                return True, out
        except FileNotFoundError:
            return False, "lsusb not found"
        except Exception as exc:  # noqa: BLE001 - best effort diagnostic only
            last = str(exc)
        if time.time() >= deadline:
            return False, last
        time.sleep(0.3)


def live(args):
    try:
        import lgpio  # type: ignore
    except Exception as exc:
        print("ERROR: Python module lgpio is not available: %s" % exc, file=sys.stderr)
        print("Install: sudo apt install python3-lgpio   (or run with --dry-run on a PC)", file=sys.stderr)
        return 1

    chip, label = find_chip(lgpio, args.chip)
    if not args.swap:
        clk, data = args.dp, args.dm
    else:
        clk, data = args.dm, args.dp

    print("GPIO chip : gpiochip%s (%s)" % (chip, label))
    print("  clock   : %s = GPIO%d" % ("D-" if args.swap else "D+", clk))
    print("  data    : %s = GPIO%d" % ("D+" if args.swap else "D-", data))
    print("  key     : 0x%04X, %d us half-period, %.1f s" %
          (USB_KEY_WORD, args.half_us, args.seconds))
    if args.swap:
        print("  WARNING : polarity B (--swap) is NOT the proven polarity; use only as a fallback.")

    h = lgpio.gpiochip_open(chip)
    packets = 0
    try:
        lgpio.gpio_claim_output(h, clk, 1)
        lgpio.gpio_claim_output(h, data, 1)

        def wait_us(us):
            end = time.perf_counter_ns() + int(us * 1000)
            while time.perf_counter_ns() < end:
                pass

        print(">>> SWITCH THE WHEEL ON NOW (within %.0f s) <<<" % args.seconds, flush=True)
        sys.stdout.flush()
        t0 = time.time()
        try:
            while time.time() - t0 < args.seconds:
                for i in range(15, -1, -1):
                    lgpio.gpio_write(h, data, (USB_KEY_WORD >> i) & 1)
                    lgpio.gpio_write(h, clk, 0)
                    wait_us(args.half_us)
                    lgpio.gpio_write(h, clk, 1)      # rising edge: chip latches data
                    wait_us(args.half_us)
                packets += 1
                wait_us(4 * args.half_us)
        finally:
            # Release both lines: the chip (and the Pi USB host) own the bus again.
            try:
                lgpio.gpio_claim_input(h, clk)
            except Exception:
                pass
            try:
                lgpio.gpio_claim_input(h, data)
            except Exception:
                pass
    finally:
        lgpio.gpiochip_close(h)

    print("%d key packets sent. Lines released." % packets)
    if args.poll <= 0:
        print("Now run: lsusb   (expect 4c4a:8057 / WL80UBOOT1.00)")
        return 0

    print("Waiting up to %.1f s for USB 4c4a:8057 (WL80UBOOT1.00)..." % args.poll, flush=True)
    found, out = poll_lsusb(args.poll)
    if found:
        print("SUCCESS: JieLi UBOOT device is visible:")
        for line in out.splitlines():
            if "4c4a" in line.lower():
                print("  " + line)
        print("Do NOT mount or format its 0-byte disk. Next: see ../test_plan.md (read-only dump first).")
        return 0
    if out == "lsusb not found":
        print("lsusb is not installed; check manually: lsusb | grep -i 4c4a")
        return 2
    print("NOT FOUND: no 4c4a:8057 in lsusb.")
    print("Checks, in order:")
    print("  1) Wheel was OFF before starting and switched ON within the %d s window." % args.seconds)
    print("  2) Wiring: 100 Ohm series on D+ and D-; D+ -> GPIO%d, D- -> GPIO%d; GND common;" % (args.dp, args.dm))
    print("     red VBUS is NOT connected to any GPIO.")
    print("  3) Try: --half-us 25 (slower), --seconds 10, a direct USB port instead of a hub.")
    print("  4) Only as a last resort: --swap (polarity B, never worked in tested WL82 runs).")
    print("  5) If the wheel still boots normally as TILTA UDISK (4c4a:4155), the key did not reach")
    print("     the WL82 (possible CH32V203/USB hub in between) or arrived outside the boot window.")
    return 2


def main():
    ap = argparse.ArgumentParser(description="Send JieLi USB_KEY 0x16EF from a Raspberry Pi 4/5 (no flash access).")
    ap.add_argument("--dp", type=int, default=DEFAULT_DP, help="BCM GPIO wired to D+ (default 17 = pin 11)")
    ap.add_argument("--dm", type=int, default=DEFAULT_DM, help="BCM GPIO wired to D- (default 27 = pin 13)")
    ap.add_argument("--half-us", type=int, default=10, help="clock half-period in microseconds (default 10 = 50 kHz)")
    ap.add_argument("--seconds", type=float, default=6.0, help="how long to send the key (default 6 s)")
    ap.add_argument("--poll", type=float, default=10.0, help="seconds to poll lsusb after release (0 = do not poll)")
    ap.add_argument("--swap", action="store_true", help="polarity B: D- clock, D+ data (fallback only)")
    ap.add_argument("--chip", type=int, default=None, help="force gpiochip number (default: auto)")
    ap.add_argument("--dry-run", action="store_true", help="only print the waveform/plan, do not touch GPIO")
    args = ap.parse_args()
    if args.half_us < 2:
        ap.error("--half-us is too small")
    if args.dry_run:
        return dry_run(args)
    return live(args)


if __name__ == "__main__":
    sys.exit(main())
