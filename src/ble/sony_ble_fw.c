/*
 * sony_ble_fw.c — Sony ZV-E1 BLE remote (REC toggle + ff02 status) for
 * Tilta Nucleus Nano II hand wheel (JieLi AC79NN, pi32v2).
 *
 * Built for the FIRMWARE's LE multi-client ABI (see work/le_client_map.md):
 *  - no ble_client_operation_table; direct calls to XIP functions
 *  - compact structs: client_match_cfg_t = 8 bytes, client_conn_cfg_t = 20 bytes,
 *    target_uuid_t = 40 bytes, CLIENT_MATCH_CONN_MAX = 1, SUPPORT_MAX_CLIENT = 1
 *  - client_conn_config is patched in the image at 0x0252BA7C (+ match cfg at
 *    SDRAM 0x04001048 <- decoded 0x55ED48, uuid table at 0x02526244).
 *
 * Hook: patched call sites of key_event_handler (0x020489a2): 0x02048c94,
 * 0x02048d0e, 0x02048d3a -> sony_key_event() wrapper.  The 4-byte instruction
 * that followed each call in the original code ([r8+0] = r5, r8=0x042e988c,
 * r5=desc) is emulated here.
 *
 * Live-verified on ZV-E1 (2026-12-26): writing 01 0f (RECORD_DOWN) to ff01
 * toggles movie recording; 01 0e (RECORD_UP) follows; ff02 notify `02 d5 20`
 * = recording, `02 d5 00` = stopped.  01 09 / 01 08 did NOT stop reliably.
 */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef unsigned long long u64;
typedef signed int s32;

/* ---------- XIP function addresses (resolved by linker --defsym) ---------- */
extern int printf(const char *fmt, ...);
extern int client_operation_send(u16 handle, u8 *data, u16 len, u8 att_op);
extern void bt_ble_scan_enable(u32 en);
extern void ble_client_module_enable(u8 en);
extern void ble_module_enable(u8 en);      /* XIP 0x0203d7d6: ble_trans_module_enable(en)+ble_client_module_enable(en) */
extern int get_ble_work_state(u8 cid);
extern void key_event_handler(void *desc, u32 key, u32 state, u32 a3, u32 a4, u32 a5);
extern void orig_ui_timer_30ms(void *arg); /* original 0x404a8a2 30-ms UI timer, XIP 0x0204a8a2 */

int sony_ble_zoom(u8 out, u8 down);         /* defined below (zoom section) */

/* ---------- SDRAM globals (0x042e9890 = app ctx anchor) ---------- */
#define G_CLIENT_CONFIG   (*(volatile u32 *)0x042e992c) /* +156: client_conn_cfg_t* */
#define G_CONN_HANDLE     (*(volatile u16 *)0x042e98f4) /* +100: client_con_handle[0] */
#define G_WORK_STATE      (*(volatile u8  *)0x042e9894) /* +4  : ble_work_state[0] */
#define G_CUR_CID         (*(volatile u8  *)0x042e9893) /* +3  : cur_dev_cid */
#define G_CUR_KEY_DESC    (*(volatile u32 *)0x042e988c) /* [r8+0] in key state machine */
#define G_CTX_REC_REQ     (*(volatile u32 *)0x042ebaac) /* ctx[2183]: record request 0/1 */
#define G_TARGET_WRITE_H  (*(volatile u16 *)0x042eb858) /* target_handle[0].write_handle */
#define G_TARGET_NOTIFY_H (*(volatile u16 *)0x042eb85c) /* target_handle[0].notify_handle */

#define CFG_XIP           0x0252BA7Cu
#define UUID_TABLE_XIP    0x02526244u
#define G_ROCKER          (*(volatile u32 *)0x042EBDB4u) /* 0x042e9890 + 9508: zoom/focus lever 0..4095, center 2048 */
#define G_BT_INIT_OK      (*(volatile u8  *)0x042E9944u) /* ctx+180: set to 1 by BT_STATUS_INIT_OK handler (0x40825dc) */

/* state lives in the 28-byte alignment gap between end of BSS (0x042fab24,
 * crt0 zero loop) and HEAP_BEGIN (0x042fab40); untouched by malloc. */
