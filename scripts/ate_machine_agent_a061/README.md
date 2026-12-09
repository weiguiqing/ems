# ATE 机台推送端（A061）

监视 `E:\ATE测试报告`，推到 EMS。

## 改配置注意

- **不要用写字板**改 `config.json`（会改成 Unicode，中文路径变乱码）。
- 用**记事本**打开；另存时编码选 **UTF-8**。
- `watch_dir` 正确示例：`E:\\ATE测试报告`（JSON 里反斜杠要写两道）。

## Win7 说明

本目录 `ate_agent.ps1` **兼容 Windows 7 / PowerShell 2.0**（不用 `ConvertFrom-Json`）。

若仍报错：可装 Python 3.8 后用 `python ate_agent.py`，或升级 PowerShell 到 5.1。

## 安装 / 更新

1. 关掉正在跑的 Agent 窗口  
2. 用本文件夹覆盖机台插件目录  
3. `test_ping.bat` → `RESULT: OK`  
4. `run_agent.bat` 保持运行  

## 日志

- `new_upload`：本轮新推  
- `already_pushed`：已推过（不是失败）  
- 日志：`E:\ate_agent_a061.log`
