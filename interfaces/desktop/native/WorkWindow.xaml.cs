using System.Windows;
using System.Windows.Controls;

namespace LunaDesk;

public partial class WorkWindow : Window
{
    private List<SavedWindow> windows;

    public WorkWindow(WorkSetup setup)
    {
        InitializeComponent();
        windows = setup.Windows;
        Sites.Text = string.Join(Environment.NewLine, setup.Sites);
        Fill();
    }

    private void Fill()
    {
        Apps.Children.Clear();
        foreach (var w in windows)
            Apps.Children.Add(new CheckBox
            {
                Content = w.Name, IsChecked = w.Include, Margin = new Thickness(0, 0, 8, 14),
                Tag = w.Maximized ? "Maximized" : $"{w.Right - w.Left} by {w.Bottom - w.Top}",
            });
    }

    private void OnGrab(object sender, RoutedEventArgs e)
    {
        windows = WorkSetup.Capture();
        Fill();
        if (windows.Count == 0) Complain("No app windows are open.");
        else Problem.Visibility = Visibility.Collapsed;
    }

    private void Complain(string text) { Problem.Text = text; Problem.Visibility = Visibility.Visible; }

    private void OnCancel(object sender, RoutedEventArgs e) => Close();

    private void OnSave(object sender, RoutedEventArgs e)
    {
        var sites = Sites.Text.Split('\n', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)
            .Select(s => s.Contains("://") ? s : "https://" + s).ToList();
        if (sites.FirstOrDefault(s => !WorkSetup.ValidSite(s)) is { } bad) { Complain($"Check this website address: {bad}"); return; }
        var switches = Apps.Children.OfType<CheckBox>().ToList();
        for (var i = 0; i < windows.Count; i++) windows[i].Include = switches[i].IsChecked == true;
        new WorkSetup { Windows = windows, Sites = sites }.Save();
        Log.Write($"work setup saved: {windows.Count(w => w.Include)} windows, {sites.Count} sites");
        Close();
    }
}
