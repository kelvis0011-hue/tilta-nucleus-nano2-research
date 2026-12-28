/*
 * pc_link_fw.c — pc_link MVP (v3) for Tilta Nucleus Nano II hand wheel (JieLi AC79NN, pi32v2).
 *
 * СТАТУС: черновик-заготовка v3. Компилируется/линкуется с pi32v2-toolchain (см. build_fw_v3.py),
 *         но НЕ проверялся на устройстве. Адреса lwIP-сокетов и pc_reboot() — TODO (Task 0,
 *         см. ../mvp_roadmap.md §2.6): подставляются через pi32v2-ld --defsym в build_fw_v3.py.
 *
 * Идея:
 *  - запуск ТОЛЬКО из OTA-таска: apply_pc_link_patch.py подменяет imm32 entry-указателя
 *    в 0x406d7c0 (decoded 0x6d7c2, было 0x02070a60) на pc_link_task_entry();
 *  - pc_link_task_entry() создаёт задачу pc_link (ROM os_task_create 0x03c0904a) и передаёт
 *    управление оригинальному OTA-таску 0x02070a60; в обычной работе пульта pc_link не живёт;
 *  - задача pc_link ждёт NET_STATE==5 (ctx[1970], как stock-таск 0x4070a60), затем слушает
 *    TCP :47600 (lwIP 2.1.3 sockets, nonblocking accept/recv), один клиент за раз, протокол —
 *    строки ASCII с JSON-ответом (PING/STATUS/LOG/REC/SCAN/HELP/QUIT/PC STOP/REBOOT);
 *  - НИКАКИХ .bss/.data: всё состояние — в 12 байтах PC overlay (sony_state.pad[1..12],
 *    0x042fab34) и на стеке задачи (struct pc_ctx ~900 Б); стек 4096 Б, prio 11.
 */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef signed int s32;

/* ======================= внешние функции (--defsym) ======================= */
extern int printf(const char *fmt, ...);
/* ROM 0x03c0904a; ABI этой прошивки (из 0x4066426/0x40664e8/0x406d7d2):
 *   (const char *name, int prio, int stk_size, void *parm, void (*entry)(void *), int q_size) */
extern int os_task_create(const char *name, int prio, int stk_size, void *parm, void (*entry)(void *), int q_size);
/* ROM 0x03c07a7a; 1 тик ≈ 10 мс (30 тиков ≈ 300 мс, см. HANDOFF §7) */
extern void os_time_dly(int ticks);
/* из sony_ble_fw.c (линкуется в тот же блоб) */
extern int sony_ble_rec(u8 down);
extern void sony_ble_touch(void);
/* оригинальный entry OTA-таска: --defsym ota_task_orig=0x02070a60 */
extern void ota_task_orig(void *arg);
/* перезагрузка пульта: реализовать в pc_reboot.c или заменить на проверенную функцию (TODO) */
extern void pc_reboot(void);
/* lwIP 2.1.3 sockets (TODO: адреса из Task 0) */
extern int lwip_socket(int domain, int type, int protocol);
extern int lwip_bind(int s, const void *name, int namelen);
extern int lwip_listen(int s, int backlog);
extern int lwip_accept(int s, void *addr, int *addrlen);
extern int lwip_recv(int s, void *mem, int len, int flags);
extern int lwip_send(int s, const void *data, int size, int flags);
extern int lwip_close(int s);
extern int lwip_fcntl(int s, int cmd, int val);

/* ======================= константы платформы ======================= */
#define PC_PORT 47600
#define PC_TASK_PRIO 11
#define PC_TASK_STACK 4096
#ifndef PC_LINK_ENABLE_DEFAULT
#define PC_LINK_ENABLE_DEFAULT 1
#endif

#define AF_INET_ 2
#define SOCK_STREAM_ 1
#define F_SETFL_ 4
#define O_NONBLOCK_ 1
#define MSG_DONTWAIT_ 0x08

#define NET_STATE (*(volatile u32 *)0x042EB758u) /* ctx[1970]: 5 = network ready (stock 0x4070a86) */
#define G_WORK_STATE (*(volatile u8 *)0x042E9894u) /* ble_work_state[0] */
#define G_SCAN_CTRL (*(volatile u8 *)0x042E9930u)  /* scan_ctrl_en */
#define G_CTX_REC_REQ (*(volatile u32 *)0x042EBAACu) /* ctx[2183] record request */
/* errno lwIP (кандидат: [0x42e9890+192] — в 0x4073bb4 туда пишется 5 при "lwip_bind: invalid address");
 * ПРОВЕРИТЬ в Task 0. EAGAIN=11. */
