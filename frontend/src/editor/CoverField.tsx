import { useRef, useState } from 'react'
import { COLORS, COVER_MAX, coverPrompt, shrinkCover } from '../ui/cover'

/** A imagem do pedal na vitrine: gera o prompt para o ChatGPT, anexa a imagem pronta e mostra como ela fica (no máximo 250 px de altura). */
export function CoverField({ cover, setCover, name, slot, knobs }: {
  cover: string | null; setCover: (c: string | null) => void; name: string; slot: string; knobs: string[]
}) {
  const [color, setColor] = useState<string>(COLORS[0])
  const [copied, setCopied] = useState(false)
  const [err, setErr] = useState('')
  const [show, setShow] = useState(false)
  const file = useRef<HTMLInputElement>(null)
  const prompt = coverPrompt({ name, slot, knobs, color })
  const copy = async () => {
    try { await navigator.clipboard.writeText(prompt); setCopied(true); setTimeout(() => setCopied(false), 2000) } catch { setShow(true) }
  }
  const pick = async (f?: File) => {
    if (!f) return
    setErr('')
    try { setCover(await shrinkCover(f)) } catch (e) { setErr((e as Error).message) }
    if (file.current) file.current.value = ''
  }
  return (
    <div className="flex flex-col gap-2 bg-surface-container-low border border-outline rounded-md px-3 py-2.5">
      <span className="text-xs font-semibold text-white">Imagem do pedal (opcional)</span>
      <div className="flex gap-3 items-start">
        <div className="shrink-0 rounded-lg bg-surface-container border border-outline flex items-center justify-center overflow-hidden"
          style={{ width: 120, height: Math.min(COVER_MAX, 180) }}>
          {cover ? <img src={cover} alt={`Pedal ${name}`} className="max-w-full max-h-full object-contain" />
            : <span className="material-symbols-outlined text-3xl text-on-surface-container-low">image</span>}
        </div>
        <div className="flex flex-col gap-2 min-w-0 text-[11px] text-on-surface-container-low">
          <p>1. Copie o prompt e gere a imagem no ChatGPT (peça PNG com fundo transparente). 2. Anexe aqui o arquivo: ele é reduzido para no máximo {COVER_MAX} px de altura e a transparência é mantida. JPG não tem transparência.</p>
          <label className="flex items-center gap-2">Cor do pedal
            <select value={color} onChange={e => setColor(e.target.value)} aria-label="Cor do pedal"
              className="form-select bg-surface-container-high border border-outline text-white rounded px-2 py-1 text-xs focus:border-secondary focus:outline-none">
              {COLORS.map(c => <option key={c} value={c}>{c}</option>)}</select></label>
          <div className="flex flex-wrap gap-2">
            <button type="button" onClick={copy}
              className="px-3 py-1.5 rounded bg-surface-container-high hover:bg-surface-container-highest border border-outline text-white font-semibold flex items-center gap-1">
              <span className="material-symbols-outlined text-sm">{copied ? 'check' : 'content_copy'}</span>{copied ? 'Copiado' : 'Copiar prompt'}</button>
            <button type="button" onClick={() => setShow(s => !s)} className="px-2 py-1.5 text-secondary hover:underline">{show ? 'Esconder' : 'Ver o texto'}</button>
            <button type="button" onClick={() => file.current?.click()}
              className="px-3 py-1.5 rounded bg-primary hover:bg-blue-600 text-white font-semibold flex items-center gap-1">
              <span className="material-symbols-outlined text-sm">upload</span>{cover ? 'Trocar imagem' : 'Anexar imagem'}</button>
            {cover && <button type="button" onClick={() => setCover(null)} className="px-2 py-1.5 text-error hover:underline">Remover</button>}
            <input ref={file} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={e => pick(e.target.files?.[0])} />
          </div>
        </div>
      </div>
      {show && <textarea readOnly value={prompt} aria-label="Prompt da imagem" onFocus={e => e.currentTarget.select()}
        className="bg-surface-container border border-outline rounded-md px-3 py-2 text-[11px] text-white h-36 resize-none focus:outline-none" />}
      {err && <p role="alert" className="text-xs text-error">{err}</p>}
    </div>
  )
}
