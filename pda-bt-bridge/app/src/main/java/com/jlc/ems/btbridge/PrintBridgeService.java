package com.jlc.ems.btbridge;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothSocket;
import android.content.Intent;
import android.os.Build;
import android.os.IBinder;
import android.util.Base64;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.Set;
import java.util.UUID;

/**
 * 本机 HTTP 桥：Chrome → 127.0.0.1:19199 → 芝柯 CC3 (SPP)。
 */
public class PrintBridgeService extends Service {
    private static final String TAG = "EmsBtBridge";
    private static final int PORT = 19199;
    private static final UUID SPP = UUID.fromString("00001101-0000-1000-8000-00805F9B34FB");

    private Thread serverThread;
    private volatile boolean running;
    private BluetoothSocket btSocket;
    private String connectedMac = "";

    @Override
    public void onCreate() {
        super.onCreate();
        startForegroundNoti();
        running = true;
        serverThread = new Thread(this::serveLoop, "ems-bt-http");
        serverThread.start();
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        running = false;
        closeBt();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    private void startForegroundNoti() {
        String ch = "ems_bt_bridge";
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationChannel c = new NotificationChannel(ch, "EMS打印桥", NotificationManager.IMPORTANCE_LOW);
            NotificationManager nm = getSystemService(NotificationManager.class);
            if (nm != null) nm.createNotificationChannel(c);
        }
        Notification.Builder b = Build.VERSION.SDK_INT >= 26
                ? new Notification.Builder(this, ch)
                : new Notification.Builder(this);
        Notification n = b.setContentTitle("EMS 芝柯打印桥")
                .setContentText("127.0.0.1:" + PORT + " 运行中")
                .setSmallIcon(android.R.drawable.stat_sys_data_bluetooth)
                .build();
        startForeground(19199, n);
    }

    private void serveLoop() {
        try (ServerSocket ss = new ServerSocket(PORT, 8, InetAddress.getByName("127.0.0.1"))) {
            ss.setReuseAddress(true);
            Log.i(TAG, "listening on 127.0.0.1:" + PORT);
            while (running) {
                try {
                    Socket client = ss.accept();
                    new Thread(() -> handleClient(client)).start();
                } catch (IOException e) {
                    if (running) Log.w(TAG, "accept: " + e.getMessage());
                }
            }
        } catch (IOException e) {
            Log.e(TAG, "server failed: " + e.getMessage());
        }
    }

    private void handleClient(Socket client) {
        try {
            client.setSoTimeout(15000);
            InputStream in = client.getInputStream();
            BufferedReader reader = new BufferedReader(new InputStreamReader(in, StandardCharsets.UTF_8));
            String requestLine = reader.readLine();
            if (requestLine == null) {
                client.close();
                return;
            }
            int contentLength = 0;
            String line;
            while ((line = reader.readLine()) != null && line.length() > 0) {
                if (line.toLowerCase().startsWith("content-length:")) {
                    contentLength = Integer.parseInt(line.substring(15).trim());
                }
            }
            char[] bodyChars = new char[Math.max(contentLength, 0)];
            int read = 0;
            while (read < contentLength) {
                int n = reader.read(bodyChars, read, contentLength - read);
                if (n < 0) break;
                read += n;
            }
            String body = contentLength > 0 ? new String(bodyChars, 0, read) : "";
            String[] parts = requestLine.split(" ");
            String method = parts.length > 0 ? parts[0] : "GET";
            String path = parts.length > 1 ? parts[1] : "/";
            if (path.contains("?")) path = path.substring(0, path.indexOf('?'));

            if ("OPTIONS".equals(method)) {
                byte[] empty = new byte[0];
                OutputStream os = client.getOutputStream();
                String headers = "HTTP/1.1 204 No Content\r\n"
                        + "Access-Control-Allow-Origin: *\r\n"
                        + "Access-Control-Allow-Methods: GET,POST,OPTIONS\r\n"
                        + "Access-Control-Allow-Headers: Content-Type\r\n"
                        + "Content-Length: 0\r\n"
                        + "Connection: close\r\n\r\n";
                os.write(headers.getBytes(StandardCharsets.US_ASCII));
                os.write(empty);
                os.flush();
                client.close();
                return;
            }

            JSONObject resp;
            int code = 200;
            try {
                if ("GET".equals(method) && "/status".equals(path)) {
                    resp = new JSONObject();
                    resp.put("ok", true);
                    resp.put("connected", btSocket != null && btSocket.isConnected());
                    resp.put("mac", connectedMac);
                    resp.put("printer", "Zicox CC3");
                } else if ("GET".equals(method) && "/devices".equals(path)) {
                    resp = devicesJson();
                } else if ("POST".equals(method) && "/connect".equals(path)) {
                    JSONObject req = new JSONObject(body.isEmpty() ? "{}" : body);
                    String mac = req.optString("mac", "").trim().toUpperCase();
                    connectBt(mac);
                    resp = new JSONObject();
                    resp.put("ok", true);
                    resp.put("mac", connectedMac);
                } else if ("POST".equals(method) && "/disconnect".equals(path)) {
                    closeBt();
                    resp = new JSONObject();
                    resp.put("ok", true);
                } else if ("POST".equals(method) && "/print".equals(path)) {
                    JSONObject req = new JSONObject(body.isEmpty() ? "{}" : body);
                    byte[] data;
                    if (req.has("b64")) {
                        data = Base64.decode(req.getString("b64"), Base64.DEFAULT);
                    } else if (req.has("hex")) {
                        data = hexToBytes(req.getString("hex"));
                    } else {
                        throw new IOException("缺少 b64/hex");
                    }
                    writeBt(data);
                    resp = new JSONObject();
                    resp.put("ok", true);
                    resp.put("bytes", data.length);
                } else {
                    code = 404;
                    resp = new JSONObject();
                    resp.put("ok", false);
                    resp.put("error", "not found");
                }
            } catch (Exception ex) {
                code = 500;
                resp = new JSONObject();
                resp.put("ok", false);
                resp.put("error", ex.getMessage() == null ? "error" : ex.getMessage());
            }
            byte[] out = resp.toString().getBytes(StandardCharsets.UTF_8);
            OutputStream os = client.getOutputStream();
            String headers = "HTTP/1.1 " + code + " OK\r\n"
                    + "Content-Type: application/json; charset=utf-8\r\n"
                    + "Access-Control-Allow-Origin: *\r\n"
                    + "Access-Control-Allow-Methods: GET,POST,OPTIONS\r\n"
                    + "Access-Control-Allow-Headers: Content-Type\r\n"
                    + "Content-Length: " + out.length + "\r\n"
                    + "Connection: close\r\n\r\n";
            os.write(headers.getBytes(StandardCharsets.US_ASCII));
            os.write(out);
            os.flush();
            client.close();
        } catch (Exception e) {
            Log.w(TAG, "client: " + e.getMessage());
            try {
                client.close();
            } catch (IOException ignored) {
            }
        }
    }

