# Tilta Nucleus Nano II (Hand Wheel-M, AC79NN / WL82) — прикладная сторона BLE/UI в образе v2.2.12 и точки интеграции `sony_ble`

> Дата: 2026-12-26. Отчёт субагента «прикладная сторона BLE/UI». Дополняет (не дублирует) `work/le_client_map.md` (адреса функций SDK-шного LE multi-client) и `work/app_rec_chain.md` (цепочка KEY1-REC → rec request).
> Все адреса — из `decoded-full.bin` (6 890 139 Б) / `app_dis.txt`. Проверено статически; ничего не прошивалось.

## 0. Соглашения об адресах (важно, чтобы не перепутать)

- **decoded offset** = смещение в `decoded-full.bin` (`0x120` = начало `app.bin`).
- **ELF VA** (как в `w_app.elf` / `app_dis.txt`, и в таблицах `le_client_map.md`) = `0x04000000 + decoded_offset`; ниже обозначается просто `0x400xxxx` (например `0x400a382`).
- **XIP-адрес (реальный адрес выполнения кода и адрес для указателей в таблицах/колбэках)** = `0x02000000 + decoded_offset`. `crt0` в конце делает `goto 0x020083F8` — код исполняется из XIP-окна `0x02xxxxxx`; указатели на функции в конфигах/таблицах записаны как `0x02xxxxxx` (например `event_callback = 0x020748e6` = VA `0x40748e6`). В отчёте XIP-адрес указывается там, где он нужен для патча/таблицы.
- **RAM/SDRAM**: `0x04000000..`. `crt0` (VA `0x4000120`):
  - копирует `0x5598` Б из XIP `0x0255DE20` (decoded `0x55de20..0x5633b8`) в SDRAM `0x04000120..0x040056b8`;
  - обнуляет BSS `0x040056C0` длиной `3101796` Б (`0x2F5464`) → до `0x042FAB24`.
  - Пример: `match_dev_cfg[0]` конфига = `0x04001048` (SDRAM) ← decoded `0x55ED48`; `client_config` = `[0x042E992C]`.
- Лог-вызовы: `call 0x4001a08` (printf-подобный, XIP `0x02001a08`), `call 0x4001b7c` (puts-подобный, XIP `0x02001b7c`); `r0` = указатель на строку (XIP `0x025xxxxx`), остальные `r1..` — аргументы.
- Косвенная адресация строк: `rBase = 0x02528340 / 0x0252C340 / 0x02538340` + смещение. Многие строки (`[LE_MUL_CLIENT]`, `app_key.c`) не имеют прямых 32-битных указателей — только `base+imm`.

---

## 1. Где приложение инициализирует BLE и кто использует LE multi-client

### 1.1. Короткий ответ (главный вопрос)

**LE multi-client в образе приложением ИСПОЛЬЗУЕТСЯ, но только под BMPCC (Blackmagic Pocket Cinema Camera) и с единственным клиентом.**
- `SUPPORT_MAX_CLIENT = 1`, `CLIENT_MATCH_CONN_MAX = 1` (урезанный `client_conn_cfg_t`: 20 байт, `match_dev_cfg[1]`).
- Конфиг зашит в `app_main` (inlined `client_init_config`): `client_config = 0x0252BA7C` (XIP).
- Фильтр скана: **имя устройства** `"Pocket Cinema Camera 4K A:F51"` (`create_conn_mode = 2` = `CLI_CREAT_BY_NAME`/TAG, `bonding_flag = 1`, `compare_data_len = 0x3F`, `security_en = 1`).
- UUID-таблица: 2 стандартных (`0x180a/0x2a29`, `0x180a/0x2a24`) + 3 характеристики BMPCC-сервиса `7a561d29-756d-e611-8b77-86f30ca893d3`.
- Колбэки приложения: `report_data_callback = 0x407485A`, `event_callback = 0x40748E6` (код `tt_bmpcc.c`/`tt_ui.c`).
- Таблицы `ble_client_operation_t` (`ble_get_client_operation_table()`) в образе **нет** (LLVM всё девиртуализировал/inline-нул; см. также `le_client_map.md`). Вызывать нужно конкретные функции по XIP-адресам.
- Конфликт с нашим Sony-модулем **есть**: один клиент, один конфиг, один слот bond в VM (syscfg id 82), к тому же приложение:
  - автоматически включает скан при `BT_STATUS_INIT_OK` (обработчик `0x40825DC`);
  - останавливает/включает скан из UI-страницы CONNECT (`0x40686E2` / `0x400A360`);
  - **выключает LE-клиент при успешном подключении Wi-Fi** (`0x4070AAC` → `ble_client_module_enable(0)`), см. §1.5.

Свободно перенастроить multi-client под Sony можно, но только **подменив `client_config`** (глобал `[0x042E992C]`) на свою RAM-структуру и не пользуясь UI-подключением BMPCC.

### 1.2. `app_main` = `0x400A382` (XIP `0x0200A382`), вызывается из `0x400ADA4` (XIP `0x0200ADA4`)

`0x400A382..0x400A4E8` — один «толстый» `app_main` (в него inlined `bt_ble_module_init` + `ble_client_config_init` из SDK-примера `apps/scan_box/bt_ble/ble.c` / `demo_wifi`):

| Адрес (VA) | Что делает | Строки/доказательства |
|---|---|---|
| `0x400A386..0x400A39E` | лог `"…demo_wifi app_main run %s…"` | строка decoded `0x53C05C` (`base 0x02538340 + 0x3D1C`), `call 0x4001A08` |
| `0x400A3A2..0x400A462` | старт приложения/регистрация обработчиков (ROM `0x3c0a67c`, malloc 80 Б, …) | — |
| `0x400A466..0x400A468` | `r0=4; call 0x407697C` — диспетчер инициализации подсистем (табличный) | — |
| `0x400A46C..0x400A472` | лог **`"-----------bt ble module init start"`** | decoded `0x0EECB0` (XIP `0x020EECB0`), `call 0x4001B7C` |
| `0x400A476` | `call 0x4552636` — сброс бита в SRAM-флаге (`h[0x1C0A2C0+146] &= ~4`) | — |
| `0x400A47C` | `call 0x400A2CE` — генерация 6-байтного BLE-MAC из Wi-Fi MAC (`0x04006190`) | внутри `0x400A23C..0x400A35C` |
| `0x400A484` | `call 0x45547BC` — формирование 6 байт адреса в `sp+42` (CRC/хэш от `0x4006190`) | — |
| `0x400A48C` | `call 0x4551EC8` — копирование 6 байт в SRAM/контроллер | — |
| `0x400A498..0x400A4B0` | лог `"-----edr + ble 's address-----"` (`0x52F1E0`) + `put_buf` обоих MAC (`0x4002D20`) | — |
| **`0x400A4B4..0x400A4C4`** | **inlined `client_init_config(0, cfg)`**: лог `"[LE_MUL_CLIENT]client_init_config"` (`0x5307C9`); `r0 = 0x2528340 + 14140 = 0x0252BA7C`; **`[0x042E992C] = r0`** (`client_config = &bmpcc_cfg`) | `r7 = 0x042E9890`; инструкции `0x400A4BE: r0=14140`, `0x400A4C2: r0+=r6`, `0x400A4C4: [r7+156]=r0` |
| `0x400A4C8..0x400A4CE` | лог **`"--ble_client_config_init---"`** | decoded `0x52E4FB` (`0x252C340+8635`) |
| **`0x400A4D2`** | **`call 0x45547F4`** — инициализация BT/LE-стека (аналог `btstack_init()`): лог `"le_config:%x %x %x %x"` (2,1,1,1), `b[0x04000548]=b[0x0400054C]=1`, `call 0x4549B1C`, ожидание `0x4549B4E`, `0x4006384(0x02556D80, "btstack")` | 6-байтный `call`: `80 ff 1c a3 54 00` |
| `0x400A4D8..0x400A4DE` | лог **`"-----------bt ble module init end"`** | decoded `0x0EECE0` |
| `0x400A4E2` | `call 0x400A360` — лог `"%d-------%s\r\n"` (1934, `"stop sacn"`, `0x52910E`) и **`r0=0; call 0x4002E46`** (`bt_ble_scan_enable(0)`) | `0x400A360..0x400A380` |

