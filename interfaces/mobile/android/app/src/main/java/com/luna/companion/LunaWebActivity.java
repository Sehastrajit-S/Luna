package com.luna.companion;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.admin.DevicePolicyManager;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Rect;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.webkit.PermissionRequest;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;

/**
 * Shows the Luna server's own web UI (the same page a browser gets), full screen.
 * Opened by the CONNECT button on {@link KeyGateActivity}. On a Luna device it
 * closes as soon as the Luna key is pulled out.
 */
public class LunaWebActivity extends Activity {

    static final String EXTRA_URL = "url";
    private static final long POLL_MS = 1500;
    private static final int REQ_MIC = 7;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private WebView web;
    private boolean watching;
    private PermissionRequest pendingPermission;

    private final Runnable poll = new Runnable() {
        @Override public void run() {
            if (!watching) return;
            if (LunaKey.check(LunaWebActivity.this).state != LunaKey.State.OK) {
                keyRemoved();
                return;
            }
            handler.postDelayed(this, POLL_MS);
        }
    };

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        String url = getIntent().getStringExtra(EXTRA_URL);
        if (url == null || url.isEmpty()) { finish(); return; }

        // A Luna device stays awake while Luna is on screen.
        getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        web = new WebView(this);
        web.setBackgroundColor(Color.BLACK);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);

        // Luna stays in this view; anything on another site (a news story, a search result)
        // opens in the phone's browser instead of replacing Luna.
        final String lunaHost = android.net.Uri.parse(url == null ? "" : url).getHost();
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, android.webkit.WebResourceRequest request) {
                android.net.Uri target = request.getUrl();
                String scheme = target.getScheme();
                if (lunaHost != null && lunaHost.equalsIgnoreCase(target.getHost())) return false;
                if (!"http".equals(scheme) && !"https".equals(scheme)) return true;   // no intent:// etc.
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, target).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
                } catch (Exception e) {
                    android.util.Log.w("LunaWeb", "no browser for " + target, e);
                }
                return true;
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onPermissionRequest(PermissionRequest request) {
                // Voice: the page asks for the mic; grant it once Android allows us.
                runOnUiThread(() -> {
                    if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                        request.grant(request.getResources());
                    } else {
                        pendingPermission = request;
                        requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQ_MIC);
                    }
                });
            }
        });

        // Full screen, Android doesn't shrink the page for the keyboard, so the keyboard would cover the text box.
        // The page gets exactly the part of the screen above it.
        final FrameLayout frame = new FrameLayout(this);
        frame.setBackgroundColor(Color.BLACK);
        frame.addView(web, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
        frame.getViewTreeObserver().addOnGlobalLayoutListener(() -> {
            Rect visible = new Rect();
            frame.getWindowVisibleDisplayFrame(visible);
            int[] at = new int[2];
            frame.getLocationOnScreen(at);
            int covered = at[1] + frame.getHeight() - visible.bottom;
            int keyboard = covered > frame.getRootView().getHeight() * 0.15 ? covered : 0;   // less is only a system bar
            if (frame.getPaddingBottom() != keyboard) frame.setPadding(0, 0, 0, keyboard);
        });

        setContentView(frame);
        if (savedInstanceState != null) web.restoreState(savedInstanceState);
        else web.loadUrl(url);
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] results) {
        if (code != REQ_MIC || pendingPermission == null) return;
        if (results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED) {
            pendingPermission.grant(pendingPermission.getResources());
        } else {
            pendingPermission.deny();
        }
        pendingPermission = null;
    }

    private boolean isLunaDevice() {
        DevicePolicyManager dpm = (DevicePolicyManager) getSystemService(Context.DEVICE_POLICY_SERVICE);
        return dpm.isDeviceOwnerApp(getPackageName());
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (web != null) web.onResume();
        hideSystemUi();
        if (isLunaDevice()) {
            KeyGateActivity.enterLockTask(this);
            watching = true;
            handler.post(poll);
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        if (web != null) web.onPause();
        watching = false;
        handler.removeCallbacks(poll);
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        if (web != null) web.saveState(out);
    }

    @Override
    protected void onDestroy() {
        if (web != null) { web.destroy(); web = null; }
        super.onDestroy();
    }

    @Override
    public void onBackPressed() {
        if (web == null) { super.onBackPressed(); return; }
        // Voice mode has no close button: Back leaves it first.
        web.evaluateJavascript("(window.lunaCloseVoiceOnly && window.lunaCloseVoiceOnly()) ? 1 : 0", result -> {
            if ("1".equals(result)) return;
            if (web.canGoBack()) { web.goBack(); return; }
            if (!isLunaDevice()) super.onBackPressed(); // back to the CONNECT screen
        });
    }

    private void keyRemoved() {
        watching = false;
        handler.removeCallbacks(poll);
        LunaKey.clearSession(this);
        startActivity(new Intent(this, KeyGateActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP));
        finish();
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) hideSystemUi();
    }

    private void hideSystemUi() {
        if (Build.VERSION.SDK_INT < 19) return;
        getWindow().getDecorView().setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                | View.SYSTEM_UI_FLAG_FULLSCREEN
                | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN);
    }
}
