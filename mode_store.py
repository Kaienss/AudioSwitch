"""开关和设置的读写。

后台切换程序（audio_switch.py）和托盘程序（tray.py）是两个独立进程，通过脚本旁边的文件共享状态：

- mode.json    "充电时也用耳机"开关。托盘和后台都会写（后台在拔线后自动关闭它）。
- speaker.json 备用设备（耳机关机或充电时切到哪里）。只有托盘写，后台只读。
               两个文件分开，是为了避免两个进程同时读-改-写同一个文件而丢更新。
"""
import json
import os
from pathlib import Path

MODE_FILE = Path(__file__).with_name("mode.json")
SPEAKER_FILE = Path(__file__).with_name("speaker.json")

# 没有在托盘里选过备用设备时使用的默认设备（按名字片段匹配）
DEFAULT_SPEAKER_NAME = "Hd Soaiy"


def _read_json(path):
    """读 JSON 文件。文件不存在或内容损坏时返回空字典。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path, data):
    """先写临时文件再替换，避免另一个进程读到写了一半的内容。"""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def read_charge_use_headset():
    """读开关。文件不存在或损坏时按关闭处理（即默认的自动模式）。"""
    return bool(_read_json(MODE_FILE).get("charge_use_headset", False))


def write_charge_use_headset(value):
    _write_json(MODE_FILE, {"charge_use_headset": bool(value)})


def read_speaker():
    """读备用设备，返回 (设备ID, 设备名)；没选过返回 (None, None)。"""
    data = _read_json(SPEAKER_FILE)
    device_id = data.get("id")
    if isinstance(device_id, str) and device_id:
        return device_id, data.get("name") or device_id
    return None, None


def write_speaker(device_id, name):
    _write_json(SPEAKER_FILE, {"id": device_id, "name": name})
