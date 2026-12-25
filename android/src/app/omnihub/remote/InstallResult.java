package app.omnihub.remote;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInstaller;

/** Android reports here how an installation went, or that the person has to confirm it. */
public class InstallResult extends BroadcastReceiver {
    @Override
    public void onReceive(Context c, Intent i) {
        int status = i.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
        if (i.getBooleanExtra("quiet", false)) {
            if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) try { c.getPackageManager().getPackageInstaller().abandonSession(i.getIntExtra(PackageInstaller.EXTRA_SESSION_ID, -1)); } catch (SecurityException | IllegalArgumentException e) { /* already gone */ }
            return;
        }
        if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            Intent ask = i.getParcelableExtra(Intent.EXTRA_INTENT);
            if (ask != null) c.startActivity(ask.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            return;
        }
        OmniActivity.installed(i.getStringExtra("app"), i.getStringExtra(PackageInstaller.EXTRA_PACKAGE_NAME), status, i.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE));
    }
}