#define S ((volatile struct sony_state *)0x042fab24u)
struct sony_state {
    u32 magic;          /* 0x534E5931 */
    u16 conn_handle;
    u16 write_handle;
    u16 notify_handle;
    u8  connected;
    u8  ready;
    u8  pending;        /* 0 none, 1 desired stop, 2 desired start */
    u8  inited;
    u8  cam_rec;        /* 0 stopped, 1 recording, 2 unknown */
    u8  zoom_dir;       /* 0 idle, 1 zoom-in(tele), 2 zoom-out(wide) */
    u16 zoom_hold;      /* polls while zoom active (safety timeout) */
    u8  pad[10];        /* free for pc_link overlay (first byte = pc_link started flag at 0x042fab36) */
};
/* compile-time guard: state must fit the 28-byte gap before HEAP_BEGIN (0x042fab40) */
typedef char sony_state_size_check[(sizeof(struct sony_state) == 28) ? 1 : -1];

#define SONY_MAGIC 0x534E5931u
#define ATT_OP_WRITE 5

static void sony_st_init(void)
{
    if (S->magic != SONY_MAGIC) {
        int i;
        S->magic = SONY_MAGIC;
        S->conn_handle = 0;
        S->write_handle = 0;
        S->notify_handle = 0;
        S->connected = 0;
        S->ready = 0;
        S->pending = 0;
        S->inited = 0;
        S->cam_rec = 2;
        S->zoom_dir = 0;
        S->zoom_hold = 0;
        for (i = 0; i < 10; i++) S->pad[i] = 0;
    }
}

/* Resolve ff01 write handle: our event4 callback may not have matched (then S->write_handle
 * stays 0 while the firmware's own target_handle[0].write_handle is valid, which is why
 * REC worked via fallback in sony_send but zoom's readiness checks blocked it). */
static u16 sony_wh(void)
{
    u16 h = S->write_handle;
    if (!h) {
        h = G_TARGET_WRITE_H;
        if (h) S->write_handle = h;
    }
    return h;
}

void sony_ble_init(void)
{
    sony_st_init();
    G_CLIENT_CONFIG = CFG_XIP; /* patched config in image (Sony match/uuids/cbs) */
    S->inited = 1;
    printf("[SONY_BLE] init cfg=%x\n", (u32)CFG_XIP);
}

/* Replaces stock bt_ble_scan_disable (0x400a360), called at app_main tail right after
 * btstack init (0x400a4d2 call 0x45547f4): instead of disabling scan we mimic the manual
 * Bluetooth menu toggle (ble_module_enable(1): ble_trans_module_enable(1)+ble_client_module_enable(1)),
 * which is what actually powers/starts the BLE radio/scan after boot. */
void sony_bt_boot_hook(void)
{
    sony_st_init();
    if (!S->inited) sony_ble_init();
    ble_module_enable(1);
    printf("[SONY_BLE] boot bt enable\n");
}

/* The state lives in a 28-byte gap not zeroed by crt0; after a warm reboot the
 * old connected/ready flags may survive. Trust them only if the firmware's real
 * connection handle still matches. */
static void sony_revalidate(void)
{
    u16 h = G_CONN_HANDLE;
    if (S->connected) {
        if (h == 0 || S->conn_handle != h) {
            S->connected = 0;
            S->ready = 0;
            S->pending = 0;
            S->write_handle = 0;
            S->notify_handle = 0;
            S->conn_handle = 0;
            S->zoom_dir = 0;
            S->zoom_hold = 0;
        }
    } else if (S->ready) {
        S->ready = 0;
    }
    if (S->zoom_dir && (!S->connected || !S->ready || !sony_wh())) {
        S->zoom_dir = 0;
        S->zoom_hold = 0;
    }
}

