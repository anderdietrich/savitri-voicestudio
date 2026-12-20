# -*- coding: utf-8 -*-
"""
Savitri VoiceStudio - seu proprio estudio para Qwen3-TTS e Chatterbox pt-BR.
Abre numa janela propria (pywebview). Servidor local: http://127.0.0.1:7870
"""
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

TITULO = "Savitri VoiceStudio"
WIN = os.name == "nt"
PORTA = int(os.environ.get("ESTUDIO_PORTA", "7870"))


class _Abertura:
    """Conversa com a tela de abertura (abertura.py), que roda num processo separado.

    Ela aparece antes das bibliotecas pesadas carregarem, para o usuario ver que o programa abriu."""

    def __init__(self):
        self.p = None

    def abrir(self):
        try:
            exe = sys.executable
            if WIN and exe.lower().endswith("python.exe"):  # pythonw: sem janela de console
                w = exe[:-10] + "pythonw.exe"
                exe = w if os.path.exists(w) else exe
            self.p = subprocess.Popen([exe, str(Path(__file__).resolve().parent / "abertura.py")],
                                      stdin=subprocess.PIPE, creationflags=0x08000000 if WIN else 0)
        except Exception:  # noqa: BLE001
            self.p = None

    def _enviar(self, linha):
        if self.p:
            try:
                self.p.stdin.write((linha + "\n").encode("utf-8"))
                self.p.stdin.flush()
            except Exception:  # noqa: BLE001
                self.p = None

    def passo(self, pct, msg):
        self._enviar(f"P {pct} {msg}")

    def fim(self):
        self._enviar("FIM")
        self._soltar()

    def erro(self, msg):
        self._enviar("ERRO " + " ".join(str(msg).split()))
        self._soltar()

    def _soltar(self):
        if self.p:
            try:
                self.p.stdin.close()
            except Exception:  # noqa: BLE001
                pass
            self.p = None


ABERTURA = _Abertura()
_MUTEX = None


def _ja_aberto():
    """Se outra copia ja esta aberta, traz a janela dela para a frente e devolve True."""
    global _MUTEX
    if not WIN:
        return False
    import ctypes
    k = ctypes.windll.kernel32
    _MUTEX = k.CreateMutexW(None, False, f"Local\\SavitriVoiceStudio-{PORTA}")
    if k.GetLastError() != 183:  # 183 = ERROR_ALREADY_EXISTS
        return False
    u = ctypes.windll.user32
    h = u.FindWindowW(None, TITULO)
    if h and u.IsWindowVisible(h):
        if u.IsIconic(h):
            u.ShowWindow(h, 9)
        u.SetForegroundWindow(h)
    return True


if __name__ == "__main__":
    if _ja_aberto():
        sys.exit(0)
    ABERTURA.abrir()
    ABERTURA.passo(10, "Carregando bibliotecas de áudio...")

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

if __name__ == "__main__":
    ABERTURA.passo(24, "Carregando o servidor...")

import uvicorn  # noqa: E402
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile  # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response  # noqa: E402

if __name__ == "__main__":
    ABERTURA.passo(45, "Preparando suas pastas...")

AQUI = Path(__file__).resolve().parent
BASE = AQUI.parent
DADOS = Path(os.environ.get("ESTUDIO_DADOS", BASE / "dados"))
VOZES = DADOS / "vozes"
SAIDAS = DADOS / "saidas"
EXPORT = DADOS / "exportados"
LOGS = DADOS / "logs"
TMP = DADOS / "tmp"
for _p in (VOZES, SAIDAS, EXPORT, LOGS, TMP):
    _p.mkdir(parents=True, exist_ok=True)

