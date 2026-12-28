# pc_link — протокол и интерфейс ПК ↔ Tilta Nucleus Nano II (Hand Wheel-M, AC79NN/WL82) по Wi-Fi/LAN

> Дата: 2026-12-26. Ветка «прямая связь пульта с ПК по Wi-Fi/LAN» (поверх прошивки 2.2.12 + патч `sony_ble`).
> Файлы ветки: `work/pc_link/protocol_design.md` (этот документ), `work/pc_link/pc_client.py` (клиент + встроенный симулятор пульта `sim-server` для тестов без железа).
> Все адреса: `off` — смещение в `decoded-*.bin`; `XIP = 0x02000000 + off` (адрес исполнения/указателей); `VA (0x04xxxxxx) = 0x04000000 + off` (листинг `w_app.elf`). `ctx = 0x042e9890`.
>
> **HISTORICAL DESIGN NOTE (01:48) — НЕ АКТУАЛЬНО (баннер 26.12, аудит 02_docs_audit):** это раннее ТЗ (TCP «pclink v1» на порту 2323, хук OTA-entry `0x406d7c2`, NOP трёх Wi-Fi LE-off вызовов `0x70a9a/aa6/aac`, NOP UI `0x4ad18`, резерв heap через `sbrk`, старые zoom-опкоды `0x6a–0x6d`, «ICMP не отвечает», «LE гасится только OTA-таском / `sony_ble_touch` перезапустит скан по REC»). Реализовано иначе: **UDP PCL1 47600** (`pc_link_udp.c`, unicast-ответы на 192.0.2.122:47601), запуск в v8/v9 из `0xa360 → pc_boot_hook`; NOP'ы Wi-Fi/UI (`0x4ad18`) и `0x3fbb6` в v8/v9 **не используются**, heap не резервировался; `0x6a–0x6d` — спорный кандидат (в alpharemote фокус), зум визуально не проверен; ICMP отвечает (STATUS:26); скан по REC в v7+ не вызывается. Канон: `README_pc_link.md` + `STATUS.md`. Текст ниже сохранён как история.

---

## 0. TL;DR (рекомендация)

- **Основной транспорт — (а) простой TCP-сервер на пульте, line-based текстовый протокол «pclink v1», порт 2323/tcp.** Команды в стиле человекочитаемой оболочки (гибрид с (г)): `status`, `log [n] | log follow on`, `rec [toggle|start|stop]`, `sony scan|connect|disconnect`, `zoom in|out down|up`, `raw ble <hex>`, `mem`, `config`, `reboot`, `ping`. Ответы: `OK ...` / `| данные` / `ERR <код> <текст>`; асинхронные события — строки `! log ...`, `! sony ...`, `! wifi ...`, `! hb ...` в том же сокете (после подписки `events on` / `log follow on`). Опционально UDP 2323 для обнаружения (`PCLINK? 1` → `PCLINK! 1 ip=...`).
- **Резерв — (б) HTTP/1.1 JSON на том же порту 2323** (мультиплексирование по первым байтам: `GET `/`POST `/`HEAD ` → минимальный HTTP-обработчик; иначе line-протокол), либо **SSH-туннель через OpenWrt** (`ssh -L 2323:192.0.2.229:2323 root@192.0.2.1`) для шифрования/доступа извне LAN. Отдельный HTTP-сервер/WebSocket-сервер в образ не тянем (см. §2).
- **ПК узнаёт адрес пульта** по цепочке: явный `-H` → env `PCLINK_HOST` → кэш `%LOCALAPPDATA%\pclink\host.txt` → DNS `AC79NN.lan` ~~(уже работает: DHCP-hostname пульта `AC79NN`, dnsmasq OpenWrt отдаёт `AC79NN.lan = 192.0.2.229`)~~ — **ИСПРАВЛЕНО 26.12 (аудит):** на момент проверки `nslookup AC79NN.lan 127.0.0.1` → NXDOMAIN, записи пульта в `/tmp/dhcp.leases` нет, ARP 192.0.2.229 неполный; резервация на роутере не применена. → UDP-broadcast → ARP по MAC `AA:BB:CC:DD:EE:01` → скан подсети `/24` (TCP 2323 + `ping`). Рекомендуется закрепить DHCP-резервацию на OpenWrt (сейчас её нет, lease динамический).
- **Логи без UART**: кольцевой буфер в SDRAM (malloc, 4–8 КБ), наполняется перехватом единственной точки слива логгера — `log_output_end` XIP `0x020012e4` (через неё идут `printf`, `puts`, `putchar`, `log_print` всего образа) через 6-байтный трамплин; плюс свой макрос `PC_LOG`. Читается командами `log [n]` и `log follow on`.
- **Пререквизиты на пульте** (проверить/сделать при реализации): Wi-Fi STA должен быть поднят и держаться в обычном режиме (штатный `wifi_demo_task`, состояние `ctx[1970] == 5`); при Wi-Fi-OTA задача `0x4070a60` выключает LE-клиент (`0x4070aac` → `ble_client_module_enable(0)`) — для одновременной работы pc_link + Sony BLE этот вызов нужно нейтрализовать (NOP/трамплин).
- **Клиент** `pc_client.py` (stdlib only, Windows): `status`, `log [-f] [-n N]`, `watch`, `rec [toggle|start|stop] [--wait]`, `scan` / `connect` / `disconnect`, `zoom in|out [down|up|pulse]`, `reboot [--yes] [--wait]`, `raw ble <hex>`, `mem`, `config`, `discover`, `ping`, `shell`, `sim-server` (тестовый симулятор протокола). Автопоиск, переподключение с backoff, keepalive (ping при простое > 15 с), `--json`.

---

## 1. Вводные: платформа, что уже есть в образе, ограничения

