# 0.1.0 发行准备

## 内容

Git 标签 `v0.1.0` 指向源码快照。源码 ZIP 来自该标签。Windows 自测 ZIP 在此基础上加入项目编译的启动器、随包运行环境和包内 SHA256 清单。源码和自测包都只包含默认设置。现有安装、场次日志、客机身份、历史归档和本地开发证据留在工作区。

在已有 `runtime/` 的开发目录中运行 `runtime\python.exe dev\build_release.py`，产物保存到 `dev/local-evidence/release-0.1.0/`。构建会从标签导出源码，并在独立目录编译 `KartKraftServer.exe`。源码 ZIP 可用于审查。要运行源码，从同版本的已验证 Windows 包取出 `runtime/`，然后运行 `Start-Launcher.cmd` 或按 [开发约定](../AGENT.md) 重建 EXE。首次运行时图形界面和命令行均使用默认练习赛配置，后续设置保存到本机 `settings.json`。

## 第三方组件与公开发布前核对

| 组件 | 版本或文件 | 资料 |
| --- | --- | --- |
| CPython、Tcl/Tk 及随 Python 分发的组件 | Python 3.13.9 x64，Tcl/Tk 8.6.15 | 包内 `runtime/LICENSE_PYTHON.txt`、`runtime/tcl/tk8.6/license.terms`。 [Python 发行页](https://www.python.org/downloads/release/python-3139/) |
| Frida | 17.26.3，Windows x64 | 包内 `runtime/vendor/frida-17.26.3.dist-info/licenses/COPYING`。 [Frida 发行页](https://pypi.org/project/frida/17.26.3/) |
| pefile | 2024.8.26 | 包内 `runtime/vendor/pefile-2024.8.26.dist-info/LICENSE`。 [pefile 发行页](https://pypi.org/project/pefile/2024.8.26/) |
| Microsoft VC++ 和 UCRT | 本地运行时的 `vcruntime*.dll`、`msvcp*.dll`、`api-ms-win-*` 等 | 公开分发前需核查现有二进制的来源及对应分发条款。 [Microsoft 分发说明](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files?view=msvc-170) |

项目自身许可证待维护者确定。Windows 压缩包用于本地验收，公开分发前应完成第三方运行时的来源和许可核对，并在另一台 Windows x64 电脑上验证解压、环境检查、启动器和匹配版本的游戏开服。KartKraft 游戏文件由使用者通过 Steam 安装。 [GitHub 仓库许可证说明](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository)

`_frida.pyd` 大约 161 MiB。运行时单独随压缩包提供，源码仓库内的单文件须满足 GitHub 的 100 MiB 限制。确认公开分发条件后，可把 Windows 包作为 Release 附件。发布正文见 [0.1.0 版本说明](../CHANGELOG.md)。 [GitHub 大文件说明](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github) · [GitHub Release 附件说明](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases)
