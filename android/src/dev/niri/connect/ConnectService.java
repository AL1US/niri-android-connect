package dev.niri.connect;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.media.AudioAttributes;
import android.media.MediaMetadata;
import android.media.Ringtone;
import android.media.RingtoneManager;
import android.media.VolumeProvider;
import android.media.session.MediaSession;
import android.media.session.PlaybackState;
import android.net.Uri;
import android.os.BatteryManager;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Vibrator;
import android.telephony.PhoneStateListener;
import android.telephony.TelephonyManager;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;

public class ConnectService extends Service {
    public static final String CHANNEL_ID = "niri_connect_bg";
    public static final String RING_CHANNEL_ID = "niri_connect_ring";
    public static final String MEDIA_CHANNEL_ID = "niri_connect_media";
    public static final String ACTION_STOP_RING = "dev.niri.connect.STOP_RING";
    public static final String ACTION_MEDIA_PREV = "dev.niri.connect.MEDIA_PREV";
    public static final String ACTION_MEDIA_TOGGLE = "dev.niri.connect.MEDIA_TOGGLE";
    public static final String ACTION_MEDIA_NEXT = "dev.niri.connect.MEDIA_NEXT";

    private static final String[] BASE_URLS = {
        "http://192.168.1.61:8765",
        "http://100.121.36.124:8765",
        "http://localhost:8765"
    };

    private final Handler handler = new Handler(Looper.getMainLooper());
    private volatile String callState = "idle";
    private volatile boolean running = true;
    private String activeBaseUrl = BASE_URLS[0];
    private Ringtone activeRingtone;

    private MediaSession mediaSession;
    private VolumeProvider volumeProvider;
    private String lastMediaKey = "";

    private final Runnable pollTask = new Runnable() {
        @Override
        public void run() {
            if (!running) return;
            syncWithPcAsync();
            handler.postDelayed(this, 3000);
        }
    };

