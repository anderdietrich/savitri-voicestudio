# -*- coding: utf-8 -*-
"""
Worker de um motor de voz. Roda DENTRO do ambiente Python do proprio modelo
(qwen3/.venv ou chatterbox-ptbr/.venv). Nao abre porta nenhuma: conversa com o
Estudio pela entrada e saida padrao, uma linha JSON por pedido e por resposta.

Pedidos:
  {"cmd": "carregar"}                                   -> carrega o modelo na placa (ou no processador)
  {"cmd": "gerar", "texto", "ref_audio", "ref_texto", "params", "saida"}  -> grava um WAV em "saida"
  {"cmd": "sair"}                                       -> encerra o processo
Respostas: {"ok": true, ...} ou {"ok": false, "erro": "..."}
Tudo o que as bibliotecas imprimem vai para a saida de erro (o log do motor).
"""
import argparse
import json
import os
import sys
import time
import traceback

ap = argparse.ArgumentParser()
ap.add_argument("--motor", required=True, choices=["qwen3", "chatterbox", "whisper", "fake"])
ap.add_argument("--app-dir", default="")
ap.add_argument("--modelo-qwen", default="Qwen/Qwen3-TTS-12Hz-0.6B-Base")
ARGS = ap.parse_args()
SO_CPU = os.environ.get("ESTUDIO_CPU") == "1"  # forca o processador (testes ou placa com problema)

STATE = {"motor": ARGS.motor, "estado": "parado", "dispositivo": None, "erro": None}
ENGINE = None


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, file=sys.stderr, flush=True)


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
        if os.environ.get("ESTUDIO_FAKE_LENTO"):
            time.sleep(float(os.environ["ESTUDIO_FAKE_LENTO"]))
        dur = max(0.4, len(texto) / 15.0)
        t = np.arange(int(self.sr * dur)) / self.sr
        f = 180 + (hash(texto) % 200)
        return self.sr, (0.3 * np.sin(2 * np.pi * f * t)).astype("float32")

    def transcrever(self, caminho):
        import soundfile as sf
        return f"Transcrição simulada de {sf.info(caminho).duration:.1f} segundos."


class MotorWhisper:
    """Transcreve a gravacao de referencia (Whisper large-v3-turbo, licenca MIT)."""
    modelo_id = "openai/whisper-large-v3-turbo"

    def __init__(self):
        self.p = None

    def carregar(self):
        import torch
        from transformers import pipeline
        dev = "cuda:0" if _tem_placa() else "cpu"
        try:
            self.p = pipeline("automatic-speech-recognition", model=self.modelo_id, device=dev,
                              dtype=torch.float16 if dev != "cpu" else torch.float32)
        except torch.cuda.OutOfMemoryError:
            torch.cuda.empty_cache()
            log("Pouca memoria na placa: usando o processador.")
            dev = "cpu"
            self.p = pipeline("automatic-speech-recognition", model=self.modelo_id, device=dev, dtype=torch.float32)
        return _nome_placa(dev)

    def transcrever(self, caminho):
        import soundfile as sf
        a, sr = sf.read(caminho, dtype="float32", always_2d=True)  # o Estudio ja manda em 16 kHz mono
        # Pedacos de 30 s COM marcas de tempo: nos testes foi o unico modo que nao perdeu frases
        # (o modo longo e os pedacos sem marcas cortavam o fim ou pulavam trechos).
        r = self.p({"raw": a.mean(axis=1), "sampling_rate": sr}, chunk_length_s=30, batch_size=4,
                   return_timestamps=True, generate_kwargs={"language": "portuguese", "task": "transcribe"})
        return " ".join(str(r.get("text", "")).split())


def _tem_placa():
    import torch
    return (not SO_CPU) and torch.cuda.is_available()


