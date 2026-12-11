# KartKraft 服务器启动器

为 KartKraft 启动无画面的独立服务器，玩家使用 Steam 客户端加入。当前开发版已实测本机客户端与通过 Radmin VPN 连接的远程客户端同场练习。

当前版本为 `0.1.0`。Windows 自测包包含启动器与运行环境。Git 源码可用于开发和审查，运行时需单独准备。 [版本说明](CHANGELOG.md) · [发行准备](docs/RELEASING.md)

## 大致原理

启动器通过 PowerShell 和 Frida 在新进程中启用游戏的独立服务器模式。玩家注册、发车位、计时、车辆同步与碰撞沿用 KartKraft 的原生机制。客户端使用自己的 Steam 身份，通过服务器的 IPv4 和 UDP 端口连接。

![KartKraft 联机原理图，展示 Steam、服务器启动器、独立服务器、本机客户端和远程客户端之间的关系](docs/images/kartkraft-network-architecture.png)

## 快速开始

### 局域网连接

- **同一局域网**。远程客户端使用服务器的局域网 IPv4 和游戏 UDP 端口连接。
- **异地连接**。可以用 Radmin VPN 建立虚拟局域网。在服务器和远程客户端所在的电脑上安装 Radmin VPN。开服者创建网络，远程玩家加入同一个网络，再使用 Radmin VPN 界面显示的服务器 IPv4。 [Radmin VPN 官网](https://www.radmin-vpn.com/cn/) · [官方连接指南](https://www.radmin-vpn.com/cn/help/)

### 服务器

在运行服务器的 Windows x64 电脑上登录 Steam，并安装 **KartKraft 1.1.4.3127（Steam build 10203351）**。保留完整的服务器文件夹。

1. 双击 Windows 包中的 `KartKraftServer.exe` 打开启动器。
2. 选择练习赛或正赛，再选地图、车型和碰撞设置。「进阶设置」默认监听 `0.0.0.0:18886`。
3. 点击「启动服务器」，等状态显示「可加入」。结束时点击「停止服务器」。

### 单人驾驶准备

首次加入或更换电脑、Steam 账号、车型时，在客户端所在电脑清空 KartKraft 的 Steam 启动项，用自己的账号单人驾驶所选车辆一次并退出。启动器和远程连接脚本都从该 Windows 用户的单人日志读取身份和配车，当前日志缺少单人记录时会查找备份。

### 本机客户端

服务器显示「可加入」后，在启动器点击「启动本机客机」。启动器会使用当前服务器的地址和端口打开游戏。 本机客机启动时带 `-EnableGRPC=false`，关闭赛事排程服务的连接及重试。

### 远程客户端

在另一台电脑上安装相同版本的 KartKraft，登录自己的 Steam 账号。使用下方命令即可生成 Steam 启动项，无需下载服务器包。

也可用启动器「保存设置」右侧的「复制远程启动项」。已有远程 Guest 配置时，输入远程电脑的 Guest 路径或旧启动项，可直接复制到 Steam。首次连接或更换 IP、端口时，复制 PowerShell 命令到远程电脑运行，命令会用远程玩家自己的单人日志生成配置，并把 Steam 启动项放入远程电脑的剪贴板。服务器监听 `0.0.0.0` 时，在弹窗输入远程车手能够访问的局域网或 VPN IPv4。

1. 请开服者提供服务器的局域网或 Radmin VPN IPv4 和 UDP 端口，并确认服务器已显示「可加入」。
2. 修改下面代码头两行的 `$address` 和 `$port`，在远程客户端所在电脑的 Windows PowerShell 中粘贴运行整段。
3. 将输出的 `-UserDir="..."` 整行粘贴到 Steam → KartKraft → 属性 → 通用 → 启动选项，再从 Steam 启动游戏。

<details>
<summary>首次生成客户端连接配置（无需下载脚本）</summary>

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
    $launch = '-UserDir="{0}"' -f $profile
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
- **命令行停服**。新场次输出 `SERVER READY` 后才成为 `Stop-Server.cmd` 的目标。在图形启动器中可直接取消本窗口正在启动的场次。

### 客户端身份与场次限制

- **远程客户端启动项**。首次连接，或更换服务器地址、端口、电脑、账号、车型后，重新生成 `-UserDir`。条件相同时可在原来的电脑复用启动项。切回单人游戏时清空 Steam 启动项。
- **单次服务最长 20 分钟**。这是服务器运行上限。正赛等待时间或圈数设得较长时，服务器可能先到上限。地图、车型、碰撞、Tick 和监听设置在下一次开服时应用。
- **已验证范围**。目前已验证本机客户端与经 Radmin VPN 连接的远程客户端同场练习。地图开服、进入维修区、正常驾驶和有效计时分别验收。其他地图、车型和客户端人数的测试进度见开发记录。 [已验证范围](#已验证) · [地图、车型与赛事验收清单](docs/CONTENT-VALIDATION.md)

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

设了人数门槛的正赛会在「赛场信息」里显示就位人数。至少有一名车手进入发车区后，房主可以点「开始正赛」提前触发滚动发车。
| 地图 | 默认 Atlanta Motorsports Park（AMSP）。17 个条目包括 AMSP 主布局、Track B、Track C，Genk，Whilton Mill，PF International 标准、经典、夜间布局，GKCV 标准、反向、耐力布局，Geelong 标准、反向、环境测试布局，以及 Brentomonte、Hangar、NTK。地图 ID 和关卡路径见 [内容目录](work/content_catalog.json)。 |
| 车辆级别 | 默认 KA100。可选 X30、KZ2、KartKross、Monster Kart 或「不限车型（跟随玩家）」。指定级别会传给游戏的原生选车流程，实际生成车辆还取决于玩家已下载的库存。 |
| 车辆碰撞 | 默认开启，控制车与车之间的碰撞。开启后仍遵循游戏的阶段规则，维修区或出站时可能保持幽灵状态。 |
| 监听与网络 Tick | 在「进阶设置」填写服务器 IPv4 和 UDP 端口，端口可设 1–65535。网络 Tick 可选 30、45、60，默认 30，控制服务器网络更新频率的上限。客户端渲染帧率由各自的设置和性能决定。 |

### 赛场信息

「赛场信息」显示场次阶段、计时、赛道、车型、在线及参赛车手人数和全场最快有效圈。车手表显示已完成圈数、上一圈用时及有效性、最快有效圈。正赛增加游戏原生名次。无效圈保留用时，暂无读数时显示 `—`。服务器生成结算后，表格下方的「赛后成绩」可查看最终名次、发车位、完赛状态、圈数、用时、距榜首和最快有效圈，停服后仍可打开当前记录场次的成绩。

在计时表或赛后成绩表中点击车手，可打开逐圈弹窗，查看已完成圈的用时、有效性和可用分段。「清除数据」清空本次打开启动器期间当前场次的界面数据。下一场会正常显示，重新打开启动器也可从服务器日志恢复已保存的成绩。

### 联机调试

启动器内嵌调试页监视**服务器发往客户端的可靠消息队列**。连接数是服务器当前读取到的客户端连接数，通道数是本次采到的网络通道数。同一连接可以包含多个通道。

- **左侧曲线**显示最近 60 秒的队列变化。每个时刻的「当前排队」取各通道中尚待确认的可靠消息数量的最大值。「采样峰值」是本次监视期间读到的最高值。`0` 表示本次采到的通道无积压，`—` 表示暂无有效样本。
- **右侧对象表**按通道列出关联对象、当前排队和该通道的采样峰值。排队达到 192 时显示预警色，达到 240 时显示高位告警色。运行状态还可显示实际地图、网络 Tick 上限、当前阶段碰撞状态和 PID。
- **日志计数与历史**。页内汇总可靠队列溢出、连接关闭、玩家加入和乱序快照。实时读取目标为每秒 4 次，采样文件约每秒写入 1 条。可「导出快照」保存当前数据、用「历史采样」打开服务器的 `telemetry.jsonl`，或点「返回实时」继续查看当前连接。

可单独打开服务器发送队列监视器或本机客户端发送队列监视器。 [服务器监视器](Open-NetMonitor.cmd) · [本机客户端监视器](Open-ClientNetMonitor.cmd)

### 启动器操作与日志

- **检查环境**核对随包运行环境和本机 KartKraft 版本。Steam 库自动识别失败时，在「进阶设置 → 游戏路径…」手动选择游戏程序。
- **保存设置**把当前表单写入 `settings.json`。开服时也会保存所用设置。界面默认中文，可在右上角切换 English 并保存。
- **停止服务器**结束本窗口启动的服务器。各客户端的游戏窗口由玩家正常关闭。
- **底部日志区**支持全部、警告和错误筛选，可切换自动滚动。「打开日志目录」可定位到当前场次。场次配置及游戏日志保存在 `runs/server-*/`，启动器输出在 `runs/launcher/`，内嵌队列采样与导出快照在 `runs/launcher-monitor/`。

## 开发相关

### 已验证

- 2026-12-11 修复含空格路径下的进程识别、就绪前覆盖当前场次及提前退出误报。使用隔离输入检查 Frida 参数格式、失败时保留旧指针、就绪后更新指针及退出状态。待补含空格路径的整包实机开服验收。
- 2026-12-11 逐张复测 17 个地图条目的开服。16 张首次通过，PF International 标准布局三次开服通过一次。成功场次均加载预期关卡并进入练习阶段。PFI 两次失败发生在远程预测初始化查找 `RaceGameState` 时。 [全地图开服记录](docs/CONTENT-VALIDATION.md#2026-12-11-全地图开服复测)
- 2026-11-27 在 PFI 夜间 / KA100 / 练习 / Tick 30 / 碰撞开的本机隔离场次中，客机日志确认 gRPC 已通过启动参数关闭，并验证了加入比赛及进入维修区。实际驾驶中的帧率对照待测。
- **当前基线为 AMSP / KA100 / Tick 30 / 碰撞开。** 服务器监听 `0.0.0.0:18886`，本机客户端和经 Radmin VPN 连接的远程客户端同时接入，验证了晚加入发车位、双方 HUD 人数、车辆位置同步及正式赛道低速碰撞。碰撞对照见本地 `runs/server-collision-late-20261117-02/`，双车队列短时采样未见积压。
- 此前 AMSP 主布局及另外 7 张地图均验证了本机客户端进入维修区。6 个卡丁车级别（含隔离测试的 LO206）及不限车型均通过开服与进维修区。X30 场次另验证了使用本机库存的 KA100 Arrow 正常出站驾驶，实际 X30 待测。 [内容验收清单](docs/CONTENT-VALIDATION.md)
- 正赛支持赛前倒计时、人数达标自动发车和启动器手动发车。Whilton Mill / KA100 已验证 90 秒倒计时。PFI / KA100 的回环测试已验证一人达标自动发车、一人未达两人门槛继续等待，以及手动触发原生滚动发车。 [赛事验收记录](docs/CONTENT-VALIDATION.md#赛事)
- 赛场信息和联机调试可在启动器左侧切换。2026-11-28 将计时表接入服务端 `RaceGameState.PlayersRaceLapsData`，使用游戏内车手 ID 关联数据。PFI 正赛实车记录验证了圈速随完圈更新，重连后的实时计时连续性待验收。随后在 AMSP 隔离正赛中读取到了原生名次，并用已结束的双人正赛日志核对赛后成绩和重连后重复上报。
- 启动器和内嵌调试的 45 项回归测试通过。进阶设置的 IP 和 PORT 共用一行，工具栏支持复制远程 Steam 启动项及首次配置命令，底部日志区扩大。中英文界面在 100% 和 150% 缩放下通过布局检查。首屏与布局的旧验证记录保存在本地 `docs/history/`。
- 修复标签页透明背景拖慢首屏的问题。本机同次对照中，改用 Tk 原生标签页背景后，启动按钮首次收到绘制事件的时间从约 2.7 秒缩短到约 0.6 秒。
- 本机客户端启动已移除强制窗口化和 1280×720 参数，实测沿用玩家的 2560×1440 设置。2026-11-18 在 AMSP / KA100 / Tick 30 的维修区，以 1280×720 前台运行时测得约 144 次/秒画面提交，运行时 `t.MaxFPS=0`、垂直同步关闭。相同电脑后台采样约 19 次/秒，帧率排查需记录窗口是否在前台。

<details>
<summary>历史 UI 性能数据</summary>

旧版本同机对照中，UI 合成负载的刷新耗时约从 14.05 ms 降到 2.34 ms，处理 1000 行日志约从 248.48 ms 降到 19.96 ms，Python 启动至首屏约从 3377 ms 降到 444 ms。中文与 English 在 100% 和 150% 缩放下通过布局、下拉框和开关检查。

</details>

### 待检查与后续开发

- [x] 修复本机客户端启动时固定为 1280×720 的问题，使其沿用玩家自己的分辨率和显示模式。
- [ ] 继续复现本机及其他电脑只有 30 帧的具体场景。已验证本机 720p 前台可达约 144 次/秒画面提交，游戏运行时未限 30 帧。补测正式驾驶，并核对复现时的前后台状态、实际分辨率、游戏与驱动画面设置。
- [x] 修复启动器与服务器实际状态不同步的问题。首次运行缺少实时样本初始化会中断启动按钮回调，现已补齐初始化。就绪状态可由当前进程的实时样本和 `ready.json` 恢复，监视器优先通过场次记录的 PID 定位游戏。隔离测试中故意丢弃 `SERVER READY` 文本，界面仍显示「可加入」，本机客户端连接后读到 1 个连接、15 个通道。另一次新启动器实例成功恢复已有服务器的地址及状态，停止后显示「已停止」并恢复开服按钮。
- [ ] 补齐双客户端基线验收。检查双方完整有效圈、回维修区再出站、关闭碰撞、重连和长时间稳定性。另测有线或 Wi-Fi 直连，以及三名以上玩家的发车、同步和队列压力。
- [ ] 逐图、逐车实测。先用 KA100 测各地图，再固定 AMSP 测各车型，最后覆盖混跑及重点组合。分别记录开服、配置、出生位置、有效圈、双车同步和碰撞。 [验收清单](docs/CONTENT-VALIDATION.md)
- [ ] 开发限时排位赛，按最快有效圈排名并保存发车顺序，明确无有效圈时的排序。已试开原生 Club Day，发现其初始化离线车手且模板缺少排位阶段。 [赛事验收记录](docs/CONTENT-VALIDATION.md#赛事)
- [ ] 验证双客户端三圈正赛的统一发车、有效圈上报和冲线结算。排位与正赛分别通过后再连接自动转场。
- [ ] 验证 Tick 45 / 60 在目标人数和网络下的稳定性，以及长期开服、赛事轮换和日志增长。
- [ ] 在另一台 Windows 电脑验收整包迁移、Steam 库识别、本机身份读取和界面。对外发布前确认版本、许可和包内容，排除 `runs/` 与 `dev/local-evidence/`。

### 维护与迁移

当前源码在 `work/` 和根目录 PowerShell 脚本中。`runtime/` 是工作区的运行环境，`tests/` 和 `dev/tools/` 提供回归测试和探针。默认配置见 `settings.example.json`，持久化设置写入本机的 `settings.json`。开发约定及 C# 入口重建命令见 [AGENT.md](AGENT.md)。

迁移服务器时整体复制 `kartkraft-server`，排除 `runs/`。在新电脑安装匹配版本的游戏并登录 Steam，重新选择游戏路径和监听地址。远程客户端用新地址重新生成启动项。

脚本入口可用于开服、停止服务器和启动本机客户端。开服脚本读取 `settings.json`，输出 `SERVER READY` 后即可加入。 [启动服务器](Start-Server.cmd) · [停止服务器](Stop-Server.cmd) · [启动本机客户端](Start-Client.cmd)

在项目根目录运行回归测试。修改文件后更新并核对 SHA256 清单：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\dev\Run-Tests.ps1
.\runtime\python.exe .\dev\manifest.py
.\runtime\python.exe .\dev\manifest.py --check
```
