# 06. Flash, память и сервисный режим AC79NN / WL82 — исследование

Дата: 2026-12-26. Исполнитель: независимый субагент-реверсер.
Границы: файлы проекта и пульт **не изменялись**, прошивок/записей в устройство не было. Все артефакты — в `<REVIEW_DIR>\` (этот отчёт, `extract\*`, вспомогательные `scan_fw_usb.py`, `dump_str_range.py`, `grep_pdfs.py`, `grep_devkit.py`).

---

## 0. TL;DR

1. **Память.** В семействе JieLi AC791N (WL82 / AC79NN) официально существуют SiP-варианты со встроенной SPI NOR Flash в корпусе: в таблице выбора (`AC791N选型表230324.xlsx`) есть `AC7915B6A` (QFN52, SDRAM 1M×16 + **FLASH 16Mbit**), `AC7913A6` (QFN40, **FLASH 16Mbit**), `AC7911B8` (QFN48, **FLASH 8Mbit**); даташит (§4 Package Type Specification) перечисляет «bindings» с памятью до **128 Mbit (16 МБ) Flash**. U32 `SINO6008` в открытых даташитах не значится; это, вероятнее всего, кастомно маркированный AC79NN/WL82 SiP с встроенной 128 Mbit NOR (уверенность средняя‑высокая), но внешняя 8-выводная NOR на фото не найдена и не доказана ни та, ни другая гипотеза.
2. **Вход в UBOOT без замыкания** для чипов со **встроенной** Flash — только **USB_KEY**: специальная 16-битная последовательность `0x16EF` на линиях USB D+/D− в момент сброса/включения (D+ = клок, D− = данные, MSB first, ~50 кГц), которую шлёт аппаратный донгл **«强制升级工具 4.0» / Force Upgrade Tool** или самодельный MCU/Raspberry Pi. Официальная документация JieLi прямо говорит: для внутренней Flash — использовать Force Upgrade Tool; для внешней — можно замкнуть MISO flash на GND; «голый» чип с невалидной Flash входит в USB download сам. Уверенность высокая.
3. **WL82 UBOOT** энумерируется как **4C4A:8057**, product string `WL80UBOOT1.00`, SCSI-диск `WL82 UBOOT1.00`. Общественные инструменты 2026 г. (FM-1 Transporter, M-Flasher / FM-1 Unbricker, UltraRig, `jieli-usbkey-unbrick`, TuyaOpen-JieLi) подтверждают на WL82-устройствах (FM-1, SMK-37, Tank) загрузку `wl82loader.bin` в RAM `0x1C02000` и чтение/запись Flash. Уверенность высокая.
4. **Кнопки.** На отладочной плате AC79 кнопка `UPDATE` — это просто замыкание `/CS` внешней SPI-микросхемы 25Q16 на GND (проверено по схеме `JL_AC79_WIFI V1.0原理图.pdf`, K1 UPDATA → pin 1 U2). Это не ROM-страп. Для встроенной Flash кнопок/комбинаций для входа в download не существует; `RESET=PB01_08_0` в SDK — только долгий сброс. Уверенность высокая.
5. **Soft key.** В SDK (`user_setup.c`, `msd_upgrade.c`) и **в нашем дампе прошивки** присутствует программный переход в ROM UBOOT: USB EP0 `GET_STATUS` с `wValue=0x00FC`, `wIndex=0x00FE`, `wLength=0` (получатель OTHER) → `go_mask_usb_updata()` → nvram boot state `UPGRADE_USB_SOFT_KEY` → сброс в ROM UBOOT. В нашем `decoded-full.bin` найден обработчик `setup_other` (VA `0x0400ca32`, XIP `0x0200ca32`) и указатель на него в USB-стеке (`0x040059c2`, decoded `0x59c4`). Работает **только пока жива прошивка и поднят USB (режим U-disk)**; в boot loop недоступен. Уверенность высокая (код), средняя (что Tilta не отключила вызов — указатель в стеке на месте).
6. **Наш USB в рабочем режиме:** приложение само представляет U-disk: дескриптор в образе (decoded `0x52b2b1`) = `12 01 00 02 00 00 00 40 4A 4C 55 41 00 01 01 02 03 01` → **VID 0x4C4A, PID 0x4155**; SCSI INQUIRY (`0x5307f5`) = `"TILTA   UDISK           1.0001"`; в образе есть `msd.c`, `usb_msd0/1`, `vir_udisk`, `tt_slave_ota_hook.c`, `update-ota.ufw`/`HOST_OTA.`. Именно этот U-disk использовался для установки v8 через `J:\update-ota.ufw`.
7. **`VID_0000&PID_0002` + code `0x2B`** — это НЕ сервисный режим JieLi, а стандартная заглушка Windows «Unknown USB Device (Device Descriptor Request Failed)», Code 43 (0x2B = 43 = `CM_PROB_FAILED_POST_START`): устройство не отдало дескриптор. Для JieLi это может быть кратковременный подъём D+ на этапе SOF-калибровки ROM, либо повторяющиеся сбросы/краши в boot loop. Реальный UBOOT выглядит как `4C4A:8057` + SCSI `WL82 UBOOT1.00`. Уверенность высокая.
8. **Образы.** Tilta `.ufw` — контейнер (`update_data` + `app_core`, XOR-маска, CRC16) с телом `app_core` (`0x69229b`, sdfile-образ: `app_area_head` + `app.bin` + `cfg_tool.bin` + `ui_res` + `cfg`); это НЕ полный дамп Flash. Для записи через UBOOT нужен **raw `app_core`**, положенный по правильному физическому `base` (определяется только по полному 16-МБ дампу). Полный образ JieLi (`jl_isd.ufw`/`update.ufw` = `uboot.boot` + `isd_config.ini` + app + cfg + res) для Tilta недоступен; generic SDK-версия убьёт/сдвинет калибровки и раскладку. Уверенность высокая.
9. **Нельзя:** замыкать U14 (это CAN-трансивер MAX3051EKA, не flash), U5/U6/U4/U11/U31/U22 и любые неопознанные; лить generic `uboot.boot`/`isd_config`; писать `.ufw` как raw; заливать чужие дампы; использовать `flash_chunks.py`/`repair_flash.py`/`recover_wheel.py` при `base≠0`; шить сохранённые битые `decoded_sony_v8/v9.bin`.

---

## 1. Память AC791N / AC79NN (WL82): как устроена и есть ли SiP со встроенной NOR

### 1.1. Архитектура запуска и адресации (по SDK и нашему образу)

- CPU: двухъядерный pi32v2 (32-bit RISC, FPU), до 320 МГц; SRAM ~578 КБ; часть корпусов с SDRAM (в SDK `__SDRAM_SIZE__` 2/8 МБ). Источник: `README.md` SDK (строки 15, 41).
- Два режима линковки:
  - **SFC/XIP**: `ENTRY=0x2000120`, `rom(rx): ORIGIN = 0x2000120, LENGTH = __FLASH_SIZE__` (`cpu\wl82\tools\isd_config_rule.c:43-47`, `cpu\wl82\sdk_ld_sfc.c:32`). Код исполняется прямо из SPI Flash, замапленной на XIP-окно `0x02000000`.
  - **SDRAM**: `ENTRY=0x4000120`, код копируется/линкуется в SDRAM `0x04000000`.
- Наш образ (`decoded-full.bin`, 0x69229b = 6 890 139 Б) — это sdfile-область `app_core`, линкованная под XIP: `app.bin` начинается с decoded `0x120` (XIP `0x02000120`), `crt0` копирует часть кода в SDRAM (`0x04000120…`), BSS до `0x042fab24`, heap с `0x042fab40` (подробно в `handoff_utf8.md` §2).
- Карта 16 МБ Flash по sdfile-записям нашего образа (`work/ufw_repack.md` §3):
  - `app_core` (app area): `app_area_head` @0x00 (slot 0), `app.bin` @0x120 (len 0x56efe4), `cfg_tool.bin` @0x56f104 (0x17f), `ui_res` @0x56f283 (до 0x691722), `cfg` @0x691722…0x69229b.
  - `PRCT` @0x0 len 0xfae000; `VM` @0xfae000 len 0x10000; `BTIF` @0xfbe000 len 0x1000; `EXIF` @0xfbf000 len 0x40000 (до 0xfff000); `key_mac` @0xfff000 (ориентир из sdfile/аудита 03).
  - Это диапазоны **внутри 16 МБ**; физический `base` app-области (куда пишется `app_core`) в образе не зашит и определяется загрузчиком/isd_config — в аудите 03 он не подтверждён (0 / 0x1000 / 0x10000 — лишь варианты поиска апдейтером).
- **Boot flow WL82**: MaskROM → (если Flash пустая/невалидна — USB download UBOOT1.00) → `uboot.boot` (второй загрузчик, ~13–20 КБ в SDK `cpu\wl82\tools\uboot.boot`) → приложение. В отличие от старых BR17/BR20, на BR23+ (и WL82) `uboot.boot` сильно урезан; UBOOT2.00 как отдельный режим с обновлением с флешки фактически отсутствует, остаётся UBOOT1.00 в ROM ([`kagaimiq/jl-uboot-tool/docs/how-to-enter-uboot.md:59-65`](https://github.com/kagaimiq/jl-uboot-tool/blob/main/docs/how-to-enter-uboot.md), `what-is-uboot.md:24-29`).

### 1.2. SiP-варианты со встроенной Flash — доказательства

1. **Таблица выбора AC791N** (`doc\datasheet\AC791N规格书\datasheet\AC791N选型表230324.xlsx`, лист `sheet`):
   - `AC7915B | AC7915B6A | QFN52(6*6) | SDRAM:1M*16bit / FLASH:16Mbit | ... | 带飞控的航拍方案等`;
   - `AC7911B | AC7911B8 | QFN48(6*6) | FLASH:8Mbit | ... | 航拍/内窥镜/WIFI音箱等`;
   - `AC7913A | AC7913A6 | QFN40(5*5) | FLASH:16Mbit | ... | 儿童故事机（按键唤醒）等`.
2. **Даташиты AC791N**, раздел «4. Package Type Specification» (напр. `AC7915B6A_Datasheet_V1.2_20230303.pdf`, стр. 15/17):
   > «①Represents different chips (different packages or **bindings**) ②Represents different memory sizes: 0: No memory … 6: 16Mbit Flash 3: 32Mbit Flash 5: 64Mbit Flash **7: 128Mbit Flash** A: 1Mx16 SDRAM …»
   То есть 128 Mbit (16 МБ) Flash в «bindings» (в корпусе) — штатная опция семейства AC791N.
3. **Схема референсного дизайна AC7913A** (`doc\datasheet\AC791N规格书\schematic\AC7913A-WIFI音箱(单MIC差分)\AC7913A_WIFI音箱参考原理图V1.2_20220617.pdf`, стр. 1):
   > «由于AC7913A6已经内封了Flash，原先AC7913A0封装用于外接Flash的引脚位（PD0、PD1、PD4、PD5和PD6），改成绑定PB5、PB6、PB7、HUSBDM、HUSBDP, AC7913A6可以兼容AC7913A0的应用方案。»
   («Так как AC7913A6 уже имеет Flash внутри корпуса, выводы, ранее использовавшиеся для внешней Flash … переназначены…»). На схеме подписано «(需外挂Flash)» для A0 и «(内置16Mbit Flash)» для A6.
4. **Практика сообщества (WL82-устройства со встроенной Flash)**:
   - M-VAVE FM-1 — `AC7911B8` (8 Mbit Flash в корпусе, JEDEC ID `0x856014` / у новой ревизии `0xB36014`), UBOOT `4C4A:8057`, прошивка 1 МБ; `Tom-Rfid/jieli-usbkey-unbrick`: «On these boards the flash sits inside the JieLi package, so there is no flash chip to short anyway» ([README](https://github.com/Tom-Rfid/jieli-usbkey-unbrick)).
   - SMK-37, M-VAVE Tank Mini/Tank G, M-VAVE BlackBox — тоже WL82/AC79xx, восстановление через USB_KEY / soft key ([Tom-Rfid](https://github.com/Tom-Rfid/jieli-usbkey-unbrick), [FM-1-transporter](https://github.com/kurogedelic/FM-1-transporter), [ultrarig#721](https://github.com/manuaguirre9/ultrarig/issues/721)).
   - В FM-1 Transporter `fm1t.py` жёстко проверяет `key == 0x980F` и `flash id == 856014`, но протокол/загрузчик тот же WL82 (`wl82loader.bin`), что и у нас в SDK (`cpu\wl82\tools\wl82loader.bin`, 24 064 Б — совпадает по размеру с `third_party\jl-uboot-tool\data\loaderblobs\usb\wl82loader.bin`).

### 1.3. Наш U32 `SINO6008` (QFN-32)

- Маркировка `SINO6008` / `323FDA4779` не встречается в открытых даташитах и SDK; вероятно, кастомная маркировка Tilta/поставщика для AC79NN/WL82 в QFN-32 (в публичных даташитах AC7913A0/A6 — QFN40, AC7911B — QFN48, AC7915B — QFN52; QFN-32 — неизвестная упаковка/биндинг).
- Вокруг U32 нет 8-выводной SPI NOR и нет отдельного кварца 24/40 МГц (в SDK WL82 `OSC=OSC0; OSC_FREQ=24MHz` — кварц может быть встроен в SiP или не найден визуально). U14 `AEKF` — CAN-трансивер MAX3051EKA (подтверждено в `03_recovery_audit.md`), U2 — EEPROM AT24C01C, U5 и второй 16-ногий — не опознаны (не типовой корпус 128 Mbit NOR).
- **Вывод:** гипотеза «U32 = AC79NN SiP со встроенной 128 Mbit NOR» — наиболее вероятная (средняя‑высокая уверенность), но не доказанная. Практическое следствие: внешних выводов DO/CS у Flash нет, замыкать нечего.

---

## 2. Вход в UBOOT / download без замыкания

### 2.1. USB_KEY — что это на самом деле

`USB_KEY` — **не донгл и не подтяжка**, а **специальная цифровая последовательность на линиях USB D+/D−**, которую чип слушает в MaskROM в момент старта/сброса.

- Ключ: 16-битное слово **`0x16EF`** (`0001 0110 1110 1111`), передаётся **MSB first**, **D+ = тактовый сигнал (clock)**, **D− = данные**; чип защёлкивает D− по **переднему фронту D+**. Частота ~50 кГц (строгих требований нет — приём программный). Источник: [kagaimiq/jielie → isp/usb/usb-key.html](https://kagaimiq.github.io/jielie/isp/usb/usb-key.html):
  > «The key is a 16-bit number 0x16EF (0001 0110 1110 1111) that is send MSB-first over the USB lines with the D+ being the clock signal (data is latched by the chip on its rising edge), and D- being the data signal.»
- Последовательность шлётся повторно, пока чип не подтвердит приём (**ACK** — тянет обе линии в 0 на 1–2 мс). После этого донгл отпускает линии и подключает USB-шину к хосту.
- **Важно про полярность:** в локальном `third_party\jl-uboot-tool\docs\how-to-enter-uboot.md:21-27` текст и ASCII-диаграмма противоречат сами себе/сайту (там написано «D- is the clock line and D+ is the data line»). Более новые и проверенные на железе источники (kagaimiq.github.io, FM-1-transporter `docs/PROTOCOL.md`, `src/recovery.c`, Tom-Rfid README) единогласно: **D+ = clock, D− = data, «полярность A»; полярность B никогда не срабатывала**:
  > «Polarity A (D+ = clock, D- = data) took the key every time; B never did.» (`FM-1-transporter/src/recovery.c`, комментарий; `docs/PROTOCOL.md`: «USB_KEY 0x16EF, MSB first, D+ = clock and D- = data. Only this polarity works.»)
- **После ACK** ROM **подтягивает D+ вверх** и ждёт 1-мс импульсы (SOF) для калибровки частоты; FM-1 Transporter шлёт 1-мс импульсы, пока D+ не отпустится (калибровка завершена, ~1–4 с) или до 6 с, затем запускает USB-хост. Если импульсы прекратить раньше — ROM сдаётся и грузит Flash.
- **Требования к шине:** во время SOF-калибровки чип ловит падения D+ каждую 1 мс; другая full/low-speed активность на той же шине (UART-мост, usb-хаб STT) может сбить калибровку — тогда через watchdog чип перезагрузится в обычную прошивку. Лучше прямой порт ПК или USB 2.0-хаб с MTT ([kagaimiq usb-key.html](https://kagaimiq.github.io/jielie/isp/usb/usb-key.html); `how-to-enter-uboot.md:67-104`).
- Ключ принимается **при включении/сбросе питания, а также после watchdog-сброса** (`FM-1-transporter/docs/PROTOCOL.md`; `docs/DEVLOG.md`: «USB_KEY after a watchdog reset ✅ ACK within 5 ms»).

### 2.2. Официальный «Force Upgrade Tool 4.0» (强制升级工具 4.0)

Локальный официальный мануал: `doc\stuff\usb updater.pdf` (10 стр.; онлайн: https://jl-update.oss-cn-shenzhen.aliyuncs.com/updator4doc.pdf). Цитаты:

> «Принцип входа чипа в режим принудительной прошивки: 1)首要条件，是让芯片复位，即芯片要从头跑启动代码开始。 2)其次，于芯片复位之际，工具给芯片发送握手信号，即usbkey，ispkey，uartkey 等等。 3)最后，芯片握手成功后，就进入了强制升级模式，此时PC 端会弹出磁盘设备。»
> (Для входа в режим принудительной прошивки нужно: 1) сбросить чип, чтобы он заново выполнял загрузочный код; 2) в момент сброса инструмент посылает рукопожатие — usbkey / ispkey / uartkey; 3) после успешного рукопожатия PC показывает дисковое устройство.)

Донгл: по `how-to-enter-uboot.md:5-11` состоит из JL-чипа (AC6925B в V2/V3 или AC5213B в V4), переключателя питания и USB-переключателя; «The dongle does nothing more than sending a special signal on the USB bus and then passing through the bus to the host».

Низкие 4 бита DIP-переключателя (мануал, стр. 8):
- не трогать: «отправлять usbkey, можно обновить почти все чипы»; кнопка на донгле выключает питание на ≥250 мс (сброс) и шлёт одну посылку usbkey;
- бит 1: usbkey + циклическое отключение питания (авто-обновление);
- бит 2: **ispkey** — «для чипов, требующих test, например AC608N без кварца»;
- бит 3: непрерывная отправка usbkey (для быстрого переподключения/пробуждения);
- бит 4: резерв.

Высокие биты: 7 — USB-функции донгла; 5 — DP/DM по умолчанию UART; 6 — работа с on-chip flash SH50 (энумерируется как `SH50 Burn v1.0.0`); 8 — не выходить из режима обновления. Для «flash-операций» донгла: RX→CS, DP→CLK, DM→DO+DI (не наш случай). Поддержка UART-апгрейда: для AC697x и новее UART-пин = **LDOIN**, для более старых — PB05; `DOWNLOAD_MODEL=SERIAL` в `isd_config.ini`.

**Официальная документация JieLi AC79** (https://doc.zh-jieli.com/AC79/zh-cn/master/getting_started/preparation/update.html) — самый важный источник:

> «以 AC79_DevKitBoard 开发板为例 … 通过长按开发板的顶板 `update` 键，同时（注意是同时, 并hold住）按 `reset` 键。先松开 `reset` 键，再松开 `update` 键，即可进入下载模式。… 磁盘驱动器，可以看到如下设备 `WL82 UBOOT1.00 USB Device`»
>
> «**设备进入升级模式有以下方法：**
> 1. 未烧录过固件的设备（FLASH内无烧录过有效程序/新的芯片/新的FLASH），通过USB线连接到电脑后即可自动进入下载模式
> 2. 对于外置FLASH的芯片型号，可以先短接FLASH的 MISO 信号到 GND，然后通过USB线连接到电脑上电，随即把短接FLASH的动作取消，即可进入下载模式
> 3. **对于内置FLASH的芯片型号，可以使用杰理强制升级工具使设备进入升级模式**，可参考杰理科技强制升级工具用户手册 … 强制升级工具获取途径可以通过代理商申请,或者通过杰理淘宝网站购买
> 4. 固件程序中打开了USB从机模式 … 那么在设备运行过程中即可编译代码成功后自动下载程序。»

Итог: для чипа с внутренней Flash официальный путь без пайки — **Force Upgrade Tool (USB_KEY)**; для внешней Flash — замыкание MISO/CS на GND; «update+reset» — это функция отладочной платы (см. 2.5), а не чипа. Четвёртый пункт — тот самый soft-key из работающей прошивки (2.4).

### 2.3. ISP_KEY / UART_KEY

- **ISP_KEY** — альтернатива USB_KEY на «достаточно новых» сериях: ISP-протоколом в чип загружается небольшая спец-посылка, которая либо выставляет биты и уводит в BootROM, либо (для чипов без кварца, напр. AC608N/BR25 без BT) калибрует LRC-осциллятор ([how-to-enter-uboot.md:45-50](https://github.com/kagaimiq/jl-uboot-tool/blob/main/docs/how-to-enter-uboot.md); мануал Force Upgrade Tool, бит 2: «发送ispkey，升级需要test的芯片，如ac608n的无晶振升级等»). Для WL82 с USB_KEY обычно не нужен; проверенных данных о применимости ISP_KEY к WL82 нет.
- **UART_KEY / UART download**: в `isd_config_rule.c:114` закомментирован `//UTRX=PB05;串口升级[PB00 PB05 PA05]`; UART-апгрейд поддерживается официальным донглом (через LDOIN у AC697x+). В `jl-uboot-tool\data\loaderblobs\uart` загрузчика для WL82 нет (только bd19/br23/br25/br30/br34/sh54/sh55/uc03), т.е. публичный UART-путь для WL82 не готов. Уверенность средняя.

