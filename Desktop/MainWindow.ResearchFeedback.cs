using System.Windows;

namespace Artakalan.Desktop;

public partial class MainWindow
{
    private OnlineResearchOverview researchOverview = new();
    private bool onlineSourcesOnly;
    public OnlineResearchOverview ResearchOverview
    {
        get => researchOverview;
        private set { researchOverview = value; Changed(); Changed(nameof(CanShowOnlineSources)); }
    }
    public bool CanShowOnlineSources => !Busy && ResearchOverview.SourceItems > 0;
    public string SourceFilterLabel => onlineSourcesOnly ? "Tüm öğeleri göster" : "Kaynak bulunanları göster";

    private void SourceFilterClick(object sender, RoutedEventArgs e)
    {
        onlineSourcesOnly = !onlineSourcesOnly;
        Changed(nameof(SourceFilterLabel));
        RefreshView();
    }
}
