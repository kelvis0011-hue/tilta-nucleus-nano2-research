# Мультибренд BLE для Tilta Nucleus Nano II (Hand Wheel-M, AC79NN/WL82, прошивка 2.2.12 + модуль `sony_ble`)

Дата: 2026-12-26. Ветка: `cam_brands`. Рабочая папка: `tilta-nano2-patch\work\cam_brands\`.
Статус: **только анализ и проектирование** (устройство не трогалось, образ не пересобирался; живых камер других брендов не было).
Обозначения достоверности: **[LIVE]** — проверено на нашем пульте/камере; **[RE]** — наш статический реверс образа/SDK; **[OPEN]** — открытые RE-проекты (см. §1); **[?]** — не подтверждено, требует живой проверки.

> **УСТАРЕЛО/ИСТОРИЧЕСКИЙ ПЛАН (баннер 26.12, аудит 02_docs_audit):** документ написан 26.12 ~12:37 как проект ветки `cam_brands` (прошивки v5/v6/v7 «в будущем»). После него собирались и прошивались v1–v9 (все в `REJECTED\BAD_UWF\`), 26.12 пульт восстановлен на **v2** (работает REC + ручной BT), новые прошивки **не собираются и не планируются**; ветка мультибренда не реализована. Упомянутые ниже `pc_link v5`, «v5 уже нейтрализовал Wi-Fi LE-off», `cam_auto_tick` и т.п. — проектные допущения, не факт финальных сборок (в v8/v9 Wi-Fi/UI NOP'ы не применялись; v7 не тестировалась). Актуальное состояние — `STATUS.md`.

---

## 0. TL;DR

1. **По открытым данным реально добавить 4–6 брендов**, но «из коробки без живых камер» — только кодовую часть; фильтры рекламы и pairing придётся проверить на живых камерах.
2. **Sony ZV-E1** уже работает ([LIVE] REC `01 0f`/`01 0e`, статус `ff02 02 d5 xx`; зум-джоги `02 6d 20/6c 00/6b 20/6a 00` [LIVE-частично]). Его профиль остаётся дефолтным.
3. **Canon EOS Remote (BR-E1)** — самый простой и полезный кандидат: 1 байт на команду (`0x8C` press / `0x0C` release, focus `0x4C`, tele/wide `0x2C`/`0x1C`), 2 характеристики, но **в рекламе только service UUID `00050000-…`** → штатный фильтр `check_device_is_match` (name/tag/addr) его не ловит; нужен либо `cam name <точное имя>`/`cam addr <MAC>` (v6), либо hook (v7).
4. **Nikon Remote (ML-L7-семейство)** — без SMP, app-handshake из 2 записей (17-байтные кадры через `00002087` с indication-ответами), затем shutter `00002083` `{mode,cmd}`. **Fujifilm Basic** — без SMP, но нужен токен из mfr data рекламы (перехват в hook). **GoPro** — простые TLV-команды в `b5f90072` (service `0xfea6`). **Insta360 X3/X4** — 16-байтные пакеты в `be81` (service `0xbe80`), X5 — другой протокол. **Fujifilm Secure** (прошивки ~07.2025+) — LE SC + 15 UUID-записей (лимит 16) и 12 подписок — рискованно. **Canon EOS Smart** — длинный handshake. **Lumix/Leica** — BLE не управляет записью (Wi-Fi/wake/геотеги) → не в эту ветку. **BMPCC** — уже в образе (passthrough).
5. **Ограничения прошивки [RE]**: `SUPPORT_MAX_CLIENT=1`, `CLIENT_MATCH_CONN_MAX=1`, один слот bond (20 Б, VM id 82), `client_conn_cfg_t` 20 Б, `match_dev_cfg_t` 8 Б, `target_uuid_t` 40 Б, `opt_handle_table` = 16 записей. Одновременно матчить несколько камер штатный код **не может** (и соединяться можно только с одной). С v7-hook можно **детектировать** несколько брендов, но соединение всё равно одно.
6. **Архитектура**: `cam_profile_t` (const, XIP-хвост) на профиль; 28-байтная щель `0x042fab24` переименовывается в `cam_state_t` (совместимо с pc_link v5: `pad[0]`→`flags` bit0 на `0x042fab36`, `profile_id` на `+19`, `ext*` на `+24`); `cam_ext_t` (~104 Б) в heap через `malloc` (нового `.bss` нет); при `cam_select` пересобираются `ext->match`/`ext->cfg` в RAM и подменяется `G_CLIENT_CONFIG` (`0x042e992c`).
7. **Bond**: при смене бренда нужно `client_clear_bonding_info()` (`0x0203d7a0`), иначе paired-address fast path в `resolve_adv_report` переподключит старую камеру **до** проверки фильтра. Мульти-bond (сохранение 20-байтных записей по профилям в VM/SD) — только v7+ и с риском по SM-ключам стека.
8. **SM**: стек умеет Just Works и Passkey Entry с фиксированным `123456` (`ble_cbk_passkey_input`), IO cap `NoInputNoOutput` → камеры, требующие numeric comparison (Ricoh, возможно Fuji Secure/GoPro), могут не спариться.
9. **Память**: запас хвоста `.ufw` до `0x6C0000` = **187 685 Б** от оригинала; после v5 (sony+pc_link, 4 891 Б) свободно **182 794 Б (178.5 КиБ)**. Оценка всего мультибренд-модуля (все профили + hook) ~**7.1 КБ** → останется ~171.6 КиБ. RAM: +~84 Б heap, таблицы в XIP (const).
10. **Roadmap**: v6 — ядро `cam_profile` + SONY/BMPCC + CANON_R/NIKON_R/GOPRO/INSTA_X3 (фильтр через `cam name/addr`), pc_link `cam list|select|name|addr|reset`, переключение двойным кликом REC при disconnected; v7 — `cam_match_hook` (мульти-детект, prefix, токен/серийник), FUJI_B/FUJI_S, Sony generic, VM-персистентность, пункт меню; v8/исследования — CANON_S, INSTA X5, Ricoh, Lumix/Leica (Wi-Fi).

---

## 1. Источники и уровни достоверности

| Источник | Что взято | Лицензия/пометка |
|---|---|---|
| `work/le_client_map.md`, `work/app_ble_ui.md`, `work/sony_ble_protocol.md`, `HANDOFF.md`, `work/inject_layout.md`, `work/pc_link/*` | ABI LE multi-client, адреса, состояние, pc_link, бюджет хвоста | наш [RE]/[LIVE] |
| `%TEMP%\<tool>\accel\app_dis_utf8.txt` (дизасм образа) | проверка `check_device_is_match` (0x4003870), `check_target_uuid_match` (0x4003128), лимит 16 записей, вызовы syscfg | [RE] |
| **gkoh/furble** (lib/furble: `CanonEOSRemote`, `CanonEOSSmart`, `Nikon*`, `Fujifilm*`, `Sony`, `Ricoh`, `CameraList`, `Scan`) | GATT-таблицы и последовательности Canon/Nikon/Fuji/GoPro-подобных UI-паттернов, Sony | **MIT** (можно переиспользовать код с атрибуцией; мы пишем свой C) |
| **ids1024/cannon-bluetooth-remote** + блог iandouglasscott.com (2017, 2018) | BR-E1: GATT-таблица remote/phone интерфейсов (handles f5xx/f1xx/f2xx), 1-байтные команды | MIT (код), факты |
| **ArthurFDLR/BR-M5** (`CanonBLERemote`), **pklaus/canoremote** | BR-E1 pairing (`0x03`+имя), trigger `0x8C`→`0x0C`, write без ответа | MIT (BR-M5), факты |
| **KonradIT/gopro-ble-py**, **sepp89117/GoPro_Web_RC** | GoPro BLE: UUID `fea6`, `b5f90072/73`, TLV-команды | факты (Open GoPro) |
| **20Godwin/insta360-x3-custom-clicker**, **TheAngryRaven/insta360-ble-gps-spec**, **xaionaro-go/insta360ctl**, **soul667/insta360-x5-toolkit** | Insta360: `be80/be81/be82`, 16-байтный пакет, cmd id; X5 — другой протокол; GPS-remote `ce80` | факты/код |
| **sapoepsilon/lumix-remote** (`docs/ble-power-protocol.md`, `bluetooth-research.md`, `ble-prior-art.md`), **tobiasbrummer/lux-lat-long-log** (`PROTOCOL.md`) | Lumix S5: GATT, MEI0, Wi-Fi purpose, remote-controller `7be5fd56` | факты/декомпиляция LUMIX Sync |
| **petabyt/libfuji** (`src/bluetooth.c`), **maam00/fujikit** (`docs/FUJIFILM-PROTOCOL.md`) | Fujifilm BLE UUID, shutter-команды, secure-профиль | GPL/факты — использовать только факты |
| SDK `C:\tools\sdk\fw-AC79_AIoT_SDK-…\include_lib\utils\syscfg\syscfg_id.h` | диапазон user-defined VM id 1..59, `CFG_BLE_MODE_INFO=82`, `CFG_BT_NAME=101`… | [RE] |

---

## 2. Сводная матрица брендов

| # | Бренд / профиль | Advertising (фильтр) | GATT (сервис → характеристики) | Security / pairing | REC start/stop | Фото / видео | Зум | Фокус | Формат / write | Сложность | Приоритет |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | **Sony ZV-E1** `sony` | mfr `0x012d` type `0003` mode22 (ff/bf); **имя `ZV-E1`** (exact) — штатный фильтр OK | `8000ff00` → `ff01` W, `ff02` N | LE SC Just Works, bond | `01 0f` (+`01 0e`) toggle; `01 09` тоже toggle; `01 08` не стоп | `01 09/01 08` (затвор), focus `01 07/01 06`; статус `ff02 [02,id,fl]`: d5 rec, a0 shutter, 3f focus | `02 6d 20 / 6c 00` (tele), `02 6b 20 / 6a 00` (wide) (и альт. `45/44/47/46`) | half `01 07/01 06` | 2–3 Б; WRITE with rsp (att_op 5) | сделано | **P0** |
| 2 | **Sony generic** `sony_tag` | mfr payload префикс `2D 01 03 00` (company 0x012d + type 0x0003) | то же `8000ff00` | то же | то же (кнопки общие) | то же | джоги — проверить | half | то же | низкая (hook prefix) | P2 |
| 3 | **Canon EOS Remote (BR-E1)** `canon_r` | advertising **service UUID `00050000-0000-1000-0000-d8492fffa821`**; имя снять сканом | `00050000` → `00050002` W/WNR (имя/пара), `00050003` W/WNR (команды), `00050004/06/07/0b` indicate, `00050005/0a/0c` W | BLE pairing (camera «Pairing» → подтвердить), bond; Just Works/legacy | press `0x8C` → release `0x0C` (в movie-режиме камеры = старт/стоп) | фото: `0x8C`→`0x0C` (drive mode «Remote»/«Self-timer: Remote»); half `0x4C`→`0x0C` | кандидат: `0x2C` hold → `0x0C` (tele), `0x1C` → `0x0C` (wide) [?] | half `0x4C` | 1 байт; WRITE или WNR (оба в props 0x0c) | низкая | **P1** |
| 4 | **Nikon Remote (ML-L7-семейство)** `nikon_r` | advertising service **`0000de00-3dd4-4255-8d62-6dc7b9bd5561`**, без mfr data; имя снять сканом | `0000de00` → `00002087` I (pair/control), `00002084` I, `00002083` W (shutter), `00002080/82/86` W (R1/W1/R2, не исп.) | **SMP нет**; app-handshake (stage1/3 → indications stage2/4) | `{02,02}` + `{02,00}` (MODE_SHUTTER press/release) | то же; mode `0x03` video, `0x04` menu, `0x05` playback | не описан (кандидаты 2080/2082/2086) [?] | нет | 2 Б write; 17-Б кадры handshake; indications | средняя | **P1** |
| 5 | **Fujifilm Basic** `fuji_b` | mfr `0x04d8` payload `02` + 4Б token (`D8 04 02 tt tt tt tt`); adv service `af854c2e…` (CR) / `117c4142…` (XApp) | `91f1de68` → `aba356eb` W (token), `85b9163e` W (имя); `4c0020fe` → `a68e3f66` I, `bd17ba04` I, `f9150137` N, `ad06c7b7` N, `049ec406` I; `6514eb81` → `7fcf49c6` W | **SMP нет** (unsecured; старые прошивки) | `01 00` + `02 00` (press); release `01 00` + `00 00` (в movie-режиме = запись) | то же; focus `01 00` + `03 00` | нет | `01 00`+`03 00` | 2×2 Б; WRITE with rsp; notify/indicate | средняя (нужен токен → hook) | **P2 (v7)** |
| 6 | **Fujifilm Secure** `fuji_s` | mfr `0x04d8` type + 5Б serial + adv service `a9d2b304-e8d6-4902-8336-352b772d7597` | `123d8f06` → `f557d96b` R (status), `85b9163e` W (имя); `4c0020fe` (ind1/ind2/not1/geotag/not6); `4e941240` (not4/5/7/8/9/10/interval); `6514eb81` → `7fcf49c6` W | **LE SC** + bonding (furble: DisplayYesNo) | то же | то же | нет | `01 00`+`03 00` | status 4Б → ack `[0..2]+0x20`; 12 подписок; 15 UUID | высокая (SM, лимит 16) | P2 (v7, риск) |
| 7 | **GoPro HERO5..12/MAX** `gopro` | local name `GoPro XXXX` (prefix!) или mfr — снять сканом; service `0xfea6` | `fea6` → `b5f90072` W (Command), `b5f90073` N (Response), `b5f90074/75` settings, `b5f90076/77` query | BLE pairing: «Connections → Connect New → Remote» (в gopro-ble-py — «GoPro App»), подтверждение на камере, bond | `03 01 01 01` start, `03 01 01 00` stop (раздельно!) | mode video `03 02 01 00`, photo `..01`, multishot `..02`; status в `b5f90073` | нет | нет | TLV `[len, cmd, params…]`; WRITE (rsp), notify | средняя (фильтр/pairing) | P2 |
| 8 | **Insta360 X3/X4** `insta_x3` | adv service `0xbe80`; имя снять сканом | `be80` → `be81` W (W/WNR), `be82` N/I | [?] в открытых кодах — без pairing (connect+app mode) | `04` start video / `05` stop video (16-байтный пакет) | `03` photo; `01` enter app mode / `02` close | нет | нет | 16 Б: `10 00 00 00 04 00 00 cmd 00 seq_hi seq_lo 00 00 80 00 00` | средняя | P2 |
| 9 | **BMPCC** `bmpcc` | штатный фильтр (имя) | `291d567a-…` → `6d8f2110…` N, `b864e140…` I, `5dd3465f…` W (+ 180a read) | штатный (bond) | штатный `tt_bmpcc` (`[0xFF, len+4, …]`) | штатный | нет | — | passthrough | сделано (stock) | P0 (passthrough) |
| 10 | **Canon EOS Smart** `canon_s` | adv service `00010000-…`; имя снять | `00010000` → `0001000a` W (f104), `00010006` I/W (f108); `00030000` → `00030010` W (f307), `00030030` W (f311) | Just Works + bond + app-confirm (indication `02` accept) | f311 `{00,01}` press / `{00,02}` release (в movie-режиме) | то же | нет | нет | app-handshake: `01`+имя → `03`+UUID128 → `04`+имя → `05 02` → ждать `02` → `01` → f307 `02` | высокая | P3 |
| 11 | **Panasonic Lumix** | mfr `0x003a` state + 5Б addr; adv service `054ac620-3214-11e6-ac0d-0002a5d5c51b` | `054ac620` (MEI0, name, purpose), `1d74afe0` (GPS), `34738720` (clock), `5ae57260`, `7be5faae` → `7be5fd56` W (`01/02/03`), `7be5fe6e` N | app-layer MEI0, SMP нет (S5: LE legacy) | **BLE REC нет** (Wi-Fi `camcmd` / DMW-BR1 BLE-пульт — протокол не опубликован) | — | — | — | — | — | не в эту ветку |
| 12 | **Leica** | — | публичных RE BLE-управления нет (FOTOS: BLE wake + Wi-Fi) | — | — | — | — | — | — | — | не в эту ветку |
| 13 | **Ricoh GR III/IV** (бонус) | name `RICOH`/`GR…`/adv services | `…` (furble Ricoh) | **LE SC MITM numeric comparison** | одиночный `OperationRequest` `{01,01}` | — | — | — | — | высокая (SM) | P3 |

---

## 3. Протоколы по брендам (детально)

### 3.1. Sony ZV-E1 (наш профиль, [LIVE]/[RE])

- Фильтр: `BY_NAME` exact `"ZV-E1"` (len 5, bonding=1, security_en=1). Mfr: company `0x012d` (LE `2D 01`), payload начинается с `03 00`, байт 6 (mode22) меняется `ff`↔`bf` — поэтому не по mfr.
- GATT: `8000ff00-ff00-ffff-ffff-ffffffffffff` → `ff01` (Write only, с ответом; value handle 45), `ff02` (Notify; value handle 42, CCCD 43). UUID-таблица v2: 4 записи (ff01 chr16 + chr128, ff02 chr16 + chr128).
- Команды в `ff01` (LE-байты): REC toggle `01 0f` (RECORD_DOWN) + `01 0e` (RECORD_UP); `01 09` тоже toggle, `01 08` запись не останавливает; фото/затвор `01 09`+`01 08`; half `01 07`/`01 06`; зум-джоги `02 6d 20` / `02 6c 00` (tele), `02 6b 20` / `02 6a 00` (wide); альтернативные `02 45/44` и `02 47/46` [LIVE-запись ok, визуально зум не подтверждён].
- Уведомления `ff02`: `[0x02, id, flags]`; `id=0xd5` запись (`flags&0x20` = recording), `0xa0` затвор, `0x3f` фокус.
- Поток: scan → connect (public addr) → LE SC Just Works (ConfirmOnly) → bond в VM (id 82) → discover → event 5 ready → пишем.
- Обобщение: для других Sony с «Bluetooth Rmt Ctrl» — тот же сервис; фильтр по mfr-префиксу `2D 01 03 00` (нужен hook, см. §4.5), опкоды кнопок общие, джоги/зум проверить.

### 3.2. Canon EOS Remote (BR-E1) [OPEN: ids1024, BR-M5, canoremote, furble]

**Реклама/поиск.** Камера в режиме `Wireless communication settings → Bluetooth function → Remote` рекламирует **service UUID `00050000-0000-1000-0000-d8492fffa821`** и (по BR-M5/furble/canoremote) матчится по нему. Точное local name и mfr data в открытых источниках не зафиксированы [?] — снять `scan_fingerprint.py --scan` (ожидается `EOS …`). Штатный `check_device_is_match` service UUID не проверяет → v6: override `cam name <точное имя>` или `cam addr <MAC>`; v7: hook (prefix имени / таблица сервисов).

**GATT remote-интерфейса (T7i, handles условны — привязка по UUID):**

| Сервис | Хар-ка | Props | Назначение |
|---|---|---|---|
| `00050000-0000-1000-0000-d8492fffa821` | `00050001-…` | 0x02 R | инфо |
| | **`00050002-…`** (h=0xf504) | 0x0c W/WNR | **pair/name**: запись `0x03` + ASCII имя (напр. `"TiltaN2"`) в режиме Pairing → камера показывает «Paired with: …» |
| | **`00050003-…`** (h=0xf506) | 0x0c W/WNR | **control/event**: 1 байт `mode|button` |
| | `00050004/06/07/0b-…` | 0x22 indicate+read | статусы (эмуляторами не используются) |
| | `00050005/0a/0c-…` | 0x0c W/WNR | прочее (не используется) |

**Команда (1 байт в `00050003`):**

| Биты | Значение |
|---|---|
| 7 | `0x80` — shutter release (полное нажатие) |
| 6 | `0x40` — focus/AF (полунажатие) |
| 5 | `0x20` — **tele** (зум «+»; по дизасму, требует Power Zoom Adapter / моторного зума — на объективах без него не действует [?]) |
| 4 | `0x10` — **wide** (зум «−») |
| 3:2 | режим: `11`=`0x0C` immediate; `01`=`0x04` таймер 2 с; `10`=`0x08` movie mode; `00` невалиден |
| 1:0 | игнорируются |

Рабочие последовательности (BR-M5/furble):
- **Фото**: `0x8C` (press) → пауза 100–200 мс → `0x0C` (release). Камера должна быть в режиме съёмки с `Drive mode = Remote` (или Self-timer/Remote); иначе затвор не сработает.
- **Видео (REC)**: в movie-режиме камеры та же пара `0x8C` → `0x0C` стартует/останавливает запись (BR-M5 README: «If the camera is in movie mode, it will start/stop movie recording»). Для movie-режима есть также бит mode `0x08` (`0x88` press → `0x0C` release) — кандидат, проверить [?].
- **Фокус**: `0x4C` → `0x0C`.
- **Зум**: `0x2C` (tele hold) → `0x0C` (release); `0x1C` (wide hold) → `0x0C`. BR-M5 в to-do, не тестировано [?].

**Pairing/подключение** (BR-M5/ids1024/canoremote):
1. Камера: Bluetooth function = Remote → Pairing (если серо — Clear connection info).
2. Централ: connect → (в BR-M5: шифрованный линк/MITM, у ids1024/canoremote pairing делает ОС/btgatt-client) → запись `0x03 + имя` в `00050002`.
3. На экране камеры подтвердить «Paired with: <имя>», OK.
4. Далее connect (bond) → запись `0x03 + имя` в `00050002` (furble делает это при каждом коннекте как «Identifying»; можно и без) → команды в `00050003`.
- Тип записи: `0x0c` = Write + Write Without Response; BR-M5/canoremote пишут **без ответа**, furble — через `setValue` (NimBLE: с ответом/без — уточнить на месте); поддерживаем оба (`att_op=5`, при ошибке `6`).
- Статуса записи (REC/photo) камера в remote-интерфейсе не отдаёт (indicate-характеристики эмуляторы не читают) → профиль «toggle-only»: каждый клик REC = импульс `0x8C/0x0C`.

**Canon EOS Smart (phone/Camera Connect интерфейс)** [OPEN: furble, блог 2017]:
- Реклама: service `00010000-0000-1000-0000-d8492fffa821`. GATT (T7i): `00010000` → `00010005` R, `0001000a` W/WNR (h=0xf104), `0001000b` R, `00010006` notify+write (h=0xf108, CCCD `00002902`); `00020000` → `00020001…06`; `00030000` → `00030010` W (f307), `00030030` W (f311); `00040000` → `00040002` W / `00040003` I (геотеги).
- Pairing как «телефон» (блог): в `f108` (`00010006`) `01 + имя`; в `f104` (`0001000a`): `03 + 16Б UUID`, `04 + имя`, `05 02`; в `f204` (`00020002`) `0a`; в `f104` `01`. Furble: подписка на indication `00010006` → `01`+имя в CHR_NAME, `03`+UUID128 в IDEN, `04`+имя, `05 02`, ждать `02` (accept) до 60 с, затем `01` в IDEN, затем `02` в `00030010` (MODE_SHOOT), шуттер `00030030`: `{00,01}` press / `{00,02}` release.
- Сложнее, но это путь для камер без Remote-режима BR-E1 (M6 и т.п.).

### 3.3. Nikon Remote (ML-L7-семейство) [OPEN: furble]

- Реклама: **service UUID `0000de00-3dd4-4255-8d62-6dc7b9bd5561`**, manufacturer data отсутствует; furble: `!haveManufacturerData() && service==de00`; для повторного подключения ищет mfr `companyID 0x0399 + device id (4Б)`. Local name в источниках не зафиксирован [?].
- GATT: `0000de00-…` → `00002087-…` (I, pair/control: 4-stage handshake, indications), `00002084-…` (I, ind1 — подписка), `00002083-…` (W, shutter), `00002080/2082/2086-…` (R1/W1/R2, не используются; кандидаты на зум [?]).
- **SMP нет**: connect → подписка на indications `00002087` и `00002084` → handshake (кадры `msg_t`, packed 17 Б: `u8 stage; u64 timestamp; u32 device; u32 nonce` / `char serial[8]`):
  1. write stage=1: timestamp = `00 00 00 00 00 00 00 01` (bswap64(1) в памяти), `device` = случайный с первым байтом `0x01` (`0x01xxxxxx`), `nonce` = случайный;
  2. indication stage=2 (timestamp/id = 0) → write stage=3 (нули);
  3. indication stage=4 (timestamp + 8-байтный serial) → (в furble на этом handshake завершён; stage=5 из `m_Stage[4]` не отправляется — проверить, не нужен ли он камере);
  4. после handshake remote готов.
- Команды (write 2 Б в `00002083`): `{mode, cmd}`: cmd `0x02` = press, `0x00` = release; mode `0x02` shutter, `0x03` video, `0x04` menu, `0x05` playback. REC/фото: `{02,02}` → `{02,00}` (furble жмёт MODE_SHUTTER для обеих камер; фактически это «кнопка спуска», в movie-режиме камеры = старт/стоп).
- Furble: протестировано на COOLPIX B600 и **Nikon Z6 III** (remote-путь). Nikon Smart (SnapBridge; pair chr `00002000`, Blowfish-шифрование) **не работает**: после handshake камера уходит в Bluetooth Classic для bonding — LE-only стек не может → не тратить время.

### 3.4. Fujifilm Basic (старые прошивки, без SMP) [OPEN: furble, libfuji, fujikit]

- Реклама: mfr company `0x04d8` (LE `D8 04`), payload: `[0x02][token 4Б]` (итого 5 Б payload, 7 Б с company id); advertised service `af854c2e-b214-458e-97e2-912c4ecf2cb8` (CR) или `117c4142-edd4-4c77-8696-dd18eebb770a` (XApp). Токен меняется при перепаривании и приходит **только в рекламе** → без hook недоступен (v7).
- GATT/порядок подключения:
  1. `91f1de68-dff6-466e-8b65-ff13b0f16fb8` / **`aba356eb-9633-4e60-b73f-f52516dbd671`** (W) — запись 4-байтного токена (pairing);
  2. `91f1de68…` / **`85b9163e-62d1-49ff-a6f5-054b4630d4a1`** (W) — запись имени (строка, напр. `tilta-xxxx`);
  3. подписки: `4c0020fe-f3b6-40de-acc9-77d129067b14` → `a68e3f66-0fcc-4395-8d4c-aa980b5877fa` (ind1, 0x5013, indicate), `bd17ba04-b76b-4892-a545-b73ba1f74dae` (ind2, 0x5023, indicate), `f9150137-5d40-4801-a8dc-f7fc5b01da50` (not1, 0x5033, notify; `02 00` = configured), `ad06c7b7-f41a-46f4-a29a-712055319122` (geotag update, notify — можно не включать), `049ec406-ef75-4205-a390-08fe209c51f0` (ind3, indicate);
  4. shutter: `6514eb81-4e8f-458d-aa2a-e691336cdfac` / **`7fcf49c6-4ff0-4777-a03d-1a79166af7a8`** (W).
- Команды шуттера: всегда две записи подряд: `01 00`, затем параметр: `02 00` = press (фото/в movie-режиме — старт/стоп записи), `00 00` = release, `03 00` = focus.
- SMP нет (unsecured). На прошивках камер примерно с июля 2025 furble переключается на Fujifilm Secure (Basic перестал работать на новых).

### 3.5. Fujifilm Secure (прошивки ~07.2025+) [OPEN: furble `FujifilmSecure`]

- Реклама: mfr `0x04d8` payload `[type][serial 5Б]` (8 Б с company id) + advertised service `a9d2b304-e8d6-4902-8336-352b772d7597` (при повторном подключении — `123d8f06-…`). Type-байт и serial снять сканом [?].
- GATT: `123d8f06-62a1-4935-9322-833c531ee225` → `f557d96b-8284-4667-8793-b971c1deca2a` (R, статус 4 Б), `85b9163e-62d1-49ff-a6f5-054b4630d4a1` (W, имя); подписки: `4c0020fe…` → `a68e3f66` I, `bd17ba04` I, `f9150137` N, `ad06c7b7` N, `e6692c5c-b7cd-44f4-95fc-eda07ce32560` N; `4e941240-d01d-46b9-a5ea-67636806830b` → `bf6dc9cf-3606-4ec9-a4c8-d77576e93ea4` N, `75823784-fbb7-4b71-abae-cd9a34072e3c` N, `aab609c4-94dd-4d89-bc60-665d5090b828` N, `2a125640-706d-4dd1-b420-c0f4ab93c361` N, `82a9f452-c5ce-4ef5-8203-3fc9a47f8171` N, `deef7187-3f43-4364-9e22-11a8c8a15951` N, `c95d91ae-b247-4d6d-8661-7dd5d6a0f85b` N (geotag sync interval — обязательна в furble); shutter `6514eb81…` / `7fcf49c6…` W.
- Поток: connect → **secureConnection (LE SC)** → read `f557d96b` (4 Б) → write ack `[status[0], status[1], status[2], 0x20]` → write имя в `85b9163e` → 12 подписок → (write 2Б интервала геотега 10 с) → шуттер.
- Итого 15 записей UUID (2 + 5 + 7 + 1) при лимите `opt_handle_table` = 16 — впритык; часть подписок для REC не нужна (сократить после живой проверки). Наш SM (IO cap NoInputNoOutput, MITM|BONDING, passkey 123456) может не пройти, если камера требует numeric comparison/authenticated → высокий риск [?].

### 3.6. GoPro (HERO5..12, MAX) [OPEN: gopro-ble-py, GoPro_Web_RC, Open GoPro]

- Реклама: local name `GoPro XXXX` (последние 4 цифры серийника); pairing в камере: `Connections → Connect New → Remote` (либо «GoPro App» — так в gopro-ble-py; камера показывает подтверждение). В открытых кодах — connect по имени/адресу; точный фильтр (имя prefix / mfr payload) снять сканом [?].
- GATT: service **`0000fea6-0000-1000-8000-00805f9b34fb`** (16-бит `0xFEA6`) → **`b5f90072-aa8d-11e3-9046-0002a5d5c51b`** W (Command), **`b5f90073-aa8d-11e3-9046-0002a5d5c51b`** N (Command Response); `b5f90074/75` settings, `b5f90076/77` query, `b5f90001/90/91/92` (Wi-Fi/BLE-инфо). Стандартные `180a`/`180f` (инфо/батарея).
- Команды (TLV `[len, cmd_id, params…]`) в `b5f90072`:
  - Shutter start: `03 01 01 01`; stop: `03 01 01 00`;
  - Mode: video `03 02 01 00`, photo `03 02 01 01`, multishot `03 02 01 02`;
  - Power off `01 05`, force `01 04`; HiLight tag `01 18`; Locate `03 16 01 01/00`; Wi-Fi `03 17 01 01/00`.
- Ответы/статус — notify `b5f90073` (TLV-ответы; поле статуса кодирования — распарсить по живым дампам [?]). Запись — с ответом (gopro-ble-py/NimBLE setValue; WNR попробовать `att_op=6`). Зума/фокуса нет. Часть настроек требует Wi-Fi AP камеры.

### 3.7. Insta360 X3/X4 (прямое управление) [OPEN: 20Godwin/insta360-x3-custom-clicker, TheAngryRaven, insta360ctl]

- Реклама: service **`0000be80-0000-1000-8000-00805f9b34fb`** (`0xBE80`); local name снять сканом [?].
- GATT: `be80` → **`be81`** W (WRITE и/или WRITE_NO_RESPONSE), **`be82`** N/I (ответы).
- Пакет (16 Б) в `be81`: `10 00 00 00 04 00 00 <cmd> 00 <seq_hi> <seq_lo> 00 00 80 00 00`, `seq` стартует с `0x0200` и увеличивается; `cmd`: `0x01` enter app mode, `0x02` close app mode, `0x03` take photo, `0x04` start video, `0x05` stop video.
- Поток: connect → (камера может сама войти в App Mode; в примере шлют `01` явно) → команды. Запись — отдельные start/stop (не toggle), состояние — по уведомлениям `be82` [?]. Без pairing (в открытом коде — plain connect).
- **X5** — принципиально другой протокол: «сетевые» фреймы (4Б длина + тип + 12Б заголовок + protobuf), handshake `syNceNdinS`, heartbeat 1 Гц, ответы; см. `soul667/insta360-x5-toolkit` (докс `docs/x5-ble-protocol.md`) — отдельный профиль, не в v6/v7.
- Альтернативная архитектура (GPS-remote): камера — central, пульт — peripheral с сервисом `ce80`/`ce82`, реклама-«iBeacon» `4C 00 02 15 … ORBIT … serial` для wake; магics `FC EF FE` (remote→camera) / `FE EF FE` (camera→remote). Для нашего пульта (он central) не подходит без смены роли.

### 3.8. BMPCC (штатный транспорт образа) [RE]

- `client_conn_config` в образе: `match=BY_NAME "Pocket Cinema Camera 4K A:F51"` (len 0x3f), `security_en=1`, UUID-таблица: `180a/2a29` R, `180a/2a24` R, `291d567a-6d75-11e6-8b77-86f30ca893d3` → `6d8f2110-86f1-41bf-9afb-451d87e976c8` N, `b864e140-76a0-416a-bf30-5876504537d9` I, `5dd3465f-1aee-4299-8493-d2eca2f8e1bb` W.
- Пакеты `tt_bmpcc.c`: `[0xFF, len+4, 0, …]` (helper `0x404b09a`), запись в `5dd3465f` (`ATT_OP_WRITE=5`), приём `0x407485a` → `0x4074452` (параметры объектива: aperture/iris/shutter_decimal/ISO/цв.темп; REC-цепочка `ctx[2183]` в `tt_bmpcc` не заходит — [RE] `app_rec_chain.md`).
- В мультибренд-архитектуре: профиль `bmpcc` = passthrough (вернуть `G_CLIENT_CONFIG = 0x0252BA7C`, штатные колбэки), наш драйвер его не дублирует.

### 3.9. Panasonic Lumix, Leica, Ricoh — почему не в первую очередь

- **Lumix (S5/G9II/…)** [OPEN: lumix-remote, lux-lat-long-log]: камера рекламирует mfr `0x003a` (`state` + 5Б addr, RPA-адрес!) и service `054ac620-3214-11e6-ac0d-0002a5d5c51b`; SMP нет (S5 — LE legacy, «pairing» = app-level MEI0 `4D454930 0100 1000 8001 xxxx`); BLE используется для геотегов (`daff1bc0`, 16Б), часов (`ead55e60`), wake/Wi-Fi purpose (`e182ec40`) и регистрации BT-пульта LUMIX Sync (`7be5faae` → `7be5fd56` 1=confirm/2=start/3=finish; `7be5fe6e` notify). **REC по BLE** в открытых данных нет: запись/управление — Wi-Fi (`camcmd`) или фирменный DMW-BR1 (BLE, протокол не опубликован). Вывод: не BLE-профиль; возможная отдельная ветка «Lumix wake + Wi-Fi remote» — большой объём, вне v6/v7.
- **Leica**: публичного RE BLE-управления камерой нет (FOTOS — BLE pairing/wake + Wi-Fi). Не планировать.
- **Ricoh GR III/IV** [OPEN: furble `Ricoh`]: сервисы `INFO/CAMERA/SHOOTING/BT_CONTROL/GPS`, шуттер = `ShootingFlavor` (`0x00` immediate) + `OperationRequest` `{0x01, 0x01}` (AF), но pairing — **LE SC MITM numeric comparison** (DisplayYesNo/KeyboardDisplay, passkey confirm) → наш SM (Just Works / фиксированный 123456) скорее всего не спарится [?]; низкий приоритет.

---

## 4. Ограничения прошивки (что можно и чего нельзя)

### 4.1. ABI LE multi-client [RE, `le_client_map.md` + дизасм]

| Что | Значение | Следствие для мультибренда |
|---|---|---|
| `SUPPORT_MAX_CLIENT` | 1 | одно соединение; `client_con_handle[0]` (0x042e98f4), `ble_work_state[0]` (0x042e9894) |
| `CLIENT_MATCH_CONN_MAX` | 1 | один `match_dev_cfg_t` (8 Б) на : `check_device_is_match` (0x4003870) цикл по 1 элементу |
| `client_conn_cfg_t` | 20 Б: `+0` match*, `+4` security_en, `+5` search_uuid_cnt, `+8` uuid_table*, `+12` report_cb, `+16` event_cb | собираем в RAM; указатель в `G_CLIENT_CONFIG` = `*(u32*)0x042e992c` |
| `target_uuid_t` | 40 Б: `u16 svc16, u16 chr16, u8 svc128[16], u8 chr128[16], u16 opt_type, u8 bits, u8 pad` | UUID128 — канонический порядок; сгенерировано и сверено с образом (§5.9) |
| `check_device_is_match(info_type,data,size)` | `info_type`: 0=ADDRESS, 1=NAME, 2=TAG; проверка `mode & (1<<info_type)`, **`len == size`**, `memcmp`; при совпадении: `pair_bond_enable=bonding_flag`, `match_dev_id=0`, `event_cb(1,cfg,20)`; возврат r0=1 | **префиксы невозможны**: только точное имя, точный mfr payload (включая company id LE) или 6Б адрес. Поэтому «sony_tag»/«fuji prefix» требуют hook |
| `check_target_uuid_match` (0x4003128) | цикл по `search_uuid_cnt` записей; сервис: `svc16` (если !=0) иначе `memcmp(svc128,16)`; хар-ка: `chr16` иначе `memcmp(chr128,16)`; затем `(props & opt_type) == opt_type`; `opt_handle_used_cnt < 16` (иначе запись пропускается); раскладка handle по opt_type: `0x20`→indicate(+10), `0x04`→write_no_respond(+6), `0x08`→write(+4), `0x10`→notify(+8), `0x02`→read(+0) | до 16 записей UUID на профиль; `opt_type` — ровно один бит; `opt_handle_table` 16×8 Б |
| `do_operate_search_handle` | сам шлёт READ для `0x02`, CCC=1/2 для `0x10`/`0x20`; для WRITE/WNR — только запоминает handle | подписки и чтения — «бесплатно» из таблицы; порядок CCC-записей — порядок таблицы |
| `client_operation_send(handle,data,len,att_op)` (0x02002db2) | `att_op=5` WRITE with rsp; `6` WNR (в штатном коде не используется) | для Canon/GoPro/Insta при необходимости WNR (`6`) — проверить; fallback `5` |
| `security_en` | `!=0`: поиск профиля только после `ENCRYPTION_CHANGE`; `0`: сразу после connect | Canon/Sony/FujiS/GoPro — 1; NikonR/FujiB/Insta — 0 |
| SM | IO cap `NoInputNoOutput`, authreq MITM\|BONDING, Just Works (`0xD0`) и Passkey Input с фикс. `123456` (`ble_cbk_passkey_input`) | нет numeric comparison; камеры с обязательным authenticated pairing могут не подойти |
| `bt_multi_client_init` (0x40825dc) | при `BT_STATUS_INIT_OK`: `conn_pair_vm_do(NULL,0)` (bond из VM id 82) → `device_bonding_init` → `ble_client_module_enable(1)` | если в VM лежит bond от другого профиля — fast path переподключит старую камеру (§4.3) |
| Wi-Fi таск (0x4070a60) | при успехе Wi-Fi зовёт `client_disconnect(0)` + `ble_client_module_enable(0)` | ~~v5 уже нейтрализовал в OTA-таске~~ (проектное допущение; в v8/v9 Wi-Fi-вызовы не NOP'ились, в v7 NOP только `0x3fbb6`); `cam_auto_tick` (30 мс) — план, не реализован |

### 4.2. Можно ли матчить несколько камер одновременно?

- **Штатно — нет.** Один `match_dev_cfg[0]`, один клиент, один `conn_pair_info_table[0]`. Даже если бы фильтров было несколько, соединение только одно (`client_con_handle[0]`, `target_handle[0]`, `cur_dev_cid=0`), а `ble_enable_new_dev_scan` при state=67 занятый cid не трогает.
- **v7-hook даёт «мульти-детект»**: `cam_match_hook` (замена `check_device_is_match`) перебирает фильтры всех включённых профилей → выбирает профиль по факту рекламы («auto»). Но это по-прежнему **одно соединение**: кто первый появился/совпал, к тому и подключаемся; для смены камеры — `cam select` (disconnect → смена профиля → bond).
- **Несколько одновременно** (например, Sony + Canon) потребовало бы `SUPPORT_MAX_CLIENT=2` — это правка циклов/констант по всему btstack (`client_con_handle[2]`, `ble_work_state[2]`, `target_handle[2]`, `ble_op_multi_att_send_init`, `cur_dev_cid` и т.д.), в бинарном виде нереалистично; плюс один bond-слот и один `opt_handle_table`. Не планируем.

### 4.3. Bond / переподключение (важная ловушка)

- В образе один слот: `conn_pair_info` (20 Б @0x042eb9d0) + `conn_pair_info_table[1]` (20 Б @0x042eb9e4); VM id **82** (`CFG_BLE_MODE_INFO`), читается `conn_pair_vm_do(NULL,0)` при BT init, пишется при pairing/connect update.
- В `resolve_adv_report` (inline в 0x4003954) **сначала** ищется пара в `conn_pair_info_table[0]` (`pair_flag` + адрес → `pair_bond_enable=0x55`, `reconnect_info`, `match_dev_id=...`) и только потом `check_device_is_match` по рекламе. Т.е. если в VM остался bond Sony, а активен профиль Canon — пульт «увидит» Sony и попробует переподключиться к нему, проигнорировав фильтр Canon.
- **Правило v6**: при смене профиля на другой (или `cam reset`) вызывать `client_clear_bonding_info()` (`0x0203d7a0`: обнуляет 16 Б, ставит теги `0xB95C`/`0x5CB9`, пишет в VM id 82). Камера со своей стороны bond не теряет (кроме Sony — для нового центрального может понадобиться снова включить Pairing).
- **Мульти-bond (v7/v8, исследование)**: хранить 20-байтные записи `conn_pair_info` по профилям в VM/SD; при переключении: сохранить текущую → `client_clear_bonding_info()` → записать нужную в `conn_pair_info` и `conn_pair_info_table[0]` → `ble_client_module_enable(1)`. Риск: SM-ключи (LTK/IRK) стек хранит в своём VM по адресу пира — `client_clear_bonding_info` их, вероятно, не стирает (проверить), тогда reconnect по сохранённому адресу сработает; если стирает — останется только имя/адрес и повторный pairing.

### 4.4. Pairing-профили по брендам (сводно)

| Профиль | SMP | App-handshake | Что нужно от нашей стороны | Риск |
|---|---|---|---|---|
| Sony | LE SC Just Works + bond | нет | `security_en=1`, `bond=1` | работает [LIVE] |
| Canon Remote | pairing (Confirm на камере), bond | `03`+имя в `00050002` (при pairing и/или коннекте) | `security_en=1`, `bond=1`, запись имени | средний (тип pairing, WNR) |
| Nikon Remote | нет | 4-stage через `00002087` (indications) | `security_en=0`, `bond=0` (или 1 для адреса), FSM | средний (тайминги/indications) |
| Fuji Basic | нет | токен (4Б) в `aba356eb`, имя в `85b9163e`, подписки | `security_en=0`, hook для токена | средний |
| Fuji Secure | LE SC (+возможно MITM) | status read → ack, имя, 12 подписок | `security_en=1`, `bond=1`, FSM; 15 UUID | высокий |
| GoPro | pairing (Confirm на камере) + bond | нет | `security_en=1`, `bond=1` | средний (фильтр, confirm) |
| Insta360 X3/X4 | нет (по открытым кодам) | EnterAppMode | `security_en=0`, `bond=0` | средний |
| Canon Smart | Just Works + bond | длинный (uuid/name/pair-confirm/01/режим) | FSM + ожидание indication `02` | высокий |
| BMPCC | штатный | штатный | passthrough | — |

---

## 5. Архитектура `cam_profile` (v6/v7)

### 5.1. Профиль (const, XIP-хвост)

Черновик ABI — `work\cam_brands\cam_profile_draft.h`; сгенерированные таблицы — `work\cam_brands\generated\cam_profiles_gen.{h,c}` (+ `cam_profiles.json`).

```c
#define CAM_F_STOCK        0x01  /* passthrough в штатный BMPCC-конфиг (0x0252BA7C) */
#define CAM_F_TOGGLE_ONLY  0x02  /* нет notify о записи: каждый клик REC = импульс-триггер */
#define CAM_F_NEEDS_HOOK   0x04  /* фильтр требует cam_match_hook (prefix/UUID/токен) */
#define CAM_F_ZOOM         0x08  /* умеет зум (рычаг/команды) */
#define CAM_F_BOND         0x10  /* bonding_flag = 1 */
#define CAM_F_SECURE       0x20  /* требует LE SC/MITM (риск для SM стека) */
#define CAM_F_RESEARCH     0x40  /* только исследование */

