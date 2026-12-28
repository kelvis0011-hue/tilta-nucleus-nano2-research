#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reference reconstruction of the .ufw XOR keystream generator.

Given your own legally obtained update-ota.ufw, this script regenerates the
262144-byte keystream and produces a decrypted app_core image.

Usage:
    python ufw_keystream_gen.py update-ota.ufw -o decoded-full.bin --keystream keystream-full.bin

The same generator is embedded in ufw_tool.py (gen_keystream); this standalone
copy is kept as documentation of the recovered recurrence.
"""

import argparse
import pathlib

KEY_PERIOD = 262144  # 256 KiB, 8192 rows x 32 bytes

MASK_COEFS = [
    0x1, 0x1001, 0x801, 0x401, 0x200, 0x1100, 0x880, 0x440, 0x221, 0x1111,
    0x889, 0x444, 0x1223, 0x1911, 0xC89, 0x645, 0x322, 0x190, 0xC8, 0x65,
    0x1033, 0x1819, 0xC0C, 0x1606, 0xB03, 0x581, 0x2C0, 0x1160, 0x18B0,
    0x1C58, 0xE2C,
]
MASK_M12 = 0x1C581911


def gen_row(r: int, m12: int = MASK_M12) -> bytes:
    lo = r & 0xFFF
    mask = 1 | (lo << 1)
    hi = (r >> 12) & 1
    b = (0xFF ^ ((8 * r) & 0xFF)) & 0xFF
    row = bytearray(32)
    row[0] = b
    for j in range(31):
        f = ((mask & MASK_COEFS[j]).bit_count() & 1) ^ (hi & ((m12 >> j) & 1))
        b = ((b << 1) & 0xFF) ^ (0x21 if f else 0)
        row[j + 1] = b
    return bytes(row)


def gen_keystream() -> bytes:
    return b"".join(gen_row(r) for r in range(KEY_PERIOD // 32))


def main() -> int:
    ap = argparse.ArgumentParser(description="Decrypt Tilta .ufw body using recovered keystream")
    ap.add_argument("ufw", type=pathlib.Path)
    ap.add_argument("-o", "--out", type=pathlib.Path, required=True)
    ap.add_argument("--keystream", type=pathlib.Path)
    args = ap.parse_args()

    raw = args.ufw.read_bytes()
    if len(raw) <= 0x40:
        raise SystemExit("file too small to be a .ufw container")
    key = gen_keystream()
    if args.keystream:
        args.keystream.write_bytes(key)
    body = raw[0x40:]
    out = bytes(b ^ key[i % len(key)] for i, b in enumerate(body))
    args.out.write_bytes(out)
    print("keystream:", len(key), "bytes; decrypted body:", len(out), "bytes ->", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
