/*
 * pc_link_udp.c — minimal, safe UDP control link for Tilta Nucleus Nano II (AC79NN/WL82).
 * Base: v2 (REC + manual Bluetooth). Started once from app_main tail hook (0xa360 -> pc_boot_hook).
 * Task waits ctx[1970]==5 (Wi-Fi connected; user enables Wi-Fi in menu), then binds UDP 47600.
 * Replies are sent unicast to PC 192.0.2.10:47601 (no broadcast/setsockopt needed).
 * No printf, no setsockopt, no fcntl; stack 16 KB; no .bss/.data.
 * Protocol: "PCL1 <seq> <cmd> [args]\n" -> "PCL1 <seq> OK {json}\n" / "ERR <text>\n"
 */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef signed int s32;

extern int os_task_create(const char *name, int prio, int stk_size, void *parm, void (*entry)(void *), int q_size);
extern void os_time_dly(int ticks);
extern void sony_ble_init(void);
extern int sony_ble_rec(u8 down);
extern void sony_ble_touch(void);
extern int sony_ble_zoom(u8 out, u8 down);
extern int sony_ble_raw(const u8 *buf, u16 len);
extern void ble_module_enable(u8 en);

extern int lwip_socket(int type, int a, int b);
extern int lwip_bind(int s, const void *name, int namelen);
extern int lwip_recvfrom(int s, void *mem, int len, int flags, void *from, int *fromlen);
extern int lwip_sendto(int s, const void *data, int size, int flags, const void *to, int tolen);
extern int lwip_close(int s);

#define PC_PORT       47600
#define PC_REPLY_PORT 47601
#define PC_IP_BE      0xc0a8017au /* 192.0.2.10 */
#define MSG_DONTWAIT_ 0x08

#define NET_STATE    (*(volatile u32 *)0x042EB758u)
#define G_WORK_STATE (*(volatile u8  *)0x042E9894u)
#define G_SCAN_CTRL  (*(volatile u8  *)0x042E9930u)
#define G_CTX_REC_REQ (*(volatile u32 *)0x042EBAACu)
#define G_ROCKER     (*(volatile u32 *)0x042EBDB4u)

struct sony_view {
    u32 magic;
    u16 conn_handle;
    u16 write_handle;
    u16 notify_handle;
    u8  connected;
    u8  ready;
    u8  pending;
    u8  inited;
    u8  cam_rec;
    u8  zoom_dir;
    u16 zoom_hold;
    u8  pad[10];
};
#define S ((volatile struct sony_view *)0x042fab24u)
#define PC_STARTED (S->pad[0])

#define PC_RING_N 16

struct pcl_ctx {
    char rx[160];
    char tx[400];
    u16 ring[PC_RING_N][3];
    u16 nring;
    u16 rsv;
    u32 cmds;
    s32 last_rc;
    u8 enabled;
    u8 stage;
    u8 pad[2];
};

static void pz(void *p, int n)
{
    u8 *q = (u8 *)p;
    while (n-- > 0) *q++ = 0;
}

static char *put_s(char *p, const char *s)
{
    while (*s) *p++ = *s++;
    return p;
}

static char *put_u(char *p, u32 v)
{
    char t[10];
    int i = 0;
    if (!v) { *p++ = '0'; return p; }
    while (v) { t[i++] = (char)('0' + (v % 10u)); v /= 10u; }
    while (i > 0) *p++ = t[--i];
    return p;
}

static char *put_s32(char *p, s32 v)
{
    if (v < 0) { *p++ = '-'; return put_u(p, (u32)(-v)); }
    return put_u(p, (u32)v);
}

static char *put_kv(char *p, const char *k, u32 v)
{
    *p++ = ','; *p++ = '"';
    p = put_s(p, k);
    *p++ = '"'; *p++ = ':';
    return put_u(p, v);
}

