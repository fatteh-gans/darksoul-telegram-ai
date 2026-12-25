import asyncio, json, logging, os, re, shlex, sqlite3
from pathlib import PurePosixPath
import asyncssh
from cryptography.fernet import Fernet, InvalidToken

log = logging.getLogger("darksoul.vps")
PENDING_VPS = {}
ALLOWED = {"pwd","ls","find","grep","cat","head","tail","wc","python3","pip3","node","npm","npx","git","pytest","uv","pm2","which","uname","df","free","uptime","curl"}
BLOCKED = (";","&&","||","|",">","<","$(","\n","\r")
MAX_REPAIRS = 3

def _fernet():
    key=os.getenv("VPS_ENCRYPTION_KEY","").strip()
    if not key: raise RuntimeError("VPS_ENCRYPTION_KEY belum diatur.")
    return Fernet(key.encode())

def init_vps_db(path):
    with sqlite3.connect(path) as c:
        c.execute("""CREATE TABLE IF NOT EXISTS vps_connections(
        user_id INTEGER PRIMARY KEY,host TEXT NOT NULL,port INTEGER NOT NULL,
        username TEXT NOT NULL,secret BLOB NOT NULL,updated_at DATETIME DEFAULT CURRENT_TIMESTAMP)""")

def _save(path,uid,host,port,user,password):
    token=_fernet().encrypt(password.encode())
    with sqlite3.connect(path) as c:
        c.execute("""INSERT INTO vps_connections(user_id,host,port,username,secret) VALUES(?,?,?,?,?)
        ON CONFLICT(user_id) DO UPDATE SET host=excluded.host,port=excluded.port,
        username=excluded.username,secret=excluded.secret,updated_at=CURRENT_TIMESTAMP""",
        (uid,host,port,user,token))

def _load(path,uid):
    with sqlite3.connect(path) as c:
        row=c.execute("SELECT host,port,username,secret FROM vps_connections WHERE user_id=?",(uid,)).fetchone()
    if not row: return None
    try: password=_fernet().decrypt(row[3]).decode()
    except (InvalidToken,ValueError) as e: raise RuntimeError("Kunci enkripsi berubah; kredensial VPS tidak bisa dibuka.") from e
    return {"host":row[0],"port":row[1],"username":row[2],"password":password}

def has_vps(path,uid):
    with sqlite3.connect(path) as c: return c.execute("SELECT 1 FROM vps_connections WHERE user_id=?",(uid,)).fetchone() is not None

def disconnect_vps(path,uid):
    with sqlite3.connect(path) as c: c.execute("DELETE FROM vps_connections WHERE user_id=?",(uid,))

async def connect_command(update,context,db_path):
    msg=update.effective_message
    if update.effective_chat.type!="private": return await msg.reply_text("Hubungkan VPS lewat chat pribadi.")
    if len(context.args)!=3: return await msg.reply_text("Format: /vps_connect IP PORT USERNAME\nContoh: /vps_connect 203.0.113.10 22 ubuntu")
    host,port_s,user=context.args
    if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}",host) or not port_s.isdigit() or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}",user):
        return await msg.reply_text("Host, port, atau username tidak valid.")
    port=int(port_s)
    if not 1<=port<=65535: return await msg.reply_text("Port tidak valid.")
    PENDING_VPS[update.effective_user.id]=(host,port,user)
    await msg.reply_text("Kirim password SSH sebagai pesan berikutnya di chat pribadi. Bot akan mencoba menghapus pesan password.")

async def consume_password(update,db_path):
    user,msg=update.effective_user,update.effective_message
    if not user or user.id not in PENDING_VPS or not msg or not msg.text or update.effective_chat.type!="private": return False
    if msg.text.startswith("/"):
        PENDING_VPS.pop(user.id, None)
        return False
    host,port,username=PENDING_VPS.pop(user.id)
    password=msg.text.strip()
    try: await msg.delete()
    except Exception: log.warning("Tidak dapat menghapus pesan kredensial user=%s",user.id)
    if not password or len(password)>2048:
        await update.effective_chat.send_message("Password kosong/tidak valid. Ulangi /vps_connect.")
        return True
    try:
        _save(db_path,user.id,host,port,username,password)
        creds=_load(db_path,user.id)
        async with asyncssh.connect(host,port=port,username=username,password=creds["password"],connect_timeout=15):
            await update.effective_chat.send_message(f"✅ VPS terhubung: {host}:{port} ({username}). Kredensial disimpan terenkripsi.")
    except Exception as e:
        disconnect_vps(db_path,user.id)
        await update.effective_chat.send_message("❌ Koneksi gagal: "+str(e)[:400])
    return True

