using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Media;
using Microsoft.Win32;
using Ui = Wpf.Ui.Controls;

namespace Artakalan.Desktop;

// Row actions, bulk selection, cleanup confirmation details and undo.
public partial class MainWindow
{
    private bool bulkSelecting;
    private string? undoBackupId;
    private List<Residual> undoItems = [];

    // Entries next to an installed/shared one probably belong to it; they are chosen one by one, never in bulk.
    private IEnumerable<Residual> VisibleCleanable => ResultsView.Cast<Residual>().Where(i => i.CanClean && i.Group is not { CanClean: false });
    public bool CanSelectVisible => !Busy && VisibleCleanable.Any();
    public bool? VisibleSelection
    {
        get
        {
            var visible = VisibleCleanable.ToList();
            var selected = visible.Count(i => i.Selected);
            return selected == 0 ? false : selected == visible.Count ? true : null;
        }
        // A binding (not Click) also serves the keyboard and assistive technology.
        // A partial selection is completed first, whatever value the checkbox proposes.
        set => SetSelected(VisibleCleanable, VisibleSelection != true);
    }
    public bool CanUndoClean => undoBackupId != null && Notice.IsOpen;

    private void InitializeUndo()
    {
        // The undo action sits beside the notice and leaves with it.
        DependencyPropertyDescriptor.FromProperty(Ui.InfoBar.IsOpenProperty, typeof(Ui.InfoBar)).AddValueChanged(Notice, (_, _) => Changed(nameof(CanUndoClean)));
    }

    private void SelectionChanged()
    {
        foreach (var property in new[] { nameof(SelectionLabel), nameof(CanCleanSelection), nameof(VisibleSelection), nameof(CanSelectVisible) }) Changed(property);
        foreach (var group in groups) if (group.HasHeader) group.Refresh();
    }

    private void SetSelected(IEnumerable<Residual> targets, bool value)
    {
        bulkSelecting = true;
        try { foreach (var item in targets.ToList()) item.Selected = value; }
        finally { bulkSelecting = false; }
        SelectionChanged();
    }

    private void ResultsKeyDown(object sender, KeyEventArgs e)
    {
        // A focused checkbox already handles Space itself.
        if (e.OriginalSource is ToggleButton) return;
        if (SelectedRow is AppGroup group && (e.Key == Key.Right && !group.IsExpanded || e.Key == Key.Left && group.IsExpanded))
        {
            ToggleGroup(group);
            e.Handled = true;
        }
        if (e.Key != Key.Space || Busy || e.OriginalSource is Button) return;
        if (SelectedRow is AppGroup { CanClean: true } selected) selected.Selected = selected.Selected != true;
        else if (CurrentItem is { CanClean: true } item) item.Selected = !item.Selected;
        else return;
        e.Handled = true;
    }

    private static Residual? MenuTarget(ContextMenu menu) => (menu.PlacementTarget as FrameworkElement)?.DataContext as Residual;

    private void RowMenuOpened(object sender, RoutedEventArgs e)
    {
        var menu = (ContextMenu)sender;
        if (MenuTarget(menu) is not { } item) return;
        foreach (var entry in menu.Items.OfType<MenuItem>())
        {
            if (entry.Tag is "select") { entry.Header = !item.CanClean ? "Korunuyor · seçilemez" : item.Selected ? "Seçimi kaldır" : "Temizleme için seç"; entry.IsEnabled = item.CanClean && !Busy; }
            if (entry.Tag is "open") entry.Header = item.ItemType == "registry" ? "Kayıt Defteri Düzenleyicisi'nde aç" : "Konumu aç";
            if (entry.Tag is "lookup") entry.IsEnabled = !Busy;
        }
    }

    private async void RowMenuClick(object sender, RoutedEventArgs e)
    {
        var entry = (MenuItem)sender;
        if (ItemsControl.ItemsControlFromItemContainer(entry) is not ContextMenu menu || MenuTarget(menu) is not { } item) return;
        switch (entry.Tag)
        {
            case "select": if (!Busy) item.Selected = !item.Selected; break;
            case "open": OpenLocation(item); break;
            case "copy": CopyPath(item); break;
            case "lookup": CurrentItem = item; await LookupAsync(item); break;
        }
    }

    private void CopyPath(Residual item)
    {
        try { Clipboard.SetText(item.Path); StatusLabel = "Konum panoya kopyalandı."; }
        catch (Exception exc) { ShowError(exc); }
    }

    private void OpenLocationClick(object sender, RoutedEventArgs e) { if (CurrentItem != null) OpenLocation(CurrentItem); }

