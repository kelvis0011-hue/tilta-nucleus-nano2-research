# Tilta Nucleus Nano II (Hand Wheel-M, 260410) — research update (2026-12-31, closed)

This note is a **publish-safe** summary of offline reverse-engineering findings for porting the Sony ZV-E1 BLE REC patch from the older 2.2.12-based work to firmware **260410**.

**Status:** research only / project closed. **No safe/installable 260410 firmware is released here.** No device was flashed as part of this update; active development stopped after the final audit.

## Safety / legal scope

- No proprietary Tilta `.ufw` images, raw `app_core` dumps, SDK binaries, keys, MAC addresses, personal data, or local machine paths are included.
- Findings are based on static/offline analysis and isolated build experiments.
- Any future firmware candidate must be treated as unsafe until loader acceptance, runtime behavior, and recovery are proven.

## Confirmed (260410)

### BLE client / dispatcher
- BLE client context base: `0x04159840`.
- Active connection CID: byte at `ctx+3`.
- Live connection handle table: `ctx+96 + 2*CID`.
- Real sender (`VA 0x04002E34`) uses BLE dispatcher **`VA 0x0454018C` / XIP `0x0254018C`**:
  - op28/type2 preflight (`remaining` capacity check)
  - op26/type5 ATT write
- `0x02554156` is **not** the correct 260410 dispatcher target (wrong mapping found during audit).

### Key / REC input path
- Slot descriptor table: `0x025183C8` -> RAM descriptors `0x04000D50/0x04000D88/0x04000DC0`.
- Slot callbacks read REC/key bits from BLE/UI context:
  - slot0: `b[0x04159840 + 9144]` (`0x04040B3E`)
  - slot1: `+9145`
  - slot2: `+9146`
- Scanner `0x04040F90` dispatches through key handler path (`0x04040DE6`).
- This strongly matches the 2.2.12 slot0/REC mapping, but **physical “KEY1-REC” label on the device is not proven offline**.

### OTA / USB anchors
- Wi-Fi OTA task entry: `http_upgrade_start` `0x04067E04`.
- It waits for `ctx[1901] == 5`, disables BLE client module (`ble_client_module_enable(0)`), then starts OTA worker `0x0406907E`.
- OTA-adjacent helpers/calls observed around this path: `0x0400DF6E`, `0x0400B8C0`, `0x0400EB2C`.
- Strings present in 260410 image: `update-ota.ufw`, `UPDATE %s`.
- 2.2.12 USB/UDISK marker strings were not found in 260410 (`tt_udisk_mon`, `HOST_OTA`/`SLAV_OTA`, `TILTA UDISK`, `usb_update_mode`, `start lba`), suggesting a renamed/restructured USB update path.

### RAM / state placement
- BSS end: `0x0416860C`; heap start used by allocator: `0x04168620`.
- Real 32-bit references to `0x04168620` were found in diagnostic/allocator code; the 20-byte gap before heap is alignment padding, but **not formally proven safe for arbitrary use**.
- A safer candidate layout was evaluated: reserve state at the old heap boundary and move BSS end / heap start by 32 bytes (aligned), so allocator starts after reserved state.
- Fixed BLE pool/list metadata was found in lower BSS (not overlapping reserved state in the evaluated layout), but full pointer/computed-write proof is still required.

### Packaging / loader placement (important)
- The 260410 inner package map (decoded image): `app.bin` `[0x120, 0x55B02C)`, `cfg_tool.bin` `[0x55B02C, 0x55B1AB)`, `app_area_head` ends at `0x55B1AB`, `ui_res` follows.
- Appending patch code after original EOF can produce CRC-valid containers but is **not proven loadable** for 260410.
- A structurally valid staging experiment was made by inserting blob at end of `app.bin` and shifting `cfg_tool.bin`/`ui_res` with manifest/CRC updates.
- The only direct 32-bit code literal found for old app/cfg boundary was XIP `0x0255B02C` (file offset `0x5502B8`), and it must be updated consistently in that layout.
- v2 (2.2.12) used an EOF tail and was reportedly installed successfully on that family, which is supporting evidence only; **260410 loader/updater/SDFILE acceptance is still not proven**.

