// The "Assistente de IA" tab: the requests so far, what the AI is doing (stages, messages, every
// build attempt), the result, and a chat-like box at the bottom to ask for adjustments.
import { useEffect, useRef, useState } from 'react'
import { kb, type Project } from '../api'
import type { GenState } from '../aiStream'
import { elapsed, Feed, Prose, title } from './AiFeed'

const REFINE = ['Deixe o som mais escuro', 'Adicione um knob de Mix', 'Reduza o custo de DSP', 'Suavize a saturação', 'Evite clipping com os knobs no máximo']

export function AiPanel({ p, s, active, cancelling, available, onAsk, onCancel, goTab }: {
  p: Project; s: GenState; active: boolean; cancelling: boolean; available: boolean
  onAsk: (prompt: string) => Promise<void>; onCancel: () => void; goTab: (t: 'test') => void
}) {
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    if (!active) return
    const t = setInterval(() => setNow(Date.now()), 500)
    return () => clearInterval(t)
  }, [active])

  const result = useRef<HTMLDivElement>(null)
  // when the run ends, bring the result (and its buttons) into view
  useEffect(() => {
    if (s.status === 'done' || s.status === 'failed' || s.status === 'cancelled') result.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [s.status])

  const requests = p.ai ? [p.ai.prompt, ...(p.ai.followups ?? [])] : []
  const shown = active || (s.status !== 'connecting' && s.status !== 'empty')
  const fin = s.final
  const hasRequest = requests.length > 0

  const send = async (prompt = text) => {
    const t = prompt.trim()
    if (!t || sending || active) return
    setSending(true)
    try { await onAsk(t); setText('') } finally { setSending(false) }
  }

  return (
    <div className="aipanel">
      <div className="aiscroll">
        {!available && p.ai?.status === 'pending' &&
          <p className="err">A geração por IA não está disponível neste servidor.</p>}
        {requests.map((r, i) => (
          <blockquote key={i} className="gprompt"><span className="spark">✦</span> {i > 0 ? 'Ajuste: ' : ''}{r}</blockquote>))}
        {!hasRequest && !shown && (
          <p className="muted small">Descreva o efeito (ou um ajuste) abaixo e a IA escreve o código, compila e corrige até
            passar nos testes. O código aparece sendo escrito no editor.</p>)}

        {shown && (
          <>
            <div className="aihead">
              <div>
                <b>{title(s)}</b>
                <div className="muted small">{s.model && <span>{s.model} · </span>}<span className="num">{elapsed(s, now)}</span>
                  {s.builds > 0 && <span> · {s.builds} {s.builds === 1 ? 'build' : 'builds'}</span>}</div>
              </div>
              {active && <button className="btn danger small" onClick={onCancel} disabled={cancelling}>{cancelling ? 'Cancelando…' : 'Cancelar'}</button>}
            </div>
            <Feed steps={s.steps} running={active && s.status === 'running'} />
          </>)}

        {!active && s.status === 'done' && fin && (
          <div className="gresult done" ref={result}>
            <h3>✓ {fin.name}</h3>
            {fin.summary && <Prose text={fin.summary} className="gsummary" />}
            <div className="chips">{fin.knobs.map(k => <span key={k} className="chip static">{k}</span>)}</div>
            <p className="muted small">
              custo de DSP {fin.cost}{fin.usage && <> · código {kb(fin.usage.code)} de {kb(fin.usage.code_cap)} · estado {kb(fin.usage.ocram)} · buffers {kb(fin.usage.sdram)}</>}
              {fin.seconds != null && <> · gerado em {fin.seconds} s</>}
            </p>
            {fin.note && <p className="warn small">{fin.note}</p>}
            <div className="row">
              <button className="btn" onClick={() => goTab('test')}>Ouvir na aba Preview</button>
            </div>
          </div>)}
        {!active && (s.status === 'failed' || s.status === 'cancelled') && (
          <div className={`gresult ${s.status}`} ref={result}>
            <h3>{s.status === 'cancelled' ? 'Cancelado' : 'A geração não terminou bem'}</h3>
            <p>{s.message || 'sem detalhes'}</p>
            {fin && !fin.ok && fin.errors.length > 0 && <ul className="gb-errs">{fin.errors.map((e, i) => <li key={i}>{e}</li>)}</ul>}
            <div className="row">
              <button className="btn" onClick={() => send(requests[requests.length - 1] ?? '')} disabled={!hasRequest || sending}>Tentar de novo</button>
            </div>
          </div>)}
      </div>

      <div className="aiask">
        <textarea className="in" rows={3} maxLength={2000} value={text} disabled={active}
          onChange={e => setText(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); send() } }}
          placeholder={active ? 'A IA está trabalhando…' : p.ai ? 'Peça um ajuste: ex. deixe o som mais escuro e adicione um knob de Mix' : 'Descreva o efeito que a IA deve escrever'} />
        <div className="row between">
          <select className="tipsel" value="" disabled={active} title="Dicas rápidas (Ctrl+Enter envia)" aria-label="Dicas rápidas"
            onChange={e => { if (e.target.value) setText(e.target.value) }}>
            <option value="">Dicas rápidas…</option>
            {REFINE.map(c => <option key={c} value={c}>{c}</option>)}
          </select>
          <button className="btn" onClick={() => send()} disabled={active || sending || !text.trim() || !available}><span className="material-symbols-outlined" style={{ fontSize: 16 }}>auto_awesome</span>{sending ? 'Enviando…' : p.ai ? 'Pedir ajuste' : 'Gerar com a IA'}</button>
        </div>
      </div>
    </div>
  )
}