# Aberto pelo atalho (pythonw) nao ha console: manda a saida para um arquivo de log
if sys.stdout is None or sys.stderr is None:
    _saida = open(LOGS / "estudio-console.log", "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or _saida
    sys.stderr = sys.stderr or _saida

FAKE = os.environ.get("ESTUDIO_FAKE") == "1"


def _py(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if WIN else "bin/python")


MOTORES = {
    "chatterbox": {
        "nome": "Chatterbox pt-BR",
        "python": _py(BASE / "chatterbox-ptbr" / ".venv"),
        "app_dir": BASE / "chatterbox-ptbr" / "app",
        "porta": 7872,
        "max_chars": 260,
        "precisa_voz": False,
    },
    "qwen3": {
        "nome": "Qwen3-TTS",
        "python": _py(BASE / "qwen3" / ".venv"),
        "app_dir": BASE / "qwen3",
        "porta": 7871,
        "max_chars": 330,
        "precisa_voz": True,
    },
}


def log(*a):
    linha = time.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(str(x) for x in a)
    print(linha, flush=True)
    try:
        with open(LOGS / "estudio.log", "a", encoding="utf-8") as f:
            f.write(linha + "\n")
    except OSError:
        pass


# ----------------------------------------------------------------- ffmpeg
def ffmpeg_exe() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001
        exe = shutil.which("ffmpeg")
        if exe:
            return exe
        raise RuntimeError("ffmpeg nao encontrado")


def ffmpeg(*args):
    flags = 0x08000000 if WIN else 0  # CREATE_NO_WINDOW
    r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", *map(str, args)],
                       capture_output=True, text=True, creationflags=flags)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg: " + (r.stderr or "").strip()[-400:])


# ----------------------------------------------------------------- dados
def ler_json(p: Path, padrao):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return padrao


def gravar_json(p: Path, obj):
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


CFG_PATH = DADOS / "config.json"
HIST_PATH = DADOS / "historico.json"
HIST_LOCK = threading.Lock()


def config():
    c = ler_json(CFG_PATH, {})
    if not c.get("chave_api"):
        c["chave_api"] = secrets.token_urlsafe(24)
        gravar_json(CFG_PATH, c)
    return c


def listar_vozes():
    out = []
    for d in sorted(VOZES.iterdir()):
        m = ler_json(d / "meta.json", None)
        if m and (d / "ref.wav").exists():
            out.append(m)
    out.sort(key=lambda v: v.get("nome", "").lower())
    return out


def achar_voz(chave):
    if not chave:
        return None
    d = VOZES / str(chave)
    if (d / "meta.json").exists():
        return ler_json(d / "meta.json", None)
    for v in listar_vozes():
        if v["nome"].strip().lower() == str(chave).strip().lower():
            return v
    return None


def historico():
    return ler_json(HIST_PATH, [])


def add_historico(item):
    with HIST_LOCK:
        h = historico()
        h.insert(0, item)
        gravar_json(HIST_PATH, h)


# ----------------------------------------------------------------- texto
def dividir_texto(texto: str, max_chars: int):
    """Divide em pedacos <= max_chars respeitando paragrafos e frases.
    Retorna lista de (pedaco, pausa_extra) onde pausa_extra=True marca fim de paragrafo."""
    texto = texto.replace("\r\n", "\n").replace("\r", "\n")
    paragrafos = [re.sub(r"[ \t]+", " ", p).strip() for p in re.split(r"\n\s*\n|\n", texto)]
    paragrafos = [p for p in paragrafos if p]
    saida = []
    for p in paragrafos:
        frases = [f.strip() for f in re.split(r"(?<=[.!?…;:])\s+", p) if f.strip()]
        partes = []
        for f in frases:
            if len(f) <= max_chars:
                partes.append(f)
                continue
            # frase longa: quebra em virgulas, depois em palavras
            atual = ""
            for pedaco in re.split(r"(?<=[,])\s+", f):
                if len(pedaco) > max_chars:
                    for w in pedaco.split(" "):
                        if len(atual) + len(w) + 1 > max_chars and atual:
                            partes.append(atual.strip())
                            atual = ""
                        atual += w + " "
                    continue
                if len(atual) + len(pedaco) + 1 > max_chars and atual:
                    partes.append(atual.strip())
                    atual = ""
                atual += pedaco + " "
            if atual.strip():
                partes.append(atual.strip())
        # junta frases curtas no mesmo pedaco
        blocos, atual = [], ""
        for f in partes:
            if atual and len(atual) + 1 + len(f) > max_chars:
                blocos.append(atual)
                atual = f
            else:
                atual = (atual + " " + f).strip()
        if atual:
            blocos.append(atual)
        for i, b in enumerate(blocos):
            saida.append((b, i == len(blocos) - 1))
    return saida


