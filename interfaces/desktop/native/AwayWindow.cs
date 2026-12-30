using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Threading;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.Wpf;

namespace LunaDesk;

/// Luna's away clock over the main screen. A click is handled by the page; a key does the same from here.
public sealed class AwayWindow : Window
{
    private readonly LunaApi api;
    private readonly WebView2 web = new() { DefaultBackgroundColor = System.Drawing.Color.Black };
    private readonly TextBlock plain = new()
    {
        Foreground = new SolidColorBrush(Color.FromRgb(0xF4, 0xF3, 0xEF)), FontSize = 120, FontWeight = FontWeights.Light, TextAlignment = TextAlignment.Center,
        HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(80),
    };
    private readonly DispatcherTimer timer = new() { Interval = TimeSpan.FromSeconds(1) };
    private readonly DateTime opened = DateTime.UtcNow;
    private bool leaving;

    public AwayWindow(LunaApi api, Uri page)
    {
        this.api = api;
        Title = "Luna Away";
        WindowStyle = WindowStyle.None;
        ResizeMode = ResizeMode.NoResize;
        ShowInTaskbar = false;
        Topmost = true;
        Background = Brushes.Black;
        Content = new Grid { Children = { plain, web } };
        web.Visibility = Visibility.Hidden;
        SourceInitialized += (_, _) =>
        {
            var b = System.Windows.Forms.Screen.PrimaryScreen!.Bounds;
            Pc.SetWindowPos(new WindowInteropHelper(this).Handle, -1, b.Left, b.Top, b.Width, b.Height, 0x0040);
        };
        Loaded += async (_, _) => { Activate(); Pc.KeepScreenOn(true); await Open(page); };
        Closed += (_, _) => { timer.Stop(); web.Dispose(); Pc.KeepScreenOn(false); };
        PreviewKeyDown += (_, e) => { if (!e.IsRepeat) _ = Back(); };
        plain.MouseDown += (_, _) => _ = Back();
        timer.Tick += (_, _) => plain.Text = DateTime.Now.ToShortTimeString();
        plain.Text = DateTime.Now.ToShortTimeString();
        timer.Start();
    }

    private async Task Open(Uri page)
    {
        try
        {
            var environment = await CoreWebView2Environment.CreateAsync(null, Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "LunaDesk", "WebView"));
            await web.EnsureCoreWebView2Async(environment);
            var core = web.CoreWebView2;
            core.Settings.AreDefaultContextMenusEnabled = core.Settings.AreDevToolsEnabled = core.Settings.IsStatusBarEnabled = false;
            core.NavigationStarting += (_, e) => e.Cancel = !Uri.TryCreate(e.Uri, UriKind.Absolute, out var u) || u.Host != page.Host;
            core.NewWindowRequested += (_, e) => e.Handled = true;
            core.WindowCloseRequested += (_, _) => Close();
            core.NavigationCompleted += (_, e) =>
            {
                Log.Write(e.IsSuccess ? "away clock shown" : $"away page failed ({e.WebErrorStatus}), using the plain clock");
                if (e.IsSuccess && !leaving) web.Visibility = Visibility.Visible;
            };
            core.Navigate(page.ToString());
        }
        catch (Exception e) { Log.Write($"plain clock: {e.Message}"); }   // closed while loading, or no WebView2
    }

    private async Task Back()
    {
        if (leaving || DateTime.UtcNow - opened < TimeSpan.FromSeconds(3)) return;   // a key already on its way doesn't count
        leaving = true;
        timer.Stop();
        web.Visibility = Visibility.Hidden;
        plain.FontSize = 40;
        plain.Text = "Welcome back";
        var wait = 1800;
        try
        {
            var say = await api.ExitAway();
            if (say.Length > 0) { plain.Text = say; wait = 6500; }
        }
        catch (Exception e) when (e is HttpRequestException or OperationCanceledException) { plain.Text = "Welcome back. Luna can't be reached right now."; wait = 3000; }
        await Task.Delay(wait);
        Close();
    }
}
