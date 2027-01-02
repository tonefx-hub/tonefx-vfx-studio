// "Preview": pick (or record / upload) a DRY clip, set the knobs, hear DRY vs effect.
// The render always uses the code on screen: the server rebuilds first when it changed.
import { useCallback, useEffect, useRef, useState } from 'react'
import { api, type Manifest, type Recording, type RenderResult, type Report, type Sdk, type TestSettings } from '../api'
import { Player, primeAudio } from '../components/Player'
import { Recorder } from '../components/Recorder'
import type { Param } from '../api'

/** how a knob's value reads on the screen: its option label, or the number with its unit */
const UNIT: Record<string, string> = { PERCENT: '%', DB: ' dB', MS: ' ms', HZ: ' Hz', DEGREES: '°', PAN: '', KHZ: ' kHz', S: ' s', NONE: '' }
export const knobText = (p: Param, v: number) => {
  if (p.options) return p.options[Math.round(v)] ?? String(v)
  const decimals = p.step < 1 ? (String(p.step).split('.')[1] ?? '').length : 0
  return `${v.toFixed(decimals)}${p.suffix ?? UNIT[p.unit ?? 'NONE'] ?? ''}`
}

const LAST_REC = 'fxs.lastRecording'
const store = {
  get: (k: string) => { try { return localStorage.getItem(k) } catch { return null } },
  set: (k: string, v: string) => { try { localStorage.setItem(k, v) } catch { /* private mode */ } },
}

const card = 'bg-surface-container border border-outline rounded-lg p-3.5'

