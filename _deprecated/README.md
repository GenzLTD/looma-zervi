# _deprecated — 隔离的本机启动脚本

这里存放已从仓库根目录隔离的旧启动脚本（保留原名 + `.bak`）。它们**不是**后端正式入口，仅为历史留档；本机 ServBay 仿真 / LAN 对拍的唯一正确入口是仓库根目录的 `_launch_backend.bat`（WMI 启动 serve.py 单进程，固定 3333 / sha 8216a6d）。

| 文件 | 原位置 | 隔离原因 |
|---|---|---|
| `restart-backend.ps1.bak` | `restart-backend.ps1` | 两个 bug：探 5200 端口（实际 3333）、`Start-Process` 被 PowerShell 代理变量大小写冲突打断。且用 `Start-Process` 启动会绑定工具会话、命令返回后进程被回收（表现为服务"意外停止"）。仓库内 0 处引用。 |
| `start-sim.bat.bak` | `start-sim.bat` | 用 `run.py`（debug=True）会触发 werkzeug reloader fork 出多个残留进程；文档端口写 5200 与实际 3333 不符。仓库内 0 处引用。 |

## 还原

如需恢复原文件：

```bash
git checkout -- restart-backend.ps1 start-sim.bat
```

（当前为未 commit 的工作区变更；一旦 commit 了隔离，改用 `git show HEAD~1:<file> > <file>` 或对应版本。）

## 处理状态

- 2026-12-07：先隔离、验证服务不受影响；**是否 git rm 删除留待 owner / 用户后续认证后决定**。
