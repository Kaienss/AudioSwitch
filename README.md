# AudioSwitch

根据罗技 G733 耳机是否开机，自动在耳机和蓝牙音箱之间切换 Windows 默认播放设备。

- 耳机开机且没插充电线 → 默认播放设备切到 G733
- 耳机关机，或插着充电线 → 默认播放设备切到蓝牙音箱

仅支持 Windows。

## 原理

G733 的 USB 接收器插着时，Windows 里的 G733 播放设备一直显示可用，哪怕耳机是关机的，所以 Windows 无法自己回退到别的设备。

本程序每秒通过接收器的 HID++ 通道（`usage page 0xFF43`）向耳机发一个查询：

| 耳机状态 | 接收器返回 |
|---|---|
| 开机 | 正常数据 |
| 关机 | 错误报文，错误码 `0x05` |

开机时的回复来自 8 号功能（电池电压测量）：第 5、6 字节是电压（mV），第 7 字节是状态标志，实测没插充电线是 `0x01`，插着线是 `0x07`，程序用 `0x06` 这两位判断是否插着线。

G733 充电时不会自己关机，G HUB 里也没有这个设置，所以把「插着线」也当成「不用耳机」。

连续两次读数一致才切换（防抖）。切换用 PowerShell 模块 `AudioDeviceCmdlets` 设置默认设备。

不依赖 Logitech G HUB。

> 已验证：电充满（电压约 4196mV）后插着线，状态标志仍是 `0x07`，不会变回 `0x01`，所以充满后不会误判成拔线。
>
> 「关机返回 `0x05`」是在 G733 + 对应接收器（VID `046D`，PID `0AB5`）上实测出来的，不是协议文档里查到的。换其他型号需要重新验证，见下面的「换设备时重新校准」。

## 文件

| 文件 | 作用 |
|---|---|
| `audio_switch.py` | 主程序，常驻后台 |
| `tray.py` | 托盘图标，控制「充电时也用耳机」开关 |
| `mode_store.py` | 两个程序共用的设置读写（`mode.json`、`speaker.json`），以及默认备用设备名 |
| `query_g733.py` | 一次性查询耳机，打印原始回复，用来对比开机和关机 |
| `probe_g733.py` | 每秒 ping 一次接收器，带提示音（调试用） |
| `sniff_g733.py` | 监听接收器的所有 HID 报文（调试用） |
| `requirements.txt` | Python 依赖 |

## 手动开关

默认插着充电线就切到音箱。如果想插着线继续用耳机，右键托盘图标，勾选「充电时也用耳机」：

- 图标绿色 = 自动模式，橙色 = 充电时也用耳机。
- 拔掉充电线后，开关会自动关闭，下次插线又回到默认。
- 耳机关机时不受开关影响，一律切音箱。
- 可以在没插线时提前勾选，插线时才起作用。

开关状态存在 `mode.json`，后台程序每秒读一次，所以立即生效。

## 选择备用设备

「耳机不可用」（关机或插着线）时切换到哪个设备，可以在托盘菜单里选：右键托盘图标 →「耳机不可用时切换到」→ 点选设备。

- 列表是当前**已连接**的播放设备（不含 G733 本身）。没连上的蓝牙音箱不会出现，要先连上再选。列表每 10 秒刷新一次。
- 选择存在 `speaker.json`，按设备 ID 记录。
- 如果你正处于备用设备状态（耳机关机或插着线）时换选择，会**立即**切过去；正在用耳机时换选择，要等到耳机不可用时才生效。
- 没选过时，用 `mode_store.py` 里的 `DEFAULT_SPEAKER_NAME`（按名字片段匹配）。
- 选定的设备如果当时没连上，这次切换会失败（日志里记 `not found`），不会自动重试。

## 安装

1. 安装 Python 3，然后在项目目录里：

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

2. 安装 PowerShell 模块（装到当前用户，不需要管理员权限）：

   ```powershell
   Install-Module AudioDeviceCmdlets -Scope CurrentUser
   ```

3. 先让蓝牙音箱在这台电脑上配对连接。启动托盘后，在「耳机不可用时切换到」里选它即可；
   也可以把 `mode_store.py` 里的 `DEFAULT_SPEAKER_NAME` 改成它在 Windows 声音设置里的名字（支持名字片段匹配），作为没选过时的默认值。

   同一时间 Windows 只支持一个启用的蓝牙适配器，如果有多个，请只启用一个。

4. 测试运行：

   ```powershell
   .\.venv\Scripts\python.exe audio_switch.py
   ```

   托盘另开一个窗口运行：`.\.venv\Scripts\python.exe tray.py`。

   日志写在 `audio_switch.log`。开关耳机，看日志里有没有 `headset ON` / `headset OFF`，并确认默认设备确实跟着变了。

## 开机自启

注册一个登录时运行的计划任务（把路径换成实际位置，不需要管理员权限）：

```powershell
$dir = 'C:\path\to\AudioSwitch'
$action  = New-ScheduledTaskAction -Execute "$dir\.venv\Scripts\pythonw.exe" -Argument 'audio_switch.py' -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName 'AudioSwitch' -Action $action -Trigger $trigger -Settings $settings -Force
```

托盘也要单独注册一个登录任务，同样的写法，把 `audio_switch.py` 换成 `tray.py`，任务名用 `AudioSwitchTray`。

停止并卸载：

```powershell
Unregister-ScheduledTask -TaskName AudioSwitch -Confirm:$false
Unregister-ScheduledTask -TaskName AudioSwitchTray -Confirm:$false
Stop-Process -Name pythonw -Force
```

## 换设备时重新校准

如果换了耳机型号，或者更新固件后切换失效：

1. 修改 `audio_switch.py` 顶部的 `VID`、`PID`、`USAGE_PAGE`。可以用 `hid.enumerate()` 列出接收器的所有 HID 接口。
2. 耳机**开机**时运行 `query_g733.py`，记录回复。
3. 耳机**关机**时再运行一次，对比。找到一个开机有正常回复、关机返回固定错误的功能号，设为 `PROBE_FEATURE`，并确认错误码（目前判断的是 `0x05`）。
4. 如果要保留「充电时切到音箱」，再对比插线和没插线时回复里哪一位变了，更新 `CHARGE_FLAG_MASK`。

注意不要用根功能（`0x00`）：它由接收器自己应答，开机关机都有回复，区分不了。

## 排查

- **音箱断断续续**：2.4GHz 无线接收器（罗技 LIGHTSPEED 等）离蓝牙适配器太近会互相干扰。用 USB 延长线把接收器拉远，并尽量用 USB 2.0 口。
- **日志里 `not found`**：说明没找到备用设备，通常是音箱没连上，或默认名字不匹配。
- **日志里 `receiver error`**：耳机上线时接收器可能重置 HID 句柄，程序会自动重连，偶发是正常的。
