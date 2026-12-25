#!/usr/bin/env python3
"""Read-only SRNav bridge for OpenPilot C3 (dsa302010 0814-max).

TCP 48611: newline-delimited JSON, latest-only 20 Hz frames from cereal
            modelV2/carState/deviceState. No write/control code.
UDP 48610: replies SRC3_HERE_V1 {...} to SRC3_DISCOVER_V1 (unicast sender IP).
UDP 48614: while wlan0 has an IP (and until a SRC3_SEEN_V1 ACK) broadcasts
            SRC3_HERE_V1 to the subnet/limited broadcast address, so the
            SRNav client can already be listening when WiFi comes up.

Run with the openpilot venv:  /usr/local/venv/bin/python srnav_c3_bridge.py
"""
import json
import fcntl
import math
import os
import queue
import select
import socket
import struct
import sys
import threading
import time
import traceback

sys.path.insert(0, "/data/openpilot")

TCP_PORT = 48611
UDP_PORT = 48610
VIDEO_PORT = 48612
HEVC_PORT = 48613
NAV_PORT = 48615
NAV_STATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "amap_nav.json")
VIDEO_MAGIC = b"SRVJ"
HEVC_MAGIC = b"SRHV"
# magic, frameId, encodeId, flags, width, height, headerLen, dataLen, timestampEof
HEVC_HEADER = struct.Struct(">4sIIIIIIIQ")
VIDEO_W = 1280
VIDEO_H = 802
VIDEO_JPEG_QUALITY = 78
DISCOVER = b"SRC3_DISCOVER_V1"
HELLO = b"SRC3_HERE_V1 "
SEEN = b"SRC3_SEEN_V1"
PUSH_PORT = 48614
ANNOUNCE_FAST_S = 0.5
ANNOUNCE_SLOW_S = 2.0
ANNOUNCE_FAST_WINDOW_S = 8.0
HEARTBEAT_S = 1.0

_lock = threading.Lock()
_cond = threading.Condition(_lock)
_latest = None
_seq = 0
_last_emit = 0.0
_state = {"started": False, "modelValid": False, "vEgo": 0.0}

_video_lock = threading.Lock()
_video_cond = threading.Condition(_video_lock)
_video_latest = None
_video_seq = 0
_video_clients = 0

_hevc_lock = threading.Lock()
_hevc_states = {}
_hevc_frames = 0
_hevc_last_log = 0.0


def _nums(values, ndigits=3):
    out = []
    for v in values:
        f = float(v)
        if not math.isfinite(f):
            f = 0.0
        out.append(round(f, ndigits))
    return out


def _xyz(obj):
    return [_nums(obj.x), _nums(obj.y), _nums(obj.z)]


def _lead(ld):
    return {
        "prob": round(float(ld.prob), 4),
        "x": _nums(ld.x),
        "y": _nums(ld.y),
        "v": _nums(ld.v),
        "a": _nums(ld.a),
        "xStd": _nums(ld.xStd),
        "yStd": _nums(ld.yStd),
        "vStd": _nums(ld.vStd),
        "aStd": _nums(ld.aStd),
    }


def _flag(obj, name):
    """Read a cereal bool defensively across fork schema revisions."""
    try:
        return bool(getattr(obj, name))
    except Exception:
        return False


