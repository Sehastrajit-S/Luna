using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Interop;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using Forms = System.Windows.Forms;

namespace LunaDesk;

public partial class App : System.Windows.Application
{
    private const int HotKey = 1;
    private readonly Settings settings = Settings.Load();
    private readonly CancellationTokenSource stop = new();
    private LunaApi api = null!;
    private Mutex? single;
    private Forms.NotifyIcon? tray;
    private Forms.ToolStripMenuItem? statusItem, pauseItem;
    private HwndSource? messages;
    private AwayWindow? away;
    private AskWindow? ask;
    private SettingsWindow? settingsWindow;
    private WorkWindow? workWindow;
    private volatile bool paused;
    private bool? online;

    protected override async void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        if (e.Args is ["--render", var folder]) { api = new LunaApi(settings); await Render(folder); Shutdown(); return; }
        if (e.Args is ["--check-placing"]) { Shutdown(await CheckPlacing()); return; }
        if (e.Args is not ["--with-luna"] || !Host.Connect(settings)) { Shutdown(); return; }   // only runs as part of Luna
        api = new LunaApi(settings);
        single = new Mutex(true, @"Local\LunaDesk", out var first);
        if (!first && !TakeOver()) { Shutdown(); return; }
        DispatcherUnhandledException += (_, x) => { Log.Write($"error {x.Exception}"); x.Handled = true; };
        settings.Save();
        Log.Write($"started {typeof(App).Assembly.GetName().Version}");