# ----------------------------------------------------------------- workers
def http_json(url, dados=None, timeout=30):
    req = urllib.request.Request(url, data=None if dados is None else json.dumps(dados).encode("utf-8"),
                                 headers={"Content-Type": "application/json"},
                                 method="GET" if dados is None else "POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("erro")
        except Exception:  # noqa: BLE001
            msg = str(e)
        raise RuntimeError(msg) from None


class Gerenciador:
    """Mantem no maximo UM motor carregado (a placa tem pouca memoria)."""

    def __init__(self):
        self.procs = {}
        self.estado = {m: {"estado": "parado", "dispositivo": None, "erro": None} for m in MOTORES}
        self.lock = threading.Lock()

    def instalado(self, m):
        return FAKE or MOTORES[m]["python"].exists()

    def _vivo(self, m):
        p = self.procs.get(m)
        return p is not None and p.poll() is None

    def parar(self, m):
        p = self.procs.pop(m, None)
        if p and p.poll() is None:
            try:
                http_json(f"http://127.0.0.1:{MOTORES[m]['porta']}/sair", {}, timeout=3)
                p.wait(timeout=8)
            except Exception:  # noqa: BLE001
                p.kill()
        self.estado[m].update(estado="parado", dispositivo=None)

    def parar_todos(self):
        for m in list(self.procs):
            self.parar(m)

    def garantir(self, m):
        with self.lock:
            if not self.instalado(m):
                raise RuntimeError(f"{MOTORES[m]['nome']} nao esta instalado. Rode o instalar.bat.")
            for outro in MOTORES:
                if outro != m and self._vivo(outro):
                    log("Descarregando", outro, "para liberar a placa")
                    self.parar(outro)
            cfg = MOTORES[m]
            url = f"http://127.0.0.1:{cfg['porta']}"
            if not self._vivo(m):
                self.estado[m].update(estado="iniciando", erro=None)
                py = sys.executable if FAKE else str(cfg["python"])
                cmd = [py, str(AQUI / "worker.py"), "--motor", "fake" if FAKE else m,
                       "--porta", str(cfg["porta"]), "--app-dir", str(cfg["app_dir"])]
                env = dict(os.environ, HF_HOME=str(BASE / "cache-modelos"), PYTHONUTF8="1",
                           PYTHONIOENCODING="utf-8", HF_HUB_DISABLE_SYMLINKS_WARNING="1",
                           GRADIO_ANALYTICS_ENABLED="False")
                logf = open(LOGS / f"motor-{m}.log", "a", encoding="utf-8")
                cwd = cfg["app_dir"] if Path(cfg["app_dir"]).exists() else BASE
                self.procs[m] = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdout=logf, stderr=subprocess.STDOUT,
                                                 creationflags=0x08000000 if WIN else 0)
                for _ in range(240):
                    if not self._vivo(m):
                        self.estado[m].update(estado="erro", erro="O motor fechou ao iniciar. Veja dados\\logs.")
                        raise RuntimeError(self.estado[m]["erro"])
                    try:
                        http_json(url + "/saude", timeout=2)
                        break
                    except Exception:  # noqa: BLE001
                        time.sleep(0.5)
            self.estado[m].update(estado="carregando")
            try:
                st = http_json(url + "/carregar", {}, timeout=1800)
            except Exception as e:
                self.estado[m].update(estado="erro", erro=str(e))
                raise
            self.estado[m].update(estado="pronto", dispositivo=st.get("dispositivo"), erro=None)
            return url

    def gerar(self, m, dados):
        url = self.garantir(m)
        return http_json(url + "/gerar", dados, timeout=1800)


