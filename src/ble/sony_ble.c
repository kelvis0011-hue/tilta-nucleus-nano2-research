/*
 * sony_ble.c — модуль Sony BLE Remote (REC/FOCUS/ZOOM) для Tilta Nucleus Nano II (JieLi AC79NN).
 *
 * Использует SDK-шный LE multi-client (apps/common/ble/multi_demo/le_multi_client.c):
 *   struct ble_client_operation_t *api = ble_get_client_operation_table();
 *   api->init_config(0, &sony_conn_cfg);    // задать конфиг (до bt_multi_client_init/scan)
 *   api->opt_comm_send_ext(conn_handle, value_handle, data, len, ATT_OP_WRITE);
 *   api->scan_enable(0, 1) / disconnect(0) / set_force_search(...)
 *
 * Особенности SDK (проверено по исходнику le_multi_client.c AC79NN SDK V1.1.0):
 *  - check_device_is_match(): жёсткое сравнение (size == compare_data_len && memcmp == 0).
 *    BY_NAME  — имя из AD (complete/shortened local name), байты как в AD ("ZV-E1").
 *    BY_ADDRESS — 6 байт адреса; порядок в SDK-комментарии "由高到低位" (display order),
 *                 но на всякий случай задаём оба порядка в двух слотах (3 слота максимум).
 *    BY_TAG   — payload manufacturer-specific AD включая company id (2d 01 ...), длина должна
 *               совпадать точно; полный payload ZV-E1 не зафиксирован, поэтому не используем.
 *  - bonding_flag=1 + security_en=1: pairing Just Works (SM_EVENT_JUST_WORKS_REQUEST
 *    подтверждается автоматически), после HCI_EVENT_ENCRYPTION_CHANGE запускается
 *    поиск сервисов; bond пишется в VM (CFG_BLE_MODE_INFO) при encryption change.
 *  - После завершения поиска профиля SDK сам запускает scan на другом idle-слоте
 *    (ble_enable_new_dev_scan) — сканирование остаётся активным.
 *  - Клиент (CLI_EVENT_MATCH_UUID) отдаёт opt_handle_t{search_uuid, value_handle}.
 *  - CLI_EVENT_CONNECTED: packet = HCI_SUBEVENT_LE_CONNECTION_COMPLETE,
 *    conn_handle = packet[4] | packet[5]<<8 (little_endian_read_16(packet,4)),
 *    peer addr type = packet[7], addr = packet[8..13].
 *
 * Sony ZV-E1 (проверено с ПК, bleak): GATT service 8000ff00-ff00-ffff-ffff-ffffffffffff,
 * char ff01 (write, ATT_PROPERTY_WRITE=0x08, value handle 0x2d), команды:
 *   01 09 start rec, 01 08 stop rec, 01 07/01 06 focus near/far (0x0701/0x0601).
 *   Зум (JJC/YSG05S, не проверено на ZV-E1): 02 6d 20 in-down, 02 6c 00 in-up,
 *   02 6b 20 out-down, 02 6a 00 out-up.
 */
#include <stdint.h>
#include <string.h>

#include "typedef.h"
#include "app_config.h"
#include "system/includes.h"
#include "btstack/btstack_task.h"
#include "btstack/bluetooth.h"
#include "btstack/le/le_user.h"
#include "le_net_central.h"

#define LOG_TAG "[SONY_BLE] "
#define sony_log(fmt, ...)  printf(LOG_TAG fmt "\n", ## __VA_ARGS__)

/* ---------- Sony ZV-E1: фильтр устройств ---------- */

/* Имя камеры по умолчанию (complete local name в AD). */
static const u8 sony_dev_name[] = "ZV-E1";

/* Публичный BLE-адрес камеры пользователя (11:22:33:44:55:AA).
   Локальная конфигурация; не публиковать в открытых документах.
   Оба порядка байт: display (high-to-low) и reverse — какой-то из них совпадёт
   с report_pt->address из стека (см. комментарий в le_net_central.h). */
static const u8 sony_addr_be[6] = { 0x70, 0x87, 0xA7, 0x26, 0x3C, 0x42 };
static const u8 sony_addr_le[6] = { 0x42, 0x3C, 0x26, 0xA7, 0x87, 0x70 };

static const client_match_cfg_t sony_match_cfg_name = {
    .create_conn_mode = CLI_CREAT_BY_NAME,
    .bonding_flag = 1,
    .compare_data_len = sizeof(sony_dev_name) - 1,
    .compare_data = sony_dev_name,
};