        messages = new HwndSource(new HwndSourceParameters("LunaDesk messages") { Width = 0, Height = 0, WindowStyle = 0 });
        messages.AddHook(OnMessage);
        // 1 Alt, 2 Ctrl, 4 Shift, 0x4000 no repeat; then the key.
        var (keys, key) = Host.Shortcut switch { "Ctrl+Alt+Space" => (3u, 0x20u), "Ctrl+Shift+Space" => (6u, 0x20u), "Ctrl+Alt+L" => (3u, 0x4Cu), _ => (0u, 0u) };
        var hotkey = key != 0 && Pc.RegisterHotKey(messages.Handle, HotKey, keys | 0x4000, key);
        Log.Write(hotkey ? $"shortcut {Host.Shortcut} ready" : key == 0 ? "shortcut off" : $"shortcut {Host.Shortcut} is taken by another app");
        BuildTray(hotkey);
        _ = Task.Run(ReportLoop);
        Host.Say("ready");
        new Thread(() => Host.Listen(
            window => Dispatcher.Invoke(() => { if (window == "work") ShowWork(); else if (window == "settings") ShowSettings(); }),
            () => Dispatcher.Invoke(Leave))) { IsBackground = true }.Start();
    }

    /// Luna used to have this as a separate app. If that is still running, this replaces it.
    private bool TakeOver()
    {
        using var me = System.Diagnostics.Process.GetCurrentProcess();
        foreach (var p in System.Diagnostics.Process.GetProcessesByName(me.ProcessName))
            using (p) if (p.Id != me.Id && p.SessionId == me.SessionId) try { p.Kill(); } catch (System.ComponentModel.Win32Exception) { }
        try { return single!.WaitOne(5000); } catch (AbandonedMutexException) { return true; }
    }

    private void Leave()
    {
        stop.Cancel();
        if (tray != null) tray.Visible = false;
        Log.Write("quit");
        Shutdown();
    }

    private void BuildTray(bool hotkey)
    {
        var menu = new Forms.ContextMenuStrip();
        void Item(string text, Action click) => menu.Items.Add(text, null, (_, _) => click());
        statusItem = new Forms.ToolStripMenuItem("Connecting to Luna") { Enabled = false };
        menu.Items.Add(statusItem);
        menu.Items.Add(new Forms.ToolStripSeparator());
        Item("Open Luna", () => Host.Say("open"));
        Item(hotkey ? $"Ask Luna\t{Host.Shortcut}" : "Ask Luna", ShowAsk);
        Item("I'm leaving", () => _ = ChangeAway("I'm leaving"));
        Item("Good night", () => _ = ChangeAway("good night"));
        menu.Items.Add(new Forms.ToolStripSeparator());
        Item("Open work setup", () => { if (OpenWork() is { Length: > 0 } why) tray!.ShowBalloonTip(5000, "Luna", why, Forms.ToolTipIcon.None); });
        Item("Edit work setup", ShowWork);
        menu.Items.Add(new Forms.ToolStripSeparator());
        pauseItem = new Forms.ToolStripMenuItem("Pause Luna", null, (_, _) => TogglePause());
        menu.Items.Add(pauseItem);
        Item("Settings", ShowSettings);
        Item("Quit", () => { Host.Say("quit"); Leave(); });
        using var icon = GetResourceStream(new Uri("pack://application:,,,/luna.ico")).Stream;
        tray = new Forms.NotifyIcon { Icon = new System.Drawing.Icon(icon, Forms.SystemInformation.SmallIconSize), Text = "Luna", Visible = true, ContextMenuStrip = menu };
        tray.MouseClick += (_, x) => { if (x.Button == Forms.MouseButtons.Left) ShowAsk(); };
    }

    private nint OnMessage(nint window, int message, nint wp, nint lp, ref bool handled)
    {
        if (message == 0x0312 && wp == HotKey) { ShowAsk(); handled = true; }
        return 0;
    }

    private void ShowAsk()
    {
        ask ??= new AskWindow(api);
        ask.Open();
    }

    private void ShowSettings()
    {
        if (settingsWindow != null) { settingsWindow.Activate(); return; }
        settingsWindow = new SettingsWindow(settings);
        settingsWindow.Closed += (_, _) => settingsWindow = null;
        settingsWindow.Show();
        settingsWindow.Activate();
    }

    private void ShowWork()
    {
        if (workWindow != null) { workWindow.Activate(); return; }
        workWindow = new WorkWindow(WorkSetup.Load());
        workWindow.Closed += (_, _) => workWindow = null;
        workWindow.Show();
        workWindow.Activate();
    }

    /// Starts opening the saved setup and returns at once: "" or why it can't.
    private string OpenWork()
    {
        var setup = WorkSetup.Load();
        if (setup.Empty) return "no work setup is saved yet. Choose Edit work setup in the Luna tray menu";
        _ = Task.Run(async () =>
        {
            try
            {
                var problems = await setup.Open(stop.Token);
                Log.Write("work setup opened" + (problems == "" ? "" : $", not placed: {problems}"));
                if (problems != "") Dispatcher.Invoke(() => tray!.ShowBalloonTip(5000, "Work setup", $"Couldn't open or place: {problems}", Forms.ToolTipIcon.None));
            }
            catch (Exception e) when (e is not OutOfMemoryException) { Log.Write($"work setup failed: {e.Message}"); }
        });
        return "";
    }

    private void TogglePause()
    {
        paused = !paused;
        pauseItem!.Text = paused ? "Resume Luna" : "Pause Luna";
        online = null;
        SetStatus(paused ? "Paused" : "Connecting to Luna");
        Log.Write(paused ? "paused" : "resumed");
    }

    private void SetStatus(string text)
    {
        statusItem!.Text = text;
        tray!.Text = $"Luna: {text}";
    }

    private async Task ChangeAway(string phrase)
    {
        try
        {
            var reply = await api.Say(phrase);
            if (paused) tray!.ShowBalloonTip(5000, "Luna", "Luna is paused on this PC, so the away screen won't show.", Forms.ToolTipIcon.None);
            Log.Write($"away: {phrase} -> {(reply.Length > 0 ? "ok" : "no reply")}");
        }
        catch (Exception e) when (e is HttpRequestException or OperationCanceledException)
        {
            Log.Write($"away failed: {e.Message}");
            tray!.ShowBalloonTip(5000, "Luna", "Couldn't reach Luna's server. Check that it's on and connected.", Forms.ToolTipIcon.Warning);
        }
    }

    // ── Reporting to Luna and doing what it asks ──

    private async Task ReportLoop()
    {
        var done = new JsonArray();
        var first = true;
        while (!stop.IsCancellationRequested)
        {
            try
            {
                if (!paused)
                {
                    var state = Pc.State(settings);
                    state["done"] = done;
                    done = [];
                    var commands = await api.Report(state);
                    if (online != true) { online = true; Log.Write("connected"); Dispatcher.Invoke(() => SetStatus("Connected to Luna")); }
                    done = await Run([.. commands.OfType<JsonObject>()], first);
                    first = false;
                    if (done.Count > 0) continue;   // Luna is waiting for the result
                }
            }
            catch (Exception e)     // the server restarting or Tailscale off: keep trying
            {
                if (online != false) { online = false; Log.Write($"offline: {e.Message}"); Dispatcher.Invoke(() => SetStatus("Can't reach Luna")); }
            }
            try { await Task.Delay(3000, stop.Token); } catch (OperationCanceledException) { }
        }
    }

    private async Task<JsonArray> Run(List<JsonObject> commands, bool first)
    {
        var results = new JsonArray();
        var lastClose = commands.FindLastIndex(c => (string?)c["action"] == "clock_close");
        for (var i = 0; i < commands.Count; i++)
        {
            var action = (string?)commands[i]["action"] ?? "";
            var error = "";
            try
            {
                if (paused) error = "Luna is paused on this PC";
                else if (action == "clock_show")
                {
                    // Skip a clock that was already closed again, or left over from before this app started.
                    if (i > lastClose && (!first || await api.Mode() != "")) error = await Dispatcher.InvokeAsync(() => ShowClock((string?)commands[i]["url"] ?? ""));
                }
                else if (action == "clock_close") Dispatcher.Invoke(() => away?.Close());
                else if (action is "screens_off" or "screens_on")
                {
                    if (!settings.AllowScreens) error = "screen control is turned off in Luna's settings";
                    else if (action == "screens_off") Dispatcher.Invoke(() => Pc.ScreensOff(messages!.Handle));
                    else Pc.ScreensOn();
                }
                else if (action == "window_place" && (string?)commands[i]["target"] == "work setup")
                {
                    error = Dispatcher.Invoke(OpenWork);
                }
                else error = "Luna can't do that on this PC yet";
            }
            catch (Exception e) { error = e.Message; }
            Log.Write($"command {action}: {(error == "" ? "ok" : error)}");
            var result = new JsonObject { ["id"] = commands[i]["id"]?.DeepClone(), ["ok"] = error == "" };
            if (error != "") result["error"] = error;
            results.Add((JsonNode)result);
        }
        return results;
    }

    private string ShowClock(string url)
    {
        // Only ever Luna's own page.
        if (!Uri.TryCreate(url, UriKind.Absolute, out var u) || u.Host != new Uri(settings.Server).Host || u.AbsolutePath != "/away-clock.html")
        {
            Log.Write($"unexpected clock address on {u?.Host}");
            u = new Uri(new Uri(settings.Server), "/away-clock.html" + (u?.Query ?? "?mode=out"));
        }
        else u = new Uri(new Uri(settings.Server), u.PathAndQuery);
        away?.Close();
        ask?.Hide();
        Pc.ScreensOn();
        away = new AwayWindow(api, u);
        away.Closed += (s, _) => { if (ReferenceEquals(s, away)) away = null; };
        away.Show();
        if (settings.LockWhenLeaving && u.Query.Contains("mode=out")) Pc.LockWorkStation();
        return "";
    }

    /// Opens Character Map, moves it, checks where it landed, and closes that one window again.
    private static async Task<int> CheckPlacing()
    {
        const string exe = @"C:\Windows\System32\charmap.exe";
        var before = WorkSetup.AppWindows().Select(w => w.Handle).ToHashSet();
        if (WorkSetup.AppWindows().Any(w => w.Path.EndsWith("charmap.exe", StringComparison.OrdinalIgnoreCase))) { Log.Write("check: already open, skipped"); return 2; }
        var setup = new WorkSetup { Windows = [new SavedWindow { Name = "Character Map", Path = exe, Left = 200, Top = 150, Right = 700, Bottom = 700 }] };
        var problems = await setup.Open(CancellationToken.None);
        var seen = WorkSetup.Capture().FirstOrDefault(w => w.Path.EndsWith("charmap.exe", StringComparison.OrdinalIgnoreCase));
        Log.Write($"check: problems='{problems}' at {seen?.Left},{seen?.Top}; {WorkSetup.Capture().Count} windows found");
        foreach (var w in WorkSetup.AppWindows().Where(w => !before.Contains(w.Handle) && w.Path.EndsWith("charmap.exe", StringComparison.OrdinalIgnoreCase)))
            Pc.CloseWindow(w.Handle);
        return problems == "" && seen is { Left: 200, Top: 150 } ? 0 : 1;
    }

    /// Draws the windows to image files, to check the layout without showing anything.
    private async Task Render(string folder)
    {
        Directory.CreateDirectory(folder);
        var one = new AskWindow(api);
        var two = new AskWindow(api);
        two.Demo();
        foreach (var (window, name) in new (Window, string)[] { (one, "ask"), (two, "ask-reply"), (new SettingsWindow(settings), "settings"), (new WorkWindow(new WorkSetup
        {
            Windows = [new() { Name = "Visual Studio Code", Maximized = true }, new() { Name = "Google Chrome", Right = 960, Bottom = 1040 }, new() { Name = "Discord", Right = 960, Bottom = 1040, Include = false }],
            Sites = ["https://github.com", "https://calendar.google.com"],
        }), "work") })
        {
            window.ShowInTaskbar = false;
            window.WindowStartupLocation = WindowStartupLocation.Manual;
            window.Left = window.Top = -5000;
            window.Show();
            await Dispatcher.InvokeAsync(() => { }, DispatcherPriority.ApplicationIdle);
            var root = (FrameworkElement)window.Content;
            var image = new RenderTargetBitmap((int)(root.ActualWidth * 1.5) + 1, (int)(root.ActualHeight * 1.5) + 1, 144, 144, System.Windows.Media.PixelFormats.Pbgra32);
            image.Render(root);
            var png = new PngBitmapEncoder();
            png.Frames.Add(BitmapFrame.Create(image));
            using var file = File.Create(Path.Combine(folder, name + ".png"));
            png.Save(file);
            window.Hide();
        }
    }
}