GER = Gerenciador()


# ----------------------------------------------------------------- trabalhos
class Cancelado(Exception):
    pass


JOBS = {}
FILA = threading.Lock()  # uma geracao por vez


def novo_job(d):
    jid = uuid.uuid4().hex[:12]
    JOBS[jid] = {"id": jid, "estado": "na fila", "parte": 0, "total": 0, "msg": "Aguardando",
                 "erro": None, "resultado": None, "cancelar": False, "criado": time.time()}
    threading.Thread(target=executar_job, args=(jid, d), daemon=True).start()
    return JOBS[jid]


def executar_job(jid, d):
    j = JOBS[jid]
    with FILA:
        try:
            j["resultado"] = sintetizar(d, j)
            j.update(estado="concluido", msg="Pronto")
        except Cancelado:
            j.update(estado="cancelado", msg="Cancelado")
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            log("ERRO:", e)
            j.update(estado="erro", erro=str(e), msg="Erro")


def sintetizar(d, j):
    motor = d.get("motor") or "chatterbox"
    if motor not in MOTORES:
        raise ValueError("Motor invalido: use 'chatterbox' ou 'qwen3'.")
    texto = (d.get("texto") or "").strip()
    if not texto:
        raise ValueError("Escreva o texto.")
    voz = achar_voz(d.get("voz"))
    if d.get("voz") and not voz:
        raise ValueError(f"Voz nao encontrada: {d.get('voz')}")
    if MOTORES[motor]["precisa_voz"] and not voz:
        raise ValueError("O Qwen3-TTS precisa de uma voz cadastrada. Cadastre uma em 'Vozes'.")
    p = d.get("params") or {}
    velocidade = min(max(float(p.get("velocidade", 1.0)), 0.5), 2.0)
    pausa = min(max(float(p.get("pausa", 0.25)), 0.0), 3.0)

    blocos = dividir_texto(texto, MOTORES[motor]["max_chars"])
    j.update(estado="carregando", total=len(blocos), msg=f"Preparando {MOTORES[motor]['nome']}")
    GER.garantir(motor)
    if j.get("cancelar"):
        raise Cancelado()

    gid = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    pasta_tmp = TMP / gid
    pasta_tmp.mkdir(parents=True, exist_ok=True)
    pedacos, sr = [], None
    try:
        for i, (bloco, fim_par) in enumerate(blocos, 1):
            if j.get("cancelar"):
                raise Cancelado()
            j.update(estado="gerando", parte=i, msg=f"Gerando parte {i} de {len(blocos)}")
            arq = pasta_tmp / f"{i:04d}.wav"
            GER.gerar(motor, {
                "texto": bloco,
                "ref_audio": str(VOZES / voz["id"] / "ref.wav") if voz else None,
                "ref_texto": voz.get("transcricao") if voz else None,
                "params": p,
                "saida": str(arq),
            })
            a, sr_i = sf.read(str(arq), dtype="float32", always_2d=False)
            if a.ndim > 1:
                a = a.mean(axis=1)
            sr = sr or sr_i
            pedacos.append(a)
            if i < len(blocos):
                seg = pausa * (2.2 if fim_par else 1.0)
                pedacos.append(np.zeros(int(sr * seg), dtype="float32"))
        j.update(estado="finalizando", msg="Juntando e ajustando o audio")
        audio = np.concatenate(pedacos) if pedacos else np.zeros(1, dtype="float32")
        pico = float(np.max(np.abs(audio))) if audio.size else 0.0
        if pico > 0:
            audio = audio * (0.89 / pico)  # normaliza para cerca de -1 dBFS
        final = SAIDAS / f"{gid}.wav"
        if abs(velocidade - 1.0) > 0.01:
            bruto = pasta_tmp / "bruto.wav"
            sf.write(str(bruto), audio, sr, subtype="PCM_16")
            ffmpeg("-i", bruto, "-filter:a", f"atempo={velocidade:.3f}", final)
        else:
            sf.write(str(final), audio, sr, subtype="PCM_16")
        dur = sf.info(str(final)).duration
    finally:
        shutil.rmtree(pasta_tmp, ignore_errors=True)

    item = {
        "id": gid, "data": datetime.now().isoformat(timespec="seconds"), "motor": motor,
        "motor_nome": MOTORES[motor]["nome"], "voz_id": voz["id"] if voz else None,
        "voz_nome": voz["nome"] if voz else "Voz padrão", "texto": texto, "duracao": round(dur, 2),
        "partes": len(blocos), "params": p, "arquivo": final.name,
    }
    add_historico(item)
    log(f"Gerado {gid}: {dur:.1f}s, {len(blocos)} partes, {motor}")
    return item


