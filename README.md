# Savitri VoiceStudio

Estúdio de voz local para **português do Brasil**, com dois motores de uso comercial:

| Motor | Licença | Destaque |
|---|---|---|
| **Chatterbox pt-BR** (Resemble AI, Multilingual V3 Language Pack) | MIT | Modelo próprio para o português do Brasil; tem voz padrão e clona vozes. Todo áudio sai com marca d'água inaudível (Perth). |
| **Qwen3-TTS 0.6B Base** (Alibaba Qwen) | Apache-2.0 | Clona qualquer voz a partir de uma gravação de referência. |

Tudo roda no seu computador (Windows + placa NVIDIA, ou processador, mais lento).

## Recursos
- Janela própria, com atalho na área de trabalho e no menu Iniciar
- **Textos longos / audiolivros**: divide em frases, gera por partes e junta tudo num áudio só (com pausas ajustáveis)
- **Biblioteca de vozes**: cadastre várias gravações para clonar (funcionam nos dois motores)
- **Histórico** com player, busca e reaproveitamento do texto
- Exportação em **WAV**, **MP3** e **URA** (WAV 8 kHz mono para telefonia)
- Ajustes: velocidade, pausa, semente; no Chatterbox também expressividade, fidelidade ao ritmo e variação
- **API local com chave** para usar em outros apps (`POST /api/v1/tts`)
- Só um modelo fica carregado por vez, para caber em placas com pouca memória

## Instalação
1. Dê dois cliques em `instalar.bat` (30 a 60 min na primeira vez; ~15 GB de disco).
2. Abra pelo atalho **Savitri VoiceStudio**.

Feche o Voice Studio original antes de usar, para liberar a placa de vídeo.

## Estrutura
```
estudio/        app principal (FastAPI + pywebview) e interface (web/index.html)
estudio/worker.py  roda dentro do ambiente de cada modelo
qwen3/          ambiente do Qwen3-TTS        (criado pelo instalador, fora do Git)
chatterbox-ptbr/ ambiente + app oficial pt-BR (criado pelo instalador, fora do Git)
cache-modelos/  pesos baixados do Hugging Face (fora do Git)
dados/          vozes, áudios, histórico, chave da API (fora do Git)
```

## API
Com o estúdio aberto:
```bash
curl -X POST http://127.0.0.1:7870/api/v1/tts \
  -H "Content-Type: application/json" -H "X-Chave: SUA_CHAVE" \
  -d '{"texto":"Olá! Seu pedido foi confirmado.","motor":"chatterbox","formato":"mp3"}' \
  -o resposta.mp3
```
A chave fica na aba **API / Integração**. Documentação interativa: `http://127.0.0.1:7870/api/docs`.

## Uso responsável
Clone apenas vozes de pessoas que autorizaram o uso (inclusive comercial), de preferência por escrito.
A licença dos modelos não cobre os direitos sobre a voz de terceiros.
