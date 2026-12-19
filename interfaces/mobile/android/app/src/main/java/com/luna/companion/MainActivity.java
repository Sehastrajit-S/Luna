package com.luna.companion;

import android.app.admin.DevicePolicyManager;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.os.Handler;
import android.os.Looper;

import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {

    static final String EXTRA_FROM_KEY = "fromLunaKey";
    private static final long POLL_MS = 1500;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private boolean watching;

    private final Runnable poll = new Runnable() {
        @Override public void run() {
            if (!watching) return;
            verifyKey();
            handler.postDelayed(this, POLL_MS);
        }
    };

    private final BroadcastReceiver mediaReceiver = new BroadcastReceiver() {
        @Override public void onReceive(Context c, Intent i) {
            if (watching) verifyKey();
        }
    };

    /** Luna device mode is on when the app is device owner (see KeyGateActivity). */
    private boolean isLunaDevice() {
        DevicePolicyManager dpm = (DevicePolicyManager) getSystemService(Context.DEVICE_POLICY_SERVICE);
        return dpm.isDeviceOwnerApp(getPackageName());
    }

    @Override
    public void onResume() {
        super.onResume();
        if (!isLunaDevice()) return;
        KeyGateActivity.enterLockTask(this);
        watching = true;

        IntentFilter f = new IntentFilter();
        f.addAction(Intent.ACTION_MEDIA_UNMOUNTED);
        f.addAction(Intent.ACTION_MEDIA_REMOVED);
        f.addAction(Intent.ACTION_MEDIA_BAD_REMOVAL);
        f.addAction(Intent.ACTION_MEDIA_EJECT);
        f.addDataScheme("file");
        registerReceiver(mediaReceiver, f);
        handler.post(poll);
    }

    @Override
    public void onPause() {
        super.onPause();
        if (!watching) return;
        watching = false;
        handler.removeCallbacks(poll);
        try { unregisterReceiver(mediaReceiver); } catch (IllegalArgumentException ignored) {}
    }

    /** Key pulled (or swapped): forget the session and fall back to the key screen. */
    private void verifyKey() {
        if (LunaKey.check(this).state == LunaKey.State.OK) return;
        watching = false;
        handler.removeCallbacks(poll);
        LunaKey.clearSession(this);
        startActivity(new Intent(this, KeyGateActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP));
        finish();
    }
}
