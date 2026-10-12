"""托盘图标：控制"充电时也用耳机"开关，并选择耳机不可用时切换到哪个设备。

图标颜色：
    绿色 = 自动模式（插着充电线时切到备用设备）
    橙色 = 充电时也用耳机（拔掉充电线后后台程序会自动把它关掉）

设置都存在脚本旁边的文件里（见 mode_store.py），后台程序（audio_switch.py）每秒读一次，
所以改了立即生效。
"""
import subprocess
import threading

import pystray
from PIL import Image, ImageDraw

from mode_store import (
    DEFAULT_SPEAKER_NAME,
    read_charge_use_headset,
    read_speaker,
    write_charge_use_headset,
    write_speaker,
)

AUTO_COLOR = (60, 170, 90, 255)
OVERRIDE_COLOR = (255, 160, 0, 255)
DEVICE_REFRESH_SECONDS = 10  # 设备列表多久重新读一次
HEADSET_KEYWORD = "Logitech G733"  # 耳机本身不能当备用设备，从列表里去掉

_devices = []  # [(设备ID, 设备名)]，由后台线程刷新，菜单打开时直接读缓存
_devices_lock = threading.Lock()


def list_playback_devices():
    """用 AudioDeviceCmdlets 列出当前可用的播放设备，返回 [(ID, 名字)]。出错时返回 None。"""
    script = (
        "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
        "Import-Module AudioDeviceCmdlets; "
        "Get-AudioDevice -List | Where-Object { $_.Type -eq 'Playback' } "
        "| ForEach-Object { $_.ID + '|' + $_.Name }"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    devices = []
    for line in result.stdout.decode("utf-8", errors="replace").splitlines():
        device_id, sep, name = line.strip().partition("|")
        if sep and device_id and HEADSET_KEYWORD not in name:
            devices.append((device_id, name))
    return devices


def make_icon(override):
    """画一个带耳机轮廓的圆形图标，颜色表示当前模式。"""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, 62, 62), fill=OVERRIDE_COLOR if override else AUTO_COLOR)
    d.arc((16, 14, 48, 46), 180, 360, fill="white", width=4)  # 头梁
    d.rectangle((13, 30, 22, 46), fill="white")  # 左耳罩
    d.rectangle((42, 30, 51, 46), fill="white")  # 右耳罩
    return img


def title_for(override):
    mode = "充电时也用耳机" if override else "自动"
    _, speaker_name = read_speaker()
    return f"AudioSwitch：{mode}\n备用设备：{speaker_name or DEFAULT_SPEAKER_NAME}"


def on_toggle(icon, item):
    write_charge_use_headset(not read_charge_use_headset())
    refresh(icon)


def on_quit(icon, item):
    icon.stop()


def refresh(icon):
    override = read_charge_use_headset()
    icon.icon = make_icon(override)
    icon.title = title_for(override)
    icon.update_menu()


# ---- 备用设备子菜单 --------------------------------------------------------------------
def is_selected(device_id, name):
    """这个设备是不是当前选中的备用设备。没选过时，按默认名字匹配。"""
    selected_id, _ = read_speaker()
    if selected_id:
        return device_id == selected_id
    return DEFAULT_SPEAKER_NAME in name


def make_select_action(device_id, name):
    def action(icon, item):
        write_speaker(device_id, name)
        refresh(icon)

    return action


def speaker_menu_items():
    """每次 update_menu() 重建菜单时调用：用缓存的设备列表生成单选项。"""
    with _devices_lock:
        devices = list(_devices)
    if not devices:
        yield pystray.MenuItem("（没有读到可用设备）", None, enabled=False)
        return
    for device_id, name in devices:
        yield pystray.MenuItem(
            name,
            make_select_action(device_id, name),
            checked=lambda item, i=device_id, n=name: is_selected(i, n),
            radio=True,
        )


# ---- 后台线程 --------------------------------------------------------------------------
def watch(icon, stop):
    """定期读设置文件，让图标跟上后台程序自己做的修改（比如拔线后开关被自动关掉）；
    同时定期刷新设备列表（音箱连上或断开时列表会变）。"""
    shown = None
    since_devices = DEVICE_REFRESH_SECONDS  # 立刻读一次
    while not stop.is_set():
        current = (read_charge_use_headset(), read_speaker())
        if current != shown:
            shown = current
            refresh(icon)
        if since_devices >= DEVICE_REFRESH_SECONDS:
            since_devices = 0
            devices = list_playback_devices()
            if devices is not None:
                with _devices_lock:
                    changed = devices != _devices
                    _devices[:] = devices
                # Windows 上 pystray 只在 update_menu() 时才重新生成菜单，列表变了必须主动通知
                if changed:
                    icon.update_menu()
        since_devices += 1
        stop.wait(1.0)


def main():
    override = read_charge_use_headset()
    icon = pystray.Icon(
        "AudioSwitch",
        make_icon(override),
        title_for(override),
        menu=pystray.Menu(
            pystray.MenuItem(
                "充电时也用耳机",
                on_toggle,
                checked=lambda item: read_charge_use_headset(),
            ),
            pystray.MenuItem("耳机不可用时切换到", pystray.Menu(speaker_menu_items)),
            pystray.MenuItem("退出托盘", on_quit),
        ),
    )
    stop = threading.Event()
    threading.Thread(target=watch, args=(icon, stop), daemon=True).start()
    try:
        icon.run()
    finally:
        stop.set()


if __name__ == "__main__":
    main()
