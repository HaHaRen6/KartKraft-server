# KartKraft dedicated server launcher

简体中文 | [English](README.en.md)

> 这是一个非官方的 KartKraft 独立服务器启动器，可在 Windows 上启动无画面的独立服务器。玩家使用 Steam 客户端加入。已实测本机客户端与通过 Radmin VPN 连接的远程客户端同场练习。
>
> **开发测试版，仍有较多已知 Bug。**

当前版本为 `0.1.1`。Windows 自测包包含启动器与运行环境。Git 源码可用于开发和审查，运行时需单独准备。 [版本说明](CHANGELOG.md) · [发行准备](docs/RELEASING.md) · [开发相关](docs/DEVELOPMENT.md)

## 大致原理

启动器通过 PowerShell 和 Frida 在新进程中启用游戏的独立服务器模式。玩家注册、发车位、计时、车辆同步与碰撞沿用 KartKraft 的原生机制。客户端使用自己的 Steam 身份，通过服务器的 IPv4 和 UDP 端口连接。

![KartKraft 联机原理图，展示 Steam、服务器启动器、独立服务器、本机客户端和远程客户端之间的关系](docs/images/kartkraft-network-architecture.jpg)

## 快速开始

### 局域网连接

- **同一局域网**。远程客户端使用服务器的局域网 IPv4 和游戏 UDP 端口连接。
- **异地连接**。可以用 Radmin VPN 建立虚拟局域网。在服务器和远程客户端所在的电脑上安装 Radmin VPN。开服者创建网络，远程玩家加入同一个网络，再使用 Radmin VPN 界面显示的服务器 IPv4。 [Radmin VPN 官网](https://www.radmin-vpn.com/cn/) · [官方连接指南](https://www.radmin-vpn.com/cn/help/)

### 服务器

[前往 GitHub Releases 下载 Windows x64 整包](https://github.com/HaHaRen6/KartKraft-server/releases)

在运行服务器的 Windows x64 电脑上登录 Steam，并安装 **KartKraft 1.1.4.3127（Steam build 10203351）**。保留完整的服务器文件夹。

1. 双击 Windows 包中的 `KartKraftServer.exe` 打开启动器。
2. 选择练习赛或正赛，再选地图、车型和碰撞设置。「进阶设置」默认监听 `0.0.0.0:18886`。
3. 点击「启动服务器」，等状态显示「可加入」。结束时点击「停止服务器」。

### 驾驶准备

**首次加入或更换电脑、Steam 账号、车型时，在客户端所在电脑清空 KartKraft 的 Steam 启动项，用自己的账号单人驾驶所选车辆一次并退出。** 启动器和远程连接脚本都从该 Windows 用户的单人日志读取身份和配车，当前日志缺少单人记录时会查找备份。

### 本机客户端

服务器显示「可加入」后，在启动器点击「启动本机客机」。启动器会使用当前服务器的地址和端口打开游戏。 本机客机启动时带 `-EnableGRPC=false`，关闭赛事排程服务的连接及重试。

### 远程客户端

在另一台电脑上安装相同版本的 KartKraft，登录自己的 Steam 账号。使用下方命令即可生成 Steam 启动项，无需下载服务器包。

也可用启动器「保存设置」右侧的「复制远程启动项」。已有远程 Guest 配置时，输入远程电脑的 Guest 路径或旧启动项，可直接复制到 Steam。首次连接或更换 IP、端口时，复制 PowerShell 命令到远程电脑运行，命令会用远程玩家自己的单人日志生成配置，并把 Steam 启动项放入远程电脑的剪贴板。服务器监听 `0.0.0.0` 时，在弹窗输入远程车手能够访问的局域网或 VPN IPv4。

1. 请开服者提供服务器的局域网或 Radmin VPN IPv4 和 UDP 端口，并确认服务器已显示「可加入」。
2. 在远程客户端所在电脑打开 Windows PowerShell。修改下方代码中的 `$address` 和 `$port`，粘贴并运行整段代码。
3. 将输出的 `-UserDir="..." -EnableGRPC=false` 整行粘贴到 Steam → KartKraft → 属性 → 通用 → 启动选项，再从 Steam 启动游戏。

<details>
<summary><strong>首次生成客户端连接配置（无需下载脚本）</strong></summary>

```powershell
& {
    $address = '填写服务器的IPv4'  # 使用服务器的局域网或 Radmin VPN 地址
    $port = 18886                 # 使用服务器的 UDP 端口
    $ErrorActionPreference = 'Stop'
    $ip = $address -as [ipaddress]
    if (-not $ip -or $ip.AddressFamily -ne 'InterNetwork' -or
        $ip.ToString() -ne $address -or $ip.GetAddressBytes()[0] -notin (1..223)) {
        throw '请输入服务器的 IPv4 地址。'
    }
    if ($port -isnot [int] -or $port -lt 1 -or $port -gt 65535) { throw 'UDP 端口必须为 1–65535 的整数。' }

    $saved = "$env:LOCALAPPDATA\project_k\Saved"
    $logs = Get-ChildItem -LiteralPath "$saved\Logs" -Filter 'project_k*.log' -File -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending
    $travel = foreach ($log in $logs) {
        $last = Select-String -LiteralPath $log.FullName -Encoding UTF8 -Pattern 'LogNet: Browse: /Game/.*\?PlayerID=' |
            Select-Object -Last 1
        if ($last) { $last.Line; break }
    }
    if (-not $travel) { throw '未找到单人驾驶记录。请清空 Steam 启动选项，单人驾驶一次并退出。' }

    $keys = 'PlayerID|PlayerDisplayName|VehicleEntityID|AvatarEntityID|TeamEntityID|DroneEntityID|SelectedVehicleConfiguration|SelectedAvatarConfiguration|SelectedTeamHQConfiguration|SelectedDroneConfiguration|PreferredRaceNumber|BackendSourceHash'
    $options = @{}
    foreach ($m in [regex]::Matches($travel, "\?($keys)=([^?\r\n]*)")) {
        $options[$m.Groups[1].Value] = $m.Groups[2].Value
    }
    $player = $options['PlayerID'] -as [guid]
    if (-not $player -or $player -eq [guid]::Empty) { throw '本机单人身份无效。请重新单人驾驶并退出。' }
    $identity = ($keys.Split('|') | Where-Object { $options.ContainsKey($_) } | ForEach-Object { "?$_=$($options[$_])" }) -join ''

    $profile = "$env:LOCALAPPDATA\KartKraft-Client\Guest-$([guid]::NewGuid().ToString('N'))"
    $config = "$profile\Saved\Config\WindowsNoEditor"
    [IO.Directory]::CreateDirectory($config) | Out-Null
    [IO.File]::WriteAllLines("$config\Game.ini", @('[/Script/project_k.BDGameInstance]', "MainMenuLevelName=${address}:$port$identity"))
    foreach ($name in 'Input.ini', 'GameUserSettings.ini', 'Preferences.ini') {
        $source = "$saved\Config\WindowsNoEditor\$name"
        if (Test-Path -LiteralPath $source -PathType Leaf) { Copy-Item -LiteralPath $source -Destination $config }
    }
    $launch = '-UserDir="{0}" -EnableGRPC=false' -f $profile
    [IO.File]::WriteAllText("$profile\launch-options.txt", $launch)
    $launch
}
```

</details>

两类客户端加入后的操作相同。练习赛进候车区后点 **DRIVE**。正赛须在滚动发车前加入并进入发车区。

## 注意事项

### 开服与连接

- **游戏版本**。服务器、本机客户端和远程客户端都使用快速开始中列出的 KartKraft 版本。启动器会校验服务器所用的游戏可执行文件。若 Steam 更新后提示 `Unsupported game build`，当前版本的启动器需要重新适配和验证。
- **监听地址与连接地址**。服务器用 `0.0.0.0` 监听全部 IPv4 网卡。本机客户端由启动器连接 `127.0.0.1`，远程客户端填写可访问的服务器网卡地址。如果服务器只监听 `127.0.0.1`，仅本机客户端可加入。指定网卡地址时，填写服务器自己的 IPv4，本机客户端和远程客户端均连接该地址。
- **UDP 端口**。默认 `18886`。远程客户端填写的端口须与服务器一致，服务器防火墙需允许该 UDP 端口入站。开服报端口占用时，先停止前一场，或更换空闲端口并重新生成远程客户端启动项。
- **等候就绪**。看到「可加入」或 `SERVER READY` 后再启动客户端。正赛要在发车前完成加入，错过窗口时等下一场。
- **命令行停服**。新场次输出 `SERVER READY` 后才成为 `scripts/Stop-Server.cmd` 的目标。在图形启动器中可直接取消本窗口正在启动的场次。

### 客户端身份与场次限制

- **远程客户端启动项**。首次连接，或更换服务器地址、端口、电脑、账号、车型后，重新生成 `-UserDir`。条件相同时可在原来的电脑复用启动项。切回单人游戏时清空 Steam 启动项。
- **单次服务最长 20 分钟**。这是服务器运行上限。正赛等待时间或圈数设得较长时，服务器可能先到上限。地图、车型、碰撞、Tick 和监听设置在下一次开服时应用。
- **已验证范围**。目前已验证本机客户端与经 Radmin VPN 连接的远程客户端同场练习。地图开服、进入维修区、正常驾驶和有效计时分别验收。其他地图、车型和客户端人数的测试进度见开发记录。 [已验证范围](docs/DEVELOPMENT.md#已验证) · [地图、车型与赛事验收清单](docs/CONTENT-VALIDATION.md)

### 常见问题定位

| 现象 | 查看内容 |
| --- | --- |
| 开服后迟迟未就绪 | 从「打开日志目录」查看本场 `server.log` 和 `events.jsonl`，检查游戏版本、场次初始化和实际 UDP 监听。 |
| 找不到单人驾驶记录 | 清空 Steam 启动项，进入一次单人练习并驾驶所选车辆，退出后重新运行生成命令。脚本读取 `%LOCALAPPDATA%\project_k\Saved\Logs`。 |
| 客户端重连或返回加载界面 | 核对服务器是否仍在运行、目标地址与端口是否匹配。日志出现 `Outgoing reliable buffer overflow` 时，对照同一时间的发送队列曲线、对象排队和溢出计数。短时积压可能落在两次采样之间。 |
| 游戏显示 `FAILED TO SYNC CLOUD DOCUMENTS` | 查看客户端游戏日志中的 `LogHttp`。若同时出现 HTTPS 或 TLS 错误，检查该电脑访问游戏云接口的网络。 |

## 功能细节

### 场次设置

| 设置 | 可选值及效果 |
| --- | --- |
| 练习赛 | 默认模式。时长 3–15 分钟，默认 15 分钟。玩家进入候车区后可点 **DRIVE** 出站练习。 |
| 正赛 | 发车人数门槛可设为 0–24 人。设为 0 时按赛前倒计时发车，等待 30–300 秒，默认 90 秒。设为 1–24 时在线车手进入发车区的人数达标即滚动发车。比赛设为 1–99 圈，默认 3 圈。 |
| 地图 | 默认 Atlanta Motorsports Park（AMSP）。17 个条目包括 AMSP 主布局、Track B、Track C，Genk，Whilton Mill，PF International 标准、经典、夜间布局，GKCV 标准、反向、耐力布局，Geelong 标准、反向、环境测试布局，以及 Brentomonte、Hangar、NTK。地图 ID 和关卡路径见 [内容目录](work/content_catalog.json)。 |
| 车辆级别 | 默认 KA100。可选 X30、KZ2、KartKross、Monster Kart 或「不限车型（跟随玩家）」。指定级别会传给游戏的原生选车流程，实际生成车辆还取决于玩家已下载的库存。 |
| 车辆碰撞 | 默认开启，控制车与车之间的碰撞。开启后仍遵循游戏的阶段规则，维修区或出站时可能保持幽灵状态。 |
| 监听与网络 Tick | 在「进阶设置」填写服务器 IPv4 和 UDP 端口，端口可设 1–65535。网络 Tick 可选 30、45、60，默认 30，控制服务器网络更新频率的上限。客户端渲染帧率由各自的设置和性能决定。 |

设了人数门槛的正赛会在「赛场信息」里显示就位人数。至少有一名车手进入发车区后，房主可以点「开始正赛」提前触发滚动发车。

### 赛场信息

「赛场信息」显示场次阶段、计时、赛道、车型、在线及参赛车手人数和全场最快有效圈。车手表显示已完成圈数、上一圈用时及有效性、最快有效圈。正赛增加游戏原生名次。无效圈保留用时，暂无读数时显示 `—`。服务器生成结算后，表格下方的「赛后成绩」可查看最终名次、发车位、完赛状态、圈数、用时、距榜首和最快有效圈，停服后仍可打开当前记录场次的成绩。

在计时表或赛后成绩表中点击车手，可打开逐圈弹窗，查看已完成圈的用时、有效性和可用分段。「清除数据」清空本次打开启动器期间当前场次的界面数据。下一场会正常显示，重新打开启动器也可从服务器日志恢复已保存的成绩。

### 联机调试

启动器内嵌调试页监视**服务器发往客户端的可靠消息队列**。连接数是服务器当前读取到的客户端连接数，通道数是本次采到的网络通道数。同一连接可以包含多个通道。

- **左侧曲线**显示最近 60 秒的队列变化。每个时刻的「当前排队」取各通道中尚待确认的可靠消息数量的最大值。「采样峰值」是本次监视期间读到的最高值。`0` 表示本次采到的通道无积压，`—` 表示暂无有效样本。
- **右侧对象表**按通道列出关联对象、当前排队和该通道的采样峰值。排队达到 192 时显示预警色，达到 240 时显示高位告警色。运行状态还可显示实际地图、网络 Tick 上限、当前阶段碰撞状态和 PID。
- **日志计数与历史**。页内汇总可靠队列溢出、连接关闭、玩家加入和乱序快照。实时读取目标为每秒 4 次，采样文件约每秒写入 1 条。可「导出快照」保存当前数据、用「历史采样」打开服务器的 `telemetry.jsonl`，或点「返回实时」继续查看当前连接。

可单独打开服务器发送队列监视器。 [服务器监视器](scripts/Open-NetMonitor.cmd)

### 启动器操作与日志

- **检查环境**核对随包运行环境和本机 KartKraft 版本。Steam 库自动识别失败时，在「进阶设置 → 游戏路径…」手动选择游戏程序。
- **保存设置**把当前表单写入 `settings.json`。开服时也会保存所用设置。界面默认中文，可在右上角切换 English 并保存。
- **停止服务器**结束本窗口启动的服务器。各客户端的游戏窗口由玩家正常关闭。
- **底部日志区**支持全部、警告和错误筛选，可切换自动滚动。「打开日志目录」可定位到当前场次。场次配置及游戏日志保存在 `runs/server-*/`，启动器输出在 `runs/launcher/`，内嵌队列采样与导出快照在 `runs/launcher-monitor/`。
