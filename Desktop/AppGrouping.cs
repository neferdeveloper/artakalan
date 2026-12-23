using System.Collections;
using System.Collections.ObjectModel;
using System.Collections.Specialized;
using System.ComponentModel;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Media;

namespace Artakalan.Desktop;

/// <summary>Entries that belong to one application. Summaries describe the rows visible under the current filter.</summary>
public sealed class AppGroup : INotifyPropertyChanged
{
    private readonly List<Residual> members = [];
    private List<Residual> visible = [];
    private bool expanded;
    public required string Key { get; init; }
    public IReadOnlyList<Residual> Members => members;
    public event PropertyChangedEventHandler? PropertyChanged;

    internal void Add(Residual item) => members.Add(item);
    internal void SetVisible(HashSet<Residual> shown) { visible = members.Where(shown.Contains).ToList(); Refresh(); }
    internal void Refresh() => PropertyChanged?.Invoke(this, new(null));

    public bool IsExpanded { get => expanded; set { if (expanded == value) return; expanded = value; Refresh(); } }
    public bool IsGroup => true;
    public Thickness TitleMargin => new(2, 0, 10, 0);
    public Wpf.Ui.Controls.SymbolRegular IconSymbol => IsExpanded ? Wpf.Ui.Controls.SymbolRegular.ChevronDown20 : Wpf.Ui.Controls.SymbolRegular.ChevronRight20;
    public int VisibleCount => visible.Count;
    public bool HasHeader => visible.Count > 1;

    public string Title
    {
        get
        {
            // One well-evidenced product name wins; otherwise the shared folder/key name is the honest label.
            var strong = members.Where(AppGrouping.HasStrongName).Select(i => i.AppName!).DistinctBy(AppGrouping.Fingerprint).ToList();
            return strong.Count == 1 ? strong[0] : members.GroupBy(i => i.Name).OrderByDescending(g => g.Count()).ThenBy(g => g.Key.Length).First().Key;
        }
    }
    public string CompanyLabel
    {
        get
        {
            var names = members.Where(i => !string.IsNullOrWhiteSpace(i.CompanyName)).OrderByDescending(i => i.Confidence).Select(i => i.CompanyName!).ToList();
            return names.Count == 0 ? "Şirket belirlenemedi" : names[0];
        }
    }
    public string Subtitle
    {
        get
        {
            var files = visible.Count(i => i.ItemType == "file");
            var parts = new List<string> { $"{visible.Count} öğe" };
            if (files > 0) parts.Add($"{files} klasör");
            if (visible.Count > files) parts.Add($"{visible.Count - files} kayıt");
            var locked = visible.Count(i => !i.CanClean);
            if (locked > 0) parts.Add($"{locked} korunuyor");
            return string.Join(" · ", parts);
        }
    }
    public string OnlineBadgeLabel
    {
        get
        {
            var sources = visible.SelectMany(i => i.OnlineSources).Select(s => s.Url).Distinct().Count();
            return sources > 0 ? $"İnternet: {sources} kaynak" : visible.FirstOrDefault()?.OnlineBadgeLabel ?? "";
        }
    }
    public string OnlineStatusLabel => OnlineBadgeLabel;
    public long Size => visible.Sum(i => i.Size ?? 0);
    public string SizeLabel => visible.All(i => i.ItemType == "registry") ? "—" : (visible.Any(i => i.SizeEstimated) ? "≥ " : "") + Residual.FormatSize(visible.Where(i => i.ItemType != "registry").Sum(i => i.Size ?? 0));

    // The most serious cleanable entry speaks for the group; "protected" only when nothing can be cleaned.
    private Residual? Lead => visible.Where(i => i.CanClean).MaxBy(i => i.RiskOrder) ?? visible.FirstOrDefault();
    public int RiskOrder => Lead?.RiskOrder ?? 0;
    public string RiskLabel => Lead?.RiskLabel ?? "";
    public Brush? RiskBrush => Lead?.RiskBrush;

    /// <summary>With an installed or shared member, the remaining entries probably belong to it too: no bulk selection.</summary>
    public bool CanClean => members.All(i => i.CanClean) && visible.Count > 0;
    public bool? Selected
    {
        get { var count = visible.Count(i => i.Selected); return count == 0 ? false : count == visible.Count ? true : null; }
        set => SelectionRequested?.Invoke(this, Selected != true);
    }
    internal IReadOnlyList<Residual> Visible => visible;
    internal event Action<AppGroup, bool>? SelectionRequested;
    public string SelectName => $"{Title} grubunu temizleme için seç";
    public string SelectTip => CanClean ? "Gruptaki görünen öğeleri temizleme için seç" : "Grupta korunan bir öğe var; diğerlerini tek tek inceleyip seçin";
    public string ToggleName => $"{Title}, {Subtitle}, {(IsExpanded ? "grubu daralt" : "grubu aç")}";
    public override string ToString() => $"{Title}, {Subtitle}, {RiskLabel}, {(IsExpanded ? "açık" : "daraltılmış")}";
}

