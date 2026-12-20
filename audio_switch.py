"""根据罗技 G733 耳机是否开机，自动在耳机和蓝牙音箱之间切换 Windows 默认播放设备。

为什么需要这个程序：
    G733 的 USB 接收器插着的时候，Windows 里的 "Speakers (Logitech G733...)" 设备一直显示可用，
    哪怕耳机本身是关机的。所以 Windows 无法自己回退到别的设备。

怎么判断耳机开没开：
    通过接收器的 HID++（罗技私有协议）通道，每秒问耳机一个问题。
      - 耳机开机：耳机会回答，我们收到正常数据。
      - 耳机关机：接收器转发不了，自己回一个错误报文，错误码是 0x05。
    （这个判据是实验对比开机/关机两种状态得出的。）
"""
import logging
import os
import subprocess
import time
from pathlib import Path

import hid  # hidapi：直接读写 USB HID 设备

from mode_store import (
    DEFAULT_SPEAKER_NAME,
    read_charge_use_headset,
    read_speaker,
    write_charge_use_headset,
)

# ---- 设备标识 --------------------------------------------------------------------------
VID, PID = 0x046D, 0x0AB5  # 罗技 G733 接收器的 USB 厂商号 / 产品号
USAGE_PAGE = 0xFF43  # 该接收器上的 HID++ 通道（G HUB 读电量、控灯光也走这里）

# 切换目标是 (类型, 值)：类型 "name" 用名字片段匹配，类型 "id" 用设备 ID 精确匹配。
# 耳机固定按名字找；备用设备优先用托盘里选的（按 ID），没选过就用默认名字。
HEADSET_TARGET = ("name", "Logitech G733")

# ---- 参数 ------------------------------------------------------------------------------
POLL_SECONDS = 1.0  # 多久问一次耳机
CONFIRM_READS = 2  # 连续几次读数一致才算状态真的变了（防抖）
PROBE_FEATURE = 0x08  # 向耳机的几号功能发请求；必须是耳机才有的功能，不能是接收器自己能答的根功能 0
# 8 号功能是电池电压测量：回复里第 5、6 字节是电压(mV)，第 7 字节是状态标志。
# 实测标志：没插充电线 = 0x01，插着充电线 = 0x07，所以用 0x06 这两位判断"插着线"。
CHARGE_FLAG_MASK = 0x06
REPLY_TIMEOUT = 0.8  # 等回复的最长秒数

# 耳机的三种状态。只有 USABLE（开机且没插线）才把声音切给耳机。
OFF, CHARGING, USABLE = "off", "charging", "usable"

# 日志写在脚本旁边，出问题时看这个文件
LOG_FILE = Path(__file__).with_name("audio_switch.log")
logging.basicConfig(
    filename=LOG_FILE,
    level=logging.INFO,
    format="%(asctime)s %(message)s",
)
log = logging.getLogger("audio_switch")


def open_receiver():
    """找到并打开接收器的 HID++ 通道。

    一个 USB 设备在 Windows 里会拆成好几个 HID 接口，这里只要 usage_page 为 0xFF43 的那个。
    找不到（比如接收器被拔掉）返回 None。
    """
    for d in hid.enumerate(VID, PID):
        if d["usage_page"] == USAGE_PAGE:
            h = hid.device()
            h.open_path(d["path"])
            h.set_nonblocking(True)  # read() 没数据时立即返回，不阻塞
            return h
    return None


def headset_state(h):
    """问耳机一次，返回 OFF（关机）/ CHARGING（开机但插着充电线）/ USABLE（开机没插线）/
    None（超时没收到回复，状态未知）。

    报文格式（HID++ 长报文，共 20 字节）：
        请求： 11  ff  <功能号>  <函数号<<4 | 序号>  <16 字节参数>
                 │   └ 设备号：0xff，表示接收器后面接的那个设备
                 └ 报文类型 0x11 = 长报文
        正常回复： 11 ff <功能号> <函数号|序号> <数据...>
        错误回复： 11 ff ff <功能号> <函数号|序号> <错误码> ...
    本程序发的是"4 号功能的 0 号函数"，序号取 0xF，所以第 4 字节是 0x0F。
    """
    # 先清掉缓冲区里残留的旧报文（比如 G HUB 触发的通知），免得误当成我们这次的回复
    while h.read(64):
        pass

    h.write(bytes([0x11, 0xFF, PROBE_FEATURE, 0x0F]) + bytes(16))

    deadline = time.time() + REPLY_TIMEOUT
    while time.time() < deadline:
        d = h.read(64)
        if d:
            # 正常回复：耳机在线，再看状态标志判断有没有插充电线
            if d[2] == PROBE_FEATURE and d[3] == 0x0F:
                return CHARGING if d[6] & CHARGE_FLAG_MASK else USABLE
            # 错误回复：第 3 字节是 0xff，第 6 字节是错误码。0x05 = 耳机不在线
            if d[2] == 0xFF and d[3] == PROBE_FEATURE and d[4] == 0x0F:
                return OFF if d[5] == 0x05 else None
            # 其他报文（别的程序的通知等）直接忽略，继续等
        time.sleep(0.01)
    return None


def speaker_target():
    """备用设备：托盘里选过就按 ID 找，没选过就按默认名字找。"""
    device_id, _ = read_speaker()
    return ("id", device_id) if device_id else ("name", DEFAULT_SPEAKER_NAME)


