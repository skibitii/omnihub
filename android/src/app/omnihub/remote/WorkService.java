package app.omnihub.remote;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;
import app.omnihub.shell.R;

/** Keeps OmniHub alive while agents work and the person looks at something else. */
public class WorkService extends Service {
    @Override
    public int onStartCommand(Intent intent, int flags, int id) {
        NotificationManager m = getSystemService(NotificationManager.class);
        m.createNotificationChannel(new NotificationChannel("work", "Work in progress", NotificationManager.IMPORTANCE_LOW));
        Notification n = new Notification.Builder(this, "work").setContentTitle("OmniHub is working on it").setContentText("Tap to look").setSmallIcon(R.drawable.icon_small).setOngoing(true)
            .setContentIntent(PendingIntent.getActivity(this, 0, new Intent(this, OmniActivity.class), PendingIntent.FLAG_IMMUTABLE)).build();
        if (Build.VERSION.SDK_INT >= 29) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC); else startForeground(1, n);
        return START_NOT_STICKY;
    }

    @Override public void onTimeout(int id, int type) { stopSelf(); }
    @Override public IBinder onBind(Intent intent) { return null; }
}
