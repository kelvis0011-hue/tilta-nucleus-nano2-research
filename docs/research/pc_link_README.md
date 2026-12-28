# pc_link (UDP MVP) — управление пультом Tilta Nano II с ПК

> **ОБНОВЛЕНО 26.12 (аудит 02_docs_audit):** описание переписано под фактическую реализацию v8/v9 (`work/pc_link/src/pc_link_udp.c`). Старые инструкции про «запустить FIRMWARE UPDATE, чтобы открыть окно pc_link» — **УСТАРЕЛО и ОПАСНО**, см. раздел «История». Пульт сейчас восстановлен на **v2** (там pc_link нет и он не нужен); новые прошивки не собираются. **v9 не прошивать** (подозревается в инциденте boot loop, лежит в `WRONG_OR_REJECTED`).

## Что это (v8/v9, факт по коду)
- Мини-сервер на пульте — задача `pc_link` (prio 11, стек 16 КБ), создаётся **на старте, из хвоста `app_main`**: хук по адресу `0xa360` (`bt_ble_scan_disable` → `pc_boot_hook`, `apply_v8.py:81-90`, `apply_v9.py:81-90`; `pc_link_udp.c:369-377`). `pc_boot_hook()` вызывает `sony_ble_init()` и однократно (флаг `PC_STARTED` = `sony_state.pad[0]` @`0x042fab36`) `os_task_create("pc_link", 11, 16384, 0, pc_link_task, 0)`.
- **Не из OTA-таска** и не при `FIRMWARE UPDATE`. Раньше (v5/v6) был хук OTA-entry `0x406d7c2` — он отменён.
- Слушает **UDP 47600** (`0.0.0.0`); отвечает **только unicast** на **192.0.2.122:47601** (`PC_IP_BE 0xc0a8017a`, `pc_link_udp.c:5,29-32,152-173`) — без broadcast и без `setsockopt`. Если ПК имеет другой IP — ответа не будет (адрес зашит в код).
- Протокол: `PCL1 <seq> <cmd> [args]\n` → `PCL1 <seq> OK {json}\n` / `PCL1 <seq> ERR <текст>\n`.
- **v8:** `pc_link_task` ждёт `ctx[1970]==5` (Wi-Fi STA connected/DHCP; Wi-Fi включается вручную в меню пульта), затем `lwip_socket/bind`. **v9:** гейт `NET_STATE==5` убран, вместо него цикл `socket+bind` с ретраем каждые 50 тиков (~500 мс) (`pc_link_udp.c:326-340`); v9 не прошивать.
- pc_link **не является** причиной/условием восстановления пульта; на v2 его нет.

## Команды (по `pc_link_udp.c:200-313`)
- `ping` → `{"pong":1,"v":2}`
- `status` → `{ok,v:2,stage,net,ws,scan,conn,ready,ch,wh,nh,cam,pend,rec,zd,rock,cmds,rc}`
  (`net`=`ctx[1970]`, `ws`=`ble_work_state[0]`, `scan`=`scan_ctrl_en`, `rock`=сырой ROCKER `ctx+9508`, `zd`: 0 idle / 1 in(tele) / 2 out(wide), `cam`: 0 stopped / 1 recording / 2 unknown)
- `log` → кольцо событий задачи (16 записей `[tag,a,b]`; теги: 1 BOOT, 2 SOCKERR, 4 LISTEN, 7 RX, 8 REC, 9 SCAN, 10 STOP, 11 ERR, 12 BTON)
- `rec 1` / `rec 0` / `rec <иное>` → `sony_ble_rec(down)` (`1`/`0` — явно; иное/без аргумента — toggle по `cam_rec`)
- `scan` → `sony_ble_touch()` (включить LE-скан/подключение, если состояние idle)
- `bton` → `ble_module_enable(1)` (включить BLE как ручной тумблер)
- `zoom in|out down|up` → `sony_ble_zoom(out?, down?)` (для теста опкодов; в v7+ кандидат B: `02 45/44`, `02 47/46`; live визуально не подтверждён)
- `raw <hex>` → `sony_ble_raw()` — запись полных байт в `ff01` (hex без пробелов, до 24 Б; напр. `raw 024520`, `raw 024720`, `raw 010f`; `raw 0245` — неполная 2-байтовая команда, не использовать)
- `stop` → выключить сервер до ребута (`enabled=0`)

