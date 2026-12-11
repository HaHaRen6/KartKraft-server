# KartKraft 地图、车型和赛事验收清单

更新日期为 2026-12-11（北京时间）。此表用于跟踪独立服务器 `kartkraft-server` 在 Steam build `10203351` 上的内容兼容性。地图和车型来自 [内容目录](../work/content_catalog.json)，开服和车型配置回读的原始记录保存在本地 `docs/history/`。

## 验收口径

| 级别 | 通过条件 |
| --- | --- |
| 开服 | 加载所选地图及布局，确认日志中的关卡路径、实际 UDP 监听以及 `SERVER READY`。 |
| 单客机进维修区 | 服务端接受连接，客机加载正确地图，收到 `PreRacePits` 并打开 `PitsRaceOnline`，保持连接至少 4 秒。 |
| 配置回读 | 验证游戏实际应用的地图、允许车型、网络 Tick、练习时间和碰撞策略。选择指定车型时，确认客机真正生成的车辆属于该级别。 |
| 单客机驾驶 | 从 Steam 加入候车区，点 DRIVE 后在正确位置生成车辆，可驶出维修区并完成有效计时圈。返回维修区后，再次出站正常。 |
| 双客机驾驶 | 玩家先后加入并使用各自身份，两车都有有效出生位，名单和 HUD 人数更新，能互相看到车辆移动。分别记录双方有效圈、碰撞开启与关闭的实际效果；开启时应分别检查出站阶段和正式赛道。 |

每次记录地图 ID、车型级别和实际车辆、游戏 build、启动器版本或日期、Tick、碰撞设置、人数、加入顺序、网络路径及日志目录。发生错误时记录卡在哪一步和对应日志时间。环境测试或特殊布局如果没有可用计时路线，单列限制及证据，保留圈速项目为未验收。

## 地图

### 2026-12-11 全地图开服复测

北京时间 21:24–21:30 使用 KartKraft 1.1.4.3127 / Steam build `10203351`，固定 KA100、15 分钟练习、Tick 30、碰撞开。逐场启动独立服务器，只监听本机 `127.0.0.1:18886`，零客机，未读取客机身份。

