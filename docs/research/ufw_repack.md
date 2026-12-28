# `.ufw` Tilta Nucleus Nano II — формат, CRC и перепаковка

Инструмент: `tilta-nano2-patch/work/ufw_tool.py` (Python 3, без внешних зависимостей).
Оригинал: `tilta-nano2-ota/update-ota-2.2.12.ufw` (6 890 203 Б = `0x6922db`).
Расшифрованное тело: `tilta-nano2-ota/decoded-full.bin` (6 890 139 Б = `0x69229b`).

## 1. Формат `.ufw`

Заголовок 64 Б = две 32-байтные записи TOC **того же формата, что и записи `app_area_head`**:

| Смещение | Размер | Поле | Смысл |
|---|---|---|---|
| `[0:2]` | u16le | `entry_crc16` | **CRC16-XMODEM(entry[2:32])** (poly `0x1021`, init 0) |
| `[2:4]` | u16le | `content_crc16` | **CRC16-XMODEM(содержимое записи)** — по байтам **как в файле** (т.е. по замаскированному телу) |
| `[4:8]` | u32le | `offset` | смещение содержимого в файле (`0x20` / `0x40`) |
| `[8:12]` | u32le | `size` | для `update_data` — полный размер файла (end offset); для `app_core` — длина расшифрованного тела (`0x40 + size = размер файла`) |
| `[12:16]` | u32le | `flags` | признаки (см. ниже), не CRC |
| `[16:32]` | 16 Б | `name` | ASCII-имя + `NUL`, добивка `0xFF` |

Записи в оригинале:

| Запись | `[0:2]` entry CRC | `[2:4]` content CRC | `[4:8]` offset | `[8:12]` size | `[12:16]` flags | имя | покрытие content CRC |
|---|---|---|---|---|---|---|---|
| 1 | `0x8fd6` | `0xe7ce` | `0x20` | `0x6922db` (6 890 203) | `0x0001ff03` | `update_data` | `file[0x20:]` (6 890 171 Б) |
| 2 | `0x890c` | `0xce1d` | `0x40` | `0x69229b` (6 890 139) | `0x0000ff02` | `app_core` | `file[0x40:]` (6 890 139 Б) |

Проверено на оригинале:
- `crc16(file[2:32]) == 0x8fd6`, `crc16(file[34:64]) == 0x890c`;
- `crc16(file[0x20:]) == 0xe7ce` (= content CRC `update_data`; включает 32-байтную запись `app_core` + замаскированное тело);
- `crc16(file[0x40:]) == 0xce1d` (= content CRC `app_core`, замаскированное тело).

Итог: **никакого CRC32 в заголовке нет** — `[0:4]` это два независимых CRC16-XMODEM (`[0:2]` — CRC самой записи, `[2:4]` — CRC содержимого).

## 2. Маска тела

- Заголовок `file[0x00:0x40]` — **не маскируется**.
- Тело: `file[0x40 + i] = decoded[i] ^ K[i % 262144]`, `K` — 256-КиБ поток из `gen_full_final.py`
  (8192 строк по 32 Б; `b[0]=0xFF^((8R)&0xFF)`, далее `b[j+1]=((b[j]<<1)&0xFF)^(0x21 if f_j(R) else 0)`).
- Генератор встроен в `ufw_tool.py` (`gen_keystream()`), период 262144 Б, XOR обратим.
- CRC в заголовке `.ufw` считаются по **замаскированным** байтам файла (как он лежит на диске/отдаётся по HTTP), не по расшифрованным.

## 3. Расшифрованное тело (`app_core`) — внутренние CRC16

`decoded-full.bin` — образ области `app_core`; начинается с 32-байтной записи `app_area_head` (тот же TOC-формат):

| Слот | Имя | `[0:2]` entry CRC | `[2:4]` content CRC | `[4:8]` | `[8:12]` | `[12:16]` flags | покрытие content CRC |
|---|---|---|---|---|---|---|---|
| `0x00` | `app_area_head` | `0xf990` | `0x1b1b` | `0x02000120` | `0x56f283` (конец области) | `0xff83` | `dec[0x20 : 0x56f283]` |
| `0x20` | `app.bin` | `0xb065` | `0x666d` | `0x120` | `0x56efe4` | `0xff82` | `dec[0x120 : 0x120+0x56efe4]` = `[0x120:0x56f104)` |
| `0x40` | `cfg_tool.bin` | `0x3789` | `0x2e75` | `0x56f104` | `0x17f` | `0xff82` | `dec[0x56f104 : 0x56f283]` |
| `0x60` | `VM` | `0xe273` | `0xffff` | `0xfae000` | `0x10000` | `0x8112` | нет (служебная) |
| `0x80` | `PRCT` | `0x62cb` | `0xffff` | `0` | `0xfae000` | `0x8292` | нет (служебная) |
| `0xa0` | `BTIF` | `0xbed9` | `0xffff` | `0xfbe000` | `0x1000` | `0x8192` | нет (служебная) |
| `0xc0` | `EXIF` | `0x4bf6` | `0xffff` | `0xfbf000` | `0x40000` | `0x18192` | нет (служебная) |