static const client_match_cfg_t sony_match_cfg_addr_be = {
    .create_conn_mode = CLI_CREAT_BY_ADDRESS,
    .bonding_flag = 1,
    .compare_data_len = 6,
    .compare_data = sony_addr_be,
};

static const client_match_cfg_t sony_match_cfg_addr_le = {
    .create_conn_mode = CLI_CREAT_BY_ADDRESS,
    .bonding_flag = 1,
    .compare_data_len = 6,
    .compare_data = sony_addr_le,
};

/* ---------- Sony ZV-E1: GATT ---------- */

/* 8000ff00-ff00-ffff-ffff-ffffffffffff в ATT/LE-порядке байт:
   00 ff 00 80 00 ff ff ff ff ff ff ff ff ff ff ff (совпадает с services.uuid128). */
#define SONY_SVC_UUID128_BYTES \
    0x00, 0xff, 0x00, 0x80, 0x00, 0xff, 0xff, 0xff, \
    0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff

static const target_uuid_t sony_search_uuid_table[] = {
    {
        .services_uuid16 = 0,                 /* 0 => используется services_uuid128 */
        .characteristic_uuid16 = 0xff01,      /* char 0000ff01-0000-1000-8000-00805f9b34fb */
        .services_uuid128 = { SONY_SVC_UUID128_BYTES },
        .opt_type = ATT_PROPERTY_WRITE,       /* ff01 properties = 0x08 (write w/ response) */
    },
};

/* alternate-конфиг под 2-й и 3-й слоты: тот же UUID, чтобы не дублировать */
static const target_uuid_t sony_search_uuid_table2[] = {
    {
        .services_uuid16 = 0,
        .characteristic_uuid16 = 0xff01,
        .services_uuid128 = { SONY_SVC_UUID128_BYTES },
        .opt_type = ATT_PROPERTY_WRITE,
    },
};

/* forward */
static void sony_report_data_cb(att_data_report_t *report, const target_uuid_t *uuid);
static void sony_event_cb(le_client_event_e event, u8 *packet, int size);

static const client_conn_cfg_t sony_conn_cfg = {
    .match_dev_cfg = {
        &sony_match_cfg_name,
        &sony_match_cfg_addr_be,
        &sony_match_cfg_addr_le,
    },
    .security_en = 1,                         /* pairing + encryption (Just Works) */
    .search_uuid_cnt = 1,
    .search_uuid_table = sony_search_uuid_table,
    .report_data_callback = sony_report_data_cb,
    .event_callback = sony_event_cb,
};

/* ---------- состояние ---------- */

struct ble_client_operation_t;

extern struct ble_client_operation_t *ble_get_client_operation_table(void);

static const struct ble_client_operation_t *sony_api;
static volatile u16 sony_conn_handle;     /* conn handle текущего соединения */
static volatile u16 sony_write_handle;    /* value handle ff01 */
static volatile u8  sony_ready;           /* профиль найден (можно писать) */
static volatile u8  sony_connected;
static volatile u8  sony_started;         /* init_config выполнен */
static volatile u8  sony_pending;         /* 0 нет, 1 pending start, 2 pending stop */
static volatile u32 sony_pending_tick;

/* ---------- callbacks ---------- */

static void sony_report_data_cb(att_data_report_t *report, const target_uuid_t *uuid)
{
    (void)uuid;
    sony_log("data: type=%02x handle=%04x len=%u",
             report->packet_type, report->value_handle, report->blob_length);
}

static void sony_event_cb(le_client_event_e event, u8 *packet, int size)
{
    switch (event) {
    case CLI_EVENT_MATCH_DEV:
        sony_log("match dev");
        break;
    case CLI_EVENT_CONNECTED:
        if (packet && size >= 6) {
            sony_conn_handle = (u16)(packet[4] | (packet[5] << 8));
        }
        sony_connected = 1;
        sony_log("connected handle=%04x", sony_conn_handle);
        break;
    case CLI_EVENT_DISCONNECT:
        sony_connected = 0;
        sony_ready = 0;
        sony_write_handle = 0;
        sony_conn_handle = 0;
        sony_log("disconnect");
        break;
    case CLI_EVENT_MATCH_UUID: {
        opt_handle_t *opt = (opt_handle_t *)packet;
        if (opt && (opt->search_uuid == &sony_search_uuid_table[0] ||
                    opt->search_uuid == &sony_search_uuid_table2[0])) {
            sony_write_handle = opt->value_handle;
            sony_log("ff01 value_handle=%04x", sony_write_handle);
        }
        break;
    }
    case CLI_EVENT_SEARCH_PROFILE_COMPLETE:
        sony_ready = 1;
        sony_log("profile complete handle=%04x", sony_write_handle);
        break;
    default:
        break;
    }
}

