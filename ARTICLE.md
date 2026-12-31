# How We Reverse-Engineered the Tilta Nucleus Nano II Wheel, Almost Bricked It, and Built a Safer Process

**A story about reverse engineering, BLE, a bit of overconfidence, and a very useful audit that led to a working wheel and a safer development process.**

> Unofficial research. No firmware images, extracted resources, or proprietary binaries are included in the repository — only our code, methods, and findings. All trademarks belong to their owners.

## Why this started

We had a Tilta Nucleus II Hand Wheel-M — a capable wheel with screen, encoder, rocker, and many functions. The goal was simple: make the REC button control recording on a Sony ZV-E1, and ideally add digital zoom, PC connectivity, Russian UI, and support for other cameras.

The original firmware already does part of this, but not in the way we wanted. We had an update file `update-ota-2.2.12.ufw`, Python, and plenty of free time.

## What's inside

The wheel is based on **JieLi AC79NN / WL82** (marked as `SINO6008` in our board inspection). Nearby on the board there are CH32V203, TLSR8251 (Telink BLE), and other components. Flash contains an `app_core` image packed in a `.ufw` container.

The `.ufw` format turned out to be pleasant to work with: two 32-byte TOC entries (`update_data` and `app_core`), CRC16-XMODEM for header/content, and XOR body mask with a 256 KB period. Inside decrypted `app_core` there is its own region table (`app_area_head`, `app.bin`, `cfg_tool.bin`, `ui_res`, service VM/PRCT/BTIF areas), all protected by CRC16 so integrity can be checked before and after changes.

We wrote `ufw_tool.py`: `info`, `unpack`, `pack`, `verify-inner`. This made it possible to build modified images and verify each step.

## Sony BLE: REC works even when wheel Bluetooth menu is off

On Sony ZV-E1 we found GATT service `8000ff00` with command characteristic `ff01` and notify characteristic `ff02`. REC is triggered by `01 0f` / `01 0e` (toggle), and status comes in `ff02`.

The most interesting finding: **recording works even when Bluetooth is turned off in the wheel menu**. In v2, the REC button does not just send a command when a stack is already connected — it triggers the required BLE client path from the key handling flow. That is not “clean embedded design”, but it works. So we adopted a hard rule: **this path is the golden baseline and must not be touched**.

## How we stepped on every rake

Early patch versions were optimistic: add Bluetooth auto-start, poke the zoom lever, add diagnostics, a network bridge, lots of NOP patches and hooks. It felt like “the main thing is to make it work”.

Reality corrected that quickly:

- zoom did not work because we sent **focus commands** (`02 6a–02 6d`) instead of zoom (`02 44–02 47`);
- double click rebooted the wheel: ISR diagnostics called `os_task_create` and `os_time_dly` — forbidden in interrupt context;
- v5 broke OTA: our hook in update task and network task crashed the wheel during update;
- v9 removed network-ready wait (`NET_STATE == 5`) in `pc_link` and started calling `lwip_socket` every 500 ms right after task start — a classic race with TCP/IP initialization.

## The incident

The router served v9 over Wi‑Fi. The wheel downloaded it fully, reported success, asked for reboot — and then boot-looped: black screen, blue LED, four vibrations, power off.

Then came a detective story. At first we thought we would recover it by shorting flash pins. We even found chip `U14` marked `AEKF` and made a schematic... then verified the marking: `AEKF` is a **Maxim MAX3051 CAN transceiver**, and nearby resistor `121` = 120 Ohm is a CAN terminator. Good thing we double-checked and stopped.

It turned out WL82 can come in **SiP variants with internal flash**, and there was no external 8-pin SPI-NOR on this board. But there is an official service mode **USB_KEY**: a special bit sequence on D+/D− during reset, after which the chip exposes `WL82 UBOOT1.00`. We collected the protocol, found open implementations for Raspberry Pi and RP2040, and wrote our own Python prototype. Whether it works on this exact wheel still needs to be verified, but a self-made USB_KEY is a much better safety net than “short these two pins”.

The wheel was eventually recovered (thanks to Codex), then we installed verified v2 via USB menu. It works: REC button starts/stops recording, wheel is fully functional.

## Main lesson: not the patch, but the process

The incident forced us to stop and look at the project soberly. We ran a **critical audit** across four directions:

1. **Code and patches v1–v9** — all hooks, addresses, ABI, stacks, execution context, init logic.
2. **Documentation** — every claim checked against code/facts (many contradictions found, including wrong conclusion “USB menu is only for slave”).
3. **Recovery plan** — U14 mistakes, USB_KEY, image format, “dump -> verify -> write” order.
4. **Version history** — what was actually tested on device vs hypothesis.

