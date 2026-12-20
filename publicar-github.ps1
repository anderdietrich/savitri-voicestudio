# Publica o Savitri VoiceStudio num repositorio PRIVADO do seu GitHub.
$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot
$Repo = "savitri-voicestudio"

$gh = (Get-Command gh -ErrorAction SilentlyContinue).Source
if (-not $gh) { $gh = Join-Path $HOME "tools\gh\bin\gh.exe" }
if (-not (Test-Path $gh)) { Write-Host "GitHub CLI (gh) nao encontrado." -ForegroundColor Red; exit 1 }
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    $env:Path += ";C:\Program Files\Git\cmd"
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Write-Host "Git nao encontrado. Instale com: winget install Git.Git" -ForegroundColor Red; exit 1 }
}

& $gh auth status 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Entre na sua conta do GitHub (vai abrir o navegador):" -ForegroundColor Cyan
    & $gh auth login --web --git-protocol https
    if ($LASTEXITCODE -ne 0) { exit 1 }
}
& $gh auth setup-git | Out-Null
$login = (& $gh api user --jq .login).Trim()
$uid   = (& $gh api user --jq .id).Trim()
Write-Host "Conta do GitHub: $login"

if (-not (Test-Path ".git")) { git init -q -b main }
if (-not (git config user.name))  { git config user.name $login }
if (-not (git config user.email)) { git config user.email "$uid+$login@users.noreply.github.com" }
git add -A
git commit -q -m "Savitri VoiceStudio" 2>$null
if ($LASTEXITCODE -ne 0) { Write-Host "(nada novo para salvar)" }

& $gh repo view "$login/$Repo" 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    & $gh repo create $Repo --private --source . --remote origin --push --description "Savitri VoiceStudio - TTS em portugues do Brasil (Qwen3-TTS + Chatterbox pt-BR)"
} else {
    if (-not (git remote)) { git remote add origin "https://github.com/$login/$Repo.git" }
    git push -u origin main
}
if ($LASTEXITCODE -eq 0) {
    Write-Host ""
    Write-Host "Publicado (privado): https://github.com/$login/$Repo" -ForegroundColor Green
} else {
    Write-Host "Algo deu errado ao publicar. Veja a mensagem acima." -ForegroundColor Red
}
