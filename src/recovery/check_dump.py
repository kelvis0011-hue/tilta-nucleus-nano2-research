#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
#
# Offline helper: inspect a full 16 MiB flash dump of the Tilta wheel and find
# the candidate base address of the app_core area (sdfile "app_area_head").
# It works only on a file on the PC; it never opens USB and never writes flash.
#
# Background: the image we have (decoded-full.bin / app_core_v*.bin) is the
# CONTENT of the app area, not a full flash dump. Its physical base address is
# not stored in the image and must be derived from the full dump before any
# raw app_core write through UBOOT is even considered (see ../test_plan.md).
#
# Known app_area_head first 16 bytes (string "app_area_head\0" follows at +0x10):
#   orig 2.2.12 : 90 f9 1b 1b 20 01 00 02 83 f2 56 00 83 ff 00 00   len 0x69229b
#   v2 (golden) : b3 74 f1 c9 20 01 00 02 83 f2 56 00 83 ff 00 00   len 0x6926d6
#   v8/v9       : d2 c0 82 72 20 01 00 02 83 f2 56 00 83 ff 00 00   len 0x693491
# First 4 bytes differ per build, so we search for the ASCII string and then
# validate the fixed header bytes [4:16]; we do NOT trust a hardcoded base.

import argparse
import hashlib
import os
import sys

FLASH_SIZE = 16 * 1024 * 1024          # expected 128 Mbit / 16 MiB
TAIL_START = 0xFAE000                  # VM/PRCT/BTIF/EXIF/key_mac area per previous audit
BOOT_GUARD_END = 0x4000                # minimal guard; inspect [0, base) in the real dump too
SIG = b"app_area_head\x00"
HDR_FIXED = bytes.fromhex("2001000283f2560083ff0000")   # bytes [4:16] of app_area_head

KNOWN = {
    bytes.fromhex("90f91b1b2001000283f2560083ff0000"): ("orig-2.2.12", 0x69229B),
    bytes.fromhex("b374f1c92001000283f2560083ff0000"): ("v2", 0x6926D6),
    bytes.fromhex("d2c082722001000283f2560083ff0000"): ("v8-v9", 0x693491),
}


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def find_candidates(dump):
    """Return list of dicts for every 'app_area_head' occurrence preceded by a plausible header."""
    result = []
    pos = 0
    while True:
        pos = dump.find(SIG, pos)
        if pos < 0:
            break
        base = pos - 0x10
        if base >= 0:
            hdr = bytes(dump[base:base + 16])
            plausible = hdr[4:16] == HDR_FIXED
            name, length = KNOWN.get(hdr, ("unknown", None))
            result.append({
                "base": base,
                "header": hdr,
                "plausible": plausible,
                "name": name,
                "length": length,
                "sig_pos": pos,
            })
        pos += 1
    return result


def describe(dump, cand):
    base = cand["base"]
    hdr = cand["header"]
    lines = []
    lines.append("  base=0x%06X (%d)  '%s'  header=%s  sig_at=0x%X%s" % (
        base, base, cand["name"], hdr.hex(" "), cand["sig_pos"],
        "" if cand["plausible"] else "  [not an app_area_head header: ignored]"))
    if not cand["plausible"]:
        return lines
    length = cand["length"]
    if length is None:
        lines.append("    header is valid but build is unknown; app_core length must be taken from its sdfile metadata")
        length = 0
    lines.append("    base aligned to 4 KiB: %s" % ("yes" if base % 0x1000 == 0 else "NO"))
    lines.append("    base >= 0x%X (boot guard): %s" % (BOOT_GUARD_END, "yes" if base >= BOOT_GUARD_END else "NO"))
    if length:
        end = base + length
        lines.append("    app range: [0x%X, 0x%X) len=0x%X; end <= 0x%X (tail): %s" % (
            base, end, length, TAIL_START, "yes" if end <= TAIL_START else "NO"))
        if end <= len(dump):
            piece = bytes(dump[base:end])
            lines.append("    sha256(dump[base:base+len]) = %s" % sha256_hex(piece))
    return lines