def _frame(sm):
    m = sm["modelV2"]
    cs = sm["carState"]
    ds = sm["deviceState"]
    lanes = []
    for i, ll in enumerate(m.laneLines):
        lanes.append({
            "xyz": _xyz(ll),
            "prob": round(float(m.laneLineProbs[i]), 4),
            "std": round(float(m.laneLineStds[i]), 4),
        })
    edges = []
    for i, re in enumerate(m.roadEdges):
        edges.append({
            "xyz": _xyz(re),
            "std": round(float(m.roadEdgeStds[i]), 4) if i < len(m.roadEdgeStds) else 0.0,
        })
    path = {"xyz": _xyz(m.position)}
    # capnp DynamicListReader does not implement sequence slicing.
    lead_count = len(m.leadsV3)
    leads = [_lead(m.leadsV3[i]) for i in range(min(5, lead_count))]
    result = {
        "type": "frame",
        "seq": 0,  # filled by publisher
        "ts": round(time.time(), 4),
        "frameId": int(m.frameId),
        "frameIdExtra": int(m.frameIdExtra),
        "timestampEof": int(m.timestampEof),
        "vEgo": round(float(cs.vEgo), 3),
        "steeringAngleDeg": round(float(cs.steeringAngleDeg), 2),
        "yawRate": round(float(cs.yawRate), 4),
        "gearShifter": str(cs.gearShifter),
        "started": bool(ds.started),
        "engagedProb": round(float(m.meta.engagedProb), 4),
        "laneChangeState": str(m.meta.laneChangeState),
        "laneChangeDirection": str(m.meta.laneChangeDirection),
        "lanes": lanes,
        "roadEdges": edges,
        "path": path,
        "leads": leads,
    }
    # Read-only longitudinal/lateral participation, for SRNav mirroring of the
    # C3 onroad UI border states. Raw bools are sent; SRNav decides display.
    try:
        ss = sm["selfdriveState"]
        cc = sm["carControl"]
        cruise = cs.cruiseState
        result.update({
            "latActive": _flag(cc, "latActive"),
            "longActive": _flag(cc, "longActive"),
            "ccActive": _flag(cc, "active"),
            "ccEnabled": _flag(cc, "enabled"),
            "selfdriveActive": _flag(ss, "active"),
            "selfdriveEnabled": _flag(ss, "enabled"),
            "selfdriveState": str(ss.state),
            "cruiseEnabled": _flag(cruise, "enabled"),
            "cruiseAvailable": _flag(cruise, "available"),
        })
    except Exception as exc:
        print("[srnav-bridge] drive state unavailable: %s" % exc, flush=True)
    calib = _calib_payload(sm)
    if calib is not None:
        result["calib"] = calib
    return result


def _calib_payload(sm):
    """Raw fcam pixel matrix K @ view_from_calib for projecting car-space lanes.
    This is the model-frame -> raw 1928x1208 pixel transform, without the
    zoom/vanish-point video transform used by OpenPilot's onroad widget.
    """
    try:
        if not sm.valid.get("liveCalibration", False):
            return None
        lc = sm["liveCalibration"]
        if len(lc.rpyCalib) != 3 or len(lc.height) < 1:
            return None
        import numpy as np
        from openpilot.common.transformations.camera import DEVICE_CAMERAS, view_frame_from_device_frame
        from openpilot.common.transformations.orientation import rot_from_euler
        dc = DEVICE_CAMERAS[("tici", "ox03c10")]
        view_from_calib = view_frame_from_device_frame @ rot_from_euler(np.array(lc.rpyCalib))
        matrix = dc.fcam.intrinsics @ view_from_calib
        return {
            "valid": True,
            "matrix": [float(x) for x in matrix.reshape(-1)],
            "rpy": [float(x) for x in lc.rpyCalib],
            "camHeight": float(lc.height[0]),
            "validBlocks": int(lc.validBlocks),
            "calStatus": str(lc.calStatus),
            "width": int(dc.fcam.width),
            "heightPx": int(dc.fcam.height),
        }
    except Exception as exc:
        print("[srnav-bridge] calibration unavailable: %s" % exc, flush=True)
        return None


