// Extra: firmware da GP-150. Fica fora do núcleo: apagar esta pasta e extras/firmware/ no backend tira a função
// (o menu some, e nada da biblioteca depende dela). Gera o firmware com os efeitos do SDK: ainda não está pronto.
import { useEffect, useState } from 'react'
import { Panel } from '../../ui/Shell'

type Status = {
  loaded: boolean; image: { name?: string; size?: number; sha256?: string; model?: string } | null
  flash_ready: boolean; pedal: { usb?: string | null; device?: string | null; error?: string; [k: string]: unknown }
  generate: { ready: boolean; why: string }
}
type FlashState = { state: 'idle' | 'running' | 'done' | 'failed'; events: { msg?: string; [k: string]: unknown }[]; error: string | null }

const btn = 'px-3.5 py-2 rounded font-label text-label-md font-semibold transition-colors disabled:opacity-50 disabled:pointer-events-none'

export default function FirmwareExtra() {
  const [st, setSt] = useState<Status | null>(null)
  const [flash, setFlash] = useState<FlashState | null>(null)
  const [err, setErr] = useState('')
  const [confirm, setConfirm] = useState('')

  const load = () => fetch('/api/extras/firmware').then(r => r.json()).then(setSt).catch(e => setErr(String(e)))
  useEffect(() => { load() }, [])
  useEffect(() => {
    if (flash?.state !== 'running') return
    const t = setInterval(() => fetch('/api/extras/firmware/flash').then(r => r.json()).then(setFlash), 1000)
    return () => clearInterval(t)
  }, [flash?.state])

  const upload = async (f?: File) => {
    if (!f) return
    setErr('')
    try {
      const r = await fetch('/api/extras/firmware', { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'x-tonefx-studio': '1' }, body: f })
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail?.message ?? `${r.status}`)
      load()
    } catch (e) { setErr((e as Error).message) }
  }
  const forget = async () => {
    await fetch('/api/extras/firmware', { method: 'DELETE', headers: { 'x-tonefx-studio': '1' } }); load()
  }
  const gravar = async () => {
    setErr('')
    const r = await fetch('/api/extras/firmware/flash', { method: 'POST', headers: { 'Content-Type': 'application/json', 'x-tonefx-studio': '1' }, body: JSON.stringify({ confirm }) })
    const body = await r.json().catch(() => ({}))
    if (!r.ok) { setErr(body.detail?.message ?? `${r.status}`); return }
    setFlash(body); setConfirm('')
  }

  return (
    <Panel className="flex flex-col gap-5">
      <div>
        <h3 className="text-headline-sm font-bold text-white flex items-center gap-2">
          <span className="material-symbols-outlined text-secondary">memory</span>Firmware da GP-150</h3>
        <p className="text-xs text-on-surface-container-low mt-1">Carregue o arquivo do firmware do seu pedal. Gravar no pedal exige confirmação.</p>
      </div>
      {err && <p role="alert" className="text-xs font-code text-error">{err}</p>}

      <div className="bg-surface-container border border-outline rounded-lg p-3.5 flex flex-col gap-2 text-xs font-code">
        <span className="text-label-md font-semibold text-white">Arquivo</span>
        {st?.loaded && st.image
          ? <p className="text-on-surface-container-low">{st.image.name ?? 'firmware'} · {st.image.size ? `${(st.image.size / 1024).toFixed(0)} KB` : ''}
              {st.image.sha256 && <span className="block truncate">sha256 {st.image.sha256}</span>}</p>
          : <p className="text-on-surface-container-low">Nenhum firmware carregado.</p>}
        <div className="flex items-center gap-3">
          <label className="text-secondary hover:underline cursor-pointer">
            <input type="file" accept=".bin" hidden onChange={e => upload(e.target.files?.[0])} />Carregar arquivo…</label>
          {st?.loaded && <button type="button" onClick={forget} className="text-on-surface-container-low hover:text-error">esquecer</button>}
        </div>
      </div>

      <div className="bg-surface-container border border-outline rounded-lg p-3.5 flex flex-col gap-2 text-xs font-code">
        <span className="text-label-md font-semibold text-white">Pedal</span>
        <p className="text-on-surface-container-low">{st?.pedal.usb || st?.pedal.device
          ? `conectado (${st.pedal.usb ?? 'MIDI'}${st.pedal.device ? `: ${st.pedal.device}` : ''})`
          : `não conectado${st?.pedal.error ? `: ${st.pedal.error}` : ''}`}</p>
        <div className="flex items-center gap-2">
          <input value={confirm} onChange={e => setConfirm(e.target.value)} placeholder="digite GRAVAR"
            className="bg-surface-container-high border border-outline text-white rounded px-2 py-1.5 focus:border-secondary focus:outline-none w-40" />
          <button type="button" onClick={gravar} disabled={!st?.loaded || confirm !== 'GRAVAR' || flash?.state === 'running'}
            className={`${btn} bg-error/80 hover:bg-error text-white`}>Gravar no pedal</button>
        </div>
        {!st?.flash_ready && <p className="text-warning">A gravação precisa dos arquivos de referência do teste (variáveis GP150_FLASH_CAPTURE e GP150_FLASH_REF_BIN).</p>}
        {flash && <ol className="mt-1 flex flex-col gap-0.5">{flash.events.map((e, i) => <li key={i} className="text-on-surface-container-low">{e.msg ?? JSON.stringify(e)}</li>)}
          {flash.error && <li className="text-error">{flash.error}</li>}</ol>}
      </div>

      <div className="bg-surface-container border border-outline rounded-lg p-3.5 text-xs font-code">
        <span className="text-label-md font-semibold text-white">Gerar com os efeitos da biblioteca</span>
        <p className="text-on-surface-container-low mt-1">{st?.generate.why ?? '…'}</p>
      </div>
    </Panel>
  )
}
