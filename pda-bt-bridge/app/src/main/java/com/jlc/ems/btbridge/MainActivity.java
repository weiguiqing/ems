package com.jlc.ems.btbridge;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.widget.Button;
import android.widget.TextView;
import android.widget.Toast;

public class MainActivity extends Activity {
    private static final int REQ = 1001;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);
        TextView tip = findViewById(R.id.tip);
        tip.setText("保持本服务运行。Chrome 打开 EMS 入库页后点「连接」，即可把标签打到已配对的芝柯 CC3。\n本机端口：127.0.0.1:19199");
        Button start = findViewById(R.id.btnStart);
        Button stop = findViewById(R.id.btnStop);
        start.setOnClickListener(v -> {
            if (!ensurePerms()) return;
            Intent i = new Intent(this, PrintBridgeService.class);
            if (Build.VERSION.SDK_INT >= 26) startForegroundService(i);
            else startService(i);
            Toast.makeText(this, "打印桥已启动", Toast.LENGTH_SHORT).show();
        });
        stop.setOnClickListener(v -> {
            stopService(new Intent(this, PrintBridgeService.class));
            Toast.makeText(this, "已停止", Toast.LENGTH_SHORT).show();
        });
        ensurePerms();
    }

    private boolean ensurePerms() {
        if (Build.VERSION.SDK_INT < 31) return true;
        String[] need = new String[]{
                Manifest.permission.BLUETOOTH_CONNECT,
                Manifest.permission.BLUETOOTH_SCAN
        };
        for (String p : need) {
            if (checkSelfPermission(p) != PackageManager.PERMISSION_GRANTED) {
                requestPermissions(need, REQ);
                return false;
            }
        }
        return true;
    }
}
