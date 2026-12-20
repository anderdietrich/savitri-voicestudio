"""Tela de abertura (splash) do Savitri VoiceStudio.

Aparece assim que o programa e aberto, antes das bibliotecas pesadas carregarem.
O app.py manda o progresso pela entrada padrao, uma linha por vez:
    P <0-100> <mensagem>    avanca a barra e troca o texto
    FIM                     fecha a tela (a janela principal ja apareceu)
    ERRO <mensagem>         mostra o erro e espera o usuario fechar
Se a entrada fechar sem FIM (o app caiu), mostra um erro com o caminho dos logs.
So usa a biblioteca padrao (tkinter), para abrir rapido.
"""
import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path

AQUI = Path(__file__).resolve().parent
LOGS = Path(os.environ.get("ESTUDIO_DADOS", AQUI.parent / "dados")) / "logs"

BG, PAINEL, LINHA = "#0f1115", "#171a21", "#2a2f3a"
TXT, MUT, ACC, ACC_ESC, ERR = "#e8eaef", "#9aa1ae", "#f2a93b", "#c9621e", "#ff6b6b"


def _dpi():
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001
        pass


def _mistura(c1, c2, t):
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


class Abertura:
    def __init__(self):
        _dpi()
        self.fila = queue.Queue()
        self.alvo = 3.0       # onde a barra deve chegar
        self.valor = 0.0      # onde a barra esta desenhada
        self.brilho = 0.0     # posicao do brilho que corre na barra
        self.terminou = False
        self.erro = False

        r = self.root = tk.Tk()
        self.k = k = r.winfo_fpixels("1i") / 96.0
        self.W, self.H = int(520 * k), int(300 * k)
        r.overrideredirect(True)
        r.configure(bg=LINHA)
        r.title("Savitri VoiceStudio")
        try:
            r.iconbitmap(str(AQUI / "icone.ico"))
        except tk.TclError:
            pass
        x = (r.winfo_screenwidth() - self.W) // 2
        y = (r.winfo_screenheight() - self.H) // 2
        self.geo = f"{self.W}x{self.H}+{x}+{y}"
        r.geometry(self.geo)
        r.attributes("-topmost", True)

        c = self.c = tk.Canvas(r, width=self.W - 2, height=self.H - 2, bg=BG, highlightthickness=0, bd=0)
        c.place(x=1, y=1)
        self._desenhar_base()
        c.bind("<ButtonPress-1>", self._pegar)
        c.bind("<B1-Motion>", self._arrastar)

        r.after(10, self._barra_de_tarefas)
        threading.Thread(target=self._ler_entrada, daemon=True).start()
        r.after(16, self._quadro)

    # ---------------------------------------------------------------- desenho
    def _desenhar_base(self):
        c, k, W = self.c, self.k, self.W
        # logo: quadrado com degrade laranja e ondas de som
        x0, y0, s = int(36 * k), int(40 * k), int(52 * k)
        raio = 13 * k
        for i in range(s):  # uma linha por vez: degrade + cantos arredondados
            d = min(i + 0.5, s - i - 0.5)
            recuo = raio - (raio * raio - (raio - d) ** 2) ** 0.5 if d < raio else 0
            c.create_line(x0 + recuo, y0 + i, x0 + s - recuo, y0 + i, fill=_mistura(ACC, ACC_ESC, i / s))
        alturas = (12, 24, 34, 22, 14)
        meio = y0 + s / 2
        for i, h in enumerate(alturas):
            bx = x0 + (10 + i * 8) * k
            c.create_line(bx, meio - h * k / 2, bx, meio + h * k / 2, fill="#1a1206", width=int(4 * k),
                          capstyle="round")

        tx = x0 + s + int(18 * k)
        c.create_text(tx, y0 + 6 * k, anchor="nw", text="Savitri VoiceStudio", fill=TXT,
                      font=("Segoe UI Semibold", 19))
        c.create_text(tx, y0 + 36 * k, anchor="nw", text="Vozes em português do Brasil", fill=MUT,
                      font=("Segoe UI", 10))

        # barra
        self.bx0, self.bx1 = int(36 * k), W - int(36 * k)
        self.by = int(206 * k)
        self.bh = max(4, int(6 * k))
        c.create_line(self.bx0, self.by, self.bx1, self.by, fill=PAINEL, width=self.bh, capstyle="round")
        self.barra = c.create_line(self.bx0, self.by, self.bx0 + 1, self.by, fill=ACC, width=self.bh,
                                   capstyle="round")
        self.luz = c.create_line(0, self.by, 0, self.by, fill=_mistura(ACC, "#ffffff", 0.45), width=self.bh,
                                 capstyle="round", state="hidden")

        self.msg = c.create_text(self.bx0, self.by - 22 * k, anchor="sw", text="Abrindo...", fill=TXT,
                                 font=("Segoe UI", 10))
        self.pct = c.create_text(self.bx1, self.by - 22 * k, anchor="se", text="0%", fill=MUT,
                                 font=("Segoe UI", 10))
        self.rodape = c.create_text(self.bx0, self.H - 30 * k, anchor="sw",
                                    text="Chatterbox pt-BR  ·  Qwen3-TTS  ·  tudo roda no seu computador",
                                    fill="#5d6472", font=("Segoe UI", 9))

    def _barra_de_tarefas(self):
        """Janela sem borda nao aparece na barra de tarefas; este truque a coloca la."""
        if os.name != "nt":
            return
        try:
            import ctypes
            u = ctypes.windll.user32
            h = u.GetParent(self.root.winfo_id())
            estilo = u.GetWindowLongW(h, -20)
            u.SetWindowLongW(h, -20, (estilo & ~0x80) | 0x40000)  # tira TOOLWINDOW, poe APPWINDOW
            self.root.withdraw()

            def volta():
                self.root.deiconify()
                self.root.geometry(self.geo)
            self.root.after(10, volta)
        except Exception:  # noqa: BLE001
            pass

    def _pegar(self, e):
        self._dx, self._dy = e.x, e.y

    def _arrastar(self, e):
        self.root.geometry(f"+{self.root.winfo_x() + e.x - self._dx}+{self.root.winfo_y() + e.y - self._dy}")

    # ---------------------------------------------------------------- entrada
    def _ler_entrada(self):
        try:
            for bruta in sys.stdin.buffer:
                self.fila.put(bruta.decode("utf-8", "replace").strip())
        except Exception:  # noqa: BLE001
            pass
        self.fila.put(None)  # entrada fechou

    def _tratar(self, linha):
        if linha is None:
            if not self.terminou and not self.erro:
                self._mostrar_erro("O programa fechou antes de abrir a janela.")
            return
        if linha == "FIM":
            self.terminou = True
            self.alvo = 100
            return
        if linha.startswith("ERRO"):
            self._mostrar_erro(linha[4:].strip() or "Erro desconhecido.")
            return
        if linha.startswith("P "):
            partes = linha.split(" ", 2)
            try:
                self.alvo = max(self.alvo, min(99.0, float(partes[1])))
            except ValueError:
                pass
            if len(partes) > 2:
                self.c.itemconfigure(self.msg, text=partes[2])

    def _mostrar_erro(self, texto):
        self.erro = True
        c, k = self.c, self.k
        c.itemconfigure(self.barra, fill=ERR)
        c.itemconfigure(self.luz, state="hidden")
        c.itemconfigure(self.msg, text="Não foi possível abrir o Savitri VoiceStudio", fill=ERR)
        c.itemconfigure(self.pct, text="")
        c.itemconfigure(self.rodape, state="hidden")
        c.create_text(self.bx0, self.by + 16 * k, anchor="nw", width=self.bx1 - self.bx0, fill=MUT,
                      font=("Segoe UI", 9), text=f"{texto}\nDetalhes em: {LOGS}")
        self._botao("Fechar", self.bx1, self.root.destroy)
        self._botao("Abrir pasta de logs", self.bx1 - 90 * k, self._abrir_logs)
        self.root.attributes("-topmost", True)

    def _botao(self, texto, direita, acao):
        b = tk.Label(self.root, text=texto, bg="#1e222b", fg=TXT, font=("Segoe UI", 9), padx=12, pady=5,
                     cursor="hand2")
        b.bind("<Button-1>", lambda _e: acao())
        b.place(x=direita, y=self.H - 22 * self.k, anchor="se")

    def _abrir_logs(self):
        try:
            os.startfile(str(LOGS))  # noqa: S606
        except Exception:  # noqa: BLE001
            pass

    # ---------------------------------------------------------------- animacao
    def _quadro(self):
        try:
            while True:
                self._tratar(self.fila.get_nowait())
        except queue.Empty:
            pass
        if not self.erro:
            if not self.terminou and self.alvo < 99:
                self.alvo += 0.012  # anda um pouquinho mesmo esperando, para nao parecer travado
            self.valor += (self.alvo - self.valor) * (0.25 if self.terminou else 0.08)
            w = self.bx1 - self.bx0
            fim = self.bx0 + max(1.0, w * self.valor / 100)
            self.c.coords(self.barra, self.bx0, self.by, fim, self.by)
            self.c.itemconfigure(self.pct, text=f"{int(self.valor + 0.5)}%")
            self.brilho = (self.brilho + 6 * self.k) % (w + 120 * self.k)
            lx = self.bx0 + self.brilho - 60 * self.k
            a, b = max(self.bx0, lx), min(fim, lx + 60 * self.k)
            if b > a + 2:
                self.c.coords(self.luz, a, self.by, b, self.by)
                self.c.itemconfigure(self.luz, state="normal")
            else:
                self.c.itemconfigure(self.luz, state="hidden")
            if self.terminou and self.valor > 99.4:
                self._sumir(1.0)
                return
        self.root.after(16, self._quadro)

    def _sumir(self, alfa):
        if alfa <= 0.05:
            self.root.destroy()
            return
        try:
            self.root.attributes("-alpha", alfa)
        except tk.TclError:
            pass
        self.root.after(16, lambda: self._sumir(alfa - 0.08))

    def rodar(self):
        self.root.mainloop()


if __name__ == "__main__":
    Abertura().rodar()
