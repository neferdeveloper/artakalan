using System.IO;
using System.Windows;

namespace Artakalan.Desktop;

public partial class App : Application
{
    private void OnStartup(object sender, StartupEventArgs e)
    {
        DispatcherUnhandledException += (_, args) =>
        {
            var log = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "ArtakalanSilici", "logs");
            Directory.CreateDirectory(log);
            File.AppendAllText(Path.Combine(log, "ui-errors.log"), args.Exception + Environment.NewLine);
            MessageBox.Show(args.Exception.Message, "Artakalan · İşlem tamamlanamadı", MessageBoxButton.OK, MessageBoxImage.Error);
            args.Handled = true;
        };
        var testing = e.Args.Contains("--self-test") || e.Args.Contains("--visual-test");
        var window = new MainWindow { SelfTestMode = testing, CaptureVisuals = e.Args.Contains("--visual-test") };
        MainWindow = window;
        if (testing)
            window.Loaded += async (_, _) => await window.RunSelfTest();
        window.Show();
    }
}
