# DarkSoul Telegram AI

Bot Telegram AI mandiri untuk Pterodactyl. Menggunakan Telegram Long Polling, Gemini API melalui endpoint OpenAI-compatible, dan SQLite untuk memori percakapan. Tidak mengubah webhook/API website DarkSoul.

## Fitur
- Chat AI dengan konteks percakapan per chat Telegram.
- Memori tersimpan permanen di SQLite.
- Persona DarkSoul dapat diubah owner lewat Telegram.
- Perintah: `/start`, `/help`, `/status`, `/persona`, `/memory`, `/reset`.
- Perintah owner: `/setname`, `/setstyle`, `/setprompt`, `/setrules`, `/resetpersona`, `/clearmemory`.

## Environment Pterodactyl

| Variable | Isi |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Token bot dari @BotFather |
| `OWNER_ID` | Telegram numeric user ID owner |
| `AI_API_KEY` | Gemini API key |
| `AI_BASE_URL` | `https://generativelanguage.googleapis.com/v1beta/openai` |
| `AI_MODEL` | `gemini-2.5-flash` |
| `MEMORY_TURNS` | Default 12 |
| `MAX_MESSAGE_CHARS` | Default 12000 |

Jangan pernah mengunggah token atau API key ke GitHub.

## Menjalankan di Pterodactyl
- Egg: Python 3.11+
- Install command: `pip install -r requirements.txt`
- Startup command: `python bot.py`
- Pastikan server memiliki persistent disk agar database `data/darksoul.sqlite3` tidak hilang saat restart/reinstall.

## Setup
1. Buat bot lewat @BotFather dan salin token.
2. Dapatkan numeric Telegram user ID untuk `OWNER_ID`.
3. Buat Gemini API key di Google AI Studio.
4. Isi semua Environment di Pterodactyl.
5. Upload/clone repository, jalankan install command, lalu Start.
6. Chat bot dan kirim `/start`.

Gunakan hanya satu instance polling untuk satu token bot. Jika token masih terpasang pada webhook lama, pastikan webhook lama memang sudah tidak dipakai sebelum beralih ke polling.
