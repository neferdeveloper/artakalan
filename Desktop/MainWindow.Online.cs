using System.Diagnostics;
using System.IO;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;

namespace Artakalan.Desktop;

public partial class MainWindow
{
    private async void LookupClick(object sender, RoutedEventArgs e)
    {
        var original = CurrentItem;
        if (original == null || Busy) return;
        SetBusy(true);
        ScanHeading = "İnternet kaynakları araştırılıyor…";
        ScanDescription = original.Title;
        Progress = 0;
        StatusLabel = "Seçili öğe için internet kaynakları araştırılıyor…";
        try
        {
            var result = await engine.RunAsync(new { command = "lookup", item = original });
            var updated = result.Deserialize<Residual>() ?? throw new InvalidOperationException("Araştırma sonucu okunamadı.");
            updated.Selected = original.Selected;
            var index = items.IndexOf(original);
            if (index >= 0)
            {
                original.PropertyChanged -= ItemChanged;
                updated.PropertyChanged += ItemChanged;
                items[index] = updated;
                RefreshStats();
                if (CurrentItem == original || CurrentItem == null) CurrentItem = updated;
            }
            Progress = 100;
            ScanHeading = "Araştırma tamamlandı.";
            ScanDescription = updated.OnlineStatusLabel;
            StatusLabel = updated.OnlineStatusLabel;
            await SaveLookupResult(updated);
        }
        catch (Exception exc) { ShowError(exc); }
        finally { SetBusy(false); }
    }

    private async Task SaveLookupResult(Residual updated)
    {
        var path = Path.Combine(engine.DataDir, "last_scan.json");
        if (!File.Exists(path)) return;
        var root = JsonNode.Parse(await File.ReadAllTextAsync(path));
        if (root?["items"] is not JsonArray saved) return;
        for (var index = 0; index < saved.Count; index++)
        {
            if (saved[index]?["id"]?.GetValue<string>() != updated.Id || saved[index]?["path"]?.GetValue<string>() != updated.Path) continue;
            saved[index] = JsonSerializer.SerializeToNode(updated);
            await File.WriteAllTextAsync(path + ".tmp", root!.ToJsonString(new JsonSerializerOptions { WriteIndented = true }));
            File.Move(path + ".tmp", path, true);
            return;
        }
    }

    private void OpenSourceClick(object sender, RoutedEventArgs e)
    {
        if ((sender as Button)?.Tag is not string link || !Uri.TryCreate(link, UriKind.Absolute, out var uri)
            || (uri.Scheme != "https" && uri.Scheme != "http") || uri.IsLoopback || !string.IsNullOrEmpty(uri.UserInfo)) return;
        try { Process.Start(new ProcessStartInfo(uri.AbsoluteUri) { UseShellExecute = true }); }
        catch (Exception exc) { ShowError(exc); }
    }
}
