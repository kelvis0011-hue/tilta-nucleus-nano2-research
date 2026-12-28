#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
apply_sony_patch.py [normal|cave] — build modified image for Tilta Nucleus Nano II hand wheel:
Sony ZV-E1 BLE REC toggle on the physical REC button.

Variants:
  normal: code appended after decoded image end (0x69229b pad, blob @0x69229c, XIP 0x0269229c),
          body grows by 1+len(blob); packed with ufw_tool.py --allow-resize.
  cave:   code placed inside F_GB2312.PIX data at decoded 0x570374 (XIP 0x02570374), same body size
          as original; ui_res content CRC16 is recalculated by ufw_tool.py.
"""
import pathlib, struct, sys, json, subprocess

ROOT = pathlib.Path(r'<PROJECT_ROOT>')
ORIG_DEC = ROOT / 'tilta-nano2-ota' / 'decoded-full.bin'
ORIG_UFW = ROOT / 'tilta-nano2-ota' / 'update-ota-2.2.12.ufw'
PATCH_DIR = ROOT / 'tilta-nano2-patch' / 'work' / 'patch'
SB_DIR = ROOT / 'tilta-nano2-patch' / 'work' / 'sony_ble'
UFW_TOOL = ROOT / 'tilta-nano2-patch' / 'work' / 'ufw_tool.py'

VARIANT = sys.argv[1] if len(sys.argv) > 1 else 'normal'

CALL_SITES = [0x48C94, 0x48D0E, 0x48D3A]        # calls of key_event_handler in key state machine (0x4048c2a)
CONN_CFG_OFF = 0x52BA7C                           # image const client_conn_cfg_t (XIP 0x0252BA7C)
MATCH_CFG_OFF = 0x55ED48                          # SDRAM copy source (SDRAM 0x04001048, XIP 0x0255ED48)
MATCH_NAME_OFF = 0x55ED50                         # SDRAM 0x04001050 (string "ZV-E1")
UUID_TABLE_OFF = 0x526244                         # XIP 0x02526244, 5 x 40 bytes
TIMER_CB_OFF = 0x46988                            # 30 ms UI timer callback literal 0x0204a8a2 -> sony_zoom_tick
STOPSCAN_OFF = 0xA360                             # 0x400a360 bt_ble_scan_disable entry: rts (skip stock stop-scan at boot!)
ROCKER_HOOK_OFF = 0x44CA4                         # NWSD parser store ctx[2377]=rocker + r0=1 -> far call sony_zoom_feed

# ВАЖНО (исправлено в v2): в прошивке services.uuid128/characteristic.uuid128 хранятся в
# КАНОНИЧЕСКОМ (текстовом) порядке байт, как в SDK-примерах:
#   {0x00,0x00,0xF5,0x30,0x12,0x12,0xEF,0xDE,...} = 0000f530-1212-efde-1523-785feabcd123
# и как BMPCC-сервис в таблице образа (291d567a-6d75-11e6-8b77-86f30ca893d3).
# Sony 8000ff00-ff00-ffff-ffff-ffffffffffff -> canonical bytes:
SONY_SVC128 = bytes.fromhex('80 00 ff 00 ff 00 ff ff ff ff ff ff ff ff ff ff')


def build_uuid_entry(chr16, opt_type, svc16=0, chr128=None):
    b = bytearray(40)
    struct.pack_into('<HH', b, 0, svc16, chr16)
    b[4:20] = SONY_SVC128
    b[20:36] = chr128 if chr128 is not None else bytes(16)
    struct.pack_into('<H', b, 36, opt_type)
    b[38] = 0
    b[39] = 0
    return bytes(b)


CHR_FF01_128 = bytes.fromhex('00 00 ff 01 00 00 10 00 80 00 00 80 5f 9b 34 fb')
CHR_FF02_128 = bytes.fromhex('00 00 ff 02 00 00 10 00 80 00 00 80 5f 9b 34 fb')


def main():
    if VARIANT == 'normal':
        suffix = ''
        blob_file_off = 0x69229C
        out_dec = PATCH_DIR / 'decoded_sony_v4.bin'
        out_ufw = PATCH_DIR / 'update-ota-sony-v4.ufw'
        allow_resize = True
    elif VARIANT == 'cave':
        suffix = '_cave'
        blob_file_off = 0x570374
        out_dec = PATCH_DIR / 'decoded_sony_v4_cave.bin'
        out_ufw = PATCH_DIR / 'update-ota-sony-v4-cave.ufw'
        allow_resize = False
    else:
        raise SystemExit('variant must be normal or cave')

    dec = bytearray(ORIG_DEC.read_bytes())
    assert len(dec) == 0x69229B, hex(len(dec))
    syms = json.loads((SB_DIR / ('sony_ble_fw%s_syms.json' % suffix)).read_text())
    blob = (SB_DIR / ('sony_ble_fw%s.bin' % suffix)).read_bytes()
    print('variant', VARIANT, 'blob size', len(blob), hex(len(blob)))
    for s in ('sony_key_event', 'sony_event_cb', 'sony_report_cb', 'sony_zoom_tick', 'sony_zoom_feed'):
        assert s in syms, s
        print('  sym %-16s 0x%08x' % (s, syms[s]))

    # 1) hook call sites -> far call sony_key_event + nop; emulate [r8+0]=r5 in wrapper
    for off in CALL_SITES:
        orig = bytes(dec[off:off + 8])
        assert orig[:2] == b'\xbf\xea' and orig[4:8] == b'\xd0\xec\x81\x50', (hex(off), orig.hex())
        site_xip = 0x02000000 + off
        rel = (syms['sony_key_event'] - (site_xip + 6)) & 0xFFFFFFFF
        patch = b'\x80\xff' + struct.pack('<I', rel) + b'\x00\x00'
        dec[off:off + 8] = patch
        print('patched call site 0x%x: %s -> %s (rel=0x%08x)' % (off, orig.hex(), patch.hex(), rel))

    # 2) client_conn_cfg_t (image const @0x52BA7C)
    cfg = bytes(dec[CONN_CFG_OFF:CONN_CFG_OFF + 20])
    assert cfg == bytes.fromhex('4810000401050000446252025a480702e6480702'), cfg.hex()
    c = bytearray(cfg)
    c[5] = 4  # search_uuid_cnt (v2: 4 entries: ff01 chr16/chr128, ff02 chr16/chr128)
    struct.pack_into('<I', c, 12, syms['sony_report_cb'])
    struct.pack_into('<I', c, 16, syms['sony_event_cb'])
    dec[CONN_CFG_OFF:CONN_CFG_OFF + 20] = c
    print('patched client_conn_cfg:', c.hex())

    # 3) match cfg (SDRAM copy source decoded 0x55ED48): BY_NAME "ZV-E1"
    m = bytes(dec[MATCH_CFG_OFF:MATCH_CFG_OFF + 8])
    assert m == bytes.fromhex('02013f0050100004'), m.hex()
    mm = bytearray(m)
    mm[2] = 5  # compare_data_len = strlen("ZV-E1")
    dec[MATCH_CFG_OFF:MATCH_CFG_OFF + 8] = mm
    dec[MATCH_NAME_OFF:MATCH_NAME_OFF + 6] = b'ZV-E1\x00'
    print('patched match cfg:', mm.hex(), 'name @0x%x' % MATCH_NAME_OFF)

    # 4) uuid table (canonical UUID byte order! see SONY_SVC128 comment)
    e0 = build_uuid_entry(0xff01, 0x0008)                     # ff01 via uuid16 WRITE
    e1 = build_uuid_entry(0x0000, 0x0008, chr128=CHR_FF01_128)  # ff01 via uuid128 WRITE (fallback)
    e2 = build_uuid_entry(0xff02, 0x0010)                     # ff02 via uuid16 NOTIFY
    e3 = build_uuid_entry(0x0000, 0x0010, chr128=CHR_FF02_128)  # ff02 via uuid128 NOTIFY (fallback)
    dec[UUID_TABLE_OFF:UUID_TABLE_OFF + 40] = e0
    dec[UUID_TABLE_OFF + 40:UUID_TABLE_OFF + 80] = e1
    dec[UUID_TABLE_OFF + 80:UUID_TABLE_OFF + 120] = e2
    dec[UUID_TABLE_OFF + 120:UUID_TABLE_OFF + 160] = e3
    dec[UUID_TABLE_OFF + 160:UUID_TABLE_OFF + 200] = bytes(40)
    print('patched uuid table @0x%x: 4 entries (ff01 WRITE chr16+chr128, ff02 NOTIFY chr16+chr128)' % UUID_TABLE_OFF)

    # 4b) hook 30-ms UI timer callback: 0x0204a8a2 -> sony_zoom_tick (auto-start LE + zoom poll)
    orig_cb = bytes(dec[TIMER_CB_OFF:TIMER_CB_OFF + 4])
    assert orig_cb == bytes.fromhex('a2a80402'), orig_cb.hex()
    dec[TIMER_CB_OFF:TIMER_CB_OFF + 4] = struct.pack('<I', syms['sony_zoom_tick'])
    print('patched 30ms timer cb @0x%x: %s -> %08x' % (TIMER_CB_OFF, orig_cb.hex(), syms['sony_zoom_tick']))

    # 4c) BT autostart: neutralise stock stop-scan function 0x400a360 (called at app_main tail right
    # after btstack init, which killed the scan that BT_STATUS_INIT_OK handler (0x40825dc) had enabled).
    # Replace first instruction [--sp]=rets (10 04) with rts (80 00): function returns immediately.
    orig_ss = bytes(dec[STOPSCAN_OFF:STOPSCAN_OFF + 2])
    assert orig_ss == bytes.fromhex('1004'), orig_ss.hex()
    dec[STOPSCAN_OFF:STOPSCAN_OFF + 2] = bytes.fromhex('8000')
    print('patched stop-scan fn 0x400a360 entry: 1004 -> 8000 (rts)')

    # 4d) NWSD parser hook: ctx[2377]=rocker; r0=1  -> far call sony_zoom_feed (returns r0=1, r1=flags)
    orig_rk = bytes(dec[ROCKER_HOOK_OFF:ROCKER_HOOK_OFF + 6])
    assert orig_rk == bytes.fromhex('d8ec9b024021'), orig_rk.hex()
    site_xip = 0x02000000 + ROCKER_HOOK_OFF
    rel = (syms['sony_zoom_feed'] - (site_xip + 6)) & 0xFFFFFFFF
    patch = b'\x80\xff' + struct.pack('<I', rel)
    dec[ROCKER_HOOK_OFF:ROCKER_HOOK_OFF + 6] = patch
    print('patched NWSD rocker hook @0x%x: %s -> %s (target 0x%08x)' % (ROCKER_HOOK_OFF, orig_rk.hex(), patch.hex(), syms['sony_zoom_feed']))

    # 5) place code blob
    if VARIANT == 'normal':
        assert len(dec) == 0x69229B
        dec += b'\x00' + blob
        assert len(dec) == blob_file_off + len(blob)
    else:
        assert blob_file_off + len(blob) < 0x69229B
        dec[blob_file_off:blob_file_off + len(blob)] = blob
    print('decoded len = 0x%x (%d)' % (len(dec), len(dec)))

    PATCH_DIR.mkdir(parents=True, exist_ok=True)
    out_dec.write_bytes(bytes(dec))
    print('wrote', out_dec)

    cmd = [sys.executable, str(UFW_TOOL), 'pack', str(out_dec), '-o', str(out_ufw), '--template', str(ORIG_UFW)]
    if allow_resize:
        cmd.append('--allow-resize')
    r = subprocess.run(cmd, capture_output=True, text=True, errors='replace')
    print(r.stdout)
    if r.returncode != 0:
        print(r.stderr)
        sys.exit(r.returncode)
    print('wrote', out_ufw, out_ufw.stat().st_size, 'bytes')

    r = subprocess.run([sys.executable, str(UFW_TOOL), 'info', str(out_ufw)],
                       capture_output=True, text=True, errors='replace')
    print(r.stdout[-1800:])


if __name__ == '__main__':
    main()