После `app_main` система уходит в цикл обработки событий (ROM `0x3c08d2a`), см. `0x400ADA8..`.

### 1.3. Конфиг `client_conn_cfg_t` приложения (`0x0252BA7C`, decoded `0x52BA7C`)

Байты: `48 10 00 04 01 05 00 00 44 62 52 02 5a 48 07 02 e6 48 07 02` (20 байт, раскладка этой сборки):

| Смещ. | Поле | Значение | Комментарий |
|---|---|---|---|
| `+0` | `match_dev_cfg[0]` | `0x04001048` (SDRAM) | SDRAM-копия decoded `0x55ED48` (XIP-исходник `0x0255ED48`); `match_dev_cfg[1]`/`[2]` отсутствуют (`CLIENT_MATCH_CONN_MAX=1`) |
| `+4` | `security_en` (u8) | `1` | pairing включён (SM: `IO_CAPABILITY_NO_INPUT_NO_OUTPUT`, `SM_AUTHREQ_MITM_PROTECTION\|BONDING`) |
| `+5` | `search_uuid_cnt` (u8) | `5` | |
| `+8` | `search_uuid_table` | `0x02526244` (XIP) | decoded `0x526244`, 5 × 40 Б |
| `+12` | `report_data_callback` | `0x0207485A` → VA `0x407485A` | `tt_bmpcc`-обработчик GATT-ответов/нотификаций (165/166/167) |
| `+16` | `event_callback` | `0x020748E6` → VA `0x40748E6` | `CLI_EVENT_CONNECTED(2)` → `">>>CONNNNNECTED"`, `CLI_EVENT_DISCONNECT(3)` → `">>>DISCONECT"`, вызывает `0x4004210(1, 1/0)`; событие 1 (MATCH_DEV) игнорирует |

`match_dev_cfg[0]` (SDRAM `0x04001048`, decoded `0x55ED48`): `02 01 3f 00 50 10 00 04`:
- `create_conn_mode = 2` (`BIT(CLI_CREAT_BY_NAME)` = 2),
- `bonding_flag = 1`, `compare_data_len = 0x3F`,
- `compare_data = 0x04001050` → SDRAM-строка `"Pocket Cinema Camera 4K A:F51"` (decoded `0x55ED50`).

`search_uuid_table` (decoded `0x526244`): `0x180a/0x2a29` (opt `0x0002` READ), `0x180a/0x2a24` (READ), и BMPCC-сервис 128 (`29 1d 56 7a 6d 75 11 e6 8b 77 86 f3 0c a8 93 d3`) с 3 характеристиками (`opt_type 0x10`, `0x20`, `0x08` = NOTIFY/INDICATE/WRITE).

### 1.4. Кто вызывает `bt_multi_client_init` / `ble_client_module_enable` / запускает скан

1. **`BT_STATUS_INIT_OK` → `0x40825DC`** (XIP `0x020825DC`). Зарегистрирован как обработчик `sys_event` в системной инициализации: `0x400AD20: r1 = 0x020825DC; [r5+12] = r1` (рядом `0x400AD0C..0x400AD34` — `register_sys_event_handler(SYS_BT_EVENT(0x10), BT_EVENT_FROM_CON(3), …)`).
   Код `0x40825DC..0x40826E6`:
   - `0x40825DE call 0x400788E`; `r6 = 0x04001400`;
   - проверка `h[event+0] == 0x10 (SYS_BT_EVENT)`, `b[event+2] == 3 (BT_EVENT_FROM_CON)`, `b[event+4] == 3 (BT_STATUS_INIT_OK)`; события 1/4 тихо игнорируются;
   - `0x4082612 r7 = 0x042E9890; b[r7+180] = 1;` + копирование 15 байт в `0x04001484` (`[r6+132]` — параметры BLE);
   - **inlined `bt_multi_client_init()`** (`0x4082630..0x408268E`):
     - `b[ctx+8]=0; b[ctx+9]=1; h[ctx+98]=0;` (сброс server/trans-состояния), `call 0x4004226(0,1)`, `call 0x403D672(1)`;
     - `r0 = [ctx+156]` (**`client_config`**), `if (r0 == 0)` → ASSERT `"client_config != NULL %s"` / `"client's config not init"` (`0x40826D6`);
     - `b[ctx+3]=0` (`cur_dev_cid`), `b[ctx+4]=1` (`ble_work_state[0]=BLE_ST_INIT_OK`), `h[ctx+100]=0` (`client_con_handle[0]=0`), `call 0x4002BA6(0,1)`, `call 0x400355A(0,0)` (`conn_pair_vm_do(NULL,0)` — чтение bond из VM/syscfg);
     - **inlined `device_bonding_init()`** (`0x4082668..0x4082684`): по `client_config->match_dev_cfg[0]` смотрит `b[cfg+1]` (bonding_flag); если 0 → `call 0x403D7A0` (`client_clear_bonding_info`);
     - `0x4082688 r0=1; 0x408268A call 0x403D748` — **`ble_client_module_enable(1)`** → `b[0x042E9930]=1` (`scan_ctrl_en`) и `call 0x4002E46` (`bt_ble_scan_enable(1)`, XIP `0x02002E46`).
   - **Следствие:** сразу после инициализации BT стек **сам начинает скан** по текущему `client_config`. Если к этому моменту `client_config` уже подменён на Sony — скан пойдёт под Sony без единой правки логики приложения.
