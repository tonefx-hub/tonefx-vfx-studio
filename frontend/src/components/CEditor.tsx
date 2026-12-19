// Monaco, bundled (no CDN: the container may run offline), C highlighting + SDK completion
import * as monaco from 'monaco-editor/esm/vs/editor/editor.api'
import 'monaco-editor/esm/vs/editor/editor.all'
import 'monaco-editor/esm/vs/basic-languages/cpp/cpp.contribution'
import EditorWorker from 'monaco-editor/esm/vs/editor/editor.worker?worker'
import Editor, { loader, type OnMount } from '@monaco-editor/react'
import { useEffect, useRef, useState } from 'react'
import type { Diagnostic, Sdk } from '../api'

self.MonacoEnvironment = { getWorker: () => new EditorWorker() }
loader.config({ monaco })

let completion: monaco.IDisposable | null = null

// tema do design: fundo do painel de código do Stitch (#070a0f) e as cores de sintaxe da tela
monaco.editor.defineTheme('fxs-dark', {
  base: 'vs-dark', inherit: true,
  rules: [
    { token: 'keyword', foreground: 'c084fc' }, { token: 'type', foreground: 'c084fc' },
    { token: 'comment', foreground: '6b7280' }, { token: 'number', foreground: 'fb923c' },
    { token: 'string', foreground: '86efac' }, { token: 'identifier', foreground: 'd1d5db' },
  ],
  colors: {
    'editor.background': '#070a0f', 'editorGutter.background': '#070a0f',
    'editorLineNumber.foreground': '#4b5563', 'editorLineNumber.activeForeground': '#9ca3af',
    'editor.lineHighlightBackground': '#0f1623', 'editor.selectionBackground': '#3b82f640',
    'editorCursor.foreground': '#60a5fa', 'editorWidget.background': '#111827', 'editorWidget.border': '#374151',
    'editorSuggestWidget.background': '#111827', 'editorSuggestWidget.border': '#374151',
    'scrollbarSlider.background': '#37415166', 'scrollbarSlider.hoverBackground': '#374151aa',
  },
})

// the knobs and ABI arguments, always worth offering
const ABI = [
  { name: 'knobs', doc: 'const float knobs[15]: knobs[p.idx] é o parâmetro p do manifesto' },
  { name: 'nframes', doc: 'frames neste bloco (64), estéreo intercalado L,R' },
  { name: 'enabled', doc: '*enabled == 0: bloco em bypass, io tem que sair como entrou' },
  { name: 'beat_ms', doc: '*beat_ms = 60000 / BPM' },
]

function registerSdk(sdk: Sdk) {
  completion?.dispose()
  completion = monaco.languages.registerCompletionItemProvider('c', {
    provideCompletionItems(model, pos) {
      const w = model.getWordUntilPosition(pos)
      const range = new monaco.Range(pos.lineNumber, w.startColumn, pos.lineNumber, w.endColumn)
      const K = monaco.languages.CompletionItemKind
      const items: monaco.languages.CompletionItem[] = sdk.symbols.map(s => ({
        label: s.name,
        kind: s.kind === 'function' ? K.Function : K.Constant,
        detail: s.signature,
        documentation: s.doc,
        insertText: s.kind === 'function' ? `${s.name}(${s.params.map((p, i) => `\${${i + 1}:${p}}`).join(', ')})` : s.name,
        insertTextRules: monaco.languages.CompletionItemInsertTextRule.InsertAsSnippet,
        range,
      }))
      for (const a of ABI) items.push({ label: a.name, kind: K.Variable, documentation: a.doc, insertText: a.name, range })
      items.push({
        label: 'VFX1_SRAM buffer', kind: K.Snippet, range,
        documentation: 'buffer grande na SDRAM do slot (não é zerado: limpe no Init)',
        insertText: 'static float VFX1_SRAM ${1:buf}[${2:48000}];',
        insertTextRules: monaco.languages.CompletionItemInsertTextRule.InsertAsSnippet,
      })
      return { suggestions: items }
    },
  })
}

export function CEditor({ value, onChange, diagnostics, sdk, onSave, onBuild, readOnly, follow, onCursor }: {
  onCursor?: (line: number, col: number) => void
  value: string; onChange: (v: string) => void; diagnostics: Diagnostic[]; sdk: Sdk | null
  onSave: () => void; onBuild: () => void; readOnly?: boolean; follow?: boolean
}) {
  const ed = useRef<monaco.editor.IStandaloneCodeEditor | null>(null)
  const [ready, setReady] = useState(false)
  const keys = useRef({ onSave, onBuild, onCursor })
  keys.current = { onSave, onBuild, onCursor }

  useEffect(() => { if (sdk) registerSdk(sdk) }, [sdk])
  useEffect(() => { ed.current?.updateOptions({ readOnly: !!readOnly }) }, [readOnly, ready])
  // while the AI types, keep the newest line in view
  useEffect(() => {
    const e = ed.current, m = e?.getModel()
    if (follow && e && m && m.getLineCount() >= 1) e.revealLine(m.getLineCount())
  }, [value, follow])

  useEffect(() => {
    const model = ed.current?.getModel()
    if (!model) return
    const S = monaco.MarkerSeverity
    // o relatório do último build pode apontar linhas que o código atual não tem (código mais curto, ou ainda sem carregar): o Monaco lança
    // "Illegal value for lineNumber" e a tela inteira caía. Linhas fora do arquivo são ajustadas, e as inválidas ignoradas.
    const last = model.getLineCount()
    const markers = diagnostics.filter(d => d.file === 'effect.c' && Number.isFinite(d.line) && d.line >= 1).map(d => {
      const line = Math.min(Math.floor(d.line), last)
      const col = Math.max(1, Math.floor(Number.isFinite(d.col) ? d.col : 1))
      return {
        startLineNumber: line, startColumn: Math.min(col, model.getLineMaxColumn(line)), endLineNumber: line, endColumn: model.getLineMaxColumn(line),
        message: d.message, severity: d.severity === 'error' ? S.Error : d.severity === 'warning' ? S.Warning : S.Info,
      }
    })
    monaco.editor.setModelMarkers(model, 'gp150', markers)
  }, [diagnostics, value, ready])

  const mount: OnMount = (editor) => {
    ed.current = editor
    setReady(true)
    editor.onDidChangeCursorPosition(e => keys.current.onCursor?.(e.position.lineNumber, e.position.column))
    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => keys.current.onSave())
    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyB, () => keys.current.onBuild())
  }

  return (
    <Editor height="100%" language="c" value={value} theme="fxs-dark" onMount={mount}
      // setValue/troca de código vindos do `value` (IA escrevendo, releitura do servidor) chegam como "flush": não são digitação do
      // usuário e nunca podem virar texto salvo, senão um trecho parcial sobrescreve o effect.c no autosave
      onChange={(v, ev) => { if (ev?.isFlush) return; onChange(v ?? '') }}
      options={{ readOnly: !!readOnly, fontSize: 13, fontFamily: "'JetBrains Mono', ui-monospace, monospace", minimap: { enabled: false }, scrollBeyondLastLine: false, tabSize: 4,
                 automaticLayout: true, renderWhitespace: 'selection' }} />
  )
}

export function revealLine(line: number) {
  const e = monaco.editor.getEditors()[0]
  const last = e?.getModel()?.getLineCount() ?? 0
  if (e && last >= 1 && Number.isFinite(line)) { const l = Math.min(Math.max(1, Math.floor(line)), last); e.revealLineInCenter(l); e.setPosition({ lineNumber: l, column: 1 }); e.focus() }
}