| Параметр | Факт (откуда) |
|---|---|
| SoC / прошивка | JieLi AC79NN (WL82), образ 2.2.12 + наш блоб `sony_ble` в хвосте (XIP `0x0269229c`, 1070 Б; decoded len `0x6926d6`) |
| Бюджет кода | `.ufw` v2 = `0x692716` (6 891 286 Б); лимит контейнера 27×`0x40000` = `0x6C0000` → **запас 186 602 Б**; лимит `tt_fdisk` `0x700000` → 448 746 Б. Практически: наш модуль `pc_link.c` ~2.5–4 КБ `.text+.rodata` |
| SDRAM / куча | BSS до `0x042fab24`, щель `0x042fab24..0x042fab40` (28 Б, занята `struct sony_state`), `HEAP_BEGIN = 0x042fab40`; по коду инициализации (`0x400888e`, печать `HEAP_SIZE = %d`) куча `0x042fab40..0x04800100` ≈ **5.26 МБ** → `malloc` 4–8 КБ под кольцо лога и состояние — ок |
| Сеть в образе | lwIP 2.1.3 (`sockets.c`, netconn, core — строки `lwip_*`, `netconn_*` в образе); обёртки `sock_api` (`%s hdl err` @0x529f74, имена `sock_send/sock_connect/sock_recvfrom/sock_select/sock_unreg/sock_would_block/...`); WebSocket-клиент (RCP) и HTTP-клиент (`httpin`, `net_fopen`) уже используются приложением |
| Параметры lwIP (`lwipopts.h`) | `LWIP_SOCKET=1`, `MEMP_NUM_TCP_PCB=20`, `MEMP_NUM_TCP_PCB_LISTEN=16`, `MEMP_NUM_UDP_PCB=16`, `NETIF_MTU=1240` → `TCP_MSS=1200`, `TCP_SND_BUF = TCP_WND = 32*TCP_MSS` (~38 КБ на PCB, динамически), `TCP_DEFAULT_LISTEN_BACKLOG=0xff`, `SO_REUSE=1`, `LWIP_SO_RCVTIMEO/SNDTIMEO=1` |
| SDK-обёртки сокетов (`sock_api.h`) | `sock_reg(AF_INET, SOCK_STREAM, 0, cb, priv)` → `void *hdl`; `sock_bind`, `sock_listen`, `sock_accept`, `sock_recv`, `sock_send`, `sock_unreg`, `sock_set_recv_timeout/send_timeout`, `sock_recv_timeout()` (отличить таймаут от ошибки), `sock_get_error`, `sock_fcntl(O_NONBLOCK)`, `sock_select`, `sock_set_reuseaddr`, `socket_set_keepalive`; таймауты по умолчанию: send/recv 100 мс, connect 15 с |
| Задачи/таймеры | `thread_fork(name, prio, stack, q, &pid, fn, arg)`; `os_time_dly(ticks)` (тик ~10 мс); таймеры приложения `0x4007348(cb_xip, ticks, arg)` |
| Wi-Fi | STA; штатный поток `wifi_demo_task` создаётся в `0x407491a` (prio 10, стек 4096, entry XIP `0x020749fe`); признак «STA connected/DHCP ok» в приложении — **`ctx[1970]` = `0x042eb758` == 5** (также `wifi_get_sta_connect_state() == WIFI_STA_NETWORK_STACK_DHCP_SUCC`); IP: `lwip_get_netif_info(1, &netif_info)` (SDK, как в `demo_wifi/wifi_demo_task.c`) |
| Конфликт Wi-Fi ↔ Sony BLE | OTA-задача `0x4070a60` (стартует из `0x406d7c0`) после `"Network connection is successful!"` делает `client_disconnect(0)` (`0x4070a9a`) и `ble_client_module_enable(0)` (`0x4070aac`) → LE-клиент выключается. Для pc_link + Sony BLE: на `0x4070aac` не глушить LE (или переинициализировать после) |
| ICMP | Пульт не отвечает на ping (HANDOFF §5.2) → обнаружение только TCP/ARP/DNS/UDP |
| Лог | `printf` XIP `0x02001a08`, `puts` `0x02001b7c`, `putchar` `0x02001576`; все они сводятся к `log_output_end` XIP **`0x020012e4`** (см. §4.2) |
| VM/config | `syscfg_read(u16 id, buf, len)` / `syscfg_write(u16 id, buf, len)` (SDK `syscfg_id.h`); bond BLE — id 82 (`0x4003460/0x400351e`), Wi-Fi VM, и т.д. — чужие id не трогать |
| Перезагрузка | `system_reset()` (→ `CORE_SYSTEM_RESET`) / `cpu_reset()` (→ `P33_SYSTEM_RESET`) из SDK `cpu.h`; в приложении есть свои пункты «SYSTEM REBOOT» (`0x52a627`) / «HANDWHEEL REBOOT» (`0x52b090`) |
| Сеть (факты с OpenWrt, 26.12) | ~~lease: `AA:BB:CC:DD:EE:01 192.0.2.229 AC79NN` (`/tmp/dhcp.leases`); `ip neigh`: `192.0.2.229 ... lladdr AA:BB:CC:DD:EE:01 ... STALE`; … `nslookup AC79NN.lan` → **192.0.2.229**~~ — **УСТАРЕЛО/ИСПРАВЛЕНО 26.12 (аудит 16:33):** в `/tmp/dhcp.leases` записи пульта нет, ARP 192.0.2.229 flags `0x0` (неполный), `nslookup AC79NN.lan 127.0.0.1` → NXDOMAIN; статического `config host` для MAC `AA:BB:CC:DD:EE:01` в `/etc/config/dhcp` **нет** (только `address='/tilta.app/192.0.2.1'`); `router_dhcp_reserve.sh` не применялся. Роутер 26.12 13:46 откатан: `/www/2_2_12/update-ota.ufw` = оригинал 2.2.12, манифесты `.off`. |

---

## 2. Сравнение вариантов транспорта

| Критерий | (а) TCP line-based | (б) HTTP/1.1 JSON REST | (в) WebSocket | (г) telnet-оболочка | (д) SSH через роутер |
|---|---|---|---|---|---|
| Что нужно на пульте | 1 задача + listening socket + ≤2 клиентских сокета; парсер строк ~150 строк C; **0 внешних библиотек** (`sock_api`/lwIP уже в образе) | HTTP-парсер запроса/заголовков, роутинг, сборка JSON, Content-Length/chunked, для событий — SSE/chunked или polling; `cJSON` в образе есть (RCP), но HTTP-сервер — нет | handshake + фрейминг + маскирование + ping/pong/close; серверной части WebSocket в образе нет (в SDK `websocket.a` 187 КБ — клиент, пример `network_protocols/websocket` — клиент); `http_server.a` 59.8 КБ + пример `http_server/main.c` 630 КБ (встроенные страницы) | то же, что (а) + обработка IAC (0xFF …) telnet-клиентов; по сути (а) с «человеческим» синтаксисом | sshd на пульте невозможен (нет sshd; mbedtls/крипто ~100 КБ и недели работы). Только как прокси/туннель на роутере поверх (а) |
| Размер кода (оценка) | **~2.5–4 КБ** (+ sony_ble 1.1 КБ) | ~4–6 КБ + риск | ~6–10 КБ + lib | ~= (а) | 0 на пульте |
| RAM/сокеты | 2 TCP (+1 UDP) PCB из 20; буферы ~288 Б/клиент + стек задачи 1.5–2 КБ + кольцо 4–8 КБ | больше (заголовки, JSON) | больше (фреймы, буферы) | как (а) | 0 |
| Асинхронные события (лог/статус) | естественно: строки `! log …`/`! sony …` в том же или втором соединении | неудобно: SSE/chunked/long-poll | естественно (push-фреймы), но ценой сложности | естественно (просто печатать) | прозрачно |
| Отладка без UART | **`log follow on` + CLI/`nc`/`pc_client.py`** — основной канал | `curl`/браузер; лог-стрим неудобен | нужен ws-клиент | `nc`/PuTTY — удобно человеку | +шифрование |
| Человеко-читаемость | высокая (команды-слова, `key=value`) | средне (JSON) | низкая | высокая | высокая |
| Инструменты на ПК | `pc_client.py`, `nc`, `telnet`, PuTTY | `curl`, браузер, любые языки | ws-клиент | `nc`/PuTTY | ssh |
| Безопасность | plaintext; опциональный токен (`auth`); LAN доверенная | то же (+можно Basic/Bearer) | то же | то же | шифрование + ключ, доступ извне |
| Расширяемость | новая команда = `if (!strcmp(verb,...))` | новый маршрут | новый тип сообщения | новая команда | — |
| Риск/отладка | **минимальный**: один линейный цикл, всё видно в `log follow` | средний | высокий | низкий | зависит от роутера |

**Вывод.**
1. **Основной: (а)+(г) — «pclink v1»: line-based TCP на порту 2323 с человекочитаемыми командами.** Минимальный код, нулевые новые зависимости, один поток, лог-поток и события в том же канале, легко тестируется `nc` и `pc_client.py`. «Оболочка» (г) получается сама собой: те же команды набираются в `pc_client.py shell` или `nc 192.0.2.229 2323` (без telnet-согласований; IAC-байты `0xFF` от telnet-клиентов отбрасываются/игнорируются).
2. **Резерв: (б) HTTP/1.1 JSON** — тем же сервером на том же порту 2323: если первые байты строки `GET `, `POST `, `HEAD ` или `PUT ` — обрабатываем как минимальный HTTP (`GET /status`, `POST /rec?action=start`, `GET /log?n=50`, `POST /config`, `POST /reboot`, ответы `application/json`); иначе — line-протокол. Стоимость «резерва» в одном сервере: ~0.5–1 КБ кода (разбор первой строки, `snprintf` JSON, `Connection: close`), отдельный «боевой» HTTP-сервер не нужен. Практическая польза: `curl http://192.0.2.229:2323/status`, отладка из браузера, интеграция без Python. Если резерв не нужен — не реализовывать (спецификация резерва в §3.10).
3. **(в) WebSocket — не берём**: серверной части в образе нет, экономия кода/трафика не критична (сообщения ≤ 400 Б), а сложность и риск ошибок выше.
4. **(д) SSH — только как внешняя обвязка**: на роутере OpenWrt (dropbear уже есть) — `ssh -L 2323:192.0.2.229:2323 root@192.0.2.1` с ПК (или `socat TCP-LISTEN:2323,fork TCP:192.0.2.229:2323` на роутере) для шифрования/доступа не из LAN. На прошивку не влияет; протокол тот же.

