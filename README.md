# Marketing Avtomat

Shanghai School uchun marketing avtomatlashtirish tizimi: video zavod (raw → Reels + reklama roligi), YouTube Shorts avto-yuklash, Meta reklama (AI targetolog), haftalik kontent reja va Telegram xabarnomalar.

- Panel: http://127.0.0.1:8787 (ish stolida "Marketing Avtomat")
- O'rnatish: `./ornatish.sh` · holat: `./ornatish.sh --holat` · o'chirish: `./ornatish.sh --ochir`
- To'liq qo'llanma (kalitlar qayerdan olinadi, muammolar, SaaS rejasi): [QOLLANMA.md](QOLLANMA.md)

Faqat Python stdlib + `anthropic` SDK (`.venv`, Python 3.15). Video uchun: ffmpeg, whisper-cli (`~/.cache/whisper/ggml-large-v3-q5_0.bin`), Node + `npx hyperframes`.