Проверено на реальных данных:
- entry CRC: для всех 7 записей `crc16(entry[2:32]) == entry[0:2]` — OK;
- `crc16(dec[0x120:0x56f104]) == 0x666d` (app.bin) — OK;
- `crc16(dec[0x56f104:0x56f283]) == 0x2e75` (cfg_tool.bin) — OK;
- `crc16(dec[0x20:0x56f283]) == 0x1b1b` (app_area_head) — OK.
  Это диапазон **от конца своей записи (0x20) до `size`=0x56f283 (начало следующей области `ui_res`)**, а не `offset+size`.
- `0xE0..0x11F` — добивка `0xFF`; `app.bin` лежит с `0x120`.
- С `0x56f283` идёт отдельная область `ui_res` (`dec[0x56f283:0x56f2a3]` — её head-запись: entry CRC `0x6902`, content CRC `0xfd28` = `crc16(dec[0x56f2a3 : 0x691722])`, `size=0x12249f`); в content CRC `app_area_head` она **не входит**.

### Что пересчитывается при изменении `app.bin`

1. `app.bin` entry (слот `0x20`):
   - `[2:4] = crc16(dec[0x120 : 0x56f104])`
   - `[0:2] = crc16(entry[2:32])`
2. `app_area_head` entry (слот `0x00`):
   - `[2:4] = crc16(dec[0x20 : 0x56f283])` (уже с новым `app.bin` entry!)
   - `[0:2] = crc16(entry[2:32])`
3. Внешний `.ufw`:
   - `app_core` entry: `[2:4] = crc16(masked_body)`, `[0:2] = crc16(entry[2:32])`, `[8:12] = len(dec)`
   - `update_data` entry: `[2:4] = crc16(app_core_entry + masked_body)`, `[0:2] = crc16(entry[2:32])`, `[8:12] = 0x40 + len(dec)`
   - `flags`, `offset`, `name_raw` берутся из оригинала без изменений.

## 4. Что проверяет пульт (по дизассемблеру)

Модуль `tt_host_ota` (строки в образе: `[tt_host_ota] ...`), парсер UFW-потока — функция `0x400df62` (VA, `app_dis.txt`):

1. На блоке с заголовком (первые 512 Б файла) копирует 32 Б записи и вызывает `0x40061e6`:
   `crc16(buf+2, 30)` (функция `0x400341e`, CRC16-XMODEM) сравнивается с `h[buf+0]` — **проверяется `[0:2]` entry CRC** (вызов в `0x400e3f6`). При несовпадении запись игнорируется.
2. Проверяет имя: `b[+16]=='u'` и `strcmp(+16, "update_data") == 0` (`0x400e2a4`–`0x400e2c4`). Строка `update_data` берётся как `0x2528340 + 7028`.
3. Читает `size = u32le(entry[8:12])`, санити-чек `(size-1)>>20 <= 6` (до ~7 МиБ), считает число 512-байтных блоков.
4. Вторую 32-байтную запись (`app_core`) парсер просто **пропускает** (флаг `b[ctx+3841]` → на первом payload-блоке берётся `r13+32`, 480 Б). Имя `"app_core"` в `tt_host_ota` не сравнивается, `flags [12:16]` не читаются. Но байты второй записи входят в содержимое `update_data`, поэтому её правка ломает content CRC `update_data`, если её не пересчитать.
5. Считает CRC потока полезной нагрузки аппаратной/библиотечной функцией `0x454938c` (seed 0, накопительно в `h[ctx+3868]`; вызов в `0x400e23e`). По завершении (`0x400e492`–`0x400e4a6`) сравнивает `calc = h[ctx+3868]` с `expect = h[ctx+3842]` (туда записывается content CRC из записи `update_data`, `[2:4]`). При расхождении — лог `"[tt_host_ota] crc err calc=0x%x expect=0x%x"` (строка `0x2533971`, вычисляется в `0x400dfac`–`0x400dfb4` как `0x2530340 + 13873`, печать в `0x400e4e4` через `0x4001a08`) и уход в ошибку `0x40073ca`.
   Таким образом, **content CRC `update_data` (`file[0x20:]`) проверяется**.
