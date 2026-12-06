# ATE 机台推送端（A139）

监视 `D:\测试文件\ATE测试记录`，推到 EMS `http://192.168.110.236:8888`。

## 日志怎么看（重要）

- `new_upload=N`：本轮**新推成功** N 个  
- `already_pushed=N`：**以前已推成功**，本轮跳过（**不是失败**）  
- `failed=N`：才是推送失败  

若一直 `new_upload=0 already_pushed=很多`：说明目录里文件都已进过系统；刚测完的新文件出现后，下一轮 `new_upload` 会大于 0。

成品「Before Burning Test」进系统后算 **整测**，不是 ATE。

## 安装 / 更新

1. **先关掉**正在跑的 `ATE-EMS-Agent` 窗口  
2. 用本文件夹覆盖机台上的插件目录  
3. 确认 `config.json`：`watch_dir` = `D:\测试文件\ATE测试记录`，`only_today` = `true`  
4. `test_ping.bat` → `RESULT: OK`  
5. `run_agent.bat` 保持运行  

## 强制重推「今天」

1. 关掉 Agent  
2. 双击 `reset_today_state.bat`  
3. 再开 `run_agent.bat`  

## 验证

- 日志：`D:\ate_agent.log`  
- 订单进度：成品看 **整测**；单板看 **ATE**  
