# Yangi Mac'ga o'rnatish

1. Dasturlar:
   ```
   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
   brew install python@3.12 ffmpeg node whisper-cpp git
   ```
2. Kod:
   ```
   mkdir -p ~/Desktop/shanhai/eduly_deploy && cd ~/Desktop/shanhai/eduly_deploy
   git clone https://github.com/Diyorbek321/marketing-avtomat.git
   cd marketing-avtomat
   python3 -m venv .venv && .venv/bin/pip install --only-binary=:all: -r requirements.txt
   ```
3. Ma'lumotlar: `marketing-avtomat-kochirish.zip` ni oching.
   - `data/brands` → `marketing-avtomat/data/brands`
   - `zavod/brend`, `zavod/musiqa`, `zavod/tayyor` → `~/video-loyihalar/zavod/`
4. `./ornatish.sh` — panel http://127.0.0.1:8787 da ochiladi.
5. Panel → Sozlamalar: kalitlarni qayta kiriting (Anthropic, ElevenLabs, Telegram, YouTube, Meta).
   Kalitlar GitHub'da ham, zip'da ham yo'q.
6. Whisper modeli: `~/.cache/whisper/ggml-large-v3-q5_0.bin` (eski Mac'dan ko'chiring yoki qayta yuklang).
7. Eski Mac'da: `./ornatish.sh --ochir` (ikkalasi bir vaqtda ishlamasin).
