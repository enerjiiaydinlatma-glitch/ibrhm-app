# Site yapı analizi (4 Aralık 2026)

Kaynak: Shopify yönetim verisi (menüler, sayfalar, koleksiyonlar, temalar). Canlı sayfa bot koruması nedeniyle taranamadı (403); bu yüzden hız, şema (JSON-LD), canonical ve tasarım kontrol EDİLMEDİ.

## Envanter
110 ürün · 15 koleksiyon · 47 sayfa (1 yayında değil) · 1 blog, 113 makale · 5 tema (1 canlı, 4 yayınlanmamış kopya) · 7 menü.

## Bulgular
**1. Menüler dağınık, bazı bağlantılar kırık**
- 7 menüden hangisinin sitede kullanıldığı görünmüyor. "Ana menü" (main-menu, 3 öğe) ile "ana-men" (18 öğe) iki ayrı menü var; 18 öğeli olan kullanılıyorsa çok kalabalık (rapor 6-8 öneriyordu).
- "Footer Menü" → "İLETİŞİM" /pages/iletisim: böyle bir sayfa yok (doğrusu /pages/contact). Kırık.
- "Altbilgi menüsü" → "Gizlilik tercihleriniz" /pages/data-sharing-opt-out: sayfa yayında değil. Kırık.
- Alt menülerde Gizlilik Politikası, İade-İptal, Teslimat ve KVKK Aydınlatma Metni yok (yasal sayfalar var ama bağlı değil).
- Üst menüde Anahtar-Priz-Sigorta, LED Ampül ve proje teklif formu yok: yeni elektrikçi/bayi hedefiyle çelişiyor.

**2. Üç müşteri grubu için giriş yok**
- Ev müşterisi: koleksiyonlar var.
- Elektrikçi/bayi: ayrı bölüm, başvuru, toptan fiyat yok.
- Müteahhit: "Toptan ve Proje" menüsü bir ürün koleksiyonuna (10 ürün) gidiyor; teklif formu sayfası (/pages/proje-teklif) menüde değil.

**3. Fazla ve birbirini yiyen sayfalar**
- ~25 adet "… 2026" kategori sayfası (led-panel-aydinlatma, avize-aydinlatma, abajur, gece-lambasi...) ve aynı konulu koleksiyonlar. Aynı aramaya iki sayfa yarışır (kopya içerik). Bazıları (abajur, gece lambası, masa lambası) satılan ürünle ilgisiz olabilir.
- KVKK iki ayrı sayfa (kvkk, kvkk-kisisel-verilerin-korunmasi); iade için üç sayfa (kargo-ve-iade, iade-iptal, teslimat). Tekilleştirilmeli, yasal metinlerle tutarlı olmalı.

**4. Koleksiyonlar**
- 15 koleksiyon, çoğunun SEO başlığı boş (başlık otomatik). Sadece 4'ünde özel başlık var.
- Üst üste binen koleksiyonlar: Ev Aydınlatması (26) içinde avize, spot, şerit zaten var.

**5. Temalar**
- 4 yayınlanmamış tema kopyası duruyor. "Garanti 1 yıl düzeltmeli kopya" yayınlanmayı bekliyor; canlı temada hâlâ "2 yıl garanti" yazıyor.

**6. İçerik**
- 113 makale, en çok trafiği ilk 10-15 makale alıyor. Ürün kutusu 11 makalede var.

## Öneri (sıralı)
1. Aynı gün: kırık 2 footer bağlantısını düzelt; "Garanti 1 yıl" temasını yayınla.
2. Üst menü: Ev Aydınlatması · LED Şerit & Ampül · Avize · Elektrik (Anahtar/Priz/Sigorta) · Dış Mekan · Endüstriyel · Bayi & Proje · Rehberler. Alt gruplar açılır menüde.
3. Yasal bağlantılar alt menüde tek yerde: Gizlilik, İade-İptal, Teslimat, Mesafeli Satış, KVKK.
4. Sayfa temizliği: kopya ve ilgisiz "… 2026" sayfalarını koleksiyona yönlendir (301), silme yerine önce yönlendirme.
5. "Bayi & Proje" için tek sayfa: başvuru formu (firma adı, vergi no, ihtiyaç, dosya yükleme).
6. Koleksiyonlara SEO başlığı yaz, Anahtar-Priz-Sigorta'yı menüye al.

## Doğrulanmadı
Canlı sayfa hızı, mobil görünüm, JSON-LD şeması, canonical, sohbet modülü hatası. Bunun için sayfayı tarayıcıda açıp ekran görüntüsü ya da Search Console verisi lazım.

## Uygulananlar (4 Aralık 2026)
- "Footer Menü": İLETİŞİM bağlantısı /pages/iletisim → /pages/contact.
- "Altbilgi menüsü": yayında olmayan "Gizlilik tercihleriniz" yerine Gizlilik Politikası bağlandı.
- "Footer - Yasal": Gizlilik Politikası, İade ve İptal Politikası, Teslimat Politikası eklendi.
- Düzeltme: iki KVKK sayfası kopya değil; biri "Politika", diğeri "Aydınlatma Metni". Tek menüde ikisi de bulunmalı (şu an "Aydınlatma Metni" menüde yok, eklenmeli).
- Yasal sayfaların içeriği (adres, e-posta, 1 yıl garanti, 2 iş günü kargo, 1.000 TL/149 TL) tutarlı bulundu. Gizlilik Politikası Nisan 2026 tarihli Shopify şablonu.