def exportar(gid, formato):
    item = next((h for h in historico() if h["id"] == gid), None)
    if not item:
        raise HTTPException(404, "Audio nao encontrado no historico")
    origem = SAIDAS / item["arquivo"]
    if not origem.exists():
        raise HTTPException(404, "Arquivo de audio nao existe mais")
    base = re.sub(r"\s+", " ", item["texto"])[:40]
    base = re.sub(r"[^\w\- ]+", "", base, flags=re.UNICODE).strip() or "audio"
    base = f"{base} - {gid}"
    if formato == "wav":
        return origem, f"{base}.wav"
    if formato == "mp3":
        dest = EXPORT / f"{gid}.mp3"
        if not dest.exists():
            ffmpeg("-i", origem, "-codec:a", "libmp3lame", "-b:a", "192k", dest)
        return dest, f"{base}.mp3"
    if formato == "ura":
        dest = EXPORT / f"{gid}-ura.wav"
        if not dest.exists():
            ffmpeg("-i", origem, "-ar", "8000", "-ac", "1", "-acodec", "pcm_s16le", dest)
        return dest, f"{base} (URA 8kHz).wav"
    raise HTTPException(400, "Formato invalido: use wav, mp3 ou ura")


# ----------------------------------------------------------------- API web
app = FastAPI(title="Savitri VoiceStudio", docs_url="/api/docs", redoc_url=None)


@app.middleware("http")
async def cors_api(request: Request, call_next):
    publico = request.url.path.startswith("/api/v1/")
    if publico and request.method == "OPTIONS":
        resp = Response(status_code=204)
    else:
        resp = await call_next(request)
    if publico:
        resp.headers["Access-Control-Allow-Origin"] = "*"
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type, X-Chave"
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        resp.headers["Access-Control-Expose-Headers"] = "X-Duracao, X-Id"
    return resp


@app.get("/", response_class=HTMLResponse)
def index():
    return (AQUI / "web" / "index.html").read_text(encoding="utf-8")


@app.get("/api/status")
def status():
    jobs = sorted(JOBS.values(), key=lambda x: -x["criado"])
    ativo = next((x for x in jobs if x["estado"] in ("na fila", "carregando", "gerando", "finalizando")), None)
    return {
        "motores": {m: {**GER.estado[m], "nome": c["nome"], "instalado": GER.instalado(m),
                        "precisa_voz": c["precisa_voz"], "max_chars": c["max_chars"]}
                    for m, c in MOTORES.items()},
        "job_ativo": ativo and {k: v for k, v in ativo.items() if k != "cancelar"},
        "pasta_dados": str(DADOS),
    }


@app.post("/api/motores/{m}/descarregar")
def descarregar(m: str):
    if m in MOTORES:
        GER.parar(m)
    return {"ok": True}


@app.post("/api/gerar")
async def api_gerar(request: Request):
    d = await request.json()
    return {k: v for k, v in novo_job(d).items() if k != "cancelar"}


