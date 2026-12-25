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

## Autonomous VPS Agent

Fitur tambahan di branch `feature/autonomous-vps-agent`:
- Per-user SSH connection storage with Fernet encryption at rest.
- Telegram progress updates for multi-step VPS tasks.
- AI-generated task plans with a restricted action/command allowlist.
- Automatic error analysis, repair attempt, and retest (up to 3 repair cycles per failed step).
- Commands: `/vps`, `/vps_connect IP PORT USERNAME`, `/vps_status`, `/vps_disconnect`.

### VPS Agent environment

Tambahkan variable berikut di Environment Pterodactyl:

| Variable | Isi |
|---|---|
| `VPS_ENCRYPTION_KEY` | Kunci Fernet untuk enkripsi password SSH |

Generate key satu kali:
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Simpan hasilnya sebagai `VPS_ENCRYPTION_KEY` dan jangan mengubahnya setelah kredensial VPS tersimpan. Jika key hilang/berubah, kredensial lama tidak dapat didekripsi.

### Menghubungkan VPS
1. Jalankan bot dan buka chat pribadi bot.
2. Kirim `/vps_connect IP PORT USERNAME`.
3. Kirim password SSH pada pesan berikutnya. Bot akan mencoba menghapus pesan password setelah menerimanya.
4. SSH host key harus sudah dipercaya oleh sistem tempat bot berjalan (file `~/.ssh/known_hosts`). Verifikasi fingerprint host dari penyedia VPS sebelum menambahkannya.
5. Kirim `/vps_status` untuk pemeriksaan koneksi.
6. Setelah tersambung, kirim instruksi seperti "Buatkan website sederhana di VPS saya". Bot akan membuat langkah otomatis dan memperbarui progres.

Gunakan akun SSH non-root khusus untuk bot. Eksekusi dibatasi ke daftar program dan operasi file di home directory. Perintah administratif/destruktif tidak didukung. Auto-fix dibatasi maksimal 3 siklus per langkah agar tidak berulang tanpa batas. Fitur ini memerlukan akses jaringan SSH dari container bot ke VPS.
