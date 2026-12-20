# -*- coding: utf-8 -*-
"""
Worker de um motor de voz. Roda DENTRO do ambiente Python do proprio modelo
(qwen3/.venv ou chatterbox-ptbr/.venv) e atende pedidos do Estudio por HTTP local.

Rotas:
  GET  /saude    -> estado do motor
  POST /carregar -> carrega o modelo na placa de video (ou no processador)
  POST /gerar    -> {"texto","ref_audio","ref_texto","params","saida"} grava um WAV em "saida"
  POST /sair     -> encerra o processo
"""
import argparse
import copy
import json
import os
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ap = argparse.ArgumentParser()
ap.add_argument("--motor", required=True, choices=["qwen3", "chatterbox", "fake"])
ap.add_argument("--porta", type=int, required=True)
ap.add_argument("--app-dir", default="")
ap.add_argument("--modelo-qwen", default="Qwen/Qwen3-TTS-12Hz-0.6B-Base")
ARGS = ap.parse_args()

LOCK = threading.Lock()
STATE = {"motor": ARGS.motor, "estado": "parado", "dispositivo": None, "erro": None}
ENGINE = None


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ----------------------------------------------------------------- motores
class MotorFake:
    """Motor de teste: gera um tom. Usado so para testar o Estudio sem modelos."""
    sr = 24000

    def carregar(self):
        import numpy  # noqa: F401
        time.sleep(0.3)
        return "cpu"

    def gerar(self, texto, ref_audio, ref_texto, p):
        import numpy as np
        dur = max(0.4, len(texto) / 15.0)
        t = np.arange(int(self.sr * dur)) / self.sr
        f = 180 + (hash(texto) % 200)
        return self.sr, (0.3 * np.sin(2 * np.pi * f * t)).astype("float32")


def _semente(seed):
    import torch
    if seed and int(seed) > 0:
        torch.manual_seed(int(seed))
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(int(seed))


class MotorQwen3:
    def __init__(self, modelo_id):
        self.modelo_id = modelo_id
        self.m = None

    def carregar(self):
        import torch
        from qwen_tts import Qwen3TTSModel
        if torch.cuda.is_available():
            major, _ = torch.cuda.get_device_capability(0)
            dev, dt = "cuda:0", (torch.bfloat16 if major >= 8 else torch.float32)
        else:
            dev, dt = "cpu", torch.float32
        try:
            self.m = Qwen3TTSModel.from_pretrained(self.modelo_id, device_map=dev, dtype=dt)
        except torch.cuda.OutOfMemoryError:
            torch.cuda.empty_cache()
            log("Pouca memoria na placa: usando o processador.")
            dev = "cpu"
            self.m = Qwen3TTSModel.from_pretrained(self.modelo_id, device_map=dev, dtype=torch.float32)
        return dev if dev == "cpu" else torch.cuda.get_device_name(0)

    def gerar(self, texto, ref_audio, ref_texto, p):
        import numpy as np
        import torch
        if not ref_audio:
            raise ValueError("O Qwen3-TTS precisa de uma voz de referencia. Escolha uma voz cadastrada.")
        _semente(p.get("semente"))
        kw = dict(text=texto, language="Portuguese", ref_audio=ref_audio)
        if ref_texto:
            kw["ref_text"] = ref_texto
        else:
            kw["x_vector_only_mode"] = True
        wavs, sr = self.m.generate_voice_clone(**kw)
        a = wavs[0]
        if isinstance(a, torch.Tensor):
            a = a.detach().float().cpu().numpy()
        return int(sr), np.asarray(a, dtype="float32").squeeze()


