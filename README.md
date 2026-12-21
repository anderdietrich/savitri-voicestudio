# Savitri VoiceStudio

Estúdio de voz local para **português do Brasil**, com dois motores de uso comercial:

| Motor | Licença | Destaque |
|---|---|---|
| **Chatterbox pt-BR** (Resemble AI, Multilingual V3 Language Pack) | MIT | Modelo próprio para o português do Brasil. Tem voz padrão e clona vozes. Todo áudio sai com marca d'água inaudível (Perth). |
| **Qwen3-TTS 0.6B Base** (Alibaba Qwen) | Apache-2.0 | Clona qualquer voz a partir de uma gravação de referência. |

Tudo roda no seu computador (Windows com placa NVIDIA, ou só o processador, mais devagar).

## Instalação

1. Baixe o **`SavitriVoiceStudio-Setup-x.y.z.exe`** em [Releases](https://github.com/anderdietrich/savitri-voicestudio/releases).
2. Abra o arquivo e siga o assistente. Não precisa de administrador.
3. No fim, deixe marcada a opção **Baixar e instalar os motores de voz agora**. Uma janela mostra o progresso de cada etapa (30 a 60 minutos na primeira vez, cerca de 17 GB de disco).
4. Abra pelo atalho **Savitri VoiceStudio** na área de trabalho ou no menu Iniciar.

> O Windows pode mostrar "O Windows protegeu o computador", porque o instalador não tem assinatura digital paga.
> Clique em **Mais informações** e depois em **Executar assim mesmo**.

Se algo falhar ou faltar, use **Savitri VoiceStudio - reparar instalação** no menu Iniciar: ele aproveita o que já foi baixado.
Para remover, use **Configurações > Aplicativos**. O desinstalador pergunta se deve apagar também as suas vozes e áudios.

### A partir do código
Clone o repositório e dê dois cliques em `instalar.bat`. Ele abre a mesma janela de instalação.

## Recursos
- Interface no estilo de estúdio: painel de vozes, editor de texto, controles de voz e emoção, player com forma de onda
- Tela de abertura com barra de progresso enquanto o programa carrega
- **Textos longos / audiolivros**: divide em frases, gera por partes e junta tudo num áudio só (com pausas ajustáveis)
- **Fila de textos**: adicione vários textos (ou vários arquivos .txt) e eles viram áudios um atrás do outro, sozinhos
- **Alerta sonoro** quando cada áudio fica pronto e quando a fila acaba (o áudio não toca sozinho)
- **Clonagem de voz**: gravações de até 75 segundos, usadas nos dois motores. A transcrição é escrita sozinha pelo **Whisper** (OpenAI, licença MIT) ao escolher a gravação; no Qwen3-TTS ela melhora muito a semelhança
- **Histórico** com player, busca e reaproveitamento do texto
- Exportação em **WAV**, **MP3** e **URA** (WAV 8 kHz mono para telefonia)
- Só um modelo fica carregado por vez, para caber em placas com pouca memória
- Não abre servidor nem porta: a janela fala direto com o Python e os motores conversam pela entrada e saída do processo

## Estrutura
```
estudio/app.py        janela (pywebview), fila de trabalhos e gerenciador dos motores
estudio/abertura.py   tela de abertura com barra de progresso
estudio/worker.py     roda dentro do ambiente de cada modelo (pedidos pela entrada padrão)
estudio/web/          interface (HTML/CSS/JS)
instalador/           instalador gráfico (configurar.ps1) e script do Setup.exe (savitri.iss)
qwen3/, chatterbox-ptbr/, cache-modelos/   criados pelo instalador (fora do Git)
dados/                vozes, áudios e histórico (fora do Git)
```

### Gerar o Setup.exe
Instale o [Inno Setup 6](https://jrsoftware.org/isinfo.php) (`winget install JRSoftware.InnoSetup`) e rode `instalador\gerar-setup.bat`.
O arquivo sai em `instalador\saida\`.

### Testar sem os modelos
```bat
set ESTUDIO_FAKE=1
set ESTUDIO_DADOS=%TEMP%\savitri-teste
estudio\.venv\Scripts\python.exe estudio\app.py
```

## Uso responsável
Clone apenas vozes de pessoas que autorizaram o uso (inclusive comercial), de preferência por escrito.
A licença dos modelos não cobre os direitos sobre a voz de terceiros.

## Licença
Código sob a licença [MIT](LICENSE). Os modelos têm licenças próprias: Chatterbox (MIT), Qwen3-TTS (Apache-2.0) e Whisper (MIT).
