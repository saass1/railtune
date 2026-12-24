# Railtune

Bir şarkıyı Minecraft Java'da çalan bir nota bloğu makinesine çevirir. MIDI, Note Block Studio (`.nbs`), MP3 ve WAV açar.

![Uygulama Ode to Joy çalarken](docs/demo.gif)

[English](README.md)

Şarkıyı açıyorsun, dinliyorsun, beğenmediğin yeri değiştirip düğmeye basıyorsun. İster yeni bir dünya oluşuyor, ister kendi survival dünyana küçük bir makine kuruluyor.

Oyunda üç şekilde dinlenebiliyor:

- **Vagonla.** Notalar rayın iki yanında, sen yanlarından geçiyorsun. Uzun şarkılar için en iyisi bu, çünkü müzik hep yanında kalıyor.
- **Yürüyerek.** Ezgi, akor, bas ve davul ayrı redstone hatlarında çalıyor.
- **Kompakt.** Düğmeli küçük bir makine. Yukarı ya da ileri doğru büyüyor.

## Çalıştırma

Windows ve Python 3.10 ya da 3.11 gerekiyor.

```
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python app.py
```

Sonraki seferlerde `railtune.bat` dosyasına çift tıklaman yeterli.

MP3 ve WAV için büyük paketi de kur. PyTorch indirdiği için birkaç gigabayt tutar:

```
.venv\Scripts\python -m pip install -r requirements-audio.txt
```

`build_exe.bat` tek dosyalık bir exe yapar. Exe, MIDI ve NBS'yi kendi başına açar; MP3 ve WAV için yine yukarıdaki `.venv` klasörü gerekir.

Uygulama tarayıcıda açılır ama yalnızca kendi bilgisayarınla konuşur, hiçbir yere dosya yüklemez. Türkçe, İngilizce, Almanca, İspanyolca, Fransızca, Portekizce ve Rusça var.

## Survival dünyasına kurma

*Kompakt*'ı, sonra kendi dünyanı seç. Gezdiğin yerlerin haritası çıkar. Bir yere tıkla ya da koordinat yaz; hangi blokların kazılacağını uygulama söyler.

Dünyana yalnızca bir veri paketi klasörü eklenir, başka dosyaya dokunulmaz. Oyuna gir, işaretli alanı kaz, dışarı çık; makine bedavaya kurulur. Hile açman gerekmez.

Makine bedava olduğu için malzemesi sökülemez: tek bir blok eksilirse hepsi bir anda kaybolur ve yere hiçbir şey düşmez. TNT, creeper ve piston için de böyle. `/trigger railtune1` yeniden kurar ya da kaldırır.

Yine de önce dünyanın yedeğini al.

## Sürümler

Tek paket 1.19.4 ve sonrasında çalışır.

| Sürüm | Neye baktım |
|---|---|
| 1.21.8, 1.21.10, 1.21.11, 26.3 | oyunun kendi test sunucusunda kuruldu, çaldı, bozuldu |
| 1.19.4, 1.20, 1.20.6, 1.21.4 | komutlar ve bloklar oyunun kendi listesiyle karşılaştırıldı, çalınmadı |

## MP3'ten ne beklemeli

En iyi sonuç MIDI ile çıkar. MP3 ve WAV'da şarkıyı çalgılara [Demucs](https://github.com/adefossez/demucs) ayırır, notaları [Basic Pitch](https://github.com/spotify/basic-pitch) tahmin eder. Şarkıyı tanırsın ama yanlış notalar olur. Vokali flüt çalar, yani söz duyulmaz.

Gerisi oyunun sınırı. Redstone 0,1 saniyelik adımlarla çalıştığı için vuruşlar eşit kalsın diye tempo biraz oynar. Çok hızlı geçişler birbirine karışabilir, nota bloğu da sesi uzatamaz.

Yalnızca kullanma iznin olan şarkıları kullan. Örnek üç şarkının telif süresi çoktan doldu.

## Komut satırı

```
python midi2mc.py sarki.mid --name "Şarkım" --out "%appdata%\.minecraft\saves"
```

Diğer seçenekler `python midi2mc.py --help` ile görünür. `.schem`, `.nbs` ve WAV da yazabilir.

## Kod

Hepsi `railtune/` içinde. Şarkı sırayla `events.py` (okuma), `arrange.py` (neyi hangi çalgı çalacak), `layout_*.py` (bloklar nereye) ve `world.py` ya da `datapack.py` (yazma) dosyalarından geçer.

Yazmadan önce `circuit.py` düğmeye basıldığı andan başlayarak redstone'u simüle eder ve her notanın bir kez, doğru anda çaldığına bakar.

```
.venv\Scripts\python -m unittest discover -s tests
```

`tests/oyun_testi.py` makineyi bilgisayarında kurulu bir Minecraft sürümünde çalıştırır (1.21.6 ve sonrası).

## Lisans

MIT. Mojang ya da Microsoft ile ilgisi yoktur. İçinde oyun dosyası yok; ön dinleme senin Minecraft kurulumundaki sesleri kullanır.
