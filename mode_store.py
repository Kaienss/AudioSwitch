"""开关状态的读写。

后台切换程序（audio_switch.py）和托盘程序（tray.py）是两个独立进程，
通过脚本旁边的 mode.json 共享"充电时也用耳机"这个开关。
"""
import json
import os
from pathlib import Path

MODE_FILE = Path(__file__).with_name("mode.json")


def read_charge_use_headset():
    """读开关。文件不存在或内容损坏时按关闭处理（即默认的自动模式）。"""
    try:
        data = json.loads(MODE_FILE.read_text(encoding="utf-8"))
        return bool(data.get("charge_use_headset", False))
    except (OSError, ValueError, AttributeError):
        return False


def write_charge_use_headset(value):
    """写开关。先写临时文件再替换，避免另一个进程读到写了一半的内容。"""
    tmp = MODE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"charge_use_headset": bool(value)}), encoding="utf-8")
    os.replace(tmp, MODE_FILE)
