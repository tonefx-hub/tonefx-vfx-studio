# ToneFX VFX Studio

Estúdio local para criar, compilar, ouvir, enviar ao pedal e publicar efeitos de guitarra (formato VFX) para
pedaleiras multi-efeito. Roda no seu computador (Linux; Windows ainda não verificado). Por trás está o
[ToneFX VFX Effects SDK](https://github.com/tonefx-hub/tonefx-vfx-effects-sdk): o estúdio só mostra e aciona
o que o SDK faz, por `vfx-sdk <comando> --json`.

## Instalar e rodar

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"          # instala o SDK com emulador, preview e MIDI
cd frontend && npm install && npm run build && cd ..
tonefx-studio                    # abre http://localhost:8160
```

Para desenvolver a interface: `cd frontend && npm run dev` (página em :5173, a API continua em :8160).

Ao iniciar com `tonefx-studio`, o estúdio compara o SDK instalado com o commit publicado em `main` e,
se houver uma versão nova, atualiza pelo pip do mesmo Python (ou uv, quando pip não está disponível).
Sem conexão, continua com o SDK instalado. Use `--no-sdk-update` ou `TONEFX_STUDIO_AUTO_UPDATE_SDK=0`
para iniciar sem verificar atualizações. As atualizações acontecem antes de iniciar o servidor.

Os efeitos ficam em `~/.local/share/tonefx-vfx-studio/workspace/effects/` (Linux) ou na pasta
`%LOCALAPPDATA%\tonefx-vfx-studio` (Windows). Mude com `--workspace` ou `TONEFX_STUDIO_WORKSPACE`.

## O que faz

- **Efeitos:** criar a partir de um modelo, editar o C e o `manifest.json`, salvar (Ctrl+S).
- **Importar efeito (.zip):** cria um efeito a partir de um `.zip` com `effect.c` e `manifest.json` (até 8 MB), como o exportado
  pelo fx-studio ou uma pasta de efeito do SDK. O efeito recebe um id novo. O código precisa usar `vfx_effect.h`: projetos na
  interface antiga (`gp150_module.h`, `vfx1_module.h`) e pacotes de módulos binários são recusados, porque o SDK não os compila.
- **Sincronizar com o marketplace:** ao abrir a biblioteca (ou em **Sincronizar**), traz os efeitos que você publicou, com o
  código. Uma versão mais nova só substitui o código local se ele não foi editado. O que você apaga aqui só volta pelo botão.
- **Compilar** (Ctrl+B), **Verificar** e **Testar** (emulador do pedal), pelo SDK.
- **Teste:** o SDK renderiza o efeito (com os knobs) sobre um trecho de guitarra: os exemplos do SDK ou um WAV de 48 kHz seu.
- **Knobs:** editados na aba Parâmetros; ficam no bloco `params[]` do código C, que o SDK lê.
- **Publicar:** escolher **Community** (publicação imediata) ou **Verified** (revisão/verificação), com a conta do SDK (`vfx-sdk login`). O destino fica salvo no rascunho; **Simular envio** permite conferir o fluxo antes de enviar.
- **IA:** o Claude Code trabalha na pasta do workspace, com o guia do SDK, e compila e testa antes de terminar.

O estúdio não tem login próprio: ele só atende em `localhost` e recusa pedidos de outros sites. Não o exponha na rede.

A aba **Publicação** acompanha a versão no ar e os envios Verified, incluindo decisões e motivos de recusa.
Permite retirar um envio em revisão ou tirar o efeito da vitrine. O histórico da Community fica preservado
no workspace a partir das versões consultadas pelo Studio; os envios Verified são recuperados do marketplace.

## Conectar um agente por MCP

Na tela inicial, use **Conectar agente de IA (MCP)**. O diálogo mostra o comando
para Claude Code e as configurações para Codex, Cursor e VS Code, com a porta da instância aberta.

Ao iniciar, o Studio cria `.mcp.json` na pasta do workspace com a conexão HTTP e a porta atual. Abra essa
pasta no cliente que lê `.mcp.json` para carregar a configuração. Outros servidores e configurações existentes
são preservados; a conexão local gerada pelo Studio acompanha mudanças de porta.

Para **Claude Desktop**, use **Instalar no Claude Desktop** na mesma janela. Abra o `.mcpb` baixado e
confirme a instalação. A extensão usa o Node.js incluído no Claude Desktop e já traz o endereço desta
instância. Se mudar a porta, atualize o endereço nas configurações da extensão ou baixe o pacote novamente.
O Studio precisa continuar aberto no mesmo computador.

Para gerar o arquivo sem a interface: `python -m tonefx_studio.desktop_bundle --port 8160` (salva em
`dist/tonefx-studio.mcpb`). O pacote contém apenas o conector local; não inclui seus efeitos nem credenciais.

O agente roda no mesmo computador e se conecta a `/mcp/` por Streamable HTTP, com o cabeçalho
`x-tonefx-studio: 1`. Ele pode consultar o SDK e as pedaleiras, criar e editar efeitos, compilar e renderizar
testes. A publicação continua na interface do Studio. Mantenha o servidor em execução enquanto usa o agente.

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

## Licença

Copyright (C) 2026 Ricardo JL Rufino

Este projeto usa a [GNU Affero General Public License v3.0 ou posterior](LICENSE) (`AGPL-3.0-or-later`). Você pode usar, estudar,
modificar e redistribuir o código. Se distribuir um programa que contenha este código ou partes dele, modificado ou não, precisa
entregar o código-fonte completo sob a mesma licença. Se modificar o programa e deixar outras pessoas usá-lo pela rede, precisa
oferecer a elas o código-fonte da sua versão.

Os efeitos que você cria com o estúdio são seus: a licença do estúdio não se aplica a eles. O SDK, instalado à parte, é MIT.