async def status_command(update,context,db_path):
    if update.effective_chat.type!="private": return await update.effective_message.reply_text("Periksa VPS lewat chat pribadi.")
    creds=_load(db_path,update.effective_user.id)
    if not creds: return await update.effective_message.reply_text("Belum ada VPS. Gunakan /vps_connect IP PORT USERNAME.")
    try:
        async with asyncssh.connect(creds["host"],port=creds["port"],username=creds["username"],password=creds["password"],connect_timeout=12) as conn:
            r=await conn.run("printf 'OS: '; uname -srm; printf '\\nUptime: '; uptime; printf '\\nDisk: '; df -h / | tail -1; printf '\\nRAM: '; free -h | head -2",check=True,timeout=15)
        await update.effective_message.reply_text("🖥 VPS ONLINE\n"+r.stdout[-3000:])
    except Exception as e: await update.effective_message.reply_text("VPS tidak terjangkau: "+str(e)[:400])

def _path(path,home):
    if not isinstance(path,str) or not path or "\x00" in path: raise ValueError("Path tidak valid.")
    p=PurePosixPath(path)
    if p.is_absolute() or any(x in (".","..") for x in p.parts): raise ValueError("Path harus relatif di home VPS.")
    return str(PurePosixPath(home)/p)

def _argv(args):
    if not isinstance(args,list) or not args or len(args)>30 or not all(isinstance(x,str) and len(x)<=500 for x in args): raise ValueError("Argumen tidak valid.")
    if args[0] not in ALLOWED: raise ValueError("Program tidak diizinkan: "+args[0])
    if any(t in x for x in args for t in BLOCKED): raise ValueError("Operator shell tidak diizinkan.")
    if args[0] in ("python3","node") and len(args)>1 and args[1] in ("-c","-e","--eval"): raise ValueError("Inline code ditolak.")
    if args[0]=="git" and (len(args)<2 or args[1] not in ("status","log","clone","pull")): raise ValueError("Subperintah git ditolak.")
    if args[0]=="npm" and (len(args)<2 or args[1] not in ("init","install","run","create")): raise ValueError("Subperintah npm ditolak.")
    if args[0]=="curl":
        from urllib.parse import urlparse
        urls=[x for x in args if x.startswith(("http://","https://"))]
        if not urls or any(urlparse(x).hostname not in ("localhost","127.0.0.1","::1") for x in urls):
            raise ValueError("curl hanya boleh menguji localhost pada VPS.")
        if any(x in ("-o","-O","--output","--config","--upload-file","-T","--data","--data-binary") for x in args):
            raise ValueError("Opsi curl untuk menulis/mengirim file tidak diizinkan.")
    return args

async def _action(conn,sftp,home,step):
    kind=step.get("action")
    if kind=="inspect":
        r=await conn.run("uname -a; uptime; df -h; free -h; ls -la",check=False,timeout=20)
        return (r.stdout+r.stderr)[-4500:],r.exit_status
    if kind=="mkdir":
        p=_path(step.get("path"),home); await sftp.makedirs(p,exist_ok=True); return "Direktori dibuat: "+p,0
    if kind=="write_file":
        p=_path(step.get("path"),home); data=step.get("content")
        if not isinstance(data,str) or len(data)>100000: raise ValueError("Isi file tidak valid atau lebih dari 100 KB.")
        await sftp.makedirs(str(PurePosixPath(p).parent),exist_ok=True)
        async with sftp.open(p,"w") as f: await f.write(data)
        return "File ditulis: "+p,0
    if kind=="read_file":
        p=_path(step.get("path"),home)
        async with sftp.open(p,"r") as f: data=await f.read()
        return str(data)[-4500:],0
    if kind=="run":
        args=_argv(step.get("argv")); cwd=step.get("cwd",".")
        target=home if cwd=="." else _path(cwd,home)
        command="cd "+shlex.quote(target)+" && "+" ".join(shlex.quote(x) for x in args)
        r=await conn.run(command,check=False,timeout=min(max(int(step.get("timeout",60)),5),180))
        return (r.stdout+"\n"+r.stderr)[-4500:],r.exit_status
    raise ValueError("Action tidak dikenal: "+str(kind))

def _parse(raw):
    a,b=raw.find("{"),raw.rfind("}")
    if a<0 or b<=a: raise ValueError("AI tidak menghasilkan JSON.")
    return json.loads(raw[a:b+1])

