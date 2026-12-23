using System.ComponentModel;
using System.Runtime.CompilerServices;
using System.Text.Json.Serialization;
using System.Windows.Media;
using System.Windows;

namespace Artakalan.Desktop;

public sealed class Residual : INotifyPropertyChanged
{
    [JsonPropertyName("id")] public string Id { get; set; } = "";
    [JsonPropertyName("item_type")] public string ItemType { get; set; } = "file";
    [JsonPropertyName("path")] public string Path { get; set; } = "";
    [JsonPropertyName("name")] public string Name { get; set; } = "";
    [JsonPropertyName("size")] public long? Size { get; set; }
    [JsonPropertyName("last_modified")] public DateTimeOffset? LastModified { get; set; }
    [JsonPropertyName("app_name")] public string? AppName { get; set; }
    [JsonPropertyName("company_name")] public string? CompanyName { get; set; }
    [JsonPropertyName("confidence")] public double Confidence { get; set; }
    [JsonPropertyName("risk_level")] public string RiskLevel { get; set; } = "caution";
    [JsonPropertyName("risk_score")] public int RiskScore { get; set; }
    [JsonPropertyName("risk_reasons")] public List<string> RiskReasons { get; set; } = [];
    [JsonPropertyName("file_count")] public int? FileCount { get; set; }
    [JsonPropertyName("identification_source")] public string Source { get; set; } = "unknown";
    [JsonPropertyName("evidence")] public List<string> Evidence { get; set; } = [];
    [JsonPropertyName("ownership_status")] public string Ownership { get; set; } = "unverified";
    [JsonPropertyName("signer")] public string? Signer { get; set; }
    [JsonPropertyName("signature_status")] public string? SignatureStatus { get; set; }
    [JsonPropertyName("size_estimated")] public bool SizeEstimated { get; set; }
    [JsonPropertyName("online_sources")] public List<OnlineSource> OnlineSources { get; set; } = [];
    [JsonPropertyName("online_status")] public string OnlineStatus { get; set; } = "not_searched";
    [JsonPropertyName("online_query")] public string OnlineQuery { get; set; } = "";
    [JsonPropertyName("online_message")] public string OnlineMessage { get; set; } = "";
    [JsonPropertyName("online_checked_at")] public DateTimeOffset? OnlineCheckedAt { get; set; }
    [JsonPropertyName("online_from_cache")] public bool OnlineFromCache { get; set; }
    private bool selected;
    [JsonIgnore] public bool Selected { get => selected; set { if (selected == value) return; selected = value && CanClean; Changed(); } }
    [JsonIgnore] public bool CanClean => Ownership is not ("installed" or "shared");
    [JsonIgnore] public string Title => Confidence < .6 || string.IsNullOrWhiteSpace(AppName) ? Name : AppName;
    [JsonIgnore] public string CompanyLabel => string.IsNullOrWhiteSpace(CompanyName) ? "Şirket belirlenemedi" : CompanyName;
    [JsonIgnore] public string TypeLabel => ItemType == "file" ? "Dosya" : "Kayıt defteri";
    [JsonIgnore] public Wpf.Ui.Controls.SymbolRegular IconSymbol => ItemType == "file" ? Wpf.Ui.Controls.SymbolRegular.Folder24 : Wpf.Ui.Controls.SymbolRegular.Settings24;
    [JsonIgnore] public string ConfidenceLabel => Confidence > 0 ? $"%{Confidence * 100:0}" : "—";
    [JsonIgnore] public string SizeLabel => ItemType == "registry" ? "—" : (SizeEstimated ? "≥ " : "") + FormatSize(Size ?? 0);
    // Severity order for sorting; protected entries come last because they cannot be cleaned.
    [JsonIgnore] public int RiskOrder => !CanClean ? 3 : RiskLevel switch { "safe" => 0, "risky" => 2, _ => 1 };
    [JsonIgnore] public AppGroup? Group { get; set; }
    private bool nested;
    /// <summary>Shown under an application header, therefore indented.</summary>
    [JsonIgnore] public bool Nested { get => nested; set { if (nested == value) return; nested = value; Changed(); Changed(nameof(TitleMargin)); } }
    [JsonIgnore] public Thickness TitleMargin => new(Nested ? 26 : 2, 0, 10, 0);
    // Shared with AppGroup, whose header rows use the same cell templates.
    [JsonIgnore] public bool IsGroup => false;
    [JsonIgnore] public string Subtitle => Path;
    [JsonIgnore] public string ToggleName => "";
    [JsonIgnore] public string SelectTip => CanClean ? "Temizleme için seç" : "Korunan öğe seçilemez";
    [JsonIgnore] public string SelectName => "Temizleme için seç: " + Title;
    public override string ToString() => $"{Title}, {TypeLabel}, {RiskLabel}";
    [JsonIgnore] public string RiskLabel => !CanClean ? "Korunuyor" : RiskLevel switch { "safe" => "Düşük risk", "risky" => "Yüksek risk", _ => "İncele" };
    [JsonIgnore] public Brush RiskBrush => (Brush)Application.Current.FindResource(!CanClean ? "RiskProtected" : RiskLevel switch { "safe" => "RiskSafe", "risky" => "RiskHigh", _ => "RiskCaution" });
    [JsonIgnore] public string SourceLabel => Source switch { "authenticode" => "Doğrulanmış dijital imza", "version_info" => "Dosyanın ürün bilgileri", "installed_inventory" => "Windows kurulum kaydı", "local_db" => "Yerel imza sözlüğü", "registry_values" => "Kayıt defteri değerleri", "heuristic" => "Klasör adından tahmin", "online_catalog" => "Çevrimiçi katalog eşleşmesi", _ => "Sahiplik belirlenemedi" };
    [JsonIgnore] public string OnlineStatusLabel => string.IsNullOrWhiteSpace(OnlineMessage) ? "Henüz internet araştırması yapılmadı." : OnlineMessage;
    [JsonIgnore] public string OnlineDateLabel => OnlineCheckedAt is { } date ? $"{(OnlineFromCache ? "Önbellek sonucu" : "Son araştırma")}: {date.ToLocalTime():dd MMM yyyy HH:mm}" : "";
    [JsonIgnore] public string OnlineBadgeLabel => OnlineStatus switch {
        "matched" => "İnternet: katalog eşleşmesi",
        "references" => $"İnternet: {OnlineSources.Count} kaynak",
        "no_match" => "İnternet: sonuç yok", "unavailable" => "İnternet: erişim hatası",
        "skipped" or "limit" => "İnternet: sorgulanamadı", "disabled" => "İnternet: kapalı",
        _ => "İnternet: araştırılmadı"
    };
    [JsonIgnore] public string OwnershipLabel => Ownership switch { "installed" => "Yüklü uygulama · temizlemeye kapalı", "shared" => "Paylaşılan içerik · temizlemeye kapalı", _ => "Artık olduğu henüz doğrulanmadı" };
    [JsonIgnore] public string ModifiedLabel => LastModified?.ToLocalTime().ToString("dd MMM yyyy, HH:mm") ?? "Bilgi yok";
    public event PropertyChangedEventHandler? PropertyChanged;
    private void Changed([CallerMemberName] string? name = null) => PropertyChanged?.Invoke(this, new(name));
    public void RefreshTheme() => Changed(nameof(RiskBrush));
    public static string FormatSize(long size)
    {
        double n = size;
        foreach (var unit in new[] { "B", "KB", "MB", "GB", "TB" }) { if (n < 1024 || unit == "TB") return unit == "B" ? $"{n:0} {unit}" : $"{n:0.0} {unit}"; n /= 1024; }
        return "0 B";
    }
}

