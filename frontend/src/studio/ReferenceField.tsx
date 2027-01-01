import { useRef, useState } from 'react'
import { api, kb, type Reference } from '../api'

/** Anexos do pedido à IA: clique ou arraste. Cada arquivo sobe e é conferido na hora; o efeito recebe os ids ao ser criado. */
export function ReferenceField({ kind, title, icon, hint, note, accept, max, files, onChange, onUploading }: {
  kind: Reference['kind']; title: string; icon: string; hint: string; note?: string; accept: string; max: number
  files: Reference[]; onChange: (update: (now: Reference[]) => Reference[]) => void; onUploading: (delta: 1 | -1) => void
}) {
  const input = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const [over, setOver] = useState(false)
  const [errs, setErrs] = useState<string[]>([])
  const full = files.length >= max

  const add = async (chosen: File[]) => {
    if (busy || !chosen.length) return
    const room = max - files.length
    const bad = chosen.length > room ? [max === 1 ? 'Só um arquivo: remova o atual para trocar.' : `No máximo ${max} arquivos.`] : []
    setErrs([]); setBusy(true); onUploading(1)
    for (const f of chosen.slice(0, room)) {
      try {
        const r = await api.addReference(f, kind)
        onChange(now => [...now, r])
      } catch (e) { bad.push(`${f.name}: ${(e as Error).message}`) }
    }
    setErrs(bad); setBusy(false); onUploading(-1)
  }
  const remove = (r: Reference) => {
    onChange(now => now.filter(x => x.id !== r.id))
    setErrs([])
    api.deleteReference(r.id).catch(() => undefined)       // o servidor apaga sozinho o que sobrar
  }

  return (
    <div onDragOver={e => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)}
      onDrop={e => { e.preventDefault(); setOver(false); add([...e.dataTransfer.files]) }}
      className={`p-3 rounded-lg border border-dashed flex flex-col gap-2 font-code transition-colors duration-100 ${over ? 'border-tertiary bg-tertiary/10' : 'border-outline bg-surface-container-low'}`}>
      <span className="text-xs font-semibold text-purple-300">{title} <span className="font-normal text-on-surface-container-low">(opcional)</span></span>
      {files.map(r => (
        <div key={r.id} className="flex items-center gap-2 text-xs text-white">
          <span className="material-symbols-outlined text-base text-purple-300">{icon}</span>
          <span className="truncate flex-1" title={r.name}>{r.name}</span>
          <span className="text-on-surface-container-low whitespace-nowrap">{kb(r.size)}</span>
          <button type="button" onClick={() => remove(r)} aria-label={`Remover ${r.name}`} className="text-on-surface-container-low hover:text-white flex">
            <span className="material-symbols-outlined text-base">close</span></button>
        </div>))}
      {!full && (
        <button type="button" onClick={() => input.current?.click()} disabled={busy} aria-label={`Adicionar: ${title}`}
          className="flex items-center gap-2 text-left text-xs text-on-surface-container-low hover:text-white">
          <span className="material-symbols-outlined text-base">upload_file</span>
          <span>{busy ? 'Enviando…' : <>Clique ou arraste: {hint}</>}</span>
        </button>)}
      <input ref={input} type="file" hidden accept={accept} multiple={max > 1} aria-label={title}
        onChange={e => { const chosen = [...(e.target.files ?? [])]; e.target.value = ''; add(chosen) }} />
      {note && <p className="text-[11px] text-on-surface-container-low">{note}</p>}
      {errs.map(e => <p key={e} role="alert" className="text-[11px] text-error break-words">{e}</p>)}
    </div>
  )
}