### 2.4. Soft key из работающей прошивки (SDK + наш бинарь)

**SDK JieLi** (`apps\common\usb\device\user_setup.c:176-193`):
```c
case USB_REQ_GET_STATUS:
    ...
    if ((req->wValue == 0xfc) && (req->wIndex == 0xfe)) {
        if (req->wLength == sizeof(ack_data)) { //支持该私有命令响应
            memset(ack_data, 0xff, sizeof(ack_data));
            usb_set_data_payload(usb_device, req, ack_data, sizeof(ack_data));
        } else if (req->wLength == 0x00) {  //准备跳转升级模式
            usb_set_setup_phase(usb_device, USB_EP0_STAGE_SETUP);
            go_mask_usb_updata();
        }
        ret = 1;
    }
```
`apps\common\usb\device\msd_upgrade.c:12-38`:
```c
typedef enum { UPGRADE_NULL = 0, UPGRADE_USB_HARD_KEY, UPGRADE_USB_SOFT_KEY, UPGRADE_UART_KEY } UPGRADE_STATE;
void go_mask_usb_updata() {
    ...
    nvram_set_boot_state(UPGRADE_USB_SOFT_KEY);   // = 2
    JL_CLOCK->PWR_CON |= (1 << 4);               // сброс
    while (1);
}
```
и `msd_upgrade.c:44-64`: `private_scsi_cmd()` — на SCSI opcode `0xFB/0xFD/0xFC` (`WRITE_FLASH/READ_FLASH/OTHER_CMD`) вызывает `go_mask_usb_updata()`; активно при `TCFG_PC_UPDATE`, который в `usb_common_def.h:96-102` включается, как только `TCFG_PC_ENABLE` (USB device / PC mode) = 1. То же самое есть в `cfg_tool`: `new_cfg_tool.c:179-194` (`cfg_tool_go_mask_usb_updata()`, `nvram_set_boot_state(2)`).

