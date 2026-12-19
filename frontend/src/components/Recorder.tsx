// Records the DRY guitar from the pedal's USB input: pick the device and the channel (the pedal's
// Rec Mode decides which one carries the dry signal; 2 = R by convention), watch per-channel meters,
// record up to 30 s, send it as a mono float32 WAV.
import { useEffect, useRef, useState } from 'react'
import { api, type Recording } from '../api'

const MAX_S = 30
const RATE = 48000
const WORKLET = `
class Cap extends AudioWorkletProcessor {
  process(inputs) { const i = inputs[0]; if (i && i.length) this.port.postMessage(i.map(c => c.slice(0))); return true }
}
registerProcessor('fxs-cap', Cap)`

function wavMono(chunks: Float32Array[]): Blob {
  const n = chunks.reduce((a, c) => a + c.length, 0)
  const buf = new ArrayBuffer(44 + 4 * n)
  const v = new DataView(buf)
  const s = (o: number, t: string) => [...t].forEach((ch, i) => v.setUint8(o + i, ch.charCodeAt(0)))
  s(0, 'RIFF'); v.setUint32(4, 36 + 4 * n, true); s(8, 'WAVE'); s(12, 'fmt ')
  v.setUint32(16, 16, true); v.setUint16(20, 3, true); v.setUint16(22, 1, true)
  v.setUint32(24, RATE, true); v.setUint32(28, RATE * 4, true); v.setUint16(32, 4, true); v.setUint16(34, 32, true)
  s(36, 'data'); v.setUint32(40, 4 * n, true)
  const out = new Float32Array(buf, 44)
  let o = 0
  for (const c of chunks) { out.set(c, o); o += c.length }
  return new Blob([buf], { type: 'audio/wav' })
}

const dbfs = (x: number) => x > 0 ? 20 * Math.log10(x) : -120

function Meter({ label, peak, sel, onPick }: { label: string; peak: number; sel: boolean; onPick: () => void }) {
  const db = dbfs(peak)
  const w = Math.max(0, Math.min(100, (db + 60) / 60 * 100))
  return (
    <label className={`meter ${sel ? 'sel' : ''}`}>
      <input type="radio" checked={sel} onChange={onPick} />
      <span className="mlabel">{label}</span>
      <span className="mtrack"><span className={db > -1 ? 'clip' : db > -12 ? 'hot' : ''} style={{ width: `${w}%` }} /></span>
      <span className="num small">{db > -100 ? db.toFixed(0) : '−∞'} dB</span>
    </label>
  )
}

