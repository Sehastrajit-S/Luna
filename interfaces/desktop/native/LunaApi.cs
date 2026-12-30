using System.Net.Http.Json;
using System.Text;
using System.Text.Json.Nodes;

namespace LunaDesk;

public sealed record ChatEvent(string Kind, string Text = "", string Id = "", int Conversation = 0);

public sealed class LunaApi(Settings settings)
{
    private readonly HttpClient http = Client();

    private static HttpClient Client()
    {
        var c = new HttpClient { Timeout = Timeout.InfiniteTimeSpan };
        if (Host.Token != "") c.DefaultRequestHeaders.TryAddWithoutValidation("X-Luna-Token", Host.Token);
        return c;
    }

    private Uri Url(string path) => new(new Uri(settings.Server), path);

    private async Task<JsonNode?> Send(HttpMethod method, string path, JsonNode? body = null)
    {
        using var cancel = new CancellationTokenSource(TimeSpan.FromSeconds(12));
        using var request = new HttpRequestMessage(method, Url(path));
        if (body != null) request.Content = JsonContent.Create(body);
        using var response = await http.SendAsync(request, cancel.Token);
        response.EnsureSuccessStatusCode();
        return JsonNode.Parse(await response.Content.ReadAsStringAsync(cancel.Token));
    }

    /// Reports this PC and returns what Luna wants done.
    public async Task<JsonArray> Report(JsonObject state) =>
        (await Send(HttpMethod.Post, "/api/vision/pc", state))?["do"] as JsonArray ?? [];

    /// "", "out" or "sleep".
    public async Task<string> Mode() =>
        (string?)(await Send(HttpMethod.Get, "/api/vision/moment"))?["facts"]?["mode"] ?? "";

    public async Task<string> ExitAway() => (string?)(await Send(HttpMethod.Post, "/api/vision/away/exit"))?["say"] ?? "";

    public async Task<bool> Answer(string confirmId, bool approved) =>
        (bool?)(await Send(HttpMethod.Post, $"/api/chat/confirm/{Uri.EscapeDataString(confirmId)}",
            new JsonObject { ["approved"] = approved }))?["ok"] ?? false;

    /// Away mode is switched by set phrases, which Luna answers without the language model.
    public async Task<string> Say(string phrase)
    {
        var text = new StringBuilder();
        var full = "";
        using var cancel = new CancellationTokenSource(TimeSpan.FromSeconds(30));
        await foreach (var e in Ask(phrase, 0, true, cancel.Token))
            if (e.Kind == "delta") text.Append(e.Text); else if (e.Kind == "full") full = e.Text;
        return text.Length > 0 ? text.ToString() : full;
    }

    public async IAsyncEnumerable<ChatEvent> Ask(string message, int conversation, bool temporary,
        [System.Runtime.CompilerServices.EnumeratorCancellation] CancellationToken cancel)
    {
        var body = new JsonObject { ["message"] = message, ["temporary"] = temporary };
        if (conversation > 0) body["conversation_id"] = conversation;
        using var request = new HttpRequestMessage(HttpMethod.Post, Url("/api/chat/stream")) { Content = JsonContent.Create<JsonNode>(body) };
        using var response = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, cancel);
        response.EnsureSuccessStatusCode();
        using var reader = new StreamReader(await response.Content.ReadAsStreamAsync(cancel));
        while (await reader.ReadLineAsync(cancel) is { } line)
        {
            if (!line.StartsWith("data:")) continue;
            JsonNode? j;
            try { j = JsonNode.Parse(line[5..]); } catch (System.Text.Json.JsonException) { continue; }
            var content = j?["content"]?.ToString() ?? "";
            switch ((string?)j?["type"])
            {
                case "meta": yield return new("meta", Conversation: (int?)j["conversation_id"] ?? 0); break;
                case "message_delta": yield return new("delta", content); break;
                case "message_part": yield return new("full", content); break;
                case "confirmation_required":
                    yield return new("confirm", j["message"]?.ToString() ?? "Luna wants to do something.", j["confirm_id"]?.ToString() ?? ""); break;
                case "error": yield return new("error", content.Length > 0 ? content : j["message"]?.ToString() ?? "Luna had an error."); break;
                case "done": yield break;
            }
        }
    }
}
