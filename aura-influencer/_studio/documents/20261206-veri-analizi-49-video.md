# 49 videonun gerçek verisi: analiz (6 Aralık 2026, `Aura.bat analiz` çıktısı)

Veri: operatörün PC'sindeki `learn_data.json` (YouTube API + Analytics + TikTok eşleşmesi), "sonuç" = 48. saat izlenmesi (yoksa toplam). Analiz: medyan, Spearman sıra korelasyonu, permütasyon testi. **n küçük, çok sayıda karşılaştırma yapıldı (çoklu test düzeltmesi YOK): hepsi keşifsel HİPOTEZ.**

## Güçlü bulgular
1. **Konu türü:** gerçek yer/gizem videoları medyan 47 (n=26), Ekim'deki yapay zekâ haber/günlük videoları 22 (n=18), diğer haber/günlük 15,5 (n=4). Yer konuları haberden iyi (kısmen ayrı dönemler: dönem etkisiyle karışık).
2. **Konunun TANINMIŞLIĞI en büyük etki:** tanınmış yer setleri (nazca, moai, petra, hagia, abyss, ice, pyramid) medyan **158 (n=14)**, diğerleri (gobekli, derinkuyu, cern, stonehenge, vault, gears, studio…) **35 (n=12)**. Set medyanları: nazca 550, moai 224, hagia 165, ice 161, abyss 155, petra 133 | cern 59, stonehenge 46, pyramid 45, derinkuyu 41, gobekli 38, studio 20, vault 18, gears 9.
3. **Yayın saati (zayıf-orta):** tanınmış konular içinde 17:00 TSİ ÖNCESİ medyan **227 (n=6)** vs sonrası **97 (n=8)**; permütasyon p≈0,04 (tek yönlü, keşifsel). Tüm yer videolarında Spearman(izlenme, saat) = −0,44 (n=26). Örnek: Petra 14:05 → 241, Hagia 14:45 → 118, Easter 16:55 → 244; Blood Falls 18:20 → 161 İSTİSNA. Not: Stonehenge Tour 16:27 çıktı (46) ama tanınmış set değil.

## Eski iddialarımın DÜZELTMESİ
- **"Tour biçimi klasikten 3 kat iyi" YANLIŞTI (karıştırıcı etken):** tanınmış konular içinde Tour medyan 118 (n=7), klasik 204 (n=7). 3B Tour biçiminin klasik biçimi geçtiğine dair kanıt YOK; Tour'ların çoğu tanınmış konu + öğleden sonra yayınlanmıştı.
- **"≤4 kelimelik ilk cümle daha iyi" KANITLANMADI:** tanınmış konular içinde kanca ≤7 kelime 155 (n=9), ≥8 kelime 204 (n=5) (ters yön); tanınmış olmayanlarda 48 vs 23. Genel Spearman(izlenme, kanca kelime) = −0,25 (n=26, zayıf). ≤4 kelime n=3 ve hepsi tanınmış konu (Petra, Hagia, Derinkuyu).
- **Kanca türü:** sayı-önce 46 (n=13), davet 82 (n=5), iddia 118 (n=5), soru 55 (n=3): sayı-önce kancasının üstünlüğü yok.

## Diğer
- **TikTok sabit havuz:** 25 videoda medyan 122, min 48, maks 216; YouTube ile korelasyon 0,34 (n=19, zayıf). TikTok videoları ayıran bir ölçüt vermiyor.
- **Tutma %:** izlenmeyle Spearman 0,23 (zayıf). Çok az izlenen videolar yüksek % verebiliyor (Pyramid klasik %93,6 / 9 izlenme).
- **Etkileşim ~0:** 49 videoda toplam yorum ~5, beğeni ~20.
- Nazca klasik 1.061: tek video toplamın ~1/3'ü; Nazca Tour 39 (aynı konu, ret %19,4 en düşük Tour tutması).

## Karar / test
- Konu seçimi = ana kaldıraç: tanınmış, aranan yerler. Ek kaldıraç (hipotez): 17:00 öncesi yayın.
- Falsifiye edilebilir tahmin (Mariana Trench, abyss, tanınmış, öğleden sonra): model doğruysa 48 saatte **≥150**; **≤60** ise saat etkisi gerçek değil (veya konu yetmiyor).
- 3B Tour görselleri yatırımı kanıtlanmadı; klasik biçimle (daha sade) aynı konuda A/B düşünülmeli.
