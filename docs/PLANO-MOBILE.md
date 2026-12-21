# Plano: responsividade para celular

Estado: rascunho (não iniciado). Medido em 390 × 844 px (iPhone típico), com o estúdio em modo `--lan`.

## 1. O que já foi medido

Capturas em `scratchpad/mobile/` (home.png, editor.png).

| Tela | Problema visto | Onde |
|---|---|---|
| Editor | Os botões de ação ("Publicar", "Build e testar") cobrem as abas "effect.c / Código / Teste". Bug de sobreposição, não de estilo. | `editor/Editor.tsx:188` (cabeçalho do painel de código) e `editor/TopBar.tsx` |
| Editor | Código sem quebra de linha: as linhas somem para fora da tela. | `components/CEditor.tsx` (Monaco, sem `wordWrap`) |
| Editor | O layout só vira coluna abaixo de `lg` (`lg:flex-row`), então a página inteira rola e os painéis (Assistente / Parâmetros / Publicação) ficam empilhados no fim. | `editor/Editor.tsx:184`, `:229` |
| Editor | "Atalho: Ctrl+B" e "UTF-8" ocupam a barra de status sem utilidade no toque. | `editor/StatusBar.tsx`, `editor/Editor.tsx:201` |
| Home | Três cartões de passos e o cartão "Seu pedal" antes da biblioteca: a lista de efeitos fica longe da primeira tela. | `studio/Studio.tsx:36`, `studio/StudioHero.tsx` |
| Cabeçalho | "Entrar no marketplace" ocupa uma linha inteira. | `ui/AppHeader.tsx:20-36` |

Não medido ainda: tabela da biblioteca (`studio/LibraryTable.tsx`), passos do diálogo de novo efeito (`studio/NewEffectModal.tsx`) e alvos de toque. Estão na fase 0.

## 2. Metas

- Sem nenhuma sobreposição nem rolagem horizontal em 360, 390, 768 e 1024 px.
- Criar, editar código, testar com o trecho e publicar possível só com o celular.
- Alvos de toque de pelo menos 44 × 44 px.
- A versão de computador não muda (as capturas de referência de `scratchpad/shots4` e `shots5` continuam valendo).

## 3. Fases

**Fase 0 — medir (antes de mudar qualquer coisa).**
- Script de captura em 360, 390, 768 e 1024 px para: home, biblioteca, editor (código, teste, parâmetros, IA, publicação), diálogo de novo efeito e extras.
- Para cada tela, listar os elementos com `scrollWidth > clientWidth` e os alvos de toque menores que 44 px.
- Saída: uma tabela com a lista de problemas, para conferir o plano.

**Fase 1 — cabeçalho do editor e da home.**
- No celular, o cabeçalho do editor vira duas linhas: nome e identidade em cima; ações (Publicar, Build e testar) numa barra própria, com rolagem horizontal se faltar espaço.
- Abas de modo (effect.c / Teste) com ícone e texto curto.
- Esconder "Atalho Ctrl+B" e "UTF-8" abaixo de `sm`.
- "Entrar no marketplace" vira ícone com rótulo curto abaixo de `sm`.

**Fase 2 — editor no celular.**
- Abaixo de `lg`, em vez de empilhar tudo, usar uma barra de abas fixa no rodapé: Código · Teste · Parâmetros · IA · Publicar. Cada aba ocupa a tela inteira.
- Monaco: `wordWrap: 'on'`, fonte de 12–13 px abaixo de `sm`, e `minimap` desligado. Confirmar o toque para abrir o teclado.
- O botão de build fica sempre visível no rodapé da barra de abas.

**Fase 3 — home e biblioteca.**
- Abaixo de `sm`: passos do hero viram uma linha compacta (ou somem após a primeira visita), e a biblioteca aparece logo abaixo do cabeçalho.
- Tabela da biblioteca vira lista de cartões (nome, id, pedais, estado do build) com toque para editar. Ação de excluir em menu, não em ícone pequeno.

**Fase 4 — diálogo de novo efeito.**
- Abaixo de `sm`: tela cheia (sheet), com o indicador de etapas reduzido para "2 de 4 · Slot".
- Grades viram uma coluna; botões de avançar e voltar ocupam a largura toda.

**Fase 5 — toque, safe-area e acabamento.**
- Alvos ≥ 44 px (botões de ícone, abas, itens do menu de conta).
- `viewport-fit=cover` e `env(safe-area-inset-*)` no cabeçalho e no rodapé.
- Desativar `:hover` como única forma de mostrar ação (ex.: botão de excluir da biblioteca).

**Fase 6 — teste no aparelho.**
- Abrir o link `--lan` no celular real e percorrer: criar efeito por slot, editar, testar com trecho, ajustar um knob, publicar em modo de simulação.
- Conferir em Android e iPhone (Safari, Chrome).

## 4. Verificação

- `npx tsc -p tsconfig.app.json --noEmit` e `npx vite build` sem erros.
- Testes de API continuam passando (`pytest`).
- Capturas de referência em 390 e 768 px, comparadas com as da fase 0 (sem sobreposição, sem rolagem horizontal).
- Teste manual no celular, roteiro da fase 6.

## 5. Riscos e decisões

- **Monaco no toque:** o editor de código é o ponto mais difícil. Se o teclado virtual atrapalhar, a alternativa é editar só pela IA e pelos parâmetros no celular, com o código em modo leitura. Recomendo começar com edição completa e decidir após a fase 6.
- **Modo `--lan`:** a responsividade não muda a segurança. O link com chave continua sendo o único acesso pela rede.
- **Escopo:** isto é só a interface. Não mexe no SDK nem na pedaleira.

## 6. Ordem sugerida

Fase 0 → 1 → 2 → 3 → 4 → 5 → 6. As fases 1 e 2 são as que mais destravam o uso; a 3 e a 4 podem andar em paralelo.
