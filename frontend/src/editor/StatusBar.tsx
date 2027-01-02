import type { ReactNode } from 'react'
import type { Report } from '../api'
import { revealLine } from '../components/CEditor'

// as etapas que o SDK roda para um efeito: verificar (check), compilar (build) e, na aba Preview, ouvir (preview)
export const STAGES: [string, string][] = [['check', 'Verificar'], ['build', 'Compilar']]

export const hasDetails = (r: Report | null) => {
  if (!r) return false
  return r.errors.length > 0 || r.diagnostics.some(d => d.severity !== 'note') || (r.targets ?? []).some(t => !t.ok)
}

/** Rodapé fixo: estado do último build, atalho e os pedais para os quais compilou. */
export function StatusBar({ r, building, open, onToggle, history }: {
  r: Report | null; building: boolean; open: boolean; onToggle: () => void; history?: ReactNode
}) {
  const details = hasDetails(r)
  const okTargets = (r?.targets ?? []).filter(t => t.ok).map(t => t.target)
  return (
    <div role="contentinfo" className="min-h-10 bg-surface-container border-t border-outline px-4 py-1.5 flex flex-wrap items-center justify-between gap-x-6 gap-y-1 text-xs font-code z-20 shrink-0">
      <div className="flex items-center gap-3 flex-wrap">
        <span className="text-on-surface-container-low uppercase tracking-wider font-semibold">Build:</span>
        {building
          ? <div className="flex items-center gap-1.5 text-warning bg-warning/15 px-2 py-0.5 rounded border border-warning/30 font-medium">
              <i className="spin" /><span>compilando…</span></div>
          : !r
            ? <span className="text-on-surface-container-low">sem build</span>
            : r.ok
              ? <div className="flex items-center gap-1.5 text-success bg-success/15 px-2 py-0.5 rounded border border-success/30 font-medium">
                  <span className="material-symbols-outlined text-sm">check_circle</span>
                  <span>Compilado{okTargets.length ? ` para ${okTargets.join(', ')}` : ''}</span></div>
              : <div className="flex items-center gap-1.5 text-error bg-error/15 px-2 py-0.5 rounded border border-error/30 font-medium">
                  <span className="material-symbols-outlined text-sm">error</span>
                  <span>Falhou em {r.stage === 'check' ? 'verificar' : r.stage === 'test' ? 'testar' : 'compilar'}{r.errors.length ? ` · ${r.errors.length} erro(s)` : ''}</span></div>}
        {details && !building && (
          <button type="button" onClick={onToggle} className="text-secondary hover:underline flex items-center gap-0.5">
            <span className="material-symbols-outlined text-sm">{open ? 'expand_more' : 'expand_less'}</span>{open ? 'ocultar detalhes' : 'ver detalhes'}</button>)}
        <span className="text-outline">|</span>
        {history && <>{history}<span className="text-outline">|</span></>}
        <span className="text-on-surface-container-low">Atalho: <kbd className="px-1 py-0.5 bg-surface-container-high rounded border border-outline text-white">Ctrl+B</kbd></span>
      </div>
      {r?.finished && <span className="text-on-surface-container-low">{new Date(r.finished * 1000).toLocaleTimeString('pt-BR')}</span>}
    </div>
  )
}

/** Erros e avisos do compilador: abre sobre o rodapé quando o build falha. */
export function BuildDetails({ r, onJump }: { r: Report; onJump?: () => void }) {
  const diags = r.diagnostics.filter(d => d.severity !== 'note')
  return (
    <div className="max-h-[38vh] overflow-auto border-t border-outline bg-surface-container-low px-4 py-3 text-xs font-code space-y-2 shrink-0">
      {r.errors.length > 0 && <ul className="space-y-1 text-error">{r.errors.map((e, i) => <li key={i} className="whitespace-pre-wrap break-words">{e}</li>)}</ul>}
      {diags.length > 0 && (
        <ul className="space-y-0.5">{diags.map((d, i) => (
          <li key={i} onClick={() => { onJump?.(); setTimeout(() => revealLine(d.line), 50) }} title="ir para a linha"
            className={`cursor-pointer px-1.5 py-1 rounded hover:bg-surface-container-high ${d.severity === 'error' ? 'text-error' : 'text-warning'}`}>
            <span className="text-on-surface-container-low">{d.file}:{d.line}</span> {d.message}</li>))}</ul>)}
      {(r.targets ?? []).filter(t => !t.ok).map(t => <p key={t.target} className="text-error">{t.target}: {t.message}</p>)}
      {(r.checks ?? []).filter(c => !c.ok).map(c => <p key={c.name} className="text-error">{c.name}: {c.detail}</p>)}
    </div>
  )
}