@app.get("/api/jobs/{jid}")
def api_job(jid: str):
    j = JOBS.get(jid)
    if not j:
        raise HTTPException(404, "Trabalho nao encontrado")
    return {k: v for k, v in j.items() if k != "cancelar"}


@app.post("/api/jobs/{jid}/cancelar")
def api_cancelar(jid: str):
    j = JOBS.get(jid)
    if j:
        j["cancelar"] = True
    return {"ok": True}


# --- vozes
@app.get("/api/vozes")
def api_vozes():
    return listar_vozes()


@app.post("/api/vozes")
async def api_nova_voz(nome: str = Form(...), transcricao: str = Form(""), observacoes: str = Form(""),
                       arquivo: UploadFile = File(...)):
    nome = nome.strip()
    if not nome:
        raise HTTPException(400, "De um nome para a voz.")
    vid = uuid.uuid4().hex[:10]
    d = VOZES / vid
    d.mkdir(parents=True)
    bruto = d / ("original" + (Path(arquivo.filename or "a.wav").suffix or ".wav"))
    with open(bruto, "wb") as f:
        shutil.copyfileobj(arquivo.file, f)
    try:
        ffmpeg("-i", bruto, "-ac", "1", "-ar", "24000", "-t", "30", d / "ref.wav")
    except Exception as e:  # noqa: BLE001
        shutil.rmtree(d, ignore_errors=True)
        raise HTTPException(400, f"Nao consegui ler esse arquivo de audio. ({e})") from None
    dur = sf.info(str(d / "ref.wav")).duration
    meta = {"id": vid, "nome": nome, "transcricao": transcricao.strip(), "observacoes": observacoes.strip(),
            "duracao": round(dur, 1), "criada": datetime.now().isoformat(timespec="seconds"),
            "arquivo_original": arquivo.filename}
    gravar_json(d / "meta.json", meta)
    return meta


@app.put("/api/vozes/{vid}")
async def api_editar_voz(vid: str, request: Request):
    p = VOZES / vid / "meta.json"
    meta = ler_json(p, None)
    if not meta:
        raise HTTPException(404, "Voz nao encontrada")
    d = await request.json()
    for k in ("nome", "transcricao", "observacoes"):
        if k in d:
            meta[k] = str(d[k]).strip()
    gravar_json(p, meta)
    return meta


@app.delete("/api/vozes/{vid}")
def api_apagar_voz(vid: str):
    d = VOZES / vid
    if d.exists() and d.parent == VOZES:
        shutil.rmtree(d, ignore_errors=True)
    return {"ok": True}


@app.get("/api/vozes/{vid}/audio")
def api_voz_audio(vid: str):
    f = VOZES / vid / "ref.wav"
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f, media_type="audio/wav")


# --- historico
@app.get("/api/historico")
def api_historico():
    return historico()


@app.delete("/api/historico/{gid}")
def api_apagar_hist(gid: str):
    with HIST_LOCK:
        h = historico()
        item = next((x for x in h if x["id"] == gid), None)
        if item:
            h.remove(item)
            gravar_json(HIST_PATH, h)
            for f in (SAIDAS / item["arquivo"], EXPORT / f"{gid}.mp3", EXPORT / f"{gid}-ura.wav"):
                f.unlink(missing_ok=True)
    return {"ok": True}


@app.get("/api/audio/{gid}")
def api_audio(gid: str):
    f = SAIDAS / f"{gid}.wav"
    if not f.exists() or f.parent != SAIDAS:
        raise HTTPException(404)
    return FileResponse(f, media_type="audio/wav")


@app.get("/api/exportar/{gid}")
def api_exportar(gid: str, formato: str = "wav"):
    f, nome = exportar(gid, formato)
    mt = "audio/mpeg" if f.suffix == ".mp3" else "audio/wav"
    return FileResponse(f, media_type=mt, filename=nome)


@app.get("/api/config")
def api_config():
    return {"chave_api": config()["chave_api"], "porta": PORTA}


