using System.Text.Json;
using System.Text.Json.Serialization;
using Microsoft.Win32;

namespace LunaDesk;

public sealed class Settings
{
    [JsonIgnore] public string Server { get; set; } = "http://127.0.0.1:8899";   // Luna says which one
    // Off until someone turns them on: a new user hasn't agreed to them yet.
    public bool ShareActivity { get; set; } = false;   // app in front, full screen, on a call
    public bool ShareTitles { get; set; } = false;
    public bool AllowScreens { get; set; } = true;    // Luna may turn the screens off and on
    public bool LockWhenLeaving { get; set; } = false;
    public bool StartAtSignIn { get; set; } = false;

    public static string Folder { get; } = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "LunaDesk");
    private static string FilePath => Path.Combine(Folder, "settings.json");

    public static Settings Load()
    {
        try { return JsonSerializer.Deserialize<Settings>(File.ReadAllText(FilePath)) ?? new(); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException) { return new(); }
    }

    public void Save()
    {
        Directory.CreateDirectory(Folder);
        File.WriteAllText(FilePath, JsonSerializer.Serialize(this, new JsonSerializerOptions { WriteIndented = true }));
        using var run = Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run");
        if (Host.Launcher == "") return;                // run from source: leave sign-in alone
        run.DeleteValue("LunaDesk", false);             // from when this was a separate app
        if (StartAtSignIn) run.SetValue("Luna", $"\"{Host.Launcher}\" --background");
        else run.DeleteValue("Luna", false);
    }
}

public static class Log
{
    private static readonly object Gate = new();
    public static void Write(string line)
    {
        lock (Gate)
        {
            try
            {
                Directory.CreateDirectory(Settings.Folder);
                var path = Path.Combine(Settings.Folder, "log.txt");
                if (File.Exists(path) && new FileInfo(path).Length > 500_000) File.Move(path, path + ".old", true);
                File.AppendAllText(path, $"{DateTime.Now:yyyy-MM-dd HH:mm:ss} {line}{Environment.NewLine}");
            }
            catch (IOException) { }   // the log must never stop the app
        }
    }
}