/* Start scanning if the client is idle. Called on REC press / from rec(). */
void sony_ble_touch(void)
{
    u8 st;
    sony_st_init();
    if (!S->inited) sony_ble_init();
    sony_revalidate();
    if (S->connected || S->ready) return;
    st = G_WORK_STATE;
    if (st == 64 || st == 65 || st == 66 || st == 3 || st == 4) {
        /* already scanning (64), creating conn (65), cancel (66), connected (3), disconnecting (4) */
        return;
    }
    G_CLIENT_CONFIG = CFG_XIP;
    ble_client_module_enable(1);
    printf("[SONY_BLE] scan start (st=%d)\n", (int)st);
}

static int sony_send(const u8 *buf, u16 len)
{
    u16 h = sony_wh();
    int r;
    if (!h) {
        printf("[SONY_BLE] no write handle\n");
        return -2;
    }
    r = client_operation_send(h, (u8 *)buf, len, ATT_OP_WRITE);
    return r;
}

/* Toggle movie recording on ZV-E1: 01 0f (RECORD_DOWN) + 01 0e (RECORD_UP). */
static int sony_toggle(void)
{
    u8 c1[2];
    u8 c2[2];
    int r, r2;
    c1[0] = 0x01; c1[1] = 0x0f;
    c2[0] = 0x01; c2[1] = 0x0e;
    r = sony_send(c1, 2);
    r2 = sony_send(c2, 2);
    printf("[SONY_BLE] toggle -> %d,%d\n", r, r2);
    return r;
}

/* Called from the REC key single-click (down = new desired record state 1/0). */
int sony_ble_rec(u8 down)
{
    sony_st_init();
    if (!S->inited) sony_ble_init();
    sony_revalidate();
    if (!S->connected || !S->ready) {
        S->pending = down ? 2 : 1;
        printf("[SONY_BLE] rec %d pending (c=%d r=%d)\n", (int)down, (int)S->connected, (int)S->ready);
        /* NOTE: do NOT call sony_ble_touch() here: sony_key_event runs in timer ISR context,
         * BLE stack calls are not allowed there. The 30-ms timer (sony_auto_tick) will connect. */
        return -1;
    }
    S->pending = 0;
    if (S->cam_rec < 2 && S->cam_rec == down) {
        printf("[SONY_BLE] rec %d already, skip\n", (int)down);
        return 0;
    }
    return sony_toggle();
}

/* Event callback: event, packet, size (called via client_conn_cfg_t->event_callback). */
void sony_event_cb(u32 event, u8 *packet, int size)
{
    (void)size;
    sony_st_init();
    if (event == 1) {
        printf("[SONY_BLE] match dev\n");
    } else if (event == 2) {
        S->connected = 1;
        S->conn_handle = G_CONN_HANDLE;
        printf("[SONY_BLE] connected h=%x\n", (u32)S->conn_handle);
    } else if (event == 3) {
        S->connected = 0;
        S->ready = 0;
        S->write_handle = 0;
        S->notify_handle = 0;
        S->conn_handle = 0;
        printf("[SONY_BLE] disconnect\n");
    } else if (event == 4) {
        u32 su;
        u16 vh;
        if (!packet) return;
        su = *(u32 *)packet;
        vh = *(u16 *)(packet + 4);
        /* uuid table layout (v2): [0] ff01 chr16, [1] ff01 chr128, [2] ff02 chr16, [3] ff02 chr128 */
        if (su == UUID_TABLE_XIP || su == UUID_TABLE_XIP + 40u) S->write_handle = vh;
        else if (su == UUID_TABLE_XIP + 80u || su == UUID_TABLE_XIP + 120u) S->notify_handle = vh;
        printf("[SONY_BLE] uuid %x h=%x\n", su, (u32)vh);
    } else if (event == 5) {
        S->ready = 1;
        if (!S->conn_handle) S->conn_handle = G_CONN_HANDLE;
        printf("[SONY_BLE] ready h=%x w=%x n=%x\n",
               (u32)S->conn_handle, (u32)S->write_handle, (u32)S->notify_handle);
        if (S->pending) {
            u8 down = (S->pending == 2) ? 1 : 0;
            S->pending = 0;
            if (!(S->cam_rec < 2 && S->cam_rec == down)) sony_toggle();
        }
    }
}

/* Report callback: att_data_report_t { u16 type; u16 value_handle; u16 offset;
 * u16 blob_length; u8 *blob; u16 conn_handle; } */