#define G_ERRNO (*(volatile int *)0x042E9950u)
#define PC_EAGAIN 11

/* ======================= общее состояние (0x042fab24..0x042fab40) ======================= */
struct sony_state {
    u32 magic;
    u16 conn_handle;
    u16 write_handle;
    u16 notify_handle;
    u8 connected;
    u8 ready;
    u8 pending;
    u8 inited;
    u8 cam_rec; /* 0 stopped, 1 recording, 2 unknown */
    u8 pad[13];
};
#define S ((volatile struct sony_state *)0x042fab24u)

/* PC overlay: pad[1..12] = 0x042fab34..0x042fab3f (12 байт, u16 выровнены). pad[0] свободен. */
struct pc_state {
    u8 enabled; /* PC_LINK_ENABLE_DEFAULT; 0 после "PC STOP" (до ребута) */
    u8 started; /* задача создана */
    u8 stage;   /* 0 idle, 1 wait net, 2 listen, 3 client */
    u8 cli;     /* зарезервировано */
    u8 pad0;
    u8 pad1;
    u16 conns;   /* всего принятых TCP-подключений */
    u16 cmds;    /* всего обработанных команд */
    u16 last_rc; /* последний sony_ble_rec() */
};
#define PC ((volatile struct pc_state *)0x042fab34u)

struct pc_sockaddr_in {
    u16 sin_family;
    u16 sin_port;
    u32 sin_addr;
    u8 zero[8];
};

/* ======================= локальный контекст задачи (на стеке) ======================= */
#define PC_RING_N 32 /* маска & 31 */
#define PC_RX_SZ 192
#define PC_TX_SZ 448
#define PC_LOG_MAX 12 /* максимум событий в одном ответе LOG (PC_TX_SZ) */

struct pc_ctx {
    char rx[PC_RX_SZ];
    char tx[PC_TX_SZ];
    u16 ring[PC_RING_N][4]; /* [tag, a, b, c] */
    u16 nring;
    u16 rsv;
};

enum {
    EV_BOOT = 1, EV_TASK_FAIL = 2, EV_WAIT_NET = 3, EV_LISTEN = 4, EV_ACCEPT = 5, EV_CLOSE = 6,
    EV_CMD = 7, EV_REC = 8, EV_SCAN = 9, EV_STOP = 10, EV_ERR = 11, EV_REBOOT = 12, EV_NET_DOWN = 13,
};

static void pc_zero(void *p, int n)
{
    u8 *q = (u8 *)p;
    while (n-- > 0) *q++ = 0;
}

static int pc_slen(const char *s)
{
    int n = 0;
    while (s[n]) n++;
    return n;
}

static char *pc_puts(char *p, const char *s)
{
    while (*s) *p++ = *s++;
    return p;
}

static char *pc_u32(char *p, u32 v)
{
    char t[10];
    int i = 0;
    if (!v) {
        *p++ = '0';
        return p;
    }
    while (v) {
        t[i++] = (char)('0' + (v % 10u));
        v /= 10u;
    }
    while (i > 0) *p++ = t[--i];
    return p;
}

static char *pc_s32(char *p, s32 v)
{
    if (v < 0) {
        *p++ = '-';
        return pc_u32(p, (u32)(-v));
    }
    return pc_u32(p, (u32)v);
}

static char *pc_kv(char *p, const char *k, u32 v)
{
    *p++ = ',';
    *p++ = '"';
    p = pc_puts(p, k);
    *p++ = '"';
    *p++ = ':';
    return pc_u32(p, v);
}

static u8 pc_lower(u8 c)
{
    return (c >= 'A' && c <= 'Z') ? (u8)(c + 32) : c;
}

static int pc_ieq(const char *a, const char *b)
{
    while (*a && *b) {
        if (pc_lower((u8)*a) != pc_lower((u8)*b)) return 0;
        a++;
        b++;
    }
    return *a == 0 && *b == 0;
}

static int pc_atoi(const char *s)
{
    int v = 0;
    while (*s == ' ' || *s == '\t') s++;
    while (*s >= '0' && *s <= '9') {
        v = v * 10 + (*s - '0');
        if (v > 100000) break;
        s++;
    }
    return v;
}

