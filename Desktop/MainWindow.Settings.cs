using Microsoft.Win32;
using System.IO;
using System.Windows;
using System.Windows.Controls;

namespace Artakalan.Desktop;

public partial class MainWindow
{
    private Preferences preferences = new();
    private string PreferencesPath => Path.Combine(engine.DataDir, "settings.json");

    private void InitializePreferences()
    {
        preferences = Preferences.Load(PreferencesPath);
        AppearanceService.Apply(preferences.Theme);
        ThemePicker.SelectedIndex = preferences.Theme switch { "dark" => 1, "system" => 2, _ => 0 };
        OnlineToggle.IsChecked = preferences.OnlineEnabled;
        ResearchOverview = new() { Phase = preferences.OnlineEnabled ? "not_started" : "disabled" };
        SystemEvents.UserPreferenceChanged += OnSystemPreferenceChanged;
        Closed += (_, _) => SystemEvents.UserPreferenceChanged -= OnSystemPreferenceChanged;
    }

    private void OnSystemPreferenceChanged(object sender, UserPreferenceChangedEventArgs args)
    {
        if (preferences.Theme == "system") Dispatcher.BeginInvoke(() => ApplyTheme("system", false));
    }

    private void ApplyTheme(string choice, bool save)
    {
        AppearanceService.Apply(choice);
        foreach (var item in items) item.RefreshTheme();
        foreach (var group in groups) group.Refresh();
        if (save) { preferences.Theme = choice; SavePreferences(); }
    }

    private void ThemeChanged(object sender, SelectionChangedEventArgs e)
    {
        if (initialized) ApplyTheme(ThemePicker.SelectedIndex switch { 1 => "dark", 2 => "system", _ => "light" }, true);
    }

    private void OnlineSettingChanged(object sender, RoutedEventArgs e)
    {
        if (!initialized) return;
        preferences.OnlineEnabled = OnlineToggle.IsChecked == true;
        if (!hasScan) ResearchOverview = new() { Phase = preferences.OnlineEnabled ? "not_started" : "disabled" };
        SavePreferences();
    }

    private void SavePreferences()
    {
        try { preferences.Save(PreferencesPath); }
        catch (Exception exc) when (exc is IOException or UnauthorizedAccessException) { ShowError(exc); }
    }
}