@app.post("/api/config/nova-chave")
def api_nova_chave():
    c = config()
    c["chave_api"] = secrets.token_urlsafe(24)
    gravar_json(CFG_PATH, c)
    return {"chave_api": c["chave_api"]}


# --- API publica para outros apps (exige a chave)
def checar_chave(request: Request):
    if request.headers.get("X-Chave") != config()["chave_api"]:
        raise HTTPException(401, "Chave da API invalida. Veja a aba API do Estudio.")


@app.get("/api/v1/vozes")
def v1_vozes(request: Request):
    checar_chave(request)
    return [{"id": v["id"], "nome": v["nome"], "duracao": v.get("duracao")} for v in listar_vozes()]


@app.post("/api/v1/tts")
async def v1_tts(request: Request):
    """Gera e devolve o audio direto. JSON: texto, motor (chatterbox|qwen3), voz (id ou nome),
    formato (wav|mp3|ura), velocidade, pausa, expressividade, cfg, temperatura, semente."""
    checar_chave(request)
    d = await request.json()
    params = {k: d[k] for k in ("velocidade", "pausa", "expressividade", "cfg", "temperatura", "semente") if k in d}
    pedido = {"texto": d.get("texto"), "motor": d.get("motor", "chatterbox"), "voz": d.get("voz"), "params": params}
    j = novo_job(pedido)
    while j["estado"] not in ("concluido", "erro", "cancelado"):
        time.sleep(0.3)
    if j["estado"] != "concluido":
        return JSONResponse({"erro": j["erro"] or j["estado"]}, status_code=400)
    f, nome = exportar(j["resultado"]["id"], d.get("formato", "wav"))
    resp = FileResponse(f, media_type="audio/mpeg" if f.suffix == ".mp3" else "audio/wav", filename=nome)
    resp.headers["X-Duracao"] = str(j["resultado"]["duracao"])
    resp.headers["X-Id"] = j["resultado"]["id"]
    return resp


# ----------------------------------------------------------------- janela
class JsApi:
    """Funcoes chamadas pela tela dentro da janela (salvar arquivo, abrir pasta)."""

    def salvar(self, gid, formato):
        import webview
        f, nome = exportar(gid, formato)
        tipos = ("Audio MP3 (*.mp3)",) if f.suffix == ".mp3" else ("Audio WAV (*.wav)",)
        destino = webview.windows[0].create_file_dialog(webview.SAVE_DIALOG, save_filename=nome, file_types=tipos)
        if not destino:
            return {"ok": False}
        destino = destino if isinstance(destino, str) else destino[0]
        shutil.copyfile(f, destino)
        return {"ok": True, "caminho": destino}

    def abrir_pasta(self, qual="saidas"):
        alvo = {"saidas": SAIDAS, "vozes": VOZES, "logs": LOGS}.get(qual, DADOS)
        if WIN:
            os.startfile(str(alvo))  # noqa: S606
        return {"ok": True}


def porta_livre(p):
    import socket
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", p)) != 0


def aviso(msg):
    if WIN:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, msg, "Savitri VoiceStudio", 0x40)
    else:
        print(msg)


