# Tilta Nucleus Nano II Hand Wheel-M — reverse engineering, BLE and safe firmware research

Unofficial research project: reverse engineering of **Tilta Nucleus II Hand Wheel-M** firmware (JieLi AC79NN / WL82, 2.2.12 base), `.ufw` update format, Sony REC control over BLE, recovery after failed firmware experiments, and a safe release process.

> 📖 **Project story (article):** [ARTICLE.md](ARTICLE.md)

> ⚠️ **Important.** This project is not affiliated with Tilta, JieLi, Sony, or other manufacturers. All names and trademarks belong to their owners. This repository contains **no** firmware images, extracted fonts/resources, keys, memory dumps, or device logs. Tools are intended for use with **your own legally obtained dump/update file**. Firmware modification can void warranty and brick devices; authors take no responsibility. See [NOTICE_AND_LEGAL.md](NOTICE_AND_LEGAL.md).

## What this project covers

- **OTA `.ufw` format**: two TOC entries (`update_data`, `app_core`), CRC16-XMODEM, XOR-masked body, inner CRC16 fields for `app_area_head`, `app.bin`, `ui_res`. `src/tools/ufw_tool.py` supports `info`, `unpack`, `pack`, `verify-inner`, `fix-inner`.
- **Sony BLE**: service `8000ff00`, characteristics `ff01`/`ff02`, REC commands `01 0f` / `01 0e`, and `ff02` status parsing.
- **Patches**: `src/patches/` — example scripts showing how verified patches are applied (with mandatory original-bytes checks).
- **Recovery**: `USB_KEY` (JieLi Force Upgrade) research for entering UBOOT on a corrupted-boot device, Raspberry Pi prototype (`src/recovery/pi_usbkey.py`), and `app_core` region finder for dumps (`src/recovery/check_dump.py`).
- **Safe process**: [docs/safety_algorithm.md](docs/safety_algorithm.md) — review rules, static checks, independent review, and installation only through a verified USB path.
- **Plans**: Russian UI localization (replace Chinese slot, without changing REC path) and REC support for other camera brands.

## Status (December 2026) — closed / archived

- Device remains on the verified **v2** baseline (REC button works, including when wheel Bluetooth is off).
- **260410 port research is closed.** An isolated candidate set (packaging/CRC reproducible) and a deep independent audit were completed, but **no 260410 candidate was installed or released**. All 260410 artifacts are **OFFLINE ONLY / NOT READY / NOT SAFE TO FLASH** because loader/XIP acceptance, full flash dump/recovery, runtime contexts/locking, real BLE traces and v2 behaviour parity remain unproven.
- Bluetooth research produced a working **PC-side BLE camera emulator** (Sony ZV-E1-style GATT FF00/FF01/FF02): a real wheel connects and exchanges REC commands; the wheel's own FFE0/FFE1 peripheral is silent/telemetry-free.
- UART0/UART2 are protocol channels, not a console or dump port; UART1 on 260410 maps to USB D+/D− and must not be used as a UART header.
- Russian UI, multi-brand REC, and USB_KEY kit remain ideas only; active development has stopped.
- See [docs/research/260410_port_update.md](docs/research/260410_port_update.md) and [docs/research/260410_technical_notes.md](docs/research/260410_technical_notes.md) for the final 260410 notes.

## Repository structure

```text
.
├── ARTICLE.md                      # project story / article draft
├── NOTICE_AND_LEGAL.md             # legal notes, exclusions, third-party credits
├── LICENSE                         # MIT for code; docs/article CC BY 4.0 (see NOTICE)
├── docs/
│   ├── reverse_engineering_guide.md # how .ufw was decrypted and code analyzed
│   ├── firmware_loading_methods.md  # Wi-Fi OTA, USB menu, UBOOT/USB_KEY, recovery
│   ├── ota_format.md               # .ufw format and inner CRCs
│   ├── sony_ble_rec.md             # Sony BLE protocol for REC
│   ├── incident_and_recovery.md    # v9 incident, U14, USB_KEY
│   ├── audit_lessons.md            # what critical audit found
│   ├── localization_plan.md        # Russian language plan
│   ├── multibrand_rec_plan.md      # REC plan for other cameras
│   ├── safety_algorithm.md         # safe release algorithm
│   ├── research/                   # deep technical notes (OTA, REC, BLE,
│   │                               #   zoom lever, cameras, PC-link, fonts, RU)
│   ├── hardware/                   # board photos and component notes (U32, U14, U5/U6...)
│   ├── audits/                     # 7 independent audit reports
│   ├── recovery/                   # USB_KEY and boot service mode
│   └── releases/v2/                # risks, rollback, static audit and v2 tests
└── src/
    ├── tools/ufw_tool.py, ufw_keystream_gen.py, disasm_tools.py
    ├── ble/sony_ble_fw.c, sony_ble.c, build_fw.py, *.ld
    ├── pc_link/pc_link_udp.c, pc_link_fw.c, build_pc_fw.py, pc_udp_client.py
    ├── patches/apply_sony_patch.py, apply_v8.py, apply_v9.py
    └── recovery/pi_usbkey.py, pico_usb_key.py, check_dump.py, usbkey_protocol.md, usbkey_test_plan.md
```

## Quick start (only with your own firmware file)

```bash
python src/tools/ufw_tool.py info update-ota.ufw
python src/tools/ufw_tool.py unpack update-ota.ufw -o app_core.bin
python src/tools/ufw_tool.py verify-inner app_core.bin
```

Format details: [docs/ota_format.md](docs/ota_format.md).

## Safety and ethics

- Do not publish or distribute third-party firmware, resources, or keys.
- Do not use materials to bypass DRM/protection or target devices you do not own.
- Before modifications: full dump, backup, static audit, independent review, install through verified USB path, and a ready rollback.
- Report vulnerabilities/bugs via issue/private contact, without publishing keys or personal data.

## Acknowledgements

Thanks to open projects whose publications and tools helped this research (no code copied): `kagaimiq/jl-uboot-tool`, `kagaimiq/jielie`, `gkoh/furble`, `KonradIT/gopro-ble-py`, and the JieLi enthusiast community. Full list: [NOTICE_AND_LEGAL.md](NOTICE_AND_LEGAL.md).

## License

Code — MIT (see [LICENSE](LICENSE)). Documentation and article — CC BY 4.0. Third-party materials are not included and are referenced by links only.