**В нашем образе (decoded-full.bin v2.2.12):**
- Найден `setup_other` по адресу VA `0x0400ca32` (decoded offset `0xca32`; XIP `0x0200ca32`): читает 8-байтный setup-пакет (`b[r1+0]`…`b[r1+7]`), проверяет `(bmRequestType & 0x1F) == 3` (recipient OTHER), `bRequest == 0` (GET_STATUS), `wValue == 0xFC`, `wIndex == 0xFE`; при `wLength == 8` отдаёт 8 байт `0xFF` (ветка `0x400ca9c`); при `wLength == 0` → `b[r0+1]=0`, `call` (go_mask) и бесконечный цикл (`goto -2`, `0x400cab4-0x400caba`).
- На этот обработчик ссылается указатель в USB-стеке: `0x040059c2: r0 = 0x0200CA32; [r1+12] = r0` (decoded offset `0x59c4` содержит LE `32 ca 00 02`).
- Это доказывает, что **Tilta не выключила soft-jump в USB-стеке** (по крайней мере EP0-ветку). SCSI-ветка `private_scsi_cmd` (0xFD) в дизассемблере явно не локализована; наличие — вероятное, но не подтверждённое.
- Условие применимости: **прошивка работает и USB device активен** (U-disk `TILTA UDISK`, т.е. тот же режим, в котором ставился v8 через `J:\update-ota.ufw`). В boot loop, когда приложение не доходит до USB-инициализации, soft key недоступен.
- Как отправить: USB control transfer на устройство `4C4A:4155`: `bmRequestType=0x03` (или `0x83`), `bRequest=0`, `wValue=0x00FC`, `wIndex=0x00FE`, `wLength=0` (например, через PyUSB; в Linux-варианте TuyaOpen-JieLi — SCSI CDB `0xFD` через `/dev/sg*`). После этого пульт должен перезагрузиться в ROM UBOOT и появиться как `4C4A:8057 WL80UBOOT1.00` (если не появился — значит, обработчик не сработал/не тот режим; устройство просто перезагрузится).
- В сообществе это рабочий приём: TuyaOpen-JieLi PR #26 «Active Zero-Touch Soft-Jump… re-enumerated `4C4A:8057` UBOOT device without requiring user to touch physical UPDATE/RST buttons», отправляет EP0 `GET_STATUS (wValue=0x00fc, wIndex=0x00fe)` и fallback SCSI `0xFD`; FM-1 stock V15 уходит в UBOOT по USB-MIDI SysEx `F0 22 24 07 35 7D F7` (`FM-1-transporter/docs/PROTOCOL.md`, `ARCHITECTURE.md`).

