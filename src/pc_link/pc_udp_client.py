#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pc_udp_client.py — PC client for pc_link UDP protocol (v1) on Tilta Nucleus Nano II.

Protocol:
  request : "PCL1 <seq> <cmd> [args]\n"  -> UDP wheel_ip:47600
  response: "PCL1 <seq> OK {json}\n" or "PCL1 <seq> ERR <text>\n"
            wheel broadcasts replies to 255.255.255.255:47601 and unicasts to 192.0.2.122:47601
  The client listens on UDP 0.0.0.0:47601 and filters by <seq>.

Usage:
  python pc_udp_client.py status
  python pc_udp_client.py ping
  python pc_udp_client.py rec toggle
  python pc_udp_client.py rec 1
  python pc_udp_client.py scan
  python pc_udp_client.py zoom in down ; zoom in up
  python pc_udp_client.py raw 0109
  python pc_udp_client.py --host 192.0.2.229 --script "ping;status;scan;rec toggle"
  python pc_udp_client.py --listen 3        # just listen for any responses
"""
import argparse
import socket
import sys
import time

WHEEL_PORT = 47600
REPLY_PORT = 47601
DEFAULT_HOST = "192.0.2.229"


def open_listener(port=REPLY_PORT):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    except OSError:
        pass
    s.bind(("0.0.0.0", port))
    return s


def send_cmd(sock, host, seq, cmd, timeout=1.0, retries=3, verbose=False):
    prefix = ("PCL1 %d " % seq).encode("ascii")
    msg = ("PCL1 %d %s\n" % (seq, cmd)).encode("ascii", "replace")
    deadline = time.time() + timeout * retries
    attempt = 0
    while attempt < retries and time.time() < deadline:
        attempt += 1
        try:
            sock.sendto(msg, (host, WHEEL_PORT))
        except OSError as e:
            if verbose:
                print("send error:", e, file=sys.stderr)
        t_end = min(deadline, time.time() + timeout)
        while True:
            left = t_end - time.time()
            if left <= 0:
                break
            sock.settimeout(left)
            try:
                data, addr = sock.recvfrom(2048)
            except socket.timeout:
                break
            except OSError as e:
                if verbose:
                    print("recv error:", e, file=sys.stderr)
                break
            if data.startswith(prefix):
                return data.decode("utf-8", "replace").strip(), addr
    return None, None


def main(argv=None):
    ap = argparse.ArgumentParser(description="pc_link UDP client (Tilta Nano II Hand Wheel-M)")
    ap.add_argument("-H", "--host", default=DEFAULT_HOST, help="wheel IP (default 192.0.2.229)")
    ap.add_argument("-p", "--port", type=int, default=REPLY_PORT, help="local reply port (default 47601)")
    ap.add_argument("-t", "--timeout", type=float, default=1.0, help="per-attempt timeout, s")
    ap.add_argument("-r", "--retries", type=int, default=3, help="retries per command")
    ap.add_argument("--wait", type=float, default=0.0, help="keep retrying until this many seconds elapsed")
    ap.add_argument("--listen", type=float, default=None, help="only listen for replies for N seconds")
    ap.add_argument("--script", default=None, help="semicolon-separated commands")
    ap.add_argument("cmd", nargs=argparse.REMAINDER, help="command (ping/status/log/rec/scan/zoom/raw/stop)")
    a = ap.parse_args(argv)

    sock = open_listener(a.port)
    try:
        if a.listen is not None:
            end = time.time() + a.listen
            while time.time() < end:
                sock.settimeout(max(0.05, end - time.time()))
                try:
                    data, addr = sock.recvfrom(2048)
                except socket.timeout:
                    break
                print("%s  %s" % (addr[0], data.decode("utf-8", "replace").strip()))
            return 0

        if a.script:
            cmds = [c.strip() for c in a.script.split(";") if c.strip()]
        else:
            cmds = [" ".join(a.cmd).strip()] if a.cmd else []
        if not cmds:
            ap.print_help()
            return 2

        overall = (time.time() + a.wait) if a.wait > 0 else None
        rc = 0
        for i, cmd in enumerate(cmds):
            seq = 100 + i
            t0 = time.time()
            while True:
                rep, addr = send_cmd(sock, a.host, seq, cmd, timeout=a.timeout, retries=a.retries)
                if rep is not None or overall is None or time.time() >= overall:
                    break
                time.sleep(0.2)
            dt = time.time() - t0
            if rep is None:
                print("TIMEOUT seq=%d cmd=%r (%.1fs)" % (seq, cmd, dt))
                rc = 1
            else:
                print("[%s %.2fs] %s" % (addr[0], dt, rep))
                rc = 0
            # if a multi-command script, stop on first timeout
            if rep is None and a.script:
                break
        return rc
    finally:
        sock.close()


if __name__ == "__main__":
    sys.exit(main())
