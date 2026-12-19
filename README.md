# ToneFX VFX Studio

Estúdio local para criar, compilar, ouvir, enviar ao pedal e publicar efeitos de guitarra (formato VFX) para
pedaleiras multi-efeito. Roda no seu computador (Linux; Windows ainda não verificado). Por trás está o
[ToneFX VFX Effects SDK](https://github.com/ricardojlrufino/tonefx-vfx-effects-sdk): o estúdio só mostra e aciona
o que o SDK faz, por `vfx-sdk <comando> --json`.

## Instalar e rodar

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"          # instala o SDK (fixado num commit) com emulador, preview e MIDI
cd frontend && npm install && npm run build && cd ..
tonefx-studio                    # abre http://localhost:8160
```

Para desenvolver a interface: `cd frontend && npm run dev` (página em :5173, a API continua em :8160).

Os efeitos ficam em `~/.local/share/tonefx-vfx-studio/workspace/effects/` (Linux) ou na pasta
`%LOCALAPPDATA%\tonefx-vfx-studio` (Windows). Mude com `--workspace` ou `TONEFX_STUDIO_WORKSPACE`.

## O que faz

- **Efeitos:** criar a partir de um modelo, editar o C e o `manifest.json`, salvar (Ctrl+S).
- **Compilar** (Ctrl+B), **Verificar** e **Testar** (emulador do pedal), pelo SDK.
- **Teste:** o SDK renderiza o efeito (com os knobs) sobre um trecho de guitarra: os exemplos do SDK ou um WAV de 48 kHz seu.
- **Knobs:** editados na aba Parâmetros; ficam no bloco `params[]` do código C, que o SDK lê.
- **Publicar:** conferir o que será enviado e mandar para a revisão do marketplace, com a conta do SDK (`vfx-sdk login`).
- **IA:** o Claude Code trabalha na pasta do workspace, com o guia do SDK, e compila e testa antes de terminar.

O estúdio não tem login próprio: ele só atende em `localhost` e recusa pedidos de outros sites. Não o exponha na rede.

## Extras (opcionais)

Partes específicas de um pedal ficam em extras. Hoje há um, o firmware da GP-150:

- **`extras/firmware/`** (backend) e **`frontend/src/extras/firmware/`** (tela): enviar o `.bin`, ver o pedal, gravar.
  Veja o `README.md` da pasta.

Para remover um extra, apague as pastas dele (no backend e na interface). O estúdio continua igual, sem o item
"Extras" quando não há nenhum. Nada no núcleo importa um extra: a interface os carrega com `import.meta.glob`
e o carregador do backend ignora pastas que não existem e isola um extra com erro.

## Estrutura

```
backend/tonefx_studio/   API (FastAPI), ponte com o SDK (sdk.py), projetos, IA, login e carregador de extras
frontend/                interface (React + Monaco), compilada para frontend/dist e servida pelo backend
extras/                  partes opcionais (hoje: firmware)
tests/                   API contra o SDK de verdade (compila, testa e ouve um efeito)
```

## Testes

```sh
pip install -e ".[dev]" && pytest
```

Os testes usam um diretório temporário para o estúdio e não tocam no seu workspace nem na sua conta.
