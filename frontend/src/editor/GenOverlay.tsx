// The animation laid over the top of the code while the AI writes it. The code keeps typing in the
// editor underneath; only the band at the top is covered, and clicks pass through except the button.
import { useEffect, useState } from 'react'
import type { Phase } from '../aiStream'
import { STAGES } from '../components/AiFeed'
import { FxAnim } from '../components/FxAnim'

/** As etapas da geração: a atual cresce (zoom) e as outras recuam. */
function Steps({ stage }: { stage: number }) {
  return (
    <ol className="flex items-center justify-center gap-2 py-3 font-code text-[11px]" aria-label="etapas da geração">
      {STAGES.map((label, i) => {
        const now = i === stage, done = i < stage
        return (
          <li key={label} aria-current={now ? 'step' : undefined}
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-md border whitespace-nowrap origin-center transition-transform duration-300 ease-out motion-reduce:transition-none ${
              now ? 'scale-125 z-10 mx-3 bg-tertiary/20 border-tertiary text-white font-semibold shadow-[0_0_14px_rgba(139,92,246,.45)]'
              : done ? 'scale-90 bg-surface-container-high/70 border-success/40 text-success'
              : 'scale-90 bg-surface-container-high/50 border-outline text-on-surface-container-low opacity-70'}`}>
            <span className={`w-4 h-4 rounded-full flex items-center justify-center text-[10px] font-bold shrink-0 ${
              now ? 'bg-tertiary text-white animate-pulse' : done ? 'bg-success/20' : 'bg-surface-container-high'}`}>
              {done ? <span className="material-symbols-outlined text-[12px]">check</span> : i + 1}</span>
            {label}
          </li>)
      })}
    </ol>
  )
}

export function GenOverlay({ phase, stage, label, title, startedAt, onCancel, cancelling }: {
  phase: Phase; stage: number; label: string; title: string; startedAt?: number; onCancel: () => void; cancelling: boolean
}) {
  const [t0] = useState(Date.now())
  const [now, setNow] = useState(Date.now())
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 500); return () => clearInterval(t) }, [])
  const sec = Math.max(0, Math.round((now - (startedAt ?? t0)) / 1000))
  return (
    <div className="genover" role="status" aria-live="polite">
      <FxAnim phase={phase} label={label} />
      <Steps stage={stage} />
      <div className="genover-bar">
        <span className="spark">✦</span>
        <b>{title}</b>
        <span className="muted small num">{Math.floor(sec / 60)}:{String(sec % 60).padStart(2, '0')}</span>
        <span className="grow" />
        <button className="btn danger small" onClick={onCancel} disabled={cancelling}>{cancelling ? 'Cancelando…' : 'Cancelar'}</button>
      </div>
    </div>
  )
}
