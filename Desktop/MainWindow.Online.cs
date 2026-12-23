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
        if (CurrentItem != null) await LookupAsync(CurrentItem);
    }

    private async Task LookupAsync(Residual original)
    {
        if (Busy) return;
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

    private Task SaveLookupResult(Residual updated) => EditSavedScan(saved =>
    {
        for (var index = 0; index < saved.Count; index++)
        {
            if (saved[index]?["id"]?.GetValue<string>() != updated.Id || saved[index]?["path"]?.GetValue<string>() != updated.Path) continue;
            saved[index] = JsonSerializer.SerializeToNode(updated);
            return true;
        }
        return false;
    });

    private void OpenSourceClick(object sender, RoutedEventArgs e)
    {
        if ((sender as Button)?.Tag is not string link || !Uri.TryCreate(link, UriKind.Absolute, out var uri)
            || (uri.Scheme != "https" && uri.Scheme != "http") || uri.IsLoopback || !string.IsNullOrEmpty(uri.UserInfo)) return;
        try { Process.Start(new ProcessStartInfo(uri.AbsoluteUri) { UseShellExecute = true }); }
        catch (Exception exc) { ShowError(exc); }
    }
}
