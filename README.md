# Artakalan

Windows'ta uygulamaların geride bıraktığı dosya ve kayıtları inceleyen, sahiplik kanıtlarını gösteren
ve seçtiğiniz öğeleri yedekleyerek temizleyen masaüstü uygulaması (.NET 10 / WPF + Python motoru).
İşlemler çevrimdışı yapılır; isteğe bağlı internet araştırması açıkça kapatılabilir.

## Özellikler

- Dosya sistemi, kayıt defteri ve kurulu program kalıntılarını tarar; ürün/şirket/konum filtresi,
  tür ve durum filtreleri sunar.
- **Sahiplik kanıtı:** bir öğenin hangi uygulamaya ait olduğunu gösteren kanıtları ve risk
  açıklamalarını listeler; sahiplik puanı silme güvenliği yüzdesi olarak sunulmaz.
- **Güvenli temizlik:** önce yedek alır, yedekleme başarısız olursa silmeyi durdurur; yüklü veya
  paylaşılan öğeleri korur; işlem öncesi tam konum listesini gösterir.
- **Yedekler ekranı:** alınan yedekleri geri yükleme.
- **Rapor:** JSON veya CSV olarak tarama sonucu kaydetme.
- **İsteğe bağlı internet araştırması:** Wikidata ve Bing üzerinden ürün adı açıklaması ve kaynak
  bağlantıları; tam dosya yolu veya dosya içeriği gönderilmez, kapatılabilir.
- Açık/koyu/sistem teması, Türkçe arayüz.
- Klavye: `F5` tarama başlatır, `Ctrl+F` aramaya odaklanır, `Esc` süren taramayı durdurur.

## İndirme

Releases bölümündeki `Artakalan-4.2.1-win-x64.zip` dosyasını çıkarıp `Artakalan.exe` dosyasını
çalıştırın. Python ve .NET çalışma zamanları paket içindedir. EXE yönetici (UAC) izni ister.
4.2.1 eski pakettir ve bu repodaki yeni paketleme adımlarıyla geriye dönük olarak değişmez.

## Kullanım

1. Taramayı başlatın; şirket, ürün veya konum arayın.
2. Bir öğe seçip sağdaki sahiplik kanıtlarını ve risk açıklamalarını inceleyin.
3. Temizlenecek öğeleri işaretleyip **Yedekle ve temizle** düğmesine basın.

Veriler: dağıtım yerinde `backups/`, `logs/` ve `last_scan.json`; başka bir konuma taşındığında
`%LOCALAPPDATA%/ArtakalanSilici` kullanılır. `settings.json` tema/internet tercihini,
`online_cache.json` araştırma önbelleğini saklar.

## Geliştirme

Gereksinimler: .NET 10 SDK, Python 3.12+.

```
Desktop/          C# / .NET 10 / WPF arayüz (WPF UI 4.3) ve motor istemcisi
services/         tarama, sahiplik, risk, yedekleme, imza sözlüğü
models/, data/    şemalar ve imza verisi
desktop_worker.py arayüz ile Python motoru arasındaki protokol
tests/            motor ve protokol testleri
```

```powershell
# Testler
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest -q

# Geliştirme
dotnet run --project Desktop\Artakalan.Desktop.csproj

# Paketleme (dist\Artakalan)
powershell -NoProfile -ExecutionPolicy Bypass -File build.ps1
```

Paketleme mevcut `dist/Artakalan` klasörünü değiştirmez. Yeni paket hazırlamadan önce bu klasörü
başka bir konuma taşıyın. Yeni pakette kök `LICENSE`, `THIRD_PARTY_NOTICES.md`, `licenses/` ve
`engine/_internal/licenses/` dizinlerinin çıktıda bulunduğunu doğrulayın. Dağıtım koşulları için
[üçüncü taraf bildirimlerini](THIRD_PARTY_NOTICES.md) okuyun.

## Gizlilik ve sınırlar

- Yerel tarama dışında sunucu, bulut veya hesap yoktur.
- İnternet araştırması açıkken yalnızca ürün/öğe adı Wikidata ve Bing'e sorgu olarak gider; dosya yolu
  ve içeriği gönderilmez.
- Windows sertifika doğrulaması sistem politikasına göre ağ kullanabilir.
- Sahiplik puanı bir silme güvenliği yüzdesi değildir; son kararı kullanıcı verir.

## Lisans

Artakalan kaynak kodu MIT lisanslıdır: [LICENSE](LICENSE).
Üçüncü taraf bileşenler: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
