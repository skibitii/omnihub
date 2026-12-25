package app.omnihub.remote;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.os.Build;
import android.util.Log;
import app.omnihub.shell.R;
import java.io.File;
import java.io.IOException;

/**
 * Android closes an app to update it. After the Update button it should come back by itself.
 * A new version that was fetched quietly is put in place some minutes after the person has left OmniHub.
 */
public class Updated extends BroadcastReceiver {
    private static SharedPreferences prefs(Context c) { return c.getSharedPreferences("update", Context.MODE_PRIVATE); }
    static void begins(Context c) { prefs(c).edit().putLong("at", System.currentTimeMillis()).commit(); } // written at once, because the app ends now
    static boolean fresh(Context c) { return System.currentTimeMillis() - prefs(c).getLong("at", 0) < 5 * 60_000; }
    static void over(Context c) {
        if (prefs(c).getLong("at", 0) == 0) return;
        prefs(c).edit().clear().apply();
        c.getSystemService(NotificationManager.class).cancel(2);
    }

    private static final String LATER = "app.omnihub.LATER";
    private static final long WAIT = 5 * 60_000; // they may only be signing in with the browser
    static File file(Context c) { return new File(c.getCacheDir(), "later.apk"); }
    /** Android lets an app update itself without asking since version 12, once the person has allowed it to install. */
    static boolean can(Context c) { return Build.VERSION.SDK_INT >= 31 && c.getPackageManager().canRequestPackageInstalls(); }
    static void plan(Context c, boolean on) {
        AlarmManager m = c.getSystemService(AlarmManager.class);
        PendingIntent p = PendingIntent.getBroadcast(c, 3, new Intent(c, Updated.class).setAction(LATER), PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        if (on && file(c).exists() && can(c)) m.set(AlarmManager.RTC, System.currentTimeMillis() + WAIT, p); else m.cancel(p);
    }
    private static void now(Context c) {
        File f = file(c);
        if (!f.exists() || !can(c) || OmniActivity.inUse()) return;
        try {
            PackageInfo is = c.getPackageManager().getPackageInfo(c.getPackageName(), 0), next = c.getPackageManager().getPackageArchiveInfo(f.getPath(), 0);
            if (next == null || !c.getPackageName().equals(next.packageName) || next.getLongVersionCode() <= is.getLongVersionCode()) { f.delete(); return; }
            OmniActivity.put(c, f, "OmniHub", true); // Android itself refuses it when it was not signed with the same key
        } catch (IOException | PackageManager.NameNotFoundException | SecurityException e) { Log.w("OmniHub", "update", e); }
    }

    /** The helper may open the app right away. Without it Android only allows a message to tap on. */
    @Override
    public void onReceive(Context c, Intent i) {
        if (LATER.equals(i.getAction())) {
            PendingResult r = goAsync();
            new Thread(() -> { try { now(c); } finally { r.finish(); } }).start();
            return;
        }
        if (Intent.ACTION_MY_PACKAGE_REPLACED.equals(i.getAction())) file(c).delete();
        if (!Intent.ACTION_MY_PACKAGE_REPLACED.equals(i.getAction()) || !fresh(c)) return;
        NotificationManager m = c.getSystemService(NotificationManager.class);
        m.createNotificationChannel(new NotificationChannel("update", "Updates", NotificationManager.IMPORTANCE_HIGH));
        m.notify(2, new Notification.Builder(c, "update").setContentTitle("OmniHub is up to date").setContentText("Tap to open the new version").setSmallIcon(R.drawable.icon_small).setAutoCancel(true)
            .setContentIntent(PendingIntent.getActivity(c, 2, new Intent(c, OmniActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE)).build());
    }
}