### 2.5. Кнопки и тест-поинты

- **DevKit `update` + `reset`**: по схеме `doc\datasheet\AC791N规格书\schematic\JL_AC79_DevKitBoard\JL_AC79_WIFI V1.0原理图.pdf` кнопка **K1 `UPDATA` («更新程序按键»)** одним контактом сидит на цепи **`SPI0_CS` / pin 1 (`/CS`) микросхемы U2 `25Q16`**, вторым — на GND; K2 `RESET` — в цепи питания/сброса (Q1 LPM9013 и т.п.). Т.е. «зажми update, нажми reset» = «замкни /CS внешней SPI Flash на GND и сбрось питание» — это частный случай официального способа №2 для **внешней** Flash. Для встроенной Flash такой кнопки быть не может. (Я сохранил вырез схемы: `extract\devkit_k1.png`; слова `UPDATA`, `25Q16`, `CS`, `SPI0_CS`.)
- **SDK `RESET=PB01_08_0`** (`isd_config_rule.c:115`) — конфигурация долгого нажатия PB01 для сброса (`PB1 default pull up`, «Long Press reset» в даташите), не download.
- **Кнопки Tilta** (KEY1/KEY2, джойстик, энкодер и т.д.) — обычные пользовательские клавиши, читаемые приложением; в открытой документации JieLi нет ROM-страпа «зажми кнопку → UBOOT». Комбинация кнопок на самом пульте не документирована и теоретически не обоснована (уверенность высокая, что её нет; проверить можно только безвредными попытками включения с зажатой кнопкой, но ожидать успеха не стоит).
- **Тест-поинты**: UART-пин (по `isd_config_rule.c`: `UTTX/UTRX` варианты PB00/PB05/PA05) — единственный документированный сервисный интерфейс, но для WL82 нет публичного UART-загрузчика; JTAG/sdtap (`sdtap=2` — PA9/PA10) требует фирменного инструмента и включённой опции. Распиновка U32 SINO6008 (QFN-32) неизвестна, поэтому искать тест-поинты около U32 без документации рискованно. Никаких «download»-пятаков в даташитах AC7915B6A/AC7911B/AC7913A не описано.

### 2.6. Автовход при невалидной Flash

Официальный документ и `how-to-enter-uboot.md:52-57`:
> «The chip can automatically enter the USB download mode if it couldn't boot off the main flash (for example if the flash is disconnected or if it doesn't have a valid firmware). Thus blank chips, which have empty flash from the factory, will immediately enter the USB download mode.»
> «1. 未烧录过固件的设备（FLASH内无烧录过有效程序/新的芯片/新的FLASH），通过USB线连接到电脑后即可自动进入下载模式»

Если устройство в boot loop (как было с v9), значит boot-область (`uboot.boot`, заголовок) цела — ROM что-то находит и запускает, поэтому сам в USB download не переходит. Это согласуется с тем, что OTA пишет только `app_core`.

### 2.7. Что происходит после входа в WL82 UBOOT (проверено сообществом)

