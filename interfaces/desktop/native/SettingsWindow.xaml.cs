using System.Windows;

namespace LunaDesk;

public partial class SettingsWindow : Window
{
    private readonly Settings settings;

    public SettingsWindow(Settings settings)
    {
        this.settings = settings;
        InitializeComponent();
        Server.Text = settings.Server;
        Activity.IsChecked = settings.ShareActivity;
        Titles.IsChecked = settings.ShareTitles;
        Screens.IsChecked = settings.AllowScreens;
        Lock.IsChecked = settings.LockWhenLeaving;
        Startup.IsChecked = settings.StartAtSignIn;
    }

    private void OnCancel(object sender, RoutedEventArgs e) => Close();

    private void OnSave(object sender, RoutedEventArgs e)
    {
        settings.ShareActivity = Activity.IsChecked == true;
        settings.ShareTitles = Titles.IsChecked == true;
        settings.AllowScreens = Screens.IsChecked == true;
        settings.LockWhenLeaving = Lock.IsChecked == true;
        settings.StartAtSignIn = Startup.IsChecked == true;
        settings.Save();
        Log.Write("settings saved");
        Close();
    }
}
