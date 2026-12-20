# Üçüncü Taraf Bildirimleri

Artakalan aşağıdaki açık kaynak bileşenleri kullanır ve paket içinde dağıtır. Her bileşen kendi
lisansına tabidir.

| Bileşen | Lisans | Kaynak |
| --- | --- | --- |
| .NET / WPF | MIT | https://github.com/dotnet/wpf |
| WPF UI (lepoco/wpfui) | MIT | https://github.com/lepoco/wpfui |
| Python | PSF License | https://www.python.org/psf/license/ |
| PyInstaller bootloader | GPL + dağıtım istisnası | https://pyinstaller.org/en/stable/license.html |
| pydantic | MIT | https://github.com/pydantic/pydantic |
| httpx | BSD-3-Clause | https://github.com/encode/httpx |
| pytest, pytest-asyncio, ruff (yalnız geliştirme) | MIT | https://pytest.org |

## Notlar

- İnternet araştırması Wikidata ve Bing sorgularını kullanır; bu hizmetlerin kendi kullanım koşulları
  geçerlidir.
- Uygulama logosu ve ikonları proje sahibine aittir (`Desktop/Assets/Logo.png`, `Artakalan.ico`).

## Windows paketleri

Derleme işlemi bu dosyayı ve LICENSE metnini uygulama klasörüne kopyalar. Python ortamı ve NuGet bağımlılıklarındaki lisans metinleri `licenses/` altına eklenir. Derleme ortamında bulunan ek bileşenler de listelenebilir. Dağıtımdan önce klasörün tamamını arşivleyin.