public static partial class AppGrouping
{
    // Names that say nothing about the application: such entries are never merged.
    private static readonly HashSet<string> Generic = ["cache", "data", "updater", "update", "installer", "setup", "launcher", "logs", "log", "temp", "tmp",
        "backup", "backups", "common", "config", "settings", "app", "application", "software", "shared", "partner", "crashes", "user", "users", "default",
        "store", "programs", "downloads", "unknown", "service", "helper"];
    // Side folders of the same application: “npm-cache” belongs with “npm”.
    private static readonly HashSet<string> Suffixes = ["cache", "data", "updater", "update", "installer", "setup", "launcher", "logs", "log", "temp", "crashes", "helper"];

    [GeneratedRegex(@"[\W_]+")] private static partial Regex Separators();
    private static string[] Tokens(string value) => Separators().Split(value.ToLowerInvariant().Normalize(NormalizationForm.FormC)).Where(t => t.Length > 0).ToArray();
    internal static string Fingerprint(string value) => string.Concat(Tokens(value));

    internal static bool HasStrongName(Residual item) => item.Source is "authenticode" or "version_info" or "installed_inventory" && item.Confidence >= .75
        && item.Ownership != "shared" && !string.IsNullOrWhiteSpace(item.AppName) && Fingerprint(item.AppName) != ""
        && !item.AppName.Contains("Operating System", StringComparison.OrdinalIgnoreCase);

    /// <summary>Assigns <see cref="Residual.Group"/>. Names must match as a whole; a shared weak dictionary label is not enough.</summary>
    public static List<AppGroup> Build(IEnumerable<Residual> items)
    {
        var parents = new Dictionary<string, string>();
        string Find(string key)
        {
            parents.TryAdd(key, key);
            while (parents[key] != key) key = parents[key];
            return key;
        }
        var keyed = new List<(Residual Item, string Key)>();
        foreach (var item in items)
        {
            var name = Tokens(item.Name);
            if (name.Length == 0 || name.All(Generic.Contains)) { keyed.Add((item, "#" + item.Id + item.Path)); continue; }
            var length = name.Length;
            while (length > 1 && Suffixes.Contains(name[length - 1])) length--;
            var key = string.Concat(name.Take(length));
            keyed.Add((item, key));
            var root = Find(key);
            var product = Tokens(item.AppName ?? "");
            var dictionaryPrefix = item.Source == "local_db" && product.Length > 0 && name.Take(product.Length).SequenceEqual(product);
            if (HasStrongName(item) || dictionaryPrefix) parents[Find(string.Concat(product))] = root;
        }
        var groups = new Dictionary<string, AppGroup>();
        foreach (var (item, key) in keyed)
        {
            var root = Find(key);
            if (!groups.TryGetValue(root, out var group)) groups[root] = group = new AppGroup { Key = root };
            group.Add(item);
            item.Group = group;
        }
        return [.. groups.Values];
    }
}

/// <summary>Rows of the inventory: application headers and entries. A rebuild raises a single reset.</summary>
public sealed class RowList : ObservableCollection<object>
{
    public void Reset(IEnumerable<object> rows)
    {
        Items.Clear();
        foreach (var row in rows) Items.Add(row);
        OnPropertyChanged(new PropertyChangedEventArgs(nameof(Count)));
        OnPropertyChanged(new PropertyChangedEventArgs("Item[]"));
        OnCollectionChanged(new NotifyCollectionChangedEventArgs(NotifyCollectionChangedAction.Reset));
    }
}

/// <summary>Sorts applications by their totals first, then the entries inside each application.</summary>
internal sealed class ResultComparer(string column, bool descending, bool grouped) : IComparer
{
    public int Compare(object? left, object? right)
    {
        if (left is not Residual a || right is not Residual b) return 0;
        if (grouped && a.Group is { } x && b.Group is { } y && !ReferenceEquals(x, y))
        {
            var between = Direction(column switch {
                nameof(Residual.Size) => x.Size.CompareTo(y.Size),
                nameof(Residual.RiskOrder) => x.RiskOrder.CompareTo(y.RiskOrder),
                nameof(Residual.CompanyLabel) => Text(Company(x), Company(y)),
                _ => Text(Name(x), Name(y))
            });
            if (between == 0) between = Text(Name(x), Name(y));
            return between != 0 ? between : string.CompareOrdinal(x.Key, y.Key);
        }
        var result = Direction(column switch {
            nameof(Residual.Size) => (a.Size ?? 0).CompareTo(b.Size ?? 0),
            nameof(Residual.RiskOrder) => a.RiskOrder.CompareTo(b.RiskOrder),
            nameof(Residual.CompanyLabel) => Text(a.CompanyLabel, b.CompanyLabel),
            _ => Text(a.Title, b.Title)
        });
        if (result == 0) result = Text(a.Title, b.Title);
        return result != 0 ? result : string.CompareOrdinal(a.Path, b.Path);
    }
    private int Direction(int value) => descending ? -value : value;
    private static int Text(string a, string b) => string.Compare(a, b, StringComparison.CurrentCultureIgnoreCase);
    // A single visible row is shown without a header, so it sorts by what the row itself says.
    private static string Name(AppGroup group) => group.VisibleCount == 1 ? group.Visible[0].Title : group.Title;
    private static string Company(AppGroup group) => group.VisibleCount == 1 ? group.Visible[0].CompanyLabel : group.CompanyLabel;
}
