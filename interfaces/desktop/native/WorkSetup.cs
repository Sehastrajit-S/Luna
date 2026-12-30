using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;

namespace LunaDesk;

/// One saved window: which app, and where it sits. Never its title.
public sealed class SavedWindow
{
    public string Name { get; set; } = "";
    public string Path { get; set; } = "";
    public string AppId { get; set; } = "";      // Store apps are started by id
    public int Left { get; set; }
    public int Top { get; set; }
    public int Right { get; set; }
    public int Bottom { get; set; }
    public bool Maximized { get; set; }
    public bool Include { get; set; } = true;
}

/// Your work windows. Luna can only ask for this saved setup by name; it can't choose what gets opened.
public sealed class WorkSetup
{
    public List<SavedWindow> Windows { get; set; } = [];
    public List<string> Sites { get; set; } = [];

    private static DateTime sitesOpened = DateTime.MinValue;
    private static int opening;
    private static string FilePath => System.IO.Path.Combine(Settings.Folder, "work.json");

    public static WorkSetup Load()
    {
        try { return JsonSerializer.Deserialize<WorkSetup>(File.ReadAllText(FilePath)) ?? new(); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException) { return new(); }
    }

    public void Save()
    {
        Directory.CreateDirectory(Settings.Folder);
        File.WriteAllText(FilePath, JsonSerializer.Serialize(this, new JsonSerializerOptions { WriteIndented = true }));
    }

    public bool Empty => Sites.Count == 0 && !Windows.Any(w => w.Include);

    public static bool ValidSite(string text) =>
        Uri.TryCreate(text, UriKind.Absolute, out var u) && u.Scheme is "https" or "http" && u.Host != "";

    /// The normal app windows open right now, front to back.
    public static List<SavedWindow> Capture()
    {
        var list = new List<SavedWindow>();
        foreach (var w in AppWindows())
        {
            var place = Placement();
            if (!GetWindowPlacement(w.Handle, ref place) || place.ShowCmd == 2) continue;   // minimized: not part of the setup
            list.Add(new SavedWindow
            {
                Name = AppName(w.Path), Path = w.Path, AppId = w.AppId, Maximized = place.ShowCmd == 3,
                Left = place.Normal.Left, Top = place.Normal.Top, Right = place.Normal.Right, Bottom = place.Normal.Bottom,
            });
        }
        return list;
    }

    /// Starts what isn't running, then puts every window in its place. Nothing is closed.
    public async Task<string> Open(CancellationToken cancel)
    {
        if (Interlocked.Exchange(ref opening, 1) == 1) return "still opening";
        try
        {
            var wanted = Windows.Where(w => w.Include).ToList();
            var problems = new List<string>();
            var running = AppWindows();
            foreach (var app in wanted.DistinctBy(Key))
            {
                if (running.Any(w => Same(app, w))) continue;
                try { Start(app); }
                catch (Exception e) when (e is System.ComponentModel.Win32Exception or IOException or InvalidOperationException) { problems.Add(app.Name); Log.Write($"work: {app.Name}: {e.Message}"); }
            }
            // The same sites aren't opened twice in one stretch of work.
            if (DateTime.Now - sitesOpened > TimeSpan.FromHours(4))
            {
                foreach (var site in Sites.Where(ValidSite)) Process.Start(new ProcessStartInfo(site) { UseShellExecute = true })?.Dispose();
                sitesOpened = DateTime.Now;
            }
            var left = wanted.Where(w => !problems.Contains(w.Name)).ToList();
            var used = new HashSet<nint>();
            for (var tries = 0; tries < 50 && left.Count > 0; tries++)
            {
                foreach (var app in left.ToList())
                {
                    var window = AppWindows().FirstOrDefault(w => !used.Contains(w.Handle) && Same(app, w));
                    if (window == null) continue;
                    used.Add(window.Handle);
                    left.Remove(app);
                    if (!Place(window.Handle, app)) problems.Add(app.Name);
                }
                // An app saved with two windows may only have one now. Don't wait for the second.
                left.RemoveAll(a => AppWindows().Any(w => used.Contains(w.Handle) && Same(a, w)) && tries > 8);
                if (left.Count > 0) await Task.Delay(500, cancel);
            }
            problems.AddRange(left.Select(a => a.Name));
            return string.Join(", ", problems.Distinct());
        }
        finally { Interlocked.Exchange(ref opening, 0); }
    }

    private static string Key(SavedWindow w) => w.AppId != "" ? w.AppId : System.IO.Path.GetFileName(w.Path).ToLowerInvariant();
    private static bool Same(SavedWindow a, AppWindow w) =>
        a.AppId != "" && w.AppId != "" ? a.AppId == w.AppId : string.Equals(System.IO.Path.GetFileName(a.Path), System.IO.Path.GetFileName(w.Path), StringComparison.OrdinalIgnoreCase);

    private static void Start(SavedWindow app)
    {
        if (app.AppId != "") { Process.Start(new ProcessStartInfo("explorer.exe", $"\"shell:AppsFolder\\{app.AppId}\""))?.Dispose(); return; }
        var path = File.Exists(app.Path) ? app.Path : Updated(app.Path) ?? throw new IOException("the app isn't there any more");
        Process.Start(new ProcessStartInfo(path) { UseShellExecute = true, WorkingDirectory = System.IO.Path.GetDirectoryName(path)! })?.Dispose();
    }

