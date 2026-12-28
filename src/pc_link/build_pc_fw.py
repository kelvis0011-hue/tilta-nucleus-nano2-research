#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_pc_fw.py — combined XIP blob: sony_ble_fw.c + pc_link_udp.c (base 0x0269229c)."""
import json, pathlib, re, shutil, subprocess, sys

ROOT = pathlib.Path(r'<PROJECT_ROOT>')
PATCH = ROOT / 'tilta-nano2-patch'
WORK = PATCH / 'work' / 'pc_link'
SRC = WORK / 'src'
SB = PATCH / 'work' / 'sony_ble'
TC = PATCH / 'tools' / 'jl-tc' / r'C$\JL\pi32\bin'
TMP = pathlib.Path(r'<WORK_DIR>\pc_link_build')
OUT = WORK / 'out'
BASE = 0x0269229C

DEFSYMS = {
    'printf': 0x02001a08,
    'client_operation_send': 0x02002db2,
    'bt_ble_scan_enable': 0x02002e46,
    'ble_client_module_enable': 0x0203d748,
    'ble_module_enable': 0x0203d7d6,
    'get_ble_work_state': 0x02002e3a,
    'key_event_handler': 0x020489a2,
    'orig_ui_timer_30ms': 0x0204a8a2,
    'os_time_dly': 0x03c07a7a,
    'os_task_create': 0x03c0904a,
    'ota_task_orig': 0x02070a60,
    'lwip_socket': 0x020738f0,
    'lwip_bind': 0x02073b88,
    'lwip_recvfrom': 0x020a93be,
    'lwip_sendto': 0x02074000,
    'lwip_close': 0x02074148,
    'lwip_fcntl': 0x0209dce0,
    'lwip_setsockopt': 0x02073c44,
}

SOURCES = [('sony_ble_fw.c', SB / 'sony_ble_fw.c'), ('pc_link_udp.c', SRC / 'pc_link_udp.c')]
REQUIRED = ['sony_key_event', 'sony_event_cb', 'sony_report_cb', 'sony_zoom_tick', 'sony_zoom_feed',
            'sony_bt_boot_hook', 'pc_boot_hook', 'pc_link_task', 'sony_ble_raw']


def run(args):
    r = subprocess.run(args, capture_output=True, text=True, errors='replace')
    out = (r.stdout or '') + (r.stderr or '')
    if r.returncode != 0:
        print('CMD FAIL', args[0])
        print(out[:5000])
        sys.exit(1)
    return out


def main():
    TMP.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    objs = []
    for name, src in SOURCES:
        shutil.copyfile(src, TMP / name)
        obj = TMP / (name + '.o')
        run([str(TC / 'clang.exe'), '-target', 'pi32v2', '-mcpu=r3', '-Oz',
             '-mllvm', '-pi32v2-large-program=true', '-ffreestanding', '-fno-builtin',
             '-fno-stack-protector', '-w', '-c', str(TMP / name), '-o', str(obj)])
        objs.append(str(obj))
    ld = TMP / 'fw_pc.ld'
    ld.write_text('''ENTRY(pc_link_task_entry)
SECTIONS {
  . = 0x%08x;
  .text : { *(.text*) *(.rodata*) *(.rodata.*) }
  /DISCARD/ : { *(.bss*) *(COMMON) *(.data*) *(.comment) *(.note*) *(.llvm_addrsig) *(.ARM*) }
}
''' % BASE)
    elf = TMP / 'fw_pc.elf'
    binp = TMP / 'fw_pc.bin'
    ldargs = [str(TC / 'pi32v2-ld.exe'), '-T', str(ld)]
    for k, v in DEFSYMS.items():
        ldargs += ['--defsym', '%s=0x%x' % (k, v)]
    ldargs += ['-o', str(elf)] + objs
    run(ldargs)
    nm = run([str(TC / 'llvm-nm.exe'), '-n', str(elf)])
    # fail on .bss/.data symbols
    bad = []
    syms = {}
    for ln in nm.splitlines():
        parts = ln.split()
        if len(parts) >= 2:
            try:
                addr = int(parts[0], 16)
            except ValueError:
                continue
            name = parts[-1]
            if len(parts) >= 3 and parts[1] in ('b', 'B', 'd', 'D', 'g', 'G', 's', 'S', 'C'):
                bad.append(ln)
            syms[name] = addr
    if bad:
        print('FORBIDDEN .bss/.data symbols:', bad)
        sys.exit(1)
    for s in REQUIRED:
        if s not in syms:
            print('MISSING symbol', s)
            sys.exit(1)
    run([str(TC / 'llvm-objcopy.exe'), '-O', 'binary', '-j', '.text', str(elf), str(binp)])
    blob = binp.read_bytes()
    shutil.copyfile(binp, OUT / 'pc_fw.bin')
    (OUT / 'pc_fw_syms.json').write_text(json.dumps(syms, indent=1))
    print('blob size', len(blob), hex(len(blob)))
    print('syms:', {k: hex(v) for k, v in syms.items() if k.startswith('sony') or k.startswith('pc_')})


if __name__ == '__main__':
    main()
