package com.luna.companion;

import android.Manifest;
import android.app.Activity;
import android.app.admin.DevicePolicyManager;
import android.content.BroadcastReceiver;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.util.Log;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import androidx.core.content.FileProvider;

import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/**
 * The start screen: a terminal-style boot check, then a CONNECT button that opens
 * the Luna server's web UI ({@link LunaWebActivity}).
 *
 * Boot check: find the Luna key (USB stick) and its server URL, check the Tailscale
 * tunnel, then ask the server's /api/remote/hello whether this device is let in.
 * Tailscale missing or off: the button installs it from the key (luna/apps/tailscale*.apk)
 * or opens it.
 *
 * Luna device (the app is device owner): this is the phone's only home screen, the
 * phone is locked to Luna, and pulling the key closes Luna and returns here.
 *
 * Setup commands (accepted only while USB debugging is on):
 *   adb shell am start -n com.luna.companion/.KeyGateActivity --ez hideApps true
 *   adb shell am start -n com.luna.companion/.KeyGateActivity --ez showApps true
 *   adb shell am start -n com.luna.companion/.KeyGateActivity --ez unpair true
 */
public class KeyGateActivity extends Activity {

    private static final String TAG = "LunaKey";
    private static final String HOME_ALIAS = "com.luna.companion.LunaHome";
    private static final String TAILSCALE = "com.tailscale.ipn";
    private static final String HIDDEN_APPS = "hidden_apps";
    private static final long KEY_POLL_MS = 1000;

    private static final int GREEN = Color.parseColor("#00ff66");
    private static final int DIM = Color.parseColor("#1f7a45");
    private static final int RED = Color.parseColor("#ff3b5c");
    private static final int AMBER = Color.parseColor("#ffb000");

    private enum Action { NONE, CONNECT, START_TAILSCALE, INSTALL_TAILSCALE, OPEN_OTG, RETRY }

    private final Handler handler = new Handler(Looper.getMainLooper());
    private TextView log;
    private TextView button;
    private ScrollView scroll;

    private boolean resumed;
    private boolean booting;
    private String bootedKeyRoot;   // key the last boot ran with; a change re-runs the boot
    private Action action = Action.NONE;
    private String serverUrl;
    private File tailscaleApk;
    private boolean cursorOn;

    // Live log state
    private long t0;                    // boot start, for the timestamps
    private volatile String step;       // what the boot thread is doing right now
    private volatile long stepSince;
    private long waitingSince;          // while waiting for the key
    private String lastUsbState;        // logged when it changes
    private long lastHeartbeat;

    private final Runnable keyPoll = new Runnable() {
        @Override public void run() {
            if (!resumed) return;
            if (!booting) {
                LunaKey.Result r = LunaKey.check(KeyGateActivity.this);
                String root = r.root == null ? null : r.root.getPath();
                if (!same(root, bootedKeyRoot)) { boot(); }
                else if (action == Action.NONE || action == Action.OPEN_OTG) { logWaiting(); }
            }
            handler.postDelayed(this, KEY_POLL_MS);
        }
    };

    /** While waiting for the key: log USB changes at once, otherwise a heartbeat every 10s. */
    private void logWaiting() {
        String usb = usbState();
        long now = System.currentTimeMillis();
        if (!usb.equals(lastUsbState)) {
            lastUsbState = usb;
            lastHeartbeat = now;
            line("[ .. ] usb        " + usb, AMBER);
            if (usbDeviceCount() == 0) {
                line("       no usb device: is OTG on and the stick pushed in?", DIM);
                if (action != Action.OPEN_OTG) { action = Action.OPEN_OTG; renderButton(); }
            } else {
                if (action == Action.OPEN_OTG) { action = Action.NONE; renderButton(); }
                if (removableVolumes().isEmpty()) {
                    line("       usb device seen but not mounted yet (or not FAT32/exFAT)", DIM);
                } else {
                    line("       stick mounted, no luna/key on it", DIM);
                }
            }
        } else if (now - lastHeartbeat >= 10_000) {
            lastHeartbeat = now;
            line("[ .. ] waiting    " + ((now - waitingSince) / 1000) + "s  " + usb, DIM);
        }
    }