/* ---------- public API ---------- */

/* Вызывать ДО bt_multi_client_init()/сканирования (или при старте приложения). */
void sony_ble_init(void)
{
    sony_api = ble_get_client_operation_table();
    if (sony_api && sony_api->init_config) {
        sony_api->init_config(0, (void *)&sony_conn_cfg);
        sony_started = 1;
    }
    sony_log("init api=%p", (void *)sony_api);
}

/* Включить/поднять сканирование (например, при выборе Sony или первой ошибке REC). */
void sony_ble_start(void)
{
    if (!sony_api) sony_ble_init();
    if (!sony_api) return;
    if (sony_connected) return;
    if (sony_api->set_force_search) sony_api->set_force_search(0, -100);
    if (sony_api->scan_enable) sony_api->scan_enable(0, 1);
}

void sony_ble_stop(void)
{
    if (sony_api && sony_api->disconnect) sony_api->disconnect(0);
    sony_connected = 0;
    sony_ready = 0;
    sony_write_handle = 0;
    sony_conn_handle = 0;
}

/* Низкоуровневая запись в ff01. 2-3 байта. ATT_OP_WRITE = write request (с ответом). */
static int sony_ble_write(const u8 *data, u16 len)
{
    if (!sony_api || !sony_ready || !sony_write_handle || !sony_conn_handle) {
        return -1;
    }
    if (sony_api->opt_comm_send_ext) {
        return sony_api->opt_comm_send_ext(sony_conn_handle, sony_write_handle,
                                           (u8 *)data, len, ATT_OP_WRITE);
    }
    if (sony_api->opt_comm_send) {
        return sony_api->opt_comm_send(sony_write_handle, (u8 *)data, len, ATT_OP_WRITE);
    }
    return -1;
}

/* REC: down=1 -> 0x0901 (01 09) start; down=0 -> 0x0801 (01 08) stop. */
int sony_ble_rec(u8 down)
{
    u8 cmd[2];
    int ret;
    cmd[0] = 0x01;
    cmd[1] = down ? 0x09 : 0x08;
    ret = sony_ble_write(cmd, 2);
    if (ret < 0) {
        /* не готовы: попробуем поднять сканирование; при желании можно запомнить команду */
        sony_log("rec %s: not ready (conn=%04x ready=%d handle=%04x)",
                 down ? "START" : "STOP", sony_conn_handle, sony_ready, sony_write_handle);
        if (!sony_connected) sony_ble_start();
        return ret;
    }
    sony_log("rec %s -> %d", down ? "START" : "STOP", ret);
    return ret;
}

int sony_ble_focus(u8 near_dir)
{
    u8 cmd[2];
    cmd[0] = 0x01;
    cmd[1] = near_dir ? 0x07 : 0x06; /* 0x0701 FOCUS_NEAR(down) / 0x0601 FOCUS_FAR(up) */
    return sony_ble_write(cmd, 2);
}

/* Зум (JJC RMT-P1BT / YSG05S; 3 байта; на ZV-E1 не проверено):
   in_down = 02 6d 20, in_up = 02 6c 00, out_down = 02 6b 20, out_up = 02 6a 00 */
int sony_ble_zoom(u8 out, u8 down)
{
    u8 cmd[3];
    cmd[0] = 0x02;
    if (out) {
        cmd[1] = down ? 0x6b : 0x6a;
        cmd[2] = down ? 0x20 : 0x00;
    } else {
        cmd[1] = down ? 0x6d : 0x6c;
        cmd[2] = down ? 0x20 : 0x00;
    }
    return sony_ble_write(cmd, 3);
}

/* Периодический вызов (например, из таймера/задачи): вызовет sony_ble_start(),
   если соединения нет, и отправит отложенную команду, когда модуль готов. */
void sony_ble_tick(void)
{
    if (sony_ready && sony_connected && sony_write_handle) {
        if (sony_pending) {
            u8 down = (sony_pending == 1);
            sony_pending = 0;
            sony_ble_rec(down);
        }
        return;
    }
    if (!sony_connected) {
        sony_ble_start();
    }
}