The result was a safe release algorithm:

- baseline is only verified v2; **one version = one feature**;
- REC code and everything already working is not touched without strong reason;
- static audit: original bytes checks, function boundaries, ABI, stack, forbid `printf`/BLE/network/`os_time_dly`/`os_task_create` in ISR and before subsystem readiness;
- independent review (author does not approve own release);
- `releases/vN` artifacts with SHA-256, diff-whitelist, risks, test plan, rollback plan;
- install candidates through verified USB menu; Wi‑Fi OTA only for final verified version;
- any failure = STOP, rollback, root-cause analysis.

## The 260410 port: a second, harder lesson

After stabilizing v2, we tried to port the Sony REC feature to the newer **260410** firmware. It looked like 'the same protocol on a newer build', but it became a much harder reverse-engineering problem:

- the package layout, dispatcher addresses, RAM/heap placement and BLE identity tables differ from 2.2.12;
- we built an isolated candidate set (r17) and proved that its packaging is byte-reproducible: 21 patches, exactly 218 changed bytes before insertion (208 patches + 10 CRC bytes), CRC-16/XMODEM, exact round-trip, zero undeclared changes;
- but a **CRC-valid container is not the same as a loadable or safe firmware**: loader/updater acceptance, XIP execution of inserted code, recovery and runtime behaviour on 260410 remained unproven;
- an independent audit with several parallel reviewers corrected earlier mistakes and showed that many 'it should work' claims were host-model results, not MCU evidence.

The final 260410 audit captured nine blocker groups: loader/XIP acceptance; full flash dump, capacity and recovery; callback/task contexts and serialization; lock-order/races/reconnect; real BLE/ATT traces and camera-side REC confirmation; v2 behaviour parity (including Bluetooth-off mode); full RAM/stack/heap proof; gaps in the verification tools and manifests; and missing handoff documentation.

One especially useful correction: a checksum tool that looked 'green' accepted 22 classes of forged/invalid containers. Hardened verifier copies were prepared and tested in isolation (valid original and candidate images accepted, forged inputs rejected), but the project was closed before integrating them into the published tools.

## What worked: PC as a BLE camera emulator

The most practical result of the 260410 investigation was a safe **PC-side BLE camera emulator**. A Python + Windows GATT server exposed the Sony ZV-E1-style service (FF00, write FF01, notify FF02) and advertised under the camera name the wheel expects (ZV-E1). A real wheel connected to it and exchanged commands:

- wheel -> PC: REC press/release (01 0f / 01 0e);
- PC -> wheel: recording state (02 d5 20 / 02 d5 00).

We also checked the wheel's own peripheral service (FFE0/FFE1): it connects reliably, but it exposes only static/placeholder device information and is silent during button/rocker actions — it is not a telemetry or ACK channel. This confirmed that Bluetooth can be used to study the camera-facing protocol safely, but **not** to extract firmware, dumps, keys, or the bootloader.

## UART: what it can and cannot give

We also mapped the UART surface offline:

- UART0 and UART2 are protocol channels (camera/DC client and hand-wheel sub-board), not an interactive shell or a dump port;
- UART1 on 260410 is mapped to USB D+/D- pins and must not be treated as a normal UART header;
- no interactive shell, AT console, or memory-read command was found; passive listening would only show protocol frames, and the physical test points still require board-level verification.

So UART is useful for observing a link with appropriate hardware access, but it is not a 'free dump' path.

## Project status: closed

We are stopping active development here. The wheel remains on the previously verified **v2** baseline; **no 260410 candidate was installed** in this project run, and all 260410 artifacts remain **OFFLINE ONLY / NOT READY / NOT SAFE TO FLASH**.

This repository is now an archive of methods, experiments, audits and lessons learned. The safest practical takeaways are:

- keep the verified v2 baseline; do not bundle features or push unproven ports;
- distinguish container integrity, host-model tests and real device proof;
- require a full dump and a tested recovery path before any risky flash attempt;
- treat CRC-valid firmware and safe-to-flash firmware as different states.

No firmware images, dumps, keys, or proprietary resources are published here — only our code, methods, audit notes and findings.

## Links

- `.ufw` format and CRC — `docs/ota_format.md`
- Sony BLE protocol — `docs/sony_ble_rec.md`
- Incident and recovery — `docs/incident_and_recovery.md`
- Audit lessons — `docs/audit_lessons.md`
- Safety algorithm — `docs/safety_algorithm.md`
- Code — `src/`

*If you have experience with JieLi AC79NN, USB_KEY, or BLE camera protocols — welcome to issues/discussions.*
