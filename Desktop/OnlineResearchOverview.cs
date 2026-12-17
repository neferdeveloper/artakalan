using System.Text.Json.Serialization;

namespace Artakalan.Desktop;

public sealed class OnlineResearchOverview
{
    [JsonPropertyName("total")] public int Total { get; set; }
    [JsonPropertyName("completed")] public int Completed { get; set; }
    [JsonPropertyName("matched")] public int Matched { get; set; }
    [JsonPropertyName("source_items")] public int SourceItems { get; set; }
    [JsonPropertyName("no_match")] public int NoMatch { get; set; }
    [JsonPropertyName("unavailable")] public int Unavailable { get; set; }
    [JsonPropertyName("skipped")] public int Skipped { get; set; }
    [JsonPropertyName("cached")] public int Cached { get; set; }
    [JsonIgnore] public string Phase { get; set; } = "not_started";
    [JsonIgnore] public string ContextNote { get; set; } = "";
    [JsonIgnore] public string Title => Phase switch {
        "queued" => "İnternet araştırması sırada",
        "running" => $"İnternette araştırılıyor · {Completed}/{Total} öğe",
        "disabled" => "Otomatik internet araştırması kapalı",
        "empty" => "İnternet araştırması · Araştırılacak öğe yok",
        "not_started" => "İnternet araştırması taramayla birlikte başlar",
        _ when Total > 0 && Unavailable == Total => "İnternet kaynaklarına erişilemedi",
        _ when Completed == 0 => "Bu kayıtlı taramada internet araştırması yok",
        _ when Completed < Total => $"İnternet araştırması kısmen yapılmış · {Completed}/{Total} öğe",
        _ => $"İnternet araştırması tamamlandı · {SourceItems} öğede kaynak bulundu"
    };
    [JsonIgnore] public string Detail
    {
        get
        {
            if (!string.IsNullOrEmpty(ContextNote)) return ContextNote + " " + Counts();
            return Phase switch {
                "queued" => "Yerel inceleme tamamlandığında tüm öğeler otomatik araştırılacak.",
                "disabled" => (Total == 0 ? "Bu taramada internet araştırması yapılmayacak." : $"{Total} öğe internette araştırılmadı.") + " Görünüm ve internet sayfasından açabilirsiniz.",
                "empty" => "Son taramada internet araştırmasına gönderilecek bir öğe bulunmadı.",
                "not_started" => "Kaynaklar, katalog eşleşmeleri ve erişim hataları burada gösterilecek.",
                "running" => Counts() + " · Liste tarama bitince güncellenecek.",
                _ when Completed == 0 && Phase != "running" => "İnternet sonucunu görmek için yeni bir tarama başlatın.",
                _ when Total > 0 && Unavailable == Total => Counts() + " · Yerel sonuçlar korundu; bağlantınızı kontrol edip yeniden deneyin.",
                _ => Counts()
            };
        }
    }
    private string Counts()
    {
        var parts = new List<string>();
        if (Phase != "running" && Completed == Total) parts.Add($"{Completed}/{Total} öğe işlendi");
        if (Phase == "running" || Completed < Total || Unavailable == Total) parts.Add($"{SourceItems} öğede kaynak");
        parts.Add($"{Matched} katalog eşleşmesi");
        if (NoMatch > 0) parts.Add($"{NoMatch} sonuç yok");
        if (Unavailable > 0) parts.Add($"{Unavailable} erişim hatası");
        if (Skipped > 0) parts.Add($"{Skipped} sorgulanamadı");
        if (Cached > 0) parts.Add($"{Cached} önbellekten");
        if (Completed < Total && Phase != "running") parts.Add($"{Total - Completed} araştırılmadı");
        return string.Join(" · ", parts);
    }
    public static OnlineResearchOverview FromItems(IEnumerable<Residual> values)
    {
        var items = values.ToList();
        var completedStates = new[] { "matched", "references", "no_match", "unavailable", "skipped", "limit" };
        return new() {
            Total = items.Count,
            Completed = items.Count(i => completedStates.Contains(i.OnlineStatus)),
            Matched = items.Count(i => i.OnlineStatus == "matched"),
            SourceItems = items.Count(i => i.OnlineSources.Count > 0),
            NoMatch = items.Count(i => i.OnlineStatus == "no_match"),
            Unavailable = items.Count(i => i.OnlineStatus == "unavailable"),
            Skipped = items.Count(i => i.OnlineStatus is "skipped" or "limit"),
            Cached = items.Count(i => i.OnlineFromCache),
            Phase = items.Count == 0 ? "empty" : items.All(i => i.OnlineStatus == "disabled") ? "disabled" : "saved"
        };
    }
}