export function TestPanel({ pid, manifest, beforeRender, onSettings, processRequest }: {
  pid: string; manifest: Manifest; sdk: Sdk | null; beforeRender: () => Promise<boolean>; onBuild: (r: Report) => void
  onSettings: (settings: TestSettings) => void
  processRequest: number
}) {
  const [recs, setRecs] = useState<Recording[]>([])
  const [rec, setRec] = useState<Recording | null>(null)
  const [dryCh, setDryCh] = useState(2)
  const [recording, setRecording] = useState(false)
  const [knobs, setKnobs] = useState<Record<string, number>>({})
  const [tail, setTail] = useState(1.5)
  const [res, setRes] = useState<RenderResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [waiting, setWaiting] = useState(false)     // um knob mexeu e o novo render ainda vai começar (debounce): o preview já fica em carregamento
  const [err, setErr] = useState('')
  const [upCh, setUpCh] = useState(2)
  const file = useRef<HTMLInputElement>(null)
  const queued = useRef(false)
  const autoPlay = useRef(false)
  const wantRender = useRef(false)
  const processedRequest = useRef(0)
  const [playToken, setPlayToken] = useState(0)
  useEffect(() => { onSettings({ knobs, recording: rec?.id ?? null }) }, [knobs, rec?.id, onSettings])

  const pick = useCallback(async (id: string) => {
    if (!id) { setRec(null); return }
    try { setRec(await api.recording(id)); store.set(LAST_REC, id) } catch (e) { setErr((e as Error).message) }
  }, [])
  const reload = useCallback(async (select?: string) => {
    const list = await api.recordings()
    setRecs(list)
    const want = select ?? store.get(LAST_REC)
    const id = list.find(r => r.id === want)?.id ?? list[0]?.id
    if (id) pick(id)
  }, [pick])
  useEffect(() => { reload(); api.config().then(c => { setDryCh(c.dry_channel); setUpCh(c.dry_channel) }) }, [reload])

  // knobs follow the manifest (defaults for new names, keep what the user set for known ones)
  const sig = manifest.params.map(p => `${p.name}:${p.min}:${p.max}:${p.default}:${p.options?.length ?? ''}`).join('|')
  useEffect(() => {
    setKnobs(k => Object.fromEntries(manifest.params.map(p =>
      [p.name, k[p.name] != null && k[p.name] >= p.min && k[p.name] <= p.max ? k[p.name] : p.default])))
  }, [sig])   // eslint-disable-line react-hooks/exhaustive-deps

  const render = useCallback(async () => {
    if (!rec) return
    if (busy) { queued.current = true; return }
    setBusy(true); setWaiting(false); setErr('')
    try {
      if (!(await beforeRender())) { setBusy(false); return }
      const r = await api.render(pid, { recording: rec.id, knobs, tail })
      if (!r.ok) { setErr(r.error ?? 'falhou'); autoPlay.current = false }
      else { setRes(r); if (autoPlay.current) { autoPlay.current = false; setPlayToken(t => t + 1) } }
    } catch (e) { setErr((e as Error).message); autoPlay.current = false }
    setBusy(false)
  }, [rec, busy, beforeRender, pid, knobs, tail])

  // Wait for the clip to load if needed, and for the knobs to match a manifest that has just changed (the AI may have
  // replaced them); render() queues the request when audio is already processing.
  const knobsReady = Object.keys(knobs).length === manifest.params.length
    && manifest.params.every(p => knobs[p.name] >= p.min && knobs[p.name] <= p.max)
  useEffect(() => {
    if (!rec || !knobsReady || processRequest === processedRequest.current) return
    processedRequest.current = processRequest
    void render()
  }, [processRequest, rec, knobsReady, render])

  // re-render shortly after a knob moves; one render at a time, the latest settings win
  const first = useRef(true)
  useEffect(() => {
    if (first.current) { first.current = false; return }
    if (!rec || !res) return
    setWaiting(true)
    const t = setTimeout(render, 300)
    return () => clearTimeout(t)
  }, [knobs, tail])   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (!busy && queued.current) { queued.current = false; render() } }, [busy, render])
  useEffect(() => { setRes(null); if (rec && wantRender.current) { wantRender.current = false; render() } }, [rec?.id])   // eslint-disable-line react-hooks/exhaustive-deps

  const upload = async (f?: File) => {
    if (!f) return
    setErr('')
    try { const r = await api.uploadRecording(f, { name: f.name.replace(/\.wav$/i, ''), channel: upCh, source: 'upload' }); reload(r.id) }
    catch (e) { setErr((e as Error).message) }
    if (file.current) file.current.value = ''
  }
  // escolher um trecho já processa com o efeito e toca o resultado
  const choose = (v: string) => {
    primeAudio(); autoPlay.current = true; wantRender.current = true
    if (v.startsWith('rec:')) { if (v.slice(4) === rec?.id) { wantRender.current = false; render() } else pick(v.slice(4)) }
  }
  const examples = recs.filter(r => r.source === 'example')
  const mine = recs.filter(r => r.source !== 'example')
  const selValue = rec ? `rec:${rec.id}` : ''
  const del = async () => {
    if (!rec || !confirm(`Apagar o trecho "${rec.name}"?`)) return
    await api.deleteRecording(rec.id); setRec(null); setRes(null); reload('')
  }
  const st = res?.stats
  const act = 'flex items-center gap-1 text-on-surface-container-low hover:text-white cursor-pointer transition-colors duration-100'

  return (
    // na área larga do editor: trecho, knobs e processar à esquerda, o preview à direita
    <div className="grid grid-cols-1 xl:grid-cols-2 gap-4 items-start">
     <div className="flex flex-col gap-4 min-w-0">
      {/* trecho DRY */}
      <div className={card}>
        <div className="flex items-center justify-between mb-2">
          <span className="text-label-md font-semibold text-white flex items-center gap-1.5">
            <span className="material-symbols-outlined text-base text-secondary">mic</span>Trecho DRY (guitarra limpa)</span>
          {rec && <span className="text-xs font-code text-on-surface-container-low">{rec.seconds.toFixed(1)} s · WAV</span>}
        </div>
        <div className="flex items-center gap-2 mb-2.5">
          <select value={selValue} onChange={e => choose(e.target.value)}
            className="form-select w-full bg-surface-container-high border border-outline text-white text-body-sm rounded px-3 py-2 focus:border-secondary focus:outline-none font-code cursor-pointer">
            {!rec && <option value="">Escolha um trecho…</option>}
            <optgroup label="Meus trechos">
              {mine.length ? mine.map(r => <option key={r.id} value={`rec:${r.id}`}>{r.name} · {r.seconds.toFixed(1)} s</option>)
                : <option disabled value="">(nenhum ainda: grave ou envie um WAV)</option>}
            </optgroup>
            <optgroup label="Exemplos do SDK">
              {examples.map(r => <option key={r.id} value={`rec:${r.id}`}>{r.name} · {r.seconds.toFixed(1)} s</option>)}</optgroup>
          </select>
          {rec && <button type="button" onClick={del} title="apagar trecho" className="p-1 text-on-surface-container-low hover:text-error">
            <span className="material-symbols-outlined text-base">delete</span></button>}
        </div>
        {rec && <p className="text-[11px] font-code text-on-surface-container-low mb-2">
          {{ mic: `gravado do canal ${rec.channel}`, upload: `WAV (canal ${rec.channel})`, example: 'guitarra do SDK (48 kHz)' }[rec.source]}
          {' '}· pico {rec.stats.peak_db ?? '−∞'} dBFS{rec.note ? ` · ${rec.note}` : ''}
          {rec.stats.peak_db != null && rec.stats.peak_db < -30 && <span className="text-warning"> · muito baixo: confira o canal</span>}</p>}
        <div className="flex items-center justify-between flex-wrap gap-y-2 text-xs pt-2 border-t border-outline/50">
          <div className="flex items-center gap-3 flex-wrap">
            <button type="button" onClick={() => setRecording(r => !r)} className="flex items-center gap-1 text-secondary hover:text-white font-medium transition-colors duration-100">
              <span className="w-2 h-2 rounded-full bg-error animate-pulse"></span>Gravar do áudio</button>
            <span className="text-outline">•</span>
            <button type="button" onClick={() => file.current?.click()} className={act}>
              <span className="material-symbols-outlined text-sm">upload_file</span>Enviar WAV</button>
            <label className="flex items-center gap-1 text-on-surface-container-low font-code text-[11px]">canal
              <select value={upCh} onChange={e => setUpCh(+e.target.value)}
                className="bg-surface-container-high border border-outline rounded px-1 py-0.5 text-white focus:outline-none">
                {[1, 2, 3, 4, 5, 6].map(c => <option key={c} value={c}>{c}</option>)}</select></label>
          </div>
        </div>
          <input ref={file} type="file" accept=".wav,audio/wav" hidden onChange={e => upload(e.target.files?.[0])} />
        {err && <p className="text-xs font-code text-error mt-1.5">{err}</p>}
        {recording && <div className="mt-3"><Recorder defaultChannel={dryCh} onClose={() => setRecording(false)}
          onSaved={r => { setRecording(false); reload(r.id) }} /></div>}
      </div>

      {/* knobs */}
      <div className={card}>
        <div className="flex items-center justify-between mb-3">
          <div className="flex items-center gap-1.5">
            <span className="material-symbols-outlined text-base text-warning">tune</span>
            <h4 className="text-label-md font-semibold text-white">Knobs do Efeito</h4>
          </div>
          <button type="button" onClick={() => setKnobs(Object.fromEntries(manifest.params.map(p => [p.name, p.default])))}
            className="text-xs text-secondary hover:underline font-code">Restaurar padrões</button>
        </div>
        <div className="space-y-3.5 font-code">
          {manifest.params.length === 0 && <p className="text-xs text-on-surface-container-low">Este efeito ainda não tem knobs (aba Parâmetros).</p>}
          {manifest.params.map(p => (
            p.options ? (
            <div key={p.name} className="flex items-center justify-between gap-3 text-xs">
              <span className="text-on-surface font-medium">{p.name}</span>
              <select aria-label={p.name} value={knobs[p.name] ?? p.default}
                onChange={e => setKnobs(k => ({ ...k, [p.name]: +e.target.value }))}
                className="bg-surface-container-high border border-outline text-white text-xs font-code rounded px-2 py-1 form-select focus:border-secondary focus:outline-none">
                {p.options.map((o, i) => <option key={i} value={i}>{o}</option>)}
              </select>
            </div>) :
            <div key={p.name}>
              <div className="flex justify-between text-xs mb-1">
                <span className="text-on-surface font-medium">{p.name}</span>
                <span className="text-secondary font-bold tabular-nums">{knobText(p, knobs[p.name] ?? p.default)}</span>
              </div>
              <div className="flex items-center gap-3">
                <input type="range" min={p.min} max={p.max} step={p.step} value={knobs[p.name] ?? p.default} aria-label={p.name}
                  onChange={e => setKnobs(k => ({ ...k, [p.name]: +e.target.value }))}
                  className="knob-range w-full h-1.5 bg-surface-container-high rounded-lg appearance-none cursor-pointer" />
                <span className="text-[10px] text-on-surface-container-low whitespace-nowrap">{knobText(p, p.min)}..{knobText(p, p.max)}</span>
              </div>
            </div>))}
          <div>
            <div className="flex justify-between text-xs mb-1">
              <span className="text-on-surface-container-low font-medium">Cauda</span>
              <span className="text-secondary font-bold tabular-nums">{tail.toFixed(1)} s</span>
            </div>
            <div className="flex items-center gap-3">
              <input type="range" min={0} max={5} step={0.5} value={tail} onChange={e => setTail(+e.target.value)} aria-label="cauda"
                className="knob-range w-full h-1.5 bg-surface-container-high rounded-lg appearance-none cursor-pointer" />
              <span className="text-[10px] text-on-surface-container-low whitespace-nowrap">0..5.0s</span>
            </div>
          </div>
        </div>
      </div>

      <div>
        <button type="button" onClick={render} disabled={!rec || busy}
          className="w-full py-2.5 bg-primary hover:bg-blue-600 disabled:opacity-50 disabled:pointer-events-none text-white font-label text-label-md font-semibold rounded flex items-center justify-center gap-2 shadow-sm transition-colors duration-100">
          <span className="material-symbols-outlined text-lg">{busy ? 'progress_activity' : 'equalizer'}</span>
          <span>{busy ? 'Processando…' : res ? 'Processar de novo' : 'Processar com o efeito atual'}</span>
        </button>
        {res && !busy && <p className="text-[11px] font-code text-on-surface-container-low mt-1.5 text-center">
          {res.cached ? 'do cache' : `${res.seconds ?? 0} s de áudio`}{res.rebuilt ? ' · recompilado' : ''}</p>}
        {err && <p className="text-xs font-code text-error mt-2">{err}</p>}
        {res?.nonfinite ? <p className="text-xs font-code text-error mt-2">{res.nonfinite} amostras NaN/inf com esses knobs (zeradas no preview)</p> : null}
        {st && st.clipped > 0 && <p className="text-xs font-code text-warning mt-2">Clipa: {st.clipped} amostras ≥ 0 dBFS (pico {st.peak_db} dB). Abaixe o nível do efeito.</p>}
      </div>

     </div>

      {/* comparação A/B */}
      <div className={`${card} relative overflow-hidden flex flex-col gap-3 min-w-0`} aria-busy={busy || waiting}>
        <span className="text-label-sm font-semibold text-white flex items-center gap-1.5">
            <span className="material-symbols-outlined text-base text-dsp-orange">headphones</span>Preview do Efeito
            {(busy || waiting) && <span className="ml-auto text-[11px] font-code font-normal text-secondary flex items-center gap-1.5"><i className="spin" />Processando…</span>}</span>
        {rec && rec.waveform
          ? <Player onNeedEffect={render} processing={busy} playToken={playToken} dryUrl={api.recordingAudio(rec.id)} dryPeaks={rec.waveform} dryDur={rec.seconds}
              wetUrl={res?.id ? api.renderAudio(pid, res.id) : null} wetPeaks={res?.waveform ?? null} wetDur={res?.seconds ?? 0} />
          : <p className="text-xs font-code text-on-surface-container-low">Escolha um trecho DRY para comparar.</p>}
        {st && <p className="text-[11px] font-code text-on-surface-container-low">efeito: pico {st.peak_db ?? '−∞'} dBFS · RMS {st.rms_db ?? '−∞'} dBFS
          · DRY: RMS {rec?.stats.rms_db ?? '−∞'} dBFS</p>}
        <p className="text-[11px] font-code text-on-surface-container-low">O preview roda o mesmo binário que vai para o pedal, no emulador da pedaleira.</p>
        {rec && (busy || waiting) && (
          <div role="status" aria-live="polite" className="absolute inset-0 z-10 bg-surface-container/60 backdrop-blur-[1.5px] flex items-center justify-center pointer-events-auto">
            <div className="flex items-center gap-2 px-3.5 py-2 rounded-lg bg-surface-container-high border border-outline shadow-lg text-xs font-code text-white">
              <span className="material-symbols-outlined text-base text-secondary animate-spin">progress_activity</span>Processando o efeito…
            </div>
            <div className="absolute inset-x-0 top-0 h-0.5 overflow-hidden"><div className="h-full w-1/3 bg-secondary/80 animate-pulse"></div></div>
          </div>)}
      </div>
    </div>
  )
}
