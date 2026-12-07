@echo off
REM ============================================================
REM looma-zervi 后端统一启动脚本 (ServBay 仿真 / LAN 对拍)
REM ------------------------------------------------------------
REM 关键点（解决"进程意外停止"）：
REM   1) 必须用 WMI Win32_Process.Create 启动本脚本，不要用
REM      Start-Process / 直接在终端跑 —— 后者进程绑定工具会话，
REM      命令返回后父 shell 退出会把子进程一起回收，表现为服务
REM      "意外停止"（日志无崩溃堆栈、停在最后一个正常请求）。
REM   2) 用 serve.py（debug=False 单进程），不要用 run.py
REM      (debug=True 会触发 werkzeug reloader fork 出一堆残留进程)。
REM   3) 固定 FLASK_PORT=3333 / GIT_COMMIT=8216a6d，保证 /health 版本一致。
REM 启动命令（PowerShell）：
REM   $wmi = [wmiclass]"Win32_Process"
REM   $wmi.Create('cmd.exe /c "C:\ServBay\www\looma-zervi\_launch_backend.bat"', $null, $null)
REM
REM 本机后端唯一入口。旧的 restart-backend.ps1 / start-sim.bat 已隔离到
REM _deprecated/，不要再使用（详见 _deprecated/README.md）。
REM ============================================================

set FLASK_PORT=3333
set GIT_COMMIT=8216a6d
set FLASK_ENV=production
set PYTHONPATH=
cd /d C:\ServBay\www\looma-zervi\backend
"C:\ServBay\www\looma-zervi\backend\venv\Scripts\python.exe" serve.py >> ..\server_out.log 2>> ..\server_err.log
