# Artakalan

![Artakalan: uygulamaya göre gruplanmış kalıntılar (örnek veriler)](docs/kapak.webp)

Windows'ta uygulamaların geride bıraktığı dosya ve kayıtları inceleyen, sahiplik kanıtlarını gösteren
ve seçtiğiniz öğeleri yedekleyerek temizleyen masaüstü uygulaması (.NET 10 / WPF + Python motoru).
İşlemler çevrimdışı yapılır; isteğe bağlı internet araştırması açıkça kapatılabilir.

## Ekranlar

<p>
  <img src="docs/ekran-1.webp" width="49%" alt="Artakalan: uygulamaya göre gruplanmış kalıntılar (örnek veriler) 1" />
  <img src="docs/ekran-2.webp" width="49%" alt="Artakalan: uygulamaya göre gruplanmış kalıntılar (örnek veriler) 2" />
</p>

## Özellikler

- Dosya sistemi, kayıt defteri ve kurulu program kalıntılarını tarar; ürün/şirket/konum filtresi,
  tür ve durum filtreleri sunar.
- **Sahiplik kanıtı:** bir öğenin hangi uygulamaya ait olduğunu gösteren kanıtları ve risk
  açıklamalarını listeler; sahiplik puanı silme güvenliği yüzdesi olarak sunulmaz.
- **Uygulamaya göre gruplama:** aynı uygulamanın klasör ve kayıtları tek başlık altında toplanır.
- **Temizliği geri al:** temizlikten hemen sonra tek tıkla geri yükleme.
- **Güvenli temizlik:** önce yedek alır, yedekleme başarısız olursa silmeyi durdurur; yüklü veya
  paylaşılan öğeleri korur; işlem öncesi tam konum listesini gösterir.
- **Yedekler ekranı:** alınan yedekleri geri yükleme.
- **Rapor:** JSON veya CSV olarak tarama sonucu kaydetme.
- **İsteğe bağlı internet araştırması:** Wikidata ve Bing üzerinden ürün adı açıklaması ve kaynak
  bağlantıları; tam dosya yolu veya dosya içeriği gönderilmez, kapatılabilir.
- Açık/koyu/sistem teması, Türkçe arayüz.
- Klavye: `F5` tarama başlatır, `Ctrl+F` aramaya odaklanır, `Esc` süren taramayı durdurur.

## İndirme

Releases bölümündeki `Artakalan-<sürüm>-win-x64.zip` dosyasını çıkarıp `Artakalan.exe` dosyasını
çalıştırın. Python ve .NET çalışma zamanları paket içindedir. EXE yönetici (UAC) izni ister.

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

## Gizlilik ve sınırlar

- Yerel tarama dışında sunucu, bulut veya hesap yoktur.
- İnternet araştırması açıkken yalnızca ürün/öğe adı Wikidata ve Bing'e sorgu olarak gider; dosya yolu
  ve içeriği gönderilmez.
- Windows sertifika doğrulaması sistem politikasına göre ağ kullanabilir.
- Sahiplik puanı bir silme güvenliği yüzdesi değildir; son kararı kullanıcı verir.

## Lisans

MIT — ayrıntılar için [LICENSE](LICENSE) dosyasına bakın.
Üçüncü taraf bileşenler: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