## Not proven / open blockers

1. **BLE callback context & synchronization**: callback execution context and serialization vs worker are not proven. Shared-state race/TOCTOU remains possible.
2. **Camera action confirmation**: successful dispatcher/write result means local queue/operation acceptance, not confirmed camera REC execution.
3. **Split DOWN/UP transaction safety**: disconnect/reconnect around DOWN/UP can create ambiguous state; fail-closed avoids blind replay but needs proven recovery.
4. **Loader acceptance (260410)**: enlarged `app.bin` / shifted cfg/ui / tail placement not proven on 260410 bootloader/updater path.
5. **Physical key identity**: slot0 mapping is strong, but “KEY1-REC” physical label not directly proven.
6. **Recovery readiness**: full flash dump and no-menu UBOOT/USB_KEY recovery path were not physically validated in this project run.


## Final audit update (2026-12-31)

- Isolated candidate set r17 was verified as byte-reproducible packaging (21 patches, 218 pre-insert changed bytes = 208 patches + 10 CRC bytes, CRC-16/XMODEM, exact round-trip) — but this proves container integrity only, **not** loader acceptance or runtime safety.
- An independent audit was run with multiple parallel reviewers and corrected earlier claims. Key conclusions:
  - **Loader/XIP**: 260410 loader/updater acceptance, partition/anti-rollback rules and executable XIP mapping of inserted code remain unproven.
  - **Dump/recovery**: no full flash dump, confirmed JEDEC/capacity, bootloader dump, or physically validated USB_KEY/UBOOT recovery path; USB_KEY tool prototypes had defects and were not validated on hardware.
  - **Runtime contexts**: static tracing narrowed btstack and key-hook/timer contexts, but full teardown, worker/lifecycle, ABI/stack and ISR-safe serialization are not proven; lock-order/race/reconnect gaps remain.
  - **BLE protocol**: handle values 45/42/43 match Windows GATT value handles (Bleak printed declaration handles 41/44, not an off-by-one). The wheel matches cameras by **name** ZV-E1 (BY_NAME, mode bit 2), not by manufacturer tag. Local ATT acceptance is not a camera ACK; stale ATT completions, late/repeated FF02, missing ACK timeout and DOWN/UP disconnect ambiguity remain open.
  - **Behaviour parity**: the candidate does not preserve the v2 Bluetooth-off/pending/scan path; behaviour with wheel Bluetooth menu off is unproven on 260410.
  - **Verifier defects**: the original checksum tool accepted 22 classes of forged/invalid containers and had manifest gaps; hardened copies were prepared and tested in isolation but the project closed before integrating them.
- **Safety-positive side result:** a PC-side BLE camera emulator (Sony ZV-E1-style GATT FF00/FF01/FF02) was tested with a real wheel: the wheel connects and exchanges REC commands (01 0f / 01 0e -> 02 d5 20 / 02 d5 00). The wheel's own FFE0/FFE1 peripheral was read-only tested and is silent during button/rocker actions; it is not a telemetry or ACK channel.
- UART offline analysis: UART0/UART2 are protocol channels (camera/DC client and hand-wheel sub-board), not interactive shell/dump ports; UART1 on 260410 maps to USB D+/D- and must not be used as a UART header. No memory-read command was found; passive listening requires verified board test points.
- **Overall verdict:** OFFLINE ONLY / NOT READY / NOT SAFE TO FLASH. No 260410 candidate was installed; project archived/closed.

## More detail

See [`TECHNICAL_NOTES_260410.en.md`](./TECHNICAL_NOTES_260410.en.md) for a more detailed publish-safe map (addresses, layout, blockers, validation checklist).

## Practical takeaway for developers

- Do **not** reuse 2.2.12 function addresses for 260410.
- Verify dispatcher target against the real 260410 sender callsites before building.
- Treat CRC/round-trip success as container integrity only, not runtime/load safety.
- Prove callback/worker synchronization and loader placement before any on-device test.
- Keep a dump/recovery plan ready before experimental flashing.
