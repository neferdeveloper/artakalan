using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.Json;

namespace Artakalan.Desktop;

public sealed class EngineClient
{
    public string? ProjectRoot { get; }
    public string DataDir { get; }
    public EngineClient()
    {
#if DEBUG
        // Development builds may launch the source tree; this code is absent in Release.
        for (var directory = new DirectoryInfo(AppContext.BaseDirectory); directory != null; directory = directory.Parent)
            if (File.Exists(Path.Combine(directory.FullName, "desktop_worker.py"))) { ProjectRoot = directory.FullName; break; }
#endif
        DataDir = ProjectRoot ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "ArtakalanSilici");
        Directory.CreateDirectory(DataDir);
    }

    public async Task<JsonElement> RunAsync(object request, Action<string, JsonElement>? update = null, CancellationToken cancellation = default)
    {
        cancellation.ThrowIfCancellationRequested();
        var bundled = Path.Combine(AppContext.BaseDirectory, "engine", "Artakalan.Engine.exe");
        var start = new ProcessStartInfo {
            UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8,
            StandardInputEncoding = new UTF8Encoding(false),
            WorkingDirectory = ProjectRoot ?? AppContext.BaseDirectory
        };
        if (File.Exists(bundled))
        {
            // Fail closed on a substituted engine directory or file.
            if ((File.GetAttributes(bundled) & FileAttributes.ReparsePoint) != 0 ||
                (File.GetAttributes(Path.GetDirectoryName(bundled)!) & FileAttributes.ReparsePoint) != 0)
                throw new InvalidOperationException("Tarama motoru bağlantı üzerinden çalıştırılamaz.");
            start.FileName = bundled;
        }
#if DEBUG
        else if (ProjectRoot != null && File.Exists(Path.Combine(ProjectRoot, ".venv", "Scripts", "python.exe")))
        {
            start.FileName = Path.Combine(ProjectRoot, ".venv", "Scripts", "python.exe");
            start.ArgumentList.Add("-u");
            start.ArgumentList.Add(Path.Combine(ProjectRoot, "desktop_worker.py"));
        }
#endif
        else throw new InvalidOperationException("Tarama motoru bulunamadı. Uygulamayı engine klasörüyle birlikte çalıştırın veya build.ps1 ile derleyin.");
        start.Environment["ARTAKALAN_DATA_DIR"] = DataDir;
        start.Environment["PYTHONIOENCODING"] = "utf-8";
        using var process = new Process { StartInfo = start };
        process.Start();
        using var registration = cancellation.Register(() => { try { if (!process.HasExited) process.Kill(entireProcessTree: true); } catch (InvalidOperationException) { } });
        var stderr = process.StandardError.ReadToEndAsync();
        await process.StandardInput.WriteLineAsync(JsonSerializer.Serialize(request));
        process.StandardInput.Close();
        JsonElement? result = null;
        string? failure = null;
        while (await process.StandardOutput.ReadLineAsync() is { } line)
        {
            cancellation.ThrowIfCancellationRequested();
            if (string.IsNullOrWhiteSpace(line)) continue;
            using var doc = JsonDocument.Parse(line);
            var kind = doc.RootElement.GetProperty("type").GetString() ?? "";
            var data = doc.RootElement.GetProperty("data").Clone();
            if (kind == "error") failure = data.GetString();
            else if (kind == "result") result = data;
            else update?.Invoke(kind, data);
        }
        await process.WaitForExitAsync();
        cancellation.ThrowIfCancellationRequested();
        var errors = await stderr;
        if (failure != null) throw new InvalidOperationException(failure);
        if (result == null || process.ExitCode != 0) throw new InvalidOperationException("Motor işlemi tamamlanamadı. " + errors[..Math.Min(errors.Length, 700)]);
        return result.Value;
    }
}
