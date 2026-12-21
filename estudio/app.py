# -*- coding: utf-8 -*-
"""
Savitri VoiceStudio - seu proprio estudio para Qwen3-TTS e Chatterbox pt-BR.

Abre numa janela propria (pywebview). Nao cria servidor nem abre porta:
- a tela chama as funcoes da classe Api direto (ponte do pywebview);
- cada motor roda num processo separado e conversa pela entrada/saida padrao (worker.py).
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid
from datetime import datetime
from pathlib import Path

TITULO = "Savitri VoiceStudio"
WIN = os.name == "nt"
TESTE_JS = os.environ.get("ESTUDIO_TESTE_JS")  # teste automatico: janela fora da tela, sem abertura


class _Abertura:
    """Conversa com a tela de abertura (abertura.py), que roda num processo separado.

    Ela aparece antes das bibliotecas pesadas carregarem, para o usuario ver que o programa abriu."""

    def __init__(self):
        self.p = None

    def abrir(self):
        if TESTE_JS:
            return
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
    nome = "Local\\SavitriVoiceStudio"
    if os.environ.get("ESTUDIO_DADOS"):  # copias de teste usam outra pasta de dados
        nome += "-" + hashlib.md5(os.environ["ESTUDIO_DADOS"].encode("utf-8")).hexdigest()[:8]
    _MUTEX = k.CreateMutexW(None, False, nome)
    if k.GetLastError() != 183:  # 183 = ERROR_ALREADY_EXISTS
        return False
    if not TESTE_JS:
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
    ABERTURA.passo(12, "Carregando bibliotecas de áudio...")

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

if __name__ == "__main__":
    ABERTURA.passo(40, "Preparando suas pastas...")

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
LIMITE_VOZ = 75.0  # segundos: gravacoes de referencia maiores que isso sao recusadas
MINIMO_VOZ = 3.0


def _py(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if WIN else "bin/python")


MOTORES = {
    "chatterbox": {
        "nome": "Chatterbox pt-BR",
        "python": _py(BASE / "chatterbox-ptbr" / ".venv"),
        "app_dir": BASE / "chatterbox-ptbr" / "app",
        "max_chars": 260,
        "precisa_voz": False,
    },
    "qwen3": {
        "nome": "Qwen3-TTS",
        "python": _py(BASE / "qwen3" / ".venv"),
        "app_dir": BASE / "qwen3",
        "max_chars": 330,
        "precisa_voz": True,
    },
}
# Processos auxiliares (nao sao motores de voz): o Whisper usa o mesmo ambiente do Qwen3
AUXILIARES = {
    "whisper": {
        "nome": "Transcrição (Whisper)",
        "python": _py(BASE / "qwen3" / ".venv"),
        "app_dir": BASE / "qwen3",
    },
}
PROCESSOS = {**MOTORES, **AUXILIARES}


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
                       capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=flags)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg: " + (r.stderr or "").strip()[-400:])


def duracao_audio(caminho) -> float:
    """Duracao em segundos de qualquer audio que o ffmpeg consiga ler."""
    try:
        return float(sf.info(str(caminho)).duration)
    except Exception:  # noqa: BLE001
        pass
    flags = 0x08000000 if WIN else 0
    r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(caminho)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", creationflags=flags)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr or "")
    if not m:
        raise ValueError("Não consegui ler esse arquivo de áudio.")
    h, mi, s = m.groups()
    return int(h) * 3600 + int(mi) * 60 + float(s)


def fmt_dur(s):
    s = int(round(s))
    return f"{s // 60} min {s % 60:02d} s" if s >= 60 else f"{s} s"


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
FILA_PATH = DADOS / "fila.json"
HIST_LOCK = threading.Lock()


def config():
    return ler_json(CFG_PATH, {})


def mudar_config(**kw):
    c = config()
    c.update(kw)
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


def nome_seguro(txt, limite=50):
    txt = re.sub(r"\s+", " ", str(txt or ""))[:limite]
    txt = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "", txt).strip(" .")
    return txt or "audio"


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


# ----------------------------------------------------------------- motores (processos separados)
class Gerenciador:
    """Mantem no maximo UM motor carregado (a placa tem pouca memoria).

    Cada motor e um processo worker.py; os pedidos vao pela entrada padrao dele
    e as respostas voltam pela saida padrao (uma linha JSON cada)."""

    def __init__(self):
        self.procs = {}
        self.estado = {m: {"estado": "parado", "dispositivo": None, "erro": None} for m in PROCESSOS}
        self.lock = threading.RLock()
        self.canal = {m: threading.Lock() for m in PROCESSOS}

    def instalado(self, m):
        return FAKE or PROCESSOS[m]["python"].exists()

    def _vivo(self, m):
        p = self.procs.get(m)
        return p is not None and p.poll() is None

    def _pedir(self, m, dados):
        p = self.procs.get(m)
        nome = PROCESSOS[m]["nome"]
        if p is None or p.poll() is not None:
            raise RuntimeError(f"O motor {nome} não está rodando.")
        with self.canal[m]:
            try:
                p.stdin.write((json.dumps(dados, ensure_ascii=False) + "\n").encode("utf-8"))
                p.stdin.flush()
                linha = p.stdout.readline()
            except OSError:
                linha = b""
        if not linha:
            self.estado[m].update(estado="erro", erro=f"O motor {nome} fechou de repente.")
            raise RuntimeError(f"O motor {nome} fechou de repente. Veja dados\\logs\\motor-{m}.log.")
        r = json.loads(linha.decode("utf-8"))
        if not r.get("ok"):
            raise RuntimeError(r.get("erro") or "Erro desconhecido no motor.")
        return r

    def parar(self, m):
        p = self.procs.pop(m, None)
        if p and p.poll() is None:
            try:
                p.stdin.write(b'{"cmd": "sair"}\n')
                p.stdin.flush()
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
                raise RuntimeError(f"{PROCESSOS[m]['nome']} não está instalado. Rode o instalador.")
            for outro in PROCESSOS:
                if outro != m and self._vivo(outro):
                    log("Descarregando", outro, "para liberar a placa")
                    self.parar(outro)
            cfg = PROCESSOS[m]
            if not self._vivo(m):
                self.estado[m].update(estado="iniciando", erro=None)
                py = sys.executable if FAKE else str(cfg["python"])
                if FAKE and py.lower().endswith("pythonw.exe"):
                    py = py[:-11] + "python.exe"
                cmd = [py, str(AQUI / "worker.py"), "--motor", "fake" if FAKE else m, "--app-dir", str(cfg["app_dir"])]
                env = dict(os.environ, HF_HOME=str(BASE / "cache-modelos"), PYTHONUTF8="1",
                           PYTHONIOENCODING="utf-8", HF_HUB_DISABLE_SYMLINKS_WARNING="1",
                           GRADIO_ANALYTICS_ENABLED="False")
                logf = open(LOGS / f"motor-{m}.log", "a", encoding="utf-8")
                cwd = cfg["app_dir"] if Path(cfg["app_dir"]).exists() else BASE
                p = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=logf, creationflags=0x08000000 if WIN else 0)
                self.procs[m] = p
                ola = p.stdout.readline()  # o worker avisa quando esta pronto para receber pedidos
                if not ola:
                    self.procs.pop(m, None)
                    self.estado[m].update(estado="erro", erro="O motor fechou ao iniciar. Veja dados\\logs.")
                    raise RuntimeError(self.estado[m]["erro"])
            if self.estado[m]["estado"] != "pronto":
                self.estado[m].update(estado="carregando")
                try:
                    st = self._pedir(m, {"cmd": "carregar"})
                except Exception as e:
                    self.estado[m].update(estado="erro", erro=str(e))
                    self.parar(m)
                    self.estado[m].update(estado="erro", erro=str(e))
                    raise
                self.estado[m].update(estado="pronto", dispositivo=st.get("dispositivo"), erro=None)

    def gerar(self, m, dados):
        self.garantir(m)
        return self._pedir(m, {"cmd": "gerar", **dados})


GER = Gerenciador()


# ----------------------------------------------------------------- alerta de "terminou"
JANELA_HWND = 0


def _criar_sons():
    """Cria dois sons curtos: um 'ding' (um audio pronto) e um 'ding-dong' (a fila acabou)."""
    sr = 44100

    def nota(f, dur, vol=0.32):
        t = np.arange(int(sr * dur)) / sr
        env = np.exp(-t * 6.5) * np.minimum(1, t * 400)
        return vol * env * (np.sin(2 * np.pi * f * t) + 0.35 * np.sin(2 * np.pi * 2 * f * t))

    sons = {
        "item": nota(1046.5, 0.45),
        "fim": np.concatenate([nota(784.0, 0.22), nota(1174.7, 0.6)]),
    }
    out = {}
    for k, a in sons.items():
        f = TMP / f"alerta-{k}.wav"
        try:
            sf.write(str(f), a.astype("float32"), sr, subtype="PCM_16")
            out[k] = f
        except OSError:
            pass
    return out


SONS = {}


def alertar(fim):
    if not config().get("alerta", True):
        return
    try:
        if WIN:
            import winsound
            f = SONS.get("fim" if fim else "item")
            if f and f.exists():
                winsound.PlaySound(str(f), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            else:
                winsound.MessageBeep(0x40)
            if fim and JANELA_HWND:  # pisca o botao na barra de tarefas (sem roubar o foco)
                import ctypes

                class FLASHWINFO(ctypes.Structure):
                    _fields_ = [("cbSize", ctypes.c_uint), ("hwnd", ctypes.c_void_p), ("dwFlags", ctypes.c_uint),
                                ("uCount", ctypes.c_uint), ("dwTimeout", ctypes.c_uint)]
                fi = FLASHWINFO(ctypes.sizeof(FLASHWINFO), JANELA_HWND, 2 | 12, 0, 0)  # TRAY | TIMERNOFG
                ctypes.windll.user32.FlashWindowEx(ctypes.byref(fi))
    except Exception:  # noqa: BLE001
        log("Aviso: nao consegui tocar o alerta:", traceback.format_exc())


# ----------------------------------------------------------------- fila de trabalhos
class Cancelado(Exception):
    pass


PLACA = threading.Lock()  # a fila e a transcricao nao usam a placa de video ao mesmo tempo
FILA = []  # todos os itens da sessao, na ordem; os "na fila" sao feitos um atras do outro
FILA_LOCK = threading.Lock()
FILA_TEM = threading.Event()
ATIVOS = ("carregando", "gerando", "finalizando")


def _publico(j):
    return {k: v for k, v in j.items() if k != "cancelar"}


def _salvar_fila():
    """Guarda os itens que ainda nao foram feitos, para continuar se o programa fechar."""
    pend = [{k: j[k] for k in ("id", "nome", "texto", "motor", "voz", "params", "criado")}
            for j in FILA if j["estado"] == "na fila" or j["estado"] in ATIVOS]
    try:
        gravar_json(FILA_PATH, pend)
    except OSError:
        pass


def _novo_item(d):
    motor = d.get("motor") or "chatterbox"
    if motor not in MOTORES:
        raise ValueError("Motor inválido.")
    texto = (d.get("texto") or "").strip()
    if not texto:
        raise ValueError("Escreva o texto.")
    voz = achar_voz(d.get("voz"))
    if d.get("voz") and not voz:
        raise ValueError("A voz escolhida não existe mais.")
    if MOTORES[motor]["precisa_voz"] and not voz:
        raise ValueError("O Qwen3-TTS precisa de uma voz salva. Escolha ou clone uma voz.")
    nome = (d.get("nome") or "").strip() or re.sub(r"\s+", " ", texto)[:60]
    return {
        "id": d.get("id") or uuid.uuid4().hex[:12], "nome": nome, "texto": texto, "motor": motor,
        "motor_nome": MOTORES[motor]["nome"], "voz": voz["id"] if voz else None,
        "voz_nome": voz["nome"] if voz else "Voz padrão", "params": d.get("params") or {},
        "estado": "na fila", "parte": 0, "total": 0, "msg": "Na fila", "erro": None, "resultado": None,
        "criado": d.get("criado") or time.time(), "inicio": None, "fim": None, "cancelar": False,
    }


def adicionar_fila(lista):
    itens = [_novo_item(d) for d in lista]  # valida tudo antes de colocar qualquer um
    with FILA_LOCK:
        FILA.extend(itens)
        _salvar_fila()
        FILA_TEM.set()
    return [_publico(j) for j in itens]


def _proximo():
    with FILA_LOCK:
        j = next((x for x in FILA if x["estado"] == "na fila"), None)
        if j is None:
            FILA_TEM.clear()
            return None
        j.update(estado="carregando", msg="Preparando", inicio=time.time())
        return j


def trabalhador():
    while True:
        FILA_TEM.wait()
        j = _proximo()
        if j is None:
            continue
        try:
            with PLACA:  # espera uma transcricao em andamento terminar
                j["resultado"] = sintetizar(j)
            j.update(estado="concluido", msg="Pronto")
        except Cancelado:
            j.update(estado="cancelado", msg="Cancelado")
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            log("ERRO:", e)
            j.update(estado="erro", erro=str(e), msg="Erro")
        j["fim"] = time.time()
        with FILA_LOCK:
            _salvar_fila()
            resta = any(x["estado"] == "na fila" for x in FILA)
        if j["estado"] == "concluido" or not resta:
            alertar(fim=not resta)


def restaurar_fila():
    pend = ler_json(FILA_PATH, [])
    ok = []
    for d in pend if isinstance(pend, list) else []:
        try:
            ok.append(_novo_item(d))
        except Exception as e:  # noqa: BLE001
            log("Item da fila descartado:", e)
    if ok:
        with FILA_LOCK:
            FILA.extend(ok)
            FILA_TEM.set()
        log(f"{len(ok)} item(ns) da fila anterior retomado(s)")


def sintetizar(j):
    motor = j["motor"]
    voz = achar_voz(j["voz"]) if j["voz"] else None
    if j["voz"] and not voz:
        raise ValueError("A voz escolhida não existe mais.")
    p = j["params"]
    velocidade = min(max(float(p.get("velocidade", 1.0)), 0.5), 2.0)
    pausa = min(max(float(p.get("pausa", 0.25)), 0.0), 3.0)

    blocos = dividir_texto(j["texto"], MOTORES[motor]["max_chars"])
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
        j.update(estado="finalizando", msg="Juntando e ajustando o áudio")
        audio = np.concatenate(pedacos) if pedacos else np.zeros(1, dtype="float32")
        pico = float(np.max(np.abs(audio))) if audio.size else 0.0
        if pico > 0:
            audio = audio * (0.89 / pico)  # normaliza para cerca de -1 dBFS
        final = SAIDAS / f"{gid} - {nome_seguro(j['nome'])}.wav"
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
        "id": gid, "nome": j["nome"], "data": datetime.now().isoformat(timespec="seconds"), "motor": motor,
        "motor_nome": MOTORES[motor]["nome"], "voz_id": voz["id"] if voz else None,
        "voz_nome": voz["nome"] if voz else "Voz padrão", "texto": j["texto"], "duracao": round(dur, 2),
        "partes": len(blocos), "params": p, "arquivo": final.name,
    }
    add_historico(item)
    log(f"Gerado {gid}: {dur:.1f}s, {len(blocos)} partes, {motor}")
    return item


def exportar(gid, formato):
    item = next((h for h in historico() if h["id"] == gid), None)
    if not item:
        raise ValueError("Áudio não encontrado no histórico.")
    origem = SAIDAS / item["arquivo"]
    if not origem.exists():
        raise ValueError("O arquivo desse áudio não existe mais.")
    base = f"{nome_seguro(item.get('nome') or item['texto'], 40)} - {gid}"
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
    raise ValueError("Formato inválido: use wav, mp3 ou ura.")


def analisar_audio(caminho):
    """Confere uma gravacao de referencia antes de salvar a voz."""
    p = Path(caminho)
    if not p.is_file():
        raise ValueError("Arquivo não encontrado.")
    dur = duracao_audio(p)
    info = {"caminho": str(p), "nome": p.name, "duracao": round(dur, 1), "ok": True, "erro": None}
    if dur > LIMITE_VOZ:
        info.update(ok=False, erro=f"Esta gravação tem {fmt_dur(dur)}. O limite é {int(LIMITE_VOZ)} s: "
                                   "corte um trecho de fala limpa e tente de novo.")
    elif dur < MINIMO_VOZ:
        info.update(ok=False, erro=f"Esta gravação tem só {dur:.1f} s. Use pelo menos {int(MINIMO_VOZ)} s de fala.")
    return info


def transcrever(caminho):
    """Escreve o que e falado na gravacao (Whisper). Converte antes para 16 kHz mono, o formato do Whisper."""
    if not GER.instalado("whisper"):
        raise ValueError("A transcrição usa o ambiente do Qwen3-TTS, que não está instalado. Rode o instalador.")
    ocupado = any(j["estado"] in ATIVOS for j in FILA)
    if ocupado or not PLACA.acquire(blocking=False):
        raise ValueError("A placa de vídeo está gerando áudio. Espere a fila terminar e clique em Transcrever de novo.")
    tmp = TMP / f"transcrever-{uuid.uuid4().hex[:6]}.wav"
    try:
        ffmpeg("-i", caminho, "-ac", "1", "-ar", "16000", "-t", str(int(LIMITE_VOZ) + 5), tmp)
        t0 = time.time()
        GER.garantir("whisper")
        texto = GER._pedir("whisper", {"cmd": "transcrever", "audio": str(tmp)}).get("texto", "").strip()
        log(f"Transcricao: {len(texto)} caracteres em {time.time() - t0:.1f}s")
        if not texto:
            raise ValueError("Não encontrei fala nessa gravação.")
        return texto
    finally:
        PLACA.release()
        tmp.unlink(missing_ok=True)


def picos(caminho, n=140):
    try:
        a, _ = sf.read(str(caminho), dtype="float32", always_2d=True)
        a = np.abs(a.mean(axis=1))
        if a.size == 0:
            return [0.3] * n
        passo = max(1, a.size // n)
        p = [float(a[i * passo:(i + 1) * passo].max(initial=0)) for i in range(n)]
        mx = max(max(p), 0.01)
        return [round(x / mx, 3) for x in p]
    except Exception:  # noqa: BLE001
        return [0.3] * n


# ----------------------------------------------------------------- funcoes chamadas pela tela
def _janela():
    import webview
    return webview.windows[0]


class Api:
    """Tudo o que a tela pode pedir. A ponte do pywebview chama estes metodos direto
    (window.pywebview.api.<nome>), sem servidor e sem porta."""

    # --- estado geral
    def estado(self):
        with FILA_LOCK:
            fila = [_publico(j) for j in FILA]
        return {
            "motores": {m: {**GER.estado[m], "nome": c["nome"], "instalado": GER.instalado(m),
                            "precisa_voz": c["precisa_voz"], "max_chars": c["max_chars"]}
                        for m, c in MOTORES.items()},
            "fila": fila,
            "alerta": config().get("alerta", True),
            "transcricao": {**GER.estado["whisper"], "instalado": GER.instalado("whisper")},
        }

    def info(self):
        return {"saidas": SAIDAS.as_uri(), "vozes": VOZES.as_uri(), "pasta_dados": str(DADOS),
                "limite_voz": LIMITE_VOZ}

    def descarregar(self, m):
        if m in PROCESSOS:
            GER.parar(m)
        return {"ok": True}

    def mudar_alerta(self, ligado):
        mudar_config(alerta=bool(ligado))
        if ligado:
            alertar(fim=False)
        return {"ok": True}

    # --- fila
    def adicionar(self, d):
        return adicionar_fila([d])[0]

    def adicionar_varios(self, lista):
        return adicionar_fila(lista)

    def cancelar(self, jid):
        with FILA_LOCK:
            j = next((x for x in FILA if x["id"] == jid), None)
            if j and j["estado"] == "na fila":
                j.update(estado="cancelado", msg="Cancelado")
            elif j:
                j["cancelar"] = True
            _salvar_fila()
        return {"ok": True}

    def cancelar_tudo(self):
        with FILA_LOCK:
            for j in FILA:
                if j["estado"] == "na fila":
                    j.update(estado="cancelado", msg="Cancelado")
                elif j["estado"] in ATIVOS:
                    j["cancelar"] = True
            _salvar_fila()
        return {"ok": True}

    def remover(self, jid):
        with FILA_LOCK:
            FILA[:] = [x for x in FILA if not (x["id"] == jid and x["estado"] not in ATIVOS)]
            _salvar_fila()
        return {"ok": True}

    def mover(self, jid, delta):
        with FILA_LOCK:
            pend = [x for x in FILA if x["estado"] == "na fila"]
            j = next((x for x in pend if x["id"] == jid), None)
            if j:
                k = pend.index(j) + int(delta)
                if 0 <= k < len(pend):
                    a, b = FILA.index(j), FILA.index(pend[k])
                    FILA[a], FILA[b] = FILA[b], FILA[a]
                    _salvar_fila()
        return {"ok": True}

    def limpar_fila(self):
        with FILA_LOCK:
            FILA[:] = [x for x in FILA if x["estado"] == "na fila" or x["estado"] in ATIVOS]
        return {"ok": True}

    def escolher_textos(self):
        import webview
        r = _janela().create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True,
                                         file_types=("Textos (*.txt)", "Todos os arquivos (*.*)"))
        out = []
        for c in r or []:
            b = Path(c).read_bytes()
            for enc in ("utf-8-sig", "cp1252", "latin-1"):
                try:
                    txt = b.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            out.append({"nome": Path(c).stem, "texto": txt})
        return out

    # --- vozes
    def vozes(self):
        return listar_vozes()

    def escolher_audio(self):
        import webview
        r = _janela().create_file_dialog(
            webview.FileDialog.OPEN, allow_multiple=False,
            file_types=("Áudio (*.wav;*.mp3;*.m4a;*.ogg;*.flac;*.opus;*.webm;*.aac;*.wma)", "Todos os arquivos (*.*)"))
        if not r:
            return None
        return analisar_audio(r[0] if isinstance(r, (list, tuple)) else r)

    def analisar_audio(self, caminho):
        return analisar_audio(caminho)

    def salvar_voz(self, caminho, nome, transcricao="", observacoes=""):
        nome = (nome or "").strip()
        if not nome:
            raise ValueError("Dê um nome para a voz.")
        info = analisar_audio(caminho)
        if not info["ok"]:
            raise ValueError(info["erro"])
        vid = uuid.uuid4().hex[:10]
        d = VOZES / vid
        d.mkdir(parents=True)
        bruto = d / ("original" + (Path(caminho).suffix.lower() or ".wav"))
        try:
            shutil.copyfile(caminho, bruto)
            ffmpeg("-i", bruto, "-ac", "1", "-ar", "24000", d / "ref.wav")  # inteira, sem cortar
        except Exception as e:  # noqa: BLE001
            shutil.rmtree(d, ignore_errors=True)
            raise ValueError(f"Não consegui ler esse arquivo de áudio. ({e})") from None
        dur = sf.info(str(d / "ref.wav")).duration
        meta = {"id": vid, "nome": nome, "transcricao": (transcricao or "").strip(),
                "observacoes": (observacoes or "").strip(), "duracao": round(dur, 1),
                "criada": datetime.now().isoformat(timespec="seconds"), "arquivo_original": Path(caminho).name}
        gravar_json(d / "meta.json", meta)
        return meta

    def transcrever_arquivo(self, caminho):
        return {"texto": transcrever(caminho)}

    def transcrever_voz(self, vid):
        """Transcreve a gravacao de uma voz ja salva e guarda o texto nela."""
        p = VOZES / vid / "meta.json"
        meta = ler_json(p, None)
        if not meta:
            raise ValueError("Voz não encontrada.")
        meta["transcricao"] = transcrever(VOZES / vid / "ref.wav")
        gravar_json(p, meta)
        return meta

    def editar_voz(self, vid, dados):
        p = VOZES / vid / "meta.json"
        meta = ler_json(p, None)
        if not meta:
            raise ValueError("Voz não encontrada.")
        for k in ("nome", "transcricao", "observacoes"):
            if k in dados:
                meta[k] = str(dados[k]).strip()
        gravar_json(p, meta)
        return meta

    def apagar_voz(self, vid):
        d = VOZES / vid
        if d.exists() and d.parent == VOZES:
            shutil.rmtree(d, ignore_errors=True)
        return {"ok": True}

    # --- historico e arquivos
    def historico(self):
        return historico()

    def apagar_hist(self, gid):
        with HIST_LOCK:
            h = historico()
            item = next((x for x in h if x["id"] == gid), None)
            if item:
                h.remove(item)
                gravar_json(HIST_PATH, h)
                for f in (SAIDAS / item["arquivo"], EXPORT / f"{gid}.mp3", EXPORT / f"{gid}-ura.wav"):
                    f.unlink(missing_ok=True)
        return {"ok": True}

    def picos(self, gid):
        item = next((h for h in historico() if h["id"] == gid), None)
        return picos(SAIDAS / item["arquivo"]) if item else [0.3] * 140

    def salvar(self, gid, formato):
        import webview
        f, nome = exportar(gid, formato)
        tipos = ("Áudio MP3 (*.mp3)",) if f.suffix == ".mp3" else ("Áudio WAV (*.wav)",)
        destino = _janela().create_file_dialog(webview.FileDialog.SAVE, save_filename=nome, file_types=tipos)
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


# ----------------------------------------------------------------- janela
def aviso(msg):
    if WIN:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, msg, "Savitri VoiceStudio", 0x40)
    else:
        print(msg)


def _ajustar_janela_windows(janela):
    """Coloca o icone do app na janela e na barra de tarefas e deixa a barra de titulo escura."""
    global JANELA_HWND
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
    JANELA_HWND = h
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


def _liberar_midia(janela):
    """O pywebview intercepta todo pedido da pagina (filtro '*'), e isso trava o carregamento de audio
    por partes (fica em 'stalled'). O app nao usa essa interceptacao, entao ela e retirada."""
    from System import Action
    from Microsoft.Web.WebView2.Core import CoreWebView2WebResourceContext
    form = janela.native

    def tirar():
        core = form.browser.webview.CoreWebView2
        core.RemoveWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All)

    form.Invoke(Action(tirar))


def _ligar_arrastar(janela):
    """Arrastar um audio para a area 'Nova voz': o pywebview entrega o caminho completo do arquivo."""
    from webview.dom import DOMEventHandler

    def ao_soltar(e):
        try:
            arqs = (e.get("dataTransfer") or {}).get("files") or []
            caminho = arqs[0].get("pywebviewFullPath") if arqs else None
            if not caminho:
                return
            try:
                info = analisar_audio(caminho)
            except Exception as ex:  # noqa: BLE001
                info = {"caminho": caminho, "nome": Path(caminho).name, "ok": False, "erro": str(ex)}
            janela.evaluate_js(f"arquivoVoz({json.dumps(info, ensure_ascii=False)})")
        except Exception:  # noqa: BLE001
            log("Erro ao soltar arquivo:", traceback.format_exc())

    janela.dom.get_element("#drop").events.drop += DOMEventHandler(ao_soltar, True, True)


def _rodar_teste(janela):
    """Teste automatico (ESTUDIO_TESTE_JS): roda um script na tela e grava o resultado num arquivo."""
    codigo = Path(TESTE_JS).read_text(encoding="utf-8")
    saida = Path(TESTE_JS).with_suffix(".resultado.json")
    try:  # a janela continua escondida, mas a pagina passa a se comportar como visivel (audio carrega)
        from System import Action
        from System.Reflection import BindingFlags
        wv = janela.native.browser.webview
        campo = wv.GetType().GetField("_coreWebView2Controller", BindingFlags.NonPublic | BindingFlags.Instance)

        def mostrar_por_dentro():
            campo.GetValue(wv).IsVisible = True
        janela.native.Invoke(Action(mostrar_por_dentro))
    except Exception:  # noqa: BLE001
        log("Teste: nao consegui marcar a pagina como visivel:", traceback.format_exc())
    try:
        janela.evaluate_js("window.__teste = null;" + codigo)
        for _ in range(600):
            r = janela.evaluate_js("window.__teste ? JSON.stringify(window.__teste) : ''")
            if r:
                saida.write_text(r, encoding="utf-8")
                break
            time.sleep(0.25)
        else:
            saida.write_text('{"erro": "tempo esgotado"}', encoding="utf-8")
    except Exception:  # noqa: BLE001
        saida.write_text(json.dumps({"erro": traceback.format_exc()}), encoding="utf-8")
    janela.destroy()


def main():
    global SONS
    try:
        if WIN:
            try:  # agrupa na barra de tarefas como app proprio (e nao como "Python")
                import ctypes
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Savitri.VoiceStudio")
            except Exception:  # noqa: BLE001
                pass
        ABERTURA.passo(55, "Lendo suas vozes e configurações...")
        config()
        n = len(listar_vozes())
        ABERTURA.passo(62, f"{n} voz{'es' if n != 1 else ''} encontrada{'s' if n != 1 else ''}")
        SONS = _criar_sons()
        ABERTURA.passo(68, "Verificando os motores de voz...")
        prontos = [c["nome"] for m, c in MOTORES.items() if GER.instalado(m)]
        ABERTURA.passo(74, "Motores: " + (", ".join(prontos) if prontos else "nenhum instalado"))
        restaurar_fila()
        threading.Thread(target=trabalhador, daemon=True).start()
        ABERTURA.passo(84, "Abrindo a janela...")
        import webview
        larg, alt, x, y = 1280, 860, None, None
        try:  # cabe na tela e fica centralizada
            tela = webview.screens[0]
            larg, alt = min(larg, tela.width - 60), min(alt, tela.height - 90)
            x, y = tela.x + (tela.width - larg) // 2, tela.y + max(0, (tela.height - 48 - alt) // 2)
        except Exception:  # noqa: BLE001
            pass
        if TESTE_JS:
            x, y = -6000, -6000
        pagina = (AQUI / "web" / "index.html").as_uri()  # arquivo local: o pywebview nao cria servidor
        janela = webview.create_window(TITULO, pagina, width=larg, height=alt, x=x, y=y, min_size=(1000, 640),
                                       js_api=Api(), hidden=True, background_color="#1c191e")
        carregou = threading.Event()
        janela.events.loaded += lambda *a: carregou.set()

        def mostrar():
            ABERTURA.passo(94, "Carregando a interface...")
            carregou.wait(40)
            try:
                _liberar_midia(janela)
            except Exception:  # noqa: BLE001
                log("Aviso: nao consegui liberar o audio local:", traceback.format_exc())
            try:
                _ligar_arrastar(janela)
            except Exception:  # noqa: BLE001
                log("Aviso: arrastar arquivos indisponivel:", traceback.format_exc())
            if WIN:
                try:
                    _ajustar_janela_windows(janela)
                except Exception:  # noqa: BLE001
                    log("Aviso: nao consegui ajustar o icone da janela:", traceback.format_exc())
            if TESTE_JS:
                _rodar_teste(janela)
                return
            janela.show()
            log("Estudio aberto")
            ABERTURA.passo(99, "Pronto!")
            time.sleep(0.7)  # a abertura cobre a janela enquanto ela pinta pela primeira vez
            ABERTURA.fim()

        # private_mode=False guarda as preferencias da tela (motor, texto, ajustes) entre uma abertura e outra
        webview.start(mostrar, private_mode=False, storage_path=str(DADOS / "webview"))
    except Exception as e:  # noqa: BLE001
        log("Erro ao abrir:", traceback.format_exc())
        ABERTURA.erro(str(e) or e.__class__.__name__)
    finally:
        GER.parar_todos()
        os._exit(0)


if __name__ == "__main__":
    main()