def _ajustar_janela_windows(janela):
    """Coloca o icone do app na janela e na barra de tarefas e deixa a barra de titulo escura."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    h = 0
    try:
        h = int(janela.native.Handle.ToInt64())
    except Exception:  # noqa: BLE001
        pass
    if not h:
        alvo = os.getpid()
        achadas = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def cada(hwnd, _):
            pid = wintypes.DWORD()
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            buf = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(hwnd, buf, 256)
            if pid.value == alvo and buf.value == TITULO:
                achadas.append(hwnd)
            return True
        u.EnumWindows(cada, 0)
        h = achadas[0] if achadas else 0
    if not h:
        return
    ico = str(AQUI / "icone.ico")
    u.LoadImageW.restype = wintypes.HANDLE
    u.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    for tipo, metrica in ((1, 11), (0, 49)):  # ICON_BIG / SM_CXICON, ICON_SMALL / SM_CXSMICON
        lado = u.GetSystemMetrics(metrica)
        hicon = u.LoadImageW(None, ico, 1, lado, lado, 0x10)  # IMAGE_ICON, LR_LOADFROMFILE
        if hicon:
            u.SendMessageW(h, 0x80, tipo, hicon)  # WM_SETICON
    escuro = ctypes.c_int(1)
    for atributo in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (novo e antigo)
        if ctypes.windll.dwmapi.DwmSetWindowAttribute(h, atributo, ctypes.byref(escuro), 4) == 0:
            break
    cor = ctypes.c_int(0x001A1518)  # Windows 11: cor da barra de titulo (#18151a)
    ctypes.windll.dwmapi.DwmSetWindowAttribute(h, 35, ctypes.byref(cor), 4)


def main():
    try:
        if WIN:
            try:  # agrupa na barra de tarefas como app proprio (e nao como "Python")
                import ctypes
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Savitri.VoiceStudio")
            except Exception:  # noqa: BLE001
                pass
        if not porta_livre(PORTA):
            ABERTURA.erro(f"A porta {PORTA} já está sendo usada por outro programa.")
            return
        ABERTURA.passo(55, "Lendo suas vozes e configurações...")
        config()
        n = len(listar_vozes())
        ABERTURA.passo(62, f"{n} voz{'es' if n != 1 else ''} encontrada{'s' if n != 1 else ''}")
        time.sleep(0.15)
        ABERTURA.passo(68, "Verificando os motores de voz...")
        prontos = [c["nome"] for m, c in MOTORES.items() if GER.instalado(m)]
        ABERTURA.passo(72, "Motores: " + (", ".join(prontos) if prontos else "nenhum instalado"))
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORTA, log_level="warning"))
        threading.Thread(target=server.run, daemon=True).start()
        ABERTURA.passo(78, "Iniciando o servidor local...")
        for _ in range(150):
            if not porta_livre(PORTA):
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("O servidor local não iniciou.")
        url = f"http://127.0.0.1:{PORTA}/"
        log("Estudio aberto em", url)
        if "--navegador" in sys.argv:
            raise ImportError
        ABERTURA.passo(86, "Abrindo a janela...")
        import webview
        larg, alt, x, y = 1280, 860, None, None
        try:  # cabe na tela e fica centralizada
            tela = webview.screens[0]
            larg, alt = min(larg, tela.width - 60), min(alt, tela.height - 90)
            x, y = tela.x + (tela.width - larg) // 2, tela.y + max(0, (tela.height - 48 - alt) // 2)
        except Exception:  # noqa: BLE001
            pass
        janela = webview.create_window(TITULO, url, width=larg, height=alt, x=x, y=y, min_size=(1000, 640),
                                       js_api=JsApi(), hidden=True, background_color="#1c191e")
        carregou = threading.Event()
        janela.events.loaded += lambda *a: carregou.set()

        def mostrar():
            ABERTURA.passo(94, "Carregando a interface...")
            carregou.wait(40)
            if WIN:
                try:
                    _ajustar_janela_windows(janela)
                except Exception:  # noqa: BLE001
                    log("Aviso: nao consegui ajustar o icone da janela:", traceback.format_exc())
            janela.show()
            ABERTURA.passo(99, "Pronto!")
            time.sleep(0.7)  # a abertura cobre a janela enquanto ela pinta pela primeira vez
            ABERTURA.fim()

        webview.start(mostrar)
    except ImportError:
        import webbrowser
        webbrowser.open(f"http://127.0.0.1:{PORTA}/")
        ABERTURA.fim()
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    except Exception as e:  # noqa: BLE001
        log("Erro ao abrir:", traceback.format_exc())
        ABERTURA.erro(str(e) or e.__class__.__name__)
    finally:
        GER.parar_todos()
        os._exit(0)


if __name__ == "__main__":
    main()
