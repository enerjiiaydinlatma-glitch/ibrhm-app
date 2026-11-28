# Yazım ve kopya içerik taraması (28 Kasım 2026)

Taranan: 100 ürün (ilk sayfa), 60 makale, 15 koleksiyon, 49 sayfa. Not: ürünlerin 2. sayfası (10 ürün) ve 2. makale sayfası yalnızca gözle bakıldı. Makalelerin 2. sayfasında 8 makale daha var.

## 1. Gerçek yazım hataları
| Hata | Sayı | Nerede |
|---|---|---|
| **"şik" → "şık"** (Şik → Şık) | 39 yer: 32 ürün, 4 makale, 2 koleksiyon, 1 sayfa | Ürün açıklamaları, "2026 avize trendleri" makalesi, koleksiyonlar |
| "kontrolu" → "kontrolü" | 1 | Salon avize seçimi makalesi |
| "şarttir" → "şarttır" | 1 | Bahçe aydınlatması makalesi |
| "Ü rünlerimiz" (boşluklu) | 1 | Ofis koleksiyonu |
Raporun "şık yazımı" tespiti doğruymuş. Önceki mesajımda bu maddeyi yanlış okuyup "aynı kelimeyi iki kez yazıyor" demiştim, hatamdı.

## 2. Tutarsız yazım
- **Ampul / Ampül:** "ampül" 126 yerde, "ampul" 60 yerde geçiyor. TDK yazımı "ampul", ama "ampül" daha yaygın kullanılıyor. Birini seçip sabitlemek gerekir (öneri: sitede en çok geçen "ampül", ürün adlarında ise "Ampul" zaten kullanılıyor, kararı sen ver).

## 3. Kopya / çok benzer içerik
**Aynı konu iki ürün (birleştirme adayı):**
- "Salon LED Avize – Modern Salon Aydınlatması" ile "Modern Avize Salon – LED Salon Aydınlatması" (başlıklar kelime olarak aynı).
- "Modern LED Salon Avize – Salonunuz İçin İdeal Seçim" ile "Modern LED Salon Avizesi – Şık ve Enerji Tasarruflu" (açıklamalar %74 aynı).
- "Modern Yatak Odası LED Avize – Şık ve Huzurlu Aydınlatma" ile "Yatak Odası LED Avize – Huzurlu Aydınlatma" (%61 aynı).
Bunlar tek ürünün iki kopyası olabilir. Arama motoru kopya içerik olarak sayar. Aynı ürünse tekini kaldırıp yönlendirme eklemek ya da varyant yapmak gerekir. Ürünlerin gerçekten farklı olup olmadığını sen söyle.

**Şablondan türeyen ürünler (kopya sayılmaz ama zayıf):** ampul serisi (9W/20W/30W/50W), spot serisi (3W–18W), Cata 7W beyaz/siyah, İkili kasa beyaz/siyah, şarjlı masa lambası gold/siyah, klasik fener ikilisi. Bunlarda varyant olarak tek ürüne toplamak daha iyi.

**Tekrarlı başlık:** Birebir aynı başlık yok. Başlık sonunda rakam (örn. "Bant Armatür 1") yok. Başlıklar 100 karakteri aşmıyor.

## 4. Raporda iddia edilen ama bulunmayan
- "120 cm 40W Bant Armatür 1" gibi rakamlı başlık yok.
- "Collections/Koleksiyonlar" çiftliği başlık sorunu tema içinde; veri taramasında görünmez, tema ayarında bakılmalı.

## 5. Düzeltme
`urun-aciklama-duzeltme.csv`: 54 ürün için (42 ürün "2 yıl → 1 yıl", 32 ürün "şik → şık", bazıları ikisi birden; ayrıca iki üründe "500+/1000+" iddiasının kaldırılması). Shopify → Ürünler → İçe aktar, "mevcut ürünlerin üzerine yaz" işaretli.
Makale, koleksiyon ve sayfa düzeltmeleri (4 + 2 + 1 yer) için onay verirsen Shopify'dan doğrudan düzeltirim.

## 6. Shopify'da yapılan düzeltmeler (28 Kasım 2026)
- 6 makale: "şik/Şik → şık/Şık" (4 makale), "kontrolu → kontrolü", "şarttir → şarttır". Bahçe makalesindeki 3 eski ürün adresi güncel adreslerle değiştirildi.
- 3 koleksiyon (salon avize, duvar armatürleri, ofis): "şik → şık", "Ü rünlerimiz → Ürünlerimiz" ve ofis koleksiyonundaki "2 yıl garanti" → "1 yıl garanti".
- LED aydınlatma rehberi sayfası: "şik → şık" ve taramada kaçan 3 hata: "Dayanur → Dayanır", "noktasz → noktasız", "ömürlür → ömürlüdür".
- Doğrulama: canlı sayfalar okundu. Bir yazım hatası ("apligı") yazarken kendi hatam olarak çıktı ve düzeltildi.

## 7. Avize ürünleri (28 Kasım 2026)
Altı avizenin fotoğrafları incelendi: hepsi farklı modeller (kopya değil). Birleştirme yapılmadı. Başlık ve açıklamalar modele özel yeniden yazıldı (tasarım bilgisi yalnızca fotoğraflardan). "Menşei: Türkiye" satırı doğrulanamadığı için kaldırıldı; arama motoru açıklamalarındaki "2 yıl garanti" 1 yıl yapıldı. Bu ürünlerden CSV'de olan 2 tanesi `urun-aciklama-duzeltme.csv` dosyasından çıkarıldı (içe aktarma yeni metinleri ezmesin diye; CSV artık 52 ürün).
