import base64
import json
import logging
import os
import re
import sqlite3
from pathlib import Path

import httpx
from dotenv import load_dotenv
from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from vps_agent import (connect_command, consume_password, disconnect_vps, has_vps,
                       init_vps_db, run_vps_task, status_command)

load_dotenv()
logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
log = logging.getLogger("darksoul")

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "0") or 0)
AI_API_KEY = os.getenv("AI_API_KEY", "").strip()
AI_MODEL = os.getenv("AI_MODEL", "gemini-3.5-flash-lite").strip()
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "openrouter/free").strip()
MEMORY_TURNS = max(1, min(int(os.getenv("MEMORY_TURNS", "12")), 30))
MAX_MESSAGE_CHARS = int(os.getenv("MAX_MESSAGE_CHARS", "12000"))
MAX_FILE_MB = max(1, min(int(os.getenv("MAX_FILE_MB", "15")), 20))
DB_PATH = Path(os.getenv("DB_PATH", "data/darksoul.sqlite3"))
PERSONA_PATH = Path(os.getenv("PERSONA_PATH", "config/persona.json"))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
PERSONA_PATH.parent.mkdir(parents=True, exist_ok=True)

DEFAULT_PERSONA = {
    "name": "DarkSoul AI",
    "system_prompt": "Kamu adalah DarkSoul AI, asisten AI serbaguna. Jawab akurat, jujur, jelas, dan jangan mengarang fakta. Jika tidak tahu, katakan tidak tahu.",
    "style": "Santai, jelas, langsung ke inti, gunakan bahasa yang dipakai pengguna. Gunakan Markdown jika membantu.",
    "extra_rules": ""
}

def db():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c

