# Segurança do assistente de IA

Leia antes de rodar o Studio como serviço. Ele foi feito para **uma pessoa, no computador dela**. Como está, não deve
atender outras pessoas.

## O que a IA pode fazer

O Studio roda o Claude Code CLI (`claude -p`, em `backend/tonefx_studio/ai.py`) com o usuário do sistema que iniciou o
Studio, sem sandbox própria:

| Permissão | Quando | Alcance |
|---|---|---|
| `Read`, `Edit`, `Write`, `Glob`, `Grep` | sempre | liberadas sem restrição de pasta |
| `vfx-sdk *` no terminal | sempre | compila e testa o C que a própria IA escreveu |
| Consultas ao Studio por MCP (SDK, pedaleiras, modelos, efeitos, áudios) | sempre | só leitura; enxerga todos os efeitos da biblioteca |
| `python *` e `python3 *` no terminal | só se o efeito tem áudio de referência | **qualquer código**, com os direitos do usuário do Studio |

A IA embutida carrega **só** o servidor MCP do Studio (`--strict-mcp-config`). Os conectores da conta Claude de quem está logado,
como Google Drive e Gmail, ficam de fora. As ferramentas MCP que criam, salvam, compilam ou testam efeitos também ficam fora dela:
são para quem conecta o próprio cliente (Claude Desktop, Claude Code) ao MCP do Studio, e lá as permissões são as desse cliente.

O Claude não recebe áudio. Para usar o arquivo de referência, ele escreve e executa um script Python que mede o som (`numpy` e
`soundfile`). Foi uma escolha consciente, pela flexibilidade. O preço é que `python *` equivale a liberar tudo: a regra filtra o
nome do comando, não o que o script faz. O pedido manda usar Python só para medir, mas isso é uma instrução, **não uma barreira**.

A liberação vale também para os ajustes pedidos depois, enquanto o áudio estiver em `effects/<id>/references/`.

## O risco

Quem escreve o pedido ou envia um anexo influencia o que a IA executa. Um PDF, uma imagem ou um TXT pode trazer instruções escondidas
(*prompt injection*), mesmo que a pessoa que o enviou não saiba. Com Python liberado, o resultado possível é:

- ler arquivos do usuário do Studio, inclusive a credencial do Claude (`ai-config/`), a do marketplace e os efeitos de outras pessoas;
- ler as variáveis de ambiente, que são repassadas ao CLI (por exemplo `ANTHROPIC_API_KEY` e `TONEFX_STUDIO_LAN_TOKEN`);
- enviar dados para fora, ou alcançar a rede interna e os metadados da nuvem;
- apagar ou alterar arquivos, deixar processos rodando, esgotar CPU, memória ou disco.

No uso local, quem pede é o dono da máquina, e o cuidado principal é com anexos de terceiros. Com `--lan`, quem tiver o token
tem, na prática, execução de código neste computador. Em um serviço, isso vale para **qualquer usuário**.

## Como desligar

```bash
TONEFX_STUDIO_AI_PYTHON=0 tonefx-studio
```

O upload continua, mas a IA é avisada de que não pode medir o áudio e diz isso no resumo. **Use este valor em qualquer servidor
até que os itens abaixo estejam prontos.** Desligar o Python reduz o risco, mas não o elimina: as ferramentas de arquivo e o
`vfx-sdk` continuam liberados.

## Antes de virar serviço

Obrigatório:

- [ ] Um contêiner ou microVM descartável **por execução**, sem root, com a raiz somente leitura e só a pasta daquele efeito montada.
- [ ] Rede de saída bloqueada, exceto a API da Anthropic, de preferência por um proxy que guarda a chave fora do contêiner.
- [ ] Nenhum segredo no ambiente nem no disco do contêiner. Hoje `_env()` copia todo o ambiente do Studio.
- [ ] Limites de CPU, memória, disco, processos e tempo. Hoje uma execução da IA não tem tempo máximo.
- [ ] Login e separação dos dados por usuário. Hoje não há contas, e a biblioteca é uma só.
- [ ] Limite de pedidos, uploads e gasto por usuário. Hoje só existe o limite por arquivo.

Recomendado:

- [ ] Trocar o Python livre por um comando fixo de análise (por exemplo `tonefx-measure <arquivo>`), que só devolve medidas. Remove
  a execução de código livre sem perder o recurso.
- [ ] Ler PDF e áudio enviados dentro do mesmo isolamento: as bibliotecas que os abrem também são superfície de ataque.
- [ ] Registrar os comandos que a IA executou, por usuário e execução.

## O que já existe

- Os uploads são conferidos por tipo, tamanho e conteúdo básico, e gravados com nome limpo. Isso evita arquivos errados, **não**
  instruções maliciosas dentro deles.
- Anexos que não viraram efeito são apagados depois de 24 horas, no upload seguinte. Os usados são apagados com o efeito.
- O Studio só responde a `localhost`, ou à rede local com token (`--lan`), e recusa pedidos de outros sites.
