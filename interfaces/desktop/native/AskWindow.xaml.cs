using System.Windows;
using System.Windows.Input;
using System.Windows.Threading;

namespace LunaDesk;

public partial class AskWindow : Window
{
    private readonly LunaApi api;
    private readonly DispatcherTimer countdown = new() { Interval = TimeSpan.FromSeconds(1) };
    private int conversation, secondsLeft;
    private string confirmId = "";
    private bool busy;

    public AskWindow(LunaApi api)
    {
        this.api = api;
        InitializeComponent();
        countdown.Tick += (_, _) =>
        {
            if (--secondsLeft <= 0) EndConfirm(); else Countdown.Text = $"No in {secondsLeft}s";
        };
        // Clicking elsewhere hides it, unless Luna is waiting for a Yes or No.
        Deactivated += (_, _) => { if (confirmId == "" && IsVisible) Hide(); };
        Closing += (_, e) => { e.Cancel = true; Hide(); };
        PreviewKeyDown += (_, e) => { if (e.Key == Key.Escape) { Hide(); e.Handled = true; } };
    }

    public void Open()
    {
        if (IsVisible && IsActive) { Hide(); return; }
        var area = SystemParameters.WorkArea;
        Left = area.Left + (area.Width - Width) / 2;
        Top = area.Top + area.Height * 0.2;
        Show();
        Activate();
        Input.Focus();
        Input.SelectAll();
    }

    private void OnText(object sender, RoutedEventArgs e) => Hint.Visibility = Input.Text == "" ? Visibility.Visible : Visibility.Collapsed;

    private async void OnKey(object sender, KeyEventArgs e)
    {
        if (e.Key != Key.Enter || Keyboard.Modifiers.HasFlag(ModifierKeys.Shift)) return;
        e.Handled = true;
        var text = Input.Text.Trim();
        if (text == "" || busy) return;
        busy = true;
        Input.Clear();
        Question.Text = text;
        Reply.Text = "Thinking...";
        Results.Visibility = Visibility.Visible;
        var reply = "";
        var note = "";
        try
        {
            using var cancel = new CancellationTokenSource(TimeSpan.FromMinutes(5));
            await foreach (var x in api.Ask(text, conversation, false, cancel.Token))
            {
                switch (x.Kind)
                {
                    case "meta": if (x.Conversation > 0) conversation = x.Conversation; break;
                    case "delta": reply += x.Text; break;
                    case "full": if (reply == "") reply = x.Text; break;
                    case "confirm": StartConfirm(x.Id, x.Text); break;
                    case "error": note = x.Text; break;
                }
                if (reply != "") Reply.Text = Clean(reply);
            }
            if (reply == "" && note == "") note = "Luna sent no reply.";
        }
        catch (Exception x) when (x is HttpRequestException or OperationCanceledException or IOException)
        {
            note = "Couldn't reach Luna. Check that Tailscale is on.";
            Log.Write($"ask failed: {x.Message}");
        }
        EndConfirm();
        if (note != "") reply += (reply == "" ? "" : "\n\n") + note;
        Reply.Text = Clean(reply);
        busy = false;
    }

    /// Hides Luna's widget markers and bold marks; this box shows plain text.
    private static string Clean(string s) => System.Text.RegularExpressions.Regex.Replace(s, "<!--.*?(-->|$)", "", System.Text.RegularExpressions.RegexOptions.Singleline).Replace("**", "").Trim();

    private void StartConfirm(string id, string message)
    {
        confirmId = id;
        ConfirmText.Text = Clean(message);
        secondsLeft = 28;     // Luna stops waiting after 30
        Countdown.Text = $"No in {secondsLeft}s";
        Confirm.Visibility = Visibility.Visible;
        if (!IsVisible) Open();
        No.Focus();
        countdown.Start();
    }

    private void EndConfirm()
    {
        countdown.Stop();
        confirmId = "";
        Confirm.Visibility = Visibility.Collapsed;
    }

    private async Task Answer(bool yes)
    {
        var id = confirmId;
        if (id == "") return;
        EndConfirm();
        try { Log.Write($"approval {(yes ? "yes" : "no")}: {(await api.Answer(id, yes) ? "ok" : "too late")}"); }
        catch (Exception e) when (e is HttpRequestException or OperationCanceledException) { Log.Write($"approval failed: {e.Message}"); }
    }

    private void OnYes(object sender, RoutedEventArgs e) => _ = Answer(true);
    private void OnNo(object sender, RoutedEventArgs e) => _ = Answer(false);

    private void OnFresh(object sender, RoutedEventArgs e)
    {
        if (busy) return;
        conversation = 0;
        Results.Visibility = Visibility.Collapsed;
        Input.Focus();
    }

    public void Demo()
    {
        Results.Visibility = Visibility.Visible;
        Question.Text = "What's on tomorrow, and can you message Sam that I'll be late?";
        Reply.Text = "You have a design review at 2:30 and nothing before noon.\n\nI've written a short message to Sam. Should I send it?";
        ConfirmText.Text = "Send to Sam on WhatsApp: \"Running about 15 minutes late.\"";
        Countdown.Text = "No in 24s";
        Confirm.Visibility = Visibility.Visible;
    }
}