export function Recorder({ defaultChannel, onSaved, onClose }: {
  defaultChannel: number; onSaved: (r: Recording) => void; onClose: () => void
}) {
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([])
  const [dev, setDev] = useState('')
  const [chans, setChans] = useState(0)
  const [peaks, setPeaks] = useState<number[]>([])
  const [channel, setChannel] = useState(defaultChannel)
  const [state, setState] = useState<'idle' | 'rec' | 'done' | 'saving'>('idle')
  const [secs, setSecs] = useState(0)
  const [name, setName] = useState('')
  const [err, setErr] = useState('')
  const g = useRef<{ ctx?: AudioContext; stream?: MediaStream; chunks: Float32Array[]; rec: boolean; peak: number[]; ch: number }>(
    { chunks: [], rec: false, peak: [], ch: defaultChannel })
  g.current.ch = channel

  const supported = !!navigator.mediaDevices?.getUserMedia
  // device list (labels need a permission grant first)
  useEffect(() => {
    if (!supported) return
    (async () => {
      try {
        const s = await navigator.mediaDevices.getUserMedia({ audio: true }); s.getTracks().forEach(t => t.stop())
        const ins = (await navigator.mediaDevices.enumerateDevices()).filter(d => d.kind === 'audioinput')
        setDevices(ins)
        const gp = ins.find(d => /GP-?150|valeton/i.test(d.label) && !/monitor/i.test(d.label))
        setDev((gp ?? ins[0])?.deviceId ?? '')
      } catch (e) { setErr('Sem acesso ao microfone: ' + (e as Error).message) }
    })()
  }, [supported])

  // open the selected device and run the meters
  useEffect(() => {
    if (!dev) return
    let alive = true
    let raf = 0
    ;(async () => {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: {
          deviceId: { exact: dev }, channelCount: { ideal: 8 }, sampleRate: RATE,
          echoCancellation: false, noiseSuppression: false, autoGainControl: false } })
        if (!alive) { stream.getTracks().forEach(t => t.stop()); return }
        const ctx = new AudioContext({ sampleRate: RATE })
        await ctx.audioWorklet.addModule(URL.createObjectURL(new Blob([WORKLET], { type: 'text/javascript' })))
        const src = ctx.createMediaStreamSource(stream)
        const n = src.channelCount
        const node = new AudioWorkletNode(ctx, 'fxs-cap', { numberOfInputs: 1, numberOfOutputs: 0, channelCount: n,
          channelCountMode: 'explicit', channelInterpretation: 'discrete' })
        src.connect(node)
        g.current = { ...g.current, ctx, stream, peak: Array(n).fill(0) }
        setChans(n)
        if (g.current.ch > n) setChannel(Math.min(n, 2))
        node.port.onmessage = (e: MessageEvent<Float32Array[]>) => {
          const cur = g.current
          e.data.forEach((c, i) => { let p = cur.peak[i] ?? 0; for (const x of c) { const a = Math.abs(x); if (a > p) p = a } cur.peak[i] = p })
          if (cur.rec) {
            const c = e.data[cur.ch - 1]
            if (c) cur.chunks.push(c)
          }
        }
        const tick = () => {
          const cur = g.current
          setPeaks([...cur.peak]); cur.peak = cur.peak.map(p => p * 0.6)
          if (cur.rec) {
            const s = cur.chunks.reduce((a, c) => a + c.length, 0) / RATE
            setSecs(s)
            if (s >= MAX_S) { cur.rec = false; setState('done') }
          }
          raf = requestAnimationFrame(tick)
        }
        tick()
      } catch (e) { setErr('Não abriu o dispositivo: ' + (e as Error).message) }
    })()
    return () => {
      alive = false
      cancelAnimationFrame(raf)
      g.current.stream?.getTracks().forEach(t => t.stop())
      g.current.ctx?.close()
      g.current.rec = false
    }
  }, [dev])

  const start = () => { g.current.chunks = []; g.current.rec = true; setSecs(0); setState('rec') }
  const stop = () => { g.current.rec = false; setState('done') }
  const save = async () => {
    setState('saving'); setErr('')
    try {
      const r = await api.uploadRecording(wavMono(g.current.chunks), { name, channel, source: 'mic' })
      onSaved(r)
    } catch (e) { setErr((e as Error).message); setState('done') }
  }

  if (!supported) return (
    <div className="recorder">
      <p className="warn">O navegador só libera o microfone em <b>https</b> ou em <b>localhost</b>. Abra o fx-studio
        por http://localhost:8160, ou use “Enviar WAV”.</p>
      <button className="link" onClick={onClose}>fechar</button>
    </div>)

  const chLabel = (i: number) => `Canal ${i + 1}${chans === 2 ? (i ? ' (R)' : ' (L)') : ''}`
  return (
    <div className="recorder">
      <div className="row between"><b>Gravar trecho DRY</b><button className="link" onClick={onClose}>fechar</button></div>
      <select className="in" value={dev} onChange={e => setDev(e.target.value)} disabled={state === 'rec'}>
        {devices.map(d => <option key={d.deviceId} value={d.deviceId}>{d.label || 'entrada sem nome'}</option>)}
      </select>
      <div className="meters">
        {Array.from({ length: chans }, (_, i) =>
          <Meter key={i} label={chLabel(i)} peak={peaks[i] ?? 0} sel={channel === i + 1}
            onPick={() => state !== 'rec' && setChannel(i + 1)} />)}
      </div>
      <p className="muted small">Toque e veja qual canal se move com a guitarra seca (na pedaleira: Rec Mode do
        canal = Dry). O navegador entrega só os {chans || 2} primeiros canais da interface.</p>
      <div className="row">
        {state !== 'rec'
          ? <button className="btn rec" onClick={start} disabled={!chans || state === 'saving'}>● Gravar</button>
          : <button className="btn" onClick={stop}>■ Parar</button>}
        <span className="num">{secs.toFixed(1)} s / {MAX_S} s</span>
      </div>
      {state === 'done' || state === 'saving' ? (
        <div className="row">
          <input className="in" placeholder="nome do trecho" value={name} onChange={e => setName(e.target.value)} />
          <button className="btn" onClick={save} disabled={secs < 0.1 || state === 'saving'}>
            {state === 'saving' ? 'Salvando…' : 'Usar este trecho'}</button>
        </div>) : null}
      {err && <p className="err small">{err}</p>}
    </div>
  )
}