    private void OpenLocation(Residual item)
    {
        try
        {
            var windows = Environment.GetFolderPath(Environment.SpecialFolder.Windows);
            if (item.ItemType == "registry")
            {
                // The editor opens at its own “last key” preference.
                using (var key = Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\Applets\Regedit"))
                    key.SetValue("LastKey", FullRegistryPath(item.Path));
                Process.Start(new ProcessStartInfo(Path.Combine(windows, "regedit.exe"), "-m") { UseShellExecute = true });
                StatusLabel = "Kayıt Defteri Düzenleyicisi açıldı.";
                return;
            }
            var path = Path.GetFullPath(item.Path);
            if (path.Contains('"') || (!Directory.Exists(path) && !File.Exists(path)))
            {
                ShowNotice("Konum bulunamadı", "Bu öğe artık yerinde değil. Güncel sonuçlar için yeni bir tarama başlatın.", Ui.InfoBarSeverity.Warning);
                return;
            }
            Process.Start(new ProcessStartInfo(Path.Combine(windows, "explorer.exe"), $"/select,\"{path}\"") { UseShellExecute = false });
            StatusLabel = "Konum Dosya Gezgini'nde açıldı.";
        }
        catch (Exception exc) { ShowError(exc); }
    }

    internal static string FullRegistryPath(string path)
    {
        var parts = path.Split('\\', 2);
        var hive = parts[0].ToUpperInvariant() switch { "HKCU" => "HKEY_CURRENT_USER", "HKLM" => "HKEY_LOCAL_MACHINE", "HKCR" => "HKEY_CLASSES_ROOT", var other => other };
        return parts.Length > 1 ? hive + "\\" + parts[1] : hive;
    }

    internal static string CleanSummary(IReadOnlyCollection<Residual> selected)
    {
        var risks = selected.GroupBy(i => i.RiskOrder).OrderByDescending(g => g.Key)
            .Select(g => $"{g.Count()} " + g.Key switch { 0 => "düşük risk", 2 => "yüksek risk", _ => "incelenecek" });
        return $"{selected.Count} öğe · {Residual.FormatSize(selected.Sum(i => i.Size ?? 0))} · {string.Join(" · ", risks)}";
    }

    private string BackupSpaceNote(IEnumerable<Residual> selected)
    {
        try
        {
            var drive = new DriveInfo(Path.GetPathRoot(Path.GetFullPath(engine.DataDir))!);
            var needed = selected.Where(i => i.ItemType != "registry").Sum(i => i.Size ?? 0);
            var free = drive.AvailableFreeSpace;
            return $"\n\nYedek {drive.Name.TrimEnd('\\')} sürücüsüne alınacak; {Residual.FormatSize(free)} boş alan var."
                + (needed > free ? " Seçiminiz için yeterli değil; yer açın veya daha az öğe seçin." : "");
        }
        catch (Exception exc) when (exc is IOException or UnauthorizedAccessException or ArgumentException) { return ""; }
    }

    // Riskiest entries first, so they are read before the list is scrolled.
    private static FrameworkElement CleanDetails(IEnumerable<Residual> selected)
    {
        var list = new ListBox { MaxHeight = 232, Padding = new Thickness(4), FontSize = 12, HorizontalContentAlignment = HorizontalAlignment.Stretch };
        ScrollViewer.SetHorizontalScrollBarVisibility(list, ScrollBarVisibility.Disabled);
        AutomationProperties.SetName(list, "Temizlenecek öğeler");
        foreach (var item in selected.OrderByDescending(i => i.RiskOrder).ThenByDescending(i => i.Size ?? 0))
        {
            var title = new TextBlock { Text = item.Title, FontSize = 13, FontWeight = FontWeights.SemiBold, TextTrimming = TextTrimming.CharacterEllipsis };
            var state = new TextBlock { Text = $"{item.SizeLabel}  ·  {item.RiskLabel}", FontSize = 12, Foreground = item.RiskBrush, Margin = new Thickness(12, 0, 0, 0) };
            DockPanel.SetDock(state, Dock.Right);
            var path = new TextBlock { Text = item.Path, FontSize = 11, TextTrimming = TextTrimming.CharacterEllipsis, ToolTip = item.Path, Margin = new Thickness(0, 3, 0, 0) };
            path.SetResourceReference(TextBlock.ForegroundProperty, "Muted");
            var entry = new ListBoxItem { Content = new StackPanel { Children = { new DockPanel { Children = { state, title } }, path } }, Padding = new Thickness(8, 6, 18, 6), HorizontalContentAlignment = HorizontalAlignment.Stretch };
            AutomationProperties.SetName(entry, $"{item}, {item.SizeLabel}, {item.Path}");
            list.Items.Add(entry);
        }
        return list;
    }

    private void OfferUndo(string? backupId, List<Residual> removed)
    {
        undoBackupId = removed.Count > 0 ? backupId : null;
        undoItems = undoBackupId == null ? [] : removed;
        Changed(nameof(CanUndoClean));
    }

    private async void UndoCleanClick(object sender, RoutedEventArgs e)
    {
        if (Busy || undoBackupId is not { } backupId) return;
        if (await RestoreAsync(backupId, $"Son temizlik · {undoItems.Count} öğe", undoItems.Select(i => i.Path))) ReturnCleanedItems();
    }

    private async void ReturnCleanedItems()
    {
        var restored = undoItems;
        foreach (var item in undoItems) { item.Selected = false; item.PropertyChanged += ItemChanged; items.Add(item); }
        OfferUndo(null, []);
        RefreshStats();
        await AddToSavedScan(restored);
    }

    // The library draws these buttons without a name; screen readers need one.
    private void NameTitleBarButtons()
    {
        void Visit(DependencyObject parent)
        {
            for (var index = 0; index < VisualTreeHelper.GetChildrenCount(parent); index++)
            {
                var child = VisualTreeHelper.GetChild(parent, index);
                if (child is Ui.TitleBarButton button)
                    AutomationProperties.SetName(button, button.ButtonType switch { Ui.TitleBarButtonType.Minimize => "Simge durumuna küçült", Ui.TitleBarButtonType.Close => "Kapat", Ui.TitleBarButtonType.Help => "Yardım", _ => "Ekranı kapla veya geri yükle" });
                Visit(child);
            }
        }
        Visit(WindowTitleBar);
    }
}
