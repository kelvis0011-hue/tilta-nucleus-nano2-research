# Tilta Nucleus Nano II Hand Wheel-M — reverse engineering, BLE and safe firmware research

Неофициальный исследовательский проект: разбор прошивки пульта **Tilta Nucleus II Hand Wheel-M** (JieLi AC79NN / WL82, база 2.2.12), формат обновлений `.ufw`, управление записью Sony по BLE, восстановление после неудачной прошивки и процесс безопасного выпуска изменений.

> 📖 **Интересная история проекта (статья):** [ARTICLE.md](ARTICLE.md)

> ⚠️ **Важно.** Проект не связан с Tilta, JieLi, Sony и другими производителями. Все названия и товарные знаки принадлежат их владельцам. В репозитории **нет** прошивок, извлечённых шрифтов/ресурсов, ключей, дампов памяти или логов устройств. Инструменты рассчитаны на **собственный дамп/файл обновления**, полученный легально. Прошивка устройства — риск потери гарантии и поломки; авторы не несут ответственности. Подробности — в [NOTICE_AND_LEGAL.md](NOTICE_AND_LEGAL.md).

## Что это за проект

- **Формат OTA `.ufw`**: две TOC-записи (`update_data`, `app_core`), CRC16-XMODEM, XOR-маска тела, внутренние CRC16 областей `app_area_head`, `app.bin`, `ui_res`. Инструмент `src/tools/ufw_tool.py` умеет `info`, `unpack`, `pack`, `verify-inner`, `fix-inner`.
- **Sony BLE**: сервис `8000ff00`, характеристики `ff01`/`ff02`, команды записи `01 0f` / `01 0e` и разбор статуса `ff02`.
- **Патчи**: `src/patches/` — примеры скриптов, показывающих, как применяются проверяемые патчи (с обязательной проверкой исходных байтов).
- **Восстановление**: исследование `USB_KEY` (JieLi Force Upgrade) для входа в UBOOT при повреждённой прошивке, прототип для Raspberry Pi (`src/recovery/pi_usbkey.py`), утилита поиска области `app_core` в дампе (`src/recovery/check_dump.py`).
- **Безопасный процесс**: [docs/safety_algorithm.md](docs/safety_algorithm.md) — правила ревизии, статических проверок, независимого ревью и установки только через проверенный USB-путь.
- **Планы**: русская локализация (замена китайского слота, без изменения REC-пути) и поддержка REC на камерах других брендов.

## Состояние (декабрь 2026)

- Устройство восстановлено и работает на **v2** (стабильная база: запись с кнопки REC, в т.ч. при выключенном Bluetooth в пульте).
- Ветка автозапуска Bluetooth закрыта.
- v3 (русский язык) — в разработке, без установки до прохождения проверок и ревью.
- Поддержка других брендов камер и USB_KEY-набор — в планах/исследовании.

## Структура репозитория

```
.
├── ARTICLE.md                      # черновик статьи о проекте
├── NOTICE_AND_LEGAL.md             # юридические оговорки, что не входит, третьи стороны
├── LICENSE                         # MIT для кода; тексты/доки — CC BY 4.0 (см. NOTICE)
├── docs/
│   ├── reverse_engineering_guide.md # как расшифровали .ufw и разбирали код
│   ├── firmware_loading_methods.md  # Wi-Fi OTA, USB-меню, UBOOT/USB_KEY, восстановление
│   ├── ota_format.md               # формат .ufw и внутренние CRC
│   ├── sony_ble_rec.md             # BLE-протокол Sony для REC
│   ├── incident_and_recovery.md    # инцидент v9, U14, USB_KEY
│   ├── audit_lessons.md            # что показала критическая ревизия
│   ├── localization_plan.md        # план русского языка
│   ├── multibrand_rec_plan.md      # план REC для других камер
│   ├── safety_algorithm.md         # алгоритм безопасного выпуска
│   ├── research/                   # глубокие технические заметки (OTA, REC, BLE,
│   │                               #   рычаг зума, камеры, PC-link, шрифты, RU)
│   ├── hardware/                   # фото платы и разбор компонентов (U32, U14, U5/U6...)
│   ├── audits/                     # 7 отчётов независимой ревизии
│   ├── recovery/                   # USB_KEY и сервисный режим при старте
│   └── releases/v2/                # риски, откат, статический аудит и тесты v2
└── src/
    ├── tools/ufw_tool.py, ufw_keystream_gen.py, disasm_tools.py
    ├── ble/sony_ble_fw.c, sony_ble.c, build_fw.py, *.ld
    ├── pc_link/pc_link_udp.c, pc_link_fw.c, build_pc_fw.py, pc_udp_client.py
    ├── patches/apply_sony_patch.py, apply_v8.py, apply_v9.py
    └── recovery/pi_usbkey.py, pico_usb_key.py, check_dump.py, usbkey_protocol.md, usbkey_test_plan.md
```

## Быстрый старт (только со своим файлом прошивки)

```bash
python src/tools/ufw_tool.py info update-ota.ufw
python src/tools/ufw_tool.py unpack update-ota.ufw -o app_core.bin
python src/tools/ufw_tool.py verify-inner app_core.bin
```

Подробности формата — в [docs/ota_format.md](docs/ota_format.md).

## Безопасность и этика

- Не публикуйте и не распространяйте чужие прошивки, ресурсы и ключи.
- Не используйте материалы для обхода DRM/защиты и для чужих устройств.
- Перед изменениями: полный дамп, резервная копия, статический аудит, независимое ревью, установка через проверенный USB-путь и готовый откат.
- Уязвимости и ошибки — через issue/private contact, без публикации ключей и персональных данных.

## Благодарности

Спасибо открытым проектам, чьи публикации и инструменты помогли в исследовании (код не копировался): `kagaimiq/jl-uboot-tool`, `kagaimiq/jielie`, `gkoh/furble`, `KonradIT/gopro-ble-py`, а также сообществу JieLi-энтузиастов. Полный список — в [NOTICE_AND_LEGAL.md](NOTICE_AND_LEGAL.md).

## Лицензия

Код — MIT (см. [LICENSE](LICENSE)). Документация и статья — CC BY 4.0. Сторонние материалы не включены и упомянуты только ссылками.