## Клиент (`work\pc_link\pc_udp_client.py`, UDP)
```
python work\pc_link\pc_udp_client.py -H 192.0.2.229 status
python work\pc_link\pc_udp_client.py -H 192.0.2.229 rec toggle
python work\pc_link\pc_udp_client.py -H 192.0.2.229 scan
python work\pc_link\pc_udp_client.py -H 192.0.2.229 raw 024520
python work\pc_link\pc_udp_client.py -H 192.0.2.229 --wait 240 --script "ping;status"
```
Требуется входящее правило брандмауэра Windows: **UDP 47601** (ответы пульта) и, при необходимости, UDP 47600. На момент аудита 26.12 правил с портами 47600/47601/«PC Link» в Windows Firewall **нет** (`netsh advfirewall firewall show rule name=all` — только WorkPlanner 8787) — перед тестом добавить, например:
`netsh advfirewall firewall add rule name="PC Link UDP 47601" dir=in action=allow protocol=UDP localport=47601`
Учесть: в тесте v8 tcpdump на роутере уже показывал 0 ответов от пульта (пакеты доходили) — firewall не единственная возможная причина (см. `STATUS.md`: гейт `NET_STATE==5`, DHCP/статический IP, `PC_STARTED` в незануляемой щели при тёплом сбросе).

## История (УСТАРЕЛО — архитектура v5/v6 от 02:19, НЕ использовать)
- ~~«Задача pc_link стартует из OTA-таска, т.е. работает в окне Wi-Fi при `FIRMWARE UPDATE`»~~ — так было в v5/v6 (хук `0x406d7c2` → `pc_link_task_entry` + оригинальный OTA-таск), **УСТАРЕЛО**: в v8/v9 запуск из `0xa360` на старте, без OTA-хука.
- ~~«Отвечает на UDP 47601 broadcast (255.255.255.255) и unicast»~~ — **ИСПРАВЛЕНО:** только unicast на 192.0.2.122:47601.
- ~~«Как открыть окно pc_link на пульте: установить v5+ (FIRMWARE UPDATE); после ребута снова запустить FIRMWARE UPDATE (манифест с версией выше) — при подключении Wi-Fi создаётся OTA-таск, наш хук 0x406d7c2 стартует pc_link + оригинал OTA-таск; дождаться 192.0.2.229; после download success…»~~ — **УСТАРЕЛО/ОПАСНО 26.12**: на v2 FIRMWARE UPDATE не нужен; на v8 запуск FIRMWARE UPDATE при включённых манифестах скачивал с роутера v9 (подозреваемую причину boot loop; сейчас роутер откатан на оригинал 2.2.12, манифесты `.off`, но инструкция недействительна). **Никогда не открывать pc_link через FIRMWARE UPDATE.** На v8 (если бы использовалась) достаточно включить Wi-Fi в меню пульта; но v8 не является рекомендованной к использованию — рабочая база v2.
- ~~«Сборка: `apply_pc_patch.py` — все фиксы sony v4 + NOP UI 0x3fbb6 + OTA entry → pc_link_task_entry + NOP Wi-Fi LE-off; деплой `deploy_ufw.ps1 … -Version 250105`»~~ — **УСТАРЕЛО** (v5). Актуальные для v8/v9 скрипты `apply_v8.py`/`apply_v9.py` перенесены в `REJECTED\BAD_UWF\` (не использовать для новых сборок; новые прошивки не собираются). Внимание к воспроизводимости: `build_pc_fw.py` пишет общие перезаписываемые `work\pc_link\out\pc_fw.bin`/`pc_fw_syms.json`, которые читают `apply_v8.py`/`apply_v9.py` — повторная сборка сегодня даст другой образ (аудит 02: `pc_fw.bin` 4 535 Б = v9-сборка, v8 собирался с 4 597 Б); per-version артефакты не заморожены.
- ~~«lwip_listen/lwip_accept в образе отсутствуют (вырезаны линкером как неиспользуемые), поэтому транспорт — UDP»~~ — **ИСПРАВЛЕНО:** доказанного отсутствия нет: в статическом проходе они **не локализованы/не подтверждены** (`wifi_stack.md` §7.1, §10; `integration_memory.md:266` — «не локализованы в этом проходе»). Выбор UDP в итоге обоснован не аксиомой, а достаточностью/простотой; для TCP потребовалась бы отдельная проверка/поиск адресов.
- Адреса lwIP (в образе 2.2.12) — таблица ниже остаётся полезной (проверялась для UDP-реализации):

| функция | XIP |
|---|---|
| lwip_socket (type: 1=TCP, 2=UDP) | 0x020738f0 |
| lwip_bind | 0x02073b88 |
| lwip_sendto | 0x02074000 |
| lwip_recvfrom/lwip_recv (4 арг) | 0x020a93be |
| lwip_close | 0x02074148 |
| lwip_fcntl | 0x0209dce0 |
| lwip_setsockopt | 0x02073c44 |
| os_task_create (ROM) | 0x03c0904a |
| os_time_dly (ROM) | 0x03c07a7a |

`sockaddr` для этого lwIP: `{u8 len=16, u8 family=2, u16 port_be, u32 addr_be, 8 нулей}`, указатель должен быть 4-выровнен.