def _nome_placa(dev):
    if dev == "cpu":
        return "cpu"
    try:
        import torch
        return torch.cuda.get_device_name(0)
    except Exception:  # noqa: BLE001
        return str(dev)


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
        if _tem_placa():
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
        return _nome_placa(dev)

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
        dev = "cuda" if _tem_placa() else "cpu"
        try:
            self.m = ChatterboxTTS.from_pretrained(dev)
        except torch.cuda.OutOfMemoryError:
            torch.cuda.empty_cache()
            log("Pouca memoria na placa: usando o processador.")
            dev = "cpu"
            self.m = ChatterboxTTS.from_pretrained(dev)
        # Guarda a voz padrao. Nao da para copiar (deepcopy) esses tensores, mas tambem nao precisa:
        # ao usar outra referencia o modelo cria um objeto novo em self.m.conds e este fica intacto.
        self.conds_padrao = getattr(self.m, "conds", None)
        return _nome_placa(dev)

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
            if self.conds_padrao is None:
                raise ValueError("O Chatterbox nao tem voz padrao. Escolha uma voz cadastrada.")
            self.m.conds = self.conds_padrao  # volta para a voz padrao
        wav = self.m.generate(texto, **kw)
        a = wav.detach().float().cpu().numpy() if hasattr(wav, "detach") else np.asarray(wav)
        return int(self.m.sr), np.asarray(a, dtype="float32").squeeze()


def criar_motor():
    if ARGS.motor == "qwen3":
        return MotorQwen3(ARGS.modelo_qwen)
    if ARGS.motor == "chatterbox":
        return MotorChatterbox(ARGS.app_dir)
    if ARGS.motor == "whisper":
        return MotorWhisper()
    return MotorFake()


def carregar():
    global ENGINE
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
        ENGINE = None
        STATE.update(estado="erro", erro=f"{type(e).__name__}: {e}")
        raise


def gerar(d):
    import numpy as np
    import soundfile as sf
    if STATE["estado"] != "pronto":
        carregar()
    t0 = time.time()
    sr, audio = ENGINE.gerar(d["texto"], d.get("ref_audio") or None,
                             (d.get("ref_texto") or "").strip() or None, d.get("params") or {})
    audio = np.nan_to_num(audio).astype("float32")
    sf.write(d["saida"], audio, sr, subtype="PCM_16")
    dur = len(audio) / float(sr)
    log(f"Gerado {dur:.1f}s de audio em {time.time() - t0:.1f}s")
    return {"sr": sr, "duracao": dur}


# ----------------------------------------------------------------- canal com o Estudio
def main():
    # O canal de respostas e uma copia da saida padrao original. Depois disso a saida padrao
    # passa a apontar para a saida de erro, para nenhum print de biblioteca sujar o canal.
    canal = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr

    def responder(obj):
        canal.write(json.dumps(obj, ensure_ascii=False) + "\n")
        canal.flush()

    log(f"Worker {ARGS.motor} iniciado")
    responder({"ok": True, "pronto_para_pedidos": True})
    entrada = sys.stdin.buffer
    while True:
        linha = entrada.readline()
        if not linha:  # o Estudio fechou: encerra junto
            break
        try:
            d = json.loads(linha.decode("utf-8"))
        except ValueError:
            continue
        cmd = d.get("cmd")
        try:
            if cmd == "carregar":
                carregar()
                responder({"ok": True, **STATE})
            elif cmd == "gerar":
                responder({"ok": True, **gerar(d)})
            elif cmd == "transcrever":
                if STATE["estado"] != "pronto":
                    carregar()
                t0 = time.time()
                texto = ENGINE.transcrever(d["audio"])
                log(f"Transcrito em {time.time() - t0:.1f}s: {len(texto)} caracteres")
                responder({"ok": True, "texto": texto})
            elif cmd == "sair":
                responder({"ok": True})
                break
            else:
                responder({"ok": False, "erro": f"pedido desconhecido: {cmd}"})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            msg = f"{type(e).__name__}: {e}"
            if "OutOfMemory" in msg:
                msg = ("A placa de video ficou sem memoria. Feche o Voice Studio e outros programas "
                       "pesados e tente de novo, ou use textos menores.")
            responder({"ok": False, "erro": msg})
    os._exit(0)


if __name__ == "__main__":
    main()
