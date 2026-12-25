import json, logging, os, sqlite3
from pathlib import Path
import httpx
from dotenv import load_dotenv
from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

load_dotenv()
logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
log = logging.getLogger("darksoul")
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "0") or 0)
AI_API_KEY = os.getenv("AI_API_KEY", "").strip()
AI_BASE_URL = os.getenv("AI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai").rstrip("/")
AI_MODEL = os.getenv("AI_MODEL", "gemini-2.5-flash")
MEMORY_TURNS = max(1, min(int(os.getenv("MEMORY_TURNS", "12")), 30))
MAX_MESSAGE_CHARS = int(os.getenv("MAX_MESSAGE_CHARS", "12000"))
DB_PATH = Path(os.getenv("DB_PATH", "data/darksoul.sqlite3"))
PERSONA_PATH = Path(os.getenv("PERSONA_PATH", "config/persona.json"))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
PERSONA_PATH.parent.mkdir(parents=True, exist_ok=True)

def db():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c

def init_db():
    with db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL, role TEXT NOT NULL CHECK(role IN ('user','assistant')), content TEXT NOT NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_messages_chat_id ON messages(chat_id,id)")

def load_persona():
    defaults = {"name":"DarkSoul AI","system_prompt":"Kamu adalah DarkSoul AI, asisten yang membantu, jujur, aman, dan tidak mengarang fakta.","style":"Santai, jelas, langsung ke inti, gunakan bahasa yang dipakai pengguna.","extra_rules":""}
    try:
        return {**defaults, **json.loads(PERSONA_PATH.read_text(encoding="utf-8"))}
    except (OSError, json.JSONDecodeError):
        return defaults

def save_persona(p):
    PERSONA_PATH.write_text(json.dumps(p, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def owner(u):
    return bool(OWNER_ID and u.effective_user and u.effective_user.id == OWNER_ID)

async def denied(u):
    await u.effective_message.reply_text("Perintah ini khusus owner.")

async def start(u, c):
    await u.effective_message.reply_text(f"Halo. Aku {load_persona()['name']}. Kirim pesan untuk mulai chat. Ketik /help untuk bantuan.")

async def help_cmd(u, c):
    await u.effective_message.reply_text(
        "/start - Mulai\n/help - Bantuan\n/status - Status\n/persona - Lihat persona\n"
        "/reset - Hapus memori chat ini\n/memory - Jumlah memori\n"
        "/setname Nama - Ubah nama (owner)\n/setstyle teks - Ubah gaya (owner)\n"
        "/setprompt teks - Ubah instruksi (owner)\n/setrules teks - Aturan tambahan (owner)\n"
        "/resetpersona - Reset persona (owner)\n/clearmemory - Hapus memori chat ini (owner)"
    )

async def status(u, c):
    p = load_persona()
    await u.effective_message.reply_text(f"Nama: {p['name']}\nAI API: {'terkonfigurasi' if AI_API_KEY else 'belum dikonfigurasi'}\nProvider: OpenAI-compatible (Gemini didukung)\nModel: {AI_MODEL}\nDatabase: SQLite aktif\nAkses owner: {'aktif' if owner(u) else 'pengguna'}")

async def persona_cmd(u, c):
    p = load_persona()
    await u.effective_message.reply_text(f"Nama: {p['name']}\nInstruksi: {p['system_prompt']}\nGaya: {p['style']}\nAturan tambahan: {p['extra_rules'] or '-'}")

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
    save_persona({"name":"DarkSoul AI","system_prompt":"Kamu adalah DarkSoul AI, asisten yang membantu, jujur, aman, dan tidak mengarang fakta.","style":"Santai, jelas, langsung ke inti, gunakan bahasa yang dipakai pengguna.","extra_rules":""})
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
        rows = d.execute("SELECT role,content FROM messages WHERE chat_id=? ORDER BY id DESC LIMIT ?", (cid, MEMORY_TURNS * 2)).fetchall()
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]

def store(cid, role, content):
    with db() as d:
        d.execute("INSERT INTO messages(chat_id,role,content) VALUES(?,?,?)", (cid, role, content[:MAX_MESSAGE_CHARS]))

async def ask_ai(cid, text):
    if not AI_API_KEY:
        return "AI belum dikonfigurasi. Owner perlu mengisi AI_API_KEY, AI_BASE_URL, dan AI_MODEL di Environment Pterodactyl."
    p = load_persona()
    system = "\n\n".join(filter(None, [p["system_prompt"], f"Nama: {p['name']}", f"Gaya bahasa: {p['style']}", f"Aturan tambahan: {p['extra_rules']}"]))
    msgs = [{"role":"system","content":system}, *history(cid), {"role":"user","content":text[:MAX_MESSAGE_CHARS]}]
    async with httpx.AsyncClient(timeout=75) as client:
        r = await client.post(f"{AI_BASE_URL}/chat/completions", headers={"Authorization":f"Bearer {AI_API_KEY}"}, json={"model":AI_MODEL,"messages":msgs,"temperature":0.7})
        r.raise_for_status()
        data = r.json()
    return data["choices"][0]["message"]["content"].strip()

async def chat(u, c):
    m = u.effective_message
    if not m or not m.text:
        return
    text = m.text.strip()
    if not text:
        return
    await c.bot.send_chat_action(chat_id=u.effective_chat.id, action=ChatAction.TYPING)
    try:
        answer = await ask_ai(u.effective_chat.id, text)
        store(u.effective_chat.id, "user", text)
        store(u.effective_chat.id, "assistant", answer)
        for i in range(0, len(answer), 4000):
            await m.reply_text(answer[i:i+4000])
    except httpx.HTTPStatusError as e:
        log.warning("AI HTTP status %s: %s", e.response.status_code, e.response.text[:1000])
        await m.reply_text(f"Provider AI menolak permintaan (HTTP {e.response.status_code}). Periksa API key, model, dan base URL.")
    except Exception:
        log.exception("Chat handler failed")
        await m.reply_text("Gagal memproses pesan. Periksa log server Pterodactyl.")

def main():
    if not TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN belum diatur di Environment Pterodactyl.")
    init_db()
    app = Application.builder().token(TOKEN).build()
    handlers = {"start":start,"help":help_cmd,"status":status,"persona":persona_cmd,"setname":setname,"setstyle":setstyle,"setprompt":setprompt,"setrules":setrules,"resetpersona":resetpersona,"memory":memory_cmd,"reset":clear_chat_memory,"clearmemory":clearmemory}
    for name, fn in handlers.items():
        app.add_handler(CommandHandler(name, fn))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, chat))
    log.info("DarkSoul Telegram AI starting; model=%s", AI_MODEL)
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
