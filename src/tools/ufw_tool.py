#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ufw_tool.py - распаковка/перепаковка OTA-образа Tilta Nucleus Nano II (*.ufw).

Формат .ufw (update-ota-2.2.12.ufw):
  [0x00:0x40]  заголовок: две 32-байтные записи формата TOC (как в app_area_head):
                 [0:2]   CRC16-XMODEM(entry[2:32])            (poly 0x1021, init 0)
                 [2:4]   CRC16-XMODEM(содержимое записи)       (по байтам КАК В ФАЙЛЕ, т.е. masked)
                 [4:8]   offset (куда указывает запись: 0x20 / 0x40)
                 [8:12]  size: для update_data = полный размер файла (end offset),
                                для app_core   = длина расшифрованного тела (end offset = 0x40+size)
                 [12:16] flags
                 [16:32] имя (NUL + padding 0xFF)
               entry1 = "update_data" (offset 0x20, size = len(file), content CRC по file[0x20:])
               entry2 = "app_core"    (offset 0x40, size = len(file)-0x40, content CRC по file[0x40:])
  [0x40:]      тело app_core, замаскированное XOR-потоком K с периодом 262144 байта:
                 file[0x40 + i] = decoded[i] ^ K[i % 262144]

Расшифрованное тело (decoded-full.bin) - образ для флеш-области app_core, начинается
с 32-байтной записи "app_area_head" (тот же формат TOC):
  [0x00:0x20] app_area_head: offset_field=0x02000120, size=0x56f283 (конец области),
              content CRC = CRC16(dec[0x20:0x56f283]) = 0x1b1b
  [0x20:0x40] app.bin:       offset=0x120,    size=0x56efe4, content CRC=CRC16(dec[0x120:0x56f104])=0x666d
  [0x40:0x60] cfg_tool.bin:  offset=0x56f104, size=0x17f,    content CRC=CRC16(dec[0x56f104:0x56f283])=0x2e75
  [0x60:0xe0] VM/PRCT/BTIF/EXIF (служебные, content_crc=0xffff)
  [0x56f283:] отдельная область "ui_res" (свой head-заголовок), в content CRC app_area_head не входит.

При изменении app.bin пересчитываются:
  app.bin entry:       [2:4] = CRC16(app.bin data), [0:2] = CRC16(entry[2:32])
  app_area_head entry: [2:4] = CRC16(dec[0x20:size]), [0:2] = CRC16(entry[2:32])
и затем при упаковке в .ufw:
  app_core entry:      [2:4] = CRC16(masked body), [0:2] = CRC16(entry[2:32])
  update_data entry:   [2:4] = CRC16(entry2 + masked body), [0:2] = CRC16(entry[2:32])

Использование:
  python ufw_tool.py info      <file.ufw>
  python ufw_tool.py unpack    <file.ufw> [-o decoded.bin] [--header-out header.bin]
  python ufw_tool.py pack      <decoded.bin> -o <out.ufw> [--template orig.ufw] [--no-inner-fix] [--allow-resize]
  python ufw_tool.py verify-inner <decoded.bin>
  python ufw_tool.py fix-inner    <decoded.bin> -o <decoded_fixed.bin>
  python ufw_tool.py selftest  [--orig <orig.ufw>]