static void pc_log(struct pc_ctx *c, u16 tag, u16 a, u16 b, u16 d)
{
    u16 slot = (u16)(c->nring & (PC_RING_N - 1));
    c->ring[slot][0] = tag;
    c->ring[slot][1] = a;
    c->ring[slot][2] = b;
    c->ring[slot][3] = d;
    c->nring++;
}

static int pc_send_all(int fd, const char *buf, int len)
{
    int off = 0;
    int guard = 0;
    while (off < len && guard++ < 200) {
        int r = lwip_send(fd, buf + off, len - off, 0);
        if (r > 0) {
            off += r;
        } else if (r < 0 && G_ERRNO == PC_EAGAIN) {
            os_time_dly(2);
        } else {
            return -1;
        }
    }
    return off == len ? 0 : -1;
}

/* ---------------- builders ---------------- */

static int pc_build_status(char *tx, struct pc_ctx *c)
{
    char *p = tx;
    (void)c;
    p = pc_puts(p, "{\"ok\":true,\"v\":3,\"stage\":");
    p = pc_u32(p, PC->stage);
    p = pc_kv(p, "en", PC->enabled);
    p = pc_kv(p, "net", (u32)NET_STATE);
    p = pc_kv(p, "wstate", (u32)G_WORK_STATE);
    p = pc_kv(p, "scan", (u32)G_SCAN_CTRL);
    p = pc_kv(p, "conn", (u32)S->connected);
    p = pc_kv(p, "ready", (u32)S->ready);
    p = pc_kv(p, "ch", (u32)S->conn_handle);
    p = pc_kv(p, "wh", (u32)S->write_handle);
    p = pc_kv(p, "nh", (u32)S->notify_handle);
    p = pc_kv(p, "cam", (u32)S->cam_rec);
    p = pc_kv(p, "pend", (u32)S->pending);
    p = pc_kv(p, "rec", (u32)G_CTX_REC_REQ);
    p = pc_kv(p, "conns", (u32)PC->conns);
    p = pc_kv(p, "cmds", (u32)PC->cmds);
    p = pc_kv(p, "rc", (u32)(s32)PC->last_rc);
    *p++ = '}';
    *p = 0;
    return (int)(p - tx);
}

static int pc_build_log(char *tx, struct pc_ctx *c, int want)
{
    char *p = tx;
    u32 total = c->nring;
    int avail = (total > PC_RING_N) ? PC_RING_N : (int)total;
    int k = avail;
    int i;
    if (want <= 0) want = 8;
    if (want > PC_LOG_MAX) want = PC_LOG_MAX;
    if (k > want) k = want;
    p = pc_puts(p, "{\"ok\":true,\"n\":");
    p = pc_u32(p, (u32)k);
    p = pc_puts(p, ",\"ev\":[");
    for (i = 0; i < k; i++) {
        u32 slot = (total - (u32)k + (u32)i) & (PC_RING_N - 1);
        if (i) *p++ = ',';
        *p++ = '[';
        p = pc_u32(p, c->ring[slot][0]);
        *p++ = ',';
        p = pc_u32(p, c->ring[slot][1]);
        *p++ = ',';
        p = pc_u32(p, c->ring[slot][2]);
        *p++ = ',';
        p = pc_u32(p, c->ring[slot][3]);
        *p++ = ']';
    }
    *p++ = ']';
    *p++ = '}';
    *p = 0;
    return (int)(p - tx);
}

/* ---------------- command dispatcher ----------------
 * returns: 0 = continue, 1 = QUIT, 2 = PC STOP, 4 = REBOOT
 */