2. `ble_client_module_enable` (`0x403D748`, XIP `0x0203D748`) вызывается ещё из:
   - `0x403D7D6..0x403D7F2` — обёртка `ble_module_enable(en)` (le_multi_common: en → `0x403D672(en)` + `0x403D748(en)`; при 0 ещё `0x403D7A0` clear bonding);
   - **`0x4070AAC`** — прикладной Wi-Fi-таск (`0x4070A60..0x4070B42`): после `"Network connection is successful!"` (`0x4070A8E`) делает `0x403D6F0(0)` (`client_disconnect`), `0x45549B4()`, `0x403D672(0)`, **`0x403D748(0)`** — LE-клиент выключается, когда поднят Wi-Fi (RCP/HTTP). См. §1.5.
3. `bt_ble_scan_enable` (`0x4002E46`, XIP `0x02002E46`; аргумент `en` в `r0`; лог `"[LE_MUL_CLIENT]scan_en:%d"` decoded `0x0F21ED`) вызывается из 8 мест: 4 внутри multi-client (`0x4002F1E`, `0x4003A66`, `0x4003DBC`, `0x4003DE6`), `0x400A37C` (app_main, en=0), `0x403D766/0x403D772` (`ble_client_module_enable`), **`0x40686E2`** (UI-страница CONNECT, en=1, §2.3).
4. `ble_profile_init` (`0x4554DA2`, XIP `0x02554DA2`) — профиль/SM/GATT-клиент (inlined `client_profile_init`: `gatt_client_init`, `client_cbk_packet_handler` XIP `0x02003954`, `cbk_packet_handler` XIP `0x020044FC`, SM `0x4004156/0x40041EA`, `ble_op_multi_att_send_init`). Вызывается, по-видимому, из цепочки `0x45547F4`/btstack init (см. `le_client_map.md`).
5. `tt_ble_task` (decoded `0x0F264C`) — **не периодический опрос**, а задача BLE-slave (server) тракта: создаётся initcall-функцией `0x4066426` (XIP `0x02066426`), очередь `[ctx+652]` создаётся `0x406640E` (XIP `0x0206640E`, `call ROM 0x3c09064(50,12)`), тело `0x406644E`: приём строки из очереди, hex-декод, `0x400465E(handle, 37, data, len)` где `handle = h[ctx+98 + idx*2]` (`server_con_handle`), `idx = b[ctx+8]`. Пара `0x4066402` (XIP `0x02066402`, `call 0x4004008(8, state)`) вызывается из `trans_cbk_packet_handler` при `"TT SLAVE CONNECT SUC"` (`0x400448C`) / `"TT SLAVE DISCONNECT SUC"` (`0x40043C0`). Подробности — §4.

### 1.5. Прочие места приложения, влияющие на BLE-клиент

| Адрес (VA) | Что | Строки/замечания |
|---|---|---|
| `0x4070A60..0x4070B42` | Wi-Fi init task: после `"Network connection is successful!"` (`0x4070A8E`) **выключает LE-клиент** (`0x4070A9A call 0x403D6F0(0)`, `0x4070AA6 call 0x403D672(0)`, `0x4070AAC call 0x403D748(0)`), затем стартует HTTP/RCP | строки `0x0EEBE0`, `0x0EEC00` |
| `0x4068E1C..0x4068E42` | отмена исходящего подключения из UI: если `get_ble_work_state(0)==65` → `set_ble_work_state(0,66)`, `0x4554156(cmd16=ble_op_create_connection_cancel)`, `b[ctx+164]=0` | XIP `0x02068E1C` |
| `0x40040DC..0x4004112` | SM Just-Works/passkey в легированной копии multi-client: если `b[ctx+164] != 0` → `call 0x4004008(7,1)`; ждёт `b[ctx+168]!=0` или `b[ctx+164]==0`; затем `0x4559D98` | `ctx+164` — флаг «подключение из UI» |
| `0x403D7A0` | `client_clear_bonding_info()` — обнуляет `conn_pair_info` (`ctx+0x2140`, теги `0xB95C/0x5CB9`) и пишет VM (`0x400355A(NULL,1)`) | вызывается из `device_bonding_init` и обёртки `ble_module_enable(0)` |

---

## 2. UI и настройки: как «выбирается камера», где что лежит

### 2.1. Общая картина

- **Телефон/ПК** управляет пультом по **Wi-Fi** (HTTP/OTA + WebSocket RCP «RED Web App»); RCP — это Wi-Fi-слой, **не** тип камеры для BLE.
- **BLE-клиент** (LE multi-client) в штатной прошивке обслуживает только **BMPCC**: на экране пульта в разделе CONNECT есть список BLE-устройств с пунктом **`SEARCH` / `搜索`**; при выборе пункта `SEARCH` включается скан, при клике по найденному имени (`connect :%s`) имя копируется в буфер и становится фильтром совпадения `client_config->match_dev_cfg[0]`.
- Отдельного «типа камеры» (enum) для BLE-клиента нет: роль «типа камеры» играет **строка имени** в `match_dev_cfg[0]` (по умолчанию BMPCC-строка из флеша). Строки `CANON/SONY/ARRI/OTHER` — это отдельный UI-список (вероятно, бренд для проводного управления/N2W CANW), с `client_config` напрямую не связанный.

### 2.2. Таблицы и строки

