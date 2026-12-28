# pc_link: MVP (v3), сборка/деплой, тест с ПК, риски и дорожная карта

> **HISTORICAL DESIGN NOTE (01:46) — НЕ АКТУАЛЬНО (баннер 26.12, аудит 02_docs_audit):** это ранний план TCP-сервера 47600 с запуском только из OTA-окна (хук `0x406d7c0`). Итоговая реализация — UDP PCL1 47600 (`src/pc_link_udp.c`), запуск в v8/v9 из `0xa360 → pc_boot_hook` на старте (`README_pc_link.md`). Упоминаний «DHCP-резервация уже есть», «DNS работает», «роутер раздаёт v2/ver 250102» и путей `work\patch\update-ota-sony-v8.ufw` больше не актуальны: резервация не применена, lease/DNS не подтверждены, роутер откатан на оригинал 2.2.12 (манифесты `.off`), v1–v9 перенесены в `REJECTED\BAD_UWF\`; пульт восстановлен на v2, новые прошивки не собираются. Текст ниже — история.

> Дата: 2026-12-26 ~01:50 (локально), ветка `work\pc_link\`. Статус: **план + заготовки**; прошивка v3 ещё не собиралась (нет подтверждённых адресов lwIP/reset), на пульт ничего не ставилось. Чужие файлы не менялись.
> Внимание: параллельная ветка (zoom) в 01:44 уже выпустила `work\patch\update-ota-sony-v3.ufw` (blob 1630 Б, хук 30-мс таймера `0x46988` → `sony_zoom_tick`, новый defsym `orig_ui_timer_30ms`). Это **другой** образ. Наш файл именуем `work\pc_link\out\update-ota-pc-v3.ufw`; при сборке базовые шаги (1–4b) берём из актуального `apply_sony_patch.py`.

## 0. TL;DR

- **Идея v3:** TCP-сервер на пульте (порт **47600**, строковый протокол с JSON-ответами) поверх уже имеющегося lwIP 2.1.3. Запускается **только в OTA-окне**: патчим entry OTA-таска (`0x406d7c0`, imm32 `0x02070a60` → `pc_link_task_entry`), который создаёт задачу `pc_link` и передаёт управление оригиналу. В обычной работе пульта кода pc_link нет вообще (нулевой риск для штатного режима).
- **Задача `pc_link`:** ждёт `ctx[1970]==5` (Wi-Fi ready, как stock-таск `0x4070a60`), слушает `0.0.0.0:47600`, один клиент, nonblocking accept/recv, стек 4096 Б, prio 11, состояние — 12 байт поверх `sony_state.pad` (`0x042fab34`) + буферы на стеке; **никаких .bss/.data** (RAM-щель `0x042fab24..0x042fab40` занята `struct sony_state`).
- **Команды v3:** `PING`, `STATUS` (net/wstate/scan/conn/ready/ch/wh/nh/cam/pend/rec/conns/cmds/rc), `LOG [n]` (ring 32 события, в ответе до 12), `REC 0|1|T` (→ `sony_ble_rec`), `SCAN` (→ `sony_ble_touch`), `HELP`, `QUIT`, `PC STOP` (runtime-выключатель до ребута), `REBOOT` (если успеем подтвердить reset-функцию; иначе v3.1).
- **В v4:** Wi-Fi вне OTA-окна (keep-alive/on-demand), HTTP REST + WebSocket/лог-стрим, zoom (после подтверждения опкодов/рычага), конфиги в VM (флаг `pc_link_en`, порт), RAW BLE, UDP-объявление, ПК-утилита и автотесты Sony BLE.
- **Тест:** установка v3 (манифест ver ≥ 250103) → ребут → снова `FIRMWARE UPDATE` (тот же файл, ver +1) для открытия Wi-Fi-окна → на пульте «please reboot system» (цикл `os_time_dly(500)`, Wi-Fi остаётся поднят) → `pc_link_cli.py --host 192.0.2.229 --wait 240 --smoke [--camera]`. Откат: `deploy_ufw.ps1` с v2/оригиналом 2.2.12; аварийно — WL82 UBOOT.

## 1. Проверенные факты (основа решений)

| Факт | Где / доказательство |
|---|---|
| Текущее состояние роутера (25.12 22:40 UTC) | манифест `ver=250102`, `/www/2_2_12/update-ota.ufw` = 6 891 286 Б (= `update-ota-sony-v2.ufw`); `/tmp/ota_sony.pcap` 8 131 470 Б, tcpdump не запущен; в pcap: 22:30:56/22:31:05/22:31:06 `GET /t05/up/last_en.json`, 22:31:06 `GET /2_2_12/update-ota.ufw` (скачивание v2), хвост — ARP-запросы 192.0.2.122→192.0.2.229 без ответа (пульт в обычном режиме, Wi-Fi выкл.) |
| DHCP | lease `AA:BB:CC:DD:EE:01 → 192.0.2.229`, hostname **AC79NN**; `config host` в `uci show dhcp` НЕТ; пул 100–249 (`start=100 limit=150`), leasefile `/tmp/dhcp.leases`; `address=/tilta.app/192.0.2.1` на месте |
| Wi-Fi-таск OTA `0x4070a60` | ждёт `ctx[1970]==5` (`0x4070a86`), лог `"Network connection is successful!"` (`0x0EEC00`), **глушит LE**: `0x4070a9a client_disconnect(0)`, `0x4070aa6 0x403d672(0)`, `0x4070aac ble_client_module_enable(0)`; после `"download success."` → `"please reboot system."` (`0x4070eb6`) и вечный цикл `os_time_dly(500)` (`0x4070ebc..`) — Wi-Fi остаётся поднят до ребута |
| Точка входа OTA-таска | `0x406c6f4` (диалог UPGRADE; при `ctx[1970]!=5` — «NETWORK NOT CONNECTED») → callback `0x406d7e8` → `0x406d83a call 0x406d7ae` → создаёт задачу: `0x406d7c0: c4 ff 60 0a 07 02` (`r4 = 0x02070A60`), prio 10, stack `0x8000`, ROM `os_task_create`; **единственный вызов `0x406d7ae`** — других создателей `0x4070a60` в образе нет |
| ROM-функции | `os_task_create` = `0x03C0904A`, ABI этой прошивки: `(name, prio, stk_size, parm, entry, q_size)` → r0..r3 + [sp]/[sp+4] (подтверждено `0x4066426` tt_ble_task: prio 10 stack 1024; `0x40664e8` tt_cam_task: prio 10 stack 8192; `0x406d7d2`); `os_time_dly` = `0x03C07A7A`; тик ≈ 10 мс (30 тиков ≈ 300 мс) |
| Сеть в прошивке | lwIP 2.1.3 sockets (строки-якоря: `lwip_bind: invalid address` @call `0x04073bae`, `lwip_sendto: invalid address` @`0x040740ba`; функции в районе `0x02073xxx–0x020742xx`), `sock_api` (`sock_send` @`0x040a8dd8` → `0x04073f70`, `sock_set_quit` @`0x0409db20`, magic `0x1a2b3c4d`); константы SDK: AF_INET=2, SOCK_STREAM=1, SOL_SOCKET=0xfff, SO_REUSEADDR=0x4, F_SETFL=4, O_NONBLOCK=1, MSG_DONTWAIT=0x8 |
| «errno» lwIP (кандидат) | в `0x4073bb4` пишется 5 в `[0x042e9890+192]` = `0x042E9950` (похоже на errno; проверить, EAGAIN=11) |
| UDP-объявление пульта | при подъёме Wi-Fi пульт шлёт несколько датаграмм `"CONNECT OK"` (10 Б) на `255.255.255.255:10001` (pcap 22:30:31) — готовый хук для discovery в v4 (ПК просто слушает UDP 10001) |
| Состояние `sony_state` | 28 Б `0x042fab24..0x042fab40`: magic(4)+conn(2)+write(2)+notify(2)+connected/ready/pending/inited/cam_rec(5) = 15 Б + pad[13]. Свободно 12 Б `pad[1..12]` = `0x042fab34` (u16 выровнены) |
| Размеры/лимиты | v2 blob 1082 Б (decoded 0x6926d6, .ufw 6 891 286); запас до `0x6C0000` (27 пакетов) ≈ 186,5 КБ, лимит tt_fdisk `0x700000`; текущий sony-блоб (zoom-ветка) 1630 Б; наш тестовый smoke-блоб (заглушки адресов) 4744 Б → оценка .ufw 6 894 948 Б (запас 182 940 Б) |
| Тулчейн/сборка v3 (проверено) | `pc_link_fw.c` + актуальный `sony_ble_fw.c` компилируются и линкуются в один блоб (`build_fw_v3.py --todo-test-addr`), .bss/.data отсутствуют |

## 2. MVP v3: спецификация

### 2.1. Размещение и жизненный цикл

- **Патч точки входа (1 новое изменение в образе):** decoded `0x6D7C2` (4 Б imm32 внутри `0x406d7c0`) → XIP `pc_link_task_entry`. Всё остальное — из актуального `apply_sony_patch.py` (3 call-site хука `sony_key_event`, `client_conn_cfg` callbacks, match cfg «ZV-E1», UUID-таблица; таймер-хук зума, если `sony_zoom_tick` в syms).
- `pc_link_task_entry(void *arg)`: `pc_link_start()` (однократно `os_task_create("pc_link", 11, 4096, 0, pc_link_task, 0)`, флаг `PC->started`) → вызов оригинала `ota_task_orig(arg)` (`0x02070a60`). Если `os_task_create` вернул не 0 — `PC->enabled=0`, лог, оригинал всё равно работает.
- `pc_link_task`: локальный `struct pc_ctx` (~900 Б) на стеке (`rx[192]`, `tx[448]`, ring `32×[tag,a,b,c]`), без malloc и без глобальных переменных. Цикл: если `!PC->enabled` → сон 100 тиков; если `NET_STATE != 5` → закрыть listener, сон 50; иначе `lwip_socket/bind(INADDR_ANY:47600)/listen(1)` + `fcntl(F_SETFL, O_NONBLOCK)`; accept в неблокирующем режиме с `os_time_dly(2)`; при простое > ~60 с listener переоткрывается; при уходе `NET_STATE!=5` — закрыть и ждать.
- **Никаких блокирующих вызовов в ISR/колбэках/таймерах**: `sony_event_cb`/`sony_report_cb` только пишут `sony_state` (как в v2); сокеты и `sony_ble_rec/touch` из pc_link — только из задачи `pc_link` (не из pc_link-хуков в таймере).
- **Feature flag без пересборки:** `PC->enabled` (по умолчанию `PC_LINK_ENABLE_DEFAULT=1`; сборка `--pc-off` = 0) + команда `PC STOP` (закрывает сокеты, `enabled=0` до ребута). Плюс сама конструкция «старт только из OTA-таска» = в обычном режиме pc_link выключен. В v4 — флаг в VM (syscfg), читаемый при старте.

### 2.2. Протокол (v3)

TCP `192.0.2.229:47600`; запрос — одна строка ASCII ≤ 128 Б до `\n` (`\r\n` допустим), ответ — одна строка JSON + `\n`. Без шифрования/аутентификации (только LAN; в v4 — токен). Один клиент; 2-й ждёт/отбивается. Таймаут простоя 30 с.

| Команда | Действие | Ответ (пример) |
|---|---|---|
| `PING` | liveness | `{"ok":true,"r":"pong","v":3}` |
| `STATUS` | снимок состояния | `{"ok":true,"v":3,"stage":2,"en":1,"net":5,"wstate":64,"scan":1,"conn":1,"ready":1,"ch":1,"wh":45,"nh":42,"cam":0,"pend":0,"rec":0,"conns":1,"cmds":5,"rc":0}` |
| `LOG [n]` | хвост ring-журнала (n=1..12, по умолч. 8) | `{"ok":true,"n":3,"ev":[[4,47600,0,0],[5,1,0,0],[7,3,5,0]]}` |
| `REC 1｜0｜T` | `sony_ble_rec(down)`; без аргумента/T — toggle (`cam==1?0:1`) | `{"ok":true,"want":1,"rc":0,"pend":0,"ready":1,"cam":1}` (`rc=-1` = не готов, поставлен pending + запущен скан) |
| `SCAN` | `sony_ble_touch()` (scan→connect→ready) | `{"ok":true,"wstate":64,"scan":1,"ready":0}` |
| `PC STOP` | закрыть сокеты, `enabled=0` до ребута | `{"ok":true,"stopping":true}` |
| `REBOOT` | ответ → `os_time_dly(20)` → reset (если подтверждён) | `{"ok":true,"reboot":true}` |
| `HELP`, `QUIT` | список команд / закрыть соединение | `{"ok":true,...}` |
| неизвестная / длинная строка | `{"ok":false,"err":"unknown","cmd":"..."}` / `too_long` + закрытие | |

Коды событий ring (для `LOG`): 1 BOOT, 2 TASK_FAIL, 3 WAIT_NET, 4 LISTEN, 5 ACCEPT, 6 CLOSE, 7 CMD, 8 REC, 9 SCAN, 10 STOP, 11 ERR, 12 REBOOT, 13 NET_DOWN (14–18 зарезервированы под колбэки sony_ble в v4). `REC` не меняет `ctx[2183]` (штатная REC-цепочка пульта не дёргается).

### 2.3. Что в v3, что отложено

| В v3 (MVP) | Отложено (v3.1 / v4) |
|---|---|
| TCP-сервер + `PING/STATUS/LOG/REC/SCAN/HELP/QUIT/PC STOP` | HTTP REST (`GET /status`, `POST /rec`) + WebSocket/стрим логов, токен |
| `REBOOT` (если reset подтверждён; иначе v3.1) | RAW BLE write (для опытов с zoom), `ZOOM` (после проверки `sony_ble_zoom`/рычага) |
| Запуск только из OTA-окна (хук `0x406d7c0`) | Wi-Fi вне OTA: keep-alive/on-demand, boot-hook `0x400a4d2`, VM-флаг/порт, пункт меню |
| Runtime-флаг `PC STOP`, bake-флаг `PC_LINK_ENABLE_DEFAULT` | Сохранение настроек в VM (syscfg), `SONY DISCONNECT`, синхронизация UI/`ctx[2183]` |
| pc_link-события в ring (sony_ble — только printf) | Единый лог: хуки из `sony_event_cb/report_cb/key_event` в ring, streaming |
| — | Discovery: прослушивание UDP 10001 (`CONNECT OK`), mDNS/`AC79NN.lan` |

### 2.4. Символы: что подтверждено, что найти в Task 0

| Символ (defsym) | Адрес | Статус |
|---|---|---|
| `printf` | `0x02001a08` | подтверждён (v2) |
| `client_operation_send`, `bt_ble_scan_enable`, `ble_client_module_enable`, `get_ble_work_state`, `key_event_handler`, `orig_ui_timer_30ms` | `0x02002db2`, `0x02002e46`, `0x0203d748`, `0x02002e3a`, `0x020489a2`, `0x0204a8a2` | подтверждены (v2/zoom) |
| `os_task_create` | `0x03C0904A` | подтверждён (дизасм 3 вызовов) |
| `os_time_dly` | `0x03C07A7A` | подтверждён |
| `ota_task_orig` | `0x02070A60` | подтверждён (`0x406d7c0`) |
| `lwip_socket`, `lwip_bind`, `lwip_listen`, `lwip_accept`, `lwip_recv`, `lwip_send`, `lwip_close`, `lwip_fcntl` | TODO | **не подтверждены**: якоря — `lwip_bind: invalid address` (`0x4073bae`), `lwip_sendto: invalid address` (`0x40740ba`), `sock_api`-обёртки (`0x040a8dd8` → `0x04073f70`, `0x0409db20`); искать по сигнатурам/sockets.c, проверить `errno` (`0x042E9950`?, EAGAIN=11) |
| `pc_reboot` | TODO | искать обработчик `SYSTEM REBOOT`/`HANDWHEEL REBOOT` или блок `tt_system_reset` (`0x4046d28`: `r0=160,r1=4,r2=1,r3=1; call 0x03c01056`); если не подтверждён — `REBOOT` в v3.1 |

## 3. Сборка и деплой v3

### 3.1. Блоб: `build_fw_v3.py` (заготовка в `work\pc_link\`)
1. Заполнить TODO в `DEFSYMS_V3` (lwIP ×8, `pc_reboot`). `--todo-test-addr 0x02001a08` — только smoke-тест компиляции/линковки (уже проходит: блоб 4744 Б, .bss/.data нет).
2. Скрипт копирует `work\sony_ble\sony_ble_fw.c` (актуальный, с zoom) и `work\pc_link\src\pc_link_fw.c` в `<WORK_DIR>\pc_link_build\`, компилирует `clang -target pi32v2 -mcpu=r3 -Oz -mllvm -pi32v2-large-program=true -ffreestanding -fno-builtin -fno-stack-protector -w` в два `.o`, линкует `pi32v2-ld -T fw_v3.ld --defsym ... sony_ble_fw.o pc_link_fw.o` (база `0x0269229C`, ENTRY `sony_key_event`; sony-объект первым → адреса `sony_*` как в его сборке). Проверки: нет символов типов b/B/d/D/g/G/s/S/C; есть `pc_link_task_entry/start/task` + `sony_*`; размер ≤ лимита. Выход: `out\fw_v3.bin`, `out\fw_v3_syms.json`. `--pc-off` = `-DPC_LINK_ENABLE_DEFAULT=0`.
3. Опционально v3.1: включить в блоб «сырой» `pc_link_fw.c` версии с RAW/логами sony.

### 3.2. Патчер: `apply_pc_link_patch.py` (следующий шаг, по образцу `apply_sony_patch.py`)
- Шаги 1–4b — как в актуальном `apply_sony_patch.py` (call sites, `client_conn_cfg`, match cfg, UUID, таймер зума если `sony_zoom_tick` в syms).
- **Шаг 4c (новый):** `assert dec[0x6D7C0:0x6D7C6] == c4 ff 60 0a 07 02`; `pack_into('<I', dec, 0x6D7C2, syms['pc_link_task_entry'])`; проверить, что адрес внутри `[0x0269229C, 0x0269229C+len(blob))`.
- **Шаг 5:** `dec = orig_dec + b'\x00' + blob` (blob @ decoded `0x69229C`, XIP `0x0269229C`).
- **Упаковка:** `python work\ufw_tool.py pack out\decoded_pc_v3.bin -o out\update-ota-pc-v3.ufw --template tilta-nano2-ota\update-ota-2.2.12.ufw --allow-resize`; затем `ufw_tool.py info out\update-ota-pc-v3.ufw` → обязательны `Итог заголовка .ufw: OK` и `Итог внутренних CRC16: OK` (внутренние CRC `app.bin`/`app_area_head` ufw_tool пересчитывает сам — проверено на v2; `ui_res` не меняется при normal-варианте).
- Ожидаемо: decoded len = `0x6926ca + len(blob)` (v2 0x6d6 → +4744 ≈ 0x693534), .ufw ≈ 6,895,0xx Б (< 0x6C0000). Выходы только в `work\pc_link\out\` (не трогаем `work\patch\`).

### 3.3. Деплой на роутер и установка
1. Проверить текущий манифест: `ssh -i <key> root@192.0.2.1 'cat /www/t05/up/last_en.json'` (сейчас `ver=250102`). Деплоить с версией **250103** (или следующим свободным номером; если zoom-ветка уже заняла 250103 — взять 250104+):
   `powershell -NoProfile -ExecutionPolicy Bypass -File "$env:TEMP\<tool>\ota_stage\deploy_ufw.ps1" -UfwPath "<...>\work\pc_link\out\update-ota-pc-v3.ufw" -Version "250103"`
   (скрипт сам кладёт манифест в `last_en/last/last_factory.json` и файл в `/www/2_2_12/update-ota.ufw`, печатает manifest/Content-Length/DNS; копия скрипта — `work\pc_link\tools\deploy_ufw.ps1`).
2. Захват: скопировать `start_cap.sh` на роутер (`scp -O ... root@192.0.2.1:/tmp/start_cap.sh`) и запустить `ssh ... 'sh /tmp/start_cap.sh'` (tcpdump на br-lan, фильтр `ether host AA:BB:CC:DD:EE:01 or port 80/53`; pcap `/tmp/ota_sony.pcap`).
3. На пульте: `SYSTEM → FIRMWARE UPDATE`, подтвердить (Worldwide). В pcap: DHCP/DNS → `GET /t05/up/last_en.json` → `GET /2_2_12/update-ota.ufw` (полные ~6,895 МБ, 3–4 мин) → на пульте «please reboot system».
4. **Два шага (важно):** в первом окне работает ещё старый код (v2/zoom) — pc_link-хука в нём нет. Перезагрузить пульт → теперь исполняется v3. Убедиться, что штатная работа жива (REC кнопкой и т.п.).
5. **Открыть окно для теста pc_link:** задеплоить тот же v3-файл с версией на 1 больше (250104), на пульте снова `FIRMWARE UPDATE → подтвердить`: пульт поднимет Wi-Fi, `ctx[1970]=5`, OTA-таск создастся → наш entry-хук стартует `pc_link` → порт 47600 слушается. Пока идёт загрузка/после «please reboot system» Wi-Fi поднят (не ребутить до конца тестов). REC-тесты — только после окончания загрузки (не мешать записи флеша).

### 3.4. Откат
- Пульт жив: `deploy_ufw.ps1 -UfwPath work\patch\update-ota-sony-v2.ufw -Version 250102` (или выше) либо оригинал `tilta-nano2-ota\update-ota-2.2.12.ufw` (ver `2.2.12`) → на пульте `FIRMWARE UPDATE`.
- Пульт завис/не грузится: WL82 UBOOT (замыкание pin2 DO – pin4 GND при подаче питания), `tools\jieli-ac79-eink-reader-main\`, `kagaimiq/jl-uboot-tool`; оригинальный decoded/.ufw сохранены. Полный отказ от перехвата: `/root/tilta-ota/revert.sh` на роутере.

## 4. План тестирования с ПК

### 4.1. DHCP-резервация (OpenWrt dnsmasq)
Готовый идемпотентный скрипт: `work\pc_link\tools\router_dhcp_reserve.sh` (бэкап `/etc/config/dhcp` → `/root/tilta-ota/dhcp.backup.before-pclink`; `uci set dhcp.tilta_handwheel=host` c `name=tilta-handwheel`, `mac=AA:BB:CC:DD:EE:01`, `ip=192.0.2.229`; `uci commit dhcp`; `/etc/init.d/dnsmasq restart`; проверки; DNS-перехват `tilta.app` не трогает). Запуск:
```
scp -O -i $key work\pc_link\tools\router_dhcp_reserve.sh root@192.0.2.1:/tmp/
ssh -i $key root@192.0.2.1 'sh /tmp/router_dhcp_reserve.sh'
```
Сейчас на роутере резервации ещё нет (только lease). После включения: `uci show dhcp.tilta_handwheel`; IP `.229` вне динамического пула не выводится (dnsmasq исключает dhcp-host из раздачи).

### 4.2. Как узнать IP пульта, когда Wi-Fi поднят
- Lease: `ssh ... 'awk "$2==\"AA:BB:CC:DD:EE:01\"{print \$3}" /tmp/dhcp.leases'` → `192.0.2.229`.
- ARP/neigh на роутере: `ip neigh | grep -i AA:BB:CC` (`REACHABLE/DELAY` = в сети, `STALE/FAILED` = нет).
- DNS: `Resolve-DnsName tilta-handwheel.lan -Server 192.0.2.1` (или `AC79NN.lan`).
- Пассивно: слушать UDP 10001 на ПК — пульт при подъёме Wi-Fi шлёт `CONNECT OK` на broadcast (видно в pcap; полезно для v4).
- На ПК: `arp -a | findstr 10-21-ec`; ICMP не показатель (в обычном режиме не отвечает).

### 4.3. Проверка порта и smoke-тест
- Порт (без ожидания): `Test-NetConnection 192.0.2.229 -Port 47600 -InformationLevel Quiet` (или `python work\pc_link\tools\pc_link_cli.py --host 192.0.2.229 --wait 240 ping`).
- Клиент: `work\pc_link\tools\pc_link_cli.py` (stdlib, проверен на mock-сервере): `ping`, `status`, `log 8`, `rec 1`, `--script "PING;STATUS;LOG 8"`, `--smoke [--camera]`.

| Шаг | Команда | Успех | Провал |
|---|---|---|---|
| 1 | `--wait 240 ping` | `{"ok":true,"r":"pong","v":3}`, TCP-соединение за <1 с | connect refused/timeout всё окно; пульт не поднял Wi-Fi |
| 2 | `status` | `ok:1`, `net:5`, поля `v,wstate,scan,conn,ready,ch,wh,nh,cam,pend,rec` присутствуют | нет ответа/мусор/пульт перезагрузился |
| 3 | `log 8` | непустой ring (BOOT/LISTEN/ACCEPT/CMD) | пусто/ошибка |
| 4 (без камеры) | `ping→status→log→status` ×10, отключения/переподключения, мусорные строки >128 Б, обрыв на середине строки | сервер не падает, `too_long`/`unknown`, после обрыва снова accept | зависание задачи/ребут/порт закрыт |
| 5 (с камерой ZV-E1, BLE On/Remote Ctrl On/pairing) | `--smoke --camera`: `SCAN` → `ready=1` (до 20 с); `REC 1` → `cam=1` (до 20 с) и запись на камере; `REC 0` → `cam=0` | `ready=1`, `wh!=0`, `cam` меняется 0→1→0, камера пишет/стоп | `ready!=1` (LE не поднялся при Wi-Fi/нет камеры), `cam` не меняется |
| 6 | `reboot` (в конце) | ответ `{"ok":true,"reboot":true}`, пульт ребутится, Wi-Fi off, порт 47600 закрыт | пульт не перезагрузился |

Дополнительно: `REC 1` физической кнопкой не проверять во время загрузки OTA; после тестов — ребут и проверка штатного REC кнопкой (v3 не должен ломать v2/zoom-функции). Ожидаемый нюанс: при подъёме Wi-Fi stock-таск вызывает `ble_client_module_enable(0)`, поэтому `SCAN`/`REC` должны заново включить LE через `sony_ble_touch()`; если `ready` не достигается — см. риск R1.

## 5. Риски и меры

| # | Риск | Мера / проверка |
|---|---|---|
| R1 | **Wi-Fi-таск глушит LE** (`0x4070aac` → `ble_client_module_enable(0)`); `REC`/`SCAN` по pc_link не работают, пока Wi-Fi поднят | `sony_ble_rec`/`sony_ble_touch` уже вызывают `ble_client_module_enable(1)`; проверить в шаге 5. Если LE не поднимается при Wi-Fi: v3.1 — в хуке после `0x4070aac` (или вместо него) с feature-флагом вызывать `sony_ble_touch()`, либо не давать выключать LE при `PC->enabled`; запасной вариант — тест `REC` не через Wi-Fi-окно, а после отключения Wi-Fi (v4) |
| R2 | **Heap/сокеты**: задача 4 КБ + `pc_ctx` 0.9 КБ на стеке, 1 listener + 1 client сокет, pbuf'ы lwIP | без malloc в цикле; 1 клиент; закрывать сокеты при простое 30 с/уходе `NET_STATE!=5`; проверять NULL/ошибки `os_task_create/socket/bind`; при ошибке — лог и сон 1–2 с (не крутить busy-loop) |
| R3 | **Зависание/креш в сетевом коде** | код только в отдельной задаче (prio 11), stock-таски и OTA-таск не ждут pc_link; nonblocking accept/recv + `os_time_dly(2)`, ограниченные буферы (192/448), проверка длины строки; `pc_link` не запускается вне OTA-окна; `PC STOP` как runtime-выключатель; при реальном зависании — ребут пульта/UBOOT |
| R4 | **OTA/Wi-Fi-конфликт**: наш сервер мешает загрузке OTA или наоборот | свой порт 47600 (не 80), не трогаем `ctx[1970]` и HTTP-клиент; REC-тесты — после `download success`; если OTA-загрузка стала сбоить — `PC STOP`/не подключаться с ПК до конца загрузки |
| R5 | **Ошибка в адресах (lwIP/reset)**: неверный defsym → вызов мусора при `PING`/`REBOOT` | Task 0: подтвердить каждый адрес по дизасму (сигнатуры, строки-якоря, вызовы из `sock_api`) до сборки; `REBOOT` — только после подтверждения; первый образ собрать с `PC_LINK_ENABLE_DEFAULT=0`? нет — тогда не проверить; вместо этого первый тест без камеры и без `REBOOT`, `PC STOP` в резерве |
| R6 | **Кирпич/загрузка**: патч в OTA-таске может сказаться на загрузке | v3 не трогает boot/VM/PRCT, только хвост `app_core` + 4 Б imm32 в `0x6d7c2` + штатные хуки sony; прошивка v2 уже проверена; recovery: OTA (оригинал 2.2.12) или UBOOT pin2–pin4 |
| R7 | **Тестовое окно только в OTA**: Wi-Fi поднимается лишь при `FIRMWARE UPDATE`; в обычном режиме пульт недоступен | двухшаговая процедура §3.3 (установка → ребут → повторный `FIRMWARE UPDATE` с ver+1); в v4 — keep-alive/on-demand Wi-Fi и VM-флаг |
| R8 | **Параллельная ветка zoom** (`update-ota-sony-v3.ufw`, `sony_ble_fw.c` меняется) | не смешивать файлы: наш билд в `work\pc_link\out\*`; перед сборкой брать актуальные `sony_ble_fw.c`/шаги 1–4b и добавлять только хук `0x6d7c2`; проверить сочетание `sony_zoom_tick` (авто-скан по 30-мс таймеру) с Wi-Fi-окном и pc_link |

## 6. Дорожная карта и таймлайн

| Этап | Содержание | Оценка |
|---|---|---|
| **T0. Подготовка** | подтвердить, что v2 (или zoom-v3) реально работает на пульте; резервация DHCP (скрипт готов); Task 0 — адреса lwIP ×8 + `errno` + `pc_reboot` (дизасм/сигнатуры, чек-лист §2.4) | 1.5–3 ч |
| **T1. Код v3** | дописать `pc_link_fw.c` под реальные адреса, `apply_pc_link_patch.py`, реальная сборка блоба + `.ufw`, `ufw_tool info` OK, diff decoded (только ожидаемые байты) | 2–4 ч |
| **T2. Установка** | `deploy_ufw.ps1 -Version 250103` (+ запасной номер), `start_cap.sh`, `FIRMWARE UPDATE`, pcap-контроль, ребут; проверка штатной работы | 0.5–1 ч + участие пользователя |
| **T3. Тест MVP** | повторное окно (ver 250104), `pc_link_cli.py --smoke` без камеры и с камерой, негативные тесты, `REBOOT`; фиксация результатов в `work\pc_link\test_log.md`; при провале — откат на v2 | 1–2 ч + участие пользователя |
| **v3.1** | исправления по T3; RAW BLE (для zoom-опытов), `REBOOT` если не успели, sony_ble-события в ring, `PC_LINK_ENABLE_DEFAULT=0` сборка | 1–3 ч |
| **v4** | Wi-Fi вне OTA (keep-alive/on-demand + boot-hook `0x400a4d2`/меню), VM-флаг и порт, HTTP REST + WebSocket/лог-стрим, токен, zoom (`sony_ble_zoom` + рычаг из `zoom_lever_path.md`), UDP-discovery :10001, синхронизация UI/`ctx[2183]`, объединение с zoom-веткой в один образ | 1–2 дня |
| **v5. ПК-утилита** | Python-утилита (CLI/TUI/GUI): подключение по discovery/DNS, мониторинг (STATUS/лог-стрим), REC/зум, автотесты Sony BLE (scan→ready→REC→ff02→стоп), помощник OTA (build→deploy→окно→smoke→откат), отчётность | 2–3 дня |

**Критерий готовности MVP v3:** на пульте с v3 в OTA-окне с ПК стабильно проходят `PING/STATUS/LOG`, `SCAN` даёт `ready=1`, `REC 1/0` переключает запись ZV-E1 с подтверждением `cam_rec` по `ff02`; мусорные входные данные и обрывы не роняют пульт; после ребута штатный режим и кнопка REC не изменены; откат на v2/оригинал проверен.

## 7. Файлы ветки `work\pc_link\`
- `mvp_roadmap.md` — этот документ.
- `src\pc_link_fw.c` — черновик прошивочного модуля v3 (компилируется/линкуется в smoke-режиме; адреса lwIP/reset — TODO).
- `build_fw_v3.py` — сборка объединённого блоба (заготовка; проверена с `--todo-test-addr`).
- `tools\pc_link_cli.py` — рабочий ПК-клиент и smoke-тест (stdlib; протестирован на mock-сервере).
- `tools\router_dhcp_reserve.sh` — идемпотентная DHCP-резервация на OpenWrt.
- `tools\deploy_ufw.ps1`, `tools\start_cap.sh` — копии рабочих скриптов из `%TEMP%\<tool>\ota_stage\` и `<WORK_DIR>\` (для сохранности).
- `dis_range.py` — мелкий помощник (вырезка диапазона дизасма из `%TEMP%\<tool>\accel\app_dis_utf8.txt`).
- Примечание: во время работы в `work\pc_link\` параллельно появились файлы другого процесса (`pc_client.py`, `elfdis.py`, `map_*.txt`, `d_*.txt`, `_t*.py` и т.п.) — они не мои, не изменялись и не удалялись; перед следующей итерацией сверить с ними находки по адресам lwIP/сокетов (Task 0).