    /** Watchdog: says which step is slow instead of sitting on "booting". */
    private final Runnable watchdog = new Runnable() {
        @Override public void run() {
            if (!resumed || !booting) return;
            String st = step;
            long secs = (System.currentTimeMillis() - stepSince) / 1000;
            if (st != null && secs >= 4) line("[wait] " + st + "  still running (" + secs + "s)", AMBER);
            handler.postDelayed(this, 4000);
        }
    };

    private int usbDeviceCount() {
        android.hardware.usb.UsbManager um = (android.hardware.usb.UsbManager) getSystemService(Context.USB_SERVICE);
        return um == null ? 0 : um.getDeviceList().size();
    }

    /** Mounted volumes under /storage other than internal storage. */
    private static List<String> removableVolumes() {
        List<String> out = new java.util.ArrayList<>();
        File[] dirs = new File("/storage").listFiles();
        if (dirs != null) for (File d : dirs) {
            String n = d.getName();
            if (!n.equals("emulated") && !n.equals("self")) out.add(n);
        }
        return out;
    }

    private String usbState() {
        int devices = usbDeviceCount();
        List<String> vols = removableVolumes();
        return "devices:" + devices + "  volumes:" + (vols.isEmpty() ? "none" : String.join(",", vols));
    }

    private final Runnable blink = new Runnable() {
        @Override public void run() {
            if (!resumed) return;
            cursorOn = !cursorOn;
            renderButton();
            handler.postDelayed(this, 530);
        }
    };

    private final BroadcastReceiver mediaReceiver = new BroadcastReceiver() {
        @Override public void onReceive(Context c, Intent i) {
            if (resumed && !booting) boot();
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        // A normal phone that was never paired with a Luna key, and has none plugged in, is just the
        // Luna app: open it straight away (it asks for the server address itself).
        if (!isDeviceOwner() && !LunaKey.isPaired(this) && LunaKey.check(this).state == LunaKey.State.NO_KEY) {
            startActivity(new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            finish();
            return;
        }
        // A Luna device stays awake while Luna is on screen.
        getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        if (isDeviceOwner()) provision();
        buildUi();
        handleAdminCommand(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (isDeviceOwner()) handleAdminCommand(intent);
    }

    @Override
    protected void onResume() {
        super.onResume();
        resumed = true;
        if (isDeviceOwner()) enterLockTask(this);
        hideSystemUi();

        IntentFilter f = new IntentFilter();
        f.addAction(Intent.ACTION_MEDIA_MOUNTED);
        f.addAction(Intent.ACTION_MEDIA_UNMOUNTED);
        f.addAction(Intent.ACTION_MEDIA_REMOVED);
        f.addAction(Intent.ACTION_MEDIA_BAD_REMOVAL);
        f.addAction(Intent.ACTION_MEDIA_EJECT);
        f.addDataScheme("file");
        registerReceiver(mediaReceiver, f);

        // Normal install: ask once to read the Luna key (a device owner grants this itself).
        if (checkSelfPermission(Manifest.permission.READ_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.READ_EXTERNAL_STORAGE}, 1);
        }
        boot();
        handler.postDelayed(keyPoll, KEY_POLL_MS);
        handler.post(blink);
    }

    @Override
    protected void onPause() {
        super.onPause();
        resumed = false;
        handler.removeCallbacksAndMessages(null);
        try { unregisterReceiver(mediaReceiver); } catch (IllegalArgumentException ignored) {}
    }

    @Override
    public void onBackPressed() {
        if (!isDeviceOwner()) super.onBackPressed();
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] results) {
        if (results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED && resumed) {
            booting = false;
            boot();
        }
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) hideSystemUi();
    }

    // ── Boot check ────────────────────────────────────────────────────────────