    private JSONObject devicesJson() throws Exception {
        BluetoothAdapter adapter = BluetoothAdapter.getDefaultAdapter();
        JSONArray arr = new JSONArray();
        if (adapter != null) {
            Set<BluetoothDevice> set = adapter.getBondedDevices();
            if (set != null) {
                for (BluetoothDevice d : set) {
                    JSONObject o = new JSONObject();
                    o.put("address", d.getAddress());
                    o.put("name", d.getName() == null ? d.getAddress() : d.getName());
                    arr.put(o);
                }
            }
        }
        JSONObject resp = new JSONObject();
        resp.put("ok", true);
        resp.put("devices", arr);
        return resp;
    }

    private synchronized void connectBt(String mac) throws IOException {
        if (mac == null || mac.length() < 12) throw new IOException("请选择打印机 MAC");
        BluetoothAdapter adapter = BluetoothAdapter.getDefaultAdapter();
        if (adapter == null) throw new IOException("无蓝牙适配器");
        if (!adapter.isEnabled()) throw new IOException("请先打开蓝牙");
        closeBt();
        BluetoothDevice device = adapter.getRemoteDevice(mac);
        BluetoothSocket socket;
        try {
            socket = device.createInsecureRfcommSocketToServiceRecord(SPP);
        } catch (IOException e) {
            socket = device.createRfcommSocketToServiceRecord(SPP);
        }
        adapter.cancelDiscovery();
        socket.connect();
        btSocket = socket;
        connectedMac = mac;
    }

    private synchronized void writeBt(byte[] data) throws IOException {
        if (btSocket == null || !btSocket.isConnected()) {
            throw new IOException("打印机未连接，请先在入库页点连接");
        }
        OutputStream os = btSocket.getOutputStream();
        int off = 0;
        while (off < data.length) {
            int n = Math.min(512, data.length - off);
            os.write(data, off, n);
            os.flush();
            off += n;
            try {
                Thread.sleep(15);
            } catch (InterruptedException ignored) {
            }
        }
    }

    private synchronized void closeBt() {
        if (btSocket != null) {
            try {
                btSocket.close();
            } catch (IOException ignored) {
            }
        }
        btSocket = null;
        connectedMac = "";
    }

    private static byte[] hexToBytes(String hex) {
        String s = hex.replace(" ", "").replace("\n", "");
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        for (int i = 0; i + 1 < s.length(); i += 2) {
            bos.write(Integer.parseInt(s.substring(i, i + 2), 16));
        }
        return bos.toByteArray();
    }
}
