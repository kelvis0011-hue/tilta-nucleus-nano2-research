#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""apply_v9.py — v9 = v8 + pc_link retry-bind (no NET_STATE==5 gate). minimal stable base (v2 REC + manual BT) + pc_link UDP bridge.
Patches: key call sites -> sony_key_event; conn cfg; match cfg ZV-E1; uuid table;
0xa360 proper hook (push rets; far call pc_boot_hook; pop pc) + NOP rest.
NO timer hook, NO rocker hook, NO UI/Wi-Fi/OTA NOPs, NO OTA entry hook.
Outputs: work/patch/decoded_sony_v9.bin, update-ota-sony-v9.ufw
"""
import json, pathlib, struct, subprocess, sys

ROOT = pathlib.Path(r'<PROJECT_ROOT>')
ORIG_DEC = ROOT / 'tilta-nano2-ota' / 'decoded-full.bin'
ORIG_UFW = ROOT / 'tilta-nano2-ota' / 'update-ota-2.2.12.ufw'
PATCH_DIR = ROOT / 'tilta-nano2-patch' / 'work' / 'patch'
PCL_OUT = ROOT / 'tilta-nano2-patch' / 'work' / 'pc_link' / 'out'
UFW_TOOL = ROOT / 'tilta-nano2-patch' / 'work' / 'ufw_tool.py'

CALL_SITES = [0x48C94, 0x48D0E, 0x48D3A]
CONN_CFG_OFF = 0x52BA7C
MATCH_CFG_OFF = 0x55ED48
MATCH_NAME_OFF = 0x55ED50
UUID_TABLE_OFF = 0x526244
BOOT_HOOK_OFF = 0xA360
BOOT_HOOK_LEN = 0x22  # 0xa360..0xa381

SONY_SVC128 = bytes.fromhex('80 00 ff 00 ff 00 ff ff ff ff ff ff ff ff ff ff')
CHR_FF01_128 = bytes.fromhex('00 00 ff 01 00 00 10 00 80 00 00 80 5f 9b 34 fb')
CHR_FF02_128 = bytes.fromhex('00 00 ff 02 00 00 10 00 80 00 00 80 5f 9b 34 fb')


def build_uuid_entry(chr16, opt_type, svc16=0, chr128=None):
    b = bytearray(40)
    struct.pack_into('<HH', b, 0, svc16, chr16)
    b[4:20] = SONY_SVC128
    b[20:36] = chr128 if chr128 is not None else bytes(16)
    struct.pack_into('<H', b, 36, opt_type)
    return bytes(b)


def main():
    dec = bytearray(ORIG_DEC.read_bytes())
    assert len(dec) == 0x69229B, hex(len(dec))
    syms = json.loads((PCL_OUT / 'pc_fw_syms.json').read_text())
    blob = (PCL_OUT / 'pc_fw.bin').read_bytes()
    print('blob size', len(blob), hex(len(blob)))
    for s in ('sony_key_event', 'sony_event_cb', 'sony_report_cb', 'pc_boot_hook'):
        assert s in syms, s
        print('  sym %-18s 0x%08x' % (s, syms[s]))

    for off in CALL_SITES:
        orig = bytes(dec[off:off + 8])
        assert orig[:2] == b'\xbf\xea' and orig[4:8] == b'\xd0\xec\x81\x50', (hex(off), orig.hex())
        rel = (syms['sony_key_event'] - (0x02000000 + off + 6)) & 0xFFFFFFFF
        dec[off:off + 8] = b'\x80\xff' + struct.pack('<I', rel) + b'\x00\x00'
    print('patched key call sites')

    cfg = bytes(dec[CONN_CFG_OFF:CONN_CFG_OFF + 20])
    assert cfg == bytes.fromhex('4810000401050000446252025a480702e6480702'), cfg.hex()
    c = bytearray(cfg)
    c[5] = 4
    struct.pack_into('<I', c, 12, syms['sony_report_cb'])
    struct.pack_into('<I', c, 16, syms['sony_event_cb'])
    dec[CONN_CFG_OFF:CONN_CFG_OFF + 20] = c
    print('patched client_conn_cfg')

    m = bytes(dec[MATCH_CFG_OFF:MATCH_CFG_OFF + 8])
    assert m == bytes.fromhex('02013f0050100004'), m.hex()
    mm = bytearray(m)
    mm[2] = 5
    dec[MATCH_CFG_OFF:MATCH_CFG_OFF + 8] = mm
    dec[MATCH_NAME_OFF:MATCH_NAME_OFF + 6] = b'ZV-E1\x00'
    print('patched match cfg')

    dec[UUID_TABLE_OFF:UUID_TABLE_OFF + 40] = build_uuid_entry(0xff01, 0x0008)
    dec[UUID_TABLE_OFF + 40:UUID_TABLE_OFF + 80] = build_uuid_entry(0x0000, 0x0008, chr128=CHR_FF01_128)
    dec[UUID_TABLE_OFF + 80:UUID_TABLE_OFF + 120] = build_uuid_entry(0xff02, 0x0010)
    dec[UUID_TABLE_OFF + 120:UUID_TABLE_OFF + 160] = build_uuid_entry(0x0000, 0x0010, chr128=CHR_FF02_128)
    dec[UUID_TABLE_OFF + 160:UUID_TABLE_OFF + 200] = bytes(40)
    print('patched uuid table')

    # proper hook at 0x400a360 (bt_ble_scan_disable, called at app_main tail):
    #   [--sp] = rets ; far call pc_boot_hook ; pc = [sp++] ; NOP fill
    assert bytes(dec[BOOT_HOOK_OFF:BOOT_HOOK_OFF + 2]) == bytes.fromhex('1004')
    assert bytes(dec[BOOT_HOOK_OFF + BOOT_HOOK_LEN - 2:BOOT_HOOK_OFF + BOOT_HOOK_LEN]) == bytes.fromhex('0004')
    site_xip = 0x02000000 + BOOT_HOOK_OFF + 2
    rel = (syms['pc_boot_hook'] - (site_xip + 6)) & 0xFFFFFFFF
    hook = b'\x10\x04' + b'\x80\xff' + struct.pack('<I', rel) + b'\x00\x04'
    hook += bytes(BOOT_HOOK_LEN - len(hook))
    dec[BOOT_HOOK_OFF:BOOT_HOOK_OFF + BOOT_HOOK_LEN] = hook
    print('patched 0x400a360 -> pc_boot_hook (0x%08x)' % syms['pc_boot_hook'])

    assert len(dec) == 0x69229B
    dec += b'\x00' + blob
    out_dec = PATCH_DIR / 'decoded_sony_v9.bin'
    out_ufw = PATCH_DIR / 'update-ota-sony-v9.ufw'
    out_dec.write_bytes(bytes(dec))
    print('decoded len = 0x%x (%d)' % (len(dec), len(dec)))

    cmd = [sys.executable, str(UFW_TOOL), 'pack', str(out_dec), '-o', str(out_ufw),
           '--template', str(ORIG_UFW), '--allow-resize']
    r = subprocess.run(cmd, capture_output=True, text=True, errors='replace')
    print(r.stdout[-300:])
    if r.returncode != 0:
        print(r.stderr); sys.exit(r.returncode)
    r = subprocess.run([sys.executable, str(UFW_TOOL), 'info', str(out_ufw)],
                       capture_output=True, text=True, errors='replace')
    print(r.stdout[-500:])
    if 'Итог заголовка .ufw: OK' not in r.stdout or 'Итог внутренних CRC16: OK' not in r.stdout:
        print('CRC CHECK FAILED'); sys.exit(1)
    print('wrote', out_ufw, out_ufw.stat().st_size)


if __name__ == '__main__':
    main()