static int pc_exec(struct pc_ctx *c, const char *line, char *tx)
{
    char tok[10];
    int ti = 0;
    const char *q = line;
    const char *arg;
    char *p;

    while (*q == ' ' || *q == '\t') q++;
    while (*q && *q != ' ' && *q != '\t' && ti < 9) tok[ti++] = (char)pc_lower((u8)*q++);
    tok[ti] = 0;
    while (*q == ' ' || *q == '\t') q++;
    arg = q;

    if (tok[0] == 0) return 0;

    if (pc_ieq(tok, "ping")) {
        p = pc_puts(tx, "{\"ok\":true,\"r\":\"pong\",\"v\":3}");
        *p = 0;
        return 0;
    }
    if (pc_ieq(tok, "status")) {
        pc_build_status(tx, c);
        return 0;
    }
    if (pc_ieq(tok, "log")) {
        pc_build_log(tx, c, *arg ? pc_atoi(arg) : 8);
        return 0;
    }
    if (pc_ieq(tok, "scan")) {
        sony_ble_touch();
        pc_log(c, EV_SCAN, (u16)G_WORK_STATE, (u16)S->ready, 0);
        p = pc_puts(tx, "{\"ok\":true,\"wstate\":");
        p = pc_u32(p, (u32)G_WORK_STATE);
        p = pc_kv(p, "scan", (u32)G_SCAN_CTRL);
        p = pc_kv(p, "ready", (u32)S->ready);
        *p++ = '}';
        *p = 0;
        return 0;
    }
    if (pc_ieq(tok, "rec")) {
        u8 down;
        int rc;
        if (arg[0] == '1') down = 1;
        else if (arg[0] == '0') down = 0;
        else down = (S->cam_rec == 1) ? 0 : 1; /* toggle: если пишет — стоп, иначе старт */
        rc = sony_ble_rec(down);
        PC->last_rc = (u16)rc;
        pc_log(c, EV_REC, (u16)down, (u16)rc, (u16)S->cam_rec);
        p = pc_puts(tx, "{\"ok\":true,\"want\":");
        p = pc_u32(p, (u32)down);
        p = pc_puts(p, ",\"rc\":");
        p = pc_s32(p, rc);
        p = pc_kv(p, "pend", (u32)S->pending);
        p = pc_kv(p, "ready", (u32)S->ready);
        p = pc_kv(p, "cam", (u32)S->cam_rec);
        *p++ = '}';
        *p = 0;
        return 0;
    }
    if (pc_ieq(tok, "pc")) {
        if (pc_ieq(arg, "stop") || pc_ieq(arg, "stop ")) {
            pc_log(c, EV_STOP, PC->cmds, PC->conns, 0);
            p = pc_puts(tx, "{\"ok\":true,\"stopping\":true}");
            *p = 0;
            return 2;
        }
        p = pc_puts(tx, "{\"ok\":false,\"err\":\"bad_pc\"}");
        *p = 0;
        return 0;
    }
    if (pc_ieq(tok, "reboot")) {
        pc_log(c, EV_REBOOT, 0, 0, 0);
        p = pc_puts(tx, "{\"ok\":true,\"reboot\":true}");
        *p = 0;
        return 4;
    }
    if (pc_ieq(tok, "help")) {
        p = pc_puts(tx, "{\"ok\":true,\"cmds\":\"PING,STATUS,LOG [n],REC 0|1|T,SCAN,PC STOP,REBOOT,HELP,QUIT\"}");
        *p = 0;
        return 0;
    }
    if (pc_ieq(tok, "quit") || pc_ieq(tok, "exit")) {
        p = pc_puts(tx, "{\"ok\":true,\"bye\":true}");
        *p = 0;
        return 1;
    }
    p = pc_puts(tx, "{\"ok\":false,\"err\":\"unknown\",\"cmd\":\"");
    /* эхо команды без кавычек/управляющих символов */
    {
        int n = 0;
        while (*line && n < 24) {
            u8 ch = (u8)*line++;
            if (ch == '"' || ch == '\\' || ch < 0x20 || ch > 0x7e) ch = '?';
            *p++ = (char)ch;
            n++;
        }
    }
    p = pc_puts(p, "\"}");
    *p = 0;
    return 0;
}

/* ---------------- client serve loop ---------------- */
static int pc_serve(struct pc_ctx *c, int fd)
{
    int n = 0;
    int idle = 0;
    for (;;) {
        int r = lwip_recv(fd, c->rx + n, PC_RX_SZ - 1 - n, MSG_DONTWAIT_);
        if (r > 0) {
            int start = 0;
            int i;
            n += r;
            idle = 0;
            for (i = 0; i < n; i++) {
                if (c->rx[i] == '\n') {
                    int len = i - start;
                    int action;
                    if (len > 0 && c->rx[start + len - 1] == '\r') len--;
                    c->rx[start + len] = 0;
                    if (len > 0) {
                        PC->cmds++;
                        action = pc_exec(c, c->rx + start, c->tx);
                        if (pc_send_all(fd, c->tx, pc_slen(c->tx)) < 0) return 0;
                        if (action) return action;
                    }
                    start = i + 1;
                }
            }
            if (start > 0) {
                int rem = n - start;
                for (i = 0; i < rem; i++) c->rx[i] = c->rx[start + i];
                n = rem;
            }
            if (n >= PC_RX_SZ - 1) {
                const char *e = "{\"ok\":false,\"err\":\"too_long\"}\n";
                pc_send_all(fd, e, pc_slen(e));
                return 0;
            }
        } else if (r == 0) {
            return 0; /* peer closed */
        } else {
            if (NET_STATE != 5u || !PC->enabled) return 0;
            if (G_ERRNO != PC_EAGAIN && G_ERRNO != 0) return 0; /* реальная ошибка сокета */
            if (++idle > 1500) return 0;                       /* ~30 c простоя (тик 2 ≈ 20 мс) */
            os_time_dly(2);
        }
    }
}

