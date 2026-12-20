# Savitri VoiceStudio - instalador
# Instala o estudio, o Qwen3-TTS e o Chatterbox pt-BR, cada um no seu proprio ambiente.
# Nao mexe no Voice Studio original.
$ErrorActionPreference = "Continue"
$Base  = $PSScriptRoot
$Log   = Join-Path $Base "instalacao.log"
$Torch = "https://download.pytorch.org/whl/cu126"
$env:HF_HOME    = Join-Path $Base "cache-modelos"
$env:PYTHONUTF8 = "1"
$env:HF_HUB_DISABLE_SYMLINKS_WARNING = "1"
"Instalacao iniciada em $(Get-Date)" | Out-File $Log -Encoding utf8

function Passo([string]$titulo, [scriptblock]$cmd) {
    Write-Host ""
    Write-Host "=== $titulo ===" -ForegroundColor Cyan
    "`r`n=== $titulo ===" | Out-File $Log -Append -Encoding utf8
    & $cmd 2>&1 | ForEach-Object { "$_" } | Tee-Object -Variable saida | Write-Host
    $codigo = $LASTEXITCODE
    $saida | Out-File $Log -Append -Encoding utf8
    if ($codigo -ne 0) {
        Write-Host ""
        Write-Host "ERRO em: $titulo" -ForegroundColor Red
        Write-Host "Os detalhes estao em: $Log" -ForegroundColor Red
        "ERRO (codigo $codigo) em: $titulo" | Out-File $Log -Append -Encoding utf8
        exit 1
    }
}

# Garante que o torch seja a versao com CUDA (placa NVIDIA), sem trocar a versao
function Torch-CUDA([string]$py) {
    $tv = (& $py -c "import torch;print(torch.__version__.split('+')[0])").Trim()
    $av = (& $py -c "import torchaudio;print(torchaudio.__version__.split('+')[0])").Trim()
    Passo "Ajustando torch $tv para a placa NVIDIA" {
        & $UV pip install --python $py --reinstall --no-deps "torch==$tv" "torchaudio==$av" --index-url $Torch
    }
    Passo "Verificando a placa de video" {
        & $py -c "import torch;ok=torch.cuda.is_available();print('CUDA disponivel:',ok);print('Placa:',torch.cuda.get_device_name(0) if ok else 'nenhuma - vai usar o processador')"
    }
}

