# ATE 机台推送端（A131）

装在 **A131 测试电脑**上，监视 `D:\测试数据`，把 CSV/Excel 报告推到 EMS  
`http://192.168.110.236:8888/api/ate-machine/push`。

## 推送规则

- **只推今天**的新报告（`only_today: true`）
- 主后缀：**`.csv`**（兼容 txt/xlsx）
- 定时任务不再扫 `\\192.168.0.10\测试维修\A131测试报告汇总`

## 安装

1. 把本文件夹拷到 A131 电脑（任意目录即可）
2. 确认该机存在 `D:\测试数据`（没有就建空目录）
3. 确认 `config.json`：
   - `watch_dir` = `D:\测试数据`
   - `machine_id` = `ATE-A131-push`
   - `only_today` = `true`
   - `ems_base` / `gate_key` 不要改
4. 双击 `test_ping.bat` → 应 `RESULT: OK`
5. 双击 `run_agent.bat`，窗口保持运行
6. （可选）管理员运行 `install_autostart.bat` 开机自启

## 验证

- 日志：`D:\ate_agent_a131.log`
- EMS 订单页点 **ATE** 看新板码是否入库
