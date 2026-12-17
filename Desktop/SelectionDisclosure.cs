namespace Artakalan.Desktop;

internal readonly record struct SelectionDisclosure(int Selected, int VisibleSelected)
{
    public int Hidden => System.Math.Max(0, Selected - System.Math.Max(0, VisibleSelected));

    public string FilterSuffix => Hidden == 0 ? "" : $" · {Hidden} filtre dışında";

    public string ConfirmationNote => Hidden == 0
        ? ""
        : $"\n\nSeçilen {Hidden} öğe geçerli filtre nedeniyle listede görünmüyor. Onaylarsanız bu öğeler de işleme dahil olacak.";
}