static int ieq_n(const char *a, int alen, const char *b)
{
    int i;
    for (i = 0; i < alen; i++) {
        u8 ca = (u8)a[i], cb = (u8)b[i];
        if (!cb) return 0;
        if (ca >= 'A' && ca <= 'Z') ca = (u8)(ca + 32);
        if (cb >= 'A' && cb <= 'Z') cb = (u8)(cb + 32);
        if (ca != cb) return 0;
    }
    return b[alen] == 0;
}

static void rlog(struct pcl_ctx *c, u16 tag, u16 a, u16 b)
{
    u16 slot = (u16)(c->nring & (PC_RING_N - 1));
    c->ring[slot][0] = tag;
    c->ring[slot][1] = a;
    c->ring[slot][2] = b;
    c->nring++;
}

static void mk_sa(u8 *sa, u16 port, u32 addr_be)
{
    int i;
    for (i = 0; i < 16; i++) sa[i] = 0;
    sa[0] = 16;
    sa[1] = 2;
    sa[2] = (u8)(port >> 8);
    sa[3] = (u8)(port & 0xff);
    sa[4] = (u8)(addr_be >> 24);
    sa[5] = (u8)(addr_be >> 16);
    sa[6] = (u8)(addr_be >> 8);
    sa[7] = (u8)(addr_be & 0xff);
}

