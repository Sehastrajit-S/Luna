using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using Microsoft.Win32;
using Screen = System.Windows.Forms.Screen;

namespace LunaDesk;

/// What this PC is doing, and the few things Luna may do to it.
public static partial class Pc
{
    [GeneratedRegex(@"^Meet\s*[-–]|Google Meet|\bZoom (?:Meeting|Webinar)\b|Microsoft Teams.*\b(?:Meeting|Call)\b|\b(?:Huddle|Voice call|Video call|Calling)\b", RegexOptions.IgnoreCase)]
    private static partial Regex CallTitle();

    // Browsers may hold the mic for Luna's own page, so they only count as a call by window title.
    private static readonly HashSet<string> NotACall = ["chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "electron.exe",
        "luna-backend.exe", "luna.exe", "lunadesk.exe", "python.exe", "pythonw.exe", "nvidia broadcast.exe", "nvcontainer.exe", "svchost.exe"];

    public static JsonObject State(Settings s)
    {
        var state = new JsonObject { ["idle_seconds"] = IdleSeconds(), ["screens"] = Screens() };
        if (!s.ShareActivity) return state;
        var front = GetForegroundWindow();
        var title = Title(front);
        var mics = MicUsers();
        var window = CallWindow();
        state["app"] = Exe(front);
        state["title"] = s.ShareTitles ? title : "";
        state["full_screen"] = SHQueryUserNotificationState(out var n) == 0 && n is 2 or 3 or 4;
        state["mic_apps"] = new JsonArray([.. mics.Take(20).Select(m => JsonValue.Create(m))]);
        state["call"] = window != null || mics.Count > 0;
        state["call_reason"] = window != null ? $"call window ({window})" : mics.Count > 0 ? $"microphone in use by {string.Join(", ", mics)}" : "";
        return state;
    }

    private static JsonArray Screens()
    {
        var all = Screen.AllScreens.OrderBy(x => x.Bounds.Left).Take(8).ToArray();
        return new JsonArray([.. all.Select((x, i) => (JsonNode)new JsonObject
        {
            ["name"] = x.DeviceName.TrimStart('\\', '.'), ["index"] = i, ["primary"] = x.Primary,
            ["position"] = all.Length == 1 ? "main" : i == 0 ? "left" : i == all.Length - 1 ? "right" : "middle",
            ["rect"] = new JsonArray(x.Bounds.Left, x.Bounds.Top, x.Bounds.Right, x.Bounds.Bottom),
        })]);
    }

    public static int IdleSeconds()
    {
        var info = new LASTINPUTINFO { cbSize = (uint)Marshal.SizeOf<LASTINPUTINFO>() };
        return GetLastInputInfo(ref info) ? (int)(unchecked((uint)Environment.TickCount - info.dwTime) / 1000) : 0;
    }

    private static string Title(nint window)
    {
        var text = new StringBuilder(512);
        return window != 0 && GetWindowText(window, text, text.Capacity) > 0 ? text.ToString() : "";
    }

    private static string Exe(nint window)
    {
        if (window == 0) return "";
        GetWindowThreadProcessId(window, out var pid);
        var handle = OpenProcess(0x1000, false, pid);
        if (handle == 0) return "";
        try
        {
            var path = new StringBuilder(1024);
            var size = (uint)path.Capacity;
            return QueryFullProcessImageName(handle, 0, path, ref size) ? Path.GetFileName(path.ToString()).ToLowerInvariant() : "";
        }
        finally { CloseHandle(handle); }
    }

    private static string? CallWindow()
    {
        string? found = null;
        EnumWindows((w, _) =>
        {
            if (!IsWindowVisible(w) || !CallTitle().IsMatch(Title(w))) return true;
            found = Exe(w);
            return false;
        }, 0);
        return found;
    }

    /// Apps holding the microphone: Windows marks them with LastUsedTimeStop = 0.
    private static List<string> MicUsers()
    {
        const string path = @"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone";
        var users = new List<string>();
        void Scan(RegistryKey? key, bool packaged)
        {
            if (key == null) return;
            foreach (var name in key.GetSubKeyNames())
            {
                using var sub = key.OpenSubKey(name);
                if (name == "NonPackaged") { Scan(sub, false); continue; }
                if (sub?.GetValue("LastUsedTimeStart") is not long start || start == 0 || sub.GetValue("LastUsedTimeStop") is not long stop || stop != 0) continue;
                if (packaged) { users.Add(name.Split('_')[0].Split('.')[^1].ToLowerInvariant()); continue; }
                var file = name.Replace('#', '\\');
                var exe = Path.GetFileName(file).ToLowerInvariant();
                // Crashed or updated apps can stay marked "in use" for good.
                if (NotACall.Contains(exe) || DateTime.UtcNow - DateTime.FromFileTimeUtc(start) > TimeSpan.FromDays(1) || !File.Exists(file)) continue;
                var running = System.Diagnostics.Process.GetProcessesByName(Path.GetFileNameWithoutExtension(exe));
                if (running.Length > 0) users.Add(exe);
                foreach (var p in running) p.Dispose();
            }
        }
        using var root = Registry.CurrentUser.OpenSubKey(path);
        Scan(root, true);
        return [.. users.Distinct()];
    }

    public static void ScreensOff(nint window) => PostMessage(window, 0x0112, 0xF170, 2);

    public static void ScreensOn()
    {
        mouse_event(1, 1, 0, 0, 0);     // a one-pixel nudge wakes the displays
        mouse_event(1, -1, 0, 0, 0);
    }

    public static void CloseWindow(nint window) => PostMessage(window, 0x0010, 0, 0);

    public static void KeepScreenOn(bool on) => SetThreadExecutionState(on ? 0x80000003 : 0x80000000);

    [StructLayout(LayoutKind.Sequential)] private struct LASTINPUTINFO { public uint cbSize; public uint dwTime; }
    private delegate bool EnumProc(nint window, nint param);
    [DllImport("user32.dll")] private static extern bool GetLastInputInfo(ref LASTINPUTINFO info);
    [DllImport("user32.dll")] private static extern nint GetForegroundWindow();
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetWindowText(nint w, StringBuilder text, int max);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(nint w, out uint pid);
    [DllImport("user32.dll")] private static extern bool EnumWindows(EnumProc proc, nint param);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(nint w);
    [DllImport("user32.dll")] private static extern bool PostMessage(nint w, uint msg, nint wp, nint lp);
    [DllImport("user32.dll")] private static extern void mouse_event(uint flags, int dx, int dy, uint data, nuint extra);
    [DllImport("user32.dll")] public static extern bool LockWorkStation();
    [DllImport("user32.dll")] public static extern bool SetWindowPos(nint w, nint after, int x, int y, int cx, int cy, uint flags);
    [DllImport("user32.dll")] public static extern bool RegisterHotKey(nint w, int id, uint modifiers, uint key);
    [DllImport("user32.dll")] public static extern bool UnregisterHotKey(nint w, int id);
    [DllImport("shell32.dll")] private static extern int SHQueryUserNotificationState(out int state);
    [DllImport("kernel32.dll")] private static extern nint OpenProcess(uint access, bool inherit, uint pid);
    [DllImport("kernel32.dll")] private static extern bool CloseHandle(nint handle);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, EntryPoint = "QueryFullProcessImageNameW")]
    private static extern bool QueryFullProcessImageName(nint process, uint flags, StringBuilder path, ref uint size);
    [DllImport("kernel32.dll")] private static extern uint SetThreadExecutionState(uint flags);
}
