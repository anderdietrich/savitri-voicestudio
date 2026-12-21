# Savitri VoiceStudio - instalador grafico dos motores de voz
# Baixa o Python (uv), cria os 3 ambientes, baixa os modelos e cria os atalhos, mostrando o progresso numa janela.
# Rode sem console:  powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File configurar.ps1
# Opcoes: -Auto (comeca sem esperar o clique em "Instalar")
#         -Foto arquivo.png -Tela boas|prog|pronto|erro  (teste: desenha a janela fora da tela, salva e fecha)
param([switch]$Auto, [string]$Foto, [string]$Tela = "boas")

$ErrorActionPreference = "Stop"
$Base = Split-Path $PSScriptRoot -Parent
$Log  = Join-Path $Base "instalacao.log"
if ($Foto) { $Log = Join-Path $env:TEMP "savitri-instalador-teste.log" }
$Torch = "https://download.pytorch.org/whl/cu126"
$env:HF_HOME = Join-Path $Base "cache-modelos"
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$env:HF_HUB_DISABLE_SYMLINKS_WARNING = "1"
$env:UV_NO_PROGRESS = "1"

Add-Type -AssemblyName System.Windows.Forms, System.Drawing
Add-Type -ReferencedAssemblies System.Windows.Forms, System.Drawing -TypeDefinition @'
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;

public class Executor {
    Process p;
    readonly ConcurrentQueue<string> fila = new ConcurrentQueue<string>();
    public bool Rodando { get { return p != null && !p.HasExited; } }
    public int Codigo { get { return p == null ? 0 : p.ExitCode; } }
    public void Iniciar(string exe, string args, string pasta) {
        var si = new ProcessStartInfo(exe, args);
        si.UseShellExecute = false; si.CreateNoWindow = true;
        si.RedirectStandardOutput = true; si.RedirectStandardError = true;
        si.StandardOutputEncoding = Encoding.UTF8; si.StandardErrorEncoding = Encoding.UTF8;
        if (!string.IsNullOrEmpty(pasta)) si.WorkingDirectory = pasta;
        p = new Process(); p.StartInfo = si;
        p.OutputDataReceived += (s, e) => { if (e.Data != null) fila.Enqueue(e.Data); };
        p.ErrorDataReceived += (s, e) => { if (e.Data != null) fila.Enqueue(e.Data); };
        p.Start(); p.BeginOutputReadLine(); p.BeginErrorReadLine();
    }
    public void Esperar() { if (p != null) p.WaitForExit(); }
    public string[] Ler() { var l = new List<string>(); string s; while (fila.TryDequeue(out s)) l.Add(s); return l.ToArray(); }
    public void Parar() {
        if (p == null || p.HasExited) return;
        try { var k = Process.Start(new ProcessStartInfo("taskkill", "/T /F /PID " + p.Id) { CreateNoWindow = true, UseShellExecute = false }); k.WaitForExit(5000); } catch { }
    }
    public static long Tamanho(string pasta) {
        long t = 0;
        try { foreach (var f in new DirectoryInfo(pasta).GetFiles("*", SearchOption.AllDirectories)) { try { t += f.Length; } catch { } } } catch { }
        return t;
    }
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
    [DllImport("dwmapi.dll")] public static extern int DwmSetWindowAttribute(IntPtr h, int a, ref int v, int s);
    public static void Escurecer(IntPtr h) { int v = 1; if (DwmSetWindowAttribute(h, 20, ref v, 4) != 0) DwmSetWindowAttribute(h, 19, ref v, 4); }
}

public class Barra : System.Windows.Forms.Control {
    public double Valor; public System.Drawing.Color Cor = System.Drawing.Color.FromArgb(184, 162, 214);
    public Barra() { DoubleBuffered = true; }
    protected override void OnPaint(System.Windows.Forms.PaintEventArgs e) {
        var g = e.Graphics; g.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
        int r = Height;
        using (var f = new System.Drawing.SolidBrush(System.Drawing.Color.FromArgb(52, 47, 56))) Pilula(g, f, 0, Width);
        int w = (int)(Width * Math.Max(0, Math.Min(1, Valor)));
        if (w > 0) using (var f = new System.Drawing.SolidBrush(Cor)) Pilula(g, f, 0, Math.Max(w, r));
    }
    void Pilula(System.Drawing.Graphics g, System.Drawing.Brush b, int x, int w) {
        int r = Height;
        using (var gp = new System.Drawing.Drawing2D.GraphicsPath()) {
            gp.AddArc(x, 0, r, r - 1, 90, 180); gp.AddArc(x + w - r, 0, r, r - 1, 270, 180); gp.CloseFigure();
            g.FillPath(b, gp);
        }
    }
}
'@

[Executor]::SetProcessDPIAware() | Out-Null
[System.Windows.Forms.Application]::EnableVisualStyles()