- Устройство: **USB VID:PID `4C4A:8057`**, `iProduct = "WL80UBOOT1.00"`, SCSI INQUIRY vendor/product: `WL82 UBOOT1.00` (диск ~0 байт; **не форматировать**). Источники: `Tom-Rfid/jieli-usbkey-unbrick` README («`4c4a:8057` `WL80UBOOT1.00` … removable disk `WL82 UBOOT1.00`»); `FM-1-transporter/docs/PROTOCOL.md`; issue `jvitkauskas/m-flasher#49` (`lsusb`: `ID 4c4a:8057 WL80UBOOT1.00 WL80UBOOT1.00`); issue `Quixotic7/MvaveFM1Unbricker#14` («detected as WL82 UBOOT1.00 (VID_4C4A, PID_8057)»).
- Протокол: USB Mass Storage, Bulk-Only; 16-байтный CDB: `cmd (u16 BE)` + аргументы, добивка `0xFF`. ROM-стадия: `FB06` WRITE_MEMORY, `FD07` READ_MEMORY, `FB08` JUMP; в ROM данные памяти XOR-ятся `jl_crc_cipher`; watchdog ~4 с. Загрузчик: `FC09` READ_KEY (ожидается `980F`), `FC0A` GET_ONLINE_DEVICE (JEDEC ID, напр. `856014`), `FD05` READ_FLASH, `FB01` ERASE_SECTOR (4 КБ), `FB04` WRITE_FLASH; loader сбрасывает чип после ~3 с без команд. Загрузчик `wl82loader.bin` кладётся в RAM `0x1C02000` и запускается `JUMP(0x1C02000, arg=1)` (arg=1 → SPI NOR).
- В `jl-uboot-tool` README WL82/AC791N помечен как `unknown` (таблица в README), но в 2026 г. WL82 массово подтверждён на FM-1/SMK-37/Tank (FM-1 Transporter DEVLOG: загрузка лоадера, ключ `980F`, flash `856014`, чтение 1 МБ, перезапись секторов; UltraRig issue #721: `WL82 UBOOT1.00`, loader, полный бэкап). Наш локальный `data\usb-loaders.yaml` уже содержит запись `wl82` (`wl82loader.bin`, address `0x1c02000`, MengLi, block-size 512). **Уверенность высокая.**
- Запись: `run_jl.py --device jl:WL82 "read <addr> <len> <file>"` / `"write <addr> <file>"`; `write` сам стирает 4К-сектора в диапазоне `[addr, addr+len)`. Осторожно: скрипты `flash_chunks.py`, `repair_flash.py`, `recover_wheel.py` в `tools\jieli-ac79-eink-reader-main\tools\flash\` работают от абсолютного адреса 0 и при `base≠0` затрут начало Flash (см. `03_recovery_audit.md` §3.1).

---

## 3. VID/PID JieLi и `VID_0000&PID_0002` / code 0x2B

### 3.1. Наблюдаемые VID/PID

| Режим | VID:PID | Строки / примечание | Источник |
|---|---|---|---|
| **WL82/WL80 ROM UBOOT1.00** | **`4C4A:8057`** | `WL80UBOOT1.00`; SCSI-диск `WL82 UBOOT1.00` | Tom-Rfid README; FM-1-transporter; m-flasher#49; FM1Unbricker#14 |
| **Наш Tilta app U-disk** | **`4C4A:4155`** | дескриптор в образе `4A 4C 55 41`; SCSI INQUIRY `TILTA   UDISK           1.0001`; SCSI-диск в Windows — буква (J:) | decoded-full.bin `0x52b2b1`, `0x5307f5`; `handoff_utf8.md` (v8 через `J:`) |
| JieLi SDK демо (descriptor.c) | `4C4A:4155` | `idVendor 'J','L'`, `idProduct 'U','A'` (chip id) — фактически LE `0x4C4A`/`0x4155` | `apps\common\usb\device\descriptor.c:25-46` |
| Прочие JieLi app-режимы | `4C4A:C755` (FM-1 V15), `4C4A:4155` (BR25 UDISK, UACDemoV1.0 `4C4A:3435`, наушники `4C4A:4A55`, `4C4A:4558`, `4C4A:4455`) | VID всегда/часто `4C4A` = ASCII `'J','L'`; PID зависит от прошивки/дескриптора | rufus#2960; kagaimiq/jielie#11; battery-hub issues; FM-1-transporter |
| UBOOT других серий (WL83/AC792) | `4C4A:8057` (Inquiry `WL83UBOOT1.00`) | авто-детект по Inquiry; `wl83loader.bin` @ `0x00103000` | TuyaOpen-JieLi PR #26 / tests |
| Старые JieLi UBOOT/UDISK | SCSI vendor/product `BR25 UBOOT1.00` и т.п.; VID `4C4A` | Определяется по SCSI INQUIRY, а не только по VID/PID | jl-uboot-tool README; rufus#2960 |

> Примечание про «`4C4A:xx42`»: среди найденных реальных JieLi PID (8057, 4155, C755, 3435, 4A55, 4558, 4455) шаблона «xx42» нет. Возможно, имелся в виду `4C4A:4155` (наш U-disk) или `4C4A:8057` (UBOOT); в отчёте фиксирую фактические значения. Уверенность высокая.

### 3.2. `USB\VID_0000&PID_0002` + code `0x2B`

- `VID_0000&PID_0002` — **не идентификатор JieLi**, а синтетический Hardware ID, который Windows создаёт, когда не смогла прочитать дескриптор устройства: «Unknown USB Device (Device Descriptor Request Failed)», `USB\DEVICE_DESCRIPTOR_FAILURE`. Пример с точным текстом (VK Капсула, другой SoC): [librecapsula/capsula-jb#6](https://github.com/librecapsula/capsula-jb/issues/6):
  > «Неизвестное USB-устройство (сбой запроса дескриптора устройства) (Код 43, `USB\VID_0000&PID_0002`, `USB\DEVICE_DESCRIPTOR_FAILURE`)»
- **Code 0x2B = 43 decimal** (`CM_PROB_FAILED_POST_START`) — «Windows остановила это устройство, так как оно сообщило о неполадках (Код 43)». Это код проблемы PnP, а не «сервисный режим».
- Может ли это быть ROM UBOOT? **Нет.** ROM UBOOT отдаёт нормальный дескриптор `4C4A:8057` и SCSI-диск `WL82 UBOOT1.00`; в Device Manager это «дисковое устройство», а не «неизвестное USB-устройство». `VID_0000&PID_0002` означает, что устройство **не ответило на GET_DESCRIPTOR** (сбой энумерации).
- Почему это возможно у JieLi: (а) на этапе входа в boot mode ROM **поднимает D+** и слушает 1-мс SOF для калибровки — хост видит подключение и пытается читать дескриптор, но чип в этот момент не является USB-устройством и не отвечает → Windows может зафиксировать «Descriptor Request Failed»; (б) в boot loop/краш-цикле приложение может успевать поднять USB (или D+), но не отвечать; (в) плохой кабель/питание/помехи. Это симптом, а не режим. **Уверенность высокая.**

---

## 4. Сопоставление с нашим пультом (Tilta Nucleus Nano II Hand Wheel-M)

### 4.1. Что известно по железу и прошивке

- U32 `SINO6008` QFN-32 — главный (и, по сути, единственный) кандидат на AC79NN/WL82; внешняя 8-выводная SPI NOR на фото обеих сторон не найдена; U14 `AEKF` = MAX3051EKA (CAN), U2 = AT24C01C (EEPROM), U5 и второй 16-ногий не опознаны, CH32V203C8T6 и TLSR8251 — отдельные MCU (см. `03_recovery_audit.md`).
- Прошивка 2.2.12 — точно WL82: строки `WL82(AC791N) CHIP_ID: 0x%x`, `WL82 analog init ok`, XIP/SDRAM-адресация, SDK `wl82`.
- Приложение поднимает USB device: VID/PID `4C4A:4155`, SCSI `TILTA UDISK`. В `work/STATUS.md`/аудитах: v8 ставился через USB (`J:\update-ota.ufw`) — значит, в этом режиме USB-C пульта отдаёт данные в JieLi (через CH32V203 или напрямую — **не подтверждено**; если CH32 сидит на D+/D− как промежуточный контроллер/мультиплексор, USB_KEY может до JieLi не доходить).
- В прошивке есть EP0-обработчик soft-jump (`0x0400ca32`), см. 2.4. Значит, **пока пульт жив и показывает U-disk**, можно программно перевести его в ROM UBOOT без пайки и ключа.
- Текущее состояние: пульт работает на v2 (по данным родительской сессии); по `RECOVERY_AUDIT_REVISION.md` владелец сообщил, что пульт «снова заработал штатно», а затем через рабочий путь обновления установил v2; UBOOT для восстановления не использовался, метод «оживления» Codex — это, по имеющимся данным, не аппаратное восстановление, а повторное включение/обновление (причина boot loop v9 не установлена).

### 4.2. Вероятный способ восстановления без пайки (если снова «окирпичится»)

1. **Мягкие меры (без разборки):**
   - отключить батарею/выключить на 10–30 с, зарядить, включить; проверить, не ушёл ли boot loop сам (как это, судя по отчёту, и произошло);
   - если пульт энумерируется как U-disk `4C4A:4155` (`TILTA UDISK`): скопировать на него **штатный** `update-ota.ufw` (оригинал 2.2.12 или проверенный v2; имена `update-ota.ufw`/`HOST_OTA.UFW` поддерживаются — см. строки `update-ota.ufw`, `HOST_OTA.`, `tt_slave_ota_hook.c`) — это штатный USB-путь, которым ставился v8;
   - **soft-jump в UBOOT** (только если U-disk реально появился): отправить EP0 `GET_STATUS` `bmRequestType=0x03` (или `0x83`), `bRequest=0`, `wValue=0x00FC`, `wIndex=0x00FE`, `wLength=0`; ожидать перезагрузку и `4C4A:8057` `WL80UBOOT1.00`. Если не сработало — устройство просто перезагрузится, вреда быть не должно (но сначала лучше проверить на рабочем состоянии, когда есть чем вернуть из UBOOT).
   - Если U-disk не появляется и soft-jump недоступен — остаётся USB_KEY.
2. **USB_KEY через USB-C (без пайки в пульте, но с внешним ключом):**
   - Официально: купить/взять **Force Upgrade Tool 4.0** и подключить его target-side USB (мужской) к USB-C пульту через переходник/кабель USB-A→USB-C, сохраняющий D+/D−/GND; материнский USB донгла — к ПК. Но: донгл сбрасывает целевое устройство, отключая VBUS ≥250 мс; у пульта своя батарея, поэтому сброс, вероятно, придётся делать кнопкой питания пульта, а не донглом.
   - Самодельный вариант, проверенный на WL82 (FM-1/SMK-37): **Raspberry Pi 4/5** как хост + отправщик ключа: USB-A конец остаётся в Pi, USB-C конец — в пульте; D+ (зелёный) и D− (белый) через 100 Ом заводятся на GPIO17 (D+ клок) и GPIO27 (D− данные); ключ шлётся непрерывно, пульт включается/сбрасывается в течение ~6 с; после ACK Pi шлёт 1-мс импульсы и становится USB-хостом. Прошивка/скрипты: `Tom-Rfid/jieli-usbkey-unbrick`, `kurogedelic/FM-1-transporter` (XIAO RP2040), `JimR74/fm1-arduino-rescue`.
   - Критерий успеха — появление **`4C4A:8057` / `WL80UBOOT1.00` / SCSI-диск `WL82 UBOOT1.00`**, а не `VID_0000&PID_0002`.
   - **Риск/неизвестность:** топология USB-C ↔ CH32V203 ↔ U32; если CH32V203 — не пассивный проход, ключ может не дойти. Проверяется только опытом (безопасно для пульта: ключ — это просто сигнализация на D+/D−; worst case — не попадёт в UBOOT). Штатный data-кабель к ПК ключ не шлёт.
3. **Если UBOOT достигнут** — сначала **полный дамп 16 МБ** (дважды, сравнить SHA-256), найти `base` app-области по сигнатуре `90 f9 1b 1b 20 01 00 02` (оригинал 2.2.12) или `d2 c0 82 72 20 01 00 02` (v2/v8/v9-патч), проверить, что `[base, base+len)` не пересекает boot-область и хвост (VM/BTIF/EXIF/key_mac), и только потом писать `app_core` (orig 2.2.12 `decoded-full.bin`, 0x69229b, или `releases\v2\app_core_v2.bin`). Никаких `erasechip`. После записи — readback + SHA-256 + `verify-inner`.

### 4.3. Форматы образов: `.ufw` vs raw `app_core` vs `isd_config`/`uboot.boot`

| Артефакт | Что это | Куда/как применяется | Есть ли у нас |
|---|---|---|---|
| **Tilta `update-ota.ufw`** (напр. `update-ota-2.2.12.ufw`, v2…v9) | Контейнер Tilta: заголовок 64 Б (2 записи TOC: `update_data`, `app_core`; CRC16-XMODEM entry/content; XOR-маска тела `K[262144]`); тело = sdfile-образ `app_core` | Только штатным апдейтером Tilta (Wi-Fi OTA `tt_host_ota` или U-disk `tt_slave_ota_hook`/`HOST_OTA.UFW`); **не** пишется напрямую через UBOOT | Да (оригинал, v2…v9) |
| **`app_core`** (расшифрованное тело `.ufw`, `decoded-full.bin`, 0x69229b) | sdfile-образ app-области: `app_area_head`, `app.bin` (0x120…), `cfg_tool.bin`, `ui_res`, `cfg`; метаданные VM/PRCT/BTIF/EXIF (не сами данные) | Пишется в физическую app-область Flash по `base` (определяется из полного дампа) — либо OTA-апдейтером, либо `write <base> app_core.bin` через UBOOT-лоадер. Внутренние CRC16 обязательны | Да (orig, v2; v7/v8/v9 — только как источник, v9 не использовать) |
| **JieLi full firmware `jl_isd.fw` / `jl_isd.ufw` / `update.ufw`** | Полный образ, собираемый SDK: `uboot.boot` + `app.bin` (+`cfg_tool.bin`, `ui_res`, `audlogo`, `cfg`) по `isd_config.ini` (раскладка, `FLASH_SIZE`, VM/PRCT/BTIF, `PID/VID`, порт SPI, `ENTRY`, `RESET`, ключи) → `isd_download.exe` → `fw_add.exe` → `ufw_maker.exe -fw_to_ufw jl_isd.fw` → `jl_isd.ufw` = `update.ufw` для SD/U-disk | Для «полного» восстановления через isd_download/UBOOT2.00/флешку; требует **родных** Tilta `uboot.boot` и `isd_config.ini`; generic SDK-шаблон не подходит (см. `note.txt`: несовпадение uboot/VM/reserved/backup-mode ломает обновление) | Нет (только generic SDK `cpu\wl82\tools\uboot.boot`, `isd_config_rule.c`, `wl82loader.bin`, `isd_download.exe`, `ufw_maker.exe` — как справочный инструментарий) |
| **JieLi SDK `wl82loader.bin`** (24 064 Б) | RAM-лоадер для UBOOT1.00: загружается в `0x1C02000`, даёт команды чтения/стирания/записи Flash | `run_jl.py --device jl:WL82 ...` / FM-1 Transporter / M-Flasher и т.п. | Да (`cpu\wl82\tools\wl82loader.bin`; `jl-uboot-tool\data\loaderblobs\usb\wl82loader.bin`) |
| **`isd_config.ini` / `uboot.boot`** | Конфиг раскладки Flash и второй загрузчик; в `isd_config_rule.c` шаблон для AC791N (`FLASH_SIZE`, `CHIP_NAME=AC791N`, `OSC0 24MHz`, `SYS_CLK=320MHz`, `SPI=2_1_0_0`, `RESET=PB01_08_0`, `VM/PRCT/BTIF` и т.д.) | Нужны для генерации полного `update.ufw`/`jl_isd.bin`; запись generic в наш пульт опасна | Только generic SDK-шаблон; родных Tilta нет |

Вывод по образам: для нашего случая «безопасный минимум» — **raw `app_core` по правильному base** (после полного дампа). `.ufw` — только для штатного OTA/U-disk апдейтера; для UBOOT его надо распаковывать (`ufw_tool.py unpack`), т.к. UBOOT-лоадер понимает только raw Flash-содержимое. Полный `jl_isd.ufw` из generic SDK собирать **нельзя** (нет Tilta `isd_config.ini`/`uboot.boot`, есть риск снести `key_mac`/trim/калибровки/раскладку VM/BTIF/EXIF и получить несовместимый uboot).

### 4.4. Чего НЕ делать (повторно и жёстко)

- **Не замыкать U14** (MAX3051EKA, CAN-трансивер; pin2 GND — pin4 RXD и т.п. — это не flash; можно сжечь CAN-цепь). Ошибочные материалы `work\recovery\flash_pinout_ru.png`, `Tilta_UBOOT_U14_pinout.jpg`, `Tilta_UBOOT_U14_location.jpg` — не использовать.
- **Не замыкать U5, U6, U4, U11, U31, U22, MP3, Q6 и любые неопознанные** компоненты; не замыкать VCC–GND; не «тыкать» в выводы U32 наугад.
- Не искать «кнопку UBOOT» на пульте: её роль на DevKit выполняет замыкание /CS внешней Flash; у нас внешней Flash нет.
- Не запускать `isd_download.exe`, `SM01-DFU.exe`, `write_file_to_flash.bat` из SDK, `flash_chunks.py`/`repair_flash.py`/`recover_wheel.py` (абсолютные адреса от 0), `erasechip`, `write 0 ...`.
- Не писать `decoded_sony_v8/v9.bin` из `work\patch\` (устаревшие, CRC FAIL), не писать v9 ни в каком виде; не заливать полный дамп обратно/чужие дампы; не трогать `key_mac`/`EXIF`/`BTIF`/`VM`.
- Не копировать `update-ota.ufw` на U-disk, если версия/содержимое не проверены; не использовать U-disk с именем `HOST_OTA.UFW`, если не уверены в назначении файла (в прошивке есть оба хука: `tt_slave_ota_hook.c`, `HOST_OTA.`).

---

## 5. Практические выводы

**Сейчас (пульт работает на v2):**
1. Ничего не открывать и не замыкать. Зафиксировать текущее состояние: версия, что показывает USB (`4C4A:4155` / `TILTA UDISK`), какие файлы видит Windows.
2. Подготовить (не применять без нужды) «аптечку»:
   - сохранённые `orig 2.2.12` `app_core` (`decoded-full.bin` + sha256) и `releases\v2\app_core_v2.bin`;
   - `wl82loader.bin`, `jl-uboot-tool` (Python 3.15, yaml/tqdm/crcmod уже проверены), `probe_usb.py`;
   - на будущее — Raspberry Pi 4/5 (или XIAO RP2040) + USB-C переходник/кабель с доступом к D+/D−/GND для USB_KEY (`Tom-Rfid/jieli-usbkey-unbrick`, `FM-1-transporter`).
3. Если понадобится проверить soft-jump — делать это только на заведомо рабочем пульте в режиме U-disk, когда под рукой инструмент для возврата из UBOOT (иначе пульт останется в UBOOT до передёргивания питания/`reset`; впрочем, `reset`/передёргивание батареи возвращают его в обычную прошивку, если ничего не писать).

**Если снова boot loop / «кирпич»:**
1. Выключить/включить, отключить батарею на 10–30 с, зарядить; проверить, не восстановился ли сам (как в прошлый раз).
2. Подключить USB-C к ПК, подождать 10–30 с: появился ли U-disk `TILTA UDISK` (`4C4A:4155`) или хотя бы `4C4A:8057`?
   - Если U-disk есть → штатный путь: положить проверенный `update-ota.ufw` (orig 2.2.12 или v2) по инструкции; либо (если нужно именно UBOOT) — soft-jump EP0 `GET_STATUS(0xFC,0xFE, len=0)`.
   - Если только `VID_0000&PID_0002`/Code 43 — это не UBOOT; подождать/переподключить на другом порту (лучше напрямую в USB 2.0-порт, без хабов); если не проходит — USB_KEY.
   - Если вообще ничего — USB_KEY (Raspberry Pi/донгл) на USB-C; ключ шлётся до включения/сброса пульта, затем 1-мс импульсы; ждать `4C4A:8057`.
3. В UBOOT — только чтение: полный дамп 16 МБ ×2, анализ `base`, затем (при необходимости) запись только `app_core` по `base`, readback + CRC.

**Чего нельзя:** см. 4.4. Главное — не замыкать U14/U5/U6/неизвестные чипы и не лить generic SDK-образы.

---

## 6. Источники и цитаты

### 6.1. Локальные (SDK, проект, артефакты)

- `C:\tools\sdk\fw-AC79_AIoT_SDK-release-AC79NN_SDK_V1.1.0-master\doc\stuff\usb updater.pdf` — официальный мануал «强制升级工具4.0»: режимы DIP (usbkey/ispkey), принцип «сброс + рукопожатие → режим принудительного обновления → диск в PC», кнопка донгла отключает питание ≥250 мс, UART-апгрейд (LDOIN у AC697x+), flash-операции (RX→CS, DP→CLK, DM→DO+DI). Текст извлечён в `extract\usb updater.txt`.
- `...\doc\datasheet\AC791N规格书\datasheet\AC791N选型表230324.xlsx` — `AC7915B6A`: QFN52, SDRAM 1M×16 + FLASH 16Mbit; `AC7913A6`: QFN40, FLASH 16Mbit; `AC7911B8`: QFN48, FLASH 8Mbit.
- `...\doc\datasheet\AC791N规格书\datasheet\AC7915B6A_Datasheet_V1.2_20230303.pdf`, стр. 15/17 — «Package Type Specification … different chips (different packages or bindings) … 6: 16Mbit Flash … 7: 128Mbit Flash». Текст: `extract\AC7915B6A_Datasheet_V1.2_20230303.txt`.
- `...\doc\datasheet\AC791N规格书\schematic\AC7913A-WIFI音箱(单MIC差分)\AC7913A_WIFI音箱参考原理图V1.2_20220617.pdf` — «由于AC7913A6已经内封了Flash…», «(需外挂Flash)/(内置16Mbit Flash)».
- `...\doc\datasheet\AC791N规格书\schematic\JL_AC79_DevKitBoard\JL_AC79_WIFI V1.0原理图.pdf` — K1 `UPDATA` («更新程序按键») → `/CS` pin 1 U2 `25Q16` и GND; K2 `RESET` — цепь питания/сброса. Вырез: `extract\devkit_k1.png`.
- `...\cpu\wl82\tools\isd_config_rule.c` — `CHIP_NAME=AC791N`, `FLASH_SIZE=1M…64M`, `ENTRY=0x2000120` (SFC) / `0x4000120` (SDRAM), `SPI=2_1_0_0`, `OSC=OSC0; OSC_FREQ=24MHz`, `SYS_CLK=320MHz`, `//UTRX=PB05;串口升级[PB00 PB05 PA05]`, `RESET=PB01_08_0`, `UPDATE_JUMP=0`.
- `...\cpu\wl82\tools\download.c:45-97` — сборка: `isd_download.exe isd_config.ini -tonorflash -dev wl82 -boot 0x1c02000 -div1 -wait 300 -uboot uboot.boot -app app.bin cfg_tool.bin -res ... -reboot 500`; `fw_add.exe -noenc -fw jl_isd.fw -add ota.bin -type 100 -out jl_isd.fw`; `fw_add.exe -noenc -fw jl_isd.fw -add script.ver -out jl_isd.fw`; `ufw_maker.exe -fw_to_ufw jl_isd.fw`; `copy jl_isd.ufw update.ufw`.
- `...\cpu\wl82\tools\upgrade.bat` — `jl_isd.ufw` → `update.ufw` «на корень SD-карты/U-диска, вставить и включить»; `db_update_files_data.bin` → `update-ota.ufw` для сетевого OTA. `note.txt` — предупреждения о несовпадении `uboot.boot`, VM/reserved и single/dual-bank.
- `...\cpu\wl82\tools\` — `uboot.boot` 13 704 Б, `uboot_no_ota.boot` 13 028 Б, `wl82loader.bin` 24 064 Б, `isd_download.exe`, `ufw_maker.exe`, `fw_add.exe`, `SM01-DFU.exe`, `ota.bin`, `usb_update2.bin`.
- `...\apps\common\usb\device\user_setup.c:169-199` — EP0 `GET_STATUS` `wValue=0xfc`, `wIndex=0xfe`: `wLength==8` → ответ `0xFF`×8; `wLength==0` → `go_mask_usb_updata()`.
- `...\apps\common\usb\device\msd_upgrade.c:12-70` — `UPGRADE_USB_HARD_KEY/SOFT_KEY/UART_KEY`; `go_mask_usb_updata()` → `nvram_set_boot_state(2)`, `JL_CLOCK->PWR_CON |= 1<<4`, `while(1)`; `private_scsi_cmd`: `0xFB/0xFD/0xFC` → `go_mask_usb_updata()`.
- `...\apps\common\usb\usb_common_def.h:96-102` — `TCFG_PC_ENABLE` → `TCFG_PC_UPDATE=1`.
- `...\apps\common\usb\device\descriptor.c:25-46` — `'J','L'` / `'U','A'` (VID 0x4C4A, PID 0x4155).
- `...\apps\common\config\new_cfg_tool.c:179-194` — `cfg_tool_go_mask_usb_updata()`: `nvram_set_boot_state(2)`, `PWR_CON |= 1<<4`.
- `<PROJECT_ROOT>\tilta-nano2-ota\decoded-full.bin` — 0x69229b; дескриптор `12 01 00 02 00 00 00 40 4A 4C 55 41 00 01 01 02 03 01` @0x52b2b1; SCSI INQUIRY `TILTA   UDISK           1.0001` @0x5307f5; `usb_msd0/1`, `vir_udisk`, `update-ota.ufw`, `HOST_OTA.`, `msd.c`; `setup_other` VA 0x0400ca32 (XIP 0x0200ca32, указатель в `0x040059c2`/decoded 0x59c4).
- `...\tilta-nano2-patch\tools\jieli-ac79-eink-reader-main\third_party\jl-uboot-tool\` — `README.md` (WL82 unknown; wl82loader @0x1c02000; протокол), `docs\how-to-enter-uboot.md` (донгл, USB_KEY 0x16EF, ISP_KEY, автовход пустого чипа, SOF-калибровка, хабы; **внимание: в этом файле опечатка/противоречие по полярности D+/D−**), `docs\usb-loader-v2.md` (команды, `wl82loader.bin`), `data\usb-loaders.yaml` (wl82: 0x1c02000, MengLi, block 512), `docs\what-is-uboot.md` (UBOOT1.00 = MaskROM, read/write memory/jump; UBOOT2.00 = uboot.boot старых серий).
- `...\tilta-nano2-patch\work\ufw_repack.md` — формат `.ufw` и `app_core`, CRC16, маска, sdfile-записи VM/PRCT/BTIF/EXIF.
- `...\AppData\Local\Temp\<tool>\review\03_recovery_audit.md` (ред. 2) — U14 = MAX3051EKA CAN, внешняя NOR не найдена, `jl-uboot-tool`/опасные скрипты, план восстановления.
- `<WORK_DIR>\recovery_audit\RECOVERY_AUDIT_REVISION.md` — владелец сообщил о штатной работе и установке v2; UBOOT не использовался; ссылки на официальные доки JieLi; предупреждения о generic `isd_config`/`uboot.boot`.
- `...\tilta-nano2-patch\work\STATUS.md`, `HANDOFF.md`, `04_version_history_audit.md` — v8 ставился через USB (J:), v9 — Wi-Fi OTA → boot loop; v2 — рабочий.

### 6.2. Интернет (проверено 2026-12-26)

- Официальная документация JieLi AC79, «2.3. USB下载程序»: https://doc.zh-jieli.com/AC79/zh-cn/master/getting_started/preparation/update.html — цитаты в §2.2 (DevKit `update`+`reset` → `WL82 UBOOT1.00 USB Device`; способы входа: пустой Flash — авто; внешняя Flash — MISO→GND; **внутренняя Flash — Force Upgrade Tool**; USB slave — авто-загрузка при работающей прошивке).
- Официальный мануал Force Upgrade Tool 4.0: https://jl-update.oss-cn-shenzhen.aliyuncs.com/updator4doc.pdf (локальная копия — `doc\stuff\usb updater.pdf`).
- Официальный пример подключения Force Upgrade Tool: https://doc.zh-jieli.com/GPMCU/zh-cn/master/getting_started/hardware_connect/index.html — «母头 USB 端 … к PC, 公头 USB 端 … к плате; если донгл не питает — отдельное питание; альтернатива — update+reset».
- kagaimiq/jielie, USB_KEY: https://kagaimiq.github.io/jielie/isp/usb/usb-key.html — «The key is a 16-bit number 0x16EF … MSB-first … D+ being the clock … D- being the data …», ACK 1–2 мс, SOF-калибровка, «The chip can automatically enter the USB download mode if it couldn't boot off the main flash».
- kagaimiq/jl-uboot-tool: https://github.com/kagaimiq/jl-uboot-tool (`README.md`, `docs/how-to-enter-uboot.md`, `docs/usb-protocol.md`, `docs/usb-loader-v2.md`).
- FM-1 Transporter (проверено на WL82/FM-1): https://github.com/kurogedelic/FM-1-transporter — `docs/PROTOCOL.md` («USB_KEY 0x16EF, MSB first, D+ = clock and D- = data. Only this polarity works… Stock V15 also enters UBOOT on the USB-MIDI packet F0 22 24 07 35 7D F7»; UBOOT `4C4A:8057` `WL80UBOOT1.00`; команды; раскладка 1 МиБ), `docs/ARCHITECTURE.md` («Stock V15 (`4C4A:C755`): the soft key moves it to UBOOT. UBOOT (`4C4A:8057`)»), `src/recovery.c` (Polarity A, 1-мс импульсы, полярность/перепутанные D+/D−), `docs/DEVLOG.md`, `tools/fm1t.py`.
- jieli-usbkey-unbrick (Raspberry Pi, без вскрытия): https://github.com/Tom-Rfid/jieli-usbkey-unbrick — «The key is the 16-bit number 0x16EF, sent most significant bit first, with D+ as the clock and D− as the data… appears as `4c4a:8057` `WL80UBOOT1.00` … removable disk `WL82 UBOOT1.00` … The key works through the cable: no need to open the device. On these boards the flash sits inside the JieLi package, so there is no flash chip to short anyway.»
- TuyaOpen-JieLi PR #26 (soft-jump, авто-детект WL82/WL83): https://github.com/tuya/TuyaOpen-JieLi/pull/26 — «sends USB EP0 GET_STATUS (wValue=0x00fc, wIndex=0x00fe) and fallback SCSI BOT 0xFD… re-enumerated `4C4A:8057` UBOOT device… uploads `wl82loader.bin` @ `0x01C02000` vs `wl83loader.bin` @ `0x00103000`».
- M-Flasher #49 (lsusb `4c4a:8057`): https://github.com/jvitkauskas/m-flasher/issues/49; MvaveFM1Unbricker #14: https://github.com/Quixotic7/MvaveFM1Unbricker/issues/14; UltraRig #721 (Tank Mini WL82, `4C4A:C755` app → soft key → `WL82 UBOOT1.00`, loader, backup): https://github.com/manuaguirre9/ultrarig/issues/721; Felucca #353 и Loom-FM-1 #1 (нет кнопки восстановления; нужен Transporter / USB_KEY): https://github.com/hugelton/Felucca/issues/353 , https://github.com/Co-oscillator/Loom-FM-1/issues/1.
- FartyPants/fm1-piano #4 («Sending 0x7D … reboots into the JieLi boot ROM … USB 4C4A:8057 `WL80UBOOT1.00`, interface class 8 (mass storage) … UBOOT1.00 only supports memory read/write/jump…»): https://github.com/FartyPants/fm1-piano/issues/4.
- librecapsula/capsula-jb #6 — пример точного текста Windows: «Неизвестное USB-устройство (сбой запроса дескриптора устройства) (Код 43, `USB\VID_0000&PID_0002`, `USB\DEVICE_DESCRIPTOR_FAILURE`)»: https://github.com/librecapsula/capsula-jb/issues/6.
- Прочие VID/PID JieLi: rufus #2960 (`BR25 UDISK USB Device` 4C4A:4155); kagaimiq/jielie #11 (`idVendor=4c4a, idProduct=3435 … UC03 UDISK OTP`); battery-hub #233/#626/#8 (4C4A:4155/4558/4455); cngksy/wireless-battery #45 (4C4A:4155).
- BlackBox-подобный кейс с USB-key через RP2040 + USB-мультиплексор TS3USB221 (полезно как схема «ключ → затем хост»): https://github.com/mfk096/openpocket/pull/1.

---

## 7. Сводка уверенности

| Утверждение | Уверенность | Основание |
|---|---|---|
| В семействе AC791N/AC79NN есть SiP со встроенной Flash (8/16 Мбит; до 128 Мбит по даташиту) | **Высокая** | Таблица выбора AC791N; §4 даташитов; схема AC7913A; FM-1 (AC7911B8) |
| U32 SINO6008 = кастомно маркированный AC79NN/WL82, скорее всего SiP с 128 Мбит NOR | **Средняя‑высокая** | Нет внешней NOR и кварца; маркировка не в даташитах; поведение/прошивка WL82; прямого подтверждения нет |
| Для встроенной Flash официальный вход в download — Force Upgrade Tool / USB_KEY; кнопок/страпов нет | **Высокая** | Официальный док JieLi AC79 (п.3); мануал Force Upgrade Tool; схема DevKit (K1 = /CS внешней 25Q16); kagaimiq |
| USB_KEY = последовательность 0x16EF (D+ клок, D− данные, MSB first, ~50 кГц), ACK 1–2 мс, затем 1-мс импульсы | **Высокая** | kagaimiq jielie; FM-1-transporter (проверено на железе); Tom-Rfid (проверено) |
| WL82 UBOOT = `4C4A:8057`, `WL80UBOOT1.00`, диск `WL82 UBOOT1.00`, `wl82loader.bin` @0x1C02000, команды чтения/записи | **Высокая** | FM-1-transporter PROTOCOL/DEVLOG; Tom-Rfid; m-flasher#49; FM1Unbricker#14; UltraRig#721; локальный `usb-loaders.yaml` |
| В нашей прошивке есть EP0 soft-jump `GET_STATUS wValue=0xFC wIndex=0xFE wLength=0` | **Высокая** | Дизассемблер `0x0400ca32` + указатель `0x0200ca32` в USB-стеке (`0x040059c2`); SDK `user_setup.c`/`msd_upgrade.c` |
| Наш app U-disk = `4C4A:4155`, SCSI `TILTA UDISK 1.0001` | **Высокая** | Дескриптор и строка INQUIRY в `decoded-full.bin`; v8 ставился через `J:` |
| `VID_0000&PID_0002` + Code 43 (0x2B) = сбой чтения дескриптора, не UBOOT | **Высокая** | librecapsula#6 (точный текст Windows); логика USB; UBOOT имеет VID/PID 4C4A:8057 |
| Для записи через UBOOT нужен raw `app_core` по `base`; `.ufw` — контейнер; generic `jl_isd.ufw`/`isd_config`/`uboot.boot` для Tilta нет | **Высокая** | `ufw_repack.md`; SDK `download.c`/`note.txt`; `RECOVERY_AUDIT_REVISION.md` |
| USB_KEY через USB-C пульта физически достигнет U32 (нет блокирующего CH32V203/мультиплексора) | **Средняя/неизвестно** | U-disk JieLi работает через USB-C, но роль CH32V203 в тракте D+/D− не подтверждена; проверяется только опытом |
| Применимость soft-jump на нашем пульте в режиме U-disk | **Средняя‑высокая** | Код и указатель на месте; не проверено на живом устройстве; зависит от активации USB device в нужном режиме |
| Текущее «оживление» после v9 было сделано без UBOOT (штатное включение + установка v2) | **Средняя** (по отчёту владельца) | `RECOVERY_AUDIT_REVISION.md`; точный метод и причина boot loop не установлены |