---

## 3. Спецификация протокола pclink v1

### 3.1. Транспорт, кодировка, лимиты

- TCP/IPv4, порт **2323** (`PCLINK_PORT`). Сервер слушает `0.0.0.0:2323` (INADDR_ANY), только когда Wi-Fi готов (`ctx[1970]==5`); при обрыве Wi-Fi слушающий и клиентские сокеты закрываются, при восстановлении — поднимаются заново.
- Кодировка: ASCII/UTF-8; строки завершаются `\n`; `\r` перед `\n` допускается и срезается. Пустые строки игнорируются (или `ERR 100`).
- **Лимиты**: строка запроса ≤ **256 байт** (вкл. `\n`); ответ ≤ 512 байт; data-строка ≤ 300 байт; строка лога ≤ 240 байт (длиннее — режется на несколько записей); **клиентов одновременно ≤ 2** (`PCLINK_MAX_CLIENTS`, 3-й получает `ERR 106 busy` и закрывается); таймаут простоя для соединения без подписок — 300 с (с подписками не рвётся, следит keepalive/пинг); `PC_LINK_IDLE_SEC=300`.
- Одно соединение = один поток строк. Ответ на команду — 0+ data-строк (`| `), затем ровно одна финальная строка `OK …` или `ERR …`. В любом месте между ними (и до них) могут приходить события `! …` (только если это соединение подписано). Клиент обязан их различать по первому символу.
- Сервер — один поток: все отправки в сокет сериализованы (одна `sock_send` на строку ≤ 512 Б); из BLE-колбэков в сокет **не пишем** — только флаги (см. §4.1).

### 3.2. Формат строк

```
Запрос (клиент → пульт):
    verb [SP arg]... [CR] LF
    verb = [a-z0-9_-]+ (регистр verb нечувствителен); arg — без пробелов;
           строковые аргументы/значения могут быть percent-encoded (UTF-8: %20, %25, ...)

Ответ (пульт → клиент):
    data-line  = "| " text
    final-line = "OK" [SP verb] *(SP key "=" value)
               / "ERR" SP code SP text
    key        = [a-z0-9_]+;  value — без пробелов (percent-encoded, если содержит пробел/%)
    code       = целое из таблицы §3.4; text — человекочитаемое пояснение (может содержать пробелы)

Событие (пульт → клиент, асинхронно, после подписки):
    event-line = "! " name [SP rest]
    name = log | sony | wifi | hb | logdrop
```

- `OK status pclink=1 fw=2.2.12%2Bpc1 up=3725 …` — пример финальной строки.
- Значения-числа: decimal (`up=3725`), адреса/хендлы — `0x%x` (`ble_wh=0x2d`).
- Если финальная строка не начинается с `OK`/`ERR`/`| `/`! ` — клиент игнорирует строку (шум).

### 3.3. Авторизация (опционально)

- В конфиге пульта ключ `token` (строка `[A-Za-z0-9._-]{0,32}`; пусто = авторизация выключена, режим по умолчанию — LAN доверенная).
- Если `token` не пуст: новое соединение считается неавторизованным; **без авторизации разрешены только `ping`, `auth`, `help`**; остальные команды → `ERR 103 unauthorized`. Клиент после `ping` автоматически шлёт `auth <token>` (если токен задан: `--token`/env `PCLINK_TOKEN`).
- `auth` при пустом `token` → `OK auth` (no-op). Неверный токен → `ERR 103`; после 5 неудач подряд сервер закрывает соединение (`ERR 110 rate limited`). Смена `token` через `config set` не сбрасывает авторизацию текущего соединения.
- Забытый токен: сброс через `FACTORY RESET` на пульте (чистит VM) — другого «чёрного хода» нет; поэтому токен — только если действительно нужен.
- Шифрования нет (TLS не тянем): не публиковать порт в WAN; для внешнего доступа — SSH-туннель через OpenWrt.

### 3.4. Коды ошибок

| Код | Имя | Когда |
|---|---|---|
| 100 | bad request | пустая/нечитаемая строка |
| 101 | unknown command | неизвестный verb |
| 102 | bad argument | неверное число/формат/диапазон аргументов |
| 103 | unauthorized | требуется `auth` или неверный токен |
| 104 | forbidden | команда запрещена в сборке (`mem`, `raw`, …) |
| 105 | not ready | нет готовности: Sony BLE не `connected/ready`, нет `write_handle`, Wi-Fi не поднят |
| 106 | busy | нет слотов клиентов / операция уже идёт / таймаут простоя |
| 107 | line too long | запрос > 256 Б (строка отбрасывается) |
| 108 | not found | неизвестный ключ конфига |
| 109 | internal | внутренняя ошибка (malloc и т.п.) |
| 110 | rate limited | перебор `auth` |

Формат: `ERR 105 sony not ready: connected=0 ready=0`. Клиент печатает код+текст; `--json` → `{"ok": false, "code": 105, "error": "..."}`.

### 3.5. Команды (полный список v1)

