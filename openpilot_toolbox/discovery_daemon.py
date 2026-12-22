#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
OpenPilot Toolbox - Network Auto-Negotiation Discovery Daemon
Supports: Comma 2 (NEOS/Android), Comma 3 (AGNOS/Ubuntu), Comma 3X
Zero CPU overhead, event-driven UDP broadcast and unicast response.
"""

import os
import sys
import time
import json
import socket
import signal
import threading

DISCOVERY_UDP_PORT = 19853
TOOLBOX_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(TOOLBOX_DIR, "device_config.json")
STATUS_FILE = os.path.join(TOOLBOX_DIR, "discovery_status.json")
PID_FILE = os.path.join(TOOLBOX_DIR, "discovery_daemon.pid")
DAEMON_VERSION = "1.0.0"

running = True


def get_dongle_id():
    for p in ["/data/params/d/DongleId", "/data/openpilot_toolbox/dongle_id"]:
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    v = f.read().strip()
                    if v:
                        return v
            except Exception:
                pass
    return "unknown"


def detect_device_type():
    # 1. Check comma params
    for p in ["/data/params/d/HardwareType"]:
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    hw = f.read().strip().lower()
                    if "tici" in hw or "three" in hw or "c3" in hw:
                        return "c3"
                    elif "two" in hw or "c2" in hw:
                        return "c2"
            except Exception:
                pass

    # 2. Check device-tree
    if os.path.exists("/sys/firmware/devicetree/base/model"):
        try:
            with open("/sys/firmware/devicetree/base/model", "r", encoding="utf-8") as f:
                model = f.read().lower()
                if "comma three" in model:
                    return "c3"
        except Exception:
            pass

    # 3. Termux check for C2
    if os.path.exists("/data/data/com.termux"):
        return "c2"

    return "c3"


def detect_ssh_port():
    dt = detect_device_type()
    if dt == "c2":
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(0.2)
            res = s.connect_ex(("127.0.0.1", 8022))
            s.close()
            if res == 0:
                return 8022
        except Exception:
            pass
    return 22


def get_key_name():
    # 1. Check saved toolbox config
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                k = data.get("key_name") or data.get("key_file")
                if k:
                    return str(k).strip()
        except Exception:
            pass

    # 2. Check system authorized_keys / GithubSshKeys
    for p in ["/data/params/d/GithubSshKeys", os.path.expanduser("~/.ssh/authorized_keys"), "/data/.ssh/authorized_keys"]:
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    lines = f.read().splitlines()
                    for line in reversed(lines):
                        parts = line.strip().split()
                        if len(parts) >= 3 and parts[0].startswith("ssh-"):
                            comment = parts[-1]
                            if comment and not comment.startswith("AAAAB3"):
                                return comment
            except Exception:
                pass

    return "default"


def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    return "127.0.0.1"


def get_broadcast_ips():
    ips = ["255.255.255.255"]
    local_ip = get_local_ip()
    if local_ip and local_ip != "127.0.0.1":
        parts = local_ip.split(".")
        if len(parts) == 4:
            subnet_bcast = f"{parts[0]}.{parts[1]}.{parts[2]}.255"
            if subnet_bcast not in ips:
                ips.append(subnet_bcast)
    return ips


def build_response_payload(action="i_am_here"):
    local_ip = get_local_ip()
    dtype = detect_device_type()
    kname = get_key_name()
    return {
        "magic": "OP_AUTONEG",
        "version": 1,
        "action": action,
        "ip": local_ip,
        "device_ip": local_ip,
        "hardware_type": dtype,
        "device_base": dtype,
        "device_type": dtype,
        "ssh_port": detect_ssh_port(),
        "key_file": kname,
        "key_name": kname,
        "dongle_id": get_dongle_id(),
        "daemon_version": DAEMON_VERSION,
        "timestamp": int(time.time()),
    }


def send_broadcast_burst(count=3, interval=2.0):
    def _worker():
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.settimeout(1.0)
            payload_str = json.dumps(build_response_payload(action="i_am_here"))
            data = payload_str.encode("utf-8")
            bcast_ips = get_broadcast_ips()

            for i in range(count):
                if not running:
                    break
                for b_ip in bcast_ips:
                    try:
                        sock.sendto(data, (b_ip, DISCOVERY_UDP_PORT))
                    except Exception:
                        pass
                if i < count - 1:
                    time.sleep(interval)
            sock.close()
        except Exception:
            pass

    t = threading.Thread(target=_worker, daemon=True)
    t.start()


def ip_watcher_loop():
    last_ip = get_local_ip()
    while running:
        time.sleep(3.0)
        current_ip = get_local_ip()
        if current_ip != "127.0.0.1" and current_ip != last_ip:
            last_ip = current_ip
            send_broadcast_burst(count=3, interval=2.0)
            update_status_file()


def update_status_file():
    os.makedirs(TOOLBOX_DIR, exist_ok=True)
    status = {
        "running": True,
        "pid": os.getpid(),
        "version": DAEMON_VERSION,
        "ip": get_local_ip(),
        "device_type": detect_device_type(),
        "ssh_port": detect_ssh_port(),
        "key_name": get_key_name(),
        "dongle_id": get_dongle_id(),
        "updated_at": int(time.time()),
    }
    try:
        with open(STATUS_FILE, "w", encoding="utf-8") as f:
            json.dump(status, f, indent=2)
    except Exception:
        pass


def sig_handler(signum, frame):
    global running
    running = False
    try:
        if os.path.exists(PID_FILE):
            os.remove(PID_FILE)
        if os.path.exists(STATUS_FILE):
            os.remove(STATUS_FILE)
    except Exception:
        pass
    sys.exit(0)


def main():
    global running
    os.makedirs(TOOLBOX_DIR, exist_ok=True)

    if len(sys.argv) > 1:
        arg = sys.argv[1].strip()
        if arg == "--status":
            if os.path.exists(STATUS_FILE):
                with open(STATUS_FILE, "r", encoding="utf-8") as f:
                    print(f.read())
            else:
                print(json.dumps({"running": False, "error": "status file missing"}))
            return
        elif arg == "--uninstall":
            if os.path.exists(PID_FILE):
                try:
                    with open(PID_FILE, "r") as f:
                        pid = int(f.read().strip())
                    os.kill(pid, signal.SIGTERM)
                except Exception:
                    pass
            for fpath in [PID_FILE, STATUS_FILE, CONFIG_FILE]:
                if os.path.exists(fpath):
                    try:
                        os.remove(fpath)
                    except Exception:
                        pass
            print(json.dumps({"success": True, "message": "uninstalled"}))
            return

    with open(PID_FILE, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))

    signal.signal(signal.SIGTERM, sig_handler)
    signal.signal(signal.SIGINT, sig_handler)

    update_status_file()
    send_broadcast_burst(count=3, interval=2.0)

    watcher_t = threading.Thread(target=ip_watcher_loop, daemon=True)
    watcher_t.start()

    server_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if hasattr(socket, "SO_BROADCAST"):
        server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)

    try:
        server_sock.bind(("", DISCOVERY_UDP_PORT))
    except Exception as e:
        sys.stderr.write(f"Bind failed on port {DISCOVERY_UDP_PORT}: {e}\n")
        sys.exit(1)

    while running:
        try:
            data, addr = server_sock.recvfrom(2048)
            if not data:
                continue

            try:
                msg = json.loads(data.decode("utf-8"))
            except Exception:
                continue

            action = msg.get("action")
            if action in ("who_is_there", "PING", "QUERY", "DISCOVER"):
                resp = json.dumps(build_response_payload(action="i_am_here")).encode("utf-8")
                try:
                    server_sock.sendto(resp, addr)
                except Exception:
                    pass
        except Exception:
            if not running:
                break
            time.sleep(0.1)

    server_sock.close()


if __name__ == "__main__":
    main()