def init_db():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS messages(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('user','assistant')),
            content TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""")
        c.execute("CREATE INDEX IF NOT EXISTS idx_messages_chat_id ON messages(chat_id,id)")

def load_persona():
    try:
        return {**DEFAULT_PERSONA, **json.loads(PERSONA_PATH.read_text(encoding="utf-8"))}
    except (OSError, json.JSONDecodeError, TypeError):
        return DEFAULT_PERSONA.copy()

def save_persona(p):
    PERSONA_PATH.write_text(json.dumps(p, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def owner(u):
    return bool(OWNER_ID and u.effective_user and u.effective_user.id == OWNER_ID)

async def denied(u):
    await u.effective_message.reply_text("Perintah ini khusus owner.")

async def start(u, c):
    p = load_persona()
    await u.effective_message.reply_text(
        f"Halo, aku {p['name']}! Kirim pertanyaan, kode, foto, atau PDF. "
        "Aku bisa membantu menjelaskan, menulis, menerjemahkan, menganalisis, dan mencari info web. Ketik /help."
    )

async def help_cmd(u, c):
    await u.effective_message.reply_text(
        "FITUR DARKSOUL AI\n"
        "• Tanya jawab dan diskusi berbagai topik\n"
        "• Cari informasi web terbaru dengan Google Search\n"
        "• Analisis foto/gambar\n"
        "• Baca dan rangkum PDF atau file teks\n"
        "• Bantu coding, debugging, matematika, dan logika\n"
        "• Menulis, merangkum, menerjemahkan, dan analisis data\n"
        "• Memori percakapan tersimpan di SQLite\n\n"
        "PERINTAH\n"
        "/start - Mulai\n/help - Bantuan\n/status - Status bot\n"
        "/reset - Hapus memori chat ini\n/memory - Jumlah pesan tersimpan\n"
        "/persona - Lihat persona AI\n/model - Lihat model aktif\n"
        "/setname Nama - Ubah nama (owner)\n/setstyle teks - Ubah gaya (owner)\n"
        "/setprompt teks - Ubah instruksi (owner)\n/setrules teks - Aturan tambahan (owner)\n"
        "/resetpersona - Reset persona (owner)\n/clearmemory - Hapus memori (owner)\n"
        "/vps - Bantuan VPS Agent\n/vps_connect IP PORT USERNAME - Hubungkan VPS\n"
        "/vps_status - Cek VPS\n/vps_disconnect - Putuskan VPS\n\n"
        f"Ukuran maksimal file: {MAX_FILE_MB} MB. Format dokumen: PDF/TXT."
    )

async def status(u, c):
    p = load_persona()
    await u.effective_message.reply_text(
        f"Nama: {p['name']}\nAI API: {'terkonfigurasi' if AI_API_KEY else 'belum dikonfigurasi'}"
        f"\nProvider: Google Gemini API\nModel: {AI_MODEL}\nGoogle Search: aktif"
        "\nAnalisis gambar/PDF: aktif\nDatabase: SQLite aktif"
        f"\nAkses: {'owner' if owner(u) else 'pengguna'}"
    )

async def model_cmd(u, c):
    await u.effective_message.reply_text(f"Model aktif: {AI_MODEL}")

async def persona_cmd(u, c):
    p = load_persona()
    await u.effective_message.reply_text(
        f"Nama: {p['name']}\nInstruksi: {p['system_prompt']}\n"
        f"Gaya: {p['style']}\nAturan tambahan: {p['extra_rules'] or '-'}"
    )

async def setfield(u, c, key, label, cmd):
    if not owner(u):
        return await denied(u)
    value = " ".join(c.args).strip()
    if not value:
        return await u.effective_message.reply_text(f"Format: /{cmd} teks")
    p = load_persona()
    p[key] = value[:4000]
    save_persona(p)
    await u.effective_message.reply_text(f"{label} berhasil diperbarui.")

async def setname(u, c):
    if not owner(u):
        return await denied(u)
    value = " ".join(c.args).strip()
    if not value:
        return await u.effective_message.reply_text("Format: /setname Nama Baru")
    p = load_persona()
    p["name"] = value[:80]
    save_persona(p)
    await u.effective_message.reply_text(f"Nama AI sekarang: {p['name']}")

async def setstyle(u, c): await setfield(u, c, "style", "Gaya bahasa", "setstyle")
async def setprompt(u, c): await setfield(u, c, "system_prompt", "Instruksi utama", "setprompt")
async def setrules(u, c): await setfield(u, c, "extra_rules", "Aturan tambahan", "setrules")

async def resetpersona(u, c):
    if not owner(u):
        return await denied(u)
    save_persona(DEFAULT_PERSONA.copy())
    await u.effective_message.reply_text("Persona dikembalikan ke pengaturan awal.")

async def memory_cmd(u, c):
    with db() as d:
        n = d.execute("SELECT COUNT(*) n FROM messages WHERE chat_id=?", (u.effective_chat.id,)).fetchone()["n"]
    await u.effective_message.reply_text(f"Memori chat ini menyimpan {n} pesan.")

async def clear_chat_memory(u, c):
    with db() as d:
        d.execute("DELETE FROM messages WHERE chat_id=?", (u.effective_chat.id,))
    await u.effective_message.reply_text("Memori percakapan chat ini sudah direset.")

async def clearmemory(u, c):
    if not owner(u):
        return await denied(u)
    await clear_chat_memory(u, c)

def history(cid):
    with db() as d:
        rows = d.execute(
            "SELECT role,content FROM messages WHERE chat_id=? ORDER BY id DESC LIMIT ?",
            (cid, MEMORY_TURNS * 2)
        ).fetchall()
    result = []
    for row in reversed(rows):
        result.append({
            "role": "model" if row["role"] == "assistant" else "user",
            "parts": [{"text": row["content"]}]
        })
    return result

def store(cid, role, content):
    with db() as d:
        d.execute(
            "INSERT INTO messages(chat_id,role,content) VALUES(?,?,?)",
            (cid, role, content[:MAX_MESSAGE_CHARS])
        )

async def ask_ai(cid, prompt, attachment=None):
    if not AI_API_KEY:
        return "AI belum dikonfigurasi. Isi AI_API_KEY di Environment Pterodactyl."
    p = load_persona()
    system = "\n\n".join(filter(None, [
        p["system_prompt"], f"Nama: {p['name']}",
        f"Gaya bahasa: {p['style']}", f"Aturan tambahan: {p['extra_rules']}"
    ]))
    parts = [{"text": prompt[:MAX_MESSAGE_CHARS] or "Tolong analisis file yang saya kirim."}]
    if attachment:
        mime, raw = attachment
        parts.append({"inline_data": {"mime_type": mime, "data": base64.b64encode(raw).decode("ascii")}})
    contents = history(cid)
    contents.append({"role": "user", "parts": parts})
    payload = {
        "system_instruction": {"parts": [{"text": system}]},
        "contents": contents,
        "tools": [{"google_search": {}}, {"code_execution": {}}],
        "generation_config": {"max_output_tokens": 8192}
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{AI_MODEL}:generateContent"
    async with httpx.AsyncClient(timeout=120) as client:
        try:
            response = await client.post(
                url, headers={"x-goog-api-key": AI_API_KEY, "Content-Type": "application/json"},
                json=payload
            )
            if response.is_error:
                log.warning("Gemini HTTP %s: %s", response.status_code, response.text[:700])
            response.raise_for_status()
            data = response.json()
            texts = []
            for candidate in data.get("candidates", []):
                for part in candidate.get("content", {}).get("parts", []):
                    if part.get("text"):
                        texts.append(part["text"])
            answer = "\n".join(texts).strip()
            if not answer:
                raise RuntimeError("Gemini tidak mengembalikan teks jawaban.")
            return answer
        except httpx.HTTPStatusError as e:
            if e.response.status_code not in (429, 500, 502, 503, 504):
                raise
            if not OPENROUTER_API_KEY:
                raise
            if attachment:
                raise RuntimeError("Gemini sedang mencapai batas kuota. Fallback OpenRouter hanya untuk chat teks; coba kirim ulang file saat Gemini tersedia.") from e
            log.warning("Gemini gagal HTTP %s; mencoba fallback OpenRouter.", e.response.status_code)
        except httpx.RequestError:
            if not OPENROUTER_API_KEY or attachment:
                raise
            log.warning("Koneksi Gemini gagal; mencoba fallback Groq.")

        messages = [{"role": "system", "content": system}]
        for item in history(cid):
            role = "assistant" if item["role"] == "model" else "user"
            content = "\n".join(part.get("text", "") for part in item.get("parts", []))
            if content:
                messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": prompt[:MAX_MESSAGE_CHARS]})
        fallback = await client.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={"Authorization": f"Bearer {OPENROUTER_API_KEY}", "Content-Type": "application/json"},
            json={"model": OPENROUTER_MODEL, "messages": messages, "max_tokens": 4096}
        )
        if fallback.is_error:
            log.error("OpenRouter fallback HTTP %s: %s", fallback.status_code, fallback.text[:1000])
        fallback.raise_for_status()
        answer = fallback.json().get("choices", [{}])[0].get("message", {}).get("content", "").strip()
        if not answer:
            raise RuntimeError("Groq fallback tidak mengembalikan jawaban.")
        return answer

async def get_attachment(message, context):
    if message.photo:
        file_obj = await context.bot.get_file(message.photo[-1].file_id)
        raw = bytes(await file_obj.download_as_bytearray())
        if len(raw) > MAX_FILE_MB * 1024 * 1024:
            raise ValueError(f"Ukuran gambar melewati batas {MAX_FILE_MB} MB.")
        return ("image/jpeg", raw), "[Pengguna mengirim sebuah gambar]"
    doc = message.document
    if doc:
        mime = (doc.mime_type or "").lower()
        name = (doc.file_name or "").lower()
        if mime == "application/pdf" or name.endswith(".pdf"):
            mime = "application/pdf"
        elif mime.startswith("text/") or name.endswith(".txt"):
            mime = "text/plain"
        else:
            raise ValueError("File belum didukung. Kirim gambar, PDF, atau TXT.")
        if doc.file_size and doc.file_size > MAX_FILE_MB * 1024 * 1024:
            raise ValueError(f"Ukuran file melewati batas {MAX_FILE_MB} MB.")
        file_obj = await context.bot.get_file(doc.file_id)
        raw = bytes(await file_obj.download_as_bytearray())
        if len(raw) > MAX_FILE_MB * 1024 * 1024:
            raise ValueError(f"Ukuran file melewati batas {MAX_FILE_MB} MB.")
        return (mime, raw), f"[Pengguna mengirim file {doc.file_name or mime}]"
    return None, ""

async def vps_connect_cmd(u, c):
    await connect_command(u, c, DB_PATH)

async def vps_status_cmd(u, c):
    await status_command(u, c, DB_PATH)

async def vps_disconnect_cmd(u, c):
    disconnect_vps(DB_PATH, u.effective_user.id)
    await u.effective_message.reply_text("Kredensial VPS dari database bot sudah dihapus.")

async def vps_help_cmd(u, c):
    await u.effective_message.reply_text(
        "DARKSOUL VPS AGENT\n"
        "/vps_connect IP PORT USERNAME - Hubungkan VPS\n"
        "/vps_status - Periksa server\n"
        "/vps_disconnect - Hapus koneksi tersimpan\n\n"
        "Setelah tersambung, kirim tugas seperti: Buatkan website sederhana di VPS saya."
    )

async def handle_message(u, c):
    if await consume_password(u, DB_PATH):
        return
    m = u.effective_message
    if not m:
        return
    prompt = (m.text or m.caption or "").strip()
    try:
        attachment, description = await get_attachment(m, c)
        if not prompt and not attachment:
            return
        if attachment and not prompt:
            prompt = "Analisis file ini. Jelaskan isi dan poin pentingnya."
        if (prompt and not attachment and has_vps(DB_PATH, u.effective_user.id)
                and re.search(r"\b(buatkan|buat|bikinin|bikin|pasang|install|deploy|perbaiki|debug|periksa|cek vps|server|website|web app|bot telegram|database|nginx|jalankan|update aplikasi)\b", prompt, re.I)):
            await run_vps_task(c.bot, u.effective_chat.id, u.effective_user.id, prompt,
                               DB_PATH, lambda task_prompt: ask_ai(u.effective_chat.id, task_prompt))
            return
        await c.bot.send_chat_action(chat_id=u.effective_chat.id, action=ChatAction.TYPING)
        answer = await ask_ai(u.effective_chat.id, prompt, attachment)
        saved_user = prompt + (" " + description if description else "")
        store(u.effective_chat.id, "user", saved_user)
        store(u.effective_chat.id, "assistant", answer)
        for i in range(0, len(answer), 4000):
            await m.reply_text(answer[i:i + 4000])
    except ValueError as e:
        await m.reply_text(str(e))
    except httpx.HTTPStatusError as e:
        detail = e.response.text[:700].replace("\n", " ")
        await m.reply_text(f"Provider AI menolak permintaan (HTTP {e.response.status_code}). Detail: {detail}")
    except Exception:
        log.exception("Message handler failed")
        await m.reply_text("Gagal memproses pesan. Periksa log server Pterodactyl.")

def main():
    if not TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN belum diatur di Environment Pterodactyl.")
    if not AI_API_KEY:
        raise SystemExit("AI_API_KEY belum diatur di Environment Pterodactyl.")
    init_db()
    init_vps_db(DB_PATH)
    app = Application.builder().token(TOKEN).build()
    handlers = {
        "start": start, "help": help_cmd, "status": status, "model": model_cmd,
        "persona": persona_cmd, "setname": setname, "setstyle": setstyle,
        "setprompt": setprompt, "setrules": setrules, "resetpersona": resetpersona,
        "memory": memory_cmd, "reset": clear_chat_memory, "clearmemory": clearmemory,
        "vps_connect": vps_connect_cmd, "vps_status": vps_status_cmd,
        "vps_disconnect": vps_disconnect_cmd, "vps": vps_help_cmd
    }
    for name, fn in handlers.items():
        app.add_handler(CommandHandler(name, fn))
    app.add_handler(MessageHandler(
        (filters.TEXT | filters.PHOTO | filters.Document.ALL) & ~filters.COMMAND,
        handle_message
    ))
    log.info("DarkSoul AI online; Gemini=%s; Groq fallback=%s", AI_MODEL, bool(GROQ_API_KEY))
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