def _publish(obj):
    global _latest, _seq, _last_emit
    line = (json.dumps(obj, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")
    with _cond:
        _seq += 1
        obj["seq"] = _seq
        line = (json.dumps(obj, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")
        _latest = line
        _last_emit = time.monotonic()
        _cond.notify_all()
    return line


def _hevc_publish(ed):
    """Forward the already-onroad Hardware H.265 (roadEncodeData) bitstream.

    OpenPilot's encoderd/V4L encoder is hardware accelerated. Messages carry
    the encoded access-unit in data and (on IDR/key frames) VPS/SPS/PPS in
    header. This bridge only forwards bytes; it does not transcode.
    """
    global _hevc_frames, _hevc_last_log
    # Hybrid mode and normal USB-preview mode do not request C3 video. Avoid
    # copying a 10Mbps access unit per frame when no hardware decoder is here.
    with _hevc_lock:
        if not _hevc_states:
            return
    idx = ed.idx
    header = bytes(ed.header)
    data = bytes(ed.data)
    if not data:
        return
    w, h = int(ed.width), int(ed.height)
    if w <= 0 or h <= 0:
        return
    keyframe = len(header) > 0
    packet = HEVC_HEADER.pack(
        HEVC_MAGIC, int(idx.frameId), int(idx.encodeId), int(idx.flags),
        w, h, len(header), len(data), int(idx.timestampEof),
    ) + header + data
    now = time.monotonic()
    with _hevc_lock:
        _hevc_frames += 1
        for st in list(_hevc_states.values()):
            q = st["queue"]
            if keyframe:
                while True:
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        break
                st["synced"] = True
                try:
                    q.put_nowait(packet)
                except queue.Full:
                    st["synced"] = False
            elif st["synced"]:
                try:
                    q.put_nowait(packet)
                except queue.Full:
                    # P-frames are not independently decodable. Skip to the next IDR.
                    st["synced"] = False
                    while True:
                        try:
                            q.get_nowait()
                        except queue.Empty:
                            break
        if now - _hevc_last_log >= 2.0:
            _hevc_last_log = now
            print("[srnav-bridge] HW_HEVC frames=%d clients=%d %dx%d len=%d header=%d flags=0x%x type=%s"
                  % (_hevc_frames, len(_hevc_states), w, h, len(data), len(header),
                     int(idx.flags), str(idx.type)), flush=True)


def _publisher():
    # At boot this starts just before launch_chffrplus.sh initializes the
    # openpilot Python environment. Wait/retry instead of dying on a transient
    # ImportError (otherwise TCP stays up with only default heartbeats).
    while True:
        try:
            from openpilot.cereal import messaging
            break
        except Exception as exc:
            print("[srnav-bridge] waiting for openpilot (%s); retry 2s" % exc, flush=True)
            time.sleep(2.0)
    sm = messaging.SubMaster(["modelV2", "carState", "deviceState", "liveCalibration",
                              "roadEncodeData", "selfdriveState", "carControl"])
    print("[srnav-bridge] SubMaster ready", flush=True)
    while True:
        try:
            sm.update(100)
            if sm.valid.get("roadEncodeData", False) and sm.updated.get("roadEncodeData", False):
                _hevc_publish(sm["roadEncodeData"])
            ds = sm["deviceState"]
            _state["started"] = bool(ds.started)
            if sm.valid.get("modelV2", False) and sm.updated.get("modelV2", False):
                obj = _frame(sm)
                _state["modelValid"] = True
                _state["vEgo"] = obj["vEgo"]
                _publish(obj)
            elif sm.updated.get("carState", False) or sm.updated.get("deviceState", False):
                # Keep state fresh even while offroad/modeld is not publishing.
                with _cond:
                    _state["vEgo"] = round(float(sm["carState"].vEgo), 3)
                    _state["started"] = bool(ds.started)
                    if not ds.started:
                        _state["modelValid"] = False
        except Exception:
            traceback.print_exc()
            time.sleep(0.5)


def _tcp_client(conn, addr):
    print("[srnav-bridge] TCP client", addr, flush=True)
    conn.settimeout(5.0)
    last = -1
    try:
        with _cond:
            hello = json.dumps({
                "type": "hello", "proto": 1, "app": "srnav-c3-bridge",
                "model": "dsa302010/0814-max", "commit": "d304fdd5",
                "tcpPort": TCP_PORT, "udpPort": UDP_PORT, "videoPort": VIDEO_PORT,
                "hwVideoPort": HEVC_PORT, "hwVideoCodec": "hevc",
            }, separators=(",", ":")).encode("utf-8") + b"\n"
        conn.sendall(hello)
        while True:
            with _cond:
                if _seq == last:
                    _cond.wait(timeout=HEARTBEAT_S)
                line = _latest
                seq = _seq
                idle = time.monotonic() - _last_emit
            if line is not None and seq != last:
                conn.sendall(line)
                last = seq
            elif idle >= HEARTBEAT_S:
                # Distinct type: receiver must not treat this as a model frame.
                hb = json.dumps({
                    "type": "heartbeat", "ts": round(time.time(), 4),
                    "started": _state["started"], "modelValid": _state["modelValid"],
                    "vEgo": _state["vEgo"],
                }, separators=(",", ":")).encode("utf-8") + b"\n"
                conn.sendall(hb)
                with _cond:
                    _last_emit_heartbeat = time.monotonic()
                time.sleep(HEARTBEAT_S)
    except (BrokenPipeError, ConnectionResetError, OSError):
        pass
    except Exception:
        traceback.print_exc()
    finally:
        try:
            conn.close()
        except OSError:
            pass
        print("[srnav-bridge] TCP client gone", addr, flush=True)


def _tcp_loop():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("0.0.0.0", TCP_PORT))
        s.listen(8)
        print("[srnav-bridge] TCP listening", TCP_PORT, flush=True)
        while True:
            conn, addr = s.accept()
            threading.Thread(target=_tcp_client, args=(conn, addr), daemon=True).start()


def _video_client(conn, addr):
    global _video_clients
    print("[srnav-bridge] VIDEO client", addr, flush=True)
    conn.settimeout(5.0)
    with _video_cond:
        _video_clients += 1
    last = -1
    try:
        while True:
            with _video_cond:
                if _video_seq == last or _video_latest is None:
                    _video_cond.wait(timeout=1.0)
                packet = _video_latest
                seq = _video_seq
            if packet is not None and seq != last:
                conn.sendall(packet)
                last = seq
            else:
                # No new frame yet. Detect a peer that closed while we were idle;
                # otherwise threads accumulate forever when camerad is not running.
                ready, _, _ = select.select([conn], [], [], 0)
                if ready and conn.recv(4096) == b"":
                    break
    except (BrokenPipeError, ConnectionResetError, OSError, socket.timeout):
        pass
    except Exception:
        traceback.print_exc()
    finally:
        try:
            conn.close()
        except OSError:
            pass
        with _video_cond:
            _video_clients -= 1
        print("[srnav-bridge] VIDEO client gone", addr, flush=True)


def _video_tcp_loop():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("0.0.0.0", VIDEO_PORT))
        s.listen(4)
        print("[srnav-bridge] VIDEO TCP listening", VIDEO_PORT, flush=True)
        while True:
            conn, addr = s.accept()
            threading.Thread(target=_video_client, args=(conn, addr), daemon=True).start()


def _hevc_client(conn, addr):
    """Send an unbroken IDR->P chain to one Android hardware decoder."""
    q = queue.Queue(maxsize=60)
    state = {"queue": q, "synced": False}
    with _hevc_lock:
        _hevc_states[id(conn)] = state
    print("[srnav-bridge] HW_HEVC client", addr, flush=True)
    conn.settimeout(5.0)
    try:
        while True:
            try:
                packet = q.get(timeout=1.0)
            except queue.Empty:
                ready, _, _ = select.select([conn], [], [], 0)
                if ready and conn.recv(4096) == b"":
                    break
                continue
            conn.sendall(packet)
    except (BrokenPipeError, ConnectionResetError, OSError, socket.timeout):
        pass
    except Exception:
        traceback.print_exc()
    finally:
        with _hevc_lock:
            _hevc_states.pop(id(conn), None)
        try:
            conn.close()
        except OSError:
            pass
        print("[srnav-bridge] HW_HEVC client gone", addr, flush=True)


def _hevc_tcp_loop():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("0.0.0.0", HEVC_PORT))
        s.listen(2)
        print("[srnav-bridge] HW_HEVC TCP listening", HEVC_PORT, flush=True)
        while True:
            conn, addr = s.accept()
            threading.Thread(target=_hevc_client, args=(conn, addr), daemon=True).start()


def _encode_road_frame(buf, Image, np):
    """NV12 (with padded stride) -> RGB PIL image -> downscaled JPEG bytes."""
    w, h, stride = buf.width, buf.height, buf.stride
    arr = np.frombuffer(buf.data, np.uint8)
    uv_height = ((h // 2) + 15) // 16 * 16
    uv_size = stride * uv_height
    y = arr[:buf.uv_offset].reshape(-1, stride)[:h, :w]
    uv = arr[buf.uv_offset:buf.uv_offset + uv_size].reshape(uv_height, stride)
    u = uv[:h // 2, 0:w // 2 * 2:2]
    v = uv[:h // 2, 1:w // 2 * 2:2]
    # PIL's YCbCr conversion uses the full-range BT.601 matrix, close to the
    # snapshot.py YUV->RGB used by OpenPilot on this platform.
    Y = Image.fromarray(y).resize((VIDEO_W, VIDEO_H), Image.Resampling.BILINEAR)
    U = Image.fromarray(u).resize((VIDEO_W, VIDEO_H), Image.Resampling.BILINEAR)
    V = Image.fromarray(v).resize((VIDEO_W, VIDEO_H), Image.Resampling.BILINEAR)
    img = Image.merge("YCbCr", (Y, U, V)).convert("RGB")
    return img


def _video_publisher():
    """Read camerad VisionIPC ROAD frames independently of modeld/onroad.

    Only connects/converts while a video client is attached and camerad's IPC
    socket exists. camerad is not always running (offroad without driver view
    or livestream); blocking connect() holds the GIL and would also stall the
    UDP discovery loop, so wait here without calling into VisionIPC.
    """
    global _video_latest, _video_seq
    while True:
        try:
            import io
            import numpy as np
            from PIL import Image
            from msgq.visionipc import VisionIpcClient, VisionStreamType
            break
        except Exception as exc:
            print("[srnav-bridge] waiting for visionipc/PIL (%s); retry 2s" % exc, flush=True)
            time.sleep(2.0)
    print("[srnav-bridge] video thread starting", flush=True)
    client = None
    last_publish = 0.0
    while True:
        try:
            with _video_lock:
                wanted = _video_clients > 0
            if client is None:
                if not wanted:
                    time.sleep(0.1)
                    continue
                if not os.path.exists("/tmp/visionipc_camerad"):
                    time.sleep(0.25)
                    continue
                client = VisionIpcClient("camerad", VisionStreamType.VISION_STREAM_ROAD, True)
                if not client.connect(False):
                    print("[srnav-bridge] VisionIPC connect failed; retry", flush=True)
                    client = None
                    time.sleep(1.0)
                    continue
                print("[srnav-bridge] VisionIPC ROAD connected", flush=True)
            buf = client.recv()
            if not wanted:
                # Still drain camera (we're subscribed); don't spend CPU encoding.
                continue
            now = time.monotonic()
            # Cap at ~12fps; conversion itself takes ~60ms on C3.
            if now - last_publish < 0.08:
                continue
            img = _encode_road_frame(buf, Image, np)
            out = io.BytesIO()
            img.save(out, "JPEG", quality=VIDEO_JPEG_QUALITY)
            jpg = out.getvalue()
            with _video_cond:
                _video_seq += 1
                _video_latest = struct.pack(
                    ">4sIIIII", VIDEO_MAGIC, len(jpg), _video_seq,
                    VIDEO_W, VIDEO_H, int(time.time() * 1000) & 0xFFFFFFFF,
                ) + jpg
                _video_cond.notify_all()
            last_publish = now
        except Exception:
            traceback.print_exc()
            client = None
            time.sleep(0.5)


def _udp_hello_payload():
    return HELLO + json.dumps({
        "proto": 1, "app": "srnav-c3-bridge", "tcpPort": TCP_PORT,
        "udpPort": UDP_PORT, "videoPort": VIDEO_PORT,
        "hwVideoPort": HEVC_PORT, "hwVideoCodec": "hevc",
        "model": "dsa302010/0814-max",
        "commit": "d304fdd5",
    }, separators=(",", ":")).encode("utf-8")


def _local_ipv4():
    """Return wlan0's IPv4 address as soon as WiFi is associated + DHCP is up."""
    s = None
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # SIOCGIFADDR works even if there is no default route/Internet yet.
        res = fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", b"wlan0"))
        ip = socket.inet_ntoa(res[20:24])
        if ip and ip != "0.0.0.0":
            return ip
    except Exception:
        pass
    finally:
        if s is not None:
            try:
                s.close()
            except Exception:
                pass
    try:
        # Fallback for systems where the interface has another name.
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        if ip and not ip.startswith("127.") and ip != "0.0.0.0":
            return ip
    except Exception:
        pass
    finally:
        if s is not None:
            try:
                s.close()
            except Exception:
                pass
    return None


ANNOUNCE_PARAM_PATH = "/data/params/d/SrnavUdpAnnounce"


def _announce_enabled():
    """Read the Developer toggle file. Missing/empty setting => enabled."""
    try:
        with open(ANNOUNCE_PARAM_PATH, "rb") as f:
            value = f.read(16).strip().lower()
    except OSError:
        return True
    return value not in (b"0", b"false")


def _udp_loop():
    payload = _udp_hello_payload()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.bind(("0.0.0.0", UDP_PORT))
        s.settimeout(0.4)
        print("[srnav-bridge] UDP discovery listening", UDP_PORT, flush=True)
        last_ip = None
        acked = False
        burst_start = 0.0
        next_announce = 0.0
        logged_ip = None
        last_enabled = None
        while True:
            data = None
            addr = None
            try:
                data, addr = s.recvfrom(256)
            except socket.timeout:
                pass
            except Exception:
                traceback.print_exc()
                time.sleep(0.2)
                continue

            if data is not None:
                if data.startswith(DISCOVER):
                    try:
                        s.sendto(payload, addr)
                    except Exception:
                        traceback.print_exc()
                elif data.startswith(SEEN):
                    if not acked:
                        print("[srnav-bridge] SR ACK received -> broadcast off", flush=True)
                    acked = True

            ip = _local_ipv4()
            now = time.monotonic()
            if ip != last_ip:
                last_ip = ip
                acked = False
                logged_ip = None
                next_announce = 0.0
                burst_start = now
                if ip:
                    print("[srnav-bridge] network ready %s -> active announce UDP %d"
                          % (ip, PUSH_PORT), flush=True)
                else:
                    print("[srnav-bridge] network not ready -> wait for wlan0 IP", flush=True)

            enabled = _announce_enabled()
            if enabled != last_enabled:
                last_enabled = enabled
                if enabled:
                    acked = False
                    logged_ip = None
                    burst_start = now
                    next_announce = now
                    print("[srnav-bridge] active announce enabled", flush=True)
                else:
                    print("[srnav-bridge] active announce disabled -> broadcast off", flush=True)

            if enabled and ip and not acked and now >= next_announce:
                subnet_bcast = ip.rsplit(".", 1)[0] + ".255"
                for target in (subnet_bcast, "255.255.255.255"):
                    try:
                        s.sendto(payload, (target, PUSH_PORT))
                    except Exception:
                        pass
                if logged_ip != ip:
                    logged_ip = ip
                    print("[srnav-bridge] announcing %s -> %s:%d (until SR ACK)"
                          % (ip, subnet_bcast, PUSH_PORT), flush=True)
                if now - burst_start < ANNOUNCE_FAST_WINDOW_S:
                    next_announce = now + ANNOUNCE_FAST_S
                else:
                    next_announce = now + ANNOUNCE_SLOW_S


def _navi_loop():
    """Receive Amap guidance directly from SRNav (UDP 48615).

    This is a display-only state store. It never publishes cereal messages or
    touches openpilot controls. The UI reads amap_nav.json and applies its own
    freshness TTL; the bridge only accepts snapshots from the SRNav app.
    """
    last_log_key = None
    seen = 0
    rejected = 0
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("0.0.0.0", NAV_PORT))
        print("[srnav-bridge] navi UDP listening", NAV_PORT, flush=True)
        while True:
            try:
                data, addr = s.recvfrom(32768)
                obj = json.loads(data.decode("utf-8"))
                if (not isinstance(obj, dict) or obj.get("type") != "srnav_amap_navi"
                        or obj.get("version") != 1):
                    rejected += 1
                    if rejected <= 5:
                        print("[srnav-bridge] navi reject peer=%s bytes=%d" % (addr[0], len(data)), flush=True)
                    continue
                obj["received_at_ms"] = int(time.time() * 1000)
                obj["received_from"] = addr[0]
                tmp = NAV_STATE_PATH + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
                os.replace(tmp, NAV_STATE_PATH)
                seen += 1
                log_key = (obj.get("nav_active"), obj.get("icon"), obj.get("instruction"),
                           obj.get("distance_m"), obj.get("road"), obj.get("speed_limit_kph"))
                if log_key != last_log_key or seen % 30 == 1:
                    last_log_key = log_key
                    print("[srnav-bridge] navi #%d from=%s active=%s icon=%s dist=%s road=%s limit=%s"
                          % (seen, addr[0], obj.get("nav_active"), obj.get("icon"),
                             obj.get("distance_m"), obj.get("road"), obj.get("speed_limit_kph")), flush=True)
            except (socket.timeout, TimeoutError):
                continue
            except Exception as exc:
                # A malformed or oversized packet must never affect model/video.
                rejected += 1
                if rejected <= 10:
                    print("[srnav-bridge] navi error %r" % (exc,), flush=True)
                time.sleep(0.05)


def main():
    threading.Thread(target=_publisher, daemon=True).start()
    threading.Thread(target=_tcp_loop, daemon=True).start()
    threading.Thread(target=_video_tcp_loop, daemon=True).start()
    threading.Thread(target=_video_publisher, daemon=True).start()
    threading.Thread(target=_hevc_tcp_loop, daemon=True).start()
    threading.Thread(target=_navi_loop, daemon=True).start()
    _udp_loop()


if __name__ == "__main__":
    main()