"""

from __future__ import annotations

import argparse
import binascii
import os
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

# --------------------------------------------------------------------------- #
# Константы формата
# --------------------------------------------------------------------------- #

UFW_HEADER_SIZE = 64
ENTRY_SIZE = 32
KEY_PERIOD = 262144  # 256 KiB, 8192 строк по 32 байта

# Генератор маски (восстановлен в gen_full_final.py)
_MASK_COEFS = [
    0x1, 0x1001, 0x801, 0x401, 0x200, 0x1100, 0x880, 0x440, 0x221, 0x1111,
    0x889, 0x444, 0x1223, 0x1911, 0xc89, 0x645, 0x322, 0x190, 0xc8, 0x65,
    0x1033, 0x1819, 0xc0c, 0x1606, 0xb03, 0x581, 0x2c0, 0x1160, 0x18b0,
    0x1c58, 0xe2c,
]
_MASK_M12 = 0x1c581911

# Значения по умолчанию для заголовка .ufw (из update-ota-2.2.12.ufw)
DEFAULT_ENTRY1 = {
    "name": "update_data",
    "name_raw": b"update_data\x00\xff\xff\xff\xff",
    "offset": 0x20,
    "flags": 0x0001FF03,
}
DEFAULT_ENTRY2 = {
    "name": "app_core",
    "name_raw": b"app_core\x00" + b"\xff" * 7,
    "offset": 0x40,
    "flags": 0x0000FF02,
}

# Внутренние записи app_area_head (слоты по 32 байта)
INNER_ENTRY_SLOTS = [0x00, 0x20, 0x40, 0x60, 0x80, 0xA0, 0xC0]
INNER_AREA_HEAD_NAME = "app_area_head"

# Оригинальный файл по умолчанию (относительно этого скрипта: tilta-nano2-patch/work/../../tilta-nano2-ota/)
_SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_OTA_DIR = _SCRIPT_DIR.parent.parent / "tilta-nano2-ota"
DEFAULT_ORIG_UFW = DEFAULT_OTA_DIR / "update-ota-2.2.12.ufw"


# --------------------------------------------------------------------------- #
# CRC16 / маска
# --------------------------------------------------------------------------- #

def _make_crc16_table(poly: int = 0x1021):
    table = []
    for i in range(256):
        c = i << 8
        for _ in range(8):
            c = ((c << 1) ^ poly) & 0xFFFF if (c & 0x8000) else (c << 1) & 0xFFFF
        table.append(c)
    return table


_CRC16_TABLE = _make_crc16_table()


def crc16(data) -> int:
    """CRC16-XMODEM (poly 0x1021, init 0, без reflection/xorout)."""
    try:
        return binascii.crc_hqx(data, 0) & 0xFFFF
    except AttributeError:  # pragma: no cover
        crc = 0
        t = _CRC16_TABLE
        for b in data:
            crc = ((crc << 8) & 0xFFFF) ^ t[((crc >> 8) ^ b) & 0xFF]
        return crc


_keystream_cache: bytes | None = None


def gen_keystream() -> bytes:
    """Сгенерировать 256-КиБ XOR-маску (период 262144)."""
    global _keystream_cache
    if _keystream_cache is not None:
        return _keystream_cache
    out = bytearray(KEY_PERIOD)
    rows = KEY_PERIOD // 32
    coefs = _MASK_COEFS
    m12 = _MASK_M12
    for r in range(rows):
        lo = r & 0xFFF
        mask = 1 | (lo << 1)
        hi = (r >> 12) & 1
        b = 0xFF ^ ((8 * r) & 0xFF)
        base = r * 32
        out[base] = b
        for j in range(31):
            f = ((mask & coefs[j]).bit_count() & 1) ^ (hi & ((m12 >> j) & 1))
            b = ((b << 1) & 0xFF) ^ (0x21 if f else 0)
            out[base + j + 1] = b
    _keystream_cache = bytes(out)
    return _keystream_cache


def xor_with_keystream(data: bytes, key: bytes | None = None) -> bytes:
    """XOR данных с периодическим потоком key (по умолчанию - маска .ufw)."""
    if key is None:
        key = gen_keystream()
    n = len(data)
    if n == 0:
        return b""
    p = len(key)
    k = (key * (n // p + 1))[:n]
    # Быстрый XOR через big-int (C-скорость)
    x = int.from_bytes(data, "little") ^ int.from_bytes(k, "little")
    return x.to_bytes(n, "little")


# --------------------------------------------------------------------------- #
# 32-байтная запись TOC
# --------------------------------------------------------------------------- #

@dataclass
class Entry:
    crc16: int        # [0:2]  CRC16(entry[2:32])
    content_crc: int  # [2:4]  CRC16 содержимого
    offset: int       # [4:8]
    size: int         # [8:12]
    flags: int        # [12:16]
    name_raw: bytes   # [16:32]

    @property
    def name(self) -> str:
        return self.name_raw.split(b"\x00", 1)[0].decode("latin1", errors="replace")

    def body(self) -> bytes:
        """Байты [2:32] (вход для CRC16 записи)."""
        return struct.pack("<HIII16s", self.content_crc & 0xFFFF, self.offset, self.size,
                           self.flags, self.name_raw)

    def to_bytes(self, fix_entry_crc: bool = True) -> bytes:
        if fix_entry_crc:
            self.crc16 = crc16(self.body())
        return struct.pack("<HHIII16s", self.crc16 & 0xFFFF, self.content_crc & 0xFFFF,
                           self.offset, self.size, self.flags, self.name_raw)

    @classmethod
    def from_bytes(cls, b: bytes) -> "Entry":
        if len(b) < ENTRY_SIZE:
            raise ValueError("entry too short")
        crc, ccrc, off, size, flags, name_raw = struct.unpack("<HHIII16s", bytes(b[:ENTRY_SIZE]))
        return cls(crc, ccrc, off, size, flags, name_raw)


def format_entry(e: Entry, indent: str = "  ") -> str:
    lines = [
        f"{indent}name        : {e.name!r}",
        f"{indent}entry_crc16 : 0x{e.crc16:04x}  ([0:2] = CRC16(entry[2:32]))",
        f"{indent}content_crc : 0x{e.content_crc:04x}  ([2:4])",
        f"{indent}offset      : 0x{e.offset:x}  ([4:8])",
        f"{indent}size        : 0x{e.size:x} ({e.size})  ([8:12])",
        f"{indent}flags       : 0x{e.flags:08x}  ([12:16])",
        f"{indent}name_raw    : {e.name_raw.hex(' ')}",
    ]
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Разбор / сборка .ufw
# --------------------------------------------------------------------------- #

class UfwError(Exception):
    pass


def _parse_ufw_header(raw: bytes):
    if len(raw) < UFW_HEADER_SIZE:
        raise UfwError("файл короче 64-байтного заголовка .ufw")
    e1 = Entry.from_bytes(raw[0:32])
    e2 = Entry.from_bytes(raw[32:64])
    return e1, e2


def verify_ufw(raw: bytes) -> dict:
    """Проверить .ufw и вернуть словарь с записями и результатами проверок."""
    e1, e2 = _parse_ufw_header(raw)
    body_masked = raw[UFW_HEADER_SIZE:]
    checks = {}

    checks["entry1_crc16"] = (crc16(raw[2:32]) == e1.crc16)
    checks["entry2_crc16"] = (crc16(raw[34:64]) == e2.crc16)
    checks["entry1_name_update_data"] = (e1.name == "update_data")
    checks["entry2_name_app_core"] = (e2.name == "app_core")
    checks["entry1_offset_0x20"] = (e1.offset == 0x20)
    checks["entry2_offset_0x40"] = (e2.offset == 0x40)
    # update_data: size = полный размер файла (end offset), содержимое = raw[0x20:]
    # app_core:    size = длина тела (raw[0x40:]), конец = 0x40 + size = len(raw)
    checks["entry1_size_eq_filelen"] = (e1.size == len(raw))
    checks["entry2_size_eq_bodylen"] = (e2.size == len(raw) - 0x40)
    c1 = crc16(raw[0x20:])
    c2 = crc16(raw[0x40:])
    checks["update_data_content_crc"] = (c1 == e1.content_crc)
    checks["app_core_content_crc"] = (c2 == e2.content_crc)

    return {
        "len": len(raw),
        "entry1": e1,
        "entry2": e2,
        "calc_content_crc_update_data": c1,
        "calc_content_crc_app_core": c2,
        "checks": checks,
        "ok": all(checks.values()),
    }


def decode_ufw(raw: bytes, xor_body: bool = True) -> dict:
    """Разобрать .ufw; вернуть записи, расшифрованное тело и результаты проверок."""
    info = verify_ufw(raw)
    info["masked_body"] = raw[0x40:]
    info["decoded"] = xor_with_keystream(raw[0x40:]) if xor_body else raw[0x40:]
    try:
        info["inner"] = analyze_inner(info["decoded"])
    except UfwError as exc:
        info["inner"] = {"ok": False, "error": str(exc)}
    return info


def encode_ufw(decoded: bytes, template_raw: bytes | None = None) -> bytes:
    """Собрать .ufw из расшифрованного тела app_core.

    Заголовок: flags/offset/name_raw берутся из template_raw (если задан),
    иначе - значения по умолчанию из оригинала 2.2.12.
    Все CRC16 и размеры пересчитываются.
    """
    if template_raw is not None:
        t1, t2 = _parse_ufw_header(template_raw)
        off1, off2 = t1.offset, t2.offset
        flags1, flags2 = t1.flags, t2.flags
        name1, name2 = t1.name_raw, t2.name_raw
    else:
        off1, flags1, name1 = DEFAULT_ENTRY1["offset"], DEFAULT_ENTRY1["flags"], DEFAULT_ENTRY1["name_raw"]
        off2, flags2, name2 = DEFAULT_ENTRY2["offset"], DEFAULT_ENTRY2["flags"], DEFAULT_ENTRY2["name_raw"]

    if off1 != 0x20 or off2 != 0x40:
        raise UfwError(f"неожиданные offset в шаблоне: update_data=0x{off1:x}, app_core=0x{off2:x} "
                       f"(ожидались 0x20 и 0x40)")

    masked = xor_with_keystream(decoded)
    total = UFW_HEADER_SIZE + len(masked)
    raw = bytearray(total)
    raw[0x40:] = masked

    # --- запись 2: app_core ---
    e2 = Entry(
        crc16=0,
        content_crc=crc16(raw[0x40:]),
        offset=off2,
        size=len(decoded),        # длина тела; конец = 0x40 + size = total
        flags=flags2,
        name_raw=name2,
    )
    raw[0x20:0x40] = e2.to_bytes()

    # --- запись 1: update_data ---
    e1 = Entry(
        crc16=0,
        content_crc=crc16(raw[0x20:]),  # entry2 + masked body
        offset=off1,
        size=total,                     # end offset = полный размер файла
        flags=flags1,
        name_raw=name1,
    )
    raw[0x00:0x20] = e1.to_bytes()
    return bytes(raw)


# --------------------------------------------------------------------------- #
# Внутренние CRC16 расшифрованного образа (app_area_head / app.bin / cfg / ui_res)
# --------------------------------------------------------------------------- #

def _entry_name(e: Entry) -> str:
    return e.name


def analyze_inner(dec: bytes, fix: bool = False) -> dict:
    """Проверить (и при fix=True - пересчитать) CRC16 внутри расшифрованного тела.

    Возвращает словарь с описанием областей; при fix=True модифицирует dec (bytearray).
    """
    if not isinstance(dec, (bytes, bytearray)):
        raise TypeError("dec must be bytes/bytearray")
    if len(dec) < 0x120:
        raise UfwError("расшифрованное тело слишком короткое")
    buf = dec if fix else bytes(dec)
    changes = []

    head = Entry.from_bytes(buf[0:32])
    if head.name != INNER_AREA_HEAD_NAME:
        raise UfwError(f"по смещению 0 ожидалась запись {INNER_AREA_HEAD_NAME!r}, найдено {head.name!r}")

    area_end = head.size
    if not (0x20 < area_end <= len(buf)):
        raise UfwError(f"app_area_head.size=0x{area_end:x} вне диапазона (len=0x{len(buf):x})")

    report = {"head": None, "entries": [], "ok": True, "changes": changes}

    # --- записи внутри app_area_head ---
    # ВАЖНО: сам app_area_head (slot 0) обрабатываем ПОСЛЕДНИМ, т.к. его content CRC
    # покрывает записи app.bin/cfg_tool.bin из слотов 0x20.. и должен считаться
    # уже после пересчёта их полей.
    for slot in sorted(INNER_ENTRY_SLOTS, key=lambda s: (s == 0, s)):
        e = Entry.from_bytes(buf[slot:slot + 32])
        if e.name_raw == b"\xff" * 16 or e.name == "":
            continue
        rec = {
            "slot": slot,
            "name": e.name,
            "entry_crc_stored": e.crc16,
            "entry_crc_calc": crc16(buf[slot + 2:slot + 32]),
            "entry_crc_ok": None,
            "content_crc_stored": e.content_crc,
            "content_crc_calc": None,
            "content_range": None,
            "kind": None,
        }
        rec["entry_crc_ok"] = (rec["entry_crc_stored"] == rec["entry_crc_calc"])

        flags_low = e.flags & 0xFF
        if slot == 0:
            # сам app_area_head: content = [0x20, area_end)
            rec["kind"] = "area_head"
            rec["content_range"] = (0x20, area_end)
            cc = crc16(buf[0x20:area_end])
            rec["content_crc_calc"] = cc
            rec["content_crc_ok"] = (cc == e.content_crc)
            if fix:
                old_entry_crc, old_content_crc = e.crc16, e.content_crc
                e.content_crc = cc
                e.crc16 = crc16(e.body())
                buf[0:32] = e.to_bytes(fix_entry_crc=True)
                if old_entry_crc != e.crc16 or old_content_crc != cc:
                    changes.append(f"app_area_head: content_crc 0x{old_content_crc:04x}->0x{cc:04x}, "
                                   f"entry_crc 0x{old_entry_crc:04x}->0x{e.crc16:04x}")
                rec["entry_crc_ok"] = True
                rec["content_crc_ok"] = True
                rec["content_crc_stored"] = cc
                rec["entry_crc_stored"] = e.crc16
        elif flags_low == 0x82:
            # файловая запись: content = [offset, offset+size)
            rec["kind"] = "file"
            a, b = e.offset, e.offset + e.size
            rec["content_range"] = (a, b)
            if b > len(buf):
                raise UfwError(f"запись {e.name!r}: диапазон 0x{a:x}..0x{b:x} выходит за len=0x{len(buf):x}")
            cc = crc16(buf[a:b])
            rec["content_crc_calc"] = cc
            rec["content_crc_ok"] = (cc == e.content_crc)
            if fix:
                old_entry_crc, old_content_crc = e.crc16, e.content_crc
                if not rec["content_crc_ok"]:
                    changes.append(f"{e.name}: content_crc 0x{old_content_crc:04x}->0x{cc:04x}")
                e.content_crc = cc
                e.crc16 = crc16(e.body())
                buf[slot:slot + 32] = e.to_bytes(fix_entry_crc=True)
                if old_entry_crc != e.crc16 and rec["content_crc_ok"]:
                    changes.append(f"{e.name}: entry_crc 0x{old_entry_crc:04x}->0x{e.crc16:04x}")
                rec["entry_crc_ok"] = True
                rec["content_crc_ok"] = True
                rec["content_crc_stored"] = cc
                rec["entry_crc_stored"] = e.crc16
        else:
            # служебные записи (VM/PRCT/BTIF/EXIF): content_crc=0xffff, проверяем только entry CRC
            rec["kind"] = "runtime"
            rec["content_crc_ok"] = (e.content_crc == 0xFFFF)
            if fix and not rec["entry_crc_ok"]:
                # не трогаем содержимое, но чиним CRC самой записи
                e.crc16 = crc16(e.body())
                buf[slot:slot + 32] = e.to_bytes(fix_entry_crc=True)
                rec["entry_crc_ok"] = True
                changes.append(f"{e.name}: entry_crc fixed")

        if not (rec["entry_crc_ok"] and rec["content_crc_ok"]):
            report["ok"] = False
        report["entries"].append(rec)

    # --- отдельная область ui_res сразу после app_area_head (только проверка/починка) ---
    ui_off = area_end
    if ui_off + 32 <= len(buf):
        ue = Entry.from_bytes(buf[ui_off:ui_off + 32])
        if ue.name == "ui_res":
            rec = {
                "slot": ui_off, "name": ue.name, "kind": "separate_area_head",
                "entry_crc_stored": ue.crc16,
                "entry_crc_calc": crc16(buf[ui_off + 2:ui_off + 32]),
                "content_crc_stored": ue.content_crc,
                "content_crc_calc": None, "content_range": None,
            }
            rec["entry_crc_ok"] = (rec["entry_crc_stored"] == rec["entry_crc_calc"])
            a, b = ui_off + 0x20, ui_off + ue.size
            if b <= len(buf):
                rec["content_range"] = (a, b)
                cc = crc16(buf[a:b])
                rec["content_crc_calc"] = cc
                rec["content_crc_ok"] = (cc == ue.content_crc)
            else:
                rec["content_crc_ok"] = False
            if not (rec["entry_crc_ok"] and rec["content_crc_ok"]):
                report["ok"] = False
            if fix and (not rec["entry_crc_ok"] or not rec["content_crc_ok"]):
                if rec["content_crc_calc"] is not None:
                    ue.content_crc = rec["content_crc_calc"]
                ue.crc16 = crc16(ue.body())
                buf[ui_off:ui_off + 32] = ue.to_bytes(fix_entry_crc=True)
                rec["entry_crc_ok"] = True
                rec["content_crc_ok"] = True
                changes.append("ui_res: CRC16 fixed")
            report["ui_res"] = rec

    report["ok"] = all(
        (r["entry_crc_ok"] and r.get("content_crc_ok", True)) for r in report["entries"]
    ) and (report.get("ui_res") is None or
           (report["ui_res"]["entry_crc_ok"] and report["ui_res"].get("content_crc_ok", True)))

    report["head"] = {
        "name": head.name,
        "area_end": area_end,
        "entry_crc_stored": head.crc16,
        "content_crc_stored": head.content_crc,
    }
    return report


def fix_inner_bytes(dec: bytes) -> tuple[bytes, list[str]]:
    buf = bytearray(dec)
    rep = analyze_inner(buf, fix=True)
    return bytes(buf), rep["changes"]


# --------------------------------------------------------------------------- #
# Высокоуровневые операции
# --------------------------------------------------------------------------- #

def unpack_ufw(ufw_path: Path, out_path: Path | None = None, header_path: Path | None = None) -> dict:
    raw = ufw_path.read_bytes()
    info = decode_ufw(raw)
    if not info["ok"]:
        bad = [k for k, v in info["checks"].items() if not v]
        print(f"[!] ВНИМАНИЕ: проверки заголовка .ufw не прошли: {', '.join(bad)}", file=sys.stderr)
    if out_path is None:
        out_path = ufw_path.with_suffix(".app_core.bin")
    out_path.write_bytes(info["decoded"])
    if header_path is not None:
        header_path.write_bytes(raw[:UFW_HEADER_SIZE])
    info["out_path"] = out_path
    return info


def pack_ufw(dec_path: Path, out_path: Path, template_path: Path | None = None,
             inner_fix: bool = True, allow_resize: bool = False) -> dict:
    dec = dec_path.read_bytes()
    template_raw = None
    if template_path is not None and template_path.exists():
        template_raw = template_path.read_bytes()
        orig_dec_len = len(template_raw) - 0x40
        if len(dec) != orig_dec_len:
            if not allow_resize:
                raise UfwError(
                    f"длина расшифрованного тела {len(dec):#x} отличается от оригинальной "
                    f"{orig_dec_len:#x}; изменение длины сдвигает cfg_tool/ui_res и требует "
                    f"пересчёта offset'ов внутри образа (используйте --allow-resize только если "
                    f"вы сами обновили app_area_head и все смещения)")
            print(f"[!] --allow-resize: длина тела {len(dec):#x} != {orig_dec_len:#x}; "
                  f"внутренние offset'ы app_area_head не пересчитывались", file=sys.stderr)

    before = len(dec)
    if inner_fix:
        dec_fixed, changes = fix_inner_bytes(dec)
    else:
        buf = bytearray(dec)
        rep = analyze_inner(buf, fix=False)
        if not rep["ok"]:
            raise UfwError("CRC16 внутри расшифрованного тела неверны (запустите fix-inner или "
                           "уберите --no-inner-fix)")
        dec_fixed, changes = bytes(buf), []

    out = encode_ufw(dec_fixed, template_raw)
    out_path.write_bytes(out)

    # контрольная проверка результата
    chk = verify_ufw(out)
    if not chk["ok"]:
        bad = [k for k, v in chk["checks"].items() if not v]
        raise UfwError(f"после сборки не прошли проверки: {bad}")

    info = decode_ufw(out)
    return {
        "out_path": out_path,
        "len": len(out),
        "changes": changes,
        "decoded_len_before": before,
        "decoded_len_after": len(dec_fixed),
        "ufw_info": info,
    }


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def _print_inner(rep: dict):
    print("  Внутренние CRC16 (расшифрованный образ):")
    for r in rep.get("entries", []):
        st_e = "OK" if r["entry_crc_ok"] else "BAD"
        st_c = "OK" if r.get("content_crc_ok", True) else "BAD"
        rng = r.get("content_range")
        rng_s = f"[0x{rng[0]:x}:0x{rng[1]:x})" if rng else "-"
        cc = f"0x{r['content_crc_calc']:04x}" if r.get("content_crc_calc") is not None else "-"
        print(f"    {r['name']:16s} slot=0x{r['slot']:02x} kind={r['kind']:8s} "
              f"entry_crc=0x{r['entry_crc_stored']:04x} {st_e:3s} | "
              f"content_crc=0x{r['content_crc_stored']:04x} calc={cc} {st_c:3s} range={rng_s}")
    ui = rep.get("ui_res")
    if ui:
        st_e = "OK" if ui["entry_crc_ok"] else "BAD"
        st_c = "OK" if ui.get("content_crc_ok", True) else "BAD"
        cc = f"0x{ui['content_crc_calc']:04x}" if ui.get("content_crc_calc") is not None else "-"
        print(f"    {ui['name']:16s} slot=0x{ui['slot']:x} (отдельная область) entry_crc {st_e} "
              f"content_crc=0x{ui['content_crc_stored']:04x} calc={cc} {st_c}")


def cmd_info(args) -> int:
    raw = Path(args.ufw).read_bytes()
    info = decode_ufw(raw)
    print(f"Файл: {args.ufw}  ({info['len']} байт = 0x{info['len']:x})")
    e1, e2 = info["entry1"], info["entry2"]
    print("Запись 1 (update_data):")
    print(format_entry(e1))
    print("Запись 2 (app_core):")
    print(format_entry(e2))
    print("Проверки заголовка .ufw:")
    for k, v in info["checks"].items():
        print(f"  {k:28s}: {'OK' if v else 'FAIL'}")
    print(f"  content CRC update_data: stored=0x{e1.content_crc:04x} calc=0x{info['calc_content_crc_update_data']:04x}")
    print(f"  content CRC app_core   : stored=0x{e2.content_crc:04x} calc=0x{info['calc_content_crc_app_core']:04x}")
    print(f"  Размер расшифрованного тела: {len(info['decoded'])} байт (0x{len(info['decoded']):x})")
    print(f"  Итог заголовка .ufw: {'OK' if info['ok'] else 'FAIL'}")
    rep = info.get("inner", {})
    if "entries" in rep:
        _print_inner(rep)
        print(f"  Итог внутренних CRC16: {'OK' if rep['ok'] else 'FAIL'}")
    else:
        print(f"  Внутренние CRC16: не проанализированы ({rep.get('error')})")
    return 0 if (info["ok"] and rep.get("ok", False)) else 1


def cmd_unpack(args) -> int:
    ufw_path = Path(args.ufw)
    out_path = Path(args.out) if args.out else ufw_path.with_suffix(".app_core.bin")
    header_path = Path(args.header_out) if args.header_out else None
    info = unpack_ufw(ufw_path, out_path, header_path)
    print(f"[+] Расшифрованное тело app_core: {out_path} ({len(info['decoded'])} байт)")
    if header_path:
        print(f"[+] Заголовок .ufw (64 Б): {header_path}")
    print(f"    update_data: offset=0x{info['entry1'].offset:x} size=0x{info['entry1'].size:x} "
          f"flags=0x{info['entry1'].flags:08x} content_crc=0x{info['entry1'].content_crc:04x} "
          f"entry_crc=0x{info['entry1'].crc16:04x}")
    print(f"    app_core   : offset=0x{info['entry2'].offset:x} size=0x{info['entry2'].size:x} "
          f"flags=0x{info['entry2'].flags:08x} content_crc=0x{info['entry2'].content_crc:04x} "
          f"entry_crc=0x{info['entry2'].crc16:04x}")
    print(f"    заголовок .ufw: {'OK' if info['ok'] else 'FAIL'}; "
          f"внутренние CRC16: {'OK' if info.get('inner', {}).get('ok') else 'FAIL'}")
    return 0 if info["ok"] else 1


def cmd_pack(args) -> int:
    dec_path = Path(args.decoded)
    out_path = Path(args.out)
    template = Path(args.template) if args.template else DEFAULT_ORIG_UFW
    if not template.exists():
        print(f"[i] шаблон {template} не найден - используются flags/имена по умолчанию", file=sys.stderr)
        template = None
    res = pack_ufw(dec_path, out_path, template, inner_fix=not args.no_inner_fix,
                   allow_resize=args.allow_resize)
    print(f"[+] Собран .ufw: {out_path} ({res['len']} байт)")
    if res["changes"]:
        print("    Пересчитаны внутренние CRC16:")
        for c in res["changes"]:
            print("      -", c)
    else:
        print("    Внутренние CRC16 уже были корректны (изменений не потребовалось)")
    u = res["ufw_info"]
    print(f"    update_data: entry_crc=0x{u['entry1'].crc16:04x} content_crc=0x{u['entry1'].content_crc:04x} "
          f"size=0x{u['entry1'].size:x} flags=0x{u['entry1'].flags:08x}")
    print(f"    app_core   : entry_crc=0x{u['entry2'].crc16:04x} content_crc=0x{u['entry2'].content_crc:04x} "
          f"size=0x{u['entry2'].size:x} flags=0x{u['entry2'].flags:08x}")
    print(f"    Проверка: заголовок {'OK' if u['ok'] else 'FAIL'}; "
          f"внутренние CRC16 {'OK' if u.get('inner', {}).get('ok') else 'FAIL'}")
    return 0 if (u["ok"] and u.get("inner", {}).get("ok")) else 1


def cmd_verify_inner(args) -> int:
    dec = Path(args.decoded).read_bytes()
    rep = analyze_inner(dec, fix=False)
    print(f"Файл: {args.decoded} ({len(dec)} байт = 0x{len(dec):x})")
    _print_inner(rep)
    print(f"Итог: {'OK' if rep['ok'] else 'FAIL'}")
    return 0 if rep["ok"] else 1


def cmd_fix_inner(args) -> int:
    dec = Path(args.decoded).read_bytes()
    fixed, changes = fix_inner_bytes(dec)
    out_path = Path(args.out)
    out_path.write_bytes(fixed)
    rep = analyze_inner(fixed, fix=False)
    print(f"[+] Записан: {out_path} ({len(fixed)} байт), CRC16: {'OK' if rep['ok'] else 'FAIL'}")
    if changes:
        for c in changes:
            print("    -", c)
    else:
        print("    изменений не потребовалось (CRC16 уже были верны)")
    return 0 if rep["ok"] else 1


def cmd_selftest(args) -> int:
    orig_path = Path(args.orig) if args.orig else DEFAULT_ORIG_UFW
    if not orig_path.exists():
        print(f"[-] Не найден оригинальный .ufw: {orig_path}", file=sys.stderr)
        return 2
    raw = orig_path.read_bytes()
    print(f"[1] Оригинал: {orig_path} ({len(raw)} байт = 0x{len(raw):x})")

    # 1) проверки оригинала
    info = decode_ufw(raw)
    for k, v in info["checks"].items():
        print(f"    {k:28s}: {'OK' if v else 'FAIL'}")
    assert info["ok"], "оригинальный .ufw не прошёл проверки заголовка"
    dec = info["decoded"]
    rep = info["inner"]
    assert rep["ok"], "внутренние CRC16 оригинала неверны"
    e0 = Entry.from_bytes(dec[0:32])
    e_app = Entry.from_bytes(dec[0x20:0x40])
    e_cfg = Entry.from_bytes(dec[0x40:0x60])
    print(f"    app_area_head: content_crc=0x{e0.content_crc:04x} (expect 0x1b1b), "
          f"range=[0x20:0x{e0.size:x}]")
    print(f"    app.bin      : content_crc=0x{e_app.content_crc:04x} (expect 0x666d), "
          f"range=[0x{e_app.offset:x}:0x{e_app.offset + e_app.size:x}] size=0x{e_app.size:x}")
    print(f"    cfg_tool.bin : content_crc=0x{e_cfg.content_crc:04x} (expect 0x2e75)")
    assert e0.content_crc == 0x1B1B and e_app.content_crc == 0x666D and e_cfg.content_crc == 0x2E75

    # 2) round-trip: pack(unpack(orig)) == orig
    repacked = encode_ufw(dec, template_raw=raw)
    print(f"[2] round-trip pack(unpack(orig)) == orig: {repacked == raw} "
          f"({len(repacked)} vs {len(raw)} байт)")
    assert repacked == raw, "round-trip не совпал"
    assert decode_ufw(repacked)["decoded"] == dec

    # 3) модификация 1 байта в области app.bin
    mod = bytearray(dec)
    pos = e_app.offset + 0x10000  # внутри app.bin (код/данные)
    old = mod[pos]
    mod[pos] ^= 0x01
    mod_bytes, changes = fix_inner_bytes(bytes(mod))
    print(f"[3] Изменён 1 байт в app.bin: dec[0x{pos:x}] 0x{old:02x} -> 0x{mod_bytes[pos]:02x}")
    print("    Пересчитанные внутренние CRC16:")
    for c in changes:
        print("      -", c)
    assert len(changes) >= 2, "ожидались изменения app.bin и app_area_head"

    ufw_mod = encode_ufw(mod_bytes, template_raw=raw)
    assert len(ufw_mod) == len(raw)
    chk = decode_ufw(ufw_mod)
    assert chk["ok"], "заголовок модифицированного .ufw не прошёл проверки"
    assert chk["decoded"] == mod_bytes, "unpack(pack(mod)) != mod"
    assert chk["inner"]["ok"], "внутренние CRC16 модифицированного образа неверны"
    assert chk["entry1"].size == len(ufw_mod)
    assert chk["entry2"].size == len(mod_bytes)
    ne0 = Entry.from_bytes(mod_bytes[0:32])
    ne_app = Entry.from_bytes(mod_bytes[0x20:0x40])
    assert ne_app.content_crc == crc16(mod_bytes[e_app.offset:e_app.offset + e_app.size])
    assert ne0.content_crc == crc16(mod_bytes[0x20:ne0.size])
    assert ne_app.content_crc != e_app.content_crc
    assert ne0.content_crc != e0.content_crc
    # app_core/update_data content CRC в .ufw тоже изменились и верны
    assert chk["entry2"].content_crc != info["entry2"].content_crc
    assert chk["entry1"].content_crc != info["entry1"].content_crc
    print(f"    Новый .ufw: update_data content_crc=0x{chk['entry1'].content_crc:04x} "
          f"entry_crc=0x{chk['entry1'].crc16:04x}; app_core content_crc=0x{chk['entry2'].content_crc:04x} "
          f"entry_crc=0x{chk['entry2'].crc16:04x}")
    print(f"    app.bin content_crc=0x{ne_app.content_crc:04x}, app_area_head content_crc=0x{ne0.content_crc:04x}")
    print("    decode(pack(mod)) == mod, все CRC16 OK")

    # 4) негативные проверки: порча байта тела ловится content CRC
    bad = bytearray(raw)
    bad[0x40 + 0x1234] ^= 0x01
    bad_info = verify_ufw(bytes(bad))
    assert not bad_info["ok"] and not bad_info["checks"]["app_core_content_crc"]
    bad_hdr = bytearray(raw)
    bad_hdr[16] ^= 0x20  # имя update_data
    assert not verify_ufw(bytes(bad_hdr))["ok"]
    print("[4] Негативные проверки (порча тела / заголовка) ловятся: OK")

    # 5) маска
    k = gen_keystream()
    print(f"[5] Маска: {len(k)} байт, первые 16: {k[:16].hex(' ')}")
    print("SELFTEST OK")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Tilta Nucleus Nano II .ufw packer/unpacker (CRC16-XMODEM + XOR mask)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("info", help="показать заголовок .ufw и проверить CRC")
    s.add_argument("ufw")
    s.set_defaults(func=cmd_info)

    s = sub.add_parser("unpack", help="извлечь расшифрованное тело app_core")
    s.add_argument("ufw")
    s.add_argument("-o", "--out", help="куда записать decoded (по умолчанию <ufw>.app_core.bin)")
    s.add_argument("--header-out", help="опционально сохранить 64-байтный заголовок .ufw")
    s.set_defaults(func=cmd_unpack)

    s = sub.add_parser("pack", help="собрать .ufw из расшифрованного (в т.ч. модифицированного) тела")
    s.add_argument("decoded")
    s.add_argument("-o", "--out", required=True, help="выходной .ufw")
    s.add_argument("--template", help="оригинальный .ufw для flags/имён (по умолчанию update-ota-2.2.12.ufw)")
    s.add_argument("--no-inner-fix", action="store_true",
                   help="не исправлять внутренние CRC16, а требовать их корректности")
    s.add_argument("--allow-resize", action="store_true",
                   help="разрешить тело другой длины (опасно: offset'ы внутри образа не пересчитываются)")
    s.set_defaults(func=cmd_pack)

    s = sub.add_parser("verify-inner", help="проверить CRC16 внутри расшифрованного тела")
    s.add_argument("decoded")
    s.set_defaults(func=cmd_verify_inner)

    s = sub.add_parser("fix-inner", help="пересчитать CRC16 внутри расшифрованного тела")
    s.add_argument("decoded")
    s.add_argument("-o", "--out", required=True)
    s.set_defaults(func=cmd_fix_inner)

    s = sub.add_parser("selftest", help="самопроверка на оригинальном .ufw")
    s.add_argument("--orig", help="путь к оригинальному .ufw")
    s.set_defaults(func=cmd_selftest)

    return p


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except UfwError as exc:
        print(f"[-] Ошибка: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
