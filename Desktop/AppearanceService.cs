using Microsoft.Win32;
using System.Windows;
using System.Windows.Media;
using Wpf.Ui.Appearance;
using Wpf.Ui.Controls;

namespace Artakalan.Desktop;

public static class AppearanceService
{
    public static bool IsDark { get; private set; }
    public static void Apply(string choice)
    {
        bool dark = choice == "dark";
        if (choice == "system")
        {
            try { dark = Convert.ToInt32(Registry.GetValue(@"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "AppsUseLightTheme", 1)) == 0; }
            catch (Exception e) when (e is System.Security.SecurityException or UnauthorizedAccessException or System.IO.IOException) { dark = false; }
        }
        IsDark = dark;
        var theme = dark ? ApplicationTheme.Dark : ApplicationTheme.Light;
        ApplicationThemeManager.Apply(theme, WindowBackdropType.None, false);
        ApplicationAccentColorManager.Apply(dark ? Color.FromRgb(91, 195, 210) : Color.FromRgb(12, 107, 122), theme, false, false);
        // Rebind the library's cached button aliases after changing the accent.
        var resources = Application.Current.Resources;
        foreach (var (alias, source) in new[] {
            ("AccentButtonBackground", "AccentFillColorDefault"),
            ("AccentButtonBackgroundPointerOver", "AccentFillColorSecondary"),
            ("AccentButtonBackgroundPressed", "AccentFillColorTertiary"),
            ("AccentButtonForeground", "TextOnAccentFillColorPrimary"),
            ("AccentButtonForegroundPointerOver", "TextOnAccentFillColorPrimary"),
            ("AccentButtonForegroundPressed", "TextOnAccentFillColorSecondary") })
            resources[alias] = new SolidColorBrush((Color)resources[source]);
        var colors = new Dictionary<string, string[]> {
            ["Ink"] = ["#172B35", "#E8F0F4"], ["Muted"] = ["#526775", "#ACBFCC"],
            ["Line"] = ["#DFE6EC", "#354650"], ["Canvas"] = ["#F3F6F8", "#172129"],
            ["Surface"] = ["#FFFFFF", "#202D36"], ["NavigationSurface"] = ["#EDF2F5", "#1C2A33"],
            ["TableHeaderSurface"] = ["#F9FBFC", "#25343F"], ["RowLine"] = ["#EDF1F4", "#30404A"],
            ["RowHover"] = ["#F4F8FA", "#293E49"], ["Selection"] = ["#E9F3F4", "#264552"],
            ["ProgressSurface"] = ["#E7F0F3", "#253E4C"], ["IconBrush"] = ["#527487", "#A7CBDE"],
            ["EvidenceIconBrush"] = ["#497584", "#9CCCDC"],
            ["RiskSafe"] = ["#3F755E", "#99D6B6"], ["RiskCaution"] = ["#85631F", "#EACB83"],
            ["RiskHigh"] = ["#AA4B40", "#F7AAA1"], ["RiskProtected"] = ["#57728A", "#ABCDE8"]
        };
        foreach (var (key, values) in colors)
            Application.Current.Resources[key] = new SolidColorBrush((Color)ColorConverter.ConvertFromString(values[dark ? 1 : 0]));
        // Confirmation dialogs use the application's surfaces instead of the library's neutral grey.
        resources["ContentDialogTopOverlay"] = resources["Surface"];
        resources["ContentDialogBackground"] = resources["NavigationSurface"];
        resources["ContentDialogSeparatorBorderBrush"] = resources["Line"];
    }
}
