# KartKraft 服务器启动器开发约定

## 项目定位

本目录是 2026-11-16 从 `output/01-DedicatedServer` 整理出的后续开发源。当前为开发测试版，0.1.0 的本地发行准备见 `docs/RELEASING.md`。先读 `README.md` 的原理与限制，以及 [开发记录](docs/DEVELOPMENT.md)，再修改代码。

当前适配 Windows x64 和 KartKraft 1.1.4.3127 / Steam build 10203351。图形启动器默认监听 `0.0.0.0:18886`，进阶设置可编辑监听 IPv4 和 UDP 端口。已验证本机与 Radmin 两名客机同时接入、发车、同步名单及车辆互见，也已验证 AMSP 正式赛道的双车低速碰撞。更多实测范围见 [开发记录](docs/DEVELOPMENT.md#已验证)。

## 代码位置

- `work/` 与 `scripts/` 下的 PowerShell 脚本是运行源码，直接在这里修改。
- `work/KartKraftServer.cs` 只是 GUI 入口包装器。修改 Python / Tk 界面无需重编译 EXE。
- `work/probe-kartkraft-dedicated.py` 管理游戏进程与 Frida，配套 `.js` 实现原生初始化修复。
- `work/server_launcher.py` / `server_launcher_model.py` 是 UI 和设置、进程控制；`server_ui_language.py` 管理中英文。
- `work/kartkraft_net_monitor*.py` 和 `server_monitor_panel.py` 管理只读网络采集及状态区。
- `tests/` 是当前回归测试；`dev/tools/` 是布局与性能探针。
- `dev/history/packaging/`、`docs/history/` 和 `docs/design/` 是历史参考，不是当前源。不要将历史源码镜像覆盖回运行目录。
- 原工作区 `output/01-DedicatedServer`、`output/02-ListenHostClient` 和原交接包保留作对照；本项目开发不要求同步修改它们。

## 保持的行为

- 默认练习赛 / AMSP / KA100 / 碰撞开启 / 15 分钟 / 网络 Tick 30 / 中文。正赛默认赛前等待 90 秒、3 圈。
- 保留全部现有地图及车型选项；以 `work/content_catalog.json` 为内容目录。不要把未经实车验证的条目宣称为完整可用。
- 内嵌状态区只显示服务端发送队列。暂无有效样本显示 `—`，不能用 0 冒充采样结果；当前排队取各通道最大值，不是总和。
- 网络 Tick 与客户端渲染帧率分开。不要为修复 UI 卡顿偷偷降低网络 Tick 或调试采样频率。
- 服务端就绪需要场次初始化及监听身份核对。`ready.json` 和 `SERVER READY` 必须使用游戏进程实际持有的 UDP 监听地址和端口。
- `0.0.0.0` 用于服务端监听。本机客机在此模式使用 `127.0.0.1`，远端客机使用可达的实际网卡地址。
- 为晚加入玩家分配发车位时，通过游戏原生 setter 只更新该玩家，保留已有分配。验证同步时分别核对 `PlayerArray`、`RaceMembersRegistered`、车辆网络快照和渲染根组件。
- 碰撞放行由原生场次任务决定。只有全局允许碰撞且车辆处于 `Racing` 时才刷新对应的车辆配置。验证碰撞时读取实际底盘物理组件的 `CollisionProfileName`，并进行双车低速接触测试。
- 保留独立服务端 / 客机调试入口、快照、历史回放、原生读取脚本及日志证据。调试功能目前仍是需要维护的产品内容。
- 修复过的按钮文字与启动性能需要防回退。优先标准 ttk 文字控件；若改变绘制方式，应检查中文、英文、100% 和 150% 缩放下的文字与交互。

## 运行与进程边界

- 路径从脚本位置或包根目录推导，避免依赖旧工作区、特定用户名、固定 Steam 库或系统 Python。
- 使用附带 `runtime/python.exe` / `pythonw.exe`，不依赖原机器 miniconda、`.tools` 或旧交接包。
- 身份只从当前电脑用户的有效单人游戏日志提取。缺失时给出清晰提示，不借用其他玩家身份。
- 运行资料写 `runs/`，测试和本地归档写 `dev/local-evidence/`。不要导入旧场次指针作为活动场次。
- 保留游戏 SHA256、对象类型、线程、运行时状态和路径边界检查。游戏更新后应重新定位并验证，不能直接删掉检查放行。
- 仅停止本项目创建且已确认归属的进程，不按进程名批量结束 Steam、KartKraft 或其他测试任务。
- UI 和文档修改一般无需启动游戏。需要实测时先检查是否有其他场次占用端口或正在操作游戏，避免互相干扰。
- 游戏运行相关修改局限于隔离配置和新建进程内。不要顺带覆盖游戏安装文件、Steam 启动选项或用户存档。

## 验证和记录

1. 根据修改范围运行 `scripts/Run-Tests.ps1`，必要时使用 `dev/tools/` 的布局或性能探针。
2. `scripts/Check-Package.cmd` 验证附带运行环境及本机游戏版本，不会开服。它不等同于 SHA256SUMS 全包校验；后者使用 `runtime/python.exe dev/manifest.py --check`。
3. 修改 C# 入口才运行 `scripts/Rebuild-Launcher.ps1`。Python 源码修改直接生效。
4. 有意更新项目文件后运行 `runtime/python.exe dev/manifest.py`，然后 `--check` 确认清单一致。
5. 实测需记录地图、车型、Tick、碰撞设置、身份是否来自本机、进程角色、时间和结论。区分代码完成、配置回读、SERVER READY 与实际驾驶验收。
6. 在 `docs/DEVELOPMENT.md` 更新已完成、已验证、待检查。历史失败记录保留时间与背景，不能用一次通过覆盖所有未验收场景。
7. 地图和车型的实车记录写入 `docs/CONTENT-VALIDATION.md`。分别登记开服、原生配置、驾驶有效圈及双客机验收，保留测试版本、场次和证据。

## 后续发布准备

当前只做本地开发与整理。对外发布应另有明确任务，届时检查许可、第三方组件、版本与干净机器运行情况。不要自行选择项目开源许可。

`runs/`、`dev/local-evidence/`、缓存、当前场次指针及含身份或网络信息的原始日志不进入公开包。不要把 `.gitignore` 当作 ZIP 打包过滤器。历史工具中可能包含旧的绝对路径，发布前也应清点。不要删除本地调试证据来代替发布过滤。
