"""托盘图标：控制"充电时也用耳机"开关。

绿色 = 自动模式（插着充电线时切到音箱）
橙色 = 充电时也用耳机（拔掉充电线后后台程序会自动把它关掉）

开关状态存在 mode.json，后台程序（audio_switch.py）每秒读一次，所以切换立即生效。
"""
import threading
import time

import pystray
from PIL import Image, ImageDraw

from mode_store import read_charge_use_headset, write_charge_use_headset

AUTO_COLOR = (60, 170, 90, 255)
OVERRIDE_COLOR = (255, 160, 0, 255)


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
    return "AudioSwitch：充电时也用耳机" if override else "AudioSwitch：自动"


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


def watch_file(icon, stop):
    """后台程序拔线后会自己把开关关掉，这里定期读文件让图标跟上。"""
    shown = None
    while not stop.is_set():
        current = read_charge_use_headset()
        if current != shown:
            shown = current
            refresh(icon)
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
            pystray.MenuItem("退出托盘", on_quit),
        ),
    )
    stop = threading.Event()
    threading.Thread(target=watch_file, args=(icon, stop), daemon=True).start()
    try:
        icon.run()
    finally:
        stop.set()


if __name__ == "__main__":
    main()
