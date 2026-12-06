# ATE 通用推送工具（兼容 Win7）

任意机台共用一份工具，**只改 `config.json`**，不要改脚本。

支持 Windows 7 / PowerShell 2.0（不用 ConvertFrom-Json / Serialize）。

## 第一次使用

1. 解压到机台任意目录  
2. 用记事本打开 **`config.json`**，改这几项：

| 字段 | 说明 | 示例 |
|------|------|------|
| `machine_id` | 机台唯一名 | `ATE-A061-192.168.130.145` |
| `customer` | 客户代号 | `A061` / `A139` / `A131` |
| `watch_dir` | 报告目录 | `E:\\ATE测试报告` |
| `state_file` | 本机状态文件 | `E:\\ate_agent_state.json` |
| `log_file` | 本机日志 | `E:\\ate_agent.log` |

示例见 `config.examples.json`（不要直接跑它，复制进 config.json）。

3. 双击 `test_ping.bat` → 出现 `RESULT: OK`  
4. 双击 `run_agent.bat`，**窗口保持打开**

## 日志含义

- 启动须有：`agent_ver=universal-win7-20261130d`  
- `new_upload`：本轮新推  
- `already_pushed`：已推过（不是失败）  
- `busy`：文件被测试软件占用，下轮再推  

## 其它

- 强制重推今天：先关 Agent → `clear_state.bat` → 再开  
- 有 Python 3.8+ 也可用：`python ate_agent.py`  
