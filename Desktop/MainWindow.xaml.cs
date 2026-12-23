using System.Collections.ObjectModel;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.CompilerServices;
using System.Text;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Data;
using System.Windows.Input;
using System.Windows.Media;
using Microsoft.Win32;
using Ui = Wpf.Ui.Controls;

namespace Artakalan.Desktop;

public partial class MainWindow : Ui.FluentWindow, INotifyPropertyChanged
{
    private readonly EngineClient engine = new();
    private readonly ObservableCollection<Residual> items = [];
    public ObservableCollection<Backup> Backups { get; } = [];
    public ICollectionView ResultsView { get; }
    private bool initialized, busy, hasScan;
    private string kind = "all", query = "";
    private int risk;
    private CancellationTokenSource? scanCancellation;
    private Residual? currentItem;
    private string scanHeading = "Dosya ve kayıt defteri taraması", scanDescription = "Dosya sistemi + kayıt defteri · Hiçbir öğe otomatik silinmez.";
    private string statusLabel = "Hazır · İlk adım, neyin kaldığını görmek.", privilegeLabel = "Standart kullanıcı";
    private double progress;
    public event PropertyChangedEventHandler? PropertyChanged;
    public bool SelfTestMode { get; set; }
    public bool Busy { get => busy; private set { busy = value; Changed(); Changed(nameof(NotBusy)); Changed(nameof(CanCleanSelection)); Changed(nameof(CanSelectVisible)); Changed(nameof(CanShowOnlineSources)); } }
    public bool NotBusy => !Busy;
    public double Progress { get => progress; private set { progress = value; Changed(); } }
    public string ScanHeading { get => scanHeading; private set { scanHeading = value; Changed(); } }
    public string ScanDescription { get => scanDescription; private set { scanDescription = value; Changed(); } }
    public string StatusLabel { get => statusLabel; private set { statusLabel = value; Changed(); } }
    public string PrivilegeLabel { get => privilegeLabel; private set { privilegeLabel = value; Changed(); } }
    public string MachineLabel => Environment.MachineName.ToUpperInvariant();
    public int TotalCount => items.Count;
    public int IdentifiedCount => items.Count(i => i.Confidence >= .6 && (!string.IsNullOrWhiteSpace(i.AppName) || !string.IsNullOrWhiteSpace(i.CompanyName)));
    public string TotalSize => Residual.FormatSize(items.Sum(i => i.Size ?? 0));
    public string SummaryLabel
    {
        get
        {
            if (!hasScan) return "Dosyalar ve uygulama kayıtları birlikte incelenir.";
            var visible = ResultsView.Cast<Residual>().Count();
            return (visible == TotalCount ? $"{TotalCount} inceleme adayı" : $"{visible}/{TotalCount} öğe gösteriliyor") + $" · {IdentifiedCount} sahiplik eşleşmesi · {TotalSize}";
        }
    }
    public bool HasItems => items.Count > 0;
    public string SelectionLabel
    {
        get
        {
            var selected = items.Where(i => i.Selected).ToList();
            if (selected.Count == 0) return "Henüz seçim yapılmadı";
            var visibility = SelectionUnderCurrentFilter(selected.Count);
            return $"{selected.Count} seçili{visibility.FilterSuffix} · {Residual.FormatSize(selected.Sum(i => i.Size ?? 0))}";
        }
    }

    private SelectionDisclosure SelectionUnderCurrentFilter(int count) =>
        new(count, ResultsView.Cast<Residual>().Count(item => item.Selected));
    public bool CanCleanSelection => !Busy && items.Any(i => i.Selected);
    public string BackupSummary => Backups.Count == 0 ? "Henüz bir yedek bulunmuyor." : $"{Backups.Count} yedek · {Residual.FormatSize(Backups.Sum(b => b.Size))}";
    public string EmptyTitle => !hasScan ? "İlk taramaya hazır." : items.Count == 0 ? "İnceleme adayı bulunamadı." : "Bu filtrede sonuç yok.";
    public string EmptyDescription => !hasScan ? "Yeni tarama ile uygulamaların geride bıraktığı izleri araştırın." : items.Count == 0 ? "Son taramada listelenecek dosya veya kayıt bulunmadı." : "Arama metnini veya filtreleri değiştirerek diğer öğelere bakabilirsiniz.";