6. Лог `"[tt_host_ota] start lba=%u fat_size=%u payload=%u"` (`0x400e46a`, строка `0x2535277`) — отчёт о параметрах.
7. Имя файла: `0x400dd9a` проверяет наличие `"update-ota.ufw"` в URL/имени (`strstr`, `0x400ed23a`), `net_fopen`/`net_fclose`.

Внутренние CRC16 (`app_area_head`, `app.bin`, `cfg_tool.bin`) проверяются уже на стороне прошивальщика/обновления образа: та же проверка `0x40061e6` (`crc16(entry[2:32]) == entry[0:2]`) вызывается в 13 местах (например, `0x400650e`, `0x4006574`, `0x40067ec`, `0x4006b34`, `0x4006b8a`, `0x400b458`, `0x400b5ce`, `0x4084888`), там же разбираются head-записи `app_dir_head`/`app_dir_head2`/`app_area_head`. Поэтому после правки `app.bin` внутренние CRC16 обязательны.

**Критичные поля для модифицированного `.ufw`:**
- `update_data`: `[0:2]` entry CRC, имя `update_data`, `[2:4]` content CRC (`file[0x20:]`), `[8:12]` size (= размер файла).
- `app_core`: `[2:4]` content CRC (`file[0x40:]`), `[8:12]` size (= длина тела), `[0:2]` entry CRC; байты записи входят в content CRC `update_data`.
- `flags`/`offset`/`name_raw` — сохранять оригинальные.
- Внутри тела: `app.bin` entry `[2:4]`+`[0:2]`, `app_area_head` entry `[2:4]`+`[0:2]`.

## 5. Инструмент `ufw_tool.py`

```
python ufw_tool.py info <file.ufw>                      # разбор заголовка + все проверки CRC
python ufw_tool.py unpack <file.ufw> [-o decoded.bin] [--header-out header.bin]
python ufw_tool.py pack <decoded_mod.bin> -o <out.ufw> [--template orig.ufw] [--no-inner-fix] [--allow-resize]
python ufw_tool.py verify-inner <decoded.bin>           # проверить только внутренние CRC16
python ufw_tool.py fix-inner <decoded.bin> -o <fixed.bin>
python ufw_tool.py selftest [--orig <orig.ufw>]         # самопроверка
```

`pack` по умолчанию берёт шаблон `../../tilta-nano2-ota/update-ota-2.2.12.ufw` (flags/имена/offset), **автоматически пересчитывает внутренние CRC16** (`app.bin`, `app_area_head`, `ui_res` — если затронут) и все CRC/размеры заголовка `.ufw`, применяет маску и проверяет результат.

### Пример: модификация 1 байта в `app.bin`

```
python ufw_tool.py unpack update-ota-2.2.12.ufw -o decoded_full.bin
# ... патчим decoded_full.bin (например, байт по смещению 0x120 + off), сохраняем decoded_full_mod.bin ...
python ufw_tool.py pack decoded_full_mod.bin -o update-ota-2.2.12_mod.ufw
python ufw_tool.py info update-ota-2.2.12_mod.ufw
```

`pack` сам подправит `app.bin` entry, `app_area_head` entry и обе записи `.ufw` — вручную считать CRC не нужно.

### Самопроверка (`selftest`)

- `pack(unpack(orig)) == orig` — побайтовое совпадение (6 890 203 Б);
- изменение 1 байта в `app.bin` (`dec[0x10120] 0x00→0x01`): пересчитаны `app.bin` content CRC (`0x666d→0x440f`), `app_area_head` content/entry CRC (`0x1b1b→0x7ed3`, `0xf990→0x3b93`), `app_core` content/entry CRC и `update_data` content/entry CRC; `unpack(pack(mod))` совпадает с исправленным `mod`, все CRC16 OK;
- негативные тесты: порча байта тела ловится `app_core_content_crc`, порча имени — `entry1_crc16`.

## 6. Предупреждения

- Не меняйте длину расшифрованного тела без пересчёта смещений внутри образа (`cfg_tool.bin` идёт сразу после `app.bin`, `ui_res` — после `cfg_tool.bin`); `pack` по умолчанию откажется менять длину (есть `--allow-resize`, но он не пересчитывает внутренние offset'ы).
- `flags` записей и padding имён (`0xFF`) сохраняйте как в оригинале.
- CRC считаются по замаскированным байтам `.ufw`; не применяйте маску к заголовку (64 Б) и не сдвигайте начало маскированного тела (`0x40`).
- Файлы прошивки и производные — проприетарные, не публиковать.
