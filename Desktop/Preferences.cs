using System.IO;
using System.Text.Json;

namespace Artakalan.Desktop;

public sealed class Preferences
{
    public string Theme { get; set; } = "light";
    public bool OnlineEnabled { get; set; } = true;
    public bool GroupByApp { get; set; } = true;

    public static Preferences Load(string path)
    {
        try { return JsonSerializer.Deserialize<Preferences>(File.ReadAllText(path)) ?? new(); }
        catch (Exception e) when (e is IOException or JsonException or UnauthorizedAccessException) { return new(); }
    }

    public void Save(string path)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        var temp = path + ".tmp";
        File.WriteAllText(temp, JsonSerializer.Serialize(this, new JsonSerializerOptions { WriteIndented = true }));
        File.Move(temp, path, true);
    }
}
