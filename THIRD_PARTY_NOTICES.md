# Üçüncü Taraf Bildirimleri

Kökteki [MIT lisansı](LICENSE) Artakalan'ın kendi kaynak kodu içindir. Windows ikili
paketindeki üçüncü taraf bileşenler kendi koşullarına tabidir; paketin tamamı MIT değildir.

| Dağıtılan bileşen | Koşullar ve paket içindeki bildirim |
| --- | --- |
| .NET / WPF çalışma zamanlarının açık kaynak bölümleri | MIT ve ilgili bileşen bildirimleri: `licenses/nuget/` |
| `coreclr.dll`, `Microsoft.DiaSymReader.Native.amd64.dll`, `PresentationNative_cor3.dll`, `vcruntime140_cor3.dll`, `wpfgfx_cor3.dll` | [.NET Library License](https://dotnet.microsoft.com/en-us/dotnet_library_license.htm): `licenses/Microsoft-.NET-Library-License.txt` |
| `D3DCompiler_47_cor3.dll` | [Windows SDK License](https://learn.microsoft.com/en-us/legal/windows-sdk/license): `licenses/Microsoft-Windows-SDK-License.md` |
| WPF UI / WPF UI Abstractions | MIT; Fluent System Icons dahil gömülü bileşenlerin bildirimi NuGet paketlerinin orijinal `ThirdPartyNotices.txt` dosyalarındadır: `licenses/nuget/` |
| CPython ve Windows Python dağıtımıyla gelen kütüphaneler | PSF ve ayrı bileşen lisansları (ör. OpenSSL 3, Apache-2.0); orijinal Windows `LICENSE.txt`: `engine/_internal/licenses/` |
| Pydantic, Pydantic Core, HTTPX ve toplanan diğer Python paketleri | Dağıtım paketlerinden kopyalanan sürüm bazlı lisans dosyaları: `engine/_internal/licenses/python-wheels/` |
| certifi / Mozilla CA kök sertifika verisi | [MPL-2.0](https://www.mozilla.org/en-US/MPL/2.0/); orijinal certifi bildirimi yukarıdaki dizinde, lisans metni `licenses/MPL-2.0.txt` içinde. Dağıtılan sürüm için kaynak: https://github.com/certifi/python-certifi/tags |
| PyInstaller bootloader | [GPL ve paket çıktısı için dağıtım istisnası](https://pyinstaller.org/en/stable/license.html); diğer bileşenlerin koşulları geçerlidir. |

Microsoft'un [Windows dosya bazlı lisans açıklamasına](https://github.com/dotnet/core/blob/main/license-information-windows.md)
bakın. Kendi kendine yeterli (`self-contained`) arşivi yeniden dağıtmadan önce yayıncı, Microsoft
bileşenlerinin dağıtım listelerini, Windows C/C++ çalışma zamanı dosyalarının kaynağını ve şartlarını
ve dış kullanıcıların kabulünü sağlama yükümlülüklerini kontrol etmelidir. Metinleri pakete koymak
tek başına bu koşulları yerine getirmez.

Yalnızca geliştirme: [pytest](https://github.com/pytest-dev/pytest/blob/main/LICENSE) MIT,
[pytest-asyncio](https://github.com/pytest-dev/pytest-asyncio/blob/main/LICENSE) Apache-2.0,
[Ruff](https://github.com/astral-sh/ruff/blob/main/LICENSE) MIT.

## Veri ve görsel kaynaklar

- [Wikidata yapılandırılmış verileri](https://www.wikidata.org/wiki/Wikidata:Licensing) CC0'dır.
  Bing sonuçları bu lisansa tabi değildir. İsteğe bağlı Bing RSS başlık ve özet kullanımına
  [Microsoft Hizmet Sözleşmesi](https://www.microsoft.com/en-us/servicesagreement#bingLayout) ve
  ilgili hak sahiplerinin koşulları uygulanır. Yeniden kullanım izni doğrulanamıyorsa önerilen
  çözüm uygulamada alıntı ve önbellek yerine tarayıcıda bir arama bağlantısı açmaktır.
- Bir varlığın repoda olması kökenini doğrulamaz. `Desktop/Assets/Logo.png`,
  `Desktop/Assets/Artakalan.ico` ve `data/signatures.json` için üretim/kaynak kayıtlarını
  yayınlamadan önce teyit edin. Ürün adları tanımlama içindir; herhangi bir üreticinin onayı
  veya desteği iddia edilmez.