# ------------------------------------------------------------------ cores e medidas
$C = @{
    Fundo = [Drawing.Color]::FromArgb(28, 25, 30); Cartao = [Drawing.Color]::FromArgb(37, 33, 40)
    Linha = [Drawing.Color]::FromArgb(61, 55, 64); Texto = [Drawing.Color]::FromArgb(236, 232, 239)
    Mut = [Drawing.Color]::FromArgb(165, 158, 170); Mut2 = [Drawing.Color]::FromArgb(123, 116, 128)
    Acc = [Drawing.Color]::FromArgb(184, 162, 214); Ok = [Drawing.Color]::FromArgb(95, 208, 160)
    Err = [Drawing.Color]::FromArgb(255, 123, 123); Pilula = [Drawing.Color]::FromArgb(236, 232, 234)
}
$g0 = [Drawing.Graphics]::FromHwnd([IntPtr]::Zero); $K = $g0.DpiX / 96.0; $g0.Dispose()
function S([double]$n) { [int]($n * $K) }
function Fonte([double]$pt, [string]$estilo = "Regular", [string]$nome = "Segoe UI") { New-Object Drawing.Font($nome, $pt, [Drawing.FontStyle]$estilo) }

function Rotulo($texto, $x, $y, $w, $h, $fonte, $cor) {
    $l = New-Object Windows.Forms.Label
    $l.Text = $texto; $l.Location = New-Object Drawing.Point((S $x), (S $y)); $l.Size = New-Object Drawing.Size((S $w), (S $h))
    $l.Font = $fonte; $l.ForeColor = $cor; $l.BackColor = [Drawing.Color]::Transparent; $l.AutoEllipsis = $true
    $l
}
function Botao($texto, $x, $y, $w, $primario) {
    $b = New-Object Windows.Forms.Button
    $b.Text = $texto; $b.Location = New-Object Drawing.Point((S $x), (S $y)); $b.Size = New-Object Drawing.Size((S $w), (S 36))
    $b.FlatStyle = "Flat"; $b.Font = Fonte 10 "Bold"; $b.Cursor = "Hand"
    if ($primario) { $b.BackColor = $C.Pilula; $b.ForeColor = [Drawing.Color]::FromArgb(25, 22, 27); $b.FlatAppearance.BorderSize = 0 }
    else { $b.BackColor = [Drawing.Color]::FromArgb(41, 37, 45); $b.ForeColor = $C.Texto; $b.FlatAppearance.BorderColor = $C.Linha }
    $b
}

# ------------------------------------------------------------------ janela
$F = New-Object Windows.Forms.Form
$F.Text = "Instalador do Savitri VoiceStudio"
$F.ClientSize = New-Object Drawing.Size((S 720), (S 560))
$F.StartPosition = "CenterScreen"; $F.FormBorderStyle = "FixedSingle"; $F.MaximizeBox = $false
$F.BackColor = $C.Fundo; $F.ForeColor = $C.Texto; $F.Font = Fonte 10
$ico = Join-Path $Base "estudio\icone.ico"
if (Test-Path $ico) { $F.Icon = New-Object Drawing.Icon($ico) }
$F.Add_HandleCreated({ [Executor]::Escurecer($F.Handle) })

$logo = New-Object Windows.Forms.PictureBox
$logo.Location = New-Object Drawing.Point((S 32), (S 30)); $logo.Size = New-Object Drawing.Size((S 48), (S 48)); $logo.SizeMode = "Zoom"
# logo desenhado (o mesmo da tela de abertura): quadrado laranja com ondas de som
$lado = S 48
$img = New-Object Drawing.Bitmap($lado, $lado)
$gl = [Drawing.Graphics]::FromImage($img); $gl.SmoothingMode = "AntiAlias"
$r = [int]($lado * 0.28); $gp = New-Object Drawing.Drawing2D.GraphicsPath
$gp.AddArc(0, 0, $r, $r, 180, 90); $gp.AddArc($lado - $r - 1, 0, $r, $r, 270, 90)
$gp.AddArc($lado - $r - 1, $lado - $r - 1, $r, $r, 0, 90); $gp.AddArc(0, $lado - $r - 1, $r, $r, 90, 90); $gp.CloseFigure()
$gl.FillPath((New-Object Drawing.Drawing2D.LinearGradientBrush((New-Object Drawing.Point(0, 0)), (New-Object Drawing.Point($lado, $lado)),
    [Drawing.Color]::FromArgb(242, 169, 59), [Drawing.Color]::FromArgb(201, 98, 30))), $gp)