| Объект | decoded offset | Что внутри / кто использует |
|---|---|---|
| Таблица `0x52AC04` | `0x52AC04` | 12 указателей: `[0..3]` = `连接/设置/系统/电机` (`0x5289FA, 0x528A0F, 0x528A2B, 0x528B20`), `[4..7]` = `CONNECT/SETTINGS/SYSTEM/MOTOR` (`0x528D07, 0x528F94, 0x528B9E, 0x5288AE`), `[8..11]` = **`CANON/SONY/ARRI/OTHER`** (`0x0F28F9, 0x0F28FF, 0x528711, 0x5288D8`). |
| Потребители `0x52AC04` | — | `0x406976E..0x40698CC` (обновление строки вкладок; сверка в `0x4069838..0x4069894`): берёт `[0x52AC04 + idx]` (CN, смещ. 10436) или `[0x52AC14 + idx]` (EN, смещ. 10452); `0x403F7B2`/`0x403F8F2` (огромный билдер страниц `0x403E452..`): `[0x52AC24 + r6<<2]` для `r6=0..3` — список брендов. |
| Таблица `0x55F1A4` | `0x55F1A4` (в SDRAM-копии → **`0x040014A4`**) | 16 указателей: 4×(`CONNECT/SETTINGS/SYSTEM/MOTOR`) (`0x55F1A4..0x55F1DC`), далее нули. Прямых xref в коде не нашёл (доступ через вычисляемую базу/структуру UI); по содержимому — дубль английских названий вкладок в SDRAM-данных. |
| Строки `CONNECT/SETTINGS/SYSTEM/MOTOR` | `0x528D07, 0x528F94, 0x528B9E, 0x5288AE` | вкладки/заголовки страниц. |
| `BLUETOOTH` | `0x5291EA` | xref: `0x401CEE6` (билдер страницы настроек `0x401CA66..0x401D503`), `0x4021492`, `0x40415AE`. |
| `BLUETOOTH %s` | `0x52A150` | прямых/вычисленных xref не найдено (строку не использует ни логгер, ни `0x40147D6`; вероятно, мёртвая или адресуется неотслеживаемым способом). |
| `CAMERA` | `0x528B7B` | xref: `0x401D212` (та же страница настроек, следующий ряд после BLUETOOTH), `0x402224E`, `0x40415FE`, `0x406AA42` (в `0x406AA24..0x406AA46`: выбор текста пункта по флагу языка `[0x42ED840+1779*4]` — `"相机"` `0x528A08` или `"CAMERA"` `0x528B7B` = `0x528A08+371`). |
| Страница настроек | `0x401CA66..0x401D503` | Ряды: `2.4G` (`0x5286F8`, xref `0x401CD66`), `WIFI` (`0x5286FD`, `0x401D076`), `BLUETOOTH` (`0x5291EA`, `0x401CEE6`), `CAMERA` (`0x528B7B`, `0x401D212`). В конце (`0x401D4E4..0x401D4FE`) вешает колбэки `0x020713F8` (VA `0x40713F8`) и `0x020713B8` (VA `0x40713B8`) → оба только шлют UI-события в `0x4070EFC`; вызовов LE-клиента в них нет. |
| Строка `rcp_set` | `0x528CC7` | xref `0x4065E20`, `0x4065F46`, `0x406604C`, `0x4066152`, `0x4066262` (rcp_protocol.c). |
| Строка `rcp_get` | `0x528CCF` | xref `0x40669D0` (tt_rcp_main.c, периодические `rcp_get`-запросы списков ISO/APERTURE/…). |
| Строка `rcp_get_list` | `0x52A184` | xref `0x406681A..` (tt_rcp_main.c). |
| Шаблон `{"type":"rcp_config",…,"client":{"name":"RED Web App"}}` | `0x54003A` (XIP `0x0254003A`) | xref `0x40667C4` (`r5 = r10 + 15610`, `r10=0x0253C340`), `0x40667CA`, `0x40667E2`: отправляется **пультом** как WebSocket-клиент при инициализации RCP (`0x4066684`) → лог `"Send massage : %s"` (`0x40667DE`). |
| `{"type":"rcp_get","id":"CAMERA_ID","ts":1689143383356}` | `0x5362BA` | `0x40667F4..0x406680E`: следом отправляется `rcp_get CAMERA_ID`. |
| `[camera id]: %s` | `0x53A9A3` | лог в `0x4067174..0x4067180` (приём `CAMERA_ID` из входящего JSON). |

### 2.3. BLE-страница CONNECT и «подключение по имени» (tt_ui.c, `0x4068xxx`)

| Адрес (VA) / XIP | Назначение и детали |
|---|---|
| `0x406A73A` (XIP `0x0206A73A`) | Инициализация страницы скана/подключения: создаёт список, `h[0x42ED840 + 3744*2]=3`, регистрирует таймер **`0x4007348(cb=0x0206858E, 1000, 0)`** (`0x406A810..0x406A81C`), вызывает `0x4045346`, `0x400FC78`, `0x4010C82` и т.п. |
| `0x406858E` (XIP `0x0206858E`) | Колбэк таймера 1000 (страница скана): если `[ctx+864]!=0` → `call 0x403D5C6([ctx+864])` (закрытие/сброс UI-объекта), сброс `[ctx+864]=0`, `h[0x42ED840+3744]=0`, `0x4045FD4(r4)`, `0x40455D8([ctx+256*4],0)`. Похоже на авто-закрытие/очистку страницы. |
| `0x40685E0..0x406863C` | Вспомогательная отрисовка списка (снятие/установка выбора пунктов, `0x40115F0`, `0x40147D6`, `0x4013BFC`). |
| **`0x406863E`** (XIP `0x0206863E`) | Колбэк пунктов списка CONNECT; сам себе троттлит по времени: `now = 0x4007330()`; `if (now - [ctx+868] < 1400) return; [ctx+868]=now;` далее: `r4 = item0(list)`, `r6 = text(item)`, сравнивает `r6` с `"SEARCH"` (`0x528BCF`) и `"搜索"` (`0x528AD3`, UTF-8). Если это SEARCH-пункт → ветка `0x40686B0..0x40686E6`: лог `"start sacn"` (`0x5293A4`, строка 1927) и **`r0=1; call 0x4002E46`** (`bt_ble_scan_enable(1)`, `0x40686E2`). Иначе → `0x40686A4..0x40686AA`: `0x40147D6` + **`call 0x400A360`** (лог `"stop sacn"` + `bt_ble_scan_enable(0)`). |
| **`0x40686E8`** (XIP `0x020686E8`) | Обработчик клика «подключиться к устройству»: лог `"[info][…tt_ui.c: %d] connect :%s"` (`0x0F2834`, строка 4076); `r4 = [item+36]` (имя); `strcpy(ctx+12472, name)` (`0x040030B8`=`0x042EC948`); `b[ctx+164]=1`; `call 0x4002BA6(0, 64)` (`state=BLE_ST_SCAN`); **`r0=[ctx+156]` (client_config); `r1=[r0+0]` (match_dev_cfg[0]); `[r1+4] = ctx+12472`; `b[r1+2] = strlen(name)`** — т.е. фильтр совпадения multi-client переписывается на выбранное имя (пишет в SDRAM `0x04001048`, поэтому запись проходит). |
| `0x4068E1C..0x4068E42` | Отмена/сброс: см. §1.5. |
| `0x406A60E, 0x406A66A, 0x406A690, 0x406A6B6, 0x406A6DC, 0x406A73A, 0x406A84A, 0x406A860, 0x406A8A6, 0x406A922, 0x406A9BE, 0x406A9EC, 0x406AA68, 0x406AADA, 0x406ABAC, 0x406ABDE` | Колбэки пунктов CONNECT/скана (стили, выбор, «назад», вкл/выкл подсказок). |
| `0x403E452..0x403F9xx` | Большой билдер UI-страниц: создаёт пункты, в т.ч. 4 бренда (`0x403F7B2/0x403F8F2` из таблицы `0x52AC24`), вешает колбэки `0x020686E8` (`0x403F4F2`), `0x0206863E` (`0x403F50C`), `0x0206A822` (`0x403F636`), пункты `0x0206A84A/60/90/6B6/6DC/73A` (`0x403F34A..0x403F3FA`). |

### 2.4. Где в RAM хранится «выбранное подключение/камера» (`ctx = 0x042E9890`, BSS)

