#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""apply_pc_patch.py — build v5 image = sony_ble v4 fixes + pc_link UDP server (OTA-window start).
Outputs: work/pc_link/out/decoded_pc_v5.bin, update-ota-pc-v5.ufw
"""
import json, pathlib, struct, subprocess, sys

ROOT = pathlib.Path(r'<PROJECT_ROOT>')
ORIG_DEC = ROOT / 'tilta-nano2-ota' / 'decoded-full.bin'
ORIG_UFW = ROOT / 'tilta-nano2-ota' / 'update-ota-2.2.12.ufw'
PCL = ROOT / 'tilta-nano2-patch' / 'work' / 'pc_link'
OUT = PCL / 'out'
UFW_TOOL = ROOT / 'tilta-nano2-patch' / 'work' / 'ufw_tool.py'

CALL_SITES = [0x48C94, 0x48D0E, 0x48D3A]
CONN_CFG_OFF = 0x52BA7C
MATCH_CFG_OFF = 0x55ED48
MATCH_NAME_OFF = 0x55ED50
UUID_TABLE_OFF = 0x526244
TIMER_CB_OFF = 0x46988
STOPSCAN_OFF = 0xA360                             # VA 0x400a360 (called at app_main tail after btstack init): now -> sony_bt_boot_hook (enables BT like menu toggle)
UI_ENABLE_PATCH_OFF = 0x4AD18                     # VA 0x404ad18: UI settings apply loop `r0 = r1` -> NOP, force ble_module_enable(1)
ROCKER_HOOK_OFF = 0x44CA4                         # NWSD parser store ctx[2377]=rocker + r0=1 -> far call sony_zoom_feed
OTA_ENTRY_IMM_OFF = 0x6D7C2
UI_BLE_OFF_CALL_OFF = 0x3FBB6      # VA 0x403fbb6: UI builder calls ble_module_enable(0) at startup -> NOP
UI_BLE_OFF_ORIG = bytes.fromhex('bfea0eee')
WIFI_LE_OFF = [0x70A9A, 0x70AA6, 0x70AAC]
WIFI_LE_ORIG = [bytes.fromhex('beea2966'), bytes.fromhex('beeae465'), bytes.fromhex('beea4c66')]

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
    syms = json.loads((OUT / 'pc_fw_syms.json').read_text())
    blob = (OUT / 'pc_fw.bin').read_bytes()
    print('blob size', len(blob), hex(len(blob)))
    for s in ('sony_key_event', 'sony_event_cb', 'sony_report_cb', 'sony_zoom_tick', 'sony_zoom_feed',
              'sony_bt_boot_hook', 'pc_link_task_entry'):
        assert s in syms, s
        print('  sym %-20s 0x%08x' % (s, syms[s]))

    # 1) key_event_handler call sites -> far call sony_key_event + nop
    for off in CALL_SITES:
        orig = bytes(dec[off:off + 8])
        assert orig[:2] == b'\xbf\xea' and orig[4:8] == b'\xd0\xec\x81\x50', (hex(off), orig.hex())
        rel = (syms['sony_key_event'] - (0x02000000 + off + 6)) & 0xFFFFFFFF
        dec[off:off + 8] = b'\x80\xff' + struct.pack('<I', rel) + b'\x00\x00'
    print('patched key call sites')

    # 2) client_conn_cfg_t
    cfg = bytes(dec[CONN_CFG_OFF:CONN_CFG_OFF + 20])
    assert cfg == bytes.fromhex('4810000401050000446252025a480702e6480702'), cfg.hex()
    c = bytearray(cfg)
    c[5] = 4
    struct.pack_into('<I', c, 12, syms['sony_report_cb'])
    struct.pack_into('<I', c, 16, syms['sony_event_cb'])
    dec[CONN_CFG_OFF:CONN_CFG_OFF + 20] = c
    print('patched client_conn_cfg')

    # 3) match cfg "ZV-E1"
    m = bytes(dec[MATCH_CFG_OFF:MATCH_CFG_OFF + 8])
    assert m == bytes.fromhex('02013f0050100004'), m.hex()
    mm = bytearray(m)
    mm[2] = 5
    dec[MATCH_CFG_OFF:MATCH_CFG_OFF + 8] = mm
    dec[MATCH_NAME_OFF:MATCH_NAME_OFF + 6] = b'ZV-E1\x00'
    print('patched match cfg')

    # 4) uuid table (canonical order)
    dec[UUID_TABLE_OFF:UUID_TABLE_OFF + 40] = build_uuid_entry(0xff01, 0x0008)
    dec[UUID_TABLE_OFF + 40:UUID_TABLE_OFF + 80] = build_uuid_entry(0x0000, 0x0008, chr128=CHR_FF01_128)
    dec[UUID_TABLE_OFF + 80:UUID_TABLE_OFF + 120] = build_uuid_entry(0xff02, 0x0010)
    dec[UUID_TABLE_OFF + 120:UUID_TABLE_OFF + 160] = build_uuid_entry(0x0000, 0x0010, chr128=CHR_FF02_128)
    dec[UUID_TABLE_OFF + 160:UUID_TABLE_OFF + 200] = bytes(40)
    print('patched uuid table')

    # 5) 30ms timer callback -> sony_zoom_tick
    assert bytes(dec[TIMER_CB_OFF:TIMER_CB_OFF + 4]) == bytes.fromhex('a2a80402')
    dec[TIMER_CB_OFF:TIMER_CB_OFF + 4] = struct.pack('<I', syms['sony_zoom_tick'])
    print('patched timer cb')

    # 6) replace stock bt_ble_scan_disable (0x400a360, called at app_main tail right after btstack init)
    # with sony_bt_boot_hook: does ble_module_enable(1) = ble_trans_module_enable(1)+ble_client_module_enable(1),
    # i.e. exactly what the manual Bluetooth menu toggle does -> radio/scan start at boot.
    assert bytes(dec[STOPSCAN_OFF:STOPSCAN_OFF + 6]) == bytes.fromhex('100440e0af22'), dec[STOPSCAN_OFF:STOPSCAN_OFF + 6].hex()
    rel = (syms['sony_bt_boot_hook'] - (0x02000000 + STOPSCAN_OFF + 6)) & 0xFFFFFFFF
    dec[STOPSCAN_OFF:STOPSCAN_OFF + 6] = b'\x80\xff' + struct.pack('<I', rel)
    print('patched 0x400a360 -> sony_bt_boot_hook (0x%08x)' % syms['sony_bt_boot_hook'])

    # 6b) UI settings apply loop: force ble_module_enable(1) (NOP `r0 = r1` at 0x404ad18 so r0 stays 1)
    assert bytes(dec[UI_ENABLE_PATCH_OFF:UI_ENABLE_PATCH_OFF + 2]) == bytes.fromhex('1016')
    dec[UI_ENABLE_PATCH_OFF:UI_ENABLE_PATCH_OFF + 2] = bytes(2)
    print('patched UI apply loop 0x404ad18: force BT enable')

    # 7) NWSD rocker hook -> far call sony_zoom_feed
    assert bytes(dec[ROCKER_HOOK_OFF:ROCKER_HOOK_OFF + 6]) == bytes.fromhex('d8ec9b024021')
    rel = (syms['sony_zoom_feed'] - (0x02000000 + ROCKER_HOOK_OFF + 6)) & 0xFFFFFFFF
    dec[ROCKER_HOOK_OFF:ROCKER_HOOK_OFF + 6] = b'\x80\xff' + struct.pack('<I', rel)
    print('patched NWSD rocker hook')

    # 8) OTA task entry pointer -> pc_link_task_entry
    old = struct.unpack_from('<I', dec, OTA_ENTRY_IMM_OFF)[0]
    assert old == 0x02070A60, hex(old)
    struct.pack_into('<I', dec, OTA_ENTRY_IMM_OFF, syms['pc_link_task_entry'])
    print('patched OTA task entry -> 0x%08x' % syms['pc_link_task_entry'])

    # 8b) UI page builder at startup calls ble_module_enable(0) (0x403d7d6) — it disabled the LE
    # client (and cleared bonding) right after boot, which is why Bluetooth was OFF after reboot.
    # NOP that call so the scan enabled by BT_STATUS_INIT_OK handler stays active.
    got = bytes(dec[UI_BLE_OFF_CALL_OFF:UI_BLE_OFF_CALL_OFF + 4])
    assert got == UI_BLE_OFF_ORIG, got.hex()
    dec[UI_BLE_OFF_CALL_OFF:UI_BLE_OFF_CALL_OFF + 4] = bytes(4)
    print('NOPed UI startup ble_module_enable(0) call at 0x403fbb6')

    # 9) Wi-Fi task: keep LE client alive (NOP client_disconnect / ble_trans_module_enable(0) / ble_client_module_enable(0))
    for off, orig in zip(WIFI_LE_OFF, WIFI_LE_ORIG):
        got = bytes(dec[off:off + 4])
        assert got == orig, (hex(off), got.hex(), orig.hex())
        dec[off:off + 4] = bytes(4)
    print('NOPed Wi-Fi LE-off calls at 0x70a9a/0x70aa6/0x70aac')

    # 10) append blob after decoded end
    assert len(dec) == 0x69229B
    dec += b'\x00' + blob
    print('decoded len = 0x%x (%d)' % (len(dec), len(dec)))
    out_dec = OUT / 'decoded_pc_v6.bin'
    out_ufw = OUT / 'update-ota-pc-v6.ufw'
    out_dec.write_bytes(bytes(dec))

    cmd = [sys.executable, str(UFW_TOOL), 'pack', str(out_dec), '-o', str(out_ufw),
           '--template', str(ORIG_UFW), '--allow-resize']
    r = subprocess.run(cmd, capture_output=True, text=True, errors='replace')
    print(r.stdout[-600:])
    if r.returncode != 0:
        print(r.stderr)
        sys.exit(r.returncode)
    print('wrote', out_ufw, out_ufw.stat().st_size)
    r = subprocess.run([sys.executable, str(UFW_TOOL), 'info', str(out_ufw)],
                       capture_output=True, text=True, errors='replace')
    tail = r.stdout[-1400:]
    print(tail)
    if 'Итог заголовка .ufw: OK' not in r.stdout or 'Итог внутренних CRC16: OK' not in r.stdout:
        print('CRC CHECK FAILED')
        sys.exit(1)


if __name__ == '__main__':
    main()
