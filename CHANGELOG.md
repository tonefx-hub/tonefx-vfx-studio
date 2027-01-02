# Novidades

O que mudou para quem usa o ToneFX VFX Studio, do mais novo para o mais antigo. Como uma versão é feita: [RELEASING.md](RELEASING.md).

## [Não lançado]

## [0.0.4] - 2027-01-02

### Novo

- **Testar no Pedal**, no editor: compila o efeito e grava em um slot do pedal ligado por USB (GP-150/180, Pocket Master e GP-50,
  com firmware VFX). Nada que já está instalado é substituído sem a sua confirmação.
- **Botão MCP** no editor, para ligar o Claude Code, o Claude Desktop e outros agentes de IA ao estúdio. O editor acompanha o que o
  agente muda e, se você estava digitando, pergunta qual versão fica.
- A extensão do Claude Desktop conhece as ferramentas do estúdio mesmo com ele fechado.

### Mudou

- A aba **Teste** agora se chama **Preview**, e o botão Build virou **Build / Preview**.
- Quando a IA termina e o efeito compila, o editor abre o Preview e já processa o trecho escolhido.
- A IA escreve efeitos que funcionam em pedais de 44,1 e 48 kHz e que gastam menos processamento, com a macro `VFX_RATE()` do SDK 0.2.0.
- Windows: o arquivo para abrir, no instalador e no portátil, agora é o `START.bat`.

### Compatibilidade

- Os efeitos que você já tem não precisam mudar.
- Quem usa a extensão do Claude Desktop precisa baixar e instalar de novo para receber as instruções novas.

## [0.0.3] - 2027-01-01

- Melhorias na interface e no instalador para Windows.

## [0.0.1] - 2027-01-01

- Primeira versão publicada, com instalador e pacote portátil para Windows.

[Não lançado]: https://github.com/tonefx-hub/tonefx-vfx-studio/compare/v0.0.4...HEAD
[0.0.4]: https://github.com/tonefx-hub/tonefx-vfx-studio/releases/tag/v0.0.4
[0.0.3]: https://github.com/tonefx-hub/tonefx-vfx-studio/releases/tag/v0.0.3
[0.0.1]: https://github.com/tonefx-hub/tonefx-vfx-studio/releases/tag/v0.0.1
