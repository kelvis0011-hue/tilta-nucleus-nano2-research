# Technical Notes — 260410 Port (Publish-Safe)

**Scope:** offline static reverse-engineering notes for Tilta Nucleus Nano II Hand Wheel-M firmware **260410** (JieLi AC79NN/WL82 family), for Sony ZV-E1 REC-over-BLE patch research.

**Not included:** proprietary firmware binaries/dumps, `.ufw` images, SDK binaries, keys, MAC addresses, personal data, local paths.  
**Status:** OFFLINE ONLY / NOT READY / NOT SAFE TO FLASH. Final audit date: 2026-12-31; project closed/archived. No 260410 candidate was installed.

> **Final corrections (2026-12-31):** handle values FF02=42, CCCD=43, FF01=45 match real Windows GATT value handles (declaration handles 41/44 are not an off-by-one); camera matching in the v2 path is by name ZV-E1 (BY_NAME, mode bit 2), not BY_TAG. See 260410_port_update.md for the final audit summary (loader/XIP, dump/recovery, runtime contexts/locking, BLE confirmation and behaviour-parity blockers).

---

## 1) Address spaces / conventions

- **Decoded image offset**: offset in decrypted `app_core` payload.
- **XIP address**: `0x02000000 + decoded_offset` (code pointers/callback tables commonly use this).
- **VA / runtime address (disassembly view)**: `0x04000000 + decoded_offset` in analyzed ELF mapping.
- Do not reuse 2.2.12 addresses on 260410; only reuse logic after re-validation.

## 2) Confirmed 260410 BLE anchors

### Context / connection handles
- BLE client context base: `0x04159840`
- Active CID: `ctx[+3]` (byte)
- Connection handle table: `ctx + 96 + 2*CID` (u16)
- Original sender reference: `VA 0x04002E34`

### Dispatcher (critical)
- Correct dispatcher target used by real 260410 sender: **`VA 0x0454018C` / `XIP 0x0254018C`**
- Observed callsites in sender:
  - op28/type2 preflight (capacity check path)
  - op26/type5 ATT write
- Incorrect candidate mapping: `0x02554156` (must not be used)

### BLE module / state helpers (confirmed use)
- `ble_client_module_enable(...)`: used by 260410 OTA/start path (`0x04036E86` mapping used in analysis)
- `get_ble_work_state(...)`: `0x02002EBC` mapping observed

## 3) REC key path (260410)

### Descriptor table / slots
- Descriptor table: `0x025183C8`
- Slot descriptors (RAM): `0x04000D50` (slot0), `0x04000D88` (slot1), `0x04000DC0` (slot2)
- Slot callbacks read key bits from BLE/UI context (`0x04159840 + 9144/9145/9146`):
  - slot0: `0x04040B3E` reads `b[ctx+9144]`
  - slot1: `0x04040B54` reads `b[ctx+9145]`
  - slot2: `0x04040B6A` reads `b[ctx+9146]`
- Scanner: `0x04040F90` iterates slots and dispatches through key handler path `0x04040DE6`

### Interpretation
- This is a strong structural match to 2.2.12 slot0/REC behavior.
- Physical label mapping (`slot0 == KEY1-REC` printed on case) is still not proven offline.

## 4) BLE events / packet shapes (audit notes)

- Callback ABI observed as `(event, packet, size)` style in analyzed path.
- Event 4: carries UUID/value-handle related data (size observed as 8 in analyzed path).
- Event 5: search/profile completion related (size observed as 2 in analyzed path).
- Event ordering (4/5) is not guaranteed; code must tolerate both orders.
- Report callback payload boundaries/lifetime were not fully proven for 260410; unsafe parsing should remain disabled until proven.

## 5) OTA / update path anchors (260410)

- `http_upgrade_start` task entry: `0x04067E04`
- Observed behavior:
  - waits for `ctx[1901] == 5`
  - disables BLE client module (`ble_client_module_enable(0)`)
  - starts OTA worker `0x0406907E`
