import type { FieldError } from '../api'

export type SaveStatus = 'saved' | 'saving' | 'unsaved' | 'error'

const field = (errs: FieldError[], f: string) => errs.find(e => e.field === f)?.message
const STATUS: Record<SaveStatus, [string, string]> = {
  saved: ['salvo', 'bg-success'], saving: ['salvando…', 'bg-warning animate-pulse'],
  unsaved: ['não salvo', 'bg-warning'], error: ['erro ao salvar', 'bg-error'],
}

/** Nome do efeito, editável: fica no cabeçalho global. */
export function NameField({ value, max, errs, onChange }: { value: string; max?: number; errs: FieldError[]; onChange: (n: string) => void }) {
  const err = field(errs, 'name')
  return (
    <input type="text" value={value} maxLength={max ?? 40} onChange={e => onChange(e.target.value)}
      aria-label="Nome do efeito" title={err ?? 'Editar o nome do efeito'}
      className={`bg-surface-container-low hover:bg-surface-container-high focus:bg-surface-container-high border rounded-md px-3 py-1.5 text-headline-sm font-semibold text-white tracking-tight focus:outline-none transition-colors duration-100 w-56 max-w-full ${err ? 'border-error' : 'border-outline focus:border-secondary'}`} />
  )
}

/** Publicar, Testar no Pedal e Build / Preview: ficam na barra do código. */
export function CodeActions({ aiActive, building, onBuild, onPedal, onPublish }: { aiActive: boolean; building: boolean; onBuild: () => void; onPedal: () => void; onPublish: () => void }) {
  return (
    <div className="flex items-center gap-2">
      <button type="button" onClick={onPublish} title="Publicar no marketplace (pelo SDK, com a sua conta)"
        className="inline-flex items-center gap-1.5 px-2.5 py-1 bg-surface-container-high hover:bg-outline border border-outline text-on-surface rounded text-label-md font-label transition-colors duration-100">
        <span className="material-symbols-outlined text-base text-secondary">storefront</span><span>Publicar</span>
      </button>
      <button type="button" onClick={onPedal} disabled={building || aiActive} title="Compilar e gravar o efeito no pedal conectado por USB"
        className="inline-flex items-center gap-1.5 px-2.5 py-1 bg-surface-container-high hover:bg-outline disabled:opacity-60 disabled:pointer-events-none border border-outline text-on-surface rounded text-label-md font-label whitespace-nowrap transition-colors duration-100">
        <span className="material-symbols-outlined text-base text-secondary">usb</span><span>Testar no Pedal</span>
      </button>
      <button type="button" onClick={onBuild} disabled={building || aiActive}
        title="Compilar o efeito e processar o áudio selecionado na aba Preview (Ctrl+B)"
        className="inline-flex items-center gap-2 px-3.5 py-1 bg-primary hover:bg-blue-600 active:scale-95 disabled:opacity-60 disabled:pointer-events-none text-white font-label text-label-md font-semibold rounded shadow-sm whitespace-nowrap transition-colors duration-100">
        <span className="material-symbols-outlined text-base">{building ? 'progress_activity' : 'play_circle'}</span>
        <span>{building ? 'Compilando…' : 'Build / Preview'}</span>
      </button>
    </div>
  )
}

/** Estado do salvamento, ou "IA escrevendo" enquanto o assistente trabalha. */
export function SaveState({ status, aiActive, onOpenAi }: { status: SaveStatus; aiActive: boolean; onOpenAi: () => void }) {
  const [label, dot] = STATUS[status]
  return aiActive
    ? <button type="button" onClick={onOpenAi} title="abrir o assistente"
        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-tertiary/15 text-purple-300 border border-tertiary/40 text-label-sm font-code hover:bg-tertiary/25 whitespace-nowrap">
        <i className="spin" /> IA escrevendo</button>
    : <span className="inline-flex items-center gap-1.5 text-label-sm text-on-surface-container-low font-code whitespace-nowrap">
        <span className={`w-1.5 h-1.5 rounded-full ${dot}`}></span>{label}</span>
}