$caneta = New-Object Drawing.Pen([Drawing.Color]::FromArgb(42, 22, 6), [single]($lado * 0.075))
$caneta.StartCap = "Round"; $caneta.EndCap = "Round"
$alturas = @(0.19, 0.38, 0.56, 0.31, 0.13); $meio = $lado / 2
for ($i = 0; $i -lt 5; $i++) {
    $x = $lado * (0.25 + 0.125 * $i); $h = $lado * $alturas[$i] / 2
    $gl.DrawLine($caneta, [single]$x, [single]($meio - $h), [single]$x, [single]($meio + $h))
}
$gl.Dispose(); $logo.Image = $img
$F.Controls.Add($logo)
$titulo = Rotulo "Instalar o Savitri VoiceStudio" 96 28 580 32 (Fonte 17 "Bold") $C.Texto
$sub = Rotulo "Estúdio de vozes em português do Brasil · Chatterbox pt-BR e Qwen3-TTS" 97 62 580 22 (Fonte 9.5) $C.Mut
$F.Controls.AddRange(@($titulo, $sub))

# --- tela de boas-vindas
$boas = New-Object Windows.Forms.Panel
$boas.Location = New-Object Drawing.Point((S 32), (S 108)); $boas.Size = New-Object Drawing.Size((S 656), (S 360)); $boas.BackColor = $C.Fundo
$livreGB = 0
try { $livreGB = [math]::Round((Get-PSDrive ($Base.Substring(0, 1))).Free / 1GB, 1) } catch {}
$itens = @(
    @("O que vai acontecer", "O instalador baixa o Python, os dois motores de voz e os modelos de inteligência artificial. Tudo fica nesta pasta, no seu computador."),
    @("Tempo e espaço", "Leva de 30 a 60 minutos na primeira vez, conforme a internet. Precisa de cerca de 17 GB livres (você tem $livreGB GB livres)."),
    @("Placa de vídeo", "Com placa NVIDIA o áudio sai bem mais rápido. Sem ela, funciona pelo processador, mais devagar."),
    @("Pode usar o computador", "Deixe esta janela aberta. Se a internet cair, clique em Tentar de novo: o que já foi baixado é aproveitado.")
)
$yy = 0
foreach ($it in $itens) {
    $boas.Controls.Add((Rotulo $it[0] 0 $yy 656 22 (Fonte 10.5 "Bold") $C.Texto))
    $boas.Controls.Add((Rotulo $it[1] 0 ($yy + 23) 656 42 (Fonte 9.5) $C.Mut))
    $yy += 82
}
$pasta = Rotulo "Pasta: $Base" 0 ($yy + 4) 656 20 (Fonte 9) $C.Mut2
$boas.Controls.Add($pasta)
$F.Controls.Add($boas)

# --- tela de progresso
$prog = New-Object Windows.Forms.Panel
$prog.Location = $boas.Location; $prog.Size = $boas.Size; $prog.BackColor = $C.Fundo; $prog.Visible = $false
$F.Controls.Add($prog)
$FASES = @("Preparar ferramentas", "Motor Qwen3-TTS", "Motor Chatterbox pt-BR", "Estúdio e atalhos")
$faseUI = @()
for ($i = 0; $i -lt $FASES.Count; $i++) {
    $y = $i * 54
    $marca = Rotulo "○" 0 ($y + 2) 26 26 (Fonte 13) $C.Mut2
    $nome = Rotulo $FASES[$i] 32 $y 400 22 (Fonte 10.5 "Bold") $C.Mut
    $det = Rotulo "Aguardando" 32 ($y + 22) 520 20 (Fonte 9) $C.Mut2
    $pct = Rotulo "" 560 $y 96 22 (Fonte 9.5) $C.Mut; $pct.TextAlign = "TopRight"
    $prog.Controls.AddRange(@($marca, $nome, $det, $pct))
    $faseUI += , @{ Marca = $marca; Nome = $nome; Det = $det; Pct = $pct }
}
$barra = New-Object Barra
$barra.Location = New-Object Drawing.Point(0, (S 236)); $barra.Size = New-Object Drawing.Size((S 656), (S 8))
$prog.Controls.Add($barra)
$status = Rotulo "" 0 252 520 22 (Fonte 9.5) $C.Texto
$tempo = Rotulo "" 520 252 136 22 (Fonte 9.5) $C.Mut; $tempo.TextAlign = "TopRight"
$linha = Rotulo "" 0 276 656 20 (Fonte 8.5 "Regular" "Consolas") $C.Mut2
$prog.Controls.AddRange(@($status, $tempo, $linha))
$caixa = New-Object Windows.Forms.TextBox
$caixa.Multiline = $true; $caixa.ReadOnly = $true; $caixa.ScrollBars = "Vertical"; $caixa.WordWrap = $false
$caixa.Location = New-Object Drawing.Point(0, (S 304)); $caixa.Size = New-Object Drawing.Size((S 656), (S 56))
$caixa.BackColor = [Drawing.Color]::FromArgb(22, 20, 24); $caixa.ForeColor = $C.Mut; $caixa.BorderStyle = "FixedSingle"
$caixa.Font = Fonte 8.5 "Regular" "Consolas"; $caixa.Visible = $false
$prog.Controls.Add($caixa)