| Команда | Ответ OK | Примечания |
|---|---|---|
| `ping` | `OK pong pclink=1 up=<ms> fw=<fw>` | без auth; `up` — мс с загрузки; проверка живости/задержки |
| `auth <token>` | `OK auth` | см. §3.3 |
| `help` | `| <строка>` × N, `OK help count=N` | краткая справка по командам |
| `status` | `OK status pclink=1 fw=.. up=<с> ip=.. mac=.. wifi=ok\|wait\|off wifi_st=<n> ssid=<enc> rssi=<n> auth_req=0\|1 authed=0\|1 clients=<n> ble_magic=1 ble_inited=0\|1 ble_connected=0\|1 ble_ready=0\|1 ble_ch=0x.. ble_wh=0x.. ble_nh=0x.. ble_cam_rec=0\|1\|2 ble_pending=0\|1\|2 ble_ws=<n> ble_scan=0\|1 log_total=<n> log_drop=<n> tx_drop=<n> heap_free=<n>` | поля — §3.6; неизвестные клиенту ключи игнорируются |
| `rec [toggle\|start\|stop]` | `OK rec act=<toggle\|start\|stop> want=0\|1 sent=<int> pending=0\|1\|2 cam_rec=0\|1\|2 ready=0\|1` | `want` — что передано в `sony_ble_rec(down)`; `sent` — её возврат (≥0 отправлено/пропуск, −1 pending, −2 нет write_handle); **ответ = принятие команды, не подтверждение записи**; подтверждение — событие `! sony … ble_cam_rec=1/0` (§3.7) |
| `sony scan on` | `OK sony op=scan on=1 ws=<n> connected=<0\|1> ready=<0\|1>` | `on`: `sony_ble_touch()` (включает LE-клиент и скан, если idle); `off`: `scan_ctrl_en=0` + `bt_ble_scan_enable(0)` (соединение не рвётся) |
| `sony connect` | `OK sony op=connect ws=<n> connected=<0\|1> ready=<0\|1>` | = `sony scan on`; подключение автоматическое по фильтру `"ZV-E1"` (отдельного connect-by-addr в сборке нет) |
| `sony disconnect` | `OK sony op=disconnect ws=<n> connected=0 ready=0` | `client_disconnect(0)` (`0x0203d6f0`); bond сохраняется |
| `zoom <in\|out> <down\|up>` | `OK zoom dir=<in\|out> edge=<down\|up> op=<6 hex> sent=<int>` | `in down`=`026d20`, `in up`=`026c00`, `out down`=`026b20`, `out up`=`026a00` (JJC/YSG05S, **на ZV-E1 не проверено**); нет ready → `ERR 105`; `sent` — возврат `sony_send()` |
| `raw ble <hex>` | `OK raw kind=ble len=<n> sent=<int> wh=0x..` | hex 1..20 байт (2..40 hex-символов, чётно); запись в `ff01` через `sony_send()`; нет ready → `ERR 105`; `ERR 102` — плохой hex; `ERR 104` — если `raw` выключен сборкой |
| `mem <hexaddr> [len]` | `| <hex-байты>` + `OK mem addr=0x.. len=<n>` | чтение SDRAM `0x04000000..0x047fffff`, `len` 1..64 (по умолч. 4); диагностика без UART (например `mem 0x42fab24 28` — `struct sony_state`); выключается `PCLINK_ALLOW_MEM=0` (тогда `ERR 104`) |
| `log [n]` | `| <ms> <text>` × k, `OK log count=<k> total=<t> drop=<d>` | последние `n` строк кольца (1..200, по умолч. 50), от старых к новым; `total` — всего добавлено с загрузки, `drop` — сколько строк перезаписано/потеряно |
| `log follow on\|off` | `OK log follow=1\|0` | подписка текущего соединения на события `! log <ms> <text>` (только новые строки; историю — `log n`) |
| `log clear` | `OK log cleared=1` | очистить кольцо и счётчики |
| `events on\|off` | `OK events on=1\|0 hb_ms=<n>` | подписка на `! sony`, `! wifi`, `! hb`; сразу после `OK events on=1` сервер шлёт снимки `! sony …` и `! wifi …` |
| `config get <key>` | `OK config key=<k> value=<enc>` | ключи: `token`, `hb_ms`, `log_en`; иначе `ERR 108` |
| `config list` | `| <key>=<value>` × n, `OK config count=<n>` | |
| `config set <key> <value>` | `OK config key=<k> value=<enc>` | применяется сразу и сохраняется в VM; валидация: `token` `[A-Za-z0-9._-]{0,32}`, `hb_ms` 0..60000, `log_en` 0\|1 → иначе `ERR 102`; чужой ключ → `ERR 108` |
| `config reset` | `OK config reset=1` | сброс только нашего VM-блока к умолчаниям (token="", hb_ms=0, log_en=1) |
| `reboot` | `OK reboot delay_ms=<n>` | ответ отправляется, через `delay_ms` (150–300 мс) — `system_reset()`/`cpu_reset()` |
| `quit` | `OK bye` + закрытие соединения | |

**Семантика `rec` (важно).** Прошивка умеет только *toggle* (`01 0f`+`01 0e`), а `sony_ble_rec(down)` трактует `down` как желаемое состояние: если `cam_rec` (0/1) уже равен `down` — пропуск; иначе отправляется toggle; если BLE не готов — ставится `pending` (1=stop, 2=start) и запускается скан; при `ready` (event 5) отложенный toggle отправится сам. Поэтому:
- `rec start` → `sony_ble_rec(1)`, `rec stop` → `sony_ble_rec(0)`; `rec`/`rec toggle` → `want = (cam_rec == 1) ? 0 : 1` (при `cam_rec == 2` «неизвестно» → `want=1`), т.е. инверсия известного состояния;
- если `cam_rec == 2` (ff02 ещё не приходил), toggle отправится «как есть» — фактическое состояние покажет камера и следующий `ff02`;
- `rec` не меняет `ctx[2183]` (UI-флаг записи колеса) — это отдельный канал;
- подтверждение — `! sony … ble_cam_rec=1` (RECORDING) / `0` (stopped) или `status`.

### 3.6. Поля `status` (и `! sony`)

| Поле | Тип | Источник / смысл |
|---|---|---|
| `pclink` | int | версия протокола = 1 |
| `fw` | str | `PCLINK_FW` (напр. `2.2.12+pc1`), percent-encoded |
| `up` | int | uptime, с (`ping` — в мс) |
| `ip`, `mac` | str | IPv4 пульта (`0.0.0.0` если нет), Wi-Fi MAC (`AA:BB:CC:DD:EE:01`) |
| `wifi` | enum | `ok` (`ctx[1970]==5`), `wait` (ассоциация/без DHCP), `off` |
| `wifi_st` | int | сырой `wifi_get_sta_connect_state()` (5 = `…DHCP_SUCC`), если доступен; иначе 5/0 по `ctx[1970]` |
| `ssid`, `rssi` | str / int | опционально (если дёшево получить; `ssid` percent-encoded; `rssi` можно опустить/0) |
| `auth_req`, `authed` | 0/1 | задан ли токен; авторизовано ли это соединение |
| `clients` | int | активных клиентов |
| `ble_magic` | 0/1 | `S->magic == 0x534E5931` (`struct sony_state` валиден) |
| `ble_inited`, `ble_connected`, `ble_ready` | 0/1 | `S->inited`, `S->connected`, `S->ready` |
| `ble_ch`, `ble_wh`, `ble_nh` | hex | `S->conn_handle`, `S->write_handle`, `S->notify_handle` |
| `ble_cam_rec` | 0/1/2 | `S->cam_rec`: 0 stopped, 1 recording, 2 unknown (ff02 `02 d5 20/00` ещё не приходил) |
| `ble_pending` | 0/1/2 | `S->pending`: 0 нет, 1 отложенный stop, 2 отложенный start |
| `ble_ws` | int | `G_WORK_STATE` = `ble_work_state[0]` (`0x042e9894`): 1 INIT_OK/IDLE, 2 IDLE, 3 CONNECT, 4 SEND_DISCONN, 64 SCAN, 65 CREATE_CONN, 66 CANCEL, 67 SEARCH_COMPLETE |
| `ble_scan` | 0/1 | `scan_ctrl_en` (`0x042e9930`) |
| `log_total`, `log_drop` | int | счётчики кольца лога |
| `tx_drop` | int | сколько событий/строк не отправлено медленным подписчикам (сброс при переполнении) |
| `heap_free` | int | свободно в куче (`malloc`-статистика), диагностика |

Событие `! sony` несёт тот же набор `ble_*`-полей:
```
! sony ble_connected=1 ble_ready=1 ble_ch=0x1a ble_wh=0x2d ble_nh=0x2a ble_cam_rec=0 ble_pending=0 ble_inited=1 ble_ws=67 ble_scan=0
```

### 3.7. Асинхронные события

| Строка | Когда | Кому |
|---|---|---|
| `! sony <ble_*…>` | изменилось любое из `ble_*` (вызовы `pc_link_kick_sony()` из `sony_event_cb`, `sony_report_cb`, `sony_ble_rec`); снимок сразу после `events on` | соединения с `events on` |
| `! wifi state=<ok\|wait\|off> ip=<ip>` | смена состояния Wi-Fi; снимок после `events on` | `events on` |
| `! hb up=<с> wifi=<…> ble_connected=<0\|1> ble_ready=<0\|1> ble_cam_rec=<…> ble_wh=<hex>` | каждые `hb_ms` (если `hb_ms>0`), не чаще 1/с; при `hb_ms=0` не шлётся | `events on` |
| `! log <ms> <text>` | новая строка в кольцевом буфере лога (текст — до конца строки, без экранирования; `ms` — uptime пульта) | `log follow on` |
| `! logdrop <n>` | подписчик не успевал, n строк пропущено (курсор перескочил на самые старые доступные) | `log follow on` |

События **не** подтверждаются и не нумеруются; при переполнении сокета отправка пропускается (счётчик `tx_drop`), медленный клиент (send timeout 200 мс) отключается. После переподключения клиент заново шлёт подписки и получает снимки `! sony`/`! wifi`.

