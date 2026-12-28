#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Small helpers for working with the UTF-8 pi32v2 disassembly text.

The disassembly is produced separately from app.bin with the JieLi pi32v2
toolchain (llvm-objdump) and converted from UTF-16LE to UTF-8. This module
does not include the disassembly itself.

Set APP_DIS to the path of app_dis_utf8.txt (default: ./app_dis_utf8.txt).
"""

import os
import re
import sys

DIS_PATH = os.environ.get("APP_DIS", "app_dis_utf8.txt")

_pat = re.compile(r"^\s*([0-9a-fA-F]+):\s+((?:[0-9a-f]{2} )+)\s*(.*)$")
_ins = None
_write_re = re.compile(r"^r(\d+)\s*(\+=|-=|\*=|/=|&=|\|=|\^=|=)\s*(.*)$")


def load(path: str | None = None):
    """Load [(addr, text), ...] from the disassembly file."""
    global _ins
    if _ins is None:
        arr = []
        with open(path or DIS_PATH, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                m = _pat.match(line)
                if m:
                    arr.append((int(m.group(1), 16), m.group(3).strip()))
        _ins = arr
    return _ins


def is_boundary(text: str) -> bool:
    return (
        text.startswith("{pc")
        or text.startswith("[--sp] = {rets")
        or text.startswith("[--sp] = {returns")
        or text.startswith("rets")
        or text.startswith("return")
    )


class Resolver:
    """Resolve a register's last write before a position (simple linear scan)."""

    def __init__(self, ins=None, limit=1500):
        self.ins = ins if ins is not None else load()
        self.limit = limit
        self.memo = {}

    def prev_write(self, reg: int, pos: int):
        ins = self.ins
        j = pos - 1
        lim = self.limit
        while j >= 0 and pos - j <= lim:
            text = ins[j][1]
            m = _write_re.match(text)
            if m and int(m.group(1)) == reg:
                return j, m.group(2), m.group(3), text
            j -= 1
        return None

    def resolve(self, reg: int, pos: int, depth: int = 0):
        if depth > 14:
            return None
        key = (reg, pos)
        if key in self.memo:
            return self.memo[key]
        pw = self.prev_write(reg, pos)
        if pw is None:
            self.memo[key] = None
            return None
        idx, op, rhs, text = pw
        m = re.match(r"^(0x[0-9a-fA-F]+|\d+)$", rhs.strip())
        if m:
            val = int(rhs.strip(), 0)
        else:
            val = None
        res = {"index": idx, "addr": self.ins[idx][0], "op": op, "rhs": rhs, "text": text, "imm": val}
        self.memo[key] = res
        return res


def find_calls_to(target: int, ins=None):
    """Return indices of instructions calling target address."""
    ins = ins if ins is not None else load()
    res = []
    pat = re.compile(r"call\s+.*:\s*([0-9a-fA-F]+)\b")
    for i, (addr, text) in enumerate(ins):
        m = pat.search(text)
        if m and int(m.group(1), 16) == target:
            res.append(i)
    return res


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: disasm_tools.py <address-hex> [reg] [context]")
        raise SystemExit(2)
    addr = int(sys.argv[1], 16)
    ins = load()
    for i, (a, text) in enumerate(ins):
        if a == addr:
            lo = max(0, i - 5)
            hi = min(len(ins), i + 6)
            for j in range(lo, hi):
                mark = ">>" if j == i else "  "
                print(f"{mark} {ins[j][0]:08x}: {ins[j][1]}")
            break
    else:
        print("address not found")