    private void boot() {
        if (booting) return;
        booting = true;
        action = Action.NONE;
        t0 = System.currentTimeMillis();
        lastUsbState = null;
        log.setText("", TextView.BufferType.EDITABLE);
        renderButton();
        handler.postDelayed(watchdog, 4000);
        final boolean owner = isDeviceOwner();

        new Thread(() -> {
          try {
            line("LUNA//OS  boot sequence", GREEN);
            line("device     " + android.os.Build.MODEL.toLowerCase() + "  android " + android.os.Build.VERSION.RELEASE
                    + (owner ? "  [locked]" : ""), DIM);
            pause(150);

            // 0. Can we read USB storage at all?
            boolean canRead = checkSelfPermission(Manifest.permission.READ_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED;
            line(canRead ? "[ ok ] storage    read access granted" : "[fail] storage    no read access: tap allow", canRead ? GREEN : RED);

            // 1. Key
            begin("usb scan");
            String usb = usbState();
            lastUsbState = usb;
            line("[ .. ] usb        " + usb, DIM);
            begin("key check");
            LunaKey.Result key = LunaKey.check(this);
            bootedKeyRoot = key.root == null ? null : key.root.getPath();
            String url = null;
            if (key.state == LunaKey.State.OK) {
                line("[ ok ] luna key   " + key.root.getName(), GREEN);
                try {
                    url = LunaKey.readServerUrl(this, key.root);
                } catch (Exception e) {
                    line("[fail] config     " + e.getMessage(), RED);
                    finishBoot(Action.RETRY);
                    return;
                }
                tailscaleApk = LunaKey.findApk(key.root, "tailscale");
            } else if (key.state == LunaKey.State.WRONG_KEY) {
                line("[fail] luna key   " + key.message.toLowerCase(), RED);
                finishBoot(Action.NONE);
                return;
            } else if (!owner && LunaKey.lastServerUrl(this) != null) {
                url = LunaKey.lastServerUrl(this);
                line("[ -- ] luna key   not inserted, using last server", AMBER);
                tailscaleApk = null;
            } else {
                line("[ .. ] luna key   insert your luna key", AMBER);
                if (!LunaKey.isPaired(this)) line("       the first key inserted pairs with this device", DIM);
                if (usbDeviceCount() == 0) {
                    line("       no usb device: is OTG on and the stick pushed in?", DIM);
                    waitingSince = System.currentTimeMillis();
                    lastHeartbeat = waitingSince;
                    finishBoot(Action.OPEN_OTG);
                } else {
                    line("       usb device seen, no luna/key on it", DIM);
                    waitingSince = System.currentTimeMillis();
                    lastHeartbeat = waitingSince;
                    finishBoot(Action.NONE);
                }
                return;
            }
            serverUrl = url;
            line("[ ok ] server     " + Uri.parse(url).getHost(), GREEN);
            pause(200);

            // 2. Tailscale (only for tailnet addresses)
            String host = Uri.parse(url).getHost();
            boolean tailnet = host != null && (host.endsWith(".ts.net") || host.startsWith("100."));
            if (tailnet) {
                begin("tailscale check");
                if (!isInstalled(TAILSCALE)) {
                    line("[fail] tailscale  not installed", RED);
                    if (tailscaleApk != null) {
                        line("       installer found on the key", DIM);
                        finishBoot(Action.INSTALL_TAILSCALE);
                    } else {
                        line("       put tailscale.apk in luna/apps on the key", DIM);
                        finishBoot(Action.RETRY);
                    }
                    return;
                }
                if (!vpnUp()) {
                    line("[fail] tailscale  tunnel down", RED);
                    finishBoot(Action.START_TAILSCALE);
                    return;
                }
                line("[ ok ] tailscale  tunnel up", GREEN);
            }
            pause(200);

            // 3. Server handshake
            begin("handshake");
            line("[ .. ] handshake  " + url.replaceFirst("^https?://", ""), DIM);
            String err = hello(url);
            if (err != null) {
                line("[fail] handshake  " + err, RED);
                finishBoot(Action.RETRY);
                return;
            }
            line("[ ok ] handshake  authorized", GREEN);
            line("", GREEN);
            line("ready.", GREEN);
            finishBoot(Action.CONNECT);
          } catch (Throwable t) {
            Log.e(TAG, "boot failed", t);
            line("[fail] boot       " + (step == null ? "" : step + ": ") + t, RED);
            finishBoot(Action.RETRY);
          }
        }).start();
    }

    /** null if the server answers and lets this device in; otherwise a short reason. */
    private static String hello(String base) {
        HttpURLConnection c = null;
        try {
            c = (HttpURLConnection) new URL(base + "/api/remote/hello").openConnection();
            c.setConnectTimeout(6000);
            c.setReadTimeout(6000);
            int code = c.getResponseCode();
            if (code != 200) return "server returned " + code;
            StringBuilder sb = new StringBuilder();
            try (InputStream in = c.getInputStream()) {
                byte[] buf = new byte[2048];
                int n;
                while ((n = in.read(buf)) > 0 && sb.length() < 8192) sb.append(new String(buf, 0, n, StandardCharsets.UTF_8));
            }
            JSONObject j = new JSONObject(sb.toString());
            if (!j.optBoolean("luna")) return "not a luna server";
            if (!j.optBoolean("authorized")) return "not authorized (different tailscale account?)";
            return null;
        } catch (java.net.UnknownHostException e) {
            return "can't resolve host";
        } catch (java.net.SocketTimeoutException e) {
            return "timed out";
        } catch (Exception e) {
            return e.getClass().getSimpleName().toLowerCase();
        } finally {
            if (c != null) c.disconnect();
        }
    }

    private boolean vpnUp() {
        try {
            ConnectivityManager cm = (ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE);
            for (Network n : cm.getAllNetworks()) {
                NetworkCapabilities nc = cm.getNetworkCapabilities(n);
                if (nc != null && nc.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) return true;
            }
            return false;
        } catch (Exception e) {
            // Can't tell: let the handshake decide.
            line("[warn] tailscale  can't read network state: " + e.getClass().getSimpleName(), AMBER);
            return true;
        }
    }

    private void begin(String what) {
        step = what;
        stepSince = System.currentTimeMillis();
    }

    private void finishBoot(Action a) {
        step = null;
        line("       done in " + String.format(java.util.Locale.US, "%.2fs", (System.currentTimeMillis() - t0) / 1000f), DIM);
        runOnUiThread(() -> {
            booting = false;
            action = a;
            renderButton();
        });
    }

    private void onButton() {
        switch (action) {
            case CONNECT:
                startActivity(new Intent(this, LunaWebActivity.class)
                        .putExtra(LunaWebActivity.EXTRA_URL, serverUrl));
                break;
            case START_TAILSCALE:
                Intent ts = getPackageManager().getLaunchIntentForPackage(TAILSCALE);
                if (ts != null) startActivity(ts);
                break;
            case INSTALL_TAILSCALE:
                installFromKey(tailscaleApk);
                break;
            case OPEN_OTG:
                line("[ .. ] otg        opening settings: additional settings > otg connection", AMBER);
                if (isDeviceOwner()) { try { stopLockTask(); } catch (Exception ignored) {} }
                try { startActivity(new Intent(Settings.ACTION_SETTINGS)); }
                catch (Exception e) { line("[fail] otg        can't open settings", RED); }
                break;
            case RETRY:
                boot();
                break;
            default:
        }
    }

    /** Copies an APK off the key and hands it to the system installer. */
    private void installFromKey(File apk) {
        if (apk == null) return;
        line("[ .. ] installing " + apk.getName(), DIM);
        new Thread(() -> {
            try {
                File out = new File(getCacheDir(), "install.apk");
                try (InputStream in = new FileInputStream(apk); OutputStream os = new FileOutputStream(out)) {
                    byte[] buf = new byte[64 * 1024];
                    int n;
                    while ((n = in.read(buf)) > 0) os.write(buf, 0, n);
                }
                Uri uri = FileProvider.getUriForFile(this, getPackageName() + ".fileprovider", out);
                runOnUiThread(() -> startActivity(new Intent(Intent.ACTION_INSTALL_PACKAGE)
                        .setData(uri)
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)));
            } catch (Exception e) {
                line("[fail] install    " + e.getMessage(), RED);
            }
        }).start();
    }

