# static_audit_v2 — статическая проверка v2 (золотая база)

Дата: 26.12.2026. Основание: ревизия кода (review\01_firmware_audit.md: «v2 — единственная подтверждённая база»), проверка `ufw_tool.py`.

## PASS
- `ufw_tool.py info update-ota-sony-v2.ufw`: заголовок .ufw OK (update_data/app_core, offset 0x20/0x40, size 0x692716/0x6926d6).
- `ufw_tool.py unpack`: внутренние CRC16 OK (update_data content 0xffb9 entry 0xece7; app_core content 0x9538 entry 0x86f4); распакован `app_core_v2.bin` 6 891 222 Б.
- SHA-256 v2 ufw = `0BAD8BB7…7105C` (совпадает с установленным на пульт файлом).
- Патч v2 (apply_sony_patch.py): только хуки REC call‑site (`key_event_handler`), конфиг/матч LE‑клиента (ZV‑E1), UUID‑таблица; CRC16 пересчитаны; блоб в хвосте XIP 0x0269229c.
- На устройстве: загрузка ОК, REC при выключенном и включённом BT ОК (подтверждено пользователем).

## Ограничения / что НЕ проверялось статически в этом файле
- Долгая работа, разряд, холодный старт после долгого простоя — покрываются test_plan_v2.md (частично подтверждено пользователем).
- Зум/рычаг, pc_link, Wi‑Fi, OTA — в v2 отсутствуют/не трогались.

## Вердикт: PASS (эталон). Изменения v2 запрещены; все новые сборки — только ответвлением от v2 через work\safety_algorithm.md.