    public Residual? CurrentItem
    {
        get => currentItem;
        set
        {
            currentItem = value;
            Changed();
            if (selectedRow is not AppGroup || value != null) { selectedRow = value; Changed(nameof(SelectedRow)); }
            if (!initialized) return;
            DetailPane.Visibility = value == null ? Visibility.Collapsed : Visibility.Visible;
            DetailColumn.Width = new GridLength(value == null ? 0 : 330);
            SplitterColumn.Width = new GridLength(value == null ? 0 : 14);
            if (value != null && SystemParameters.ClientAreaAnimation)
                DetailPane.BeginAnimation(OpacityProperty, new System.Windows.Media.Animation.DoubleAnimation(.35, 1, TimeSpan.FromMilliseconds(160)));
        }
    }

    public MainWindow()
    {
        ResultsView = CollectionViewSource.GetDefaultView(items);
        ResultsView.Filter = Filter;
        InitializeComponent();
        InitializeUndo();
        InitializePreferences();
        InitializeGrouping();
        DataContext = this;
        initialized = true;
        SetPage(0);
        RefreshView();
    }

    private void Changed([CallerMemberName] string? name = null) => PropertyChanged?.Invoke(this, new(name));
    private bool Filter(object obj)
    {
        var item = (Residual)obj;
        if (onlineSourcesOnly && item.OnlineSources.Count == 0) return false;
        if (kind != "all" && item.ItemType != kind) return false;
        if (risk == 4 && item.CanClean) return false;
        // Protected entries are labelled “Korunuyor”; they belong only to their own filter.
        if (risk is >= 1 and <= 3 && !item.CanClean) return false;
        if (risk is >= 1 and <= 3 && item.RiskLevel != new[] { "", "safe", "caution", "risky" }[risk]) return false;
        return string.IsNullOrWhiteSpace(query) || new[] { item.Title, item.Name, item.CompanyLabel, item.Path }.Any(s => s.Contains(query, StringComparison.OrdinalIgnoreCase));
    }

    private void RefreshView()
    {
        UpdateGroupVisibility();
        ResultsView.Refresh();
        BuildRows();
        EmptyResults.Visibility = ResultsView.IsEmpty ? Visibility.Visible : Visibility.Collapsed;
        Changed(nameof(EmptyTitle)); Changed(nameof(EmptyDescription));
        Changed(nameof(SummaryLabel)); SelectionChanged();
    }

    private void RefreshStats()
    {
        RebuildGroups();
        if (hasScan) ResearchOverview = OnlineResearchOverview.FromItems(items);
        foreach (var property in new[] { nameof(SummaryLabel), nameof(HasItems), nameof(SelectionLabel), nameof(CanCleanSelection) }) Changed(property);
        RefreshView();
    }

    private void LoadResult(ScanResult result)
    {
        foreach (var old in items) old.PropertyChanged -= ItemChanged;
        items.Clear();
        foreach (var item in result.Items) { item.Selected = false; item.PropertyChanged += ItemChanged; items.Add(item); }
        hasScan = true;
        onlineSourcesOnly = false;
        OfferUndo(null, []);
        Changed(nameof(SourceFilterLabel));
        CurrentItem = null;
        RefreshStats();
    }

    private void ItemChanged(object? sender, PropertyChangedEventArgs args)
    {
        if (args.PropertyName == nameof(Residual.Selected) && !bulkSelecting) SelectionChanged();
    }

    private async void WindowLoaded(object sender, RoutedEventArgs e)
    {
        NameTitleBarButtons();
        if (SelfTestMode) return;
        try
        {
            var last = Path.Combine(engine.DataDir, "last_scan.json");
            if (File.Exists(last))
            {
                try
                {
                    var result = JsonSerializer.Deserialize<ScanResult>(await File.ReadAllTextAsync(last));
                    if (result != null) { LoadResult(result); ScanHeading = "Son incelemeniz burada."; ScanDescription = "Güncel sonuçlar için yeni bir tarama başlatabilirsiniz."; StatusLabel = $"Son tarama · {File.GetLastWriteTime(last):dd MMMM yyyy, HH:mm} · {items.Count} öğe"; }
                }
                catch (JsonException) { StatusLabel = "Önceki tarama okunamadı. Yeni bir tarama başlatabilirsiniz."; }
            }
            var status = await engine.RunAsync(new { command = "status" });
            PrivilegeLabel = status.GetProperty("admin").GetBoolean() ? "Yönetici olarak çalışıyor" : "Standart kullanıcı";
        }
        catch (Exception exc) { ShowError(exc); }
    }

