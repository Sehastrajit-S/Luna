using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace LunaDesk;

/// The line to the Luna app that started this process: one JSON object per line, both ways.
public static class Host
{
    private static StreamReader? input;
    private static StreamWriter? output;
    public static string Token { get; private set; } = "";
    public static string Shortcut { get; private set; } = "";
    public static string Launcher { get; private set; } = "";   // Luna.exe, or "" when run from source

    /// Reads the first line, which says which server to use. False when Luna isn't there.
    public static bool Connect(Settings settings)
    {
        input = new StreamReader(Console.OpenStandardInput(), new UTF8Encoding(false));
        output = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)) { AutoFlush = true };
        if (Parse(input.ReadLine()) is not { } config || (string?)config["server"] is not { } server) return false;
        if (!Uri.TryCreate(server, UriKind.Absolute, out var u) || u.Scheme is not ("https" or "http")) return false;
        settings.Server = server;
        Token = (string?)config["token"] ?? "";
        Shortcut = (string?)config["shortcut"] ?? "";
        Launcher = (string?)config["launcher"] ?? "";
        return true;
    }

    public static void Say(string type)
    {
        try { output?.WriteLine(new JsonObject { ["type"] = type }.ToJsonString()); }
        catch (IOException) { }     // Luna has just closed
    }

    /// Runs until Luna closes, however it closes.
    public static void Listen(Action<string> show, Action closed)
    {
        while (input?.ReadLine() is { } line)
            if (Parse(line) is { } m && (string?)m["type"] == "show") show((string?)m["window"] ?? "");
        closed();
    }

    private static JsonObject? Parse(string? line)
    {
        try { return line == null ? null : JsonNode.Parse(line) as JsonObject; }
        catch (JsonException) { return null; }
    }
}
