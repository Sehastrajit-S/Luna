package com.luna.companion;

import android.content.ComponentName;
import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

/**
 * Luna key: a USB stick that turns this phone into a Luna device.
 *
 * The stick holds {@code luna/key} (a random secret) and {@code luna/config.json}
 * ({@code {"serverUrl": "...", "token": "..."}}). The phone stores only the
 * SHA-256 of the key it was paired with; the first key inserted on an unpaired
 * phone pairs it. While a matching key is mounted, Luna runs; when it's pulled,
 * Luna closes and the phone shows the key screen again.
 */
final class LunaKey {

    static final String KEY_PATH = "luna/key";
    static final String CONFIG_PATH = "luna/config.json";

    private static final String DEVICE_PREFS = "LunaDevice";
    private static final String PAIRED_HASH = "paired_key_sha256";

    // Same store and keys as the web app's platform.ts (Capacitor Preferences group "LunaStorage").
    private static final String WEB_PREFS = "LunaStorage";
    private static final String WEB_SERVER_URL = "luna_server_url";
    private static final String WEB_SERVER_TOKEN = "luna_server_token";

    enum State { NO_KEY, WRONG_KEY, OK }

    static final class Result {
        final State state;
        final File root;      // mount root of the stick, when found
        final String message; // shown on the key screen
        Result(State state, File root, String message) {
            this.state = state; this.root = root; this.message = message;
        }
    }

    private LunaKey() {}

    static ComponentName admin(Context ctx) {
        return new ComponentName(ctx, LunaAdminReceiver.class);
    }

    /** Mounted removable volumes (USB OTG sticks, SD cards) under /storage. */
    private static File[] candidateRoots() {
        File storage = new File("/storage");
        File[] dirs = storage.listFiles();
        return dirs == null ? new File[0] : dirs;
    }

    /** Finds a stick carrying a Luna key and checks it against the paired key. */
    static Result check(Context ctx) {
        for (File root : candidateRoots()) {
            String name = root.getName();
            if (name.equals("emulated") || name.equals("self")) continue;
            File keyFile = new File(root, KEY_PATH);
            if (!keyFile.canRead()) continue;

            String hash;
            try {
                hash = sha256(readSmall(keyFile, 4096).trim());
            } catch (IOException e) {
                return new Result(State.WRONG_KEY, root, "Can't read the Luna key on this stick.");
            }

            SharedPreferences prefs = ctx.getSharedPreferences(DEVICE_PREFS, Context.MODE_PRIVATE);
            String paired = prefs.getString(PAIRED_HASH, null);
            if (paired == null) {
                prefs.edit().putString(PAIRED_HASH, hash).commit();
                paired = hash;
            }
            if (!MessageDigest.isEqual(paired.getBytes(StandardCharsets.US_ASCII),
                                       hash.getBytes(StandardCharsets.US_ASCII))) {
                return new Result(State.WRONG_KEY, root, "This isn't the Luna key for this phone.");
            }
            return new Result(State.OK, root, "");
        }
        return new Result(State.NO_KEY, null, "");
    }

    static boolean isPaired(Context ctx) {
        return ctx.getSharedPreferences(DEVICE_PREFS, Context.MODE_PRIVATE)
                  .getString(PAIRED_HASH, null) != null;
    }

    static void unpair(Context ctx) {
        ctx.getSharedPreferences(DEVICE_PREFS, Context.MODE_PRIVATE).edit().remove(PAIRED_HASH).commit();
    }

    private static final String LAST_SERVER = "last_server_url";

    /** Server URL from the stick's luna/config.json; remembered for later starts without the stick. */
    static String readServerUrl(Context ctx, File root) throws Exception {
        File cfg = new File(root, CONFIG_PATH);
        if (!cfg.canRead()) throw new IOException("no luna/config.json on the key");
        String url = new JSONObject(readSmall(cfg, 64 * 1024)).optString("serverUrl", "").trim();
        if (url.isEmpty()) throw new IOException("luna/config.json has no serverUrl");
        url = url.replaceAll("/+$", "");
        ctx.getSharedPreferences(DEVICE_PREFS, Context.MODE_PRIVATE).edit().putString(LAST_SERVER, url).commit();
        return url;
    }

    static String lastServerUrl(Context ctx) {
        return ctx.getSharedPreferences(DEVICE_PREFS, Context.MODE_PRIVATE).getString(LAST_SERVER, null);
    }

    /** An installer the key carries in luna/apps/, e.g. the Tailscale APK. */
    static File findApk(File root, String namePrefix) {
        File[] apks = new File(root, "luna/apps").listFiles();
        if (apks == null) return null;
        for (File f : apks) {
            String n = f.getName().toLowerCase();
            if (n.startsWith(namePrefix) && n.endsWith(".apk")) return f;
        }
        return null;
    }

    /** Copies the stick's server settings into the web app's storage. Returns an error or null. */
    static String applyConfig(Context ctx, File root) {
        File cfg = new File(root, CONFIG_PATH);
        if (!cfg.canRead()) return "The Luna key has no luna/config.json.";
        try {
            JSONObject json = new JSONObject(readSmall(cfg, 64 * 1024));
            String url = json.optString("serverUrl", "").trim();
            if (url.isEmpty()) return "luna/config.json has no serverUrl.";
            String token = json.optString("token", "").trim();
            ctx.getSharedPreferences(WEB_PREFS, Context.MODE_PRIVATE).edit()
               .putString(WEB_SERVER_URL, url.replaceAll("/+$", ""))
               .putString(WEB_SERVER_TOKEN, token)
               .commit();
            return null;
        } catch (Exception e) {
            return "luna/config.json is not valid: " + e.getMessage();
        }
    }

    /** Forgets the access token when the key is removed, so it's never left on the phone. */
    static void clearSession(Context ctx) {
        ctx.getSharedPreferences(WEB_PREFS, Context.MODE_PRIVATE).edit()
           .remove(WEB_SERVER_TOKEN)
           .commit();
    }

    private static String readSmall(File f, int max) throws IOException {
        if (f.length() > max) throw new IOException("file too large");
        byte[] buf = new byte[(int) f.length()];
        try (InputStream in = new FileInputStream(f)) {
            int off = 0;
            while (off < buf.length) {
                int n = in.read(buf, off, buf.length - off);
                if (n < 0) break;
                off += n;
            }
            return new String(buf, 0, off, StandardCharsets.UTF_8);
        }
    }

    private static String sha256(String s) {
        try {
            byte[] d = MessageDigest.getInstance("SHA-256").digest(s.getBytes(StandardCharsets.UTF_8));
            StringBuilder sb = new StringBuilder();
            for (byte b : d) sb.append(String.format("%02x", b));
            return sb.toString();
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }
}