    private void SetBusy(bool value, bool scanning = false)
    {
        Busy = value;
        ScanButton.IsEnabled = !value;
        CancelButton.Visibility = value && scanning ? Visibility.Visible : Visibility.Collapsed;
        CancelButton.IsEnabled = true;
    }

    private async void StartScanClick(object sender, RoutedEventArgs e)
    {
        if (Busy) return;
        SetPage(0);
        scanCancellation = new CancellationTokenSource();
        SetBusy(true, true);
        ResearchOverview = new() { Phase = preferences.OnlineEnabled ? "queued" : "disabled" };
        ScanHeading = "İzler araştırılıyor…";
        ScanDescription = "Windows kurulum kayıtları hazırlanıyor.";
        Progress = 0;
        try
        {
            var result = await engine.RunAsync(new { command = "scan", online_enabled = preferences.OnlineEnabled }, OnEngineUpdate, scanCancellation.Token);
            var scan = result.Deserialize<ScanResult>() ?? throw new InvalidOperationException("Tarama sonucu okunamadı.");
            LoadResult(scan);
            Progress = 100;
            ScanHeading = "İncelemeye hazır.";
            ScanDescription = $"{scan.Items.Count} aday bulundu · {scan.Duration:0.0} saniye · Seçim size ait.";
            StatusLabel = $"Tarama tamamlandı · {DateTime.Now:HH:mm} · Sonuçlar inceleme adayıdır.";
        }
        catch (OperationCanceledException) { ResearchOverview = OnlineResearchOverview.FromItems(items); ResearchOverview.ContextNote = "Tarama durduruldu; özet önceki sonuçlarınıza aittir."; Changed(nameof(ResearchOverview)); ScanHeading = "Tarama durduruldu."; ScanDescription = "Önceki sonuçlarınız korundu. İstediğiniz zaman yeniden başlatın."; StatusLabel = "Tarama iptal edildi · Hiçbir öğe değiştirilmedi."; }
        catch (Exception exc) { ResearchOverview = OnlineResearchOverview.FromItems(items); ResearchOverview.ContextNote = "Yeni tarama tamamlanamadı; özet önceki sonuçlarınıza aittir."; Changed(nameof(ResearchOverview)); ScanHeading = "Tarama tamamlanamadı."; ScanDescription = "Ayrıntıları kontrol edip yeniden deneyebilirsiniz."; ShowError(exc); }
        finally { scanCancellation.Dispose(); scanCancellation = null; SetBusy(false); }
    }

    private void OnEngineUpdate(string type, JsonElement data)
    {
        if (type == "event") { ScanDescription = data.GetString() ?? ""; StatusLabel = ScanDescription; return; }
        if (type != "progress") return;
        Progress = data.GetProperty("percent").GetDouble();
        var phase = data.GetProperty("status").GetString();
        if (phase == "researching" && data.TryGetProperty("online_summary", out var summary) && summary.ValueKind == JsonValueKind.Object)
        {
            var overview = summary.Deserialize<OnlineResearchOverview>();
            if (overview != null) { overview.Phase = "running"; ResearchOverview = overview; }
        }
        var count = data.GetProperty("items_found").GetInt32();
        ScanHeading = phase switch { "inventory" => "Yüklü uygulamalar okunuyor…", "identifying" => "Her izin sahibi araştırılıyor…", "researching" => "İnternet kaynakları araştırılıyor…", "completed" => "Sonuçlar hazırlanıyor…", _ => "Dosyalar ve kayıtlar taranıyor…" };
        var path = data.GetProperty("current_path").GetString() ?? "";
        ScanDescription = phase == "researching" ? $"İnternet araştırması · {path}" : $"%{Progress:0} · {count} aday" + (phase == "identifying" ? " · Dosya bilgileri ve imzalar inceleniyor" : "");
        StatusLabel = path.Length > 170 ? "…" + path[^170..] : path;
    }

    private void CancelClick(object sender, RoutedEventArgs e)
    {
        if (scanCancellation == null) return;
        CancelButton.IsEnabled = false;
        scanCancellation.Cancel();
    }

