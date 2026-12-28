# Аудит v3–v6 (кратко)

> **ИСПРАВЛЕНО 26.12 (аудит 02_docs_audit):** (1) `key_event_handler` = `0x40489a2`, а `0x4048c2a` — автомат опроса клавиш (FSM), который его вызывает; (2) утверждение «v2 в ISR делал только client_operation_send» неверно: v2 тоже вызывал из ISR `sony_ble_rec` → `printf` (`[SONY_BLE]`, `toggle ->`, `pending (c=` есть в `decoded_sony_v2.bin`) и только потом `client_operation_send`; очистки ISR-пути не было. См. также `app_rec_chain.md:60-64`.

## Причина краша двойного клика
`0x4048c2a` (автомат опроса клавиш / FSM) регистрируется через `0x4011922` в пул софт-таймеров `0x42d4fec`; его колбэки вызывает **обработчик прерывания таймера** `0x4075630` (`call r1` на `0x40756fc`). Значит `key_event_handler` (`0x40489a2`) → `sony_key_event` исполняется в **контексте ISR**, а не в задаче `app_main`.
- v4: `os_time_dly(50)` в ISR → немедленный сброс/сторож.
- v5: `os_task_create("zdiag",11,1024,...)` из ISR → сброс; плюс стека 1024 Б мало для `printf`+BLE.
- v2 работал, т.к. в ISR не было блокирующих вызовов (`os_time_dly`/`os_task_create`) и вызовов BLE-stack API: `sony_ble_rec` → `printf` + `client_operation_send` (последний — единственный BLE-вызов; но `printf` в ISR оставался и в v2 — не очищено).

## Опасные/сомнительные патчи
- `0x46988` (30-мс таймер) → `sony_zoom_tick`: хук корректен (литерал грузится в `0x4046986`, таймер `0x4007348`, диспетчер в задаче `app_main` 128 КиБ, `0x4046c90`), обёртка сохраняет ABI и вызывает `orig_ui_timer_30ms`; зум/автозапуск ломает не он.
- Хук key-calls: far-call+`00 00`, эмуляция `[0x042e988c]=desc` верна, callee-saved сохранены; но ветка `state==1 → sony_ble_touch()` в ISR лишняя (v2 без неё работал).
- `0xa360→sony_bt_boot_hook`: `ble_module_enable(1)` вызывается до `BT_STATUS_INIT_OK` — риск; лучше только `sony_auto_tick` в 30-мс таймере (задача).
- NOP `0x3fbb6`, `0x70a9a/aa6/aac` = два `nop`, валидны, но отключают штатное LE-off при Wi-Fi/OTA. NOP `0x4ad18` оставляет `r0=1` даже при выключении тумблера — BT нельзя выключить из меню.
- Диффы v6: только ожидаемые сайты + блоб в хвосте; `sony_state` 28 Б в щели `0x42fab24..0x42fab40` не пересекает heap `0x42fab40`.

## Минимальный план
1. Тестовая сборка = v2 + canary (`S->pad[0]++` в key/30ms); убрать хук 30-мс, `0xa360`, pc_link, `0x4ad18`, ветку `state==1`.
2. Проверить boot + REC.
3. Добавить только `sony_auto_tick` в 30-мс таймере (ждёт `G_BT_INIT_OK`) → проверить автозапуск.
4. Добавить `sony_zoom_feed` (NWSD, задача) → проверить рычаг.
5. NOP'ы и pc_link — по одному, после стабильности.

Скрипты: `audit_dis.py`, `audit_diff.py`, `audit_diff.out.txt`.

## Решение 26.12 (план выше не реализован буквально)
- v7 пошёл другим путём: база v2 + NWSD-хук `0x4044ca4` + 30-мс таймер (`0x46988 → sony_zoom_tick`: `sony_auto_tick` + `sony_zoom_poll`) + NOP UI `0x3fbb6`, **без** `0xa360`, `0x4ad18`, pc_link и Wi-Fi NOP (`apply_sony_v7.py`); live-тест v7 не подтверждён.
- v8/v9 — третий путь: хук `0xa360 → pc_boot_hook` + pc_link UDP, **без** 30-мс/NWSD/NOP'ов (`apply_v8.py`/`apply_v9.py`, в `REJECTED\BAD_UWF\`); v9 не прошивать.
- 26.12 пульт восстановлен на **v2** (USB-меню), новые прошивки не собираются; см. `STATUS.md`.