typedef struct {
    u8  id; u8 flags; u8 security_en; u8 uuid_cnt;
    const u8 *match_data;     /* XIP const: имя / mfr payload; NULL = нет stock-фильтра */
    u8  match_len; u8 match_mode; /* 0x01 ADDR / 0x02 NAME / 0x04 TAG */
    u8  bond;                 /* -> bonding_flag */
    const target_uuid_t *uuid_tab;
    const char *key;          /* "sony" — pc_link/логи */
    const char *title;
} cam_profile_t;              /* 24 Б */
```

Сгенерированная таблица (фрагмент `generated/cam_profiles_gen.c`):

| id | key | flags | security | uuid_cnt | stock-фильтр | примечание |
|---:|---|---|---:|---:|---|---|
| 0 | `bmpcc` | STOCK\|TOGGLE_ONLY | 1 | 5 | BY_NAME `"Pocket Cinema Camera 4K A:F51"` len 63 | passthrough |
| 1 | `sony` | ZOOM\|BOND (0x18) | 1 | 4 | BY_NAME `"ZV-E1"` len 5 | дефолт, [LIVE] |
| 2 | `sony_tag` | ZOOM\|BOND\|RESEARCH\|NEEDS_HOOK | 1 | 4 | — (hook prefix `2D 01 03 00`) | др. Sony |
| 3 | `canon_r` | TOGGLE_ONLY\|BOND\|RESEARCH\|NEEDS_HOOK | 1 | 3 | — (нужен override/hook) | BR-E1 |
| 4 | `nikon_r` | TOGGLE_ONLY\|RESEARCH\|NEEDS_HOOK | 0 | 3 | — | ML-L7-семейство |
| 5 | `fuji_b` | TOGGLE_ONLY\|RESEARCH\|NEEDS_HOOK | 0 | 8 | — (hook prefix `D8 04 02` + token) | Basic |
| 6 | `fuji_s` | TOGGLE_ONLY\|BOND\|SECURE\|RESEARCH\|NEEDS_HOOK | 1 | 15 | — | Secure |
| 7 | `gopro` | BOND\|RESEARCH\|NEEDS_HOOK | 1 | 2 | — | 0xfea6 |
| 8 | `insta_x3` | TOGGLE_ONLY\|RESEARCH\|NEEDS_HOOK | 0 | 2 | — | X3/X4 |
| 9 | `canon_s` | TOGGLE_ONLY\|BOND\|RESEARCH\|NEEDS_HOOK | 1 | 4 | — | EOS Smart |

(Флаг `RESEARCH` — «не включать в сборку по умолчанию до живого теста»; в v6 таблица сборки = BMPCC, SONY + CANON_R/NIKON_R/GOPRO/INSTA_X3 по мере готовности кода.)

### 5.2. Рантайм и память

- **28-байтная щель `0x042fab24..0x042fab40`** — `cam_state_t` (см. `cam_profile_draft.h`), полностью совместима с `struct sony_state` по первым 18 байтам:
  - `+0..17` — как раньше (`magic, conn_handle, write_handle, notify_handle, connected, ready, pending, inited, cam_rec, zoom_dir, zoom_hold`);
  - `+18` (0x042fab36) — **`flags`**: bit0 = `pc_link started` (бывший `pad[0]`, pc_link v5 читает `S->pad[0]` — продолжает работать!), bit1 = handshake done, bit2 = bond dirty;
  - `+19` (0x042fab37) — **`profile_id`** (бывший `pad[1]`);
  - `+20..23` — `rsv[4]`;
  - `+24` (0x042fab3c) — **`ext`** (u32, 4-выровнен): указатель на `cam_ext_t` в heap.
- **`cam_ext_t` (~104 Б) в heap** (`malloc` один раз в `cam_init()`, указатель в `S->ext`): рабочие копии `client_conn_cfg_t cfg` (20 Б) + `client_match_cfg_t match` (8 Б), `name_buf[24]`, `addr_buf[6]`, `ovr_mode/ovr_len/ovr_data` (override фильтра), `h_extra[5]`, `seq`, `hs_stage/hs_tries/ts`, `want_profile`, `adv_tail[8]` (Fuji token/serial), `bonded_profile`, `dev_id/nonce` (Nikon). Нового `.bss`/`.data` у блоба нет (загрузчик образ не копирует) — только щель + heap.
- **XIP-хвост** (decoded ≥ 0x69229c): код + const-таблицы профилей/UUID/match-строк; указатели в `cfg`/таблицах — XIP-адреса (`0x02000000 + off`), как у `sony_*`.

### 5.3. Подмена конфигов в RAM (как работает `cam_select` / `cam_apply_cfg`)

```c
static void cam_apply_cfg(void) {
    cam_ext_t *e = (cam_ext_t *)S->ext;
    const cam_profile_t *p = &cam_profiles[S->profile_id];
    e->cfg.match_dev_cfg  = &e->match;          /* указатель на 8-байтный match в heap */
    e->cfg.security_en    = p->security_en;
    e->cfg.search_uuid_cnt= p->uuid_cnt;
    e->cfg.search_uuid_table = p->uuid_tab;     /* const в XIP */
    e->cfg.report_data_callback = cam_report_cb;
    e->cfg.event_callback       = cam_event_cb;
    if (e->ovr_len) {                           /* override из cam name/addr (RAM) */
        e->match.create_conn_mode = e->ovr_mode;
        e->match.compare_data_len = e->ovr_len;
        e->match.compare_data     = e->ovr_data; /* name_buf / addr_buf */
    } else {
        e->match.create_conn_mode = p->match_mode;   /* 0 если фильтра нет */
        e->match.compare_data_len = p->match_len;
        e->match.compare_data     = p->match_data;   /* XIP const или NULL */
    }
    e->match.bonding_flag = p->bond;
    e->match.pad = 0;
    G_CLIENT_CONFIG = (u32)&e->cfg;             /* *(u32*)0x042e992c */
}
```

`cam_select(id)` (неблокирующий, безопасен из задачи pc_link и из таймера):
1. Проверить id; если `id == S->profile_id` и (connected или уже сканируем) — no-op.
2. Если `S->connected || S->ready || G_CONN_HANDLE`: `client_disconnect(0)` (`0x0203d6f0`), `e->want_profile = id`, выход; `cam_tick` применит переключение, когда `G_CONN_HANDLE == 0` (и state не 3/4/65), т.е. через ~100–500 мс.
3. Применить: `bt_ble_scan_enable(0)`; если `id != S->profile_id` (или `bonded_profile != id`): `client_clear_bonding_info()` (`0x0203d7a0`), `bonded_profile = 0xFF`; обнулить `target_handle[0]` (12 Б @0x042eb854), `opt_handle_used_cnt`/`opt_used` (anchor+2), сбросить `connected/ready/pending/write/notify/conn_handle`, `cam_rec=2`, `hs_stage=0`, `zoom_dir=0`; `S->profile_id = id`; `cam_apply_cfg()`; лог `[CAM] select %s`; `cam_touch()` (если есть фильтр/override — `ble_client_module_enable(1)`).

**Важно про фильтр:** без stock-фильтра (`match_mode=0`) сканирование бессмысленно (ничего не совпадёт) — `cam_touch()` проверяет `e->match.create_conn_mode != 0`, иначе лог `[CAM] no filter: cam name/addr`.

### 5.4. Выбор активного профиля

| Способ | Когда | Как |
|---|---|---|
| **pc_link UDP** (основной для v6) | всегда, когда поднят Wi-Fi/OTA-таск | `cam list`, `cam select <id\|key>`, `cam name <строка>`, `cam addr <MAC>`, `cam reset` (clear bond + перезапуск), `status`/`! sony` c `prof`, `prof_k`, `hs` |
| **Кнопка REC** | пульт без Wi-Fi | двойной клик REC при `!connected && !ready` → `cam_select_next()` (циклически по включённым профилям; при connected — старое поведение: zoom-diag для Sony). Одиночный клик — `cam_rec(down)` как раньше |
| **Меню пульта** | v7+ | пункт в CONNECT-странице (билдер `0x403E452..`, колбэк `0x406863E`/`0x406A9xx`), либо подмена строки выбранной камеры; UI-подключение по имени (`0x40686E8`) для наших профилей не использовать (перепишет `match` в SDRAM 0x04001048, который нам не принадлежит) |
| **Auto (v7)** | — | `cam_match_hook` перебирает фильтры всех профилей; при совпадении фиксирует `profile_id = p->id` и применяет cfg *до* возврата r0=1 |

### 5.5. Колбэки и переиспользование `sony_*` → `cam_*`

- **`sony_key_event` → `cam_key_event`** (хук 3 call-site'ов `key_event_handler`): без изменений логики — `key==0`: state 1 → `cam_touch()`; state 2 && a5==1 → `down = (G_CTX_REC_REQ != 0)`; `cam_rec(down)`; state 2 && a5==2 → если disconnected `cam_select_next()`, иначе для Sony — `zdiag`.
- **`cam_rec(down)`**:
  - не `connected/ready` → `pending = down ? 2 : 1` (для toggle-only: `pending = 1`), `cam_touch()`, return −1;
  - профиль с notify-статусом (Sony, GoPro, Insta360): если `cam_rec < 2 && cam_rec == down` → skip; иначе `prof_rec(down)` (Sony: `01 0f`+`01 0e`; GoPro: `03 01 01 01/00`; Insta: `04`/`05`);
  - **toggle-only** (Canon, Nikon, Fuji, Canon Smart): игнорировать `down`, всегда один импульс-триггер (`Canon: 0x8C→пауза→0x0C`; `Nikon: {02,02}→{02,00}`; `Fuji: 01 00+02 00 → 01 00+00 00`). Иначе второй клик REC (`down=0`) не остановит запись!
  - `cam_rec` вызывается и из `sony_ble_rec`-совместимой обёртки (pc_link).
- **`cam_zoom(out, down)`**: `prof_zoom`: Sony — существующие джоги `02 6d/6c/6b/6a`; Canon — `0x2C`/`0x1C` (hold) ↔ `0x0C` (release) [?]; остальные — no-op (return −3). `cam_zoom_poll()` (30 мс) — как сейчас, плюс `S->zoom_dir` сброс при отсутствии `connected/ready`.
- **`cam_raw(buf,len)`**: запись в `S->write_handle` (или `target_handle[0].write_handle`) через `client_operation_send(h,buf,len,5)`; для WNR-профилей — `att_op=6` (проверить).
- **`cam_event_cb(ev, pkt, size)`** (общий): 1 MATCH_DEV (лог `[CAM] match`); 2 CONNECTED (`connected=1`, `conn_handle=G_CONN_HANDLE`, `hs_stage=0`); 3 DISCONNECT (сброс как в Sony + `hs_stage=0`, `bonded_profile` не трогаем); 4 MATCH_UUID: `pkt = opt_handle_t{const target_uuid_t *search_uuid; u16 value_handle}` → вычисляем роль записи: `idx = (search_uuid - p->uuid_tab)` → по `opt_type`/`idx` раскладываем в `S->write_handle`/`notify_handle`/`e->h_extra[0..4]`; 5 SEARCH_PROFILE_COMPLETE: `ready=1`, `flags|=HANDSHAKE`; `if (p->flags & NEEDS_HANDSHAKE) hs_start()` иначе `hs_stage=0`; затем если `pending` — выполнить отложенный триггер (как в Sony).
- **`cam_report_cb(report, uuid)`** (общий): `report = att_data_report_t {u16 type@0, u16 value_handle@2, u16 offset@4, u16 blob_len@6, u8 *blob@8, u16 conn_handle@12}`; `uuid` — указатель на запись таблицы (для диспетчеризации). По профилю: Sony — `blob[0]==2 && blob[1]==0xd5` → `cam_rec = blob[2]&0x20`; Nikon — indications `00002087`: `msg.stage` → `hs_nikon_step()`; Fuji basic — `not1` `02 00` → configured; Fuji secure — read status (blob_len 4) → ack write; GoPro — `b5f90073` TLV-ответ → распарсить статус; Insta — `be82`.
- **Handshake FSM** (Nikon/Canon Smart/Fuji/GoPro/Insta): только неблокирующие шаги: `hs_start()` (из event 5) → первая запись; продвижение — из `cam_report_cb` (notify/indicate/read-ответ) и `cam_tick()` (таймаут/ретрай, 30 мс тик: `if (hs_stage && now - ts > N) hs_retry()`). **Никаких `os_time_dly`/`delay` в колбэках BT/клавиш/таймера** (v4-инцидент: `os_time_dly` в key handler ронял пульт). Пауза между `0x8C` и `0x0C` у Canon — через `cam_tick` (2 шага: press → через 2–4 тика release), не busy-wait.
- **`cam_tick`** (бывший `sony_zoom_tick`, 30 мс): (1) `cam_auto_tick`: если `BT_INIT_OK` и idle → `cam_apply_cfg()` + `ble_client_module_enable(1)`; (2) применить `want_profile` при освободившемся соединении; (3) `hs_tick()`; (4) `cam_zoom_poll()`; (5) `orig_ui_timer_30ms(arg)`.
- **`cam_zoom_feed`** — хук NWSD-парсера без изменений (rocker → `G_ROCKER`, `cam_zoom_apply`).

### 5.6. pc_link: новые команды и совместимость

`pc_link_udp.c` (MVP v5: порт 47600, ответы broadcast/unicast 192.0.2.122:47601, `PCL1 <seq> <verb> [args]\n`):

| Команда | Ответ (JSON) | Примечание |
|---|---|---|
| `cam list` | `{"ok":true,"active":1,"profiles":[{"id":1,"k":"sony","n":"Sony ZV-E1","f":24,"hook":0},…]}` | список из `cam_profiles[]`; `f`=flags, `hook`=NEEDS_HOOK |
| `cam select <id\|key>` | `{"ok":true,"active":3,"k":"canon_r","bond":"cleared"}` | `cam_select()`; при занятом соединении — отложенно (`"pending":1`); err: `{"ok":false,"err":"bad_profile"}` |
| `cam name <string>` | `{"ok":true,"ovr":"name","len":N}` | override exact-name фильтра (RAM, до ребута); для профилей без stock-фильтра |
| `cam addr <MAC>` | `{"ok":true,"ovr":"addr"}` | 6 байт; порядок как в `adv_report->address` (проверить на живом скане: обычно MAC задом наперёд) |
| `cam reset` | `{"ok":true,"bond":"cleared"}` | `cam_select` с очисткой bond + сброс состояния |
| `status` / `! sony` | + `"prof":1,"prof_k":"sony","hs":0` | старые поля `ble_*` не меняются |
| `rec [0\|1]` | как раньше (`want, rc, cam, pend, conn, ready`) + `prof` | вызывает `cam_rec()` (dispatch) |
| `zoom <in\|out> <up\|down>` | как раньше | `cam_zoom()` |
| `raw <hex>` | как раньше | `cam_raw()` в основной write handle |
| `scan` | как раньше | `cam_touch()` |

Совместимость: `PC_STARTED` в `pc_link_udp.c` (`S->pad[0]` → `0x042fab36`) остаётся валидным (это `flags` bit0); `struct sony_view` в pc_link можно не менять, но для чтения `profile_id`/`flags` лучше перейти на `cam_state_t` (offset 19/18). Роутинг ответов (broadcast + фиксированный IP ПК) — как в v5; для надёжности в v6 можно добавить юнижаст на источник (если lwIP-обёртка `recvfrom` отдаст адрес — в v5 отмечено, что нет).

**Безопасность pc_link**: UDP без авторизации, ответы broadcast → `cam select/name/addr/raw` доступны любому в LAN. Для v6: флаг сборки `PCLINK_ALLOW_CAM=1` (по умолчанию в тестовой сборке), `raw` — только при `PCLINK_ALLOW_RAW=1`; в v7 — токен/привязка к IP ПК или TCP-версия с `auth`.

### 5.7. Хранение конфигов (образ / RAM / VM / SD)

- **В образе** — только `const`: `cam_profiles[]`, UUID-таблицы, строки фильтров (XIP-хвост). Ничего в оригинальных блоках (`ui_res`, `cfg`, `cfg_tool.bin`) не правится; патчи v6 = те же точки, что v5 (конфиг `0x52BA7C` можно оставить как есть — `cam_init` всё равно перезапишет `G_CLIENT_CONFIG`; match `0x55ED48`/строку можно не трогать, т.к. мы используем свои `match` в heap).
- **RAM** — `cam_state_t` (щель) + `cam_ext_t` (heap): активный профиль, override имени/адреса, `bonded_profile`. Сбрасывается при перезагрузке.
- **VM (syscfg)**: по SDK `syscfg_id.h`: `CFG_USER_DEFINE_BEGIN=1 … CFG_USER_DEFINE_END=59` — user-defined диапазон; `CFG_BLE_MODE_INFO=82` (bond, 20 Б — не трогать!), `101..104` BT/BLE имя/MAC, `601..655` BT-параметры. Прямые вызовы `syscfg_read/write` (`0x4003460`/`0x400351e`) в образе используют id `{1, 82, 101–110, 113, 187, 190, 193, 195, 601–603, 615, 652–655}` (скрипт-проверка по дизасму; обёртки/массивы могут использовать и другие id — перепроверить). **Кандидат для нашего блока — свободный id из 2..59 (напр. 58), после проверки, что он не используется ни прямыми вызовами, ни обёртками**; содержимое: `u32 magic ('CAMV'); u8 ver; u8 active; u8 flags; u8 rsv; u8 ovr_kind; u8 ovr_len; u8 ovr_data[16];` (~28 Б). Запись — только по явной команде (`cam select`, `cam name/addr`) и не из BT-колбэков.
- **Мульти-bond в VM (v7/v8)**: массив `{u8 prof; u8 rsv; u16 len; u8 pair_info[20];}` по профилю (до 8×24 = 192 Б) в том же блоке; подмена `conn_pair_info` при `cam_select` (см. §4.3) — только после живой проверки, что SM-ключи стека не стираются.
- **Альтернатива без VM-id**: файл на SD `0:/cam.cfg` (FAT уже используется приложением: `0:/lens/%s/…`), либо RAM-only до v7 (дефолт — Sony, как сейчас). **Не** писать в `cfg`-блок образа (`eq_cfg_hw.bin`, CRC) и не трогать чужие VM id.

### 5.8. v7: `cam_match_hook` (мульти-детект, prefix, токен/серийник)

- Точка: `check_device_is_match` XIP `0x02003870` (decoded off `0x3870`); вызовы: `0x4003ba2` (ADDRESS, r0=0), `0x4003c0e` (NAME, r0=1), `0x4003c28` (TAG, r0=2); вызывающий код (inline `resolve_adv_report`): `if (r0 != 0) r15 = 1` → затем connect; при r0==0 — идём к следующей AD-структуре. Заменяем пролог функции на far-call → `cam_match_hook(info_type, data, size)` (6 байт: `80 ff <rel32>`).
- Логика hook: перебрать `cam_profiles[]` (только с флагом «участвует в auto»), для каждого:
  - mode-бит соответствует `info_type`;
  - `exact` → `len == size && memcmp`; `prefix` (NAME) → `size >= len && memcmp` (для GoPro «GoPro», Canon «EOS», Fuji «FUJIFILM»);
  - `prefix` (TAG) → `size >= len && memcmp` (Sony `2D 01 03 00`, Fuji `D8 04 02`), **плюс сохранить хвост payload** в `e->adv_tail`: в hook приходит payload, начинающийся с company id LE (`D8 04 02 tt tt tt tt`), поэтому Fuji-Basic token = `data[3..6]`, для Secure type+serial = `data[2..7]` (проверить по скану);
  - при совпадении: `S->profile_id = p->id; cam_apply_cfg();` эмулировать side effects оригинала: `pair_bond_enable = p->bond; match_dev_id = 0; client_event_report(1, &e->cfg, 20);` вернуть 1; иначе 0.
- Риск регрессии: hook работает для ВСЕХ реклам (включая Sony) → обязателен regression-тест ZV-E1 (REC/зум/статус) и счётчик `[CAM] hook i=%d p=%s`. Адрес `0x4003870` — начало функции (проверить первые 6 байт в `decoded-full.bin` перед патчем; если там пролог с `[--sp]`, наша замена его не выполняет — ок, мы возвращаемся сразу в вызывающего, как tail-call).

### 5.9. Бюджет памяти/размера (расчёт `gen_cam_profiles.py`)

| Метрика | Значение |
|---|---|
| Оригинальный `decoded-full.bin` | 6 890 139 Б (0x69229B) |
| v4 (sony-блоб) | 6 892 097 Б (0x692A41), хвост +1 958 Б |
| v5 (sony + pc_link) | 6 895 030 Б (0x6935B6), хвост +4 891 Б |
| Лимит `.ufw` (27×0x40000) | 0x6C0000 = 7 077 888 Б; decoded max = 0x6BFFC0 = 7 077 824 Б |
| **Запас хвоста от оригинала** | **187 685 Б (183.3 КиБ)**; от v5 — **182 794 Б (178.5 КиБ)** |
| Оценка v7 (все профили + hook): код ~4 010 Б + UUID-таблицы 2 000 Б + match 41 Б + дескрипторы 240 Б + строки/выравнивание ~800 Б | **~7 091 Б (6.9 КиБ)** → после v5 останется ~**175.7 КБ (171.6 КиБ)** |
| RAM | щель 28 Б (без роста) + heap ~104 Б (`cam_ext_t`) + существующие `opt_handle_table`/`target_handle`/`conn_pair_info`; новых `.bss` нет |
| UUID-таблицы по профилям | bmpcc 5×40=200; sony 4×40=160; canon_r 3×40=120; nikon_r 3×40=120; fuji_b 8×40=320 (360 с geotag); fuji_s 15×40=600; gopro 80; insta 80; canon_s 160 |

Оценка кода — инженерная (±30–50%), не замер линкера; она консервативна (влезает с запасом >170 КБ).

---

## 6. Приоритизация, дорожная карта, тест-план

### 6.1. Что реально сделать без живых камер, а что требует теста

| Профиль | Код по открытым данным | Фильтр без живого скана | Pairing/поведение без живого теста | Итог |
|---|---|---|---|---|
| Sony ZV-E1 | готово | готов (BY_NAME) | [LIVE] | **P0, сделано** |
| BMPCC | passthrough | штатный | штатный | **P0** |
| Canon EOS Remote | **да, минимальный** (1 байт, 2 UUID) | нет (нужен `cam name/addr` или hook) | предположительно Just Works | **P1, v6 (код) + тест** |
| Nikon Remote | да (FSM 2 записи + 17Б кадры) | нет (имя/addr или hook) | без SMP, вероятно ок | **P1, v6 (код) + тест** |
| GoPro | да (2 UUID + 4 команды) | нет (имя prefix/mfr) | pairing confirm — проверить | **P1/P2, v6 код, тест** |
| Insta360 X3/X4 | да (16Б пакеты) | нет (имя) | без pairing — проверить | P2 (v6 код / v7) |
| Fujifilm Basic | да | **нужен hook** (prefix+token) | без SMP | P2 (v7) |
| Fujifilm Secure | да, но 15 UUID и 12 подписок | нужен hook | LE SC — риск | P2 (v7, риск) |
| Sony generic | да | нужен hook (mfr prefix) | bond как ZV-E1 | P2 (v7) |
| Canon EOS Smart | да, длинный FSM | нужен hook | Just Works + app-confirm | P3 |
| Ricoh GR | да (код furble) | нужен hook | numeric comparison — вероятно нет | P3 |
| Insta360 X5, Lumix, Leica, Nikon Smart | — (X5 — отдельный протокол; Lumix/Leica — Wi-Fi; Nikon Smart — BT Classic) | — | — | не планировать |

### 6.2. Дорожная карта (ветка `cam_brands`; сквозная нумерация прошивки — по HANDOFF: v5 = sony+pc_link MVP)

**v6 — «ядро профилей» (можно собрать и проверить без камер других брендов: регрессия Sony + сборка/CRC)**
1. `sony_ble_fw.c` → `cam_ble_fw.c`: `cam_state_t`/`cam_ext_t`, `cam_profiles[]` (Sony, BMPCC passthrough, CanonR, NikonR, GoPro, InstaX3), `cam_apply_cfg`, `cam_select` (+отложенный), `cam_touch`, `cam_rec` (Sony/Canon/Nikon/GoPro/Insta + toggle-only), `cam_zoom` (Sony + Canon), `cam_raw`, `cam_event_cb`/`cam_report_cb` с диспетчером по профилю, `cam_tick`, `cam_key_event` (двойной клик REC при disconnected = next profile), `cam_zoom_feed`.
2. Handshake-FSM (неблокирующий, шаги из `cam_report_cb`/`cam_tick`): Canon (имя `03+«TiltaN2»`), Nikon (4-stage), Insta (enter app mode `01`), GoPro (ничего/только notify).
3. `pc_link_udp.c`: `cam list|select|name|addr|reset`, `status`+`prof/prof_k/hs`, `rec/zoom/raw/scan` через `cam_*`; `PC_STARTED` остаётся на `pad[0]` (`flags` bit0).
4. `apply_cam_patch.py` (на базе `apply_sony_patch.py`): те же 4 хука + правка `0x52BA7C` (callbacks → `cam_report_cb`/`cam_event_cb`, cnt → 4 для дефолтного Sony, чтобы v6-образ оставался рабочим для Sony до первого `cam_select`); blob в хвосте; `ufw_tool.py pack --allow-resize`; selftest CRC.
5. Регрессия на ZV-E1: REC/зум/статус/переподключение; `cam list`, `status`.
6. Появление любой из камер Canon/Nikon/GoPro/Insta: `scan_fingerprint.py --scan 15` → `cam select canon_r` → `cam name "<точное имя>"` (или `cam addr`) → тест REC.

**v7 — «hook и расширение»**
1. `cam_match_hook` (замена `0x02003870`): таблица фильтров (exact/prefix name, prefix tag + захват токена/серийника), режим «auto» или «один активный профиль» (флаг сборки), regression Sony.
2. Профили: Fujifilm Basic (токен из hook), Fujifilm Secure (сокращённый набор подписок), Sony generic (`2D 01 03 00`), при желании Insta360 X3 → вкл. по умолчанию.
3. Персистентность: VM-блок (свободный syscfg id из 2..59 после проверки) — активный профиль + override; мульти-bond (20 Б на профиль) — после живой проверки SM-ключей.
4. UI: пункт выбора профиля в CONNECT-меню (хук колбэка списка), индикация профиля на экране; синхронизация `ctx[2183]` с `cam_rec` для toggle-only (чтобы UI-флаг записи не расходился).
5. GoPro/Canon zoom — по результатам живых тестов; возможный `cam_zoom` для Nikon (кандидаты 2080/2082/2086) — только после RE.

**v8 / исследования (не обещать)**
- Canon EOS Smart (FSM), Insta360 X5 (protobuf-фреймы), Ricoh (нужен numeric-comparison в SM — патч стека), Lumix (Wi-Fi remote + BLE wake), мульти-камерное соединение (нереалистично), GPS-геотеги (Sony `dd30/dd31/dd11`, Fuji `0f36ec14`, Nikon Smart — вне задачи REC).

### 6.3. Тест-план (когда появятся камеры)

| Шаг | Команда/действие | Критерий успеха |
|---|---|---|
| 1 | Камера в режиме BLE-пульта (Canon: Bluetooth function=Remote; Nikon: Remote pairing; Fuji: Bluetooth pairing; GoPro: Connect New→Remote; Insta: вкл. BT) | камера видна в `scan_fingerprint.py --scan 15`; зафиксировать имя/адрес/adv payload |
| 2 | `scan_fingerprint.py --gatt <ADDR>` (для Canon/Nikon/Fuji/GoPro/Insta) | GATT совпадает с таблицами §3 (сверить UUID/наличие) |
| 3 | `cam select <key>`, `cam name "<имя>"` (или `addr`), `scan`, `status` | `! sony`: `conn=1 ready=1 wh!=0`, лог `[CAM] match/ready` |
| 4 | `rec 1` (или кнопка REC) | камера реально стартует запись; `rec 0`/повторный клик — стоп |
| 5 | pair/bond: перезагрузка пульта | повторное подключение без нового pairing (Canon/Sony/FujiS/GoPro); для Nikon/FujiB/Insta — просто реконнект |
| 6 | Смена профиля Sony↔Canon | bond очищен, старая камера не перехватывает коннект; возврат на Sony требует повторного Pairing на камере |
| 7 | Фильтр/hook (v7): `cam select auto`, реклама нескольких камер | выбирается ожидаемый профиль, Sony-регрессия цела |

---

## 7. Риски

**Юридические/лицензионные**
- Протоколы получены из публичного RE (сниффинг, открытые проекты) и наших живых тестов — это интероперабельность для собственных устройств; в отчёте нет проприетарного кода вендоров/прошивок.
- Код **furble — MIT** (можно переиспользовать с уведомлением об авторстве); **libfuji — GPL** (только факты, код не копировать); декомпилированные приложения Panasonic (LUMIX Sync) — только факты, код не копировать. В нашем C-модуле — собственные реализации, в шапке — ссылки на источники.
- Товарные знаки (Sony/Canon/Nikon/Fujifilm/GoPro/Insta360/Blackmagic) — только описательно («совместимо с…»), не в названии прошивки/продукта; не публиковать MAC камеры, серийники, проприетарные бинарники (правило проекта).
- Распространение патченного OTA-образа Tilta — вне правового поля вендора (как и в v1–v5); для себя — ок, для раздачи — только собственные патчи/скрипты.

**Память/размер**
- Хвост: запас 178.5 КиБ от v5 → мультибренд ~7 КБ; ограничение `.ufw` ≤ 0x6C0000 (27 пакетов) и `tt_fdisk` ≤ 0x700000. Не добавлять `.bss`/`.data`; состояние — только щель + heap (malloc проверить по `heap_free`).
- `opt_handle_table` = 16 записей: Fuji Secure (15) и любой «жирный» профиль — впритык; лишние UUID молча отбрасываются (`if (used_cnt < 16)`), поэтому в таблице держать только необходимые характеристики.
- Никаких блокировок (`os_time_dly`, `delay`, тяжёлые `printf`) в колбэках BT/клавиш/30-мс таймера (v4-инцидент); `printf` — короткие, не чаще 1–2 на событие (лог-кольцо pc_link).

**Функциональные/безопасность**
- **Один bond-слот**: забыть `client_clear_bonding_info()` при смене бренда → переподключение к старой камере (fast path до фильтра) или отказ pairing. Мульти-bond — только после проверки SM-ключей.
- **SM**: IO cap `NoInputNoOutput` + фикс. passkey `123456`; камеры с mandatory authenticated pairing / numeric comparison (Ricoh, возможно Fuji Secure, GoPro, Canon Smart) могут не спариться.
- **Фильтр без hook** — только точное имя/полный mfr payload/адрес; ошибка в имени/порядке байт адреса → «камера не находится»; порядок байт `adv_report->address` проверить на живом скане (обычно MAC в обратном порядке).
- **UUID128**: только канонический порядок (v1-баг); защита — `gen_cam_profiles.py --selftest` (сверка с образом/v4).
- **`att_op=6` (WNR)** в прошивке не используется — проверить; fallback `att_op=5`.
- **pc_link UDP** без авторизации + broadcast-ответы: `cam select/name/addr/raw` доступны любому в LAN; `raw` может слать произвольные байты в камеру — ограничить флагами сборки/token'ом в v7.
- **Wi-Fi vs BLE**: Wi-Fi таск (`0x4070a60`) выключает LE-клиент; v5 нейтрализовал вызовы в OTA-таске — при переносе на обычный режим Wi-Fi (v7/v8) проверить, что `cam_tick` перезапускает скан, и что `client_disconnect` не рвёт активную BLE-сессию в неподходящий момент.
- Регрессия Sony при включении hook/новых профилей — обязательный тест перед каждым OTA.

---

## 8. Открытые вопросы / что нужно от пользователя

1. Любая камера Canon EOS с Bluetooth (Remote-режим), Nikon (COOLPIX/Z с ML-L7-режимом), Fujifilm (X/GFX), GoPro HERO5+, Insta360 X3/X4 — хотя бы на 15 минут: `C:\Python315\python.exe scan_fingerprint.py --scan 15` (зафиксирует имя, адрес, adv service/mfr) и `--gatt <ADDR>` (GATT-дамп).
2. Проверить на живых камерах: Canon — примет ли `0x8C/0x0C` в movie-режиме старт/стоп, нужен ли `0x88`, работает ли зум `0x2C/0x1C`; Nikon — достаточно ли stage 1/3 (или нужен stage 5), какой mode для видео; GoPro/Insta — pairing/статус.
3. Свободный syscfg id (2..59) для VM-блока — проверить по всем обёрткам `syscfg_*` (не только прямым вызовам) перед v7-персистентностью.
4. Решение по дефолтному профилю в v6: Sony (как сейчас) — да; или `auto` (только после hook v7).

---

## 9. Файлы ветки (`work\cam_brands\`) и как запускать

| Файл | Назначение |
|---|---|
| `cam_brands.md` | этот отчёт (протоколы, архитектура, roadmap, риски) |
| `cam_profiles_data.py` | данные профилей: UUID-таблицы (канонические), match-фильтры, флаги, security; правки — здесь |
| `gen_cam_profiles.py` | selftest (ABI 8/20/40, сверка BMPCC-таблицы с образом и Sony-таблицы с `decoded_sony_v4.bin`, лимит 16 записей, проверка фильтров), бюджет хвоста, генерация C/JSON |
| `generated/cam_profiles_gen.h/.c`, `generated/cam_profiles.json` | сгенерированные `target_uuid_t`-таблицы, match-массивы, `cam_profiles[CAM_PROFILE_COUNT]` (для подключения в `cam_ble_fw.c` v6) |
| `cam_profile_draft.h` | черновик ABI: `target_uuid_t`, `client_match_cfg_t`, `client_conn_cfg_t`, `cam_profile_t`, `cam_state_t` (28 Б), `cam_ext_t`, API `cam_*` |
| `scan_fingerprint.py` | ПК-помощник: `--selftest` (офлайн), `--scan 15` (отпечаток бренда + какой фильтр сработает), `--gatt <ADDR>` (JSON-дамп GATT) |

Запуск:

```powershell
cd "<PROJECT_ROOT>\tilta-nano2-patch\work\cam_brands"
C:\Python315\python.exe gen_cam_profiles.py          # selftest + бюджет + generated/*
C:\Python315\python.exe scan_fingerprint.py --selftest
C:\Python315\python.exe scan_fingerprint.py --scan 15
```

Результат `gen_cam_profiles.py` на момент отчёта: selftest OK (BMPCC == образ @0x526244; SONY == `decoded_sony_v4.bin` @0x526244), запас хвоста от v5 = 182 794 Б, оценка v7 ≈ 7 091 Б.