    @Override
    public void onCreate() {
        super.onCreate();
        createChannels();
        Notification fgNotif = buildForegroundNotification();
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(1, fgNotif, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
        } else {
            startForeground(1, fgNotif);
        }
        setupMediaSession();
        setupPhoneStateListener();
        handler.post(pollTask);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && intent.getAction() != null) {
            String act = intent.getAction();
            if (ACTION_STOP_RING.equals(act)) {
                stopRing();
                sendAsync("/api/ring", "{\"active\":false}");
            } else if (ACTION_MEDIA_PREV.equals(act)) {
                sendMediaAction("previous");
            } else if (ACTION_MEDIA_TOGGLE.equals(act)) {
                sendMediaAction("play-pause");
            } else if (ACTION_MEDIA_NEXT.equals(act)) {
                sendMediaAction("next");
            }
        }
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        running = false;
        handler.removeCallbacks(pollTask);
        stopRing();
        if (mediaSession != null) {
            mediaSession.setActive(false);
            mediaSession.release();
        }
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    private void createChannels() {
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
            if (nm == null) return;
            nm.createNotificationChannel(new NotificationChannel(CHANNEL_ID, "Niri Connect Фон", NotificationManager.IMPORTANCE_LOW));
            nm.createNotificationChannel(new NotificationChannel(RING_CHANNEL_ID, "Поиск телефона", NotificationManager.IMPORTANCE_HIGH));
            NotificationChannel media = new NotificationChannel(MEDIA_CHANNEL_ID, "Медиа ПК", NotificationManager.IMPORTANCE_LOW);
            media.setShowBadge(false);
            nm.createNotificationChannel(media);
        }
    }

    private Notification buildForegroundNotification() {
        Intent openIntent = new Intent(this, MainActivity.class);
        PendingIntent pi = PendingIntent.getActivity(this, 0, openIntent, PendingIntent.FLAG_IMMUTABLE);
        Notification.Builder b = Build.VERSION.SDK_INT >= 26
            ? new Notification.Builder(this, CHANNEL_ID)
            : new Notification.Builder(this);
        return b.setContentTitle("Niri Connect")
            .setContentText("Связь с ПК активна")
            .setSmallIcon(android.R.drawable.stat_sys_data_bluetooth)
            .setContentIntent(pi)
            .setOngoing(true)
            .build();
    }

    private void setupMediaSession() {
        mediaSession = new MediaSession(this, "NiriConnectMedia");
        mediaSession.setFlags(MediaSession.FLAG_HANDLES_MEDIA_BUTTONS | MediaSession.FLAG_HANDLES_TRANSPORT_CONTROLS);
        mediaSession.setCallback(new MediaSession.Callback() {
            @Override
            public void onPlay() { sendMediaAction("play-pause"); }
            @Override
            public void onPause() { sendMediaAction("play-pause"); }
            @Override
            public void onSkipToNext() { sendMediaAction("next"); }
            @Override
            public void onSkipToPrevious() { sendMediaAction("previous"); }
        });

        volumeProvider = new VolumeProvider(VolumeProvider.VOLUME_CONTROL_RELATIVE, 100, 40) {
            @Override
            public void onAdjustVolume(int direction) {
                if (direction > 0) sendMediaAction("vol-up");
                else if (direction < 0) sendMediaAction("vol-down");
            }
        };
        mediaSession.setPlaybackToRemote(volumeProvider);
    }

    private void sendMediaAction(String action) {
        sendAsync("/api/media", "{\"action\":\"" + action + "\"}");
        handler.postDelayed(this::syncWithPcAsync, 250);
    }

    private void sendAsync(String path, String jsonBody) {
        new Thread(() -> {
            try { httpPost(activeBaseUrl + path, jsonBody); } catch (Exception ignored) {}
        }).start();
    }

    private void setupPhoneStateListener() {
        if (checkSelfPermission(Manifest.permission.READ_PHONE_STATE) != PackageManager.PERMISSION_GRANTED) {
            return;
        }
        TelephonyManager tm = (TelephonyManager) getSystemService(TELEPHONY_SERVICE);
        if (tm != null) {
            tm.listen(new PhoneStateListener() {
                @Override
                public void onCallStateChanged(int state, String phoneNumber) {
                    if (state == TelephonyManager.CALL_STATE_RINGING) callState = "ringing";
                    else if (state == TelephonyManager.CALL_STATE_OFFHOOK) callState = "offhook";
                    else callState = "idle";
                    syncWithPcAsync();
                }
            }, PhoneStateListener.LISTEN_CALL_STATE);
        }
    }

    private void syncWithPcAsync() {
        new Thread(() -> {
            Intent batIntent = registerReceiver(null, new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
            int level = batIntent != null ? batIntent.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) : -1;
            int scale = batIntent != null ? batIntent.getIntExtra(BatteryManager.EXTRA_SCALE, 100) : 100;
            int status = batIntent != null ? batIntent.getIntExtra(BatteryManager.EXTRA_STATUS, -1) : -1;
            int pct = (level >= 0 && scale > 0) ? (level * 100 / scale) : -1;
            boolean charging = (status == BatteryManager.BATTERY_STATUS_CHARGING || status == BatteryManager.BATTERY_STATUS_FULL);

            JSONObject body = new JSONObject();
            try {
                if (pct >= 0) body.put("battery", pct);
                body.put("charging", charging);
                body.put("call_state", callState);
            } catch (Exception ignored) {}

            String phoneResp = null;
            for (String candidate : new String[]{activeBaseUrl, BASE_URLS[0], BASE_URLS[1], BASE_URLS[2]}) {
                try {
                    phoneResp = httpPost(candidate + "/api/phone", body.toString());
                    if (phoneResp != null) {
                        activeBaseUrl = candidate;
                        break;
                    }
                } catch (Exception ignored) {}
            }
            if (phoneResp != null) {
                try {
                    JSONObject json = new JSONObject(phoneResp);
                    boolean shouldRing = json.optBoolean("ring", false);
                    String openUrl = json.optString("open_url", "");
                    handler.post(() -> {
                        if (shouldRing) startRing();
                        else stopRing();
                        if (!openUrl.isEmpty()) {
                            try {
                                Intent i = new Intent(Intent.ACTION_VIEW, Uri.parse(openUrl));
                                i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                                startActivity(i);
                            } catch (Exception ignored) {}
                        }
                    });
                } catch (Exception ignored) {}
            }

            try {
                String statusResp = httpGet(activeBaseUrl + "/api/status");
                if (statusResp != null) {
                    JSONObject st = new JSONObject(statusResp);
                    JSONObject media = st.optJSONObject("media");
                    JSONObject audio = st.optJSONObject("audio");
                    handler.post(() -> updateMediaNotification(media, audio));
                }
            } catch (Exception ignored) {}
        }).start();
    }

    private void updateMediaNotification(JSONObject media, JSONObject audio) {
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        if (nm == null || media == null) return;

        String status = media.optString("status", "Stopped");
        String title = media.optString("title", "Ничего не играет");
        String artist = media.optString("artist", "");
        int vol = audio != null ? audio.optInt("volume", 40) : 40;
        if (volumeProvider != null) {
            volumeProvider.setCurrentVolume(Math.max(0, Math.min(100, vol)));
        }

        if ("Stopped".equalsIgnoreCase(status) || "Ничего не играет".equals(title)) {
            if (!lastMediaKey.isEmpty()) {
                lastMediaKey = "";
                mediaSession.setActive(false);
                nm.cancel(3);
            }
            return;
        }

        boolean playing = "Playing".equalsIgnoreCase(status);
        String key = status + "|" + title + "|" + artist;
        if (key.equals(lastMediaKey)) return;
        lastMediaKey = key;

        mediaSession.setMetadata(new MediaMetadata.Builder()
            .putString(MediaMetadata.METADATA_KEY_TITLE, title)
            .putString(MediaMetadata.METADATA_KEY_ARTIST, artist.isEmpty() ? "ПК (Niri)" : artist)
            .build());

        long actions = PlaybackState.ACTION_PLAY | PlaybackState.ACTION_PAUSE
            | PlaybackState.ACTION_PLAY_PAUSE | PlaybackState.ACTION_SKIP_TO_NEXT | PlaybackState.ACTION_SKIP_TO_PREVIOUS;
        mediaSession.setPlaybackState(new PlaybackState.Builder()
            .setActions(actions)
            .setState(playing ? PlaybackState.STATE_PLAYING : PlaybackState.STATE_PAUSED, 0, 1.0f)
            .build());
        mediaSession.setActive(true);

        PendingIntent prevPi = servicePi(ACTION_MEDIA_PREV, 10);
        PendingIntent togglePi = servicePi(ACTION_MEDIA_TOGGLE, 11);
        PendingIntent nextPi = servicePi(ACTION_MEDIA_NEXT, 12);

        Notification.Builder b = Build.VERSION.SDK_INT >= 26
            ? new Notification.Builder(this, MEDIA_CHANNEL_ID)
            : new Notification.Builder(this);

        Notification notif = b
            .setContentTitle(title)
            .setContentText(artist.isEmpty() ? "ПК (Niri)" : artist)
            .setSmallIcon(android.R.drawable.ic_media_play)
            .addAction(new Notification.Action.Builder(android.R.drawable.ic_media_previous, "Назад", prevPi).build())
            .addAction(new Notification.Action.Builder(
                playing ? android.R.drawable.ic_media_pause : android.R.drawable.ic_media_play,
                playing ? "Пауза" : "Играть", togglePi).build())
            .addAction(new Notification.Action.Builder(android.R.drawable.ic_media_next, "Вперёд", nextPi).build())
            .setStyle(new Notification.MediaStyle()
                .setMediaSession(mediaSession.getSessionToken())
                .setShowActionsInCompactView(0, 1, 2))
            .setOngoing(playing)
            .build();

        nm.notify(3, notif);
    }

    private PendingIntent servicePi(String action, int code) {
        Intent i = new Intent(this, ConnectService.class);
        i.setAction(action);
        return PendingIntent.getService(this, code, i, PendingIntent.FLAG_IMMUTABLE);
    }

    private String getToken() {
        return getSharedPreferences("niri_connect", MODE_PRIVATE).getString("token", "");
    }

    private String httpGet(String urlStr) throws Exception {
        HttpURLConnection conn = (HttpURLConnection) new URL(urlStr).openConnection();
        conn.setConnectTimeout(1500);
        conn.setReadTimeout(1500);
        String tok = getToken();
        if (!tok.isEmpty()) conn.setRequestProperty("X-Token", tok);
        if (conn.getResponseCode() != 200) return null;
        BufferedReader br = new BufferedReader(new InputStreamReader(conn.getInputStream()));
        StringBuilder sb = new StringBuilder();
        String line;
        while ((line = br.readLine()) != null) sb.append(line);
        return sb.toString();
    }

    private String httpPost(String urlStr, String jsonBody) throws Exception {
        HttpURLConnection conn = (HttpURLConnection) new URL(urlStr).openConnection();
        conn.setRequestMethod("POST");
        conn.setConnectTimeout(1500);
        conn.setReadTimeout(1500);
        conn.setDoOutput(true);
        conn.setRequestProperty("Content-Type", "application/json");
        String tok = getToken();
        if (!tok.isEmpty()) conn.setRequestProperty("X-Token", tok);
        try (OutputStream os = conn.getOutputStream()) {
            os.write(jsonBody.getBytes("UTF-8"));
        }
        if (conn.getResponseCode() != 200) return null;
        BufferedReader br = new BufferedReader(new InputStreamReader(conn.getInputStream()));
        StringBuilder sb = new StringBuilder();
        String line;
        while ((line = br.readLine()) != null) sb.append(line);
        return sb.toString();
    }

    private void startRing() {
        if (activeRingtone != null && activeRingtone.isPlaying()) return;
        try {
            Uri uri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE);
            activeRingtone = RingtoneManager.getRingtone(this, uri);
            if (activeRingtone != null) {
                activeRingtone.setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM).build());
                activeRingtone.play();
            }
            Vibrator vib = (Vibrator) getSystemService(VIBRATOR_SERVICE);
            if (vib != null) vib.vibrate(1500);

            PendingIntent stopPi = servicePi(ACTION_STOP_RING, 1);
            NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
            if (nm != null) {
                Notification.Builder b = Build.VERSION.SDK_INT >= 26
                    ? new Notification.Builder(this, RING_CHANNEL_ID)
                    : new Notification.Builder(this);
                nm.notify(2, b.setContentTitle("Поиск телефона")
                    .setContentText("Нажмите, чтобы остановить звонок")
                    .setSmallIcon(android.R.drawable.ic_lock_idle_alarm)
                    .setContentIntent(stopPi)
                    .setAutoCancel(true)
                    .build());
            }
        } catch (Exception ignored) {}
    }

    private void stopRing() {
        if (activeRingtone != null && activeRingtone.isPlaying()) {
            activeRingtone.stop();
        }
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        if (nm != null) nm.cancel(2);
    }
}