    /// Discord and similar apps move to a new app-1.2.3 folder with every update.
    private static string? Updated(string path)
    {
        var folder = new DirectoryInfo(System.IO.Path.GetDirectoryName(path)!);
        if (!folder.Name.StartsWith("app-", StringComparison.OrdinalIgnoreCase) || folder.Parent is not { Exists: true } parent) return null;
        return parent.GetDirectories("app-*").OrderByDescending(d => d.LastWriteTimeUtc)
            .Select(d => System.IO.Path.Combine(d.FullName, System.IO.Path.GetFileName(path))).FirstOrDefault(File.Exists);
    }

    public static bool Place(nint window, SavedWindow app)
    {
        var place = Placement();
        if (!GetWindowPlacement(window, ref place)) return false;
        var rect = new RECT { Left = app.Left, Top = app.Top, Right = app.Right, Bottom = app.Bottom };
        if (MonitorFromRect(ref rect, 0) != 0) place.Normal = rect;   // that screen is unplugged: leave the size alone
        place.Flags = 0;
        if (app.Maximized) { place.ShowCmd = 1; SetWindowPlacement(window, ref place); place.ShowCmd = 3; }   // onto its screen first
        else place.ShowCmd = 1;
        return SetWindowPlacement(window, ref place);
    }

    public sealed record AppWindow(nint Handle, string Path, string AppId);

    public static List<AppWindow> AppWindows()
    {
        var found = new List<AppWindow>();
        EnumWindows((w, _) =>
        {
            if (!IsWindowVisible(w) || GetWindowTextLength(w) == 0 || GetWindow(w, 4) != 0) return true;   // hidden, unnamed, or a dialog
            if (((long)GetWindowLongPtr(w, -20) & 0x80) != 0) return true;                                  // tool window
            if (DwmGetWindowAttribute(w, 14, out var cloaked, 4) == 0 && cloaked != 0) return true;         // on another desktop, or suspended
            GetWindowThreadProcessId(w, out var pid);
            if (pid == Environment.ProcessId) return true;
            var process = OpenProcess(0x1000, false, pid);
            if (process == 0) return true;
            try
            {
                var path = new StringBuilder(1024);
                var size = (uint)path.Capacity;
                if (!QueryFullProcessImageName(process, 0, path, ref size)) return true;
                var file = path.ToString();
                // The desktop, taskbar and folders; and frames whose app can't be told from outside.
                if (System.IO.Path.GetFileName(file).ToLowerInvariant() is "explorer.exe" or "applicationframehost.exe" or "textinputhost.exe" or "lunadesk.exe") return true;
                var id = new StringBuilder(256);
                var length = (uint)id.Capacity;
                found.Add(new AppWindow(w, file, GetApplicationUserModelId(process, ref length, id) == 0 ? id.ToString() : ""));
            }
            finally { CloseHandle(process); }
            return true;
        }, 0);
        return found;
    }

    private static string AppName(string path)
    {
        try { if (FileVersionInfo.GetVersionInfo(path).FileDescription is { Length: > 0 and < 40 } name) return name.Trim(); }
        catch (IOException) { }
        return System.IO.Path.GetFileNameWithoutExtension(path);
    }

    private static WINDOWPLACEMENT Placement() => new() { Length = (uint)Marshal.SizeOf<WINDOWPLACEMENT>() };

    [StructLayout(LayoutKind.Sequential)] private struct RECT { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)] private struct POINT { public int X, Y; }
    [StructLayout(LayoutKind.Sequential)] private struct WINDOWPLACEMENT { public uint Length, Flags, ShowCmd; public POINT Min, Max; public RECT Normal; }
    private delegate bool EnumProc(nint window, nint param);
    [DllImport("user32.dll")] private static extern bool EnumWindows(EnumProc proc, nint param);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(nint w);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetWindowTextLength(nint w);
    [DllImport("user32.dll")] private static extern nint GetWindow(nint w, uint command);
    [DllImport("user32.dll", EntryPoint = "GetWindowLongPtrW")] private static extern nint GetWindowLongPtr(nint w, int index);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(nint w, out uint pid);
    [DllImport("user32.dll")] private static extern bool GetWindowPlacement(nint w, ref WINDOWPLACEMENT place);
    [DllImport("user32.dll")] private static extern bool SetWindowPlacement(nint w, ref WINDOWPLACEMENT place);
    [DllImport("user32.dll")] private static extern nint MonitorFromRect(ref RECT rect, uint flags);
    [DllImport("dwmapi.dll")] private static extern int DwmGetWindowAttribute(nint w, int attribute, out int value, int size);
    [DllImport("kernel32.dll")] private static extern nint OpenProcess(uint access, bool inherit, uint pid);
    [DllImport("kernel32.dll")] private static extern bool CloseHandle(nint handle);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, EntryPoint = "QueryFullProcessImageNameW")]
    private static extern bool QueryFullProcessImageName(nint process, uint flags, StringBuilder path, ref uint size);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] private static extern int GetApplicationUserModelId(nint process, ref uint length, StringBuilder id);
}