class MotorChatterbox:
    def __init__(self, app_dir):
        self.app_dir = app_dir
        self.m = None
        self.conds_padrao = None

    def carregar(self):
        import torch
        if self.app_dir and self.app_dir not in sys.path:
            sys.path.insert(0, self.app_dir)
        from chatterbox.src.chatterbox.tts import ChatterboxTTS
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        try:
            self.m = ChatterboxTTS.from_pretrained(dev)
        except torch.cuda.OutOfMemoryError:
            torch.cuda.empty_cache()
            log("Pouca memoria na placa: usando o processador.")
            dev = "cpu"
            self.m = ChatterboxTTS.from_pretrained(dev)
        self.conds_padrao = copy.deepcopy(getattr(self.m, "conds", None))
        return dev if dev == "cpu" else torch.cuda.get_device_name(0)

    def gerar(self, texto, ref_audio, ref_texto, p):
        import numpy as np
        _semente(p.get("semente"))
        kw = dict(
            exaggeration=float(p.get("expressividade", 0.5)),
            cfg_weight=float(p.get("cfg", 0.5)),
            temperature=float(p.get("temperatura", 0.8)),
            language_id="pt",
        )
        if ref_audio:
            kw["audio_prompt_path"] = ref_audio
        else:
            # volta para a voz padrao (uma referencia anterior fica guardada no modelo)
            self.m.conds = copy.deepcopy(self.conds_padrao)
        wav = self.m.generate(texto, **kw)
        a = wav.detach().float().cpu().numpy() if hasattr(wav, "detach") else np.asarray(wav)
        return int(self.m.sr), np.asarray(a, dtype="float32").squeeze()


def criar_motor():
    if ARGS.motor == "qwen3":
        return MotorQwen3(ARGS.modelo_qwen)
    if ARGS.motor == "chatterbox":
        return MotorChatterbox(ARGS.app_dir)
    return MotorFake()


def carregar():
    global ENGINE
    with LOCK:
        if STATE["estado"] == "pronto":
            return
        STATE.update(estado="carregando", erro=None)
        log("Carregando modelo", ARGS.motor)
        try:
            ENGINE = criar_motor()
            STATE["dispositivo"] = ENGINE.carregar()
            STATE["estado"] = "pronto"
            log("Pronto em", STATE["dispositivo"])
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            STATE.update(estado="erro", erro=f"{type(e).__name__}: {e}")
            raise


def gerar(d):
    import numpy as np
    import soundfile as sf
    if STATE["estado"] != "pronto":
        carregar()
    with LOCK:
        t0 = time.time()
        sr, audio = ENGINE.gerar(d["texto"], d.get("ref_audio") or None,
                                 (d.get("ref_texto") or "").strip() or None, d.get("params") or {})
        audio = np.nan_to_num(audio).astype("float32")
        sf.write(d["saida"], audio, sr, subtype="PCM_16")
        dur = len(audio) / float(sr)
        log(f"Gerado {dur:.1f}s de audio em {time.time() - t0:.1f}s")
        return {"sr": sr, "duracao": dur}


# ----------------------------------------------------------------- HTTP
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        b = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path == "/saude":
            return self._json(200, STATE)
        self._json(404, {"erro": "rota inexistente"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            d = json.loads(self.rfile.read(n) or b"{}")
        except Exception:  # noqa: BLE001
            d = {}
        try:
            if self.path == "/carregar":
                carregar()
                return self._json(200, STATE)
            if self.path == "/gerar":
                return self._json(200, gerar(d))
            if self.path == "/sair":
                self._json(200, {"ok": True})
                threading.Thread(target=lambda: (time.sleep(0.2), os._exit(0)), daemon=True).start()
                return
            self._json(404, {"erro": "rota inexistente"})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            msg = f"{type(e).__name__}: {e}"
            if "OutOfMemory" in msg:
                msg = ("A placa de video ficou sem memoria. Feche o Voice Studio e outros programas "
                       "pesados e tente de novo, ou use textos menores.")
            self._json(500, {"erro": msg})


if __name__ == "__main__":
    log(f"Worker {ARGS.motor} na porta {ARGS.porta}")
    ThreadingHTTPServer(("127.0.0.1", ARGS.porta), H).serve_forever()