    private void KindChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!initialized) return;
        kind = KindFilter.SelectedIndex switch { 1 => "file", 2 => "registry", _ => "all" };
        RefreshView();
    }
    private void SearchChanged(object sender, TextChangedEventArgs e)
    {
        if (!initialized) return;
        query = SearchBox.Text.Trim();
        RefreshView();
    }
    private void RiskChanged(object sender, SelectionChangedEventArgs e) { if (initialized) { risk = RiskFilter.SelectedIndex; RefreshView(); } }
    private void ClearSelectionClick(object sender, RoutedEventArgs e) => SetSelected(items, false);
    private void CloseDetailClick(object sender, RoutedEventArgs e) => CurrentItem = null;
    private void CopyPathClick(object sender, RoutedEventArgs e)
    {
        if (CurrentItem != null) CopyPath(CurrentItem);
    }

    private async void CleanClick(object sender, RoutedEventArgs e)
    {
        if (!CanCleanSelection) return;
        var selected = items.Where(i => i.Selected).ToList();
        var visibility = SelectionUnderCurrentFilter(selected.Count);
        var confirmed = await ConfirmAsync("Seçiminizi inceleyin", CleanSummary(selected),
            "Seçtiğiniz öğeler önce yedeklenecek, ardından silinecek. Sahiplik bilgisi, öğenin gereksiz olduğunu tek başına kanıtlamaz." + BackupSpaceNote(selected) + visibility.ConfirmationNote,
            CleanDetails(selected), "Yedekle ve temizle");
        if (!confirmed) return;
        SetBusy(true);
        ScanHeading = "Seçiminiz yedekleniyor…";
        ScanDescription = "Yedekleme tamamlanmadan silme başlamaz.";
        Progress = 0;
        try
        {
            var result = await engine.RunAsync(new { command = "clean", items = selected }, OnEngineUpdate);
            var cleaned = result.GetProperty("results").EnumerateArray().Where(r => r.GetProperty("success").GetBoolean()).Select(r => r.GetProperty("item_id").GetString()).ToHashSet();
            var removed = items.Where(i => cleaned.Contains(i.Id)).ToList();
            foreach (var item in removed) { item.PropertyChanged -= ItemChanged; items.Remove(item); }
            CurrentItem = null;
            RefreshStats();
            var failed = result.GetProperty("total_failed").GetInt32();
            ScanHeading = cleaned.Count > 0 ? "Temizleme tamamlandı." : "Hiçbir öğe temizlenemedi.";
            ScanDescription = $"{cleaned.Count} öğe temizlendi · {failed} öğe silinemedi · "
                + SpaceLabel(result.GetProperty("space_freed").GetInt64(), result.GetProperty("space_in_backup").GetInt64());
            StatusLabel = "Yedek alındı · Yedekler sayfasından geri yükleyebilirsiniz.";
            ShowNotice(failed > 0 ? "Bazı öğeler silinemedi" : "Temizleme tamamlandı", failed > 0
                ? ScanDescription + "\n" + string.Join("\n", result.GetProperty("results").EnumerateArray().Where(r => !r.GetProperty("success").GetBoolean()).Select(r => r.GetProperty("error").GetString()))
                : ScanDescription, failed > 0 ? Ui.InfoBarSeverity.Warning : Ui.InfoBarSeverity.Success);
            OfferUndo(result.GetProperty("backup_id").GetString(), removed);
        }
        catch (Exception exc) { ScanHeading = "Temizleme tamamlanamadı."; ScanDescription = "Ayrıntılar yukarıdaki bildirimde."; ShowError(exc); }
        finally { SetBusy(false); }
    }

    private async void ExportClick(object sender, RoutedEventArgs e)
    {
        if (!HasItems) return;
        var dialog = new SaveFileDialog { Title = "İnceleme raporunu kaydet", FileName = $"artakalan-{DateTime.Now:yyyy-MM-dd}", Filter = "JSON raporu (*.json)|*.json|CSV tablosu (*.csv)|*.csv", DefaultExt = ".json" };
        if (dialog.ShowDialog(this) != true) return;
        try
        {
            if (dialog.FilterIndex == 2)
            {
                static string Cell(string? value) { value ??= ""; if (value.Length > 0 && "=+-@\t\r".Contains(value[0])) value = "'" + value; return "\"" + value.Replace("\"", "\"\"") + "\""; }
                var lines = new List<string> { "Öğe;Uygulama;Şirket;Tür;Konum;Boyut;Güven;Risk;Kaynak" };
                lines.AddRange(items.Select(i => string.Join(";", new[] { i.Name, i.AppName, i.CompanyName, i.TypeLabel, i.Path, (i.Size ?? 0).ToString(), i.ConfidenceLabel, i.RiskLabel, i.SourceLabel }.Select(Cell))));
                await File.WriteAllLinesAsync(dialog.FileName, lines, new UTF8Encoding(true));
            }
            else await File.WriteAllTextAsync(dialog.FileName, JsonSerializer.Serialize(items, new JsonSerializerOptions { WriteIndented = true }), Encoding.UTF8);
            StatusLabel = $"Rapor kaydedildi · {dialog.FileName}";
        }
        catch (Exception exc) { ShowError(exc); }
    }

    private void SetPage(int page)
    {
        ScanPage.Visibility = page == 0 ? Visibility.Visible : Visibility.Collapsed;
        BackupsPage.Visibility = page == 1 ? Visibility.Visible : Visibility.Collapsed;
        GuidePage.Visibility = page == 2 ? Visibility.Visible : Visibility.Collapsed;
        SettingsPage.Visibility = page == 3 ? Visibility.Visible : Visibility.Collapsed;
        var nav = new[] { ScanNav, BackupsNav, GuideNav, SettingsNav };
        for (var index = 0; index < nav.Length; index++)
            nav[index].Appearance = index == page ? Ui.ControlAppearance.Secondary : Ui.ControlAppearance.Transparent;
    }
    private void ScanPageClick(object sender, RoutedEventArgs e) => SetPage(0);
    private async void BackupsPageClick(object sender, RoutedEventArgs e)
    {
        SetPage(1);
        try { await RefreshBackups(); }
        catch (Exception exc) { ShowError(exc); }
    }
    private async Task RefreshBackups()
    {
        var result = await engine.RunAsync(new { command = "backups" });
        Backups.Clear();
        foreach (var backup in result.Deserialize<List<Backup>>() ?? []) Backups.Add(backup);
        Changed(nameof(BackupSummary));
    }
    private void GuidePageClick(object sender, RoutedEventArgs e) => SetPage(2);
    private void SettingsPageClick(object sender, RoutedEventArgs e) => SetPage(3);
    private void OpenBackupFolderClick(object sender, RoutedEventArgs e)
    {
        try { var path = Path.Combine(engine.DataDir, "backups"); Directory.CreateDirectory(path); Process.Start(new ProcessStartInfo(path) { UseShellExecute = true }); }
        catch (Exception exc) { ShowError(exc); }
    }

    private async void RestoreClick(object sender, RoutedEventArgs e)
    {
        if (Busy || ((Button)sender).Tag is not Backup backup) return;
        if (await RestoreAsync(backup.Id, backup.DateLabel + " · " + backup.Count + " öğe", backup.ReadableSummary) && backup.Id == undoBackupId) ReturnCleanedItems();
    }

    private async Task<bool> RestoreAsync(string backupId, string subtitle, IEnumerable<string> summary)
    {
        if (!await ConfirmAsync("Yedeği geri yükleyin", subtitle,
            "Dosyalar ve kayıt defteri girdileri özgün konumlarına geri yazılacak. Bu konumlardaki mevcut verilerin üzerine yazılabilir.", summary, "Geri yükle")) return false;
        SetBusy(true);
        StatusLabel = "Yedek geri yükleniyor…";
        try
        {
            var result = await engine.RunAsync(new { command = "restore", backup_id = backupId });
            var failed = result.GetProperty("failed_count").GetInt32();
            var restored = result.GetProperty("restored_count").GetInt32();
            StatusLabel = $"{restored} öğe geri yüklendi · {failed} başarısız.";
            ScanDescription = StatusLabel;
            var errors = result.GetProperty("errors").EnumerateArray().Select(e => e.GetString()).ToList();
            ShowNotice("Geri yükleme", errors.Count > 0 ? string.Join("\n", errors) : StatusLabel,
                errors.Count > 0 ? Ui.InfoBarSeverity.Warning : Ui.InfoBarSeverity.Success);
            foreach (var item in items) item.Selected = false;
            return restored > 0 && failed == 0;
        }
        catch (Exception exc) { ShowError(exc); return false; }
        finally { SetBusy(false); }
    }

    private async void DeleteBackupClick(object sender, RoutedEventArgs e)
    {
        if (Busy || ((Button)sender).Tag is not Backup backup) return;
        if (!await ConfirmAsync("Yedeği kalıcı olarak silin", backup.DateLabel + " · " + backup.Count + " öğe · " + backup.SizeLabel,
            "Bu yedek silinirse içindeki öğeler bir daha geri yüklenemez. Bu işlem geri alınamaz.", backup.ReadableSummary, "Yedeği sil")) return;
        SetBusy(true);
        StatusLabel = "Yedek siliniyor…";
        try
        {
            await engine.RunAsync(new { command = "delete_backup", backup_id = backup.Id });
            StatusLabel = $"Yedek silindi · {backup.DateLabel}";
            if (backup.Id == undoBackupId) OfferUndo(null, []);
            await RefreshBackups();
        }
        catch (Exception exc) { ShowError(exc); }
        finally { SetBusy(false); }
    }

    // A backup on the same drive still occupies the space; say so instead of claiming it was freed.
    internal static string SpaceLabel(long removed, long inBackup) => inBackup <= 0
        ? $"{Residual.FormatSize(removed)} alan açıldı."
        : (removed > inBackup ? $"{Residual.FormatSize(removed - inBackup)} alan açıldı · " : "")
            + $"{Residual.FormatSize(inBackup)} yedekte duruyor; alan, Yedekler sayfasından yedeği silince açılır.";

    private void ShowError(Exception exc)
    {
        StatusLabel = "İşlem tamamlanamadı · " + exc.Message;
        ShowNotice("İşlem tamamlanamadı", exc.Message, Ui.InfoBarSeverity.Error);
    }
    private void ShowNotice(string title, string message, Ui.InfoBarSeverity severity)
    {
        Notice.Title = title;
        Notice.Message = message[..Math.Min(message.Length, 1800)];
        Notice.Severity = severity;
        Notice.IsOpen = true;
    }

    private Task<bool> ConfirmAsync(string title, string subtitle, string description, IEnumerable<string> paths, string action) =>
        ConfirmAsync(title, subtitle, description, new ListBox { ItemsSource = paths, MaxHeight = 200, Padding = new Thickness(8), FontSize = 12 }, action);

    private async Task<bool> ConfirmAsync(string title, string subtitle, string description, FrameworkElement details, string action)
    {
        var content = new StackPanel { MaxWidth = 540 };
        content.Children.Add(new TextBlock { Text = subtitle, FontWeight = FontWeights.SemiBold, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 0, 0, 14) });
        content.Children.Add(new TextBlock { Text = description, TextWrapping = TextWrapping.Wrap, LineHeight = 22, Margin = new Thickness(0, 0, 0, 18) });
        content.Children.Add(details);
        var dialog = new Ui.ContentDialog(ContentDialogHost) { Title = title, Content = content,
            PrimaryButtonText = action, CloseButtonText = "Vazgeç", DefaultButton = Ui.ContentDialogButton.Close };
        return await dialog.ShowAsync() == Ui.ContentDialogResult.Primary;
    }
    private void WindowClosing(object? sender, CancelEventArgs e)
    {
        if (!Busy) return;
        e.Cancel = true;
        if (scanCancellation != null) { scanCancellation.Cancel(); StatusLabel = "Tarama durduruluyor. Ardından pencereyi kapatabilirsiniz."; }
        else ShowNotice("İşlem sürüyor", "Yedekleme veya geri yükleme tamamlanınca pencereyi kapatabilirsiniz.", Ui.InfoBarSeverity.Informational);
    }
    private void WindowKeyDown(object sender, KeyEventArgs e)
    {
        if (e.Key == Key.F5 && !Busy) { StartScanClick(sender, e); e.Handled = true; }
        if (e.Key == Key.F && Keyboard.Modifiers == ModifierKeys.Control) { SetPage(0); SearchBox.Focus(); e.Handled = true; }
        if (e.Key == Key.Escape && scanCancellation != null) { CancelClick(sender, e); e.Handled = true; }
    }

}
