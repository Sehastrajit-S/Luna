package com.luna.companion;

import android.app.admin.DeviceAdminReceiver;

/**
 * Device admin for the Luna device mode. Made device owner once, after a factory
 * reset, with:
 *   adb shell dpm set-device-owner com.luna.companion/.LunaAdminReceiver
 * which lets Luna be the only home screen and lock the phone to itself.
 */
public class LunaAdminReceiver extends DeviceAdminReceiver {}
