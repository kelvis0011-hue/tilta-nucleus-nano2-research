# Boot → BLE init: root-cause (кратко)

## Цепочка загрузки (подтверждено дизасмом)
- `crt0 0x04000120` → `main init 0x040083f8`; в `0x04008998`: `r0=0x0200a514`, `r1=0x0252901b "app_core"`, `call 0x4006384` → задача `app_core` (entry `0x0200a514`); затем `call 0x3c089c0` (старт ОС).
- `app_core 0x400a514`: создаёт `systimer 0x02082e2c` и `sys_timer 0x02083248`; `0x400a02c` создаёт задачу `sys_event 0x020823e2` и список обработчиков `0x04001638`; в `0x400ad0c..0x400ad86` регистрирует узел `{cb=0x020825dc, task="app_core", mask=0xFFFF, from=0}`; `0x400ad8e` — initcall-таблица `0x04000320..0x04000350`; `0x400ada4` — `call 0x400a382` (app_main); далее цикл `0x400ada8`.
- `app_main 0x400a382`: проверка «текущая задача == app_core» (`0x400a3b8..0x400a3d4`) → `0x400a460 call 0x400a0b8`; далее `0x400a466`: `0x407697c(4)`, лог `bt ble module init start`, `0x4552636`, `0x400a2ce`, `0x45547bc`, `0x4551ec8`, MAC, `[ctx+156]=0x0252BA7C`, лог `client_init_config`, `0x400a4d2 call 0x45547f4` (btstack_init), лог `end`, `0x400a4e2 call 0x400a360` (в v6 → `sony_bt_boot_hook`).
- `0x45547f4` (btstack_init): логи `le_support/le_config`, `0x4000548/54c=1`, `0x4549b1c`, ожидание `0x4549b4e`, создаёт задачу `btstack 0x4557180`; её main: `0x4554da2` (ble_profile_init), `0x45548ce(0,3,43,0)`, цикл `0x45571ba`. `BT_STATUS_INIT_OK` синхронно НЕ шлёт.
- `BT_STATUS_INIT_OK` = `sys_event{type=0x10,from=3,payload[0]=3}` (асинхронно, через `sys_event_task 0x40823e2` → Q_CALLBACK в задачу-владелец «app_core»).
- `0x40825dc`: `ctx+180=1`; копия 15Б `ctx+10308→0x04001400+132`; `ctx+8=0,ctx+9=1,ctx+98=0`; `0x4004226(0,1)`; `0x403d672(1)` (ble_trans_module_enable: `ctx+176=1`, `0x400426a(1)`); `ctx+4=1`; `0x4002ba6(0,1)`; `0x400355a(0,0)`; bonding check; `0x403d748(1)` (ble_client_module_enable: `ctx+160=1` → `bt_ble_scan_enable(1)`).
- `bt_ble_scan_enable 0x4002e46`: при `en=1` требует `ctx[160]=1`; допустимы состояния `ctx[4]∈{0,1,2,5,6,64,66}`; ставит state=64(SCAN), шлёт cmd13+cmd22 через `0x4554156`.

## Причина отказа автозапуска
- `ble_module_enable 0x403d7d6` вызывается только из UI: `0x403fbb6` (arg 0) и `0x404ad1a` (arg `ctx2[1763]`); v5/v6 их нейтрализовали. `bt_ble_scan_enable(0)` в `0x400a37c` заменён хуком.
- **Главная гипотеза**: обработчик `0x40825dc` на старте не исполняется. `sys_event_task` шлёт Q_CALLBACK с `argv={handler,0x202,...}` (`0x40824d6..0x4082510`), а цикл `app_core 0x400ada8` принимает только `ret==13 && msg[1]==32` (`0x400adb2..0x400adb8`) → событие не доходит до `0x40825dc`, `G_BT_INIT_OK(ctx+180)` остаётся 0. Ручной тумблер работает в обход обработчика. Вторично: вызов `ble_module_enable(1)` в хвосте app_main (`0x400a4e2`) слишком ранний — до готовности btstack-задачи/контроллера.

## Точка вмешательства (минимальная)
- Убрать ранний `ble_module_enable(1)` из `sony_bt_boot_hook`. В `0x400a4e2` создавать одноразовую задачу (`os_task_create`, stack≥1024, prio 10) с `sony_bt_late_enable`: `os_time_dly` ~300–500 тиков (3–5 с) → `ble_module_enable(1)` (`0x403d7d6`), затем ретрай каждые 50 тиков, пока `ctx[4]!=64` и `ctx[3]` не в {3,4,65,66}; лог `ctx[160],ctx[176],ctx[4]`. Не зависит от `0x40825dc` и 30-мс таймера.

## План проверки
1. Собрать v7, OTA, ребут; меню не трогать.
2. Через 5–10 с: ZV-E1 подключена; REC работает. Логи: задача `sony_bt_late_enable` вызвана, `ctx+160=1`, `ctx[4]=64` (SCAN→CONNECT).
3. `pc_link status`: `ws=64/…`, `conn!=0`, `wh!=0`; при необходимости `raw`/`rec`.
4. Контроль: до истечения задержки `ctx[4]` не 64; после `ble_module_enable(1)` — 64. Если нет: залогировать `ctx[4]`/`ctx[160]`/`ctx[176]` и факт запуска задачи.

## Решение 26.12 (план не реализован; гипотеза не подтверждена измерением)
- Гипотеза «обработчик `0x40825dc` (`BT_STATUS_INIT_OK`) на старте не исполняется, `G_BT_INIT_OK`=`ctx+180`=0» остаётся **гипотезой статического анализа**: лога/чтения RAM/подтверждения с устройства нет (UART нет); альтернативы (обработчик выполняется позже/частично; ранний вызов ломает event loop) не исключены.
- План «одноразовая задача `sony_bt_late_enable` в `0x400a4e2`» **не реализован**. v7 пошёл путём 30-мс таймера `sony_auto_tick` (`ble_module_enable(1)` через ~3 с после старта и ретрай каждые ~3 с, `sony_ble_fw.c:410-436`, `apply_sony_v7.py`); v8/v9 — ранний хук `0xa360 → pc_boot_hook → sony_bt_boot_hook → ble_module_enable(1)` (`sony_ble_fw.c:121-127`, `apply_v8.py`/`apply_v9.py`); v2 — ручной тумблер BT (`ble_module_enable(1)` в обход). Live-подтверждения автозапуска нет; пульт восстановлен на v2, новые прошивки не собираются (см. `STATUS.md`).