public sealed class OnlineSource
{
    [JsonPropertyName("title")] public string Title { get; set; } = "";
    [JsonPropertyName("url")] public string Url { get; set; } = "";
    [JsonPropertyName("description")] public string Description { get; set; } = "";
    [JsonPropertyName("provider")] public string Provider { get; set; } = "";
}

public sealed class ScanResult
{
    [JsonPropertyName("scan_id")] public string ScanId { get; set; } = "";
    [JsonPropertyName("items")] public List<Residual> Items { get; set; } = [];
    [JsonPropertyName("scan_duration")] public double Duration { get; set; }
}

public sealed class Backup
{
    [JsonPropertyName("backup_id")] public string Id { get; set; } = "";
    [JsonPropertyName("created_at")] public DateTime Created { get; set; }
    [JsonPropertyName("item_count")] public int Count { get; set; }
    [JsonPropertyName("total_size")] public long Size { get; set; }
    [JsonPropertyName("items_summary")] public List<string> Summary { get; set; } = [];
    [JsonIgnore] public string DateLabel => Created.ToString("dd MMMM yyyy · HH:mm");
    [JsonIgnore] public string SizeLabel => Residual.FormatSize(Size);
    [JsonIgnore] public IEnumerable<string> ReadableSummary => Summary.Select(s => s.Replace("(file)", "(dosya)").Replace("(registry)", "(kayıt defteri)"));
    [JsonIgnore] public string SummaryLabel => string.Join(" · ", ReadableSummary.Take(3));
    public override string ToString() => $"{DateLabel}, {Count} öğe";
}