### 3.8. Таймауты, keepalive, поведение при обрывах

| Что | Значение |
|---|---|
| TCP connect (клиент) | 3 с (авто-кандидаты 1.5 с; probe при скане 0.3–0.4 с) |
| Ответ на команду (клиент) | 3 с (по умолчанию; `ping` 2 с; `reboot`/`log` — 5 с) |
| Keepalive TCP | `SO_KEEPALIVE` + Windows `SIO_KEEPALIVE_VALS(1, 30000, 5000)`; на пульте — `socket_set_keepalive(hdl, 30, 5, 3)` (опционально) |
| App-level ping | в follow-режиме при простое > 15 с клиент шлёт `ping`; нет `OK pong` 5 с → переподключение |
| Сервер: recv | `sock_set_recv_timeout(hdl, 20 мс)` (опрос), `sock_send_timeout 200 мс`; send timeout/ошибка → закрыть соединение |
| Переподключение (клиент) | backoff 0.5 → 1 → 2 → 4 → 5 с (сброс после 10 с стабильной работы); при авто-хосте — повторный поиск |
| Простой без подписок (сервер) | 300 с → закрыть (`ERR 106 idle timeout` не обязателен) |

### 3.9. Примеры сессий

```
C: ping
S: OK pong pclink=1 up=3725 fw=2.2.12%2Bpc1

C: status
S: OK status pclink=1 fw=2.2.12%2Bpc1 up=3725 ip=192.0.2.229 mac=AA:BB:CC:DD:EE:01 wifi=ok wifi_st=5 ssid=OpenWrt%205 rssi=-51 auth_req=0 authed=1 clients=1 ble_magic=1 ble_inited=1 ble_connected=1 ble_ready=1 ble_ch=0x1a ble_wh=0x2d ble_nh=0x2a ble_cam_rec=0 ble_pending=0 ble_ws=67 ble_scan=0 log_total=118 log_drop=0 tx_drop=0 heap_free=5123456

C: events on
S: OK events on=1 hb_ms=0
S: ! sony ble_connected=1 ble_ready=1 ble_ch=0x1a ble_wh=0x2d ble_nh=0x2a ble_cam_rec=0 ble_pending=0 ble_inited=1 ble_ws=67 ble_scan=0
S: ! wifi state=ok ip=192.0.2.229

C: rec toggle
S: OK rec act=toggle want=1 sent=0 pending=0 cam_rec=0 ready=1
S: ! sony ble_connected=1 ble_ready=1 ble_ch=0x1a ble_wh=0x2d ble_nh=0x2a ble_cam_rec=1 ble_pending=0 ble_inited=1 ble_ws=67 ble_scan=0
   (строка ! sony приходит, когда камера пришлёт ff02 notify 02 d5 20 — обычно 0.1–1 с)

C: log 3
S: | 4210 [SONY_BLE] toggle -> 0,0
S: | 4231 [SONY_BLE] cam rec=1
S: | 9880 [SONY_BLE] scan start (st=2)
S: OK log count=3 total=118 drop=0

C: log follow on
S: OK log follow=1
S: ! log 10233 [SONY_BLE] rec 0 pending (c=0 r=0)
S: ! log 10250 [SONY_BLE] scan start (st=2)

C: zoom in down
S: OK zoom dir=in edge=down op=026d20 sent=0
C: zoom in up
S: OK zoom dir=in edge=up op=026c00 sent=0

C: reboot
S: OK reboot delay_ms=200
```

### 3.10. Резерв: HTTP/1.1 JSON на том же порту (опционально, `PCLINK_HTTP 1`)

- Демультиплексор: если первые байты запроса — `GET `, `POST `, `HEAD ` или `PUT ` (ищем `HTTP/1.` в первой строке) — минимальный HTTP/1.1-обработчик в том же потоке; ответы `Content-Type: application/json`, `Content-Length`, `Connection: close`, один запрос на соединение. Иначе — line-протокол (§3.2+).
- Маршруты: `GET /status` → объект из полей `status`; `POST /rec?action=start|stop|toggle` → объект `rec`; `GET /log?n=50` → `{"lines":[...], "total":..,"drop":..}`; `GET /sony?op=scan_on|connect|disconnect`; `POST /zoom?dir=in&edge=down`; `POST /raw?ble=0109`; `POST /config?key=..&value=..`; `POST /reboot`; `GET /ping`. Авторизация — тот же `token` (`Authorization: Bearer <token>` или `?token=`). События/стриминг лога в HTTP-резерве не поддерживаются (только polling `GET /log`).
- Код: разбор первой строки `%s %s HTTP/1.%d` через `sscanf`-подобный парсер (или ручной), `%XX`-декод query; ~0.5–1 КБ. Включать только если нужен `curl`/браузер.

### 3.11. UDP-обнаружение (опционально, рекомендуется; `PCLINK_UDP 1`)

- Пульт слушает UDP 2323 (тот же номер) на `0.0.0.0`. Запрос: `PCLINK? 1\n` на broadcast (клиент шлёт на `255.255.255.255`, `<подсеть>.255`).
- Ответ unicast отправителю: `PCLINK! 1 ip=192.0.2.229 port=2323 mac=AA:BB:CC:DD:EE:01 fw=2.2.12%2Bpc1\n` (только если Wi-Fi `ok`). Реализуется одним UDP-сокетом и опросом в том же цикле сервера; ~20 строк кода. Если пульт не отвечает — клиент переходит к DNS/ARP/сканированию.

---

## 4. Реализация на пульте: рекомендации (для следующего этапа)

### 4.1. Задача и цикл сервера

- Один поток `pc_link_task` (`thread_fork("pc_link", 11, 1536–2048, 0, NULL, pc_link_task, NULL)`), создаётся один раз (initcall-хук или из `sony_ble_init`/`pc_link_init`).
- Состояние (`struct pc_link_state`) и кольцо лога — через `malloc()` в `pc_link_init()`; в `.bss` (щель `0x042fab24..0x042fab40`, 28 Б) держать только указатель: занять 4 Б из «хвоста» `struct sony_state` (`u8 pad[13]` → `pad[9]` + `u32 pclink_state`), т.к. `0x042fab40 = HEAP_BEGIN` и растягивать `.bss` туда нельзя. `*.bss` модуля pc_link не использовать (кроме 4-байтного указателя внутри `sony_state`).
- Цикл (шаг ~20–50 мс):
  1. `wifi_ok = (*(volatile u32*)0x042eb758 == 5)` (`ctx[1970]`); переходы: `off→ok` — открыть listen-сокет (`sock_reg/bind/listen(…, 2)`, `sock_set_reuseaddr`), `ok→off` — закрыть listen и всех клиентов, обнулить слоты (клиенты получат EOF → переподключатся, когда Wi-Fi вернётся);
  2. `accept`: `sock_accept(listen_fd, …, NULL, NULL)` (неблокирующий/с коротким таймаутом); если слотов нет — отправить `ERR 106 busy: max clients\n`, `sock_unreg`; новому клиенту: `sock_set_recv_timeout(hdl, 20)`, `sock_set_send_timeout(hdl, 200)`, `events/log` = off, `authed = (token == "")`;
  3. для каждого клиента: `sock_recv(hdl, tmp, 128, 0)`; `n>0` — дописать в `line[288]` (фиксированный буфер на клиента, без malloc), при переполнении без `\n` → `ERR 107 line too long`, сброс буфера; `n==0` → закрыть; `n<0` → если `sock_recv_timeout(hdl)` — просто таймаут, иначе закрыть;
  4. разобрать строки (`verb` + аргументы; `sscanf`/ручной парсер, без `strtok` по rodata), выполнить, отправить ответ через `pc_send_line(conn, ...)`;
  5. разослать события: `if (g_sony_dirty) …` → `! sony …` подписчикам `events`; `hb` по таймеру; `log`: для каждого подписчика `log follow` отдать до 8 новых записей за тик из кольца (курсор `seq`; если курсор отстал и запись перезаписана → `! logdrop <n>` и прыжок на самый старый доступный);
  6. UDP discovery: `sock_recvfrom(udp_hdl, buf, 64, …)` неблокирующе; `PCLINK?` → `sock_sendto(...)`.
