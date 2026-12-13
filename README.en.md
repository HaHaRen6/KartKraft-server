# KartKraft dedicated server launcher

[简体中文](README.md) | English

> An unofficial dedicated server launcher for KartKraft that runs a headless dedicated server on Windows. Players join using the Steam client. Tested with a local client and a remote client connected over Radmin VPN practicing together.
>
> **Development preview — known bugs remain.**

Current version: `0.1.0`. The Windows self-test archive includes the launcher and bundled runtime. The Git source can be used for development and review; the runtime must be prepared separately. [Changelog](CHANGELOG.md) · [Release Guide](docs/RELEASING.md) · [Development Notes](docs/DEVELOPMENT.md)

## How It Works

The launcher uses PowerShell and Frida to enable the game's dedicated server mode inside a newly spawned process. Player registration, starting grids, timing, vehicle synchronization, and collisions all use KartKraft's native mechanisms. Clients use their own Steam identity and connect via the server's IPv4 address and UDP port.

![KartKraft multiplayer architecture diagram showing Steam, server launcher, dedicated server, local client, and remote client](docs/images/kartkraft-network-architecture.jpg)

## Quick Start

### Network Connection

- **Same LAN**: Remote clients connect using the server's LAN IPv4 address and game UDP port.
- **Over the Internet**: You can create a virtual LAN with Radmin VPN. Install Radmin VPN on both the server and remote client PCs. The host creates a network, remote players join the same network, and remote clients connect using the server's IPv4 address shown in Radmin VPN. [Radmin VPN](https://www.radmin-vpn.com/) · [Official Guide](https://www.radmin-vpn.com/help/)

### Server

