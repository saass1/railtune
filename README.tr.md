# Railtune

Verdiğin şarkıyı Minecraft'ta nota bloklarıyla çalar. MIDI, NBS, MP3 ve WAV açıyor. Java sürümü için.

![Railtune](docs/demo.gif)

[English](README.md)

## Kurulum

1. Yukarıdaki yeşil **Code** düğmesinden **Download ZIP** de, klasöre çıkar.
2. `install.bat` dosyasına çift tıkla. Python dahil ne lazımsa indirir, yaklaşık 600 MB. Kurulunca diskte 2,5 GB yer kaplıyor.
3. Bitince program kendisi açılır. Sonra hep `railtune.bat` ile açarsın.

Windows "bilgisayarınızı korudu" derse *Ek bilgi*, sonra *Yine de çalıştır*. Dosya imzalı olmadığı için soruyor.

## Kullanım

Şarkını pencereye sürükle, dinle, istersen çalgıları değiştir. Sonra oyunda nasıl dinleyeceğini seç:

- Vagona binip notaların arasından geçerek. Uzun şarkılarda bunu öneririm.
- Hattın yanında yürüyerek.
- Düğmeye basınca çalan küçük bir makineyle.

İlk ikisi yeni bir dünya açar. Makineyi istersen kendi survival dünyana da kurabilirsin: haritadan yerini seçiyorsun, oyuna girip orayı kazıyorsun, makine kendiliğinden geliyor. Hile açmana gerek yok.

Makine bedava geldiği için bloklarını sökemezsin. Bir tanesini kırarsan hepsi kaybolur, yere bir şey düşmez. Geri getirmek için `/trigger railtune1` yaz.

Dünyana kurmadan önce yedek al.

## Bilmen gerekenler

MP3'te notaları program tahmin ediyor, o yüzden yanlış basanlar olur. Sözler de yok, vokali flüt çalıyor. Aynı şarkının MIDI'sini bulursan çok daha temiz çıkar.

1.19.4 ve sonrası için yapıldı. En çok 1.21.8 ile 26.3'te denendi. Eski sürümlerde bir şey çalışmazsa Issues'a yaz.

Exe yapmak istersen `build_exe.bat` var. Komut satırından kullanmak için `python midi2mc.py --help`.

MIT lisanslı. Mojang'la bir ilgisi yok. Notaları çıkarma işini [Demucs](https://github.com/adefossez/demucs) ve [Basic Pitch](https://github.com/spotify/basic-pitch) yapıyor.