async def _plan(ai_call,request,home,error=""):
    prompt=f"""Buat rencana VPS dalam JSON murni.
Permintaan: {request}
Home: {home}
Error: {error or "tidak ada"}
Schema: {{"is_task":true,"summary":"ringkasan","steps":[{{"title":"judul","action":"inspect|mkdir|write_file|read_file|run","path":"relative/path","content":"isi file","cwd":"relative/path atau .","argv":["program","arg"],"timeout":60}}]}}
Maksimal 10 langkah. Program yang diizinkan: pwd,ls,find,grep,cat,head,tail,wc,python3,pip3,node,npm,npx,git,pytest,uv,pm2,which,uname,df,free,uptime,curl (hanya localhost).
Jangan pakai sudo, rm, chmod, chown, systemctl, pipe, redirect, shell chaining, inline code, atau perintah destruktif. Path relatif dalam home. Jangan baca .env, SSH key, token, atau file rahasia. Jika bukan tugas VPS, is_task false. Setelah perubahan lakukan build/test. Jangan jalankan server foreground."""
    data=_parse(await ai_call(prompt))
    if not isinstance(data,dict) or not isinstance(data.get("steps",[]),list): raise ValueError("Format rencana tidak valid.")
    return data

async def run_vps_task(bot,chat_id,user_id,request,db_path,ai_call):
    creds=_load(db_path,user_id)
    if not creds: return await bot.send_message(chat_id,"VPS belum terhubung. Gunakan /vps_connect IP PORT USERNAME.")
    msg=await bot.send_message(chat_id,"🤖 DarkSoul VPS Agent\nMenghubungkan dan menyusun rencana...")
    async def show(text):
        try: await msg.edit_text(text[:3900])
        except Exception: await bot.send_message(chat_id,text[:3900])
    try:
        async with asyncssh.connect(creds["host"],port=creds["port"],username=creds["username"],password=creds["password"],connect_timeout=15) as conn:
            home=(await conn.run('printf %s "$HOME"',check=True,timeout=10)).stdout.strip()
            sftp=await conn.start_sftp_client()
            plan=await _plan(ai_call,request,home)
            if not plan.get("is_task"): return await show("Pesan ini bukan tugas VPS.")
            steps=plan.get("steps",[])[:10]
            if not steps: return await show("AI belum menghasilkan langkah yang bisa dijalankan.")
            lines=[f"🤖 DARKSOUL VPS AGENT\nTugas: {plan.get('summary',request)}",""]
            for i,step in enumerate(steps,1):
                title=str(step.get("title",f"Langkah {i}"))[:90]
                lines.append(f"[⚙️] STEP {i}/{len(steps)} - {title}")
                await show("\n".join(lines+["","Sedang menjalankan..."]))
                try:
                    output,code=await _action(conn,sftp,home,step)
                except Exception as step_error:
                    output=str(step_error); code=1
                if code!=0:
                    fixed=False
                    for attempt in range(1,MAX_REPAIRS+1):
                        await show("\n".join(lines+["",f"⚠️ Error. Auto-debug {attempt}/{MAX_REPAIRS}..."]))
                        repair=await _plan(ai_call,request,home,f"Langkah gagal: {json.dumps(step,ensure_ascii=False)}\nExit code: {code}\nOutput:\n{output[-2200:]}")
                        for fix in repair.get("steps",[])[:4]:
                            try: fix_out,fix_code=await _action(conn,sftp,home,fix)
                            except Exception as fix_error: fix_out,fix_code=str(fix_error),1
                            if fix_code!=0: output,code=fix_out,fix_code; break
                        else:
                            try: retry_out,retry_code=await _action(conn,sftp,home,step)
                            except Exception as retry_error: retry_out,retry_code=str(retry_error),1
                            if retry_code==0: output,code,fixed=retry_out,retry_code,True; break
                            output,code=retry_out,retry_code
                    if not fixed:
                        lines.append(f"[❌] Gagal: {title}")
                        return await show("\n".join(lines+["","Batas auto-fix tercapai:\n"+output[-1500:]]))
                lines.append(f"[✅] {title}")
                if output.strip(): lines.append("   "+output.strip()[:700].replace("\n","\n   "))
                await show("\n".join(lines+["",f"Progress: {i}/{len(steps)}"]))
            lines.extend(["","🎉 Semua langkah selesai. Periksa hasil akhir di VPS."])
            await show("\n".join(lines))
    except Exception as e:
        log.exception("VPS task failed user=%s",user_id)
        await show("❌ VPS Agent gagal: "+str(e)[:900])