void sony_report_cb(void *report, void *uuid)
{
    u8 *blob;
    u16 len;
    (void)uuid;
    if (!report) return;
    sony_st_init();
    blob = *(u8 **)((u8 *)report + 8);
    len = *(u16 *)((u8 *)report + 6);
    if (!blob || len < 3) return;
    if (blob[0] == 0x02 && blob[1] == 0xd5) {
        S->cam_rec = (blob[2] & 0x20) ? 1 : 0;
        printf("[SONY_BLE] cam rec=%d\n", (int)S->cam_rec);
    }
}

/* Wrapper installed at key_event_handler call sites (state=1/2/3 calls).
 * IMPORTANT: key_event_handler runs in the timer ISR (0x4075630 -> call r1), so this
 * function must never sleep, create tasks or call BLE-stack APIs; only queue state. */
void sony_key_event(void *desc, u32 key, u32 state, u32 a3, u32 a4, u32 a5)
{
    key_event_handler(desc, key, state, a3, a4, a5);
    G_CUR_KEY_DESC = (u32)desc; /* emulate [r8+0]=r5 (r8=0x042e988c) */
    if (key == 0) {             /* REC */
        if (state == 2 && a5 == 1) { /* single click (KEY_MULTIPLE_PRESSED, times=1) */
            u8 down = (G_CTX_REC_REQ != 0) ? 1 : 0; /* already toggled by handler */
            sony_ble_rec(down);
        }
    }
}

/* ---------- Zoom via rocker (lever from Hand Wheel-S, NWSD) ----------
 * Rocker value in [0x042e9890+9508] = 0..4095, center 2048.
 * Sony ZV-E1 ff01 zoom jog (alpharemote / swremote; 0x6a..0x6d are FOCUS, not zoom!):
 *   Zoom Tele (in)  down 02 45 <speed 0x10..0x8f>, up 02 44 00
 *   Zoom Wide (out) down 02 47 <speed 0x10..0x8f>, up 02 46 00
 * Direction (which side of the lever = tele) not visually confirmed yet;
 * flip SONY_ZOOM_INVERT if needed.
 */
#define SONY_ZOOM_INVERT 0
#define SONY_ZOOM_DEADZONE 150
#define SONY_ZOOM_HYST     90
#define SONY_ZOOM_MAX_POLLS 120   /* ~3.6 s at 30 ms timer: safety stop if rocker freezes */

int sony_ble_zoom(u8 out, u8 down)
{
    u8 cmd[3];
    cmd[0] = 0x02;
    if (out) {
        cmd[1] = down ? 0x47 : 0x46;   /* Zoom Wide (out) press/release */
        cmd[2] = down ? 0x20 : 0x00;
    } else {
        cmd[1] = down ? 0x45 : 0x44;   /* Zoom Tele (in) press/release */
        cmd[2] = down ? 0x20 : 0x00;
    }
    return sony_send(cmd, 3);
}

/* Core zoom state machine for a given rocker value r (0..4095, center 2048):
 * sends only on state transitions. */
static void sony_zoom_apply(u32 r)
{
    s32 d;
    u8 want = 0;
    u8 cur = S->zoom_dir;
    if (cur != 0 && (!S->connected || !S->ready || !sony_wh())) {
        S->zoom_dir = 0;
        S->zoom_hold = 0;
        return;
    }
    if (r > 0 && r < 4096) {
        d = (s32)r - 2048;
#if SONY_ZOOM_INVERT
        d = -d;
#endif
        if (cur == 1) {
            want = (d < SONY_ZOOM_HYST) ? 0 : 1;
        } else if (cur == 2) {
            want = (d > -SONY_ZOOM_HYST) ? 0 : 2;
        } else {
            if (d > SONY_ZOOM_DEADZONE) want = 1;
            else if (d < -SONY_ZOOM_DEADZONE) want = 2;
        }
    }
    if (want == cur) return;
    if (want != 0 && (!S->connected || !S->ready || !sony_wh())) {
        S->zoom_dir = 0;
        S->zoom_hold = 0;
        return;
    }
    if (cur == 1) sony_ble_zoom(0, 0);      /* tele up */
    else if (cur == 2) sony_ble_zoom(1, 0); /* wide up */
    if (want == 1) sony_ble_zoom(0, 1);     /* tele down */
    else if (want == 2) sony_ble_zoom(1, 1);/* wide down */
    S->zoom_dir = want;
    S->zoom_hold = 0;
    printf("[SONY_BLE] zoom %d (r=%d)\n", (int)want, (int)r);
}