static int hexval(u8 c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static void send_reply(int fd, struct pcl_ctx *c, const char *seq, int seqlen, int ok, const char *body, int blen)
{
    u32 saw[4];
    u8 *sa = (u8 *)saw;
    char *p = c->tx;
    int len, i;
    p = put_s(p, "PCL1 ");
    for (i = 0; i < seqlen && i < 10; i++) *p++ = seq[i];
    *p++ = ' ';
    p = put_s(p, ok ? "OK " : "ERR ");
    if (body && blen > 0) {
        int maxb = (int)(c->tx + (int)sizeof(c->tx) - 2 - p);
        if (blen > maxb) blen = maxb;
        for (i = 0; i < blen; i++) p[i] = body[i];
        p += blen;
    }
    *p++ = '\n';
    *p = 0;
    len = (int)(p - c->tx);
    mk_sa(sa, PC_REPLY_PORT, PC_IP_BE);
    lwip_sendto(fd, c->tx, len, 0, sa, 16);
}

static int build_status(struct pcl_ctx *c, char *tx)
{
    char *p = tx;
    p = put_s(p, "{\"ok\":true,\"v\":2,\"stage\":");
    p = put_u(p, (u32)c->stage);
    p = put_kv(p, "net", (u32)NET_STATE);
    p = put_kv(p, "ws", (u32)G_WORK_STATE);
    p = put_kv(p, "scan", (u32)G_SCAN_CTRL);
    p = put_kv(p, "conn", (u32)S->connected);
    p = put_kv(p, "ready", (u32)S->ready);
    p = put_kv(p, "ch", (u32)S->conn_handle);
    p = put_kv(p, "wh", (u32)S->write_handle);
    p = put_kv(p, "nh", (u32)S->notify_handle);
    p = put_kv(p, "cam", (u32)S->cam_rec);
    p = put_kv(p, "pend", (u32)S->pending);
    p = put_kv(p, "rec", (u32)G_CTX_REC_REQ);
    p = put_kv(p, "zd", (u32)S->zoom_dir);
    p = put_kv(p, "rock", (u32)G_ROCKER);
    p = put_kv(p, "cmds", c->cmds);
    p = put_kv(p, "rc", (u32)c->last_rc);
    *p++ = '}';
    *p = 0;
    return (int)(p - tx);
}

static int handle_cmd(int fd, struct pcl_ctx *c, const char *seq, int seqlen, char *cmd, int clen)
{
    char body[280];
    char *p;
    int rc = 0;
    while (clen > 0 && (cmd[clen - 1] == ' ' || cmd[clen - 1] == '\r' || cmd[clen - 1] == '\n')) clen--;
    cmd[clen] = 0;
    c->cmds++;
    if (clen == 0) { send_reply(fd, c, seq, seqlen, 0, "empty", 5); return 0; }
    {
        int vlen = 0;
        char *args;
        while (vlen < clen && cmd[vlen] != ' ') vlen++;
        args = cmd + vlen;
        while (*args == ' ') args++;

        if (ieq_n(cmd, vlen, "ping")) {
            send_reply(fd, c, seq, seqlen, 1, "{\"pong\":1,\"v\":2}", 18);
        } else if (ieq_n(cmd, vlen, "status")) {
            int n = build_status(c, body);
            send_reply(fd, c, seq, seqlen, 1, body, n);
        } else if (ieq_n(cmd, vlen, "log")) {
            u32 total = c->nring;
            int avail = (total > PC_RING_N) ? PC_RING_N : (int)total;
            int i;
            p = put_s(body, "{\"ok\":true,\"n\":");
            p = put_u(p, (u32)avail);
            p = put_s(p, ",\"ev\":[");
            for (i = 0; i < avail; i++) {
                u32 slot = (total - (u32)avail + (u32)i) & (PC_RING_N - 1);
                if (i) *p++ = ',';
                *p++ = '[';
                p = put_u(p, c->ring[slot][0]); *p++ = ',';
                p = put_u(p, c->ring[slot][1]); *p++ = ',';
                p = put_u(p, c->ring[slot][2]);
                *p++ = ']';
            }
            *p++ = ']'; *p++ = '}'; *p = 0;
            send_reply(fd, c, seq, seqlen, 1, body, (int)(p - body));
        } else if (ieq_n(cmd, vlen, "rec")) {
            u8 down;
            if (args[0] == '1') down = 1;
            else if (args[0] == '0') down = 0;
            else down = (S->cam_rec == 1) ? 0 : 1;
            rc = sony_ble_rec(down);
            c->last_rc = rc;
            rlog(c, 8, down, (u16)rc);
            p = put_s(body, "{\"ok\":true,\"want\":");
            p = put_u(p, down);
            p = put_kv(p, "rc", (u32)rc);
            p = put_kv(p, "cam", (u32)S->cam_rec);
            p = put_kv(p, "pend", (u32)S->pending);
            p = put_kv(p, "conn", (u32)S->connected);
            p = put_kv(p, "ready", (u32)S->ready);
            *p++ = '}'; *p = 0;
            send_reply(fd, c, seq, seqlen, 1, body, (int)(p - body));
        } else if (ieq_n(cmd, vlen, "scan")) {
            sony_ble_touch();
            rlog(c, 9, (u16)G_WORK_STATE, (u16)G_SCAN_CTRL);
            p = put_s(body, "{\"ok\":true,\"ws\":");
            p = put_u(p, (u32)G_WORK_STATE);
            p = put_kv(p, "scan", (u32)G_SCAN_CTRL);
            *p++ = '}'; *p = 0;
            send_reply(fd, c, seq, seqlen, 1, body, (int)(p - body));
        } else if (ieq_n(cmd, vlen, "bton")) {
            ble_module_enable(1);
            rlog(c, 12, (u16)G_WORK_STATE, (u16)G_SCAN_CTRL);
            p = put_s(body, "{\"ok\":true,\"ws\":");
            p = put_u(p, (u32)G_WORK_STATE);
            p = put_kv(p, "scan", (u32)G_SCAN_CTRL);
            *p++ = '}'; *p = 0;
            send_reply(fd, c, seq, seqlen, 1, body, (int)(p - body));
        } else if (ieq_n(cmd, vlen, "zoom")) {
            int out = 0, down = 0;
            if (args[0] == 'o' || args[0] == 'O') out = 1;
            if (args[4] == 'd' || args[4] == 'D' || args[3] == 'd' || args[3] == 'D') down = 1;
            rc = sony_ble_zoom((u8)out, (u8)down);
            c->last_rc = rc;
            p = put_s(body, "{\"ok\":true,\"rc\":");
            p = put_s32(p, rc);
            *p++ = '}'; *p = 0;
            send_reply(fd, c, seq, seqlen, 1, body, (int)(p - body));
        } else if (ieq_n(cmd, vlen, "raw")) {
            u8 buf[24];
            int n = 0;
            char *h = args;
            while (n < 24) {
                int a, b;
                while (*h == ' ') h++;
                a = hexval((u8)h[0]);
                b = hexval((u8)h[1]);
                if (a < 0 || b < 0) break;
                buf[n++] = (u8)((a << 4) | b);
                h += 2;
            }
            rc = (n > 0) ? sony_ble_raw(buf, (u16)n) : -9;
            c->last_rc = rc;
            p = put_s(body, "{\"ok\":true,\"n\":");
            p = put_u(p, (u32)n);
            p = put_kv(p, "rc", (u32)rc);
            *p++ = '}'; *p = 0;
            send_reply(fd, c, seq, seqlen, 1, body, (int)(p - body));
        } else if (ieq_n(cmd, vlen, "stop")) {
            send_reply(fd, c, seq, seqlen, 1, "{\"stopping\":true}", 17);
            rlog(c, 10, 0, 0);
            c->enabled = 0;
            return 1;
        } else {
            rlog(c, 11, 1, 0);
            send_reply(fd, c, seq, seqlen, 0, "unknown", 7);
        }
    }
    return 0;
}

static void pc_link_task(void *arg)
{
    struct pcl_ctx c;
    u32 saw[4];
    u8 *sa = (u8 *)saw;
    int fd = -1;
    (void)arg;
    pz(&c, (int)sizeof(c));
    c.enabled = 1;
    c.stage = 1;
    rlog(&c, 1, 0, 0);
    /* v9: do NOT gate on NET_STATE==5: with static IP (no DHCP) ctx[1970] may never
       become 5. Try socket+bind in a retry loop until it succeeds. */
    for (;;) {
        fd = lwip_socket(2, 0, 0);
        if (fd >= 0) {
            mk_sa(sa, PC_PORT, 0);
            if (lwip_bind(fd, sa, 16) == 0) break;
            rlog(&c, 2, (u16)fd, 1);
            lwip_close(fd);
            fd = -1;
        } else {
            rlog(&c, 2, (u16)fd, 0);
        }
        os_time_dly(50);
    }
    c.stage = 2;
    rlog(&c, 4, PC_PORT, 0);
    for (;;) {
        int n;
        if (!c.enabled) { os_time_dly(20); continue; }
        n = lwip_recvfrom(fd, c.rx, (int)sizeof(c.rx) - 1, MSG_DONTWAIT_, 0, 0);
        if (n > 0) {
            char *seq, *cmd;
            int seqlen = 0, clen, i = 0;
            c.rx[n] = 0;
            rlog(&c, 7, (u16)n, 0);
            if (n > 6 && c.rx[0] == 'P' && c.rx[1] == 'C' && c.rx[2] == 'L' && c.rx[3] == '1' && c.rx[4] == ' ') {
                i = 5;
                seq = c.rx + i;
                while (i < n && c.rx[i] != ' ' && seqlen < 10) { i++; seqlen++; }
                if (i < n && c.rx[i] == ' ') {
                    i++;
                    cmd = c.rx + i;
                    clen = n - i;
                    handle_cmd(fd, &c, seq, seqlen, cmd, clen);
                }
            }
        } else {
            os_time_dly(2);
        }
    }
}

/* Called from app_main tail (0xa360 hook) in app_core task context. */
void pc_boot_hook(void)
{
    sony_ble_init();
    if (!PC_STARTED) {
        PC_STARTED = 1;
        os_task_create("pc_link", 11, 16384, 0, pc_link_task, 0);
    }
}
