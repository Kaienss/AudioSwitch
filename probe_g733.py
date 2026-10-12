"""Ping the G733 over HID++ once a second and report whether the headset answers.

Beeps cue the user: 1 beep at 10s (power off), 2 beeps at 30s (power on).
"""
import sys
import time
import winsound

import hid

VID, PID = 0x046D, 0x0AB5
USAGE_PAGE = 0xFF43
DURATION = int(sys.argv[1]) if len(sys.argv) > 1 else 60
CUES = [(15, 1, "CUE: POWER OFF"), (40, 2, "CUE: POWER ON")]
PING = bytes([0x11, 0xFF, 0x00, 0x1F, 0x00, 0x00, 0x5A]) + bytes(13)


def open_dev():
    for d in hid.enumerate(VID, PID):
        if d["usage_page"] == USAGE_PAGE:
            h = hid.device()
            h.open_path(d["path"])
            h.set_nonblocking(True)
            return h
    return None


def ping(h):
    """Return 'PONG', 'ERR xx' or 'TIMEOUT'."""
    while h.read(64):
        pass
    h.write(PING)
    deadline = time.time() + 0.8
    while time.time() < deadline:
        data = h.read(64)
        if data:
            if data[2] == 0x00 and data[3] == 0x1F:
                return "PONG " + bytes(data[:8]).hex(" ")
            if data[2] == 0xFF and data[3] == 0x00 and data[4] == 0x1F:
                return f"ERR {data[5]:02x}"
        time.sleep(0.01)
    return "TIMEOUT"


h = open_dev()
start = time.time()
cues = list(CUES)
last = -1
while time.time() - start < DURATION:
    now = time.time() - start
    if cues and now >= cues[0][0]:
        _, count, label = cues.pop(0)
        print(f"{now:6.1f}s {label}", flush=True)
        for _ in range(count):
            winsound.Beep(1000, 400)
            time.sleep(0.2)
    if int(now) != last:
        last = int(now)
        try:
            if h is None:
                h = open_dev()
            result = ping(h) if h else "NO-DEVICE"
        except OSError as e:
            result = f"OSERROR {e}"
            h = None
        print(f"{now:6.1f}s {result}", flush=True)
    time.sleep(0.05)
print("done", flush=True)
