# Ürün verisi denetimi (28 Kasım 2026) — Aşama 0

Ayrıntı: `urun-veri-denetimi.csv` (110 ürün, 166 varyant; Excel'de açılır, "uyarılar" sütunu ürün bazlı sorunları gösterir).

## Sayılar
| Alan | Eksik / sorunlu |
|---|---|
| Alış maliyeti | 166 / 166 varyant (hepsi boş) |
| Barkod (GTIN) | 160 / 166 varyantta yok |
| Ağırlık | 157 / 166 varyantta 0 |
| SKU | 2 varyantta yok (Daire Sigorta Seti, Oda Anahtar-Priz Seti) |
| Stok takibi kapalı | 55 varyant (Ovivo, Viko, Siemens ve setler) — stok sayısı yazsa da sistem düşmüyor |
| Kategorisiz ürün | 15 |
| Ürün tipi boş | 8 |

## Bugün düzeltilenler
- 12 üründe marka alanı (vendor) düzeltildi: Horoz (4 trafo), Cata (7), Vorsi (1). Eskiden "Enerji Aydınlatma" yazıyordu.
- Cata Petek ürününde "2 Yıl Garanti" etiketi "1 Yıl Garanti" yapıldı.

## Senin kararın / bilgin gerekenler
1. **Siemens B Tipi sigorta fiyatı:** 6A 240 TL, 10A 264, 16A 288, 20A 300, 25A 312, 32A 336, ama **40A 220 TL**. 40A diğerlerinden ucuz görünüyor, muhtemelen yanlış.
2. **Siemens C Tipi sigorta (taslak):** 16A (145 TL) 20A'dan (135 TL) pahalı görünüyor. Ürün taslakta, yayınlamadan önce fiyatlar kontrol edilmeli.
3. **Gold Sarkıt Avize Dimmerli (AVZ-003): 299 TL** — muhtemelen hatalı.
4. **Cata 1.5W yuvarlak spot: 599 TL** — 7W Cata spot 399 TL iken 1.5W'ın daha pahalı olması şüpheli.
5. **İki 60x60 panel:** 599 TL (sıva altı) ve 800 TL (ofis); aynı ölçü, farklı fiyat. Farkı açıklayan bir özellik yoksa birleştirilebilir.
6. **Ovivo/Viko/Siemens stoku:** Ovivo'da "100" adet yazıyor ama takip kapalı; Viko ve Siemens'te stok 0 ve takip kapalı. Gerçek stok sayımı yapılıp takip açılmalı. (Ben açmadım: yanlış stok yazarsak olmayan ürün satılır.)
7. **Setler (Daire Sigorta, Oda Anahtar-Priz):** SKU yok ve stok 0. Set içeriği bileşen stoğuna bağlı değil; satış öncesi stok yönetimi gerek.

## Tedarikçiden/sayımdan gelmesi gerekenler
Alış fiyatı, barkod (GTIN), ürün ağırlığı/desi, koli içi adet, gerçek stok.
Bunlar gelince tek CSV ile toplu yüklenir (SKU, barkod, maliyet, ağırlık sütunları).
