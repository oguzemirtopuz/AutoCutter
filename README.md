<div align="center">
  <h1>🎬 BabaClutch VAD Auto-Cutter v2.0</h1>
  <p><strong>Yapay Zeka Destekli Otomatik Video Ses Kesme Aracı</strong></p>
</div>

<br/>

## 🚀 Proje Hakkında

**BabaClutch VAD Auto-Cutter**, saatler süren videoları ve yayınları editlemekle uğraşan kurgucuların, içerik üreticilerinin ve yayıncıların hayatını kurtaran, Python tabanlı bir otomasyon aracıdır.

Videolarınızın "sessiz" ve "ölü" kısımlarını saniyeler içinde **Yapay Zeka (Silero VAD)** ile tespit eder. Sonuç olarak size DaVinci Resolve, Premiere Pro gibi programlara saniyeler içinde aktarabileceğiniz, otomatik olarak kırpılmış bir **EDL (Edit Decision List)** dosyası sunar.

> "Artık jump-cut yaparken saatlerinizi harcamanıza gerek yok. Bırakın yapay zeka sizin yerinize dinlesin."

---

## ✨ Özellikler

- 🎙️ **Dinamik Çoklu Kanal Desteği:** Videonuzdaki istediğiniz kadar mikrofonu/ses izini ayırabilir ve eşzamanlı olarak yapay zekaya dinletebilirsiniz.
- 🤖 **Silero VAD Yapay Zeka Entegrasyonu:** Gelişmiş PyTorch modelleri ile kusursuz "insan sesi" tespiti.
- 🎧 **Dahili Ses Önizleme (Dinle Butonu):** Hangi ses izinin kime ait olduğunu bulmak için arayüzden çıkmadan sesin ilk 10 saniyesini dinleyebilirsiniz.
- ⚙️ **Esnek Parametreler:** 
  - **Margin:** Konuşmanın robotik kesilmemesi için ayarlanabilir nefes/güvenlik payı.
  - **Threshold:** Mikrofonunuzun gürültüsüne göre ayarlanabilen ses tanıma hassasiyeti.
- 📝 **Otomatik EDL Üretimi:** Üretilen dosyayı tek tıkla montaj programınıza aktarın.

---

## 🛠️ Kurulum

Projeyi yerel bilgisayarınızda çalıştırmak için aşağıdaki adımları izleyin:

### 1. Gereksinimler
Sisteminizde [Python 3.8+](https://www.python.org/downloads/) ve [FFmpeg](https://ffmpeg.org/download.html) yüklü, ve PATH ortam değişkenine ekli olmalıdır.

### 2. Projeyi İndirin
```bash
git clone https://github.com/oguzemirtopuz/BabaClutch-AutoCutter.git
cd BabaClutch-AutoCutter
```

### 3. Kütüphaneleri Yükleyin
```bash
pip install -r requirements.txt
```

---

## 💡 Kullanım

Programı çalıştırmak çok basit:

```bash
python main.py
```

1. **MKV Dosyanızı Seçin:** `Seç & Tara` butonu ile videonuzu yükleyin.
2. **Kanalları Ayarlayın:** İlgili ses izlerini bulun, "Dinle" butonu ile kimin konuştuğunu doğrulayın ve kanal isimlerini girin.
3. **Parametreleri Girin:** Videonuzun FPS değerini yazın. Margin ve Threshold değerlerini kendi tarzınıza göre ayarlayın (Varsayılanlar çoğu zaman en iyisidir).
4. **Analizi Başlatın:** "Analiz Et & EDL Üret" tuşuna basın.
5. **DaVinci Resolve'a Aktarın:** 
   * DaVinci'yi açın.
   * `File > Import > Timeline > EDL` yolunu izleyerek oluşturulan `.edl` dosyasını seçin.

---

## 🤝 Katkıda Bulunma (Contributing)
1. Bu depoyu (repository) Fork'layın.
2. Yeni bir özellik dalı (branch) oluşturun: `git checkout -b ozellik/YeniGelistirme`
3. Değişikliklerinizi yapın ve kaydedin (commit): `git commit -m 'Harika bir özellik eklendi'`
4. Dalınızı gönderin (push): `git push origin ozellik/YeniGelistirme`
5. Bir Pull Request açın.

---

<div align="center">
  <br/>
  <b>Developed with ❤️ by <a href="https://github.com/oguzemirtopuz">Oğuz Emir Topuz</a></b>
</div>
