// Pieces of the AI assistant shared by the tab and the overlay: the activity feed (what the AI says,
// reads, edits, and every build attempt), the stage stepper, and small formatters.
import { Fragment, useEffect, useRef, type ReactNode } from 'react'
import { kb } from '../api'
import type { BuildStep, GenState, Step } from '../aiStream'

export const STAGES = ['Entender o pedido', 'Escrever o código', 'Compilar e testar', 'Entregar']

export function title(s: GenState): string {
  if (s.status === 'connecting') return 'Conectando…'
  if (s.status === 'queued') return 'Na fila: outra geração está em andamento'
  if (s.status === 'done') return 'Efeito pronto'
  if (s.status === 'cancelled') return 'Geração cancelada'
  if (s.status === 'failed') return 'Não foi desta vez'
  switch (s.phase) {
    case 'understanding': return 'Entendendo o pedido…'
    case 'reading': return 'Lendo o guia do slot e os exemplos…'
    case 'writing': return s.code?.mode === 'edit' ? `Ajustando ${s.code.file}…` : `Escrevendo ${s.code?.file ?? 'o código'}…`
    case 'building': return 'Compilando e testando no emulador…'
    case 'fixing': return `Corrigindo (tentativa ${s.builds + 1})…`
    case 'finishing': return 'Montando o efeito final…'
    default: return ''
  }
}

export function elapsed(s: GenState, now: number) {
  if (!s.startedAt) return ''
  const sec = Math.max(0, Math.round(((s.endedAt ?? now) - s.startedAt) / 1000))
  return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}`
}

// just enough markdown for the AI's prose: **bold**, `code`, "- " lists, paragraphs
function inline(t: string): ReactNode[] {
  return t.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((x, i) =>
    x.startsWith('**') ? <b key={i}>{x.slice(2, -2)}</b> : x.startsWith('`') ? <code key={i}>{x.slice(1, -1)}</code> : <Fragment key={i}>{x}</Fragment>)
}
export function Prose({ text, className }: { text: string; className?: string }) {
  const blocks: ReactNode[] = []
  let list: string[] = []
  const flush = () => { if (list.length) { blocks.push(<ul key={blocks.length}>{list.map((l, i) => <li key={i}>{inline(l)}</li>)}</ul>); list = [] } }
  for (const ln of text.split('\n')) {
    const m = ln.match(/^\s*[-*]\s+(.*)$/)
    if (m) list.push(m[1])
    else { flush(); if (ln.trim()) blocks.push(<p key={blocks.length}>{inline(ln)}</p>) }
  }
  flush()
  return <div className={`prose ${className ?? ''}`}>{blocks}</div>
}

function BuildCard({ b }: { b: BuildStep }) {
  const snd = b.sound
  return (
    <div className={`gbuild ${b.ok ? 'ok' : 'err'}`}>
      <div className="gb-head">
        <b>{b.ok ? '✓' : '✗'} Tentativa {b.n}</b>
        <span>{b.ok ? 'passou nos testes' : `falhou · ${b.stage}`}</span>
      </div>
      {b.ok && b.usage && (
        <div className="muted small">
          custo {b.cost} · código {kb(b.usage.code)}/{kb(b.usage.code_cap)} · estado {kb(b.usage.ocram)} · buffers {kb(b.usage.sdram)}
          {snd?.peak_db != null && <> · pico {snd.peak_db} dBFS{snd.clipped ? <span className="warn"> · clipa</span> : null}</>}
          {snd && (snd.diff_db == null) && <span className="warn"> · saída igual à entrada</span>}
        </div>)}
      {!b.ok && (
        <ul className="gb-errs">
          {b.diagnostics.map((d, i) => <li key={i}><code>{d.file}:{d.line}</code> {d.message}</li>)}
          {b.diagnostics.length === 0 && b.errors.map((e, i) => <li key={i}>{e}</li>)}
        </ul>)}
    </div>
  )
}

export function Feed({ steps, running }: { steps: Step[]; running: boolean }) {
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => { end.current?.scrollIntoView({ block: 'nearest' }) }, [steps])
  return (
    <div className="gfeed">
      {steps.length === 0 && <div className="muted small">A IA ainda não disse nada…</div>}
      {steps.map((x, i) => {
        if (x.k === 'say') return <Prose key={i} text={x.text} className="gsay" />
        if (x.k === 'build') return <BuildCard key={i} b={x} />
        return (
          <div key={x.id} className={`gtool ${x.state}`}>
            <span className="gt-ico">{x.state === 'run' ? <i className="spin" /> : x.state === 'ok' ? '✓' : '✗'}</span>
            <span>{x.label}</span>
          </div>)
      })}
      {running && <div className="gtyping"><i /><i /><i /></div>}
      <div ref={end} />
    </div>
  )
}
