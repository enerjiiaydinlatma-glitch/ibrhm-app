# Enerji Aydınlatma — Tek katalog, üç müşteri grubu (28 Kasım 2026)

Hedef: Tek ürün kataloğu + tek stok + akıllı ticaret altyapısı üzerinde üç kanal:
1. **Ev müşterisi (B2C):** sepet → ödeme.
2. **Elektrikçi / bayi (B2B):** toptan fiyat, koli/adet kuralı, tekrar sipariş.
3. **Müteahhit / proje firması:** proje listesi veya dosya yükler → teklif alır.

İlke: Önce veri ve sistem, sonra tasarım. Güzel site ziyaretçi getirir; düzenli veri ve süreç siparişi yönetir.

## 1. Bugünkü gerçek durum (Shopify verisinden, 28 Kasım 2026)
- Plan: **Basic**, Plus değil. 110 ürün. Tek depo/konum. Şirket (B2B) hesabı: 0.
- Son 12 ayda 12 sipariş, çoğunlukla tek tek ürün; iki büyük sipariş toplam brüt satışın çoğunu oluşturuyor.
- Son 30 günde 1.570 oturum, 0 tamamlanan ödeme.

### Ürün verisi (ilk 100 ürün taranarak)
| Alan | Durum |
|---|---|
| Alış maliyeti | **Hiçbirinde yok** → kâr ve bayi fiyatı hesaplanamıyor |
| Ağırlık | ~%92'sinde 0 → kargo ücreti ve desi hesabı yok |
| Barkod (GTIN) | Yalnızca 6 üründe |
| Marka alanı (vendor) | Çoğu "Enerji Aydınlatma"; Horoz, Cata gibi markalar çoğunda yazılmamış → bayi markaya göre arayamaz |
| SKU düzeni | En az 5 farklı adlandırma (AVZ-001, EA-SPOT-3W-001, SPOT-12W-1, DUVAR-LED-BEYAZ, 600-000211-200-B) |
| Stok | Birçok üründe yuvarlak sayılar (80/80, 15/15, 100): gerçek sayım mı kontrol edilmeli |
| Stok takibi kapalı | Ovivo ürünlerinde (stok "100" yazıyor ama takip yok) → stok olmadan satış riski |
| Kategori | 5 üründe boş (Ovivo, Viko) |
| Ürün tipi boş | ~8 üründe |
| Teknik alanlar | Watt, Kelvin, lümen, IP, duy, voltaj, dimmer ayrı alan olarak yok; metin içinde |
| Fiyat tutarsızlıkları | Gold Dimmerli Avize 299 TL (muhtemel hata), 1,5W Cata spot 599 TL, iki ayrı 60x60 panel 599 TL / 800 TL |

## 2. Hedef mimari
**Tek gerçek kaynak: Shopify ürün kataloğu.** Her ürün için zorunlu alanlar:
- SKU (tek düzen), GTIN/barkod, marka, model kodu, kategori
- Teknik alanlar (metafield): watt, Kelvin, lümen, IP, duy tipi, voltaj, dimmer, ömür, ölçü
- Ağırlık/desi, koli içi adet, palet bilgisi
- Alış maliyeti, liste fiyatı, bayi fiyatı, proje fiyatı
- Garanti (1 yıl), CE/belge bilgisi, tedarikçi ve tedarik süresi
Bu alanlar bir kez doldurulur; üç kanal da aynı veriyi kullanır.

**Tek stok:** Tüm kanallar aynı konumdan düşer. Stok sayımı yapılır, takip açılır, düşük stok uyarısı kurulur.

**Üç kanal:**
- B2C: mevcut mağaza. Öncelik: ürün sayfası, kargo hesabı, stok doğruluğu, Merchant Center.
- B2B (elektrikçi/bayi): giriş yapan müşteriye toptan fiyat, minimum adet/koli kuralı, tekrar sipariş, vergi bilgisi ve fatura (e-fatura).
- Proje: form + dosya yükleme (metraj/ürün listesi) → teklif → taslak sipariş (draft order) → onay/ödeme.

## 3. Shopify Basic planın sınırı (doğrulanmadı, kontrol edilmeli)
- Shopify'ın "Şirketler/B2B kataloğu" özelliği API'de var (şu an 0 şirket). Basic planda ne kadarının açık olduğunu dokümantasyonda doğrulayamadım. Yönetim panelinde **Müşteriler → Şirketler** bölümüne bakarak ya da Shopify destek/fiyat sayfasından teyit et.
- Açık değilse seçenekler: (a) üst plana geçiş, (b) müşteri etiketi + toptan fiyat uygulaması, (c) teklif akışı taslak siparişle yönetilir (Basic'te de çalışır).
- Karar vermeden önce gerçek ihtiyacı ölç: bayi/proje talebi var mı? (Şimdiye kadar bunun kaydı yok.)

## 4. Aşamalı plan
**Aşama 0 (1–2 hafta) – Temizlik ve kararlar**
- Tedarikçi fiyat listeleri ve alış fiyatları toplanır.
- Fiyat tutarsızlıkları düzeltilir (299 TL avize vb.).
- Stok sayımı yapılır; Ovivo/Viko takip açılır; markalar (vendor) düzeltilir.

**Aşama 1 (2–4 hafta) – Ürün verisi**
- SKU düzeni, barkod, ağırlık, teknik metafield'lar, kategori.
- Ürünler CSV ile toplu güncellenir; Merchant Center'a GTIN ve kategori verilir.

**Aşama 2 (4–8 hafta) – Satış sistemi**
- Kargo (desi/ağırlık) ve vergi ayarları, e-fatura/ön muhasebe bağlantısı, iade/garanti süreci.
- B2C dönüşüm düzeltmeleri: ürün sayfası, ödeme adımı, ürün kutulu bloglar.

**Aşama 3 (8–12 hafta) – B2B ve proje**
- Bayi başvuru + onay akışı, toptan fiyat/kural, tekrar sipariş.
- Proje teklif formu (dosya yükleme) + teklif şablonu + taslak sipariş.

**Aşama 4 (sonra) – Akıllı katman**
- Ürün seçici/öneri (alan, tavan yüksekliği, Kelvin → ürün).
- Yapay zekâ ürün açıklama/özellik kontrolü, çok dilli katalog (ihracat için).
Veri kalitesi olmadan bu katman çalışmaz; bu yüzden en sonda.

## 5. Ölçüm
- Veri tamlığı: zorunlu alanları dolu ürün yüzdesi (hedef %100).
- B2C: sepet → ödeme dönüşümü, sipariş sayısı.
- B2B: aktif bayi sayısı, tekrar sipariş oranı. Proje: teklif sayısı ve kabul oranı.

## 6. Bu planın senden istediği kararlar
1. Alış fiyatı/tedarikçi listesini ver (yoksa kâr analizi yapılamaz).
2. Bayi ve proje için hedef indirim oranları (örn. bayi %X, proje %Y) ve minimum adet. Şu an sitedeki "toplu alımlarda %15–25 indirim" ifadesi doğrulanmadı.
3. Kimler bayi olabilir (vergi levhası şartı?), ödeme vadesi veriliyor mu?
4. Proje tekliflerini kim hazırlayacak, kaç gün içinde cevap verilecek?
5. Muhasebe/e-fatura programı hangisi?
