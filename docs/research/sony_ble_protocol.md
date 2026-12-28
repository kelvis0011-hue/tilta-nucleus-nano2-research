# Sony ZV-E1 BLE — протокол (рабочие заметки для прошивки Tilta Nucleus Nano II)

> Дата: 2026-12-26, сессия-подагент «sony_ble_probe». Рабочая папка скриптов: `tilta-nano2-patch\work\sony_ble_probe\`.
> **Камера во время этой сессии была недоступна по BLE** (не рекламировалась и не отвечала на прямое подключение).
> Поэтому ниже строго разделено:
> - **[LIVE-РАНЕЕ]** — подтверждено на этой ZV-E1 в предыдущей сессии (HANDOFF, 25.12);
> - **[КЭШ]** — данные, реально полученные Windows от камеры при прошлом подключении (GATT-кэш BthServ + PnP);
> - **[ТРЕТЬИ СТОРОНЫ]** — открытые реализации (furble, alpharemote, JJC/YSG05S и др.), на ZV-E1 **не проверялось**;
> - **[НЕ ПОДТВЕРЖДЕНО]** — требует живой проверки (готовые скрипты лежат рядом).

> **LIVE-ОБНОВЛЕНИЕ 26.12 (вечер; заменяет §4.1/§4.2 как источник истины по командам):**
> - **REC на ZV-E1 (live:** `HANDOFF.md:107-118`, `sony_ble_fw.c:17-19,185-197`): toggle `01 0f` (RECORD_DOWN) + `01 0e` (RECORD_UP). `01 09` — тоже toggle (не отдельный «старт»); `01 08` сам по себе запись **НЕ останавливает**. Строки §4.1 «`01 09` старт / `01 08` стоп (подтверждено)» — исходные заметки 25.12, **УСТАРЕЛО/ИСПРАВЛЕНО 26.12**.
> - **`ff02` (live):** `[0x02, id, flags]`: `02 d5 20` = идёт запись, `02 d5 00` = стоп; `02 a0 …` затвор, `02 3f …` фокус.
> - **Зум:** визуальной live-проверки НЕ было (камера не рекламировалась; `zoom_visual_wait.log` → `RESULT: CAMERA_NOT_FOUND`, 12:54). Кандидат A (JJC/YSG05S: `02 6d 20/6c 00/6b 20/6a 00`; в alpharemote те же 0x6a–0x6d = FOCUS_NEAR/FAR) и кандидат B (`02 45/44`, `02 47/46`) равноправны до visual-теста: в v6 было A, в v7+ B — оба «not visually confirmed» (`sony_ble_fw.c:296-318`). Не объявлять ни A «фокусом», ни B «правильными».
> - **Статус:** пульт восстановлен на v2 (REC + ручной BT работают); v3–v9 не используются; новые прошивки не собираются. Всё ниже — исходный отчёт 00:19.

---

## 0. TL;DR

- Камера ZV-E1 (`11:22:33:44:55:AA`) 26.12 около 00:04–00:19 **не выходила на связь**: 6 сканов (12–20 с) + фоновое ожидание 7 минут (`20_wait_and_run.py --wait 420`, ~35 сканов по 12 с, лог `wait_and_run.log`) не увидели рекламу с manufacturer id `0x012d`; прямое подключение к сохранённому адресу — `BleakDeviceNotFoundError` (Windows ищет устройство в эфире, а «память» bond сама по себе соединение не поднимает).
- **Bond на ПК сохранился**: в PnP есть `BTHLE\DEV_7087A7263C42` (FriendlyName `ZV-E1`) и дочерние `BTHLEDEVICE\{...}_7087A7263C42` для сервисов, в реестре — GATT-кэш камеры (111 характеристик, 37 прочитанных значений). Ключи bond лежат в `BTHPORT\Parameters\Keys` (читаются только SYSTEM).
- `DEVPKEY_BluetoothLE_AddressType = 0` (**public**); адрес `11:22:33:44:55:AA` — глобально уникальный (U/L=0, OUI производителя). Локальный адаптер ПК: Intel `11:22:33:44:55:BB`.
- Полная GATT-таблица камеры снята из кэша Windows (см. §3 и `sony_ble_probe\win_gatt_cache_table.md`): сервисы `1801` (h1–5), `1800` (h20–26), **`8000ff00` (h40–47)**, `8000cc00` (h48–235, 80 хар.), `8000dd00` (h236–253, 7 хар.), `8000ee00` (h254–265, 4 хар.), `8000bb00` (h266–~298, 14 хар.).
- В `8000ff00`: `ff01` — **только Write (0x08, with response)**, value handle 45; `ff02` — **Notify (0x10)**, value handle 42, CCCD `0x2902` на handle 43.
- Команды в `ff01` [LIVE-РАНЕЕ]: `01 09` (0x0901) — старт записи, `01 08` (0x0801) — стоп записи (подтверждено пользователем на ZV-E1). **УСТАРЕЛО/ИСПРАВЛЕНО 26.12 (live):** `01 09` — toggle; `01 08` запись не останавливает; REC — `01 0f` + `01 0e` (см. LIVE-ОБНОВЛЕНИЕ сверху). [ТРЕТЬИ СТОРОНЫ]: полная карта кнопок `01 <code>` (затвор/фокус/REC/AF-ON/C1) и «джогов» `02 <code> <speed>` (зум/фокус); зум-опкоды JJC/YSG05S `02 6d 20 / 02 6c 00 / 02 6b 20 / 02 6a 00` совпадают с JogCode FOCUS_FAR/FOCUS_NEAR из alpharemote; отдельные ZOOM_IN/ZOOM_OUT джоги — `02 45 xx / 02 44 00 / 02 47 xx / 02 46 00`; отдельная кнопка RECORD — `01 0f / 01 0e`. Всё это на ZV-E1 сегодня **не проверено** (камера offline).
- Уведомления `ff02` [ТРЕТЬИ СТОРОНЫ]: `value[1]` = id статуса (`0x3f` фокус, `0xa0` затвор, `0xd5` запись), `value[2] & 0x20` = состояние. Для записи по `ff01` подписка **не обязательна** (furble не подписывается; alpharemote подписывается только для индикации состояния). Live-формат не снят.
- Переподключение без повторного pair [ТРЕТЬИ СТОРОНЫ + косвенно КЭШ]: bond на Windows сохранён; для нового центрального (пульт) нужен один pairing (LE Secure Connections, Just Works/Confirm Only), затем connect + шифрование по сохранённому LTK; камера должна быть включена и рекламироваться (Bluetooth Rmt Ctrl = On). Живой тест reconnect не выполнен.
- **Что нужно от пользователя**: включить камеру, включить `Network → Bluetooth → Bluetooth Function: On`, `Bluetooth Remote Ctrl: On` (для первого сопряжения нового центрального — `Pairing`), и запустить `sony_ble_probe\20_wait_and_run.py` (или сообщить — скрипты готовы).

---

## 1. Проверка доступности камеры (сканы и попытка подключения)

| Время (26.12) | Действие | Результат |
|---|---|---|
| 00:04–00:05 | `01_scan.py 12` (пассивный скан, `return_adv=True`) | 1 устройство: `4B:20:6F:1C:89:F8` (svc `fef3`, rssi −89). Sony `0x012d` нет |
| 00:05 | `02_try_connect.py`: скан 6 с + `BleakClient("11:22:33:44:55:AA", timeout=12)` | скан: не рекламируется; connect: `BleakDeviceNotFoundError('Device with address 11:22:33:44:55:AA was not found.')` через 12.04 с |
| ~00:07 | `01_scan.py 20` | 1 устройство (`2D:2C:F8:F5:81:70`, svc_data `fef3`). Sony нет |
| ~00:08 | `01_scan.py 15` | 2 устройства (`2D:2C:F8:F5:81:70`, `F2:C2:84:92:AE:DD` mfr `0x004c` Apple). Sony нет |
| 00:10:35 | `10_connect_dump.py` (скан 15 с) | 2 устройства, Sony нет → `CAMERA_NOT_FOUND` |
| 00:11:17 | `10_connect_dump.py` (скан 15 с) | 3 устройства, Sony нет → `CAMERA_NOT_FOUND` |
| 00:12:05–00:18:59 | `20_wait_and_run.py --wait 420` (скан 12 с в цикле, ~35 попыток) | камера так и не появилась → `RESULT: CAMERA_NOT_FOUND within 420s` (лог `wait_and_run.log`) |

Вывод: адаптер Intel Bluetooth исправен (видит чужие BLE-устройства), но ZV-E1 в эфире нет: камера, вероятнее всего, выключена/спит, либо Bluetooth-пульт на ней выключен, либо она уже подключена к другому центральному (телефон/пульт). Камеру «не мучил»: дальше только один фоновый ожидающий скан (`20_wait_and_run.py`).

Что нужно от пользователя:
1. Включить камеру (не в спящем режиме).
2. `MENU → Network → Bluetooth → Bluetooth Function: On`; `Bluetooth Remote Ctrl: On` (иначе камера не рекламируется как пульт / не принимает запись; в alpharemote отказ записи при выключенном Remote Ctrl проявляется ошибкой GATT).
3. Для нового сопряжения (не для ПК — ПК уже bonded): `MENU → Network → Bluetooth → Pairing` → на экране камеры подтвердить сопряжение.
4. Если камера сопряжена с телефоном (Imaging Edge Mobile) — отключить Bluetooth на телефоне/в приложении, чтобы камера была свободна.
5. После этого — запустить готовые скрипты (см. §8) или дать знать, что камера включена.

---

## 2. Bond / PnP состояние ПК (косвенное подтверждение прошлого сопряжения)

- `Get-PnpDevice -Class Bluetooth` (фильтр по `7087A7263C42`):
  - `BTHLE\DEV_7087A7263C42\7&2BBED68F&0&7087A7263C42` — **FriendlyName `ZV-E1`**, Status OK, Present True.
  - `BTHLEDEVICE\{00001801-...}_7087A7263C42\...&0001` — Generic Attribute Profile (handle 0x0001)
  - `BTHLEDEVICE\{00001800-...}_7087A7263C42\...&0014` — Generic Access Profile (handle 0x0014)
  - `BTHLEDEVICE\{8000FF00-...}_7087A7263C42\...&0028` — handle 0x0028
  - `BTHLEDEVICE\{8000CC00-...}_7087A7263C42\...&0030` — handle 0x0030
  - `BTHLEDEVICE\{8000DD00-...}_7087A7263C42\...&00EC` — handle 0x00EC
  - `BTHLEDEVICE\{8000EE00-...}_7087A7263C42\...&00FE` — handle 0x00FE
  - `BTHLEDEVICE\{8000BB00-...}_7087A7263C42\...&010A` — handle 0x010A
  - `Present=True` у PnP-узлов BLE означает лишь наличие узла в дереве устройств (не активное соединение): в момент проверки камера в эфире отсутствовала.
- PnP-свойства дочерних сервисов: `DEVPKEY_Bluetooth_DeviceAddress = 7087a7263c42`, `DEVPKEY_BluetoothLE_AddressType = 0` (Public), `{3B2CE006-...} 8 = BluetoothLE#BluetoothLE11:22:33:44:55:BB-11:22:33:44:55:AA` (локальный адаптер `11:22:33:44:55:BB`), `DEVPKEY_Bluetooth_GattService_AttributeHandle` = стартовый handle сервиса.
- Реестр `HKLM\SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices` содержит `7087a7263c42` (Name `ZV-E1` — в кодировке UTF-16LE байтами). Ключи `BTHPORT\Parameters\Keys` из пользовательской сессии не читаются (нужен SYSTEM; админ-помощник сейчас заблокирован зависшим старым job'ом `C:\ProgramData\<tool>Admin\job.running.ps1` от 25.12 19:20:55 — jl-toolchain installer; к BLE-задаче отношения не имеет, не трогал).
- Кэш GATT: `HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Bluetooth\Gatt\f48c50efafdc\7087a7263c42\Cache` (`PrimaryServices`, `Characteristics`, `CharacteristicValues`, `Descriptors`) — это то, что Windows сохранил при реальном прошлом подключении. Полный дамп: `win_gatt_cache_7087a7263c42.txt`, разобранный JSON `win_gatt_cache_parsed.json`, таблица `win_gatt_cache_table.md`.


---

## 3. GATT-таблица ZV-E1

> Источник: GATT-кэш Windows BthServ от прошлого реального подключения [КЭШ]. Сегодня live-дамп (`10_connect_dump.py`) не снят из-за отсутствия камеры в эфире.
> Полная таблица всех 111 характеристик с handle, properties, UUID, CCCD и кэшированными значениями: **`sony_ble_probe\win_gatt_cache_table.md`**.

### 3.1. Сервисы

| Start (dec/hex) | End | UUID | Характеристик | Примечание |
|---|---|---|---|---|
| 1 / 0x0001 | 5 | `00001801-0000-1000-8000-00805f9b34fb` (GATT) | 1 | `2a05` Service Changed (indicate), h=2..5 |
| 20 / 0x0014 | 26 | `00001800-0000-1000-8000-00805f9b34fb` (GAP) | 3 | `2a00` Name=`ZV-E1`, `2a01` Appearance=`00 00`, `2a04` PPCP=`06 00 06 00 00 00 d0 07` |
| 40 / 0x0028 | 47 | **`8000ff00-ff00-ffff-ffff-ffffffffffff`** (пульт) | 2 | `ff02` notify, `ff01` write |
| 48 / 0x0030 | 235 | `8000cc00-cc00-ffff-ffff-ffffffffffff` | 80 | основной сервис Sony (инфо о камере, Wi-Fi, настройки, нотификации) |
| 236 / 0x00EC | 253 | `8000dd00-dd00-ffff-ffff-ffffffffffff` | 7 | геолокация/время (furble: GEO) |
| 254 / 0x00FE | 265 | `8000ee00-ee00-ffff-ffff-ffffffffffff` | 4 | версия/имя (`ee04` содержит `2.02`, `ZV-E1`) |
| 266 / 0x010A | 65535* | `8000bb00-bb00-ffff-ffff-ffffffffffff` | 14 | служебный; *конец диапазона в кэше = 0xffff, последняя хар-ка `bb27` h=297..298, т.е. реально сервис кончается около h298 (0x12A) |


### 3.2. Сервис `8000ff00` (управление) — детально

| Хар-ка | Handle decl..end | Value handle | Properties | CCCD |
|---|---|---|---|---|
| `0000ff02-...` | 41..43 | 42 | Notify (0x10), Indicate нет | h=43 (`0x2902`, 00 00) |
| `0000ff01-...` | 44..47 | 45 | **Write (0x08) — только с ответом (Write Request); WriteWithoutResponse (0x04) НЕТ** | — |

- У `ff01` диапазон 4 handle (44..47); в кэше дескрипторов записей для 46/47 нет (Windows в кэш BthServ кладёт только CCCD 0x2902; полный набор дескрипторов покажет лишь живой discovery).
- `ff02` — только Notify (без Indicate); подписка = запись `01 00` в CCCD h=43.
- Писать в `ff01` нужно с ответом (`response=True` / ATT Write Request): furble пишет `writeValue(..., true)`, alpharemote — `WRITE_TYPE_DEFAULT`.


### 3.3. Прочие сервисы (кратко; полный список — в `win_gatt_cache_table.md`)

- **`8000dd00` (GEO, 7 хар.)**: `dd01` Notify, `dd11` Write, `dd21` Read (кэш `06 10 00 9c 02 00 00`), `dd30` R/W, `dd31` R/W, `dd32` R/W, `dd33` R/W. По furble: `dd30`/`dd31` — Allow/Enable геотегов (писать `01`), `dd11` — GPS-пакет. Для записи видео не нужны.

- **`8000ee00` (4 хар.)**: `ee01` Write, `ee02` R/W (кэш 11 байт, первый `0a`), `ee03` Notify, `ee04` Read — кэш: префикс `0d 00 00 04`, строка `2.02`, затем `05` и `ZV-E1` (похоже на версию/имя).
- **`8000bb00` (14 хар.)**: `bb01/bb03/bb05` Write; `bb02/bb04/bb06/bb08` Notify/Indicate; `bb21`=`01 02`, `bb22`=`01 01`, `bb23..bb27` Read без кэша. Назначение неизвестно, для пульта не нужно.

- **`8000cc00` (80 хар., h48–235)** — «основной» сервис Sony: `cc02` Write; `cc03` Read+Notify; `cc06`/`cc07` Read; `cc08` Write; `cc09` Read+Notify (кэш 43 Б — таблица TLV-возможностей); `cc0a` Read = `2.02` (ASCII); `cc0b` Read = `ZV-E1`; `cc0c` Read; `cc0f`, `cc10` Read+Notify; `cc0e` Notify; `cc0d` Read (52 Б TLV); `cc11`, `cc12` R/W; `cc13`, `cc14` Write; `cc15`, `cc16`, `cc17` Read (hex-строки/бинарные структуры); `cc18` Write; `cc19`, `cc20` Notify; `cca1`..`ccb0` (инфо: `cca1` Read+Notify — кэш содержит SSID `OpenWrt 5`; `cca2` Read — 16 Б, содержит MAC `70 87 a7 26 3c 41`; `cca7` Read — 64 hex-симв.); `cc23`..`cc34` — 18 Write-хар-к; `cc40` Read — список `FTP1..FTP9`; `cc41`..`cc45` Read; `cc21` Read+Notify, `cc22` Write; `cc61` Notify, `cc62` Write, `cc63` Read; `cc71` Notify, `cc72` Write (h220–235, длинная!), `cc73`..`cc7c` Write, `cc80` Read (`... 3f`).


### 3.4. Формат читаемых значений vendor-сервисов (наблюдение по кэшу [КЭШ])

Для большинства Read-характеристик `8000cc00/ee00/bb00` кэшированные значения имеют единый TLV-формат:

```
[ N_lo N_hi ] [ 00 ] [ data (N-2 байта) ]
```

где `N` (u16 LE) = длина всего значения минус 1 (т.е. `total = N + 1 = 3 + len(data)`), третий байт — `0x00` (похоже на статус/код результата). Примеры:
- `cc0a` = `32 2e 30 32` — исключение, сырая ASCII-строка `2.02` без префикса.
- `cc0b` = `5a 56 2d 45 31` — сырая ASCII `ZV-E1`.
- `cc03` = `03 00 00 01` → N=3, status 00, data `01`.
- `cca1` = `0e 00 00 02 02 09` + `OpenWrt 5` (data = `02 02 09 4f 70 65 6e 57 72 74 20 35`).
- `cc15` = `2a 00 00` + ASCII hex-строка из 40 символов (`f17a38ca...`).
- `cca7` = `42 00 00` + ASCII hex-строка из 64 символов (`f82b4b37...`).
- `cc40` = `30 00 00` + `FTP1\nFTP2\n...FTP9\n\0`.
- Без TLV-префикса (сырые): `cca2` (16 Б), `dd21` (7 Б), `ee02` (11 Б), `bb21`=`01 02`, `bb22`=`01 01`, `dd30..dd33` (по 1 Б: `00 00 01 01`).


---

## 4. Протокол команд в `ff01` (LE-порядок байт, как в furble)

### 4.1. Подтверждено на ZV-E1

> **УСТАРЕЛО 26.12 (см. LIVE-ОБНОВЛЕНИЕ сверху):** `01 09` — toggle, а не «старт»; `01 08` запись не останавливает; рабочая REC-команда — `01 0f` + `01 0e` (toggle). Таблица ниже — исходные заметки 25.12.

| Байты в `ff01` | u16 (LE) | Действие | Статус |
|---|---|---|---|
| `01 09` | 0x0901 | ~~старт записи~~ toggle записи | [LIVE-РАНЕЕ] 25.12; **ИСПРАВЛЕНО 26.12 (live): toggle, повторный клик — стоп** |
| `01 08` | 0x0801 | ~~стоп записи~~ запись НЕ останавливает | [LIVE-РАНЕЕ] 25.12; **ИСПРАВЛЕНО 26.12 (live): сама по себе не стоп; исправно работает `01 0f`+`01 0e`** |

Важно для прошивки: в furble это `SHUTTER_DOWN`/`SHUTTER_UP` (нажатие/отпускание кнопки затвора), в alpharemote полный клик затвора = `01 07` (half down) → `01 09` (full down) → `01 08` (full up) → `01 06` (half up). На ZV-E1 в режиме видео `01 09` стартует запись, `01 08` останавливает (подтверждено пользователем). **Не проверено live**: продолжает ли камера запись после `01 09`, если `01 08` не отправлять (в скрипте `11_cmd_test.py` это проверяется по нотификациям `ff02`).

### 4.2. Кандидаты (третьи стороны; на ZV-E1 НЕ проверено)

> **ПРИМЕЧАНИЕ 26.12:** для зума оба семейства (A: `0x6a–0x6d`, B: `0x44–0x47`) остаются равноправными кандидатами — визуальный тест не выполнен; в одном источнике (alpharemote) `0x6a–0x6d` названы FOCUS_NEAR/FAR, в JJC/YSG05S те же байты дают зум.

Кнопки — 2 байта `01 <code>`, где `code = base | 1` при нажатии (down/press) и `base | 0` при отпускании (up/release):


| Кнопка | base | press (down) | release (up) | Источник |
|---|---|---|---|---|
| SHUTTER_HALF / фокус | 0x06 | `01 07` | `01 06` | furble (FOCUS_DOWN=0x0701, FOCUS_UP=0x0601), alpharemote, blemote, Nitepone |
| SHUTTER_FULL / затвор | 0x08 | `01 09` | `01 08` | furble, alpharemote, blemote |
| **RECORD / movie** | 0x0e | `01 0f` | `01 0e` | alpharemote (ButtonCode.RECORD=0x0e; press=0x0f, release=0x0e). **Конфликт**: Nitepone и blemote называют press=`01 0e`, release=`01 0f` |
| AF-ON | 0x14 | `01 15` | `01 14` | alpharemote, blemote, Nitepone |
| C1 | 0x20 | `01 21` | `01 20` | alpharemote, blemote, Nitepone |

Неизвестные/непроверенные: `01 0a`, `01 0b` (гипотеза о «movie»-команде; в открытых источниках не встречаются — в `11_cmd_test.py --part probe` проверяются по одной с паузой 1.5 с и наблюдением нотификаций).

Вывод по «movie»-команде: скорее всего отдельная кнопка записи — это `01 0f` (press) / `01 0e` (release) (RECORD в alpharemote, как на пульте RMT-P1BT); но `01 09`/`01 08` на ZV-E1 уже работают для видео. Что именно делает `01 0f` на ZV-E1 (стартует/останавливает запись в любом режиме или только в movie) — **не подтверждено**, проверяется в `--part probe`.


### 4.3. Джоги (зум/фокус) — 3 байта `02 <code> <speed>`

Формат: `02`, затем `code = base | 1` при удержании (down) и `base | 0` при отпускании (up, третий байт `00`), третий байт при удержании — скорость/шаг.

| Джог | base | down (press) | up (release) | Скорость (третий байт) | Источник |
|---|---|---|---|---|---|
| ZOOM_IN (отдельный) | 0x44 | `02 45 <sp>` | `02 44 00` | 0x10..0x7f | alpharemote (JogCode.ZOOM_IN) |
| ZOOM_OUT (отдельный) | 0x46 | `02 47 <sp>` | `02 46 00` | 0x10..0x7f | alpharemote (JogCode.ZOOM_OUT) |
| FOCUS_NEAR / JJC «Zoom Out» | 0x6a | `02 6b <sp>` | `02 6a 00` | 0x00..0x7f (JJC: 0x20) | alpharemote (JogCode.FOCUS_NEAR), JJC/YSG05S доп. данные |
| FOCUS_FAR / JJC «Zoom In» | 0x6c | `02 6d <sp>` | `02 6c 00` | 0x00..0x7f (JJC: 0x20) | alpharemote (JogCode.FOCUS_FAR), JJC/YSG05S доп. данные |

Доп. данные другой сессии (реверс JJC RMT-P1BT / Yoctop YSG05S; пользователь подтверждает, что YSG05S плавно зумит ZV-E1):
- Zoom In Down = `02 6d 20`; Zoom In Up = `02 6c 00`; Zoom Out Down = `02 6b 20`; Zoom Out Up = `02 6a 00`.

Сопоставление: это в точности `FOCUS_FAR` (0x6c/0x6d) и `FOCUS_NEAR` (0x6a/0x6b) джоги из alpharemote с шагом 0x20. Т.е. байты `0x6a..0x6d` — это «джог −/+» (фокус near/far), и в YSG05S/JJC они дают зум; в alpharemote для зума есть и отдельные коды `0x44..0x47` (ZOOM_IN/ZOOM_OUT, скорость 0x10..0x7f). Комментарии Nitepone (не проверено им): `02 44 00` optical zoom tele, `02 45 10` digital zoom tele, `02 46 00` optical zoom wide, `02 47 10` digital zoom wide. **На ZV-E1 ни один из джог-опкодов сегодня не проверен** (камера offline). План проверки — `11_cmd_test.py --part zoom`: `02 6d 20` (hold 1.0 s) → `02 6c 00`; `02 6b 20` → `02 6a 00`; `02 45 30` → `02 44 00`; `02 47 30` → `02 46 00`; с логированием нотификаций и фиксацией, что ответит камера (ожидаем ATT-ответ на write; визуально зум должен подтвердить пользователь).


---

## 5. Уведомления `ff02` (формат) — [ТРЕТЬИ СТОРОНЫ], live не снято

- Подписка: запись `01 00` в CCCD `0x2902` (handle 43), затем камера шлёт Notify-значения на `ff02` (value handle 42).
- Формат по alpharemote (`CameraBLE.onCameraStatusUpdate`, Android, от coral/freemote и gregleeds):
  - `value[1]` — идентификатор статуса, `value[2] & 0x20` — булево состояние:
    - `0x3f` → фокус (focus = `value[2] & 0x20`),
    - `0xa0` → затвор (shutter = `value[2] & 0x20`; front по `0x20` считается новым кадром),
    - `0xd5` → запись (recording = `value[2] & 0x20`),
    - прочие id alpharemote игнорирует.
  - Пример структуры (не живой дамп!): `?? 3f 2x ...`, `?? a0 2x ...`, `?? d5 2x ...`. Длина и точный формат (есть ли CRC/счётчик) — **не подтверждено**.
- Ошибка записи: alpharemote считает статус GATT 144 (0x90) признаком «камера bonded, но Bluetooth Remote Ctrl выключен» (команда не выполняется).
- Для запуска/остановки записи подписка на `ff02` **не обязательна**: furble вообще не подписывается и не читает `ff02`, только пишет в `ff01`. alpharemote подписывается только для отображения состояния (фокус/затвор/запись) в UI.
- Live-проверка: `10_connect_dump.py --sub-all` (подписка на все vendor notify и лог 3 с) и `11_cmd_test.py --sub-all` (лог нотификаций во время команд). Сегодня не выполнено — камера offline.


---

## 6. Сопряжение (pairing/bonding) и переподключение

### 6.1. Что было сделано ранее на ПК [LIVE-РАНЕЕ]

- `sony_ble_test.py`: скан (фильтр: manufacturer id `0x012d`, `md[0]==0x03`, `md[1]==0x00`) → `BleakClient(dev).connect()` → вывод сервисов → `client.pair()` → запись `01 09`, пауза 0.25 с, `01 08` в `ff01` (сначала `response=True`; при ошибке — `False`) → disconnect. Сопряжение подтверждалось на камере; запись стартовала/останавливалась.
- В Windows после этого остался bond: PnP-узел `ZV-E1` + GATT-кэш (см. §2).

### 6.2. Что делает `bleak` 3.1.0 на Windows (WinRT backend) при `pair()`

- `BleakClient(address)` в `connect()` сначала ищет устройство сканером (`find_device_by_address(address, timeout)`) — **если камера не рекламируется, будет `BleakDeviceNotFoundError`, даже если bond есть**. Нужно передавать объект устройства из скана (как в `10_connect_dump.py`) или использовать WinRT напрямую.
- `pair()`: `DeviceInformation.Pairing.IsPaired` → если уже paired, просто return (без диалога); иначе `Custom.PairWithProtectionLevelAsync(DevicePairingKinds.CONFIRM_ONLY, ENCRYPTION_AND_AUTHENTICATION)`, при `PROTECTION_LEVEL_COULD_NOT_BE_MET` — повтор с `ENCRYPTION`, затем `PairAsync(CONFIRM_ONLY)`; на запрос подтверждения вызывается `args.Accept()` (Just Works/Confirm Only, без PIN).
- Адрес: `11:22:33:44:55:AA`, `DEVPKEY_BluetoothLE_AddressType = 0` → **public** (адрес глобально уникальный, OUI производителя). Локальный адаптер: `11:22:33:44:55:BB`.


### 6.3. Что известно о bonding/переподключении из открытых реализаций [ТРЕТЬИ СТОРОНЫ]

- **furble (ESP32 NimBLE)**: при каждом подключении после `connect()` вызывает `secureConnection()` (`ble_gap_security_initiate`, LE Secure Connections; в `Camera::connect` ставит `setSecurityAuth(true,true,true)` и IO cap по режиму), не хранит ключи между перезагрузками (каждый раз «спаривается» заново). После этого сразу `getService(8000ff00)` → `getCharacteristic(ff01)` → `writeValue(cmd, true)`.
- **alpharemote (Android)**: требует, чтобы устройство было **bonded** (`device.bondState == BOND_BONDED`), иначе `CameraStateNotBonded`; после connect — `discoverServices()`, чтение `2a00` (имя), подписка на `ff02`; записи `WRITE_TYPE_DEFAULT`. При `onServiceChanged` (камера присылает bonded-клиентам вскоре после коннекта) — заново `discoverServices()`.
- **Nitepone (Linux/BlueZ)**: `trust` + `pair <MAC>` один раз (подтвердить на камере), затем перезагрузка и `bluetoothctl connect <MAC>` без повторного pair; после этого запись `ff01` работает. Примечание автора: до перезагрузки GATT-клиент не видел `ff01` как writable (особенность BlueZ, не камеры).
- **JJC RMT-P1BT / Yoctop YSG05S** (реверс другой сессии): работают с камерой как обычные BLE-пульты; после сопряжения переподключаются без повторного pair (bond).

### 6.4. Что нужно для переподключения (итог)

1. Камера включена, `Bluetooth Function = On`, `Bluetooth Remote Ctrl = On`; она рекламируется с manufacturer data `0x012d`, type `0x0003`, mode22 с битами `0xC2` (pairing supported|enabled|remote enabled).
2. Адрес `11:22:33:44:55:AA`, тип **public** (проверено по PnP; для контроллера — `addr_type = 0`/public).
3. Если в контроллере (пульт/ПК) есть сохранённый bond (LTK/IRK + адрес/тип пира) — просто connect (LE Create Connection) → камера инициирует Security Request / контроллер отвечает Encryption Start с LTK → связь зашифрована → discover `8000ff00` → write `ff01`. Повторный pair не нужен.
4. Если bond утерян/новый контроллер — нужен один pairing: LE Secure Connections (Just Works / ConfirmOnly, на камере — подтверждение на экране в режиме Pairing), затем сохранить ключи в NVM (иначе после каждой перезагрузки пульта камера будет требовать сопряжение заново).
5. Живой тест переподключения на ПК сегодня **не выполнен** (камера offline): `12_reconnect_test.py` (connect без `pair()` → `01 09` → пауза → `01 08` → disconnect → скан → снова connect → `01 09`/`01 08`, 2 цикла). Ожидание: bond Windows используется прозрачно, `pair()` не вызывается (и не должен — иначе WinRT может показать/не показать подтверждение).


---

## 7. Минимальный набор действий для реализации Sony BLE в прошивке пульта (LE multi-client AC79NN)

Последовательность (минимум для REC, проверенное на ZV-E1 — только scan/connect/encrypt/write):

1. **Scan**: LE-скан (active или passive), фильтр по рекламе: manufacturer data company id `0x012d`, первые 2 байта значения `03 00` (type 0x0003 = camera), `mode22 & 0xC2 == 0xC2` (биты 7,6,1: pairing supported, pairing enabled, remote enabled). Дополнительно можно фильтровать по имени `ZV-E1` или адресу `11:22:33:44:55:AA`.
2. **Connect**: LE Create Connection к адресу пира, `addr_type = public` (0) для ZV-E1.
3. **Pair/Encrypt**: при первом подключении — LE Secure Connections pairing (Just Works/Confirm Only: камера показывает подтверждение; в furble IO cap = NoInputNoOutput/ConfirmOnly, `setSecurityAuth(bond=true, mitm=true, sc=true)`; для bond сохранить LTK/IRK и адрес/тип в NVM). При повторном подключении — не pair, а шифрование по сохранённому LTK (контроллер/стек сами отвечают на Security Request камеры). Проверено ранее: `pair()` + запись работают; что именно требуется камерой (Encryption vs Authenticated) — не проверялось, в furble/alpharemote работает LE SC.
4. **Discover**: можно не делать полный discovery по UUID (экономия RAM/времени) — после шифрования достаточно знать value handle `ff01` (0x002D = 45) на ZV-E1 (и UUID при желании проверить через Read By Type / Find Information на 0x28..0x2f). Универсальнее: discover `8000ff00…` → `ff01` (write), при необходимости `ff02` (notify).
5. **Write**: ATT Write Request (с ответом; `ff01` не поддерживает Write Command) 2 байта LE. ~~`01 09` — старт записи, `01 08` — стоп записи~~ — **ИСПРАВЛЕНО 26.12 (live):** REC toggle = `01 0f` (RECORD_DOWN) + `01 0e` (RECORD_UP); `01 09` тоже toggle; `01 08` запись не останавливает (см. LIVE-ОБНОВЛЕНИЕ сверху). Пауза между командами ≥ ~100–250 мс (в тестовом скрипте 0.25 с), повтор при ошибке — с паузой.
6. **Disconnect** по таймауту/выключению. Для переподключения повторить п.1–5 (bond уже есть → без pairing).
7. **Опционально**: подписка на `ff02` (CCCD 0x2902 = `01 00`) — для индикации REC/фокуса/затвора; для самой записи не нужна. Для зума — джог-команды `02 45 sp / 02 44 00` (или `02 6d 20 / 02 6c 00` как в YSG05S) — требуют живой проверки на ZV-E1.

Обязательный handshake: отдельного «hello»/авторизации в `8000ff00/ff01` нет — проверено ранее: connect → pair → discover → write `01 09` сразу даёт запись. Чтение `cc00`/`dd00`/`ee00`/`bb00` не требуется (в furble их нет вообще, кроме GEO для геотегов).

Замечания для AC79NN: в прошивке уже есть SDK-шный `le_multi_client.c` (см. HANDOFF §6); для Sony нужны: custom scan filter (Sony mfr id/type/mode22), connect к public-адресу, security (pairing + сохранение ключей в VM, теги `BLE_VM_HEAD_TAG 0xB95C`/`TAIL_TAG 0x5CB9`), запись в `ff01` через `client_write_send` (с ответом). Уведомления о состоянии (`ff02`) — по желанию.


---

## 8. Что НЕ подтверждено / что нужно от пользователя

Не подтверждено живыми тестами 26.12 (камера была offline):
- [ ] факт подключения и `pair()`-skip (bond) сегодня; live dump `client.services` (сверить с кэшем §3);
- [ ] `01 09` без `01 08` — продолжает ли камера запись; `01 08` без `01 09` — останавливает ли идущую запись;
- [ ] `01 07`/`01 06` (фокус half-press) — реакция камеры/нотификации;
- [ ] `01 0f`/`01 0e` (RECORD) — что делает на ZV-E1; `01 0a`, `01 0b` — есть ли эффект;
- [ ] зум-джоги `02 6d 20`/`02 6c 00`/`02 6b 20`/`02 6a 00` (JJC/YSG05S) и `02 45 30`/`02 44 00`/`02 47 30`/`02 46 00` (alpharemote) — что реально двигает зум на ZV-E1 (визуально должен подтвердить пользователь);
- [ ] формат уведомлений `ff02` (hex) и `value[1]`/`value[2]&0x20`;
- [ ] повторное подключение без pair (`12_reconnect_test.py`).

Что нужно от пользователя:
1. Включить камеру ZV-E1, `Network → Bluetooth → Bluetooth Function: On`, `Bluetooth Remote Ctrl: On` (для первого сопряжения нового устройства — `Pairing`; для ПК pairing не нужен — bond уже есть).
2. Убедиться, что камера не подключена к телефону/другому пульту.
3. Сообщить, что камера включена (или сразу запустить скрипты из §9 — `20_wait_and_run.py` сам ждёт появление камеры в эфире и затем выполнит всю последовательность; фоновая попытка 00:12–00:19 на 420 с уже исчерпана безрезультатно).
4. Во время теста зума (если дойдёт до `--part zoom`/`all`) — визуально посмотреть, двигается ли зум/фокус, и на какой из команд.

Прочее (не BLE): админ-помощник `(запуск от администратора)` сейчас блокирован зависшим старым job'ом (`C:\ProgramData\<tool>Admin\job.running.ps1` от 25.12 19:20:55, установщик jl-toolchain; watcher его ждёт) — для этой задачи не понадобился, не трогал.


---

## 9. Скрипты и файлы (`tilta-nano2-patch\work\sony_ble_probe\`)

| Файл | Назначение |
|---|---|
| `01_scan.py` | пассивный скан BLE, дамп рекламы (JSON + stdout); `python 01_scan.py <сек> [out.json]` |
| `02_try_connect.py` | скан 6 с + прямая попытка `BleakClient("11:22:33:44:55:AA")` без записи |
| `03_win_cache_report.py` | разбор GATT-кэша Windows (`win_gatt_cache_parsed.json`, `win_cache_report.txt`) |
| `02b_dump_win_gatt_cache.ps1`, `win_gatt_cache_7087a7263c42.txt` | сырой дамп ветки реестра GATT-кэша |
| `04_make_gatt_md.py`, `win_gatt_cache_table.md` | таблица всех 111 характеристик для отчёта |
| `probe_lib.py` | общие функции (скан, лог, UUID) |
| `10_connect_dump.py` | live: скан → connect (без pair) → дамп сервисов/чтение READ/подписка NOTIFY (`--sub-all`) → disconnect |
| `11_cmd_test.py` | live: команды в `ff01` по частям `--part focus|shutter|zoom|probe|all`, `--sub-all`, лог нотификаций и состояние, в конце гарантированно стоп-запись |
| `12_reconnect_test.py` | live: 2 цикла connect(без pair)→`01 09`→`01 08`→disconnect→ожидание→повтор |
| `20_wait_and_run.py` | ждёт появления ZV-E1 в эфире (`--wait 420`), затем последовательно запускает 10 → 11 → 12 |
| `scan_result*.json`, `scan_output*.txt`, `try_connect_output.txt`, `connect_dump_stdout.txt` | логи сегодняшних проверок доступности |
| `wait_and_run.log`, `live_services_dump.txt`, `cmd_test_*.log`, `reconnect_test.log` | появятся после live-сессии |

Запуск live-сессии (когда камера включена):
```
cd "<PROJECT_ROOT>\tilta-nano2-patch\work\sony_ble_probe"
C:\Python315\python.exe 10_connect_dump.py --sub-all
C:\Python315\python.exe 11_cmd_test.py --part all --sub-all
C:\Python315\python.exe 12_reconnect_test.py --cycles 2 --do-write yes --gap 5
```
или одной командой: `C:\Python315\python.exe 20_wait_and_run.py --wait 420`.


---

## 10. Источники

- HANDOFF проекта (`tilta-nano2-patch\HANDOFF.md`, §7, §6) — прошлые live-тесты Sony BLE на этой ZV-E1.
- GATT-кэш Windows BthServ + PnP: `HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Bluetooth\Gatt\f48c50efafdc\7087a7263c42\Cache`, `HKLM\SYSTEM\CurrentControlSet\Enum\BTHLE\Dev_7087a7263c42`, `HKLM\SYSTEM\CurrentControlSet\Enum\BTHLEDEVICE\{...}_7087a7263c42`.
- `bleak` 3.1.0 (WinRT backend): `bleak\backends\winrt\client.py` (`pair()`, `_create_requester`, `connect()`).
- furble (gkoh/furble, master): `lib/furble/Sony.h`, `Sony.cpp`, `Camera.cpp`.
- alpharemote (Staacks/alpharemote, main): `camera/CameraBLE.kt`, `CameraAction.kt`, `CameraActionStep.kt`, `CameraState.kt` (со ссылками на coral/freemote и gregleeds.com).
- Nitepone/sony-camera-ble-remote-linux: `sony-ble-remote.sh`.
- huming2207/blemote: `src/misc/constants.ts`, `cameraComm.ts`; Basheertome/puckjs-sony-remote: `alpha-remote.js`.
- Доп. данные другой сессии (read-only реверс JJC RMT-P1BT / Yoctop YSG05S): зум-опкоды `02 6d 20`, `02 6c 00`, `02 6b 20`, `02 6a 00`.