- Отправка: `sock_send(hdl, buf, len, 0)` одной строкой (≤512 Б); при ошибке/таймауте — закрыть клиента. Из BLE-колбэков (`sony_event_cb`, `sony_report_cb`, `sony_ble_rec`) — только `pc_link_kick_sony()`: скопировать `ble_*`-снимок в глобальную структуру и выставить `dirty=1` (никаких сокетов/`printf` из колбэков).
- `status` собирается через `snprintf` в буфер 512 Б (осторожно с размером: ~25 полей, ~330–400 Б; формат `%s`/`%d`/`0x%x`).

### 4.2. Перехват printf-лога в кольцевой буфер (без UART)

**Факты (проверено по дизасму/байтам образа):**
- `printf` (`0x02001a08`): берёт из пула буфер `struct logbuf` (256 Б, через `0x020019e0`), форматирует, пишет длину в `h[lb+0]` и вызывает `0x020012e4`.
- `putchar` (`0x02001576`): буфер 1 Б → `0x020012e4`; `puts` (`0x02001b7c`) — туда же. `log_print`/`r_printf`/`g_printf`/`y_printf` (цветные) тоже приходят в `0x020012e4`.
- **`0x020012e4` (`log_output_end`/flush) — единственная точка слива всего printf-лога образа.** ABI: `r0 = struct logbuf *lb`, `u16 len @+0`, `u16 cap @+2`, `char buf[] @+4` (`0x020019e0` пишет `h[r0+0]=0; h[r0+2]=cap`, `log_putbyte` `0x40004b0` — `b[r0+4]=c; h[r0+0]++`).
- Первые 6 байт `0x020012e4` в образе: `7e 04 e2 9e 07 16` = `[--sp]={rets,r14-r4}`; `sp+=-8`; `r7=r0`; далее с `0x020012ea`: `07 f8 87 00` (`if (r7==0) …`). 6 байт ровно покрываются far-call `80 ff <rel32>`.

**Хук (основной вариант, `PCLINK_LOG_TAP 1`):**
```
0x020012e4: 80 ff <rel32>   ; call pc_log_tap (наш код в хвосте образа)
0x020012ea: …               ; оригинал продолжается здесь

pc_log_tap:                  ; r0 = lb (сохраняем r0!)
    ; быстро: если g_state && g_state->log_en:
    ;   len = h[r0+0]; if (len > h[r0+2]) len = h[r0+2]; if (len > 240) len = 240;
    ;   ring_append(r0+4, len);        ; split по '\n'/'\r', запись = <ms> <text>
    ; восстановить регистры, затем исполнить перемещённые 3 инструкции:
    ;   [--sp]={rets,r14-r4}; sp+=-8; r7=r0; goto 0x020012ea (XIP)
```
- `ring_append`: кольцо 4–8 КБ (malloc); запись `{u32 seq; u32 ms; u16 len; char text[]}` или байтовое кольцо с заголовками; `ms = timer_get_ms()`-подобное (или тики `0x4007330()*10`); при нехватке места — перезапись старых целых строк и `log_drop++`; `log_total++`; `seq++`.
- **Потокобезопасность**: `0x020012e4` вызывается из любых задач (и, возможно, ISR) до взятия внутреннего лока логгера → добавление в кольцо делать под коротким spinlock (идиома SDK: `cli` → `testset`-бит локального спинлока (как в `0x4070042..0x4070066`) → `csync`), копирование ≤240 Б; **никаких** `printf`/`malloc`/блокировок внутри хука; при занятом локе — пропустить запись (`log_drop++`), не ждать. Внутри хука не вызывать оригинальный flush.
- Переменная «кольцо готово» (`g_ring != NULL`) проверяется первой: логи самой ранней загрузки (до `pc_link_init`) не пишутся.
- Включение/выключение: `config set log_en 0|1` (при 0 хук только пробрасывает вызов).
- **План Б** (если хук на `0x020012e4` нежелателен/конфликтен): свой макрос `PC_LOG(fmt, …)` в `sony_ble_fw.c`/`pc_link.c`: форматировать в стековый буфер (через `vsnprintf`-адрес из образа или простой `snprintf`), звать `ring_append`, затем оригинальный `printf`. Минус: в кольце только наши строки (`[SONY_BLE]`, `[pc_link]`), без системных (`Network connection is successful!` и т.п.). Можно совместить: хук + свои логи.
- Проверка после прошивки: `log 20` должен показать строки загрузки (`[SONY_BLE] init cfg=…`, `[SONY_BLE] ready …`) и синтетические `[pc_link]`; `log follow on` — их же в реальном времени.

### 4.3. Интеграция с `sony_ble`

- Собирать `pc_link.c` и `sony_ble_fw.c` в **один блоб** в хвосте (тот же `build_fw.py`/линкер-скрипт, база `0x0269229c` или новая выровненная): тогда `pc_link` напрямую видит `struct sony_state` (`S` @ `0x042fab24`), `sony_send()`, `sony_ble_rec()`, `sony_ble_touch()`, `sony_toggle()` (сделать не-static там, где нужно).
- В `sony_event_cb` (все ветки), `sony_report_cb` (при смене `cam_rec`), `sony_ble_rec` (при смене `pending`) добавить `pc_link_kick_sony();` (один вызов, 3–5 инструкций).
- `sony_ble_zoom(u8 out, u8 down)`: `static const u8 op[4][3] = {{0x02,0x6d,0x20},{0x02,0x6c,0x00},{0x02,0x6b,0x20},{0x02,0x6a,0x00}}` (in-down, in-up, out-down, out-up) → `sony_send(op, 3)`; в `sony_ble_fw.c` сейчас функции зума нет — добавить. Не проверено на ZV-E1; после проверки можно добавить альтернативную таблицу alpharemote (`02 45 sp/02 44 00`, `02 47 sp/02 46 00`).
- `sony scan off`: `*(volatile u8*)0x042e9930 = 0; bt_ble_scan_enable(0);` (XIP `0x02002e46`). `sony scan on`/`connect`: `sony_ble_touch()` (он сам вызывает `ble_client_module_enable(1)` при необходимости). `sony disconnect`: `client_disconnect(0)` (`0x0203d6f0`).

### 4.4. Wi-Fi/BLE и «всегда в сети»

- По коду приложение поднимает STA (`wifi_demo_task`, поток создаётся в `0x407491a`; состояние в `ctx[1970] == 5`), но в HANDOFF отмечено, что в обычном режиме пульт в сети не виден (ARP STALE). **Проверить на устройстве:** держится ли ассоциация постоянно (в `status`: `wifi=ok`, `ip=…`; с ПК — `ping`/TCP). Если пульт уходит в сон/отключает Wi-Fi — предусмотреть режим «Wi-Fi всегда включён» (не выключать радио/не уходить в сон при активном pc_link; минимально — не трогать штатный wifi-таск, проверить питание/сон).
- **OTA-конфликт**: `0x4070a60` при `ctx[1970]==5` делает `client_disconnect(0)` и `ble_client_module_enable(0)` (`0x4070aac`). Для одновременной работы с Sony BLE: в `0x4070aac` заменить 6-байтный `call` на NOP-ы (или трамплин, который после вызова заново включает LE-клиент `ble_client_module_enable(1)` + `sony_ble_touch()`). Без этого после OTA/при Wi-Fi LE-клиент будет выключен до первого REC.
- ICMP не отвечает — не использовать ping для обнаружения; TCP-порт 2323 и `ping`-команда pclink.