/* ---------------- listener ---------------- */
static int pc_listen(void)
{
    struct pc_sockaddr_in sa;
    int fd;
    int rc;
    fd = lwip_socket(AF_INET_, SOCK_STREAM_, 0);
    if (fd < 0) return -1;
    lwip_fcntl(fd, F_SETFL_, O_NONBLOCK_);
    pc_zero(&sa, (int)sizeof(sa));
    sa.sin_family = AF_INET_;
    sa.sin_port = (u16)(((PC_PORT & 0xFF) << 8) | ((PC_PORT >> 8) & 0xFF));
    sa.sin_addr = 0;
    rc = lwip_bind(fd, &sa, (int)sizeof(sa));
    if (rc != 0) {
        lwip_close(fd);
        return -2;
    }
    rc = lwip_listen(fd, 1);
    if (rc != 0) {
        lwip_close(fd);
        return -3;
    }
    return fd;
}

/* ---------------- task ---------------- */
static void pc_link_task(void *arg)
{
    struct pc_ctx c;
    int lfd = -1;
    int cfd;
    int quit;
    u32 idle = 0;
    (void)arg;

    pc_zero(&c, (int)sizeof(c));
    pc_log(&c, EV_BOOT, 0x0003, PC_PORT, 0);

    for (;;) {
        if (!PC->enabled) {
            if (lfd >= 0) {
                lwip_close(lfd);
                lfd = -1;
            }
            PC->stage = 0;
            os_time_dly(100);
            continue;
        }
        if (NET_STATE != 5u) {
            if (lfd >= 0) {
                lwip_close(lfd);
                lfd = -1;
                pc_log(&c, EV_NET_DOWN, (u16)NET_STATE, 0, 0);
            }
            PC->stage = 1;
            os_time_dly(50);
            continue;
        }
        if (lfd < 0) {
            lfd = pc_listen();
            if (lfd < 0) {
                pc_log(&c, EV_ERR, 1, (u16)(-lfd), 0);
                os_time_dly(200);
                continue;
            }
            PC->stage = 2;
            idle = 0;
            pc_log(&c, EV_LISTEN, PC_PORT, 0, 0);
        }
        cfd = lwip_accept(lfd, 0, 0);
        if (cfd < 0) {
            os_time_dly(2);
            if (NET_STATE != 5u) continue;
            if (++idle > 3000u) { /* ~60 c без клиентов — переоткрыть listener */
                lwip_close(lfd);
                lfd = -1;
                idle = 0;
            }
            continue;
        }
        idle = 0;
        PC->conns++;
        PC->stage = 3;
        pc_log(&c, EV_ACCEPT, PC->conns, 0, 0);
        quit = pc_serve(&c, cfd);
        lwip_close(cfd);
        PC->stage = 2;
        pc_log(&c, EV_CLOSE, (u16)quit, PC->cmds, 0);
        if (quit == 2) {
            PC->enabled = 0;
        } else if (quit == 4) {
            os_time_dly(20); /* дать уйти ответу */
            pc_reboot();
            for (;;) os_time_dly(100);
        }
    }
}

/* ---------------- entry points ---------------- */
void pc_link_start(void)
{
    int rc;
    if (PC->started) return;
    PC->enabled = PC_LINK_ENABLE_DEFAULT;
    rc = os_task_create("pc_link", PC_TASK_PRIO, PC_TASK_STACK, 0, pc_link_task, 0);
    if (rc == 0) {
        PC->started = 1;
    } else {
        PC->enabled = 0;
        printf("[PCL] task create fail %d\n", rc);
    }
}

/* Вызывается вместо entry OTA-таска (см. патч 0x6d7c2): создаём pc_link и идём в оригинал. */
void pc_link_task_entry(void *arg)
{
    pc_link_start();
    ota_task_orig(arg);
}