# ---------- uv ----------
$UV = $null
$uvCmd = Get-Command uv -ErrorAction SilentlyContinue
if ($uvCmd) { $UV = $uvCmd.Source }
foreach ($c in @((Join-Path $HOME ".local\bin\uv.exe"), (Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Links\uv.exe"))) {
    if (-not $UV -and (Test-Path $c)) { $UV = $c }
}
if (-not $UV) {
    Passo "Instalando o uv (gerenciador de Python)" {
        powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
    }
    $UV = Join-Path $HOME ".local\bin\uv.exe"
}
if (-not (Test-Path $UV)) { Write-Host "Nao encontrei o uv depois de instalar. Detalhes em $Log" -ForegroundColor Red; exit 1 }
Write-Host "uv: $UV"

# ---------- Qwen3-TTS ----------
$Q   = Join-Path $Base "qwen3"
$QPY = Join-Path $Q ".venv\Scripts\python.exe"
New-Item -ItemType Directory -Force $Q | Out-Null
Passo "Qwen3: criando ambiente Python 3.12" { & $UV venv --python 3.12 --allow-existing (Join-Path $Q ".venv") }
Passo "Qwen3: instalando torch para NVIDIA" { & $UV pip install --python $QPY torch torchaudio --index-url $Torch }
Passo "Qwen3: instalando qwen-tts e a interface" { & $UV pip install --python $QPY qwen-tts gradio soundfile huggingface_hub }
Torch-CUDA $QPY
Passo "Qwen3: baixando o modelo 0.6B Base (cerca de 2,5 GB)" {
    & $QPY -c "from huggingface_hub import snapshot_download as d; print(d('Qwen/Qwen3-TTS-12Hz-0.6B-Base'))"
}

# ---------- Chatterbox pt-BR ----------
$C   = Join-Path $Base "chatterbox-ptbr"
$CPY = Join-Path $C ".venv\Scripts\python.exe"
$App = Join-Path $C "app"
New-Item -ItemType Directory -Force $C | Out-Null
$env:CB_APP_DIR = $App
Passo "Chatterbox: criando ambiente Python 3.11" { & $UV venv --python 3.11 --allow-existing (Join-Path $C ".venv") }
Passo "Chatterbox: instalando torch 2.8 para NVIDIA" { & $UV pip install --python $CPY "torch==2.8.0" "torchaudio==2.8.0" --index-url $Torch }
Passo "Chatterbox: instalando huggingface_hub" { & $UV pip install --python $CPY huggingface_hub }
Passo "Chatterbox: baixando o app oficial pt-BR da Resemble AI" {
    & $CPY -c "import os;from huggingface_hub import snapshot_download as d;print(d('ResembleAI/Chatterbox-Multilingual-TTS-pt-br',repo_type='space',local_dir=os.environ['CB_APP_DIR']))"
}
$req = Get-Content (Join-Path $App "requirements.txt") | Where-Object { $_ -notmatch '^\s*(--extra-index-url|torch==|torchaudio==)' }
$req = $req | ForEach-Object { if ($_.Trim() -eq "gradio") { "gradio[mcp]" } else { $_ } }
$req += "spaces"
$req | Set-Content (Join-Path $C "requisitos-local.txt") -Encoding ascii
Passo "Chatterbox: instalando dependencias" { & $UV pip install --python $CPY -r (Join-Path $C "requisitos-local.txt") }
Torch-CUDA $CPY
Passo "Chatterbox: baixando o modelo pt-BR (cerca de 3,5 GB)" {
    & $CPY -c "from huggingface_hub import hf_hub_download as h;[print(h('ResembleAI/chatterbox',f)) for f in ('ve.pt','grapheme_mtl_merged_expanded_v1.json','conds.pt')];[print(h('ResembleAI/Chatterbox-Multilingual-pt-br',f)) for f in ('t3_pt_br.safetensors','s3gen_v3.pt')]"
}

# ---------- Estudio (app principal) ----------
$E   = Join-Path $Base "estudio"
$EPY = Join-Path $E ".venv\Scripts\python.exe"
Passo "Estudio: criando ambiente Python 3.12" { & $UV venv --python 3.12 --allow-existing (Join-Path $E ".venv") }
Passo "Estudio: instalando a interface" {
    & $UV pip install --python $EPY fastapi uvicorn python-multipart pywebview imageio-ffmpeg soundfile numpy
}

# ---------- Atalhos ----------
$alvo = Join-Path $E ".venv\Scripts\pythonw.exe"
$sh = New-Object -ComObject WScript.Shell
$locais = @([Environment]::GetFolderPath("Desktop"), (Join-Path ([Environment]::GetFolderPath("Programs")) ""))
foreach ($pasta in $locais) {
    $lnk = $sh.CreateShortcut((Join-Path $pasta "Savitri VoiceStudio.lnk"))
    $lnk.TargetPath = $alvo
    $lnk.Arguments = '"' + (Join-Path $E "app.py") + '"'
    $lnk.WorkingDirectory = $E
    $lnk.IconLocation = (Join-Path $E "icone.ico") + ",0"
    $lnk.Description = "Savitri VoiceStudio - vozes em portugues do Brasil"
    $lnk.Save()
}
Write-Host "Atalhos criados na area de trabalho e no menu Iniciar."
"Atalhos criados." | Out-File $Log -Append -Encoding utf8

Write-Host ""
Write-Host "PRONTO! O Savitri VoiceStudio esta instalado." -ForegroundColor Green
Write-Host "Abra pelo atalho 'Savitri VoiceStudio' na area de trabalho."
Write-Host "Dica: feche o Voice Studio original antes de usar, para liberar a placa de video."
"Instalacao concluida em $(Get-Date)" | Out-File $Log -Append -Encoding utf8