- 17 张地图全测。AMSP、GENK、WMKC、PFIClassic、PFIN、GKCV、GKCVReverse、GKCVEnduro、GEEL、GEELReverse、BRENT、Hangar、NTK、AMSPB、AMSPC、GEELE 首次通过。成功场次均在 11.5–14.8 秒内输出 `SERVER READY`，日志确认加载目录指定的关卡、进入练习阶段并回读 Tick 30。各场就绪后至少观察 4 秒，再主动停服。
- **PFI 标准布局 3 次启动通过 1 次。** 成功场次用时 13.0 秒。首次与第二次复测均在开始加载 `PFI_Parent` 后、关卡进入运行前停止。注册任务引用已恢复，随后远程预测配置查找唯一 `RaceGameState` 失败，报 `Object not unique: null/RaceGameState`，未达到 `SERVER READY`。 [远程预测初始化](../work/probe-kartkraft-dedicated.js#L659)
- 首轮逐场记录位于 `dev/local-evidence/map-start-20261211-212439-0faaed/results.jsonl`，PFI 复测位于 `dev/local-evidence/map-start-20261211-212953-f16362/results.jsonl`。各条记录的 `run` 对应 `runs/` 下的 `server.log` 和 `events.jsonl`。本轮验收范围为开服，维修区、有效圈和双客机进度见下方历史记录。

### 历史实车记录

2026-11-17 本机复测固定 **KA100 / Tick 30 / 碰撞开 / 3 分钟练习**，独服与客机通过 `127.0.0.1:18886` 连接。A 批和追加批的双方日志确认下表 7 张追加地图均加载了目录指定的关卡，客机均进入维修区。当前版 AMSP 主布局也通过了同口径复测。

| 地图 ID | 地图或布局 | 已有开服证据 | 实车进度 |
| --- | --- | --- | --- |
| `AMSP` | Atlanta Motorsports Park | 已开服 | 当前版 KA100 已验证双人发车、驾驶、名单、互见和正式赛道低速碰撞。完整有效圈、回维修区再出站及关闭碰撞待测。 |
| `GENK` | Genk | 当前版通过 | 当前版已进维修区。旧版独服 KA100 单客机驾驶正常。 |
| `WMKC` | Whilton Mill | 当前版通过 | 已进维修区。 |
| `PFI` | PF International | 已开服 | 待实车。 |
| `PFIClassic` | PFI Classic（经典） | 已开服 | 待实车，核对经典布局。 |
| `PFIN` | PFI Night（夜间） | 当前版通过 | 已进维修区，双方加载 `PFI_Night_Parent`。照明待目视检查。 |
| `GKCV` | GKCV | 已开服 | 待实车。 |
| `GKCVReverse` | GKCV Reverse（反向） | 当前版通过 | 已进维修区。发车朝向及计时方向待测。 |
| `GKCVEnduro` | GKCV Enduro（耐力） | 已开服 | 待实车，核对实际线路和计时。 |
| `GEEL` | Geelong | 当前版通过 | 已进维修区。 |
| `GEELReverse` | Geelong Reverse（反向） | 已开服 | 待实车，核对发车朝向及计时方向。 |
| `BRENT` | Brentomonte | 已开服 | 待实车。 |
| `Hangar` | Hangar（机库） | 已开服 | 待确认出生点、可驾驶区域和计时条件。 |
| `NTK` | NTK | 已开服 | 待实车。 |
| `AMSPB` | AMSP Track B | 当前版通过 | 已进维修区，双方加载 `AMSP_TrackB_Data`。 |
| `AMSPC` | AMSP Track C | 历史首次卡在 GameEntry，当前版冷启动通过 | 已进维修区，双方加载 `AMSP_TrackC_Parent`。 |
| `GEELE` | Geelong 环境测试 | 已开服 | 待确认是否有可驾驶路线、合法出生点和计时条件。 |

## 车型

固定 **AMSP / Tick 30**。2026-11-17 启动器内 5 个指定级别、不限车型以及隔离配置新增的 LO206 均开服，原生级别回读和单客机进维修区通过。本机账号的已下载车辆库存只有 KA100 Arrow，各场次沿用该车辆。其它级别仍需使用持有对应车辆的账号确认实际选车、出站和计时。

| 车型 ID | 级别或规则 | 已有配置证据 | 实车进度 |
| --- | --- | --- | --- |
| `KA100` | KA100 | 原生级别回读通过 | AMSP 当前版双客机驾驶及碰撞已验证。Genk 有旧版单客机驾驶记录。 |
| `X30` | X30 | Tick 30 开服、回读、进维修区通过。另有 Tick 45 开服与停止历史记录。 | 本机用 KA100 Arrow 在 X30 场次正常出站并进入 `Racing`。实际 X30 选车、计时和双车待验证。 |
| `KZ2` | KZ2 | 开服、回读、进维修区通过。 | 待实际选车、发车、计时和双车。 |
| `KartKross` | KartKross | 开服、回读、进维修区通过。 | 待实际选车、发车、计时和双车。 |
| `MonsterKart` | Monster Kart | 开服、回读、进维修区通过。 | 待实际选车、发车、计时和双车。 |
| `LO206` | LO206 | 游戏原生表存在，隔离配置开服、回读、进维修区通过。 | 待实际选车，并确认启动器集成。 |
| `Any` | 不限车型，随玩家选择 | 开服、无指定级别回读、进维修区通过。 | 待同场不同级别出生、同步和碰撞。 |

本轮证据位于本地 `dev/local-evidence/pit-20261117-a/`、`pit-20261117-more-maps/` 和 `pit-20261117-lo206b/` 的 `results.jsonl`。记录含独服与客机日志路径。测试覆盖六个卡丁车级别，后续可在每个级别内再抽查不同底盘。

2026-11-17 的 X30 试驾使用原版客机和本机账号，独服场次为 AMSP / X30 / Tick 30 / 碰撞开。服务端执行了从库存选择允许级别车辆的原生任务，双方最终读取到的车辆都是 KA100 Arrow。客机点 DRIVE 后经过 `PreRacePits → OutLap → Racing`，用户确认正常驶出维修区并驾驶。当前 X30 配置允许该账号沿用库存中的 KA100。原始证据见 `runs/server-x30-drive-20261117-123322/` 与同名 `dev/local-evidence/` 子目录。

## 赛事

本轮固定 **AMSP / KA100 / Tick 30 / 碰撞开**，使用本机客机。测试范围到维修区或原生赛前发车区，未执行发车、行驶、有效圈及结算。

| 场次 | 开服与连接 | 待验证 |
| --- | --- | --- |
| 原生 `OnlineRace` 正赛 | 隔离配置通过 `Saved/GameEventOverride.json` 选中 `OnlineRace` 变体 0，进入 `OnlineRacePreRace` 并监听 UDP。客机在赛前窗口内加入时，双方记录 `PitGrid`，服务端发车位为 0。 | 赛前窗口约 30 秒，晚于窗口加入时握手通过，但本轮未进入发车区。仍需验证配置圈数、赛前等待、统一发车和结果。 |
| 独立排位赛 | 原生别名表仅有 `OnlinePractice`、`OnlineRace`。试开 `ClubDay` 可加载地图、监听 UDP 并接受客机连接，事件停在 `CreateOfflinePlayersPool`。其模板六个状态中没有排位阶段，客机未进入维修区。 | 待实现限时最快有效圈场次、排位顺序保存及将顺序交给正赛。 |

正赛保留 `AIDifficulty` 缺少参数容器的警告，本轮独服仍进入赛前状态。首轮客机在 `AutoRollingStart` 后完成连接。两次提前启动客机均进入 `PitGrid`，其中一次保持约 35 秒直至测试关闭客机。证据位于 `dev/local-evidence/pit-20261117-raceb/`、`pit-20261117-race-early/`、`pit-20261117-race-pitgrid/` 和 `pit-20261117-clubday-states/`。这些赛事配置用于本次隔离测试。

同日追加 Whilton Mill / KA100 / Tick 30 / 碰撞开启的本机正赛。原生默认配置进入正赛后立即结束，随后在赛后阶段崩溃。隔离配置将赛前计时设为 90 秒，并在开赛时通过原生 setter 应用 3 圈结束条件。服务端和原版客机均按 `PitGrid → RollingStart → Racing` 顺序进入比赛，开赛后未立即结束。完整驾驶、三圈结束和结算仍待验收。证据位于 `runs/server-wmkc-race-20261117-125858/` 和 `runs/server-wmkc-race-3laps-20261117-130512/`。

C 版启动器接入后，通过正式 `Start-Server.ps1` 在回环 UDP 18887 复测 AMSP / KA100 / Tick 30 / 碰撞开启。默认模式成功启动 15 分钟练习。正赛的 90 秒赛前等待和 3 圈规则生效，本机客机依次进入发车区、滚动发车和比赛。服务端采样确认阶段、时间上限、圈数与连接数。本轮未跑有效圈。证据位于 `dev/local-evidence/server-ui-c-practice-20261117-132859/` 和 `dev/local-evidence/server-ui-c-race-20261117-132539/`。

2026-11-30 使用 Steam build `10203351`、PFI / KA100 / Tick 30 / 碰撞开启，在回环 UDP 18929 的两个隔离正赛中使用本机身份客机验证发车门槛。门槛为 1 时，客机进入 `PitGrid` 后自动发车。门槛为 2 时，只有一名车手就位，经过原倒计时的 30 秒后仍在等待，提交手动请求后发车。空发车区的请求被忽略。两场服务端均经过 `OnlineRacePreRace → AutoRollingStart → OnlineRaceRacing`，并启用 3 圈结束条件。证据位于 `dev/local-evidence/race-start-threshold-20261130-231705/` 和 `dev/local-evidence/race-start-manual-20261130-231832/`。多人同时到场及实车完赛待验证。

2026-11-17 在 AMSP / Tick 30 的回环练习赛中，用本机身份接入一名客机至维修区。服务端采样读到一名车手、0 圈，上一圈和最快有效圈均为空。证据位于 `dev/local-evidence/server-driver-table-20261117-134709/`。

2026-11-28 使用 Steam build `10203351`、AMSP / KA100 / Tick 30 / 碰撞开，在回环隔离练习赛和正赛中核对了 `PlayersRaceLapsData` 的原生结构。练习赛使用本机身份加入后，采样读到该车手的游戏内 ID 和姓名，逐圈表当时暂无记录。实车完成圈和重连后的实时采样待验证。证据位于 `dev/local-evidence/live-timing-practice-20261128-112650/` 和 `dev/local-evidence/live-timing-race-20261128-112409/`。

同日 PFI / KA100 / Tick 30 / 碰撞开的单车正赛采样记录了三圈，最快有效圈为 1:18.409，来源为 `runs/launcher-monitor/target-server-20261128-113530-578eb1/telemetry.jsonl`。AMSP / KA100 / Tick 30 / 碰撞开的回环隔离正赛验证了一名本机车手的原生名次及参赛人数，证据见 `dev/local-evidence/live-timing-race-20261128-121737/verification.json`。PFI 双人正赛 `runs/server-20261127-232049-5db11d/server.log` 回放保留了两人的 3 圈成绩与 0.733 秒差距，重连后的较少圈数更新不会覆盖这份成绩。多人驾驶中的名次变化待实测。

逐圈弹窗回放上述 PFI 双人正赛日志时，车手第二圈显示 1:09.245，S1／S2／S3 分别为 23.323、26.154、19.768。另在 Steam build `10203351` 的 AMSP / KA100 / Tick 30 / 碰撞开的隔离练习服中，核对了 `RaceLapData.SectorTimeStamps` 的原生内存布局。实际驾驶时的弹窗分段刷新待验收。

## 推进顺序

1. 补齐 AMSP / KA100 当前版本的双客机基线。双方各完成一个有效计时圈，再验证回维修区后重新出站、重连和关闭碰撞。记录 Radmin 场次的队列与断开情况。
2. 固定 KA100 推进地图验收，优先复测 Genk、AMSP Track B/C、反向布局及环境测试条目。逐张记录地图开服、单客机和双客机进度。
3. 固定 AMSP 推进车型验收，先跑已回读过的 X30，再跑 KZ2、KartKross、Monster Kart，最后用不限车型验证混跑。每级别先确认确实生成了该级别的车辆，再测计时与双车。
4. 对需要支持的地图与车型组合补测，优先覆盖特殊布局、不同车辆尺寸的出生点与碰撞，以及此前失败过的组合。按实际场次记录每个组合的通过范围。

记录格式示例：

```text
日期 | build / 启动器版本 | 地图 ID | 车型及实际车辆 | Tick / 碰撞 | 人数 / 网络 / 加入顺序 | 开服 | 配置 | 驾驶与有效圈 | 双车与碰撞 | 证据或待复现问题
```