    // ── Device owner setup ────────────────────────────────────────────────────

    private DevicePolicyManager dpm() {
        return (DevicePolicyManager) getSystemService(Context.DEVICE_POLICY_SERVICE);
    }

    private boolean isDeviceOwner() {
        return dpm().isDeviceOwnerApp(getPackageName());
    }

    static void enterLockTask(Activity a) {
        DevicePolicyManager dpm = (DevicePolicyManager) a.getSystemService(Context.DEVICE_POLICY_SERVICE);
        if (dpm.isDeviceOwnerApp(a.getPackageName()) && dpm.isLockTaskPermitted(a.getPackageName())) {
            try { a.startLockTask(); } catch (Exception e) { Log.w(TAG, "startLockTask failed", e); }
        }
    }

    /** Idempotent: safe to run on every start. */
    private void provision() {
        DevicePolicyManager dpm = dpm();
        ComponentName admin = LunaKey.admin(this);
        try {
            // Tailscale is allowed alongside Luna so its sign-in and VPN prompt can show.
            dpm.setLockTaskPackages(admin, new String[]{getPackageName(), TAILSCALE});

            dpm.setPermissionGrantState(admin, getPackageName(), Manifest.permission.READ_EXTERNAL_STORAGE,
                    DevicePolicyManager.PERMISSION_GRANT_STATE_GRANTED);
            dpm.setPermissionGrantState(admin, getPackageName(), Manifest.permission.RECORD_AUDIO,
                    DevicePolicyManager.PERMISSION_GRANT_STATE_GRANTED);

            getPackageManager().setComponentEnabledSetting(
                    new ComponentName(getPackageName(), HOME_ALIAS),
                    PackageManager.COMPONENT_ENABLED_STATE_ENABLED, PackageManager.DONT_KILL_APP);
            IntentFilter home = new IntentFilter(Intent.ACTION_MAIN);
            home.addCategory(Intent.CATEGORY_HOME);
            home.addCategory(Intent.CATEGORY_DEFAULT);
            dpm.addPersistentPreferredActivity(admin, home,
                    new ComponentName(getPackageName(), HOME_ALIAS));

            dpm.setStatusBarDisabled(admin, true);
            dpm.setKeyguardDisabled(admin, true);

            if (isInstalled(TAILSCALE)) {
                try { dpm.setAlwaysOnVpnPackage(admin, TAILSCALE, false); }
                catch (Exception e) { Log.w(TAG, "always-on VPN not set", e); }
            }
        } catch (Exception e) {
            Log.w(TAG, "provisioning step failed", e);
        }
    }

