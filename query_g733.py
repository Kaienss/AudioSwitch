"""One-shot HID++ queries to the G733 via the receiver; prints raw replies."""
import time

import hid

VID, PID, PAGE = 0x046D, 0x0AB5, 0xFF43


def open_dev():
    for d in hid.enumerate(VID, PID):
        if d["usage_page"] == PAGE:
            h = hid.device()
            h.open_path(d["path"])
            h.set_nonblocking(True)
            return h


def query(h, feature_idx, fn):
    while h.read(64):
        pass
    h.write(bytes([0x11, 0xFF, feature_idx, (fn << 4) | 0x0F]) + bytes(16))
    deadline = time.time() + 0.8
    while time.time() < deadline:
        d = h.read(64)
        if d and ((d[2] == feature_idx and d[3] == ((fn << 4) | 0x0F)) or (d[2] == 0xFF and d[3] == feature_idx and d[4] == ((fn << 4) | 0x0F))):
            return bytes(d[:12]).hex(" ")
        time.sleep(0.01)
    return "TIMEOUT"


h = open_dev()
for idx in (0x04, 0x05, 0x07, 0x08):
    for fn in (0, 1):
        print(f"idx={idx:02x} fn={fn}: {query(h, idx, fn)}")