[Download the Windows x64 package from GitHub Releases](https://github.com/HaHaRen6/KartKraft-server/releases)

On the Windows x64 PC running the server, sign in to Steam and install **KartKraft 1.1.4.3127 (Steam build 10203351)**. Keep the extracted server folder intact.

1. Double-click `KartKraftServer.exe` in the Windows package to open the launcher (you can switch to **English** in the top-right corner).
2. Choose **Practice** or **Race**, then pick a track, vehicle class, and collision setting. **Advanced** defaults to listening on `0.0.0.0:18886`.
3. Click **Start server** and wait until the status shows **Ready to join**. Click **Stop server** when finished.

### Driver Preparation

**Before joining for the first time — or after changing PC, Steam account, or vehicle class — clear KartKraft's Steam launch options on the client PC, drive the selected vehicle once in solo practice with your account, and exit.** Both the launcher and the remote setup script read your identity and vehicle setup from that Windows user's solo log (falling back to older log backups if the latest log has no solo session).

### Local Client

Once the server shows **Ready to join**, click **Launch client** in the launcher. The launcher starts the game pointing at the active server address and port, with `-EnableGRPC=false` to disable event-schedule service connections and retries.

### Remote Client

Install the same KartKraft version on the remote PC and sign in to your own Steam account. Use the command below to generate Steam launch options without downloading the server package.

You can also click **Remote options** next to **Save settings** in the launcher. If you already have a remote Guest folder, paste its path or previous launch option to copy the Steam launch options directly. For first-time setup or a new IP/port, copy the PowerShell command and run it on the remote PC — it builds a profile from that player's solo log and places the Steam launch options on the clipboard. When the server listens on `0.0.0.0`, enter a LAN or VPN IPv4 address reachable by remote drivers in the dialog.

1. Ask the host for the server's LAN or Radmin VPN IPv4 address and UDP port, and confirm the server shows **Ready to join**.
2. Open Windows PowerShell on the remote client PC. Replace `$address` and `$port` in the snippet below, then paste and run the whole block.
3. Paste the printed `-UserDir="..." -EnableGRPC=false` line into **Steam → KartKraft → Properties → General → Launch Options**, then start the game from Steam.

<details>
<summary><strong>Generate client connection profile for the first time (no script download required)</strong></summary>

```powershell
& {
    $address = 'SERVER_IPV4_HERE' # Server LAN or Radmin VPN IPv4 address
    $port = 18886                 # Server UDP port
    $ErrorActionPreference = 'Stop'
    $ip = $address -as [ipaddress]
    if (-not $ip -or $ip.AddressFamily -ne 'InterNetwork' -or
        $ip.ToString() -ne $address -or $ip.GetAddressBytes()[0] -notin (1..223)) {
        throw 'Enter a valid server IPv4 address.'
    }
    if ($port -isnot [int] -or $port -lt 1 -or $port -gt 65535) { throw 'UDP port must be an integer from 1 to 65535.' }

    $saved = "$env:LOCALAPPDATA\project_k\Saved"
    $logs = Get-ChildItem -LiteralPath "$saved\Logs" -Filter 'project_k*.log' -File -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending
    $travel = foreach ($log in $logs) {
        $last = Select-String -LiteralPath $log.FullName -Encoding UTF8 -Pattern 'LogNet: Browse: /Game/.*\?PlayerID=' |
            Select-Object -Last 1
        if ($last) { $last.Line; break }
    }
    if (-not $travel) { throw 'No solo driving record found. Clear Steam launch options, drive once in solo practice, and exit.' }

    $keys = 'PlayerID|PlayerDisplayName|VehicleEntityID|AvatarEntityID|TeamEntityID|DroneEntityID|SelectedVehicleConfiguration|SelectedAvatarConfiguration|SelectedTeamHQConfiguration|SelectedDroneConfiguration|PreferredRaceNumber|BackendSourceHash'
    $options = @{}
    foreach ($m in [regex]::Matches($travel, "\?($keys)=([^?\r\n]*)")) {
        $options[$m.Groups[1].Value] = $m.Groups[2].Value
    }
    $player = $options['PlayerID'] -as [guid]
    if (-not $player -or $player -eq [guid]::Empty) { throw 'Local solo identity is invalid. Drive solo once again and exit.' }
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

After joining, both local and remote clients play the same way: click **DRIVE** from the paddock in Practice, or join and stage on the grid before the rolling start in Race.

## Important Notes

### Hosting & Connectivity

- **Game version**: The server, local client, and remote clients must all run the KartKraft build listed in Quick Start. The launcher verifies the server executable's hash; if a Steam update triggers `Unsupported game build`, the launcher will need to be updated and re-verified.
- **Listen address vs. connect address**: `0.0.0.0` listens on all IPv4 adapters; the local client connects to `127.0.0.1` while remote clients use a reachable adapter IPv4 on the server. Listening on `127.0.0.1` restricts connections to the local machine only. Binding to a specific adapter IPv4 makes both local and remote clients connect to that IPv4.
- **UDP port**: Defaults to `18886`. Remote clients must use the same port, and Windows Firewall on the server must allow inbound UDP traffic on that port. If the port is already in use, stop the previous server or pick a free port and regenerate remote client launch options.
- **Wait for readiness**: Wait for **Ready to join** (or `SERVER READY`) before starting clients. In Race mode, join before the race starts; otherwise wait for the next session.
- **CLI shutdown**: A new run becomes the target of `scripts/Stop-Server.cmd` only after printing `SERVER READY`. In the GUI launcher, you can cancel a run that is still starting directly.

### Client Identity & Session Limits

- **Remote launch options**: Regenerate `-UserDir` on first use or whenever the server IP, port, PC, Steam account, or vehicle class changes. Otherwise you can reuse the existing launch options on the same PC. Clear Steam launch options to return to normal solo play.
- **20-minute single-session limit**: Each server run is capped at 20 minutes. Long pre-race waits or high lap counts may hit this cap first. Track, vehicle class, collision, tick rate, and listen settings take effect on the next server start.
- **Tested scope**: Verified with a local client and a remote client over Radmin VPN practicing together. Track startup, paddock entry, driving, and valid lap timing are tracked separately. See development records for test progress across other tracks, classes, and player counts. [Tested Scope](docs/DEVELOPMENT.md#已验证) · [Content Validation Checklist](docs/CONTENT-VALIDATION.md)

### Troubleshooting

| Symptom | What to Check |
| --- | --- |
| Server stays in Starting | Click **Open logs** and inspect `server.log` and `events.jsonl` for game build verification, session initialization, and actual UDP binding. |
| No solo driving record found | Clear Steam launch options, run one solo practice session with your chosen vehicle, exit the game, and re-run the setup command. Logs are read from `%LOCALAPPDATA%\project_k\Saved\Logs`. |
| Client reconnects or returns to loading | Verify the server is still running and the address/port match. If logs show `Outgoing reliable buffer overflow`, compare the send-queue graph, per-channel table, and overflow counters at that timestamp (short spikes may fall between samples). |
| Game shows `FAILED TO SYNC CLOUD DOCUMENTS` | Check `LogHttp` in the client log. If HTTPS or TLS errors appear alongside it, check network access to the game's cloud endpoints on that PC. |

## Feature Details

### Session Settings

| Setting | Options & Behavior |
| --- | --- |
| Practice | Default mode. Duration 3–15 minutes (default 15). Players click **DRIVE** from the paddock to practice. |
| Race | **Drivers to start** can be set to 0–24. `0` uses the pre-race countdown (30–300 s, default 90 s). `1–24` automatically triggers the rolling start once that many online drivers stage on the grid. Laps: 1–99 (default 3). |
| Track | Defaults to Atlanta Motorsports Park (`AMSP`). All 17 entries include AMSP main, Track B, Track C, Genk, Whilton Mill, PF International standard/classic/night, GKCV standard/reverse/enduro, Geelong standard/reverse/environment test, plus Brentomonte, Hangar, and NTK. See [Content Catalog](work/content_catalog.json) for IDs and level paths. |
| Vehicle class | Defaults to `KA100`. Also supports `X30`, `KZ2`, `KartKross`, `Monster Kart`, or **Any (player choice)**. Specified classes use the game's native vehicle selection flow; the actual spawned kart also depends on the player's downloaded inventory. |
| Collisions | Enabled by default for kart-to-kart collisions. Native phase rules still apply, so vehicles in the pits or leaving the pits may remain ghosted. |
| Listen & Network Tick | Configure the server IPv4 and UDP port (1–65535) under **Advanced**. Network tick rate supports `30`, `45`, or `60` Hz (default `30`), capping server network update frequency independently of each client's render FPS. |

When a Race uses a driver-count threshold, the **Session** tab displays how many drivers are ready. Once at least one driver is staged on the grid, the host can click **Start race** to trigger the rolling start early.

### Session Info

The **Session** tab displays phase, timer, track, vehicle class, online and entered driver counts, and the overall fastest valid lap. The timing table shows completed laps, last lap time and validity, and best valid lap, plus native race position in Race mode. Invalid laps keep their recorded time; missing readings display `—`. After results are generated, click **Race results** to inspect final position, grid, finish status, laps, total time, gap to leader, and best valid lap (still viewable after the server stops).

Click any driver in the live timing table or race results to open the **Lap details** popup with completed lap times, validity, and sector splits. **Clear data** hides the current session's display for this launcher run; the next session displays normally, and reopening the launcher restores saved results from the server log.

### Network Diagnostics

The embedded **Network diagnostics** tab monitors the **server-to-client reliable message queue**. **Connections** is the number of active client connections read from the server, and **Channels** is the number of sampled network channels across those connections.

- **Left chart** plots the last 60 seconds of queue depth. **Pending** is the maximum unacknowledged reliable message count across all channels at that sample; **Peak sampled** is the highest value observed during the session. `0` means no backlog on sampled channels; `—` means no valid sample yet.
- **Right table** lists each channel's associated actor, current pending count, and per-channel peak. Warning highlight begins at 192 and danger highlight at 240. Status details also show the active track, network tick cap, current-phase collision state, and PID.
- **Log counters & replay**: Summarizes reliable overflows, connection closes, player joins, and out-of-order snapshots. Live sampling targets 4 Hz with 1 Hz recording. Use **Export** to save a JSON snapshot, **Open history** to load a server `telemetry.jsonl`, or **Go live** to return to live monitoring.

You can also launch the standalone server send-queue monitor separately. [Server Monitor](scripts/Open-NetMonitor.cmd)

### Launcher Controls & Logs

- **Check setup** verifies the bundled runtime and local KartKraft build. If Steam library auto-detection fails, click **Advanced → Game path…** to pick the executable manually.
- **Save settings** writes the form to `settings.json` (also saved automatically on server start). The UI defaults to Chinese and can be switched to **English** in the top-right corner and saved.
- **Stop server** stops the server managed by this window. Players close their own game client windows normally.
- **Log panel** supports All / Warnings / Errors filtering and auto-scroll. **Open logs** opens the current run directory. Run configs and game logs are stored under `runs/server-*/`, launcher output under `runs/launcher/`, and embedded monitor telemetry/snapshots under `runs/launcher-monitor/`.
