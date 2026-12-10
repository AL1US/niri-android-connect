package dev.niri.connect;

import android.app.Notification;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.service.notification.NotificationListenerService;
import android.service.notification.StatusBarNotification;

import org.json.JSONObject;

import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;

public class NotifListener extends NotificationListenerService {
    private static final String[] BASE_URLS = {
        "http://192.168.1.61:8765",
        "http://100.121.36.124:8765",
        "http://localhost:8765"
    };

    @Override
    public void onNotificationPosted(StatusBarNotification sbn) {
        if (sbn == null) return;
        String pkg = sbn.getPackageName();
        if (pkg == null || pkg.equals(getPackageName())) return;
        Notification n = sbn.getNotification();
        if (n == null) return;
        if ((n.flags & Notification.FLAG_ONGOING_EVENT) != 0) return;
        if ((n.flags & Notification.FLAG_GROUP_SUMMARY) != 0) return;

        Bundle extras = n.extras;
        if (extras == null) return;
        CharSequence titleCs = extras.getCharSequence(Notification.EXTRA_TITLE);
        CharSequence textCs = extras.getCharSequence(Notification.EXTRA_TEXT);
        String title = titleCs != null ? titleCs.toString().trim() : "";
        String text = textCs != null ? textCs.toString().trim() : "";
        if (title.isEmpty() && text.isEmpty()) return;

        String appName = resolveAppName(pkg);
        String token = getSharedPreferences("niri_connect", MODE_PRIVATE).getString("token", "");

        new Thread(() -> {
            try {
                JSONObject body = new JSONObject();
                body.put("app", appName);
                body.put("title", title.isEmpty() ? appName : title);
                body.put("text", text);
                String payload = body.toString();

                for (String base : BASE_URLS) {
                    if (postNotify(base + "/api/notify", payload, token)) {
                        break;
                    }
                }
            } catch (Exception ignored) {}
        }).start();
    }

    private String resolveAppName(String pkg) {
        try {
            PackageManager pm = getPackageManager();
            return pm.getApplicationLabel(pm.getApplicationInfo(pkg, 0)).toString();
        } catch (Exception e) {
            return pkg;
        }
    }

    private boolean postNotify(String urlStr, String json, String token) {
        try {
            HttpURLConnection conn = (HttpURLConnection) new URL(urlStr).openConnection();
            conn.setRequestMethod("POST");
            conn.setConnectTimeout(1500);
            conn.setReadTimeout(1500);
            conn.setDoOutput(true);
            conn.setRequestProperty("Content-Type", "application/json");
            if (!token.isEmpty()) conn.setRequestProperty("X-Token", token);
            try (OutputStream os = conn.getOutputStream()) {
                os.write(json.getBytes("UTF-8"));
            }
            return conn.getResponseCode() == 200;
        } catch (Exception e) {
            return false;
        }
    }
}