### 4.5. config / VM

- Наш блок конфига — **один** отдельный VM-item (id выбрать из `syscfg_id.h`, проверив по образу, что он не используется приложением; альтернатива — маленький файл на SD `0:/pclink.cfg`, но VM проще). Хранить: `magic`, `ver`, `token[33]`, `hb_ms`, `log_en`. `config reset` перезаписывает только этот блок. Чужие id (82 = BLE bond, Wi-Fi VM и т.п.) не читать/не писать.
- Если подходящего свободного id нет — не использовать «случайный» id: положить конфиг в зарезервированный хвост VM-раздела (проверив, что раздел не используется целиком) или перейти на файл SD; до этого `token`/`hb_ms` держать только в RAM (сброс при перезагрузке).

### 4.6. Перезагрузка

- `reboot`: отправить `OK reboot delay_ms=200` (дождаться, что `sock_send` вернул len), `os_time_dly(20)`, затем `system_reset()` (`CORE_SYSTEM_RESET`) или `cpu_reset()` (`P33_SYSTEM_RESET`); адреса разрешить через `--defsym` (как `printf` в `build_fw.py`) либо вызвать существующий обработчик «SYSTEM REBOOT» (строки `0x52a627`/`0x52b090`, xref `0x406cbf0`/`0x401f858` — уточнить точку входа при реализации).

### 4.7. Оценка размера и памяти; риски

| Компонент | Оценка |
|---|---|
| `.text+.rodata` pc_link (сервер, разбор команд, status/формат, кольцо/хук, discovery, sony_ble_zoom) | ~2.5–4 КБ (запас в `.ufw` 186 КБ) |
| RAM: состояние + 2 клиента × (288 Б line + ~64 Б) + кольцо 4–8 КБ + стек задачи 1.5–2 КБ | ~8–12 КБ из ~5.26 МБ кучи |
| Сокеты | listen + ≤2 TCP-клиента + UDP discovery = 4 PCB (лимиты 20 TCP / 16 UDP) |

Риски: (1) хук `0x020012e4` — вызывается очень часто и из разных контекстов: обязательны spinlock, отсутствие блокировок, проверка `g_ring`; тестировать под нагрузкой логов; (2) Wi-Fi-сон/отключение STA в обычном режиме; (3) конфликт `0x4070aac` с Sony BLE; (4) VM-id для конфига; (5) `zoom`/`raw` не проверены на камере; (6) `sock_accept`/`sock_recv` поведение при обрыве Wi-Fi — закрывать сокеты при `wifi_ok==0` и переоткрывать.

---

## 5. ПК-клиент `pc_client.py`

Файл: `work/pc_link/pc_client.py`. Python 3.8+, только stdlib (`socket`, `argparse`, `json`, `subprocess`, `threading`, `concurrent.futures`, `urllib.parse`).

### 5.1. Команды CLI

| Команда | Что делает |
|---|---|
| `discover [--scan|--no-scan]` | найти пульт: UDP broadcast, DNS `AC79NN.lan`/`AC79NN`, ARP по MAC, (скан `/24`) |
| `ping` | `ping` → RTT, uptime, fw |
| `status [--watch SEC] [--json] [--raw]` | человекочитаемая сводка (сеть, Sony BLE `connected/ready/conn/write/notify/cam_rec/pending/ws/scan`, лог) или JSON |
| `watch [--log] [--no-reconnect]` | подписка `events on` (+`log follow on`), печать `[sony]`, `[wifi]`, `[hb]`, `[log]`; переподключение |
| `log [-n N] [-f] [--clear]` | последние N строк (по умолч. 50, макс. 200); `-f` — поток с переподключением и keepalive-ping |
| `rec [toggle\|start\|stop] [--wait SEC]` | `events on` → `status` (текущий `cam_rec`) → `rec …` → печать ответа → ожидание `! sony … ble_cam_rec=<want>` до `--wait` с (по умолч. 3 с; `0` — не ждать); код возврата 4, если камера не подтвердила |
| `scan [on\|off]` | `sony scan on|off` (по умолчанию `on`: скан и автоподключение к ZV-E1) |
| `connect` / `disconnect` | `sony connect` / `sony disconnect` |
| `sony <…>` | pass-through (`sony scan on`, `sony disconnect`, `sony status`) |
| `zoom in\|out [down\|up\|pulse] [--ms 300]` | `pulse` = `down` → пауза `--ms` → `up`; предупреждение «экспериментально» |
| `reboot [-y/--yes] [--wait SEC]` | подтверждение (если не `-y`), `reboot`, ожидание возвращения пульта (ping/status), печать `status` |
| `raw ble <hex>` (или `raw <…>`) | `raw ble 0109` → сырая запись в `ff01`; проверка hex на клиенте |
| `mem <hexaddr> [len]` | `mem 0x42fab24 28` — чтение памяти (диагностика) |
| `config get <k> \| list \| set <k> <v> \| reset` | конфиг пульта (`token`, `hb_ms`, `log_en`) |
| `shell` | telnet-подобный REPL: ввод строк → вывод всех строк ответа до `OK/ERR`; `exit`/Ctrl+D — выход; при обрыве переподключается |
| `sim-server [-p 23230] [--token T] [--log-every SEC] [--no-udp]` | **тестовый симулятор пульта** (реализует pclink v1, включая события, лог, авторизацию, UDP discovery, reboot) — для проверки клиента и как исполняемая спецификация |

Глобальные опции (можно до или после команды): `-H/--host`, `-p/--port` (2323), `--token` (или env `PCLINK_TOKEN`), `--timeout` (3.0), `--json`, `-q/--quiet`.

### 5.2. Логика подключения и переподключения

- `Connector.connect()`: при явном `-H` — только он; иначе кандидаты по порядку: env `PCLINK_HOST` → кэш `%LOCALAPPDATA%\pclink\host.txt` → `AC79NN.lan` → `AC79NN` → `192.0.2.229` (дедуп по IP; connect timeout 1.5 с) → UDP discovery (0.8 с) → ARP по MAC → скан подсети `/24` (TCP 2323 + проверка `ping`, 64 потока, 0.3 с/хост, до первого найденного). Найденный IP пишется в кэш.
- `Client.connect()`: TCP (Nagle off, `SO_KEEPALIVE` + `SIO_KEEPALIVE_VALS(1,30000,5000)` на Windows) → `ping` (ожидается `OK pong …`) → при заданном токене `auth <token>`.
- `follow_loop` (`log -f`, `watch`): подписки → чтение строк; `! log`/`! sony`/`! wifi`/`! hb`/`! logdrop` обрабатываются, `OK pong` игнорируется; при простое > 15 с шлётся `ping`, нет ответа 5 с → разрыв; при `LinkClosed`/`OSError`/таймауте — сообщение в stderr, backoff 0.5→5 с, переподключение, повторная подписка (снимки `! sony`/`! wifi` приходят заново). `Ctrl+C` — выход.
- `rec --wait`: события, пришедшие в одном пакете с ответом (`request()`), не теряются — `Client.events` + `drain_events()`; ожидание подтверждения по `! sony`.

### 5.3. Проверка без пульта (что уже прогнано)

```
python pc_client.py sim-server -p 23230          # в отдельном окне
python pc_client.py -H 127.0.0.1 -p 23230 status
python pc_client.py -H 127.0.0.1 -p 23230 scan
python pc_client.py -H 127.0.0.1 -p 23230 rec --wait 3
python pc_client.py -H 127.0.0.1 -p 23230 log -f
python pc_client.py -H 127.0.0.1 -p 23230 watch --log
```
Прогнано: ping/status/--json/scan/rec (start/toggle/stop/pending-путь/повторный stop)/zoom/raw/log -n/log -f с убийством и перезапуском симулятора (переподключение)/watch с `hb_ms=400`/config/auth (ERR 103 без токена, OK с токеном)/reboot --wait/shell/discover (UDP). Для тестов использовались порты 23230–23237.