# --- rodape
$sep = New-Object Windows.Forms.Panel
$sep.Location = New-Object Drawing.Point(0, (S 486)); $sep.Size = New-Object Drawing.Size((S 720), 1); $sep.BackColor = $C.Linha
$F.Controls.Add($sep)
$lnkDet = New-Object Windows.Forms.LinkLabel
$lnkDet.Text = "Mostrar detalhes"; $lnkDet.Location = New-Object Drawing.Point((S 32), (S 513)); $lnkDet.AutoSize = $true
$lnkDet.LinkColor = $C.Mut; $lnkDet.ActiveLinkColor = $C.Texto; $lnkDet.LinkBehavior = "HoverUnderline"; $lnkDet.Visible = $false
$F.Controls.Add($lnkDet)
$chkAbrir = New-Object Windows.Forms.CheckBox
$chkAbrir.Text = "Abrir o Savitri VoiceStudio agora"; $chkAbrir.Checked = $true; $chkAbrir.AutoSize = $true
$chkAbrir.Location = New-Object Drawing.Point((S 32), (S 511)); $chkAbrir.ForeColor = $C.Texto; $chkAbrir.Visible = $false
$F.Controls.Add($chkAbrir)
$btnSec = Botao "Cancelar" 432 504 120 $false
$btnPri = Botao "Instalar" 568 504 120 $true
$F.Controls.AddRange(@($btnSec, $btnPri))
$F.AcceptButton = $btnPri