    private void handleAdminCommand(Intent intent) {
        if (intent == null || !isDeviceOwner()) return;
        boolean hide = intent.getBooleanExtra("hideApps", false);
        boolean showApps = intent.getBooleanExtra("showApps", false);
        boolean unpair = intent.getBooleanExtra("unpair", false);
        if (!hide && !showApps && !unpair) return;

        // Only from a computer over USB debugging, never from the phone itself.
        if (Settings.Global.getInt(getContentResolver(), Settings.Global.ADB_ENABLED, 0) != 1) {
            Log.w(TAG, "admin command ignored: USB debugging is off");
            return;
        }
        if (unpair) { LunaKey.unpair(this); Log.i(TAG, "unpaired"); }
        if (hide) Log.i(TAG, "hid " + hideOtherApps() + " apps");
        if (showApps) Log.i(TAG, "restored " + showHiddenApps() + " apps");
    }

    /** Hides every other app with a launcher icon. Reversible with showApps. */
    private int hideOtherApps() {
        DevicePolicyManager dpm = dpm();
        ComponentName admin = LunaKey.admin(this);
        Intent launcher = new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER);
        List<ResolveInfo> apps = getPackageManager().queryIntentActivities(launcher, 0);

        SharedPreferences prefs = getSharedPreferences("LunaDevice", MODE_PRIVATE);
        Set<String> hidden = new HashSet<>(prefs.getStringSet(HIDDEN_APPS, new HashSet<>()));
        int n = 0;
        for (ResolveInfo ri : apps) {
            String pkg = ri.activityInfo.packageName;
            if (pkg.equals(getPackageName()) || pkg.equals(TAILSCALE)) continue;
            try {
                if (dpm.setApplicationHidden(admin, pkg, true)) { hidden.add(pkg); n++; }
            } catch (Exception e) {
                Log.w(TAG, "could not hide " + pkg, e);
            }
        }
        prefs.edit().putStringSet(HIDDEN_APPS, hidden).commit();
        return n;
    }

    private int showHiddenApps() {
        DevicePolicyManager dpm = dpm();
        ComponentName admin = LunaKey.admin(this);
        SharedPreferences prefs = getSharedPreferences("LunaDevice", MODE_PRIVATE);
        int n = 0;
        for (String pkg : prefs.getStringSet(HIDDEN_APPS, new HashSet<>())) {
            try { if (dpm.setApplicationHidden(admin, pkg, false)) n++; } catch (Exception ignored) {}
        }
        prefs.edit().remove(HIDDEN_APPS).commit();
        return n;
    }

    private boolean isInstalled(String pkg) {
        try { getPackageManager().getPackageInfo(pkg, 0); return true; }
        catch (PackageManager.NameNotFoundException e) { return false; }
    }

    // ── UI ────────────────────────────────────────────────────────────────────

    private int dp(float v) {
        return (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, getResources().getDisplayMetrics());
    }

    private void buildUi() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.BLACK);
        root.setPadding(dp(14), dp(36), dp(14), dp(24));

        scroll = new ScrollView(this);
        log = new TextView(this);
        log.setTypeface(Typeface.MONOSPACE);
        log.setTextSize(10.5f);
        log.setLineSpacing(dp(3), 1f);
        log.setTextColor(GREEN);
        log.setText("", TextView.BufferType.EDITABLE);
        scroll.addView(log);
        root.addView(scroll, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f));

        button = new TextView(this);
        button.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
        button.setTextSize(18);
        button.setGravity(Gravity.CENTER);
        button.setLetterSpacing(0.2f);
        button.setPadding(0, dp(16), 0, dp(16));
        button.setOnClickListener(v -> onButton());
        root.addView(button, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT));

        setContentView(root);
    }

    private void renderButton() {
        if (button == null) return;
        String label;
        int color;
        switch (action) {
            case CONNECT:           label = "[ CONNECT ]"; color = GREEN; break;
            case START_TAILSCALE:   label = "[ START TAILSCALE ]"; color = AMBER; break;
            case INSTALL_TAILSCALE: label = "[ INSTALL TAILSCALE ]"; color = AMBER; break;
            case OPEN_OTG:          label = "[ OPEN OTG SETTINGS ]"; color = AMBER; break;
            case RETRY:             label = "[ RETRY ]"; color = RED; break;
            default:                label = booting ? "booting" : "waiting for key"; color = DIM;
        }
        boolean live = action != Action.NONE;
        button.setText(live ? label : label + (cursorOn ? " _" : "  "));
        button.setTextColor(color);
        button.setEnabled(live);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(live ? Color.argb(24, Color.red(color), Color.green(color), Color.blue(color)) : Color.BLACK);
        bg.setStroke(dp(1), live ? color : Color.BLACK);
        button.setBackground(bg);
    }

    /** Appends a log line from any thread. */
    private void line(String raw, int color) {
        float secs = t0 == 0 ? 0 : (System.currentTimeMillis() - t0) / 1000f;
        String text = raw.isEmpty() ? raw : String.format(java.util.Locale.US, "%5.2f ", secs) + raw;
        Log.i(TAG, raw);
        runOnUiThread(() -> {
            int start = log.getText().length();
            log.append(text + "\n");
            android.text.Spannable sp = (android.text.Spannable) log.getText();
            sp.setSpan(new android.text.style.ForegroundColorSpan(color), start, start + text.length(),
                    android.text.Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
            scroll.post(() -> scroll.fullScroll(View.FOCUS_DOWN));
        });
    }

    private static void pause(long ms) {
        try { Thread.sleep(ms); } catch (InterruptedException ignored) {}
    }

    private static boolean same(String a, String b) {
        return a == null ? b == null : a.equals(b);
    }

    private void hideSystemUi() {
        getWindow().getDecorView().setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                | View.SYSTEM_UI_FLAG_FULLSCREEN
                | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN);
    }
}
