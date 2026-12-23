using System.ComponentModel;
using System.IO;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Data;
using System.Windows.Input;

namespace Artakalan.Desktop;

public partial class MainWindow
{
    private List<AppGroup> groups = [];
    private readonly HashSet<string> expandedGroups = [];
    private string sortColumn = nameof(Residual.Size);
    private bool sortDescending = true;
    private object? selectedRow;
    public RowList Rows { get; } = [];
    /// <summary>The grid's current row; an application header has no evidence pane of its own.</summary>
    public object? SelectedRow
    {
        get => selectedRow;
        set { selectedRow = value; CurrentItem = value as Residual; Changed(); }
    }
    private ListCollectionView View => (ListCollectionView)ResultsView;

    public bool GroupByApp
    {
        get => preferences.GroupByApp;
        set
        {
            if (preferences.GroupByApp == value) return;
            preferences.GroupByApp = value;
            Changed();
            ApplyGrouping();
            SavePreferences();
        }
    }

    // Called after preferences are loaded. Largest applications first: scan order carries no meaning.
    private void InitializeGrouping()
    {
        SizeColumn.SortDirection = ListSortDirection.Descending;
        ApplyGrouping();
    }

    private void ApplyGrouping()
    {
        View.CustomSort = new ResultComparer(sortColumn, sortDescending, GroupByApp);
        RefreshView();
    }

    private void BuildRows()
    {
        var rows = new List<object>();
        AppGroup? header = null;
        foreach (var item in ResultsView.Cast<Residual>())
        {
            if (!item.Nested) { rows.Add(item); continue; }
            if (header != item.Group) rows.Add(header = item.Group!);
            if (header!.IsExpanded) rows.Add(item);
        }
        Rows.Reset(rows);
    }

    private void ResultsSorting(object sender, DataGridSortingEventArgs e)
    {
        // The grid's own sorting knows nothing about application totals.
        e.Handled = true;
        sortDescending = e.Column.SortDirection == ListSortDirection.Ascending;
        sortColumn = e.Column.SortMemberPath;
        foreach (var column in ResultsGrid.Columns) column.SortDirection = null;
        e.Column.SortDirection = sortDescending ? ListSortDirection.Descending : ListSortDirection.Ascending;
        View.CustomSort = new ResultComparer(sortColumn, sortDescending, GroupByApp);
        BuildRows();
    }

    private void RebuildGroups()
    {
        groups = AppGrouping.Build(items);
        foreach (var group in groups)
        {
            group.IsExpanded = expandedGroups.Contains(group.Key);
            group.SelectionRequested += (g, value) => SetSelected(g.Visible.Where(i => i.CanClean), value);
        }
    }

    // Group totals feed the sort order, so they are updated before the view refreshes.
    private void UpdateGroupVisibility()
    {
        var shown = items.Where(i => Filter(i)).ToHashSet();
        foreach (var group in groups)
        {
            group.SetVisible(shown);
            // A search result must not stay hidden inside a collapsed group.
            group.IsExpanded = query.Length > 0 || expandedGroups.Contains(group.Key);
        }
        foreach (var item in items) item.Nested = GroupByApp && item.Group is { HasHeader: true };
    }

    private void ToggleGroup(AppGroup group)
    {
        var position = Rows.IndexOf(group);
        if (position < 0) return;
        group.IsExpanded = !group.IsExpanded;
        // Only the affected rows change, so the scroll position stays where the reader left it.
        if (group.IsExpanded)
        {
            expandedGroups.Add(group.Key);
            foreach (var item in ResultsView.Cast<Residual>().Where(i => i.Group == group).ToList()) Rows.Insert(++position, item);
        }
        else
        {
            expandedGroups.Remove(group.Key);
            while (position + 1 < Rows.Count && Rows[position + 1] is Residual { Nested: true } item && item.Group == group) Rows.RemoveAt(position + 1);
        }
    }

    private void GroupToggleClick(object sender, RoutedEventArgs e) { if ((sender as FrameworkElement)?.DataContext is AppGroup group) ToggleGroup(group); }
    // Buttons and checkboxes mark this event handled, so only the rest of the header row arrives here.
    private void RowMouseUp(object sender, MouseButtonEventArgs e) { if ((sender as FrameworkElement)?.DataContext is AppGroup group) ToggleGroup(group); }

    /// <summary>Adds restored entries back to the saved scan; its date still means “when the scan ran”.</summary>
    private async Task AddToSavedScan(IReadOnlyCollection<Residual> restored)
    {
        try
        {
            await EditSavedScan(saved =>
            {
                var known = saved.Select(i => i?["path"]?.GetValue<string>()).ToHashSet();
                foreach (var item in restored.Where(i => !known.Contains(i.Path))) saved.Add(JsonSerializer.SerializeToNode(item));
                return true;
            });
        }
        catch (Exception exc) when (exc is IOException or UnauthorizedAccessException or JsonException) { ShowError(exc); }
    }

    private async Task EditSavedScan(Func<JsonArray, bool> edit)
    {
        var path = Path.Combine(engine.DataDir, "last_scan.json");
        if (!File.Exists(path)) return;
        var scanned = File.GetLastWriteTimeUtc(path);
        var root = JsonNode.Parse(await File.ReadAllTextAsync(path));
        if (root?["items"] is not JsonArray saved || !edit(saved)) return;
        await File.WriteAllTextAsync(path + ".tmp", root.ToJsonString(new JsonSerializerOptions { WriteIndented = true }));
        File.SetLastWriteTimeUtc(path + ".tmp", scanned);
        File.Move(path + ".tmp", path, true);
    }
}