# ------------------------------------------------------------------ etapas
$UV = $null
function Achar-UV {
    $c = Get-Command uv -ErrorAction SilentlyContinue
    if ($c) { return $c.Source }
    foreach ($p in @((Join-Path $HOME ".local\bin\uv.exe"), (Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Links\uv.exe"))) { if (Test-Path $p) { return $p } }
    $null
}
$Q = Join-Path $Base "qwen3"; $QPY = Join-Path $Q ".venv\Scripts\python.exe"
$CB = Join-Path $Base "chatterbox-ptbr"; $CPY = Join-Path $CB ".venv\Scripts\python.exe"; $App = Join-Path $CB "app"
$E = Join-Path $Base "estudio"; $EPY = Join-Path $E ".venv\Scripts\python.exe"
$HUB = Join-Path $env:HF_HOME "hub"
$env:CB_APP_DIR = $App

function Q([string]$s) { if ($s -match '[\s"]') { '"' + ($s -replace '"', '\"') + '"' } else { $s } }
function Cmd($exe, [string[]]$a) { @{ Exe = $exe; Args = (($a | ForEach-Object { Q $_ }) -join " ") } }
function Py-Linha($py, $codigo) {
    $ErrorActionPreference = "Continue"  # avisos do Python no stderr nao sao erro
    $saida = & $py -c $codigo 2>$null
    if ($saida) { ("" + ($saida | Select-Object -Last 1)).Trim() }
}
function Torch-Cuda($py) {
    $tv = Py-Linha $py "import torch;print(torch.__version__.split('+')[0])"
    $av = Py-Linha $py "import torchaudio;print(torchaudio.__version__.split('+')[0])"
    if (-not $tv -or -not $av) { throw "Não consegui ler a versão do torch." }
    Cmd $UV @("pip", "install", "--python", $py, "--reinstall", "--no-deps", "torch==$tv", "torchaudio==$av", "--index-url", $Torch)
}
$codPlaca = "import torch;ok=torch.cuda.is_available();print('Placa: '+torch.cuda.get_device_name(0) if ok else 'Sem placa NVIDIA: vai usar o processador')"

# Fase, nome, peso (tempo relativo), acao (devolve o comando a rodar ou $null), [pasta, GB esperados] para downloads
$ETAPAS = @(
    @{ F = 0; N = "Instalando o uv (gerenciador de Python)"; P = 2; A = { $script:UV = Achar-UV; if ($script:UV) { $null } else {
        Cmd "powershell" @("-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", "irm https://astral.sh/uv/install.ps1 | iex") } } },
    @{ F = 0; N = "Conferindo o uv"; P = 0.2; A = { $script:UV = Achar-UV; if (-not $script:UV) { throw "Não encontrei o uv depois de instalar." }; $null } },
    @{ F = 1; N = "Criando o ambiente Python 3.12"; P = 2; A = { Cmd $UV @("venv", "--python", "3.12", "--allow-existing", (Join-Path $Q ".venv")) } },
    @{ F = 1; N = "Baixando o PyTorch para placa NVIDIA (~2,5 GB)"; P = 12; A = { Cmd $UV @("pip", "install", "--python", $QPY, "torch", "torchaudio", "--index-url", $Torch) } },
    @{ F = 1; N = "Instalando o qwen-tts"; P = 6; A = { Cmd $UV @("pip", "install", "--python", $QPY, "qwen-tts", "gradio", "soundfile", "huggingface_hub") } },
    @{ F = 1; N = "Ajustando o PyTorch para a placa de vídeo"; P = 6; A = { Torch-Cuda $QPY } },
    @{ F = 1; N = "Verificando a placa de vídeo"; P = 1; A = { Cmd $QPY @("-c", $codPlaca) } },
    @{ F = 1; N = "Baixando o modelo Qwen3-TTS 0.6B (~2,4 GB)"; P = 14; D = "models--Qwen--Qwen3-TTS-12Hz-0.6B-Base"; GB = 2.4
       A = { Cmd $QPY @("-c", "from huggingface_hub import snapshot_download as d; print(d('Qwen/Qwen3-TTS-12Hz-0.6B-Base'))") } },
    @{ F = 1; N = "Baixando o modelo de transcrição Whisper (~1,6 GB)"; P = 9; D = "models--openai--whisper-large-v3-turbo"; GB = 1.6
       A = { Cmd $QPY @("-c", "from huggingface_hub import snapshot_download as d; print(d('openai/whisper-large-v3-turbo', allow_patterns=['*.json','*.safetensors','*.txt']))") } },
    @{ F = 2; N = "Criando o ambiente Python 3.11"; P = 2; A = { New-Item -ItemType Directory -Force $CB | Out-Null; Cmd $UV @("venv", "--python", "3.11", "--allow-existing", (Join-Path $CB ".venv")) } },
    @{ F = 2; N = "Baixando o PyTorch 2.8 para placa NVIDIA (~2,5 GB)"; P = 12; A = { Cmd $UV @("pip", "install", "--python", $CPY, "torch==2.8.0", "torchaudio==2.8.0", "--index-url", $Torch) } },
    @{ F = 2; N = "Instalando o huggingface_hub"; P = 1; A = { Cmd $UV @("pip", "install", "--python", $CPY, "huggingface_hub") } },
    @{ F = 2; N = "Baixando o app oficial pt-BR da Resemble AI"; P = 2
       A = { Cmd $CPY @("-c", "import os;from huggingface_hub import snapshot_download as d;print(d('ResembleAI/Chatterbox-Multilingual-TTS-pt-br',repo_type='space',local_dir=os.environ['CB_APP_DIR']))") } },
    @{ F = 2; N = "Instalando as dependências do Chatterbox"; P = 8; A = {
        $req = Get-Content (Join-Path $App "requirements.txt") | Where-Object { $_ -notmatch '^\s*(--extra-index-url|torch==|torchaudio==)' }
        $req = $req | ForEach-Object { if ($_.Trim() -eq "gradio") { "gradio[mcp]" } else { $_ } }
        $req += "spaces"
        $req += "setuptools<81"  # o librosa antigo do Chatterbox ainda usa o pkg_resources
        $req | Set-Content (Join-Path $CB "requisitos-local.txt") -Encoding ascii
        Cmd $UV @("pip", "install", "--python", $CPY, "-r", (Join-Path $CB "requisitos-local.txt")) } },
    @{ F = 2; N = "Ajustando o PyTorch para a placa de vídeo"; P = 6; A = { Torch-Cuda $CPY } },
    @{ F = 2; N = "Verificando a placa de vídeo"; P = 1; A = { Cmd $CPY @("-c", $codPlaca) } },
    @{ F = 2; N = "Baixando o modelo Chatterbox pt-BR (~3 GB)"; P = 16; D = "models--ResembleAI--Chatterbox-Multilingual-pt-br"; GB = 3.0
       A = { Cmd $CPY @("-c", "from huggingface_hub import hf_hub_download as h;[print(h('ResembleAI/chatterbox',f)) for f in ('ve.pt','grapheme_mtl_merged_expanded_v1.json','conds.pt')];[print(h('ResembleAI/Chatterbox-Multilingual-pt-br',f)) for f in ('t3_pt_br.safetensors','s3gen_v3.pt')]") } },
    @{ F = 3; N = "Criando o ambiente do estúdio"; P = 1; A = { Cmd $UV @("venv", "--python", "3.12", "--allow-existing", (Join-Path $E ".venv")) } },
    @{ F = 3; N = "Instalando a interface"; P = 3; A = { Cmd $UV @("pip", "install", "--python", $EPY, "pywebview", "imageio-ffmpeg", "soundfile", "numpy") } },
    @{ F = 3; N = "Criando os atalhos"; P = 0.3; A = { Criar-Atalhos; $null } }
)
if ($Tela -eq "simular") {
    # teste da logica com etapas rapidas, sem baixar nada (a janela fica fora da tela)
    $py = Join-Path $E ".venv\Scripts\python.exe"
    $ETAPAS = @(
        @{ F = 0; N = "Etapa sem comando"; P = 1; A = { $null } },
        @{ F = 1; N = "Saida com acentos"; P = 2; A = { Cmd $py @("-c", "import time;[print('linha ação',i,flush=True) or time.sleep(0.2) for i in range(5)]") } },
        @{ F = 2; N = "Versao do torch falsa"; P = 1; A = { $v = Py-Linha $py "import sys;print(sys.version.split()[0])"; Cmd $py @("-c", "print('python $v')") } },
        @{ F = 3; N = "Erro proposital"; P = 1; A = { Cmd $py @("-c", "import sys;print('vai falhar');sys.exit(3)") } }
    )
}
$PESO = ($ETAPAS | ForEach-Object { $_.P } | Measure-Object -Sum).Sum

function Criar-Atalhos {
    $alvo = Join-Path $E ".venv\Scripts\pythonw.exe"
    $sh = New-Object -ComObject WScript.Shell
    foreach ($pasta in @([Environment]::GetFolderPath("Desktop"), [Environment]::GetFolderPath("Programs"))) {
        $lnk = $sh.CreateShortcut((Join-Path $pasta "Savitri VoiceStudio.lnk"))
        $lnk.TargetPath = $alvo
        $lnk.Arguments = '"' + (Join-Path $E "app.py") + '"'
        $lnk.WorkingDirectory = $E
        $lnk.IconLocation = (Join-Path $E "icone.ico") + ",0"
        $lnk.Description = "Savitri VoiceStudio - vozes em português do Brasil"
        $lnk.Save()
    }
}

# ------------------------------------------------------------------ motor da instalacao
$EX = New-Object Executor
$S = @{ I = -1; Feito = 0.0; Inicio = $null; InicioEtapa = $null; Estado = "espera"; Detalhe = $false; Giro = 0 }
$GIRO = @("◐", "◓", "◑", "◒")

function Gravar-Log([string]$t) { Add-Content -Path $Log -Value $t -Encoding UTF8 }
function Mostrar-Linha([string]$t) {
    $t = ($t -split "`r")[-1].Trim()
    if (-not $t) { return }
    $linha.Text = $t
    if ($caixa.Visible) { $caixa.AppendText($t + "`r`n") }
}

function Pintar-Fases {
    for ($i = 0; $i -lt $FASES.Count; $i++) {
        $ui = $faseUI[$i]; $minhas = @($ETAPAS | Where-Object { $_.F -eq $i })
        $idx = [array]::IndexOf($ETAPAS, $minhas[0]); $fim = $idx + $minhas.Count - 1
        if ($S.I -gt $fim -or $S.Estado -eq "pronto") {
            $ui.Marca.Text = "✓"; $ui.Marca.ForeColor = $C.Ok; $ui.Nome.ForeColor = $C.Texto; $ui.Det.Text = "Concluído"; $ui.Pct.Text = ""
        } elseif ($S.I -ge $idx) {
            $ui.Nome.ForeColor = $C.Texto
            if ($S.Estado -eq "erro") { $ui.Marca.Text = "✕"; $ui.Marca.ForeColor = $C.Err; $ui.Det.ForeColor = $C.Err }
            else { $ui.Marca.Text = $GIRO[$S.Giro % 4]; $ui.Marca.ForeColor = $C.Acc; $ui.Det.ForeColor = $C.Mut }
            $ui.Det.Text = "Etapa $($S.I - $idx + 1) de $($minhas.Count): $($ETAPAS[$S.I].N)"
        } else {
            $ui.Marca.Text = "○"; $ui.Marca.ForeColor = $C.Mut2; $ui.Nome.ForeColor = $C.Mut; $ui.Det.Text = "Aguardando"; $ui.Pct.Text = ""
        }
    }
}

function Progresso-Etapa {
    # quanto da etapa atual ja foi feito (0 a 0.95): downloads pelo tamanho da pasta, o resto pelo tempo
    $e = $ETAPAS[$S.I]
    if ($e.D) {
        $gb = [Executor]::Tamanho((Join-Path $HUB $e.D)) / 1GB
        if ($null -eq $e.BaseGB) { $e.BaseGB = $gb }  # o que ja existia antes (download retomado)
        $alvo = [math]::Max(0.1, $e.GB - $e.BaseGB)
        $faseUI[$e.F].Pct.Text = "{0:N1} de {1:N1} GB" -f [math]::Min($gb, $e.GB), $e.GB
        return [math]::Min(0.97, ($gb - $e.BaseGB) / $alvo)
    }
    $seg = ((Get-Date) - $S.InicioEtapa).TotalSeconds
    1 - [math]::Exp(-$seg / (25 * $e.P))
}

function Proxima-Etapa {
    while ($true) {
        if ($S.I -ge 0) { $S.Feito += $ETAPAS[$S.I].P }
        $S.I++
        if ($S.I -ge $ETAPAS.Count) { Terminar; return }
        $e = $ETAPAS[$S.I]
        $S.InicioEtapa = Get-Date
        $status.Text = $e.N + "..."
        Pintar-Fases; [Windows.Forms.Application]::DoEvents()
        Gravar-Log "`r`n=== $($e.N) ==="
        try { $cmd = & $e.A } catch { Falhar $_.Exception.Message; return }
        if ($null -eq $cmd) { Gravar-Log "(ok)"; continue }
        Gravar-Log ("> " + $cmd.Exe + " " + $cmd.Args)
        try { $EX.Iniciar($cmd.Exe, $cmd.Args, $Base) } catch { Falhar ("Não consegui iniciar: " + $_.Exception.Message); return }
        return
    }
}

function Falhar([string]$msg) {
    $S.Estado = "erro"; $relogio.Stop()
    Gravar-Log "ERRO: $msg"
    $titulo.Text = "A instalação parou"
    $sub.Text = "Veja o motivo abaixo. Clique em Tentar de novo: o que já foi feito é aproveitado."
    $status.Text = "Erro em: " + $ETAPAS[$S.I].N; $status.ForeColor = $C.Err
    $linha.Text = $msg
    $barra.Cor = $C.Err; $barra.Invalidate()
    Pintar-Fases
    $btnPri.Text = "Tentar de novo"; $btnPri.Enabled = $true
    $btnSec.Text = "Abrir log"
    if (-not $caixa.Visible) { Alternar-Detalhes }
}

function Terminar {
    $S.Estado = "pronto"; $relogio.Stop()
    Gravar-Log "Instalacao concluida em $(Get-Date)"
    $barra.Valor = 1; $barra.Cor = $C.Ok; $barra.Invalidate()
    Pintar-Fases
    $titulo.Text = "Pronto! O Savitri VoiceStudio está instalado."
    $sub.Text = "Os atalhos estão na área de trabalho e no menu Iniciar."
    $status.Text = "Tudo certo!"; $status.ForeColor = $C.Texto
    $linha.Text = "Dica: feche o Voice Studio original antes de usar, para liberar a placa de vídeo."
    $lnkDet.Visible = $false; $chkAbrir.Visible = $true
    $btnSec.Visible = $false; $btnPri.Text = "Concluir"; $btnPri.Enabled = $true
}

function Comecar {
    $boas.Visible = $false; $prog.Visible = $true; $lnkDet.Visible = $true
    $titulo.Text = "Instalando o Savitri VoiceStudio"
    $sub.Text = "Pode levar de 30 a 60 minutos. Deixe esta janela aberta."
    $btnPri.Enabled = $false; $btnPri.Text = "Instalando..."; $btnSec.Text = "Cancelar"
    $status.ForeColor = $C.Texto; $barra.Cor = $C.Acc
    if (-not $S.Inicio) { $S.Inicio = Get-Date; "Instalacao iniciada em $(Get-Date) - pasta $Base" | Out-File $Log -Encoding utf8 }
    $S.Estado = "rodando"
    if ($S.I -ge 0) { $S.I-- ; if ($S.I -ge 0) { $S.Feito -= $ETAPAS[$S.I].P } }  # repete a etapa que falhou
    $relogio.Start()
    Proxima-Etapa
}

function Alternar-Detalhes {
    $caixa.Visible = -not $caixa.Visible
    $lnkDet.Text = if ($caixa.Visible) { "Ocultar detalhes" } else { "Mostrar detalhes" }
    if ($caixa.Visible) {
        try { $caixa.Text = ((Get-Content $Log -Tail 200 -Encoding UTF8) -join "`r`n") + "`r`n"; $caixa.SelectionStart = $caixa.Text.Length; $caixa.ScrollToCaret() } catch {}
    }
}

$relogio = New-Object Windows.Forms.Timer
$relogio.Interval = 250
$relogio.Add_Tick({
    if ($S.Estado -ne "rodando") { return }
    $S.Giro++
    foreach ($l in $EX.Ler()) { Gravar-Log $l; Mostrar-Linha $l }
    $dt = (Get-Date) - $S.Inicio
    $tempo.Text = "{0:00}:{1:00} decorridos" -f [math]::Floor($dt.TotalMinutes), $dt.Seconds
    if ($S.I -ge 0 -and $S.I -lt $ETAPAS.Count) {
        if (-not $EX.Rodando) {
            $EX.Esperar()
            foreach ($l in $EX.Ler()) { Gravar-Log $l; Mostrar-Linha $l }
            if ($EX.Codigo -ne 0) { Falhar "O comando terminou com erro (código $($EX.Codigo)). Veja os detalhes abaixo."; return }
            Proxima-Etapa
            if ($S.Estado -ne "rodando") { return }
        }
        $parcial = Progresso-Etapa
        $barra.Valor = ($S.Feito + $ETAPAS[$S.I].P * $parcial) / $PESO; $barra.Invalidate()
        Pintar-Fases
    }
})

# ------------------------------------------------------------------ botoes
$btnPri.Add_Click({
    switch ($S.Estado) {
        "pronto" {
            if ($chkAbrir.Checked) { Start-Process (Join-Path $E ".venv\Scripts\pythonw.exe") -ArgumentList ('"' + (Join-Path $E "app.py") + '"') -WorkingDirectory $E }
            $F.Close()
        }
        default { Comecar }
    }
})
$btnSec.Add_Click({
    if ($S.Estado -eq "erro") { Start-Process notepad.exe $Log; return }
    $F.Close()
})
$lnkDet.Add_LinkClicked({ Alternar-Detalhes })
$F.Add_FormClosing({
    param($s, $e)
    if ($S.Estado -eq "rodando") {
        $r = [Windows.Forms.MessageBox]::Show($F, "Cancelar a instalação? Você pode continuar depois: o que já foi baixado é aproveitado.",
            "Savitri VoiceStudio", "YesNo", "Question")
        if ($r -ne "Yes") { $e.Cancel = $true; return }
        $relogio.Stop(); $EX.Parar(); Gravar-Log "Cancelado pelo usuario em $(Get-Date)"
    }
})
if ($Foto -and $Tela -eq "simular") {
    $F.StartPosition = "Manual"; $F.Location = New-Object Drawing.Point(-30000, -30000); $F.ShowInTaskbar = $false
    $fimTeste = New-Object Windows.Forms.Timer; $fimTeste.Interval = 300
    $fimTeste.Add_Tick({
        if ($S.Estado -in "erro", "pronto") {
            $fimTeste.Stop()
            $bmp = New-Object Drawing.Bitmap($F.Width, $F.Height)
            $F.DrawToBitmap($bmp, (New-Object Drawing.Rectangle(0, 0, $F.Width, $F.Height)))
            $bmp.Save($Foto, [Drawing.Imaging.ImageFormat]::Png)
            Gravar-Log "RESULTADO: $($S.Estado) na etapa $($S.I) - barra $([math]::Round($barra.Valor,2))"
            $S.Estado = "fim"; $F.Close()
        }
    })
    $F.Add_Shown({ Comecar; $fimTeste.Start() })
    [Windows.Forms.Application]::Run($F)
    return
}
if ($Foto) {
    $F.StartPosition = "Manual"; $F.Location = New-Object Drawing.Point(-30000, -30000); $F.ShowInTaskbar = $false
    $F.Add_Shown({
        if ($Tela -ne "boas") {
            $boas.Visible = $false; $prog.Visible = $true; $lnkDet.Visible = $true; $S.Inicio = (Get-Date).AddMinutes(-12)
            $S.I = 9; $S.Feito = (($ETAPAS[0..8] | ForEach-Object { $_.P }) | Measure-Object -Sum).Sum; $S.InicioEtapa = (Get-Date).AddSeconds(-90)
            $S.Estado = "rodando"; $titulo.Text = "Instalando o Savitri VoiceStudio"; $sub.Text = "Pode levar de 30 a 60 minutos. Deixe esta janela aberta."
            $btnPri.Enabled = $false; $btnPri.Text = "Instalando..."
            $status.Text = $ETAPAS[9].N + "..."; $linha.Text = "Downloading torch (2.4GiB)"; $tempo.Text = "12:04 decorridos"
            $barra.Valor = ($S.Feito + $ETAPAS[9].P * 0.4) / $PESO; Pintar-Fases
            if ($Tela -eq "erro") { $S.I = 15; Falhar "O comando terminou com erro (código 1). Veja os detalhes abaixo." }
            if ($Tela -eq "pronto") { $S.I = $ETAPAS.Count; Terminar }
        }
        [Windows.Forms.Application]::DoEvents()
        $bmp = New-Object Drawing.Bitmap($F.Width, $F.Height)
        $F.DrawToBitmap($bmp, (New-Object Drawing.Rectangle(0, 0, $F.Width, $F.Height)))
        $bmp.Save($Foto, [Drawing.Imaging.ImageFormat]::Png)
        $S.Estado = "fim"; $F.Close()
    })
    [Windows.Forms.Application]::Run($F)
    return
}

$F.Add_Shown({
    $F.Activate()
    $admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    if ($admin) {
        [Windows.Forms.MessageBox]::Show($F, "Feche e abra o instalador sem 'Executar como administrador'. O uv (gerenciador de Python) não instala em modo administrador.",
            "Savitri VoiceStudio", "OK", "Warning") | Out-Null
    }
    if ($livreGB -gt 0 -and $livreGB -lt 17) {
        [Windows.Forms.MessageBox]::Show($F, "Há só $livreGB GB livres no disco. A instalação precisa de cerca de 17 GB.", "Savitri VoiceStudio", "OK", "Warning") | Out-Null
    }
    if ($Auto) { Comecar }
})

[Windows.Forms.Application]::Run($F)
