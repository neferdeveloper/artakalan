using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

namespace Artakalan.Desktop;

public partial class MainWindow
{
    public bool CaptureVisuals { get; set; }
    public async Task RunSelfTest()
    {
        var checks = new List<string>();
        var report = Path.Combine(engine.DataDir, "logs", "wpf-self-test.json");
        try
        {
            static void Require(bool success, string message) { if (!success) throw new InvalidOperationException(message); }
            var status = await engine.RunAsync(new { command = "status" });
            Require(status.GetProperty("version").GetString() == "3.0", "Worker protocol/version"); checks.Add("Packaged engine protocol and UTF-8 pipes");
            Require(Icon != null && BrandLogo.Source != null, "Application icon and supplied logo resources");
            UpdateLayout();
            var logoBounds = BrandLogo.TransformToAncestor(WindowTitleBar).TransformBounds(new Rect(BrandLogo.RenderSize));
            Require(BrandLogo.ActualHeight == 32 && logoBounds.Top >= 0 && logoBounds.Bottom <= WindowTitleBar.ActualHeight,
                "Logo fits title bar without the 16-DIP icon slot clipping");
            using (var iconStream = Application.GetResourceStream(new Uri("pack://application:,,,/Assets/Artakalan.ico"))!.Stream)
            {
                var decoder = BitmapDecoder.Create(iconStream, BitmapCreateOptions.PreservePixelFormat, BitmapCacheOption.OnLoad);
                Require(decoder.Frames.Count == 9 && decoder.Frames.Any(f => f.PixelWidth == 256), "Multi-resolution Windows icon");
            }
            checks.Add("Unclipped 32-DIP supplied logo, window icon and nine Windows icon resolutions");
            var backupResult = await engine.RunAsync(new { command = "backups" });
            Require(backupResult.ValueKind == JsonValueKind.Array, "Backup list response"); checks.Add("Backup archive read");
            using (var cancelled = new CancellationTokenSource())
            {
                cancelled.Cancel();
                try { await engine.RunAsync(new { command = "scan" }, cancellation: cancelled.Token); throw new InvalidOperationException("Cancelled scan started"); }
                catch (OperationCanceledException) { checks.Add("Cancelled operations never start the engine"); }
            }
            var testItem = JsonSerializer.Deserialize<Residual>("{\"id\":\"test\",\"name\":\"Türkçe Ürün\",\"item_type\":\"file\",\"company_name\":\"Şirket\",\"path\":\"C:/test\",\"confidence\":0.8,\"size\":1024,\"risk_level\":\"caution\"}")!;
            Require(testItem.Title == "Türkçe Ürün" && testItem.SizeLabel.Contains("KB"), "Unicode model and sizes"); checks.Add("Unicode model, confidence and size formatting");
            var skipped = await engine.RunAsync(new { command = "lookup", item = new { id = "lookup-test", name = "C:/Private", item_type = "file", path = "C:/test/cache" } });
            Require(skipped.GetProperty("online_status").GetString() == "skipped", "Private paths must avoid network");
            var onlineItem = JsonSerializer.Deserialize<Residual>("{\"id\":\"online-test\",\"name\":\"Kontrol verisi\",\"online_status\":\"references\",\"online_message\":\"Kaynaklar bulundu\",\"online_sources\":[{\"title\":\"Örnek kaynak\",\"url\":\"https://example.com\",\"provider\":\"Test\"}]}")!;
            Require(onlineItem.OnlineSources.Count == 1 && onlineItem.OnlineStatusLabel == "Kaynaklar bulundu", "Online evidence model");
            checks.Add("Lookup worker, private-path guard and online source bindings");
            var settingsTest = Path.Combine(Path.GetTempPath(), "Artakalan-settings-" + Guid.NewGuid().ToString("N") + ".json");
            try
            {
                new Preferences { Theme = "dark", OnlineEnabled = false }.Save(settingsTest);
                var loaded = Preferences.Load(settingsTest);
                Require(loaded.Theme == "dark" && !loaded.OnlineEnabled, "Preferences persistence");
                await File.WriteAllTextAsync(settingsTest, "invalid JSON");
                Require(Preferences.Load(settingsTest).Theme == "light", "Corrupt preferences fallback");
            }
            finally { File.Delete(settingsTest); }
            ApplyTheme("dark", false);
            Require(AppearanceService.IsDark && ((SolidColorBrush)Application.Current.FindResource("Canvas")).Color == Color.FromRgb(23, 33, 41), "Dark theme resources");
            Require(((SolidColorBrush)Application.Current.FindResource("AccentButtonBackground")).Color == (Color)Application.Current.FindResource("AccentFillColorDefault"), "Theme button accent aliases");
            var darkRisk = ((SolidColorBrush)testItem.RiskBrush).Color;
            ApplyTheme("light", false);
            Require(!AppearanceService.IsDark && ((SolidColorBrush)testItem.RiskBrush).Color != darkRisk, "Theme-aware risk colors");
            ApplyTheme("system", false);
            ApplyTheme(preferences.Theme, false);
            checks.Add("Light, dark and Windows themes; persistent preferences and safe fallback");
            LoadResult(new ScanResult { Items = [testItem, new Residual { Id = "registry", Name = "Other", ItemType = "registry", Ownership = "installed", RiskLevel = "risky" }] });
            SearchBox.Text = "Türkçe"; Require(ResultsView.Cast<Residual>().Count() == 1, "Search binding");
            SearchBox.Text = ""; kind = "registry"; RefreshView(); Require(ResultsView.Cast<Residual>().Count() == 1, "Type filter");
            kind = "all"; risk = 4; RefreshView(); Require(ResultsView.Cast<Residual>().Single().Id == "registry", "Protected filter");
            risk = 3; RefreshView(); Require(!ResultsView.Cast<Residual>().Any(), "Protected items stay out of the high-risk filter");
            risk = 0; RefreshView();
            Require(new Residual { RiskLevel = "safe" }.RiskOrder < new Residual().RiskOrder && new Residual().RiskOrder < new Residual { RiskLevel = "risky" }.RiskOrder && items[1].RiskOrder == 3, "Risk sorting follows severity");
            Require(ReferenceEquals(ResultsView.Cast<Residual>().First(), testItem) && SizeColumn.SortDirection == System.ComponentModel.ListSortDirection.Descending, "Largest items first");
            ((System.Windows.Automation.Provider.IToggleProvider)new System.Windows.Automation.Peers.CheckBoxAutomationPeer(SelectVisibleBox)).Toggle();
            Require(testItem.Selected && !items[1].Selected && VisibleSelection == true, "Select visible skips protected items");
            SearchBox.Text = "eşleşmeyen"; Require(VisibleSelection == false && !CanSelectVisible && testItem.Selected, "Filtered-out selection is kept");
            SearchBox.Text = "";
            ((System.Windows.Automation.Provider.IToggleProvider)new System.Windows.Automation.Peers.CheckBoxAutomationPeer(SelectVisibleBox)).Toggle();
            Require(!testItem.Selected && VisibleSelection == false, "Second click clears the visible selection");
            UpdateLayout();
            var row = (System.Windows.Controls.DataGridRow)ResultsGrid.ItemContainerGenerator.ContainerFromItem(testItem);
            var menu = row.ContextMenu!;
            menu.PlacementTarget = row; menu.IsOpen = true;
            await Dispatcher.InvokeAsync(() => { }, DispatcherPriority.ApplicationIdle);
            var selectEntry = menu.Items.OfType<System.Windows.Controls.MenuItem>().First();
            Require(selectEntry.IsEnabled && selectEntry.Header is "Temizleme için seç", "Row menu state");
            selectEntry.RaiseEvent(new RoutedEventArgs(System.Windows.Controls.MenuItem.ClickEvent));
            menu.IsOpen = false;
            Require(testItem.Selected, "Row menu selects its own row");
            testItem.Selected = false;
            Require(FullRegistryPath(@"HKCU\Software\Foo") == @"HKEY_CURRENT_USER\Software\Foo", "Registry editor path");
            Require(CleanSummary([testItem, new Residual { RiskLevel = "risky" }]).EndsWith("1 yüksek risk · 1 incelenecek"), "Confirmation risk summary");
            checks.Add("Severity sorting, protected-free risk filter, visible-only bulk selection and confirmation summary");
            checks.Add("WPF search, type and ownership filters");
            items[1].Selected = true; Require(!items[1].Selected, "Protected item selection");
            testItem.Selected = true; Require(CanCleanSelection, "Selection state");
            Require(ClearSelectionButton.IsEnabled, "Clear selection enabled");
            ClearSelectionButton.RaiseEvent(new RoutedEventArgs(System.Windows.Controls.Button.ClickEvent));
            Require(!testItem.Selected && !ClearSelectionButton.IsEnabled, "Clear selection action and empty state");
            testItem.Selected = true;
            SetBusy(true); Require(!CanCleanSelection, "Busy cleanup protection"); SetBusy(false); checks.Add("Selection, busy state and protected-item guards");
            CurrentItem = testItem; Require(DetailPane.Visibility == Visibility.Visible, "Detail panel binding");
            CurrentItem = null; Require(DetailColumn.Width.Value == 0, "Detail panel collapse");
            Require(ResultsGrid.Items.Count == 2 && ActualWidth >= 1060, "WPF window layout"); checks.Add("Results list, detail reveal and window layout");
            UpdateLayout();
            Require(ClearSelectionButton.ActualHeight == 40 && CleanButton.ActualHeight == 40, "Consistent footer action size");
            Require(Math.Abs(ClearSelectionButton.TranslatePoint(new Point(), this).Y - CleanButton.TranslatePoint(new Point(), this).Y) < 1, "Footer actions share a baseline");
            Require(SpaceLabel(2048, 0).Contains("alan açıldı") && !SpaceLabel(2048, 2048).Contains("alan açıldı") && SpaceLabel(2048, 2048).Contains("yedekte duruyor"), "Honest space summary");
            checks.Add("Selection reset interaction, disabled state and aligned native action sizes");
            SetPage(1); Require(BackupsPage.Visibility == Visibility.Visible, "Backup navigation"); SetPage(2); Require(GuidePage.Visibility == Visibility.Visible, "Guide navigation");
            SetPage(3); Require(SettingsPage.Visibility == Visibility.Visible && ThemePicker.Items.Count == 3, "Appearance and internet navigation"); checks.Add("All four pages and appearance controls");
            Residual Entry(string name, string kind = "file", long size = 10, string source = "heuristic", string? app = null, double confidence = .35, string ownership = "unverified") =>
                new() { Id = Guid.NewGuid().ToString("N"), Name = name, ItemType = kind, Path = kind + ":" + name, Size = size, Source = source, AppName = app, Confidence = confidence, Ownership = ownership };
            var npm = Entry("npm", size: 100); var npmCache = Entry("npm-cache", size: 900); var valve = Entry("Valve", "registry", source: "authenticode", app: "Steam", confidence: .93, ownership: "installed"); var valveKey = Entry("VALVE", "registry");
            var lone = Entry("Yalnız", size: 950);
            LoadResult(new() { Items = [npm, npmCache, valve, valveKey, lone,
                Entry("prisma-nodejs", source: "local_db", app: "Node.js", confidence: .64), Entry("claude-cli-nodejs", source: "local_db", app: "Node.js", confidence: .64),
                Entry("Common"), Entry("Common", "registry"), Entry("Minecraft Bedrock", source: "local_db", app: "Minecraft", confidence: .65), Entry("Minecraft", "registry")] });
            Require(npm.Group == npmCache.Group && valve.Group == valveKey.Group && groups.Count == 8, "Application grouping");
            Require(items[5].Group != items[6].Group && items[7].Group != items[8].Group && items[9].Group == items[10].Group, "Weak labels and generic names never merge");
            Require(ResultsView.Cast<Residual>().Take(3).SequenceEqual([npmCache, npm, lone]) && npm.Nested && !lone.Nested, "Groups sort by their total size");
            Require(npm.Group!.Title == "npm" && valve.Group?.Title == "Steam" && !npm.Group.IsExpanded, "Group titles and initial state");
            Require(Rows[0] == npm.Group && Rows[1] == lone, "Collapsed group is one row");
            ToggleGroup(npm.Group); Require(Rows[1] == npmCache && Rows[2] == npm && Rows[3] == lone, "Expanded rows follow their header");
            SelectedRow = npm; Require(CurrentItem == npm && DetailPane.Visibility == Visibility.Visible, "Entry inside a group opens its evidence");
            ToggleGroup(npm.Group); Require(Rows[1] == lone && CurrentItem == null, "Collapsing closes the evidence of a hidden row");
            SelectedRow = npm.Group; Require(CurrentItem == null && SelectedRow == npm.Group, "Header row has no evidence pane"); SelectedRow = null;
            UpdateLayout(); Require(ResultsGrid.Columns[1].ActualWidth > 200 && ResultsGrid.Columns[4].ActualWidth == 112, "Column widths with groups");
            npm.Group.Selected = true;
            Require(npm.Selected && npmCache.Selected && !lone.Selected && npm.Group.Selected == true, "Group selection");
            npm.Selected = false; Require(npm.Group.Selected == null, "Partial group selection");
            Require(valve.Group is { CanClean: false } && valveKey.CanClean, "A group with an installed entry has no bulk selection");
            VisibleSelection = true; Require(lone.Selected && npm.Selected && !valveKey.Selected && VisibleSelection == true, "Bulk selection skips entries beside an installed one");
            SetSelected(items, false);
            SearchBox.Text = "cache"; Require(npm.Group.IsExpanded && !npm.Group.HasHeader && !npmCache.Nested, "Search reveals grouped matches");
            SearchBox.Text = ""; Require(!npm.Group.IsExpanded && npm.Group.HasHeader, "Group state after search");
            var groupPreference = preferences.GroupByApp;
            preferences.GroupByApp = false; ApplyGrouping(); Require(ResultsView.Cast<Residual>().First() == lone && !npm.Nested, "Flat list");
            preferences.GroupByApp = groupPreference; ApplyGrouping();
            checks.Add("Application grouping rules, totals, selection limits, search expansion and flat view");
            var researchItems = new List<Residual> {
                new() { Id = "catalogue", Name = "Kontrol verisi", OnlineStatus = "matched", OnlineSources = [new() { Title = "Örnek kaynak", Url = "https://example.com" }] },
                new() { Id = "reference", Name = "Kontrol verisi", OnlineStatus = "references", OnlineFromCache = true, OnlineSources = [new() { Title = "Örnek kaynak", Url = "https://example.com" }] },
                new() { Id = "none", OnlineStatus = "no_match" }, new() { Id = "offline", OnlineStatus = "unavailable" },
                new() { Id = "private", OnlineStatus = "skipped" }, new() { Id = "old", OnlineStatus = "not_searched" }
            };
            LoadResult(new() { Items = researchItems });
            Require(ResearchOverview.Completed == 5 && ResearchOverview.SourceItems == 2 && ResearchOverview.Matched == 1
                && ResearchOverview.Unavailable == 1 && ResearchOverview.NoMatch == 1 && ResearchOverview.Skipped == 1 && ResearchOverview.Cached == 1, "Persistent research counts");
            Require(ResearchOverview.Title.Contains("5/6"), "Partial previous research truth");
            SourceFilterButton.RaiseEvent(new RoutedEventArgs(System.Windows.Controls.Button.ClickEvent));
            Require(ResultsView.Cast<Residual>().Count() == 2, "Filter to items with online sources");
            SourceFilterButton.RaiseEvent(new RoutedEventArgs(System.Windows.Controls.Button.ClickEvent));
            Require(ResultsView.Cast<Residual>().Count() == 6, "Reset source filter");
            var oldOverview = OnlineResearchOverview.FromItems([new()]);
            Require(oldOverview.Title.Contains("araştırması yok"), "Old scan must not claim completed research");
            Require(OnlineResearchOverview.FromItems([new() { OnlineStatus = "disabled" }]).Title.Contains("kapalı"), "Disabled research feedback");
            Require(OnlineResearchOverview.FromItems([new() { OnlineStatus = "unavailable" }]).Title.Contains("erişilemedi"), "Offline research feedback");
            OnEngineUpdate("progress", JsonSerializer.SerializeToElement(new { percent = 90, status = "researching", items_found = 6, current_path = "2/6 öğe", online_summary = new { total = 6, completed = 2, source_items = 1, matched = 1 } }));
            Require(ResearchOverview.Phase == "running" && ResearchOverview.Title.Contains("2/6"), "Live research protocol binding");
            checks.Add("Live and saved research totals, old/partial/offline/disabled states and source filtering");
            if (CaptureVisuals) await CaptureReviewImages();
            Directory.CreateDirectory(Path.GetDirectoryName(report)!);
            await File.WriteAllTextAsync(report, JsonSerializer.Serialize(new { success = true, checks }, new JsonSerializerOptions { WriteIndented = true }));
            Application.Current.Shutdown(0);
        }
        catch (Exception exc)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(report)!);
            await File.WriteAllTextAsync(report, JsonSerializer.Serialize(new { success = false, checks, error = exc.ToString() }));
            Application.Current.Shutdown(1);
        }
    }

    private async Task CaptureReviewImages()
    {
        var directory = Path.Combine(engine.ProjectRoot ?? engine.DataDir, "self-test", "artifacts");
        Directory.CreateDirectory(directory);
        ApplyTheme("light", false);
        SetPage(0);
        var last = Path.Combine(engine.DataDir, "last_scan.json");
        var hasSavedScan = File.Exists(last);
        LoadResult(hasSavedScan ? JsonSerializer.Deserialize<ScanResult>(await File.ReadAllTextAsync(last))! : ResearchReviewData());
        ScanDescription = hasSavedScan ? "Son tarama yüklendi. Güncel sonuçlar için yeni bir tarama başlatabilirsiniz." : "Görsel kontrol verisi · Bu öğeler yalnızca arayüz testi içindir.";
        StatusLabel = hasSavedScan ? "Kayıtlı tarama · Görsel kontrol" : "Görsel kontrol verisi · Gerçek kullanıcı dosyası değildir";
        Width = 1360; Height = 880;
        await SaveSnapshot("desktop-wide.png");
        CurrentItem = items.FirstOrDefault(i => i.Confidence >= .6) ?? items.FirstOrDefault();
        if (CurrentItem != null) ResultsGrid.ScrollIntoView(CurrentItem);
        Width = 1060; Height = 720;
        await SaveSnapshot("desktop-detail-min.png");
        SearchBox.Text = "no-result-qa-check";
        CurrentItem = null;
        await SaveSnapshot("desktop-empty-filter.png");
        SearchBox.Text = "";
        CurrentItem = items.FirstOrDefault();
        Width = 1360; Height = 880;
        ApplyTheme("dark", false);
        await SaveSnapshot("desktop-dark.png");
        SetPage(3);
        Width = 1060; Height = 720;
        initialized = false; ThemePicker.SelectedIndex = 1; initialized = true;
        await SaveSnapshot("settings-dark.png");
        ApplyTheme("light", false);
        initialized = false; ThemePicker.SelectedIndex = 0; initialized = true;
        await SaveSnapshot("settings-light.png");
        SetPage(0);
        CurrentItem = null;
        var selectable = items.FirstOrDefault(i => i.CanClean);
        if (selectable != null) selectable.Selected = true;
        await SaveSnapshot("footer-selected-light.png");
        ApplyTheme("dark", false);
        await SaveSnapshot("footer-selected-dark.png");
        // Explicitly labelled in-memory fixtures verify the new feedback states.
        // They never write a scan or modify user files.
        LoadResult(ResearchReviewData());
        ScanDescription = "Görsel kontrol verisi · Bu öğeler yalnızca arayüz testi içindir.";
        StatusLabel = "Görsel kontrol verisi · Gerçek kullanıcı dosyası değildir";
        Width = 1360; Height = 880;
        ApplyTheme("light", false);
        await SaveSnapshot("research-completed-light.png");
        CurrentItem = items.First();
        Width = 1060; Height = 720;
        ApplyTheme("dark", false);
        await SaveSnapshot("research-completed-detail-dark.png");
        CurrentItem = null;
        ResearchOverview = new() { Phase = "running", Total = 6, Completed = 4, SourceItems = 2, Matched = 1, Unavailable = 1, Cached = 2 };
        ScanHeading = "İnternet kaynakları araştırılıyor…";
        Progress = 93;
        SetBusy(true, true);
        await SaveSnapshot("research-running-dark.png");
        SetBusy(false);
        LoadResult(new() { Items = [new() { Id = "qa-offline-1", Name = "QA · Erişim hatası 1", Path = "C:/QA/Offline1", OnlineStatus = "unavailable" }, new() { Id = "qa-offline-2", Name = "QA · Erişim hatası 2", Path = "C:/QA/Offline2", OnlineStatus = "unavailable" }] });
        await SaveSnapshot("research-offline-dark.png");
        ApplyTheme(preferences.Theme, false);

        async Task SaveSnapshot(string file)
        {
            await Dispatcher.InvokeAsync(() => { }, DispatcherPriority.ApplicationIdle);
            UpdateLayout();
            DetailPane.BeginAnimation(OpacityProperty, null);
            DetailPane.Opacity = 1;
            var bitmap = new RenderTargetBitmap((int)Math.Ceiling(ActualWidth), (int)Math.Ceiling(ActualHeight), 96, 96, PixelFormats.Pbgra32);
            bitmap.Render(this);
            var encoder = new PngBitmapEncoder();
            encoder.Frames.Add(BitmapFrame.Create(bitmap));
            using var stream = File.Create(Path.Combine(directory, file));
            encoder.Save(stream);
        }
    }

    private static ScanResult ResearchReviewData() => new() { Items = [
        new() { Id = "qa-catalogue", Name = "QA · Örnek uygulama", CompanyName = "Görsel kontrol verisi", Path = "C:/QA/Example", Confidence = .65, Source = "online_catalog", OnlineStatus = "matched", OnlineMessage = "Görsel kontrol verisi: katalog eşleşmesi örneği.", OnlineCheckedAt = DateTimeOffset.UtcNow, Evidence = ["Bu öğe yalnızca arayüz testi için oluşturuldu."], OnlineSources = [new() { Title = "QA · Örnek katalog kaydı", Url = "https://example.com", Provider = "Görsel kontrol", Description = "Yerleşim kontrolü için örnek kaynak bağlantısı." }] },
        new() { Id = "qa-reference", Name = "QA · Kaynak bulunan öğe", Path = "C:/QA/References", OnlineStatus = "references", OnlineFromCache = true, OnlineSources = [new() { Title = "QA · Örnek kaynak", Url = "https://example.com", Provider = "Görsel kontrol" }] },
        new() { Id = "qa-none", Name = "QA · Sonuç bulunamayan öğe", Path = "C:/QA/NoMatch", OnlineStatus = "no_match" },
        new() { Id = "qa-offline", Name = "QA · Erişim hatası", Path = "C:/QA/Offline", OnlineStatus = "unavailable" },
        new() { Id = "qa-private", Name = "QA · Sorgulanamayan ad", Path = "C:/QA/Private", OnlineStatus = "skipped" },
        new() { Id = "qa-cache", Name = "QA · Önbellek sonucu", Path = "C:/QA/Cached", OnlineStatus = "no_match", OnlineFromCache = true }
    ] };
}