/* Write raw bytes to the camera characteristic (ff01) — for pc_link RAW command. */
int sony_ble_raw(const u8 *buf, u16 len)
{
    sony_st_init();
    if (!S->inited) sony_ble_init();
    sony_revalidate();
    if (!S->connected || !S->ready || !sony_wh()) return -1;
    return sony_send(buf, len);
}

void sony_zoom_poll(void)
{
    u8 cur;
    sony_st_init();
    sony_revalidate();
    sony_zoom_apply(G_ROCKER);
    cur = S->zoom_dir;
    if (cur != 0) {
        /* still held: safety stop if the rocker value freezes active */
        S->zoom_hold++;
        if (S->zoom_hold > SONY_ZOOM_MAX_POLLS) {
            if (S->connected && S->ready && sony_wh()) {
                if (cur == 1) sony_ble_zoom(0, 0);
                else sony_ble_zoom(1, 0);
            }
            S->zoom_dir = 0;
            S->zoom_hold = 0;
            printf("[SONY_BLE] zoom timeout\n");
        }
    } else {
        S->zoom_hold = 0;
    }
}

/* Hook replacing the NWSD parser's rocker store at 0x404ca4 (decoded 0x44ca4..0x44ca9:
 *   d8 ec 9b 02  = [r9+r2<<2] = r0   (ctx[2377] = rocker)
 *   40 21        = r0 = 1
 * ). In: r0 = rocker, r1 = flags, r9 = ctx. Returns u64 -> r0=1, r1=flags preserved,
 * so the following parser code (r2 = r0 & ~r1; ...) continues unchanged. */
u64 sony_zoom_feed(u32 rocker, u32 flags)
{
    sony_st_init();
    sony_revalidate();
    G_ROCKER = rocker;
    sony_zoom_apply(rocker);
    return ((u64)flags << 32) | 1u;
}

/* Auto-start: called from the 30-ms UI timer (runs in app_main task context, NOT ISR).
 * The BT_STATUS_INIT_OK handler (0x40825dc) does not run at boot in this image, so
 * G_BT_INIT_OK stays 0; instead we mimic the manual Bluetooth menu toggle after a
 * ~3 s boot delay: ble_module_enable(1) = ble_trans_module_enable(1)+ble_client_module_enable(1).
 * Retries every ~3 s until the LE client leaves IDLE (state 64=SCAN, 65/66, 3/4). */
void sony_auto_tick(void)
{
    u8 st;
    u16 t;
    sony_st_init();
    if (!S->inited) sony_ble_init();
    sony_revalidate();
    if (S->connected || S->ready) return;
    t = (u16)((u16)S->pad[0] | ((u16)S->pad[1] << 8));
    if (t < 0xFFFF) {
        t++;
        S->pad[0] = (u8)t;
        S->pad[1] = (u8)(t >> 8);
    }
    if (t < 10) return;               /* ~3 s after boot (30-tick timer = ~300 ms) */
    if (((t - 10) % 10) != 0) return; /* retry every ~3 s */
    st = G_WORK_STATE;
    if (st == 64 || st == 65 || st == 66 || st == 3 || st == 4) return;
    G_CLIENT_CONFIG = CFG_XIP;
    ble_module_enable(1);
    printf("[SONY_BLE] auto enable (st=%d t=%d)\n", (int)st, (int)t);
}

/* Replacement callback for the 30-ms UI timer (patched literal at decoded 0x46988,
 * originally 0x0204a8a2): auto-start scan, poll rocker for Sony zoom, then call
 * the original timer. */
void sony_zoom_tick(void *arg)
{
    sony_auto_tick();
    sony_zoom_poll();
    orig_ui_timer_30ms(arg);
}