| Адрес | Поле | Кто пишет / читает |
|---|---|---|
| `0x042E992C` (`ctx+156`) | **`client_config`** — указатель на `client_conn_cfg_t` (изначально `0x0252BA7C`) | запись: `0x400A4C4` (app_main, inlined `client_init_config`); чтение: `0x4002E2E` (client_event_report), `0x400328C`, `0x40032E6`, `0x40038A2` (check_device_is_match), `0x4068722` (UI connect), `0x408264A/0x4082668` (BT init ok); `0x4558808` (report_data_callback) |
| `0x042E9930` (`ctx+160`) | `scan_ctrl_en` | `0x403D762/403D76E` (`ble_client_module_enable`), читается `0x4002E54` (`bt_ble_scan_enable`) |
| `0x042E9893` (`ctx+3`) | `cur_dev_cid` | multi-client |
| `0x042E9894` (`ctx+4`+cid) | `ble_work_state[]` | `0x4002BA6` (set), `0x4002E3A` (get). Значения: 1 `BLE_ST_INIT_OK/IDLE`, 3 `CONNECT`, 4 `SEND_DISCONNECT`, 64 `SCAN`, 65 `CREATE_CONN`, 66 `SEND_CREATE_CONN_CANNEL`, 67 `SEARCH_PROFILE_COMPLETE` |
| `0x042E98F4` (`ctx+100`) | `client_con_handle[0]` (u16) | 0 пока нет соединения; ненулевой при подключении |
| `0x042E9934` (`ctx+164`) | флаг «подключение инициировано из UI» (Just-Works авто-подтверждение) | ставится `0x4068716` (UI connect), сбрасывается `0x4068E44` (cancel), читается `0x40040DC/0x400410E/0x4004120` |
| `0x042EC948` (`ctx+12472`) | буфер имени выбранного BLE-устройства | `0x406870E` (`strcpy`), на него ссылается `match_dev_cfg[0].compare_data` после UI-connect |
| `0x042EB854` (`ctx+8132`) | `target_handle[0]` (12 Б: read, read_long, **write (+4 → `0x042EB858`)**, write_no_respond, notify, indicate) | заполняется `user_client_report_search_result` |
| `0x042EC8C8` (`ctx+12344`) | `opt_handle_table[]` | `do_operate_search_handle` / `get_match_handle_target` |
| `0x042EB9D0` (`ctx+0x2140`) / `0x042EB9E4` (`ctx+0x2154`) | `conn_pair_info` (20 Б) / `conn_pair_info_table[1]` | `conn_pair_vm_do` (`0x400355A`), `client_clear_bonding_info` (`0x403D7A0`), bond в VM (syscfg id 82) |
| `0x042E9B18` (`ctx+648`) | `RECORD_STATE` (0..4) из RCP | `0x40671E8` (входящий JSON `RECORD_STATE`), `0x40672AE` (getter), `0x40672BC` (sync) |
| `0x042E9B1C` (`ctx+652`) | очередь BLE-slave (`tt_ble_task`), создаётся `0x406640E` (`ROM 0x3c09064(50,12)`) | `0x4066464/0x4066474` (`tt_ble_task`), `0x4048DFA/0x4048E32` (формирование 6-байтного кадра `0x4048E54` → очередь) |
| `0x042EB758` (`ctx+1970*4`) | состояние задачи `tt_cam_task`/RCP (5 = RCP-режим) | `0x4066510` (RCP init), `0x4070A86` (ждёт ==5), `0x404B690`-семейство |
| `0x042EBA34` (`ctx+8612`) | строка `CAMERA_ID` из RCP | `0x4067172` (`strcpy`), лог `0x4067180` (`[camera id]: %s`); `call 0x4004210(2,1)` |
| `0x042EB7BC/7C0/7C4` (`ctx+7980/7984/7988`) | UI-флаги REC/FUNC/… | `0x4048A0C` и др. (см. `app_rec_chain.md`) |
| `0x04001450` / `0x04001454` | record request `new` / `old` (в SDRAM-копии данных) | `0x404B63E` (`[0x04001450] = new`) из app_ui; `0x40672BC` (RCP sync: сравнивает `[+80]`=`0x04001450` и `[+84]`=`0x04001454`, вызывает `0x4066274`/`0x40662BA`, затем `[0x04001454]=[0x04001450]`) |
| `0x042ED840` | буфер `tt_data` (BMPCC/UI, ~515–517 Б) | `tt_bmpcc.c` |

### 2.5. RCP / WebSocket (Wi-Fi) — кратко (`rcp_protocol.c`, `tt_rcp_main.c`)

- `0x4065D8A` (XIP `0x02065D8A`) — сборка JSON `{"type":…, "id":…, "value":…}` (cJSON-подобные функции `0x4065610/0x40656DC/0x4065768`), `0x4065E2A` — отправка через WebSocket-объект (`[ctx+724]`=`0x042F1000`), `0x4065E3A(str,len)` — обёртка отправки строки (используется `rcp_protocol.c`).
- `0x406625E(value)` — `{"type":"rcp_set"(0x528CC7), "id":"RECORD_STATE"(0x52A177 = 0x528CC7+5296), "value":value}`.
- **`0x4066274`** — «rec start» **уведомление телефона**: `0x406625E(1)` → лог `"[set rec state start]"` (`0x53B626`) + `"[rec str]: %s"` → `0x4065E3A` → free. **`0x40662BA`** — «rec stop» (`value=0`, `"[set rec state stop]"` `0x53B2D3`). Это НЕ физический старт записи, а JSON-нотификация по WebSocket.
- `0x40672AE` — `return b[ctx+648]`; `0x40672BC` — sync `[0x04001450]` vs `[0x04001454]` → вызвать `0x4066274` (если 0) или `0x40662BA` (если 1).
- `0x4067096` — разбор входящего JSON: ключи `type`, `id`, `list`, `display`; `id == "CAMERA_ID"` (`0x52915E`) → `strcpy(ctx+8612, str)` + лог `"[camera id]: %s"` + `0x4004210(2,1)`; `id == "RECORD_STATE"` (`0x52A177`) → `[ctx+648] = value (<=4)` + лог `"[rec state]: %d"` (`0x53A921`).
- `0x4066684` — инициализация RCP-клиента (`ws://192.0.2.1:9998`, `[ctx+724]=0x042F1000`, шлёт `rcp_config` (0x54003A) и `rcp_get CAMERA_ID` (0x5362BA)); `0x4066510` — задача RCP (цикл 200 тиков, запускается при `ctx[1970]==5`; `0x40664E8` создаёт `tt_cam_task`); `0x40673BC` — диспетчер ответов (таблица 10 функций `0x02133280`: индексы 8/9 → `0x4066274`/`0x40662BA`).
- **Вывод:** `rcp_config/rcp_set/rcp_get/camera id` — это Wi-Fi/WebSocket-слой телефона; на выбор камеры для BLE-клиента он не влияет (CAMERA_ID просто строка в `ctx+8612`).

---

## 3. Рекомендуемые точки интеграции `sony_ble`

> Ниже — прикладные точки. Адреса функций LE-клиента, которые вызывает наш код, — из `work/le_client_map.md` (XIP-адреса: `bt_ble_scan_enable` `0x02002E46`, `ble_client_module_enable` `0x0203D748`, `client_clear_bonding_info` `0x0203D7A0`, `client_operation_send` `0x02002DB2`, `get_ble_work_state` `0x02002E3A`, `client_disconnect` `0x0203D6F0`).
> Напоминание: наш код должен исполняться из XIP (или SDRAM), а **указатели на наши функции в таблицах/колбэках — XIP-адреса** `0x02000000 + offset`.