def set_default_playback(target):
    """把 target 指定的播放设备设为默认。target 是 (类型, 值)，见 HEADSET_TARGET 的注释。

    Windows 没有简单的公开接口设默认设备，所以借用 AudioDeviceCmdlets 这个 PowerShell 模块。
    Set-AudioDevice 会同时设置"默认设备"和"默认通信设备"。
    设备不存在（例如音箱没连上）时只会输出 'not found'，不会报错也不会改任何东西。
    """
    kind, value = target
    value = value.replace("'", "''")  # PowerShell 单引号字符串里的单引号要写成两个
    if kind == "id":
        condition = "$_.ID -eq '%s'" % value
    else:
        condition = "$_.Name -like '*%s*'" % value
    script = (
        "Import-Module AudioDeviceCmdlets; "
        "$d = Get-AudioDevice -List | Where-Object { $_.Type -eq 'Playback' -and %s } "
        "| Select-Object -First 1; "
        "if ($d) { Set-AudioDevice -ID $d.ID | Out-Null; 'set ' + $d.Name } else { 'not found' }"
    ) % condition
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        timeout=30,
        creationflags=subprocess.CREATE_NO_WINDOW,  # 不弹出黑窗口
    )
    output = result.stdout.strip()
    log.info("switch to %r: %s %s", target, output, result.stderr.strip())
    return output


def notify(title, message):
    """弹一个 Windows 通知（toast）。失败只记日志，绝不能影响切换主循环。

    标题和内容通过环境变量传给 PowerShell，避免设备名里的引号之类破坏脚本。
    通知左上角显示的应用名来自 AppUserModelID。这里在当前用户的注册表里注册一个叫 AudioSwitch 的
    （HKCU，不需要管理员权限，每次执行都是幂等的），否则会显示成 "Windows PowerShell"。
    """
    script = (
        "$app = 'AudioSwitch'; "
        "$key = 'HKCU:\\Software\\Classes\\AppUserModelId\\' + $app; "
        "if (-not (Test-Path $key)) { New-Item $key -Force | Out-Null }; "
        "New-ItemProperty $key -Name DisplayName -Value $app -PropertyType String -Force | Out-Null; "
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, "
        "ContentType = WindowsRuntime] | Out-Null; "
        "$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent('ToastText02'); "
        "$t = $x.GetElementsByTagName('text'); "
        "$t.Item(0).AppendChild($x.CreateTextNode($env:AS_TITLE)) | Out-Null; "
        "$t.Item(1).AppendChild($x.CreateTextNode($env:AS_MESSAGE)) | Out-Null; "
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app)"
        ".Show([Windows.UI.Notifications.ToastNotification]::new($x))"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            env={**os.environ, "AS_TITLE": title, "AS_MESSAGE": message},
            capture_output=True,
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as e:
        log.info("notify failed: %s", e)


def main():
    log.info("started")
    receiver = None
    applied = None  # 上一次已经执行过切换的目标（见 HEADSET_TARGET 的 (类型, 值) 格式；None=还没切过）
    candidate, streak = None, 0  # 防抖：最近一次读数及其连续出现的次数
    override_used = False  # 开关是否已经在某次充电期间起过作用；拔线后据此自动关闭开关

    while True:
        # --- 1. 读状态 ---
        try:
            if receiver is None:
                receiver = open_receiver()  # 首次启动，或上次出错后重连
            state = headset_state(receiver) if receiver else None
        except OSError as e:
            # 耳机上线时接收器可能重置 HID 句柄，导致读写失败；丢掉句柄，下一轮重新打开
            log.info("receiver error: %s", e)
            receiver, state = None, None

        # --- 1.5 手动开关 ---
        # 开关打开时，"充电中"当作"可用"，充电期间继续用耳机。耳机关机不受影响。
        # 拔线（读到 USABLE）后自动把开关关掉，下次插线又回到默认的切音箱。
        # 只有开关在充电期间真的起过作用才会被关掉，所以可以在没插线时提前打开。
        if state == CHARGING and read_charge_use_headset():
            override_used = True
            state = USABLE
        elif state == USABLE and override_used:
            write_charge_use_headset(False)
            override_used = False
            log.info("charger unplugged, manual override cleared")

        # --- 2. 防抖：连续 CONFIRM_READS 次读数相同才认定 ---
        if state is not None:  # None 表示没得到有效读数，直接忽略，不改变任何状态
            streak = streak + 1 if state == candidate else 1
            candidate = state

            # --- 3. 状态确认且目标和上次不同，才真正切换 ---
            # 只有 USABLE 才用耳机；关机和充电都用备用设备。
            # 比较的是"目标设备"而不是"耳机状态"，所以在备用设备状态下于托盘里换了备用设备，
            # 也会立即切过去。
            # 程序刚启动时 applied 为 None，所以第一次读数也会触发一次切换，
            # 保证启动后默认设备和耳机实际状态一致。
            target = HEADSET_TARGET if state == USABLE else speaker_target()
            if streak >= CONFIRM_READS and target != applied:
                log.info("headset %s -> %s", state, target)
                output = set_default_playback(target)
                applied = target
                if output.startswith("set "):
                    reason = "耳机可用" if state == USABLE else "耳机不可用（%s）" % state
                    notify("已切换播放设备", "%s\n%s" % (output[4:], reason))
                else:
                    notify("切换失败：找不到设备", "耳机状态：%s" % state)

        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