def extract(dump, cand, outdir):
    if not cand["plausible"] or not cand["length"]:
        return None
    base, length = cand["base"], cand["length"]
    if base + length > len(dump):
        return None
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, "dump_base_0x%x_%s.bin" % (base, cand["name"]))
    with open(path, "wb") as fh:
        fh.write(dump[base:base + length])
    return path


def scan_file(path, extract_dir):
    with open(path, "rb") as fh:
        dump = fh.read()
    print("file: %s" % path)
    print("size: %d bytes (0x%X), sha256=%s" % (len(dump), len(dump), sha256_hex(dump)))
    if len(dump) != FLASH_SIZE:
        print("WARNING: size is not 16 MiB (0x1000000). Expected for the 128 Mbit SiP; results below are informational only.")
    cands = find_candidates(dump)
    valid = [c for c in cands if c["plausible"]]
    print("occurrences of 'app_area_head': %d; with valid header bytes [4:16]: %d" % (len(cands), len(valid)))
    for c in cands:
        for line in describe(dump, c):
            print(line)
    for c in valid:
        p = extract(dump, c, extract_dir)
        if p:
            print("  extracted: %s" % p)
    print("")
    if len(valid) == 1:
        c = valid[0]
        print("RESULT: exactly one valid app_area_head candidate: base=0x%X (%s)." % (c["base"], c["name"]))
        if c["length"]:
            ok = (c["base"] % 0x1000 == 0 and c["base"] >= BOOT_GUARD_END and
                  c["base"] + c["length"] <= TAIL_START)
            print("        Range/boot/tail guard: %s. This is still only a candidate; follow ../test_plan.md." %
                  ("PASS" if ok else "FAIL - do not write"))
    elif len(valid) == 0:
        print("RESULT: no valid app_area_head in the dump. Do not write anything; analyze the dump layout first.")
    else:
        print("RESULT: %d valid candidates - ambiguous. Do not write; analyze the dump layout first." % len(valid))
    return 0


def selftest():
    orig_path = r"<PROJECT_ROOT>\tilta-nano2-ota\decoded-full.bin"
    v2_path = r"<PROJECT_ROOT>\tilta-nano2-patch\releases\v2\app_core_v2.bin"
    for path, base, expect_name in ((orig_path, 0x10000, "orig-2.2.12"),
                                    (v2_path, 0x300000, "v2")):
        if not os.path.exists(path):
            print("SELFTEST SKIP (not found): %s" % path)
            continue
        with open(path, "rb") as fh:
            app = fh.read()
        buf = bytearray(b"\xFF" * FLASH_SIZE)
        buf[base:base + len(app)] = app
        cands = find_candidates(buf)
        valid = [c for c in cands if c["plausible"]]
        assert len(valid) == 1, (path, [(hex(c["base"]), c["plausible"]) for c in cands])
        c = valid[0]
        assert c["base"] == base and c["name"] == expect_name and c["length"] == len(app), c
        print("SELFTEST PASS: %s placed at 0x%X -> one valid candidate '%s', len 0x%X" %
              (os.path.basename(path), base, c["name"], c["length"]))
    # noise-only dump must not produce a valid candidate
    buf = bytearray(b"\xAA" * FLASH_SIZE)
    buf[0x12345:0x12345 + len(SIG)] = SIG
    valid = [c for c in find_candidates(buf) if c["plausible"]]
    assert not valid, valid
    print("SELFTEST PASS: bogus 'app_area_head' without valid header is ignored")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Read-only analysis of a 16 MiB WL82 dump: find app_area_head base candidates.")
    ap.add_argument("dump", nargs="?", help="full 16 MiB dump file")
    ap.add_argument("--extract-dir", help="optional: write the candidate app_core slices into this directory")
    ap.add_argument("--selftest", action="store_true", help="build in-memory dumps from known app_core files and test detection")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if not args.dump:
        ap.error("dump file is required (or use --selftest)")
    return scan_file(args.dump, args.extract_dir)


if __name__ == "__main__":
    sys.exit(main())
