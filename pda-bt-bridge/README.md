# EMS 芝柯 CC3 蓝牙打印桥（PDA）

海康 PDA 的 **Chrome 网页无法直接使用经典蓝牙 SPP**。本小工具在 PDA 后台监听本机端口，网页把 CPCL 发到 `127.0.0.1`，再由本工具转发给已配对的芝柯 CC3。

## 使用（不需要 Android Studio）

安装包：`EMS打印桥.apk`（桌面也有一份）。

1. 用数据线把 APK 拷到 PDA，或从电脑共享文件夹打开。
2. PDA 允许「安装未知来源应用」，点 APK 安装 **EMS打印桥**。
3. 打开 App，点「启动服务」（保持不要关掉）。
4. 系统设置中蓝牙配对芝柯 CC3。
5. Chrome 打开 `http://电脑IP:8888/pda/inbound`，点「连接」。

## 接口（仅本机）

- `GET http://127.0.0.1:19199/status`
- `GET http://127.0.0.1:19199/devices` → 已配对列表
- `POST http://127.0.0.1:19199/connect` JSON `{"mac":"XX:XX:..."}`
- `POST http://127.0.0.1:19199/print` JSON `{"b64":"<CPCL的base64>"}` 或 `{"hex":"..."}`
- `POST http://127.0.0.1:19199/disconnect`