### 3.1. (a) Однократная инициализация `sony_ble_init()`

**Лучшая точка — хук на `call 0x45547F4` в `app_main` (VA `0x400A4D2`, XIP `0x0200A4D2`, 6 байт `80 ff 1c a3 54 00`) → трамплин `sony_boot_hook`:**

```
sony_boot_hook:
    call 0x45547F4          ; оригинальная инициализация BT/LE-стека (как было)
    call sony_ble_init      ; наша инициализация
    ret
```

Почему именно здесь:
1. Это **после** `client_config = 0x0252BA7C` (`0x400A4C4`) и **после** `btstack`-инициализации (стек готов), но **до** прихода `BT_STATUS_INIT_OK` (обработчик `0x40825DC` вызывается позже из системного event-loop'а) и до `"bt ble module init end"`.
2. `sony_ble_init()` должен:
   - положить в SDRAM (RAM, доступную на запись — не в XIP-флеш!) свои `client_conn_cfg_t`, `match_cfg` и `target_uuid_t[]` (например, в наш .bss-блок или в свободный участок SDRAM);
   - записать указатель: `*(u32*)0x042E992C = (u32)&sony_cfg;` (это ровно то, что делает `[r7+156]=r0` в `0x400A4C4`; `client_config` — обычный глобал в RAM);
   - при необходимости сбросить старый BMPCC-bond: `client_clear_bonding_info()` (`0x0203D7A0`), иначе `conn_pair_vm_do(NULL,0)` в `0x4082664` восстановит пару BMPCC и `client_report_adv_data` может пытаться реконнектиться на BMPCC-адрес (сравнение по `conn_pair_info_table[0]` идёт до `check_device_is_match`);
   - **не вызывать** `ble_client_module_enable/bt_ble_scan_enable` отсюда (стек ещё не прислал `BT_STATUS_INIT_OK`; хотя `btstack_init` уже вызван — безопаснее подождать). Наш конфиг вступит в силу автоматически: `0x408264A` прочитает `[ctx+156]`, `device_bonding_init` проверит `b[match+1]` (bonding_flag=1 → bond не чистится), и `0x408268A` вызовет `ble_client_module_enable(1)` → `bt_ble_scan_enable(1)` **уже под Sony**.
3. Альтернативная (чуть менее удобная) точка — `0x400A4E2` (`call 0x400A360`, перед `sp += 48`/`ret` `app_main`): там тоже можно вызвать `sony_ble_init()` (заменив 6-байтный call или вставив вызов в `0x400A4E2`), но `0x400A4E2` уже после `btstack`-init; разницы для `client_config` нет, т.к. `BT_STATUS_INIT_OK` приходит позже.
4. Если менять `call 0x45547F4` не хочется — можно вместо хука просто **заменить указатель конфига**: переписать `r0`-константу в `0x400A4BE..0x400A4C4` (`r0 = 14140; r0 += r6`), но это 6 байт кода в середине функции, менее удобно, чем хук вызова.

Важно про формат конфига (по `le_client_map.md`): в этой сборке `client_conn_cfg_t` — 20 байт (`+0 match_dev_cfg[0]`, `+4 security_en`, `+5 search_uuid_cnt`, `+8 search_uuid_table`, `+12 report_data_callback`, `+16 event_callback`); `match_dev_cfg_t` — 8 байт (`u8 create_conn_mode; u8 bonding_flag; u8 compare_data_len; u8 pad; const u8 *compare_data`). Для Sony:
- match по manufacturer data: `create_conn_mode = BIT(CLI_CREAT_BY_TAG) = 4`, `bonding_flag = 1`, `len = 4`, `data = {0x2D,0x01,0x03,0x00}` (company `0x012d` LE + type `0x0003` LE; проверить, что `resolve_adv_report` подаёт в `check_device_is_match(CLI_CREAT_BY_TAG, ...)` именно payload после длины AD — у BMPCC `compare_data`="Pocket Cinema Camera…" работает как TAG-строка, значит подаётся payload AD-структуры);
- UUID-таблица: сервис `8000ff00-…` + характеристика `ff01` с `opt_type = ATT_PROPERTY_WRITE (0x08)` (тогда handle попадёт в `target_handle[0].write_handle` `0x042EB858`); формат/порядок UUID128 — как в существующей таблице BMPCC (сверить с `check_target_uuid_match`);
- `event_callback`/`report_data_callback` — наши функции (XIP-адреса).

### 3.2. (b) Запуск сканирования/подключения `sony_ble_start()`

- **При подмене `client_config` в `sony_ble_init()` старт происходит сам**: `0x408268A call 0x403D748(1)` в обработчике `BT_STATUS_INIT_OK` включает `scan_ctrl_en=1` и `bt_ble_scan_enable(1)`. Дальше multi-client сам ловит рекламу Sony, подключается, пейрит (`security_en=1`) и ищет профиль — наш `sony_ble_start()` для первого старта не обязателен.
- Если нужен **явный/ленивый старт** (например, только по нажатию REC или когда пользователь выбрал Sony):
  - вызывать `ble_client_module_enable(1)` (`0x0203D748`) или `bt_ble_scan_enable(1)` (`0x02002E46`, `r0=1`) из `sony_ble_start()`;
  - точку входа можно повесить на существующие места: `0x408268A` (заменить вызов `ble_client_module_enable(1)` на трамплин) либо на UI-событие выбора Sony (см. ниже). **Не** использовать UI-подключение по имени (`0x40686E8`): оно перепишет `compare_data` на имя выбранного из списка устройства (`ctx+12472`) и `compare_data_len`, что для Sony-фильтра по manufacturer data неверно (хотя наш конфиг в RAM это переживёт без падения).
- **Осторожно с Wi-Fi:** таск `0x4070A60` при успешном подключении к сети вызывает `0x403D748(0)` (`0x4070AAC`) и рвёт BLE-сессию (`0x4070A9A` `client_disconnect`). Если REC через Sony-BLE нужен и при активном Wi-Fi (RCP/приложение), то:
  - либо в трамплине на `0x4070AAC` (или в начале `0x4070A60`) не давать выключать LE-клиент (пропустить `0x403D6F0/0x403D672(0)/0x403D748(0)`), либо после них заново включать `ble_client_module_enable(1)`;
  - либо считать, что при Wi-Fi-подключении BLE-сессия не нужна (тогда в `sony_poll` периодически проверять `scan_ctrl_en` и перезапускать скан, когда Wi-Fi-режим завершён).
- **UI-выбор «SONY»:** таблица `0x52AC24` (`CANON/SONY/ARRI/OTHER`) строится в `0x403E452` и используется только в UI-списке брендов; кода, который бы транслировал выбранный бренд в `client_config`, я не нашёл (вероятно, это настройки проводного/N2W-канала). Если нужно, чтобы нажатие «SONY» в этом списке запускало наш BLE-старт — проще добавить собственный обработчик на пункт списка (в билдере `0x403F7xx`/колбэках `0x406A9xx`) либо просто стартовать скан всегда (как в штатном `BT_STATUS_INIT_OK`).
- **Периодический ретрай** — см. §4.

### 3.3. (c) Вызов `sony_ble_rec(down)` из REC

Цепочка REC разобрана в `work/app_rec_chain.md`. Удобная прикладная точка «рядом с REC» — **переключатель record request в обработчике `app_key.c` (`0x40489A2`), ветка одиночного клика REC**:

```
0x4048A0C: r1 = 7980
0x4048A10: r0 = 1
0x4048A12: b[r6+r1] = r0          ; b[ctx+7980] = 1 (UI-флаг)
0x4048A16: r1 = 2183
0x4048A1A: r2 = [r6+r1<<2]        ; old = ctx[2183] (record request)
0x4048A1E: if (r2 == 0) goto +2
0x4048A20: r0 = 0
0x4048A22: [r6+r1<<2] = r0        ; ctx[2183] = new (1 — старт, 0 — стоп)
0x4048A26: goto …                 ; epilogue/return
```

- Здесь `r6 = ctx (0x042E9890)`, `r1 = 2183`, `r0 = new` (1 = запрос старта, 0 = запрос стопа), `r2 = old`.
- Удобный хук: заменить 6 байт `0x4048A22..0x4048A27` (инструкция store 4 Б `d8 ec 6b 01` + `goto 0x4048BDE` 2 Б `64 9b`) на 6-байтный `call sony_rec_hook` (XIP-адрес трамплина); трамплин:
  1. сохраняет нужные регистры, выполняет `ctx[2183] = r0` (`*(u32*)0x042EBAAC = r0`),
  2. вызывает `sony_ble_rec(down = (r0 != 0))` (старт записи → `01 09`, стоп → `01 08` в `ff01`),
  3. восстанавливает регистры и делает `goto 0x02048BDE` (XIP-адрес, куда вёл оригинальный `goto 0x4048A26`).
- Альтернатива без хука в ключе: вызывать `sony_ble_rec()` из `sony_poll()` по факту изменения `ctx[2183]` (`0x042EBAAC`, 0↔1) — это даже устойчивее (ловит и другие источники смены record request). Но для первого клика REC (пока BLE ещё не подключён) полезно в том же хуке/поле дёрнуть `sony_ble_start()`/ретрай.
- **Не путать** с `0x4066274`/`0x40662BA` (`rcp_protocol.c`) — это только отправка `{"type":"rcp_set","id":"RECORD_STATE",…}` телефону по WebSocket (лог `[set rec state start/stop]`).

---

## 4. Периодический опрос/ретрай: что есть в образе

1. **Таймеры приложения через `0x4007348(cb_xip, ticks, arg)`** (XIP `0x02007348`) — то, что использует `app_ui`/`tt_ui`:
   - `0x4046974..0x40469BE`: регистрация колбэков `0x020469xx`/`0x0204B690` с интервалами 30/50/100/200;
   - `0x4046996`: `0x4007348(0x0204B690, 30, 0)` — 30-тиковый обработчик `0x404B690` (XIP `0x0204B690`), обрабатывает флаги `b[ctx+8744…]` через `0x404B1B2`;
   - `0x406A810..0x406A81C`: `0x4007348(0x0206858E, 1000, 0)` (таймер страницы скана).
   - **Рекомендация:** в `sony_ble_init()`/`sony_boot_hook` зарегистрировать свой колбэк `0x4007348(0x0200xxxx /*sony_poll_tick*/, 20..50, 0)` (период ~200–500 мс; тик, судя по 30/50/100/200 у app_ui, ~10 мс). В `sony_poll_tick`:
     - если `b[0x042E9930]` (`scan_ctrl_en`) == 0 и Wi-Fi-режим не активен — `ble_client_module_enable(1)`;
     - если `get_ble_work_state(0)` (`0x02002E3A`) в состоянии IDLE/INIT_OK/DISCONN/SCAN и `h[0x042E98F4]` (`client_con_handle[0]`) == 0 — перезапуск скана `bt_ble_scan_enable(1)`;
     - отслеживание `ctx[2183]` (`0x042EBAAC`) для вызова `sony_ble_rec()`; ретрай записи, если `target_handle[0].write_handle` (`0x042EB858`) ещё 0.
   - Либо (без регистрации нового таймера) — **хук на 30-тиковый `0x404B690`**: в месте регистрации `0x4046996` (`r0 = 33863312; r1 = 30; r2 = 0; call 0x4007348`; байты `c0 ff 90 b6 04 02`) заменить imm32 XIP-адреса колбэка `0x0204B690` (лежит по `0x4046998`, XIP `0x02046998`) на XIP-адрес нашего трамплина; трамплин: `call sony_poll()` → `jmp/goto 0x0204B690` (оригинал). Пролог самого `0x404B690` — 2 байта `78 04` (`[--sp]={rets,r8-r4}`), затем `sp += -12`; для прямого call-хука в `0x404B690` пришлось бы перекрывать 14 байт до `0x404B69E`, поэтому подмена указателя в регистрации проще.
2. **`tt_ble_task` — не таймер.** Задача создаётся initcall'ом `0x4066426` (XIP `0x02066426`): `os_task_create(name="tt_ble_task", prio=10, stack=1024, entry=0x020664CC)` (ROM `0x3c0904a`). Цикл `0x40664CC`: `os_time_dly(1)` (ROM `0x3c07a7a(1)`) → `call 0x406644E` → повтор. Тело `0x406644E`:
   - `[ctx+652]` (очередь из initcall `0x406640E`, `ROM 0x3c09064(50,12)`) → `ROM 0x3c05e46(queue, buf64, 0, 0)` (приём);
   - если что-то пришло: `len = strlen(buf)/2`, hex-декод в `sp+0..`;
   - `r0 = b[ctx+8]` (signed, cid server), `r0 = h[ctx+98 + idx*2]` (`server_con_handle[idx]`), `r1 = 37`, `r2 = data`, `r3 = len` → `call 0x400465E` (XIP `0x0200465E`, отправка через multi-ATT: `0x4553C50` + `0x4554156(26,5,…)`).
   - Источник данных: `0x4048DF0`/`0x4048E54` (6-байтный кадр `C9 00 00 00 <val> <cksum>`) → `[ctx+652]`.
   - Это BLE-**slave** тракт (приём/передача hex-команд через BLE-периферию «TT SLAVE», `0x40043B8/0x4004486`, `0x4066402`→`0x4004008(8,state)`), **не** опрос нашего central-клиента. Использовать его как «таймер» нельзя (блокируется на очереди), но как пример создания задачи/очереди через ROM (`0x3c0904a`, `0x3c09064`) — годится.
3. **`tt_cam_task` (`0x4066510..0x406659C`)** — задача RCP/команд камеры: создаётся initcall `0x40664E8`; цикл: `os_time_dly(200)` (ROM `0x3c07a7a(200)`), ждёт `ctx[1970]==5` (RCP-режим), читает команды из очереди `[ctx+1970]`/таблицы `0x0213303C` (`+4=init 0x4066684`, `+8=init2 0x406672C`, `+12=sync 0x40672BC`, `+16=0x40673BC`), вызывает `0x4066510`-ветку. Это 200-тиковый цикл, но он живёт только в RCP/Wi-Fi-режиме (`ctx[1970]==5`), для ретрая BLE не подходит (в BLE-режиме задача спит на `os_time_dly` внутри `0x4066554..0x406655c` до `ctx[1970]==5`).
4. **Вывод по §4:** готовой обёртки «периодический опрос BLE» в образе нет; есть рабочий механизм таймеров `0x4007348(cb_xip, ticks, arg)` и готовый 30-тиковый хук `0x404B690`. Для `sony_ble` рекомендуется собственный таймер через `0x4007348` (или хук `0x404B690`), с проверкой `get_ble_work_state(0)` / `client_con_handle[0]` / `scan_ctrl_en`.

---

## 5. Сводка ключевых адресов (шпаргалка для патча)

| Что | ELF VA (`0x4000000+off`) | XIP / ссылка для указателей |
|---|---|---|
| `app_main` (inlined BLE init + `client_init_config`) | `0x400A382` | `0x0200A382` |
| Точка хука init (вызов BT/LE init) | `0x400A4D2` (`call 0x45547F4`) | `0x0200A4D2` |
| Запись `client_config` (inlined init_config) | `0x400A4C4` (`[r7+156]=r0`) | — |
| BMPCC `client_conn_cfg_t` | decoded `0x52BA7C` | `0x0252BA7C` |
| BMPCC `match_dev_cfg[0]` (SDRAM) | decoded `0x55ED48` → RAM `0x04001048` | — |
| `client_config` глобал | RAM `0x042E992C` | — |
| `BT_STATUS_INIT_OK` → `bt_multi_client_init`/scan on | `0x40825DC` | `0x020825DC` |
| `ble_client_module_enable(en)` | `0x403D748` | `0x0203D748` |
| `bt_ble_scan_enable(en)` (en в `r0`) | `0x4002E46` | `0x02002E46` |
| `client_disconnect` / `client_clear_bonding_info` | `0x403D6F0` / `0x403D7A0` | `0x0203D6F0` / `0x0203D7A0` |
| `ble_profile_init` | `0x4554DA2` | `0x02554DA2` |
| UI CONNECT: скан по `SEARCH`/`搜索` (1400 тиков) | `0x406863E` | `0x0206863E` |
| UI CONNECT: `connect :%s` (переписывает match по имени) | `0x40686E8` | `0x020686E8` |
| UI CONNECT: таймер 1000 тиков | `0x406858E` | `0x0206858E` |
| UI CONNECT: init страницы | `0x406A73A` | `0x0206A73A` |
| Wi-Fi connect task: выключает LE-клиент | `0x4070A60` (вызов `0x403D748(0)` в `0x4070AAC`) | — |
| Строки `start sacn` / `stop sacn` | decoded `0x5293A4` / `0x52910E` | `0x025293A4` / `0x0252910E` |
| Строки `SEARCH` / `搜索` | decoded `0x528BCF` / `0x528AD3` | — |
| Строка `Pocket Cinema Camera 4K A:F51` | decoded `0x55ED50` (RAM `0x04001050`) | — |
| REC-переключатель (`ctx[2183]`) | `0x4048A16..0x4048A26`, store `0x4048A22` | `0x02048A22` |
| `ctx[2183]` (record request) / `ctx[7980]` | `0x042EBAAC` / `0x042EB7BC` | — |
| Таймер API | `0x4007348` | `0x02007348` |
| 30-тиковый app_ui колбэк | `0x404B690` | `0x0204B690` |
| `tt_ble_task` (initcall / create / wrapper / body) | `0x406640E`, `0x4066426`, `0x40664CC`, `0x406644E` | `0x0206640E`, `0x02066426`, `0x020664CC` |
| `tt_cam_task` | `0x40664E8` (initcall), `0x4066510` (loop) | `0x020664E8`, `0x02066510` |
| RCP rec notify start/stop | `0x4066274` / `0x40662BA` | — |
| RCP sync (`[0x04001450]` vs `[0x04001454]`) | `0x40672BC` | — |
| RCP JSON handler (`CAMERA_ID`→`ctx+8612`, `RECORD_STATE`→`ctx+648`) | `0x4067096` (ветки `0x4067144`, `0x40671B4`) | — |
| RCP init (`rcp_config`, `rcp_get CAMERA_ID`) | `0x4066684` | — |
| Таблицы вкладок/брендов | decoded `0x52AC04` (CN), `0x52AC14` (EN), `0x52AC24` (CANON/SONY/ARRI/OTHER), SDRAM `0x55F1A4`→`0x040014A4` | — |
| Страница настроек 2.4G/WIFI/BLUETOOTH/CAMERA | `0x401CA66..0x401D503` | — |

---

## 6. Что проверено / что осталось невыясненным

- ✅ Подтверждено: LE multi-client используется приложением под BMPCC; конфиг, UUID-таблица, колбэки, bond-слот; `bt_multi_client_init` и `client_init_config` inlined в `0x40825DC`/`0x400A382`; таблицы `client_operation` в образе нет.
- ✅ Подтверждено: авто-скан после `BT_STATUS_INIT_OK`, включение скана из UI (`0x40686E2`), выключение при Wi-Fi (`0x4070AAC`), переписывание фильтра по имени в `0x40686E8`.
- ✅ Подтверждено: `tt_ble_task`/`tt_cam_task` — не таймеры; рабочий таймерный API `0x4007348(cb_xip, ticks, arg)` и 30-тиковый `0x404B690`.
- ⚠️ Не выяснено до конца: где именно «потребляется» выбор бренда `CANON/SONY/ARRI/OTHER` из таблицы `0x52AC24` (в UI-билдере `0x403E452` пункты создаются, но прямой связи с `client_config`/BLE не найдено; похоже на настройку проводного канала/N2W). `BLUETOOTH %s` (`0x52A150`) и таблица `0x55F1A4` (`0x040014A4`) — прямых xref не найдено.
- ⚠️ Не проверялось на устройстве: пройдёт ли pairing Sony ZV-E1 с SM-настройками этой сборки (`IO_CAPABILITY_NO_INPUT_NO_OUTPUT`, `MITM|BONDING`); порядок байт UUID128 в `services_uuid128` сверить с `check_target_uuid_match`; момент, когда именно приходит `BT_STATUS_INIT_OK` относительно `app_main` (по коду `app_main` вызывается из `0x400ADA4` в системном init-потоке до event-loop; `0x40825DC` — обработчик `sys_event`, т.е. позже).
