"""Log raw HID input reports from the G733 receiver so we can spot power on/off events.

Lighting traffic (sub-ID 0x04) is dropped. Beeps cue the user: 1 beep at 10s (power off),
2 beeps at 30s (power on).
"""
import sys
import time
import winsound

import hid

VID, PID = 0x046D, 0x0AB5
DURATION = int(sys.argv[1]) if len(sys.argv) > 1 else 50
CUES = [(10, 1, "CUE: POWER OFF"), (30, 2, "CUE: POWER ON")]

handles = []
for d in hid.enumerate(VID, PID):
    if d["usage_page"] in (0xFF43, 0xFF00):
        h = hid.device()
        h.open_path(d["path"])
        h.set_nonblocking(True)
        handles.append((hex(d["usage_page"]), h))

start = time.time()
cues = list(CUES)
while time.time() - start < DURATION:
    now = time.time() - start
    if cues and now >= cues[0][0]:
        _, count, label = cues.pop(0)
        print(f"{now:6.1f}s {label}", flush=True)
        for _ in range(count):
            winsound.Beep(1000, 400)
            time.sleep(0.2)
    for name, h in handles:
        data = h.read(64)
        if data and not (len(data) > 2 and data[2] == 0x04):
            print(f"{time.time() - start:6.1f}s {name} {bytes(data).hex(' ')}", flush=True)
    time.sleep(0.01)
print("done", flush=True)