- OTA-adjacent calls/helpers seen around path: `0x0400DF6E`, `0x0400B8C0`, `0x0400EB2C`
- Strings present: `update-ota.ufw`, `UPDATE %s`
- 2.2.12 USB/UDISK markers not found in 260410: `tt_udisk_mon`, `HOST_OTA`, `SLAV_OTA`, `TILTA UDISK`, `usb_update_mode`, `start lba` (path likely renamed/restructured)

## 6) RAM layout / state placement

### Confirmed
- BSS end: `0x0416860C`
- Heap start (allocator use): `0x04168620`
- 20-byte gap `0x0416860C..0x04168620` is alignment padding before heap (strong evidence), but not a formally proven free scratch area.

### Safer candidate design (evaluated)
- Reserve patch state at old heap boundary and move BSS end + heap start by 32 bytes (aligned), so allocator starts after reserved state.
- This requires consistent updates to all real heap-start/BSS-end references and CRT-clear assumptions.

### Risk
- Any computed/indirect pointer use into gap region is not fully excluded without complete proof.
- State init assumptions must match actual runtime clear/ownership behavior.

## 7) Packaging / loader placement (260410)

### Inner image map (original decoded image)
- `app.bin`: `[0x120, 0x55B02C)`
- `cfg_tool.bin`: `[0x55B02C, 0x55B1AB)`
- `app_area_head` end: `0x55B1AB`
- `ui_res` follows after `app_area_head` area end

### Key finding
- Appending code after original EOF can produce a structurally CRC-valid package, but **CRC/round-trip does not prove 260410 loader/updater acceptance or executable mapping**.

### Boundary reference
- Direct 32-bit XIP literal to old app/cfg boundary observed at file `0x5502B8` (VA `0x045502B8`): `0x0255B02C` (must be kept consistent in any boundary-shift layout).

### Placement options (research only)
- **EOF tail append:** simple, but not proven loadable on 260410 (only family precedent from 2.2.12 v2).
- **Insert into app.bin and shift cfg/ui:** structurally consistent in staging experiments, but requires loader/SDFILE/updater acceptance proof on 260410.

## 8) Known blocking issues (must remain open until proven)

1. **Callback/worker synchronization** (context unknown, no proven atomic/lock contract).
2. **No camera ACK** (BLE write success is local acceptance, not camera execution confirmation).
3. **DOWN/UP transaction ambiguity** on reconnect/break; fail-closed policy avoids blind replay but can deadlock without proven recovery.
4. **Loader/updater acceptance on 260410** for modified layout.
5. **Physical REC key identity** not directly proven (slot mapping is strong).
6. **Recovery path not physically validated** (USB_KEY/UBOOT + full A/B dump).

## 9) Safe validation checklist (before any on-device attempt)

### Static/build
- [ ] Rebuild from reviewed source only (isolated output)
- [ ] Verify symbol map / dispatcher target = `0x0254018C`
- [ ] Verify hook targets and callsites by disassembly
- [ ] Verify no unexpected sections (`.data/.bss`) in patch blob
- [ ] Verify state size/layout assumptions
- [ ] Verify manifest/CRC/round-trip checks
- [ ] Verify placement is inside a loader-proven executable range

### Runtime-safety design
- [ ] Proven callback/worker synchronization model
- [ ] Bounded retry/fail-closed policy documented
- [ ] Reconnect/drop behavior defined for in-flight DOWN/UP
- [ ] No blind toggle replay after ambiguous send

### Recovery/readiness
- [ ] Full flash dump A/B obtained and hash-verified
- [ ] No-menu recovery path tested (or explicitly accepted risk)
- [ ] Rollback image and exact steps prepared
- [ ] Test plan includes stop conditions (any anomaly = stop)

## 10) Practical recommendations

- Treat every 260410 address as untrusted until re-proven.
- Prefer small, isolated changes and disassembly-verified builds.
- Keep “structurally valid package” and “safe to flash” as different states.
- Do not publish proprietary binaries/dumps/keys or personal identifiers.