---

## 6. Как ПК узнаёт IP пульта

| Механизм | Состояние (26.12) | Оценка |
|---|---|---|
| **DHCP-резервация на OpenWrt** (MAC `AA:BB:CC:DD:EE:01` → `192.0.2.229`) | статической записи нет; lease динамический `192.0.2.229 AC79NN` | **рекомендуется**: IP стабилен; dnsmasq дополнительно отдаёт DNS-имя `tilta-nano2.lan` |
| **DNS/hostname через dnsmasq** | пульт шлёт DHCP hostname **`AC79NN`**; dnsmasq (`domain=lan`, `local=/lan/`, `authoritative`, `expandhosts`) уже резолвит **`AC79NN.lan` → 192.0.2.229** (проверено `nslookup` на роутере и `socket.gethostbyname` на ПК) | **использовать как основной «человеческий» адрес**: `pc_client.py -H AC79NN.lan status`; переживает смену IP |
| mDNS (`*.local`) | в прошивке mDNS-респондера нет; в SDK есть `lib/net/mdns` (mDNSResponder, сотни КБ кода) | не тянуть; при желании — свой мини-респондер (~1.5 КБ, UDP 5353) как задача «потом» |
| **UDP broadcast discovery** (pclink, §3.11) | не реализовано (нужно в прошивке, ~20 строк) | **рекомендуется** как быстрый автопоиск; клиент уже умеет |
| **ARP по MAC** | ПК: `arp -a` (MAC `10-21-ec-b2-cf-bb`, запись то есть, то нет — STALE истекает) | вспомогательный: работает, только если пульт недавно общались по IP; парсинг по MAC, не зависит от локали |
| **Скан подсети `/24`** | ПК 192.0.2.122/24 → 254 хоста, TCP 2323 + `ping`, 64 потока, ~1–2 с | резервный (когда DNS/UDP/ARP молчат); проверяет, что ответивший — pclink-пульт |
| ICMP ping | пульт не отвечает | не использовать |

Рекомендуемая настройка OpenWrt (выполнить отдельно, в этой ветке не применялось):
```
uci add dhcp host
uci set dhcp.@host[-1].name='tilta-nano2'
uci set dhcp.@host[-1].mac='AA:BB:CC:DD:EE:01'
uci set dhcp.@host[-1].ip='192.0.2.229'
uci commit dhcp && /etc/init.d/dnsmasq restart
```
(совместимо с уже существующим `address '/tilta.app/192.0.2.1'`). После этого: `tilta-nano2.lan` и `AC79NN.lan` → 192.0.2.229; при желании в клиенте добавить `tilta-nano2.lan` в `DEFAULT_NAMES`.

---

## 7. Ожидаемые сценарии использования

1. **«Пульт в сети?»** — `python pc_client.py status`: видно `wifi=ok ip=192.0.2.229`, `ble_connected=1 ble_ready=1 ble_wh=0x2d ble_cam_rec=0 ble_ws=67` → пульт подключён к ZV-E1 и ff02-нотификации доходят. Если `ble_connected=0` — `scan` (или нажать REC на колесе: `sony_ble_touch` запустит скан) и снова `status`/`watch`.
2. **Дистанционный тест REC** — `python pc_client.py rec` (toggle): клиент берёт текущий `cam_rec`, шлёт `rec toggle`, печатает `sent/pending` и ждёт `! sony … ble_cam_rec=1` (RECORDING) / `0` (stopped) до 3 с; при `cam_rec=2` (ff02 ещё не было) — предупреждение, что состояние неизвестно; `rec start --wait 4` / `rec stop` — явные; если пульт не подключён — `pending=2`, скан, подтверждение придёт после подключения.
3. **Диагностика без UART** — `python pc_client.py log -f`: поток `[SONY_BLE] match dev / connected h=1 / uuid … / ready h=1 w=2d n=2a / toggle -> 0,0 / cam rec=1`; `log -n 200` — история после сбоя; `mem 0x42fab24 28` — сырой `struct sony_state`; `raw ble 0109` — проверка альтернативного опкода; `watch --log` — события и лог вместе.
4. **Поиск/подключение камеры** — `python pc_client.py scan` (`sony scan on`), `watch` показывает `[sony] connected=1 ready=1 …`, `disconnect` — разрыв (bond сохраняется), `connect` — снова скан.
5. **Зум (эксперимент)** — `python pc_client.py zoom in --ms 300` → `zoom in down` (`026d20`), пауза, `zoom in up` (`026c00`); `zoom out --ms 500`; проверить визуально на ZV-E1; при необходимости — `raw ble 024530` / `raw ble 024400` (alpharemote-вариант).
6. **Перезагрузка** — `python pc_client.py reboot` (подтверждение `y`) → `OK reboot delay_ms=…`, обрыв, ожидание возвращения (до 45 с), печать `status` с новым `up`.
7. **Обслуживание** — `config set hb_ms 1000` (heartbeat в `watch`), `config set token …` (включить `auth`, клиент — `--token`), `config reset`; `pc_client.py shell` — ручной telnet-подобный режим.
8. **Интеграция/скрипты** — `--json status`, `--json rec start --wait 4`; HTTP-резерв: `curl http://192.0.2.229:2323/status`.

---

## 8. Что осталось / порядок работ

1. Прошивка: `pc_link.c` (сервер, команды, кольцо, хук `0x020012e4`, `kick_sony`, `sony_ble_zoom`, UDP discovery) в одном блобе с `sony_ble_fw.c`; `build_fw.py` + `apply_sony_patch.py` (новый вариант, пересчёт CRC через `ufw_tool.py pack --allow-resize`).
2. Проверить на устройстве: держится ли Wi-Fi STA в обычном режиме; не глушит ли `0x4070aac` LE-клиент (при необходимости — патч); доступность TCP 2323 с ПК; хук лога под нагрузкой; `hb_ms`/`auth`/`reboot`.
3. OpenWrt: DHCP-резервация `AA:BB:CC:DD:EE:01 → 192.0.2.229` (+ имя `tilta-nano2`).
4. После проверки зума/фокуса на ZV-E1 — уточнить таблицу опкодов; при желании — HTTP-резерв (§3.10) и мини-mDNS.
5. Проверено в этой ветке: спецификация, клиент `pc_client.py` на симуляторе (все команды, поток лога, переподключение, события, auth, reboot, discovery). На реальном пульте — ещё нет (прошивка с pc_link не собрана).

---

## 9. Ссылки

- `work/pc_link/pc_client.py` — клиент + `sim-server`.
- `HANDOFF.md`, `work/app_ble_ui.md` (Wi-Fi-таск `0x4070a60`, `0x4070aac`, RCP), `work/le_client_map.md` (`struct`/поля LE-клиента, `ble_work_state`, `scan_ctrl_en`), `work/sony_ble/sony_ble_fw.c`, `work/sony_ble/sony_ble_fw_syms.json`, `work/sony_ble_protocol.md` (опкоды ff01/ff02, zoom), `work/inject_layout.md` (хвост образа, лимиты `.ufw`), `work/zoom_lever_path.md`.
- SDK: `include_lib/net/lwip_2_1_3/lwip/app/sock_api/sock_api.h`, `include_lib/net/lwip_2_1_3/lwip/port/lwipopts.h`, `apps/common/example/network_protocols/sockets/tcp/server/main.c`, `apps/demo/demo_wifi/wifi_demo_task.c` (`lwip_get_netif_info`, `wifi_get_sta_connect_state`), `apps/common/example/network_protocols/http/http_server/main.c`, `apps/common/example/network_protocols/websocket/main.c`, `include_lib/system/generic/log.h`, `include_lib/utils/syscfg/syscfg_id.h`, `include_lib/driver/cpu/wl82/asm/cpu.h`.
