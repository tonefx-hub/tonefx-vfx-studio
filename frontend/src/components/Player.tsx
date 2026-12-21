// A/B player: DRY and effect start together and only their gains switch, so A/B is instant and
// in sync. A new render swaps in at the same position (turn a knob while it loops).
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Modal } from '../ui/Modal'

type Peaks = [number, number][]
let shared: AudioContext | null = null
const actx = () => (shared ??= new AudioContext({ sampleRate: 48000 }))

async function load(url: string): Promise<AudioBuffer> {
  const r = await fetch(url)
  if (!r.ok) throw new Error(`áudio: ${r.status}`)
  return actx().decodeAudioData(await r.arrayBuffer())
}

function padTo(b: AudioBuffer, len: number): AudioBuffer {
  if (b.length >= len) return b
  const out = actx().createBuffer(b.numberOfChannels, len, b.sampleRate)
  for (let c = 0; c < b.numberOfChannels; c++) out.copyToChannel(b.getChannelData(c), c)
  return out
}

// o DRY cortado no tamanho do efeito: o preview do SDK ouve só os primeiros 30 s, e os dois têm de ter o mesmo tempo
function cropTo(b: AudioBuffer, len: number): AudioBuffer {
  if (b.length <= len) return b
  const out = actx().createBuffer(b.numberOfChannels, len, b.sampleRate)
  for (let c = 0; c < b.numberOfChannels; c++) out.copyToChannel(b.getChannelData(c).subarray(0, len), c)
  return out
}

// ---- average spectrum (Hann, 2048-point FFT, power averaged over the whole clip), computed in the browser
const N = 2048
const HANN = Float32Array.from({ length: N }, (_, i) => 0.5 - 0.5 * Math.cos(2 * Math.PI * i / N))
const BITREV = (() => { const r = new Uint16Array(N); for (let i = 0, b = Math.log2(N); i < N; i++) { let x = i, y = 0; for (let k = 0; k < b; k++) { y = (y << 1) | (x & 1); x >>= 1 } r[i] = y } return r })()
function fft(re: Float32Array, im: Float32Array) {
  for (let i = 0; i < N; i++) { const j = BITREV[i]; if (j > i) { [re[i], re[j]] = [re[j], re[i]]; [im[i], im[j]] = [im[j], im[i]] } }
  for (let len = 2; len <= N; len <<= 1) {
    const h = len >> 1, a = -2 * Math.PI / len
    for (let i = 0; i < N; i += len) for (let k = 0; k < h; k++) {
      const c = Math.cos(a * k), sn = Math.sin(a * k), p = i + k, q = p + h
      const tr = re[q] * c - im[q] * sn, ti = re[q] * sn + im[q] * c
      re[q] = re[p] - tr; im[q] = im[p] - ti; re[p] += tr; im[p] += ti
    }
  }
}
function spectrum(b: AudioBuffer): Float32Array {            // N/2 bins, dB relative to a full-scale sine
  const x = b.getChannelData(0), bins = N / 2, acc = new Float64Array(bins)
  const hop = Math.max(N / 2, Math.floor((x.length - N) / 400)), re = new Float32Array(N), im = new Float32Array(N)
  let n = 0
  for (let o = 0; o + N <= x.length; o += hop, n++) {
    for (let i = 0; i < N; i++) { re[i] = x[o + i] * HANN[i]; im[i] = 0 }
    fft(re, im)
    for (let k = 0; k < bins; k++) acc[k] += re[k] * re[k] + im[k] * im[k]
  }
  const out = new Float32Array(bins)
  for (let k = 0; k < bins; k++) out[k] = 10 * Math.log10((acc[k] / Math.max(n, 1)) * 4 / (N * N * 0.375) + 1e-12)
  return out
}

// ---- spectrogram: the same FFT per frame (time x frequency x dB), cached per buffer
type Sgram = { frames: Float32Array[]; hop: number; dur: number }   // hop and dur in seconds
const SG = new WeakMap<AudioBuffer, Sgram>()
function spectrogram(b: AudioBuffer): Sgram {
  const hit = SG.get(b)
  if (hit) return hit
  const x = b.getChannelData(0), bins = N / 2, re = new Float32Array(N), im = new Float32Array(N)
  const hop = Math.max(N / 2, Math.floor((x.length - N) / 600))   // at most ~600 frames
  const frames: Float32Array[] = []
  for (let o = 0; o + N <= x.length; o += hop) {
    for (let i = 0; i < N; i++) { re[i] = x[o + i] * HANN[i]; im[i] = 0 }
    fft(re, im)
    const f = new Float32Array(bins)
    for (let k = 0; k < bins; k++) f[k] = 10 * Math.log10((re[k] * re[k] + im[k] * im[k]) * 4 / (N * N * 0.375) + 1e-12)
    frames.push(f)
  }
  const out = { frames, hop: hop / b.sampleRate, dur: b.duration }
  SG.set(b, out)
  return out
}

// dark -> blue -> cyan -> orange -> white, as a 256-entry lookup table
const HEAT = (() => {
  const stops: [number, number[]][] = [[0, [5, 8, 14]], [0.2, [29, 47, 111]], [0.4, [59, 130, 246]], [0.6, [56, 189, 248]], [0.8, [251, 146, 60]], [1, [255, 247, 237]]]
  const lut = new Uint8ClampedArray(256 * 3)
  for (let i = 0; i < 256; i++) {
    const t = i / 255
    let j = 1; while (j < stops.length - 1 && t > stops[j][0]) j++
    const [t0, c0] = stops[j - 1], [t1, c1] = stops[j], u = (t - t0) / (t1 - t0)
    for (let c = 0; c < 3; c++) lut[i * 3 + c] = c0[c] + (c1[c] - c0[c]) * u
  }
  return lut
})()

const DRY_COLOR = '#3b82f6', FX_COLOR = '#f97316'      // spectrum: DRY blue, effect orange

function Spectrum({ dry, wet, mode }: { dry: Float32Array | null; wet: Float32Array | null; mode: 'A' | 'B' }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const cv = ref.current
    if (!cv) return
    const dpr = devicePixelRatio || 1
    const W = cv.clientWidth, H = cv.clientHeight
    cv.width = W * dpr; cv.height = H * dpr
    const g = cv.getContext('2d')!
    g.scale(dpr, dpr); g.clearRect(0, 0, W, H)
    const css = getComputedStyle(cv)
    const FMIN = 20, FMAX = 20000, DB0 = 0, DB1 = -100, padL = 30, padB = 14
    const X = (f: number) => padL + Math.log(f / FMIN) / Math.log(FMAX / FMIN) * (W - padL - 4)
    const Y = (d: number) => 4 + (DB0 - Math.max(DB1, Math.min(DB0, d))) / (DB0 - DB1) * (H - 4 - padB)
    g.font = '10px sans-serif'; g.fillStyle = css.getPropertyValue('--muted'); g.strokeStyle = css.getPropertyValue('--line'); g.lineWidth = 1
    for (const f of [50, 100, 200, 500, 1000, 2000, 5000, 10000]) {
      g.beginPath(); g.moveTo(X(f), 4); g.lineTo(X(f), H - padB); g.stroke()
      g.fillText(f >= 1000 ? `${f / 1000}k` : `${f}`, X(f) - 7, H - 3)
    }
    for (const d of [-20, -40, -60, -80]) { g.beginPath(); g.moveTo(padL, Y(d)); g.lineTo(W - 4, Y(d)); g.stroke(); g.fillText(`${d}`, 2, Y(d) + 3) }
    const line = (sp: Float32Array | null, color: string, active: boolean) => {
      if (!sp) return
      g.strokeStyle = color; g.lineWidth = active ? 2 : 1.2; g.globalAlpha = active ? 1 : 0.65; g.beginPath()
      const bw = 48000 / N
      let first = true
      for (let px = padL; px <= W - 4; px += 1.5) {                // one point per ~pixel, max of the bins under it
        const f0 = FMIN * Math.pow(FMAX / FMIN, (px - padL) / (W - padL - 4)), f1 = FMIN * Math.pow(FMAX / FMIN, (px + 1.5 - padL) / (W - padL - 4))
        const k0 = Math.min(sp.length - 1, Math.floor(f0 / bw)), k1 = Math.min(sp.length - 1, Math.max(k0, Math.floor(f1 / bw)))
        let m = -200; for (let k = k0; k <= k1; k++) m = Math.max(m, sp[k])
        if (first) { g.moveTo(px, Y(m)); first = false } else g.lineTo(px, Y(m))
      }
      g.stroke(); g.globalAlpha = 1
    }
    line(dry, DRY_COLOR, mode === 'A')
    line(wet, FX_COLOR, mode === 'B')
    let lx = W - 4
    for (const [t, c] of ((wet ? [['Efeito', FX_COLOR], ['DRY', DRY_COLOR]] : [['DRY', DRY_COLOR]]) as [string, string][])) {
      const w = g.measureText(t).width; lx -= w; g.fillStyle = c; g.fillText(t, lx, 14)
      lx -= 14; g.fillRect(lx, 8, 10, 3); lx -= 10
    }
  }, [dry, wet, mode])
  return <canvas ref={ref} className="wave spec" />
}

function Spectrogram({ sg, dur, pos, onSeek }: { sg: Sgram | null; dur: number; pos: number; onSeek: (t: number) => void }) {
  const ref = useRef<HTMLCanvasElement>(null)
  const cache = useRef<{ sg: Sgram | null; dur: number; w: number; h: number; img: HTMLCanvasElement } | null>(null)
  useEffect(() => {
    const cv = ref.current
    if (!cv) return
    const dpr = devicePixelRatio || 1
    const W = cv.clientWidth, H = cv.clientHeight
    cv.width = W * dpr; cv.height = H * dpr
    const g = cv.getContext('2d')!
    const css = getComputedStyle(cv)
    const padL = 30, FMIN = 20, FMAX = 20000, DB_LO = -100, DB_HI = -20
    const iw = Math.max(1, Math.floor((W - padL) * dpr)), ih = Math.max(1, Math.floor(H * dpr))
    let c = cache.current
    if (!c || c.sg !== sg || c.dur !== dur || c.w !== iw || c.h !== ih) {         // the heatmap is built once per signal and size
      const img = document.createElement('canvas'); img.width = iw; img.height = ih
      const ig = img.getContext('2d')!, data = ig.createImageData(iw, ih), px = data.data
      for (let i = 0; i < iw * ih; i++) { px[i * 4] = 5; px[i * 4 + 1] = 8; px[i * 4 + 2] = 14; px[i * 4 + 3] = 255 }
      if (sg && sg.frames.length) {
        const bw = 48000 / N, bins = sg.frames[0].length
        for (let y = 0; y < ih; y++) {
          const f = FMIN * Math.pow(FMAX / FMIN, 1 - y / Math.max(1, ih - 1))     // high frequencies on top
          const k = Math.min(bins - 1, Math.max(0, Math.round(f / bw)))
          for (let x = 0; x < iw; x++) {
            const fi = Math.floor((x / iw * dur) / sg.hop)
            if (fi >= sg.frames.length) break                                       // shorter than the other signal: stays blank
            const v = Math.max(0, Math.min(1, (sg.frames[fi][k] - DB_LO) / (DB_HI - DB_LO)))
            const o = (y * iw + x) * 4, l = Math.round(v * 255) * 3
            px[o] = HEAT[l]; px[o + 1] = HEAT[l + 1]; px[o + 2] = HEAT[l + 2]
          }
        }
      }
      ig.putImageData(data, 0, 0)
      c = cache.current = { sg, dur, w: iw, h: ih, img }
    }
    g.drawImage(c.img, padL, 0, W - padL, H)
    g.font = '10px sans-serif'; g.textBaseline = 'middle'
    for (const f of [50, 100, 200, 500, 1000, 2000, 5000, 10000]) {
      const y = H * (1 - Math.log(f / FMIN) / Math.log(FMAX / FMIN))
      g.fillStyle = css.getPropertyValue('--muted'); g.fillText(f >= 1000 ? `${f / 1000}k` : `${f}`, 2, y)
      g.fillStyle = 'rgba(255,255,255,.12)'; g.fillRect(padL, y, W - padL, 1)
    }
    g.fillStyle = css.getPropertyValue('--err')
    g.fillRect(padL + (W - padL) * Math.min(1, pos / Math.max(dur, 0.001)), 0, 1.5, H)
  }, [sg, dur, pos])
  return <canvas ref={ref} className="wave spec" style={{ cursor: 'crosshair' }} onClick={e => {
    const r = (e.target as HTMLCanvasElement).getBoundingClientRect()
    onSeek(Math.max(0, Math.min(1, (e.clientX - r.left - 30) / (r.width - 30))) * dur)
  }} />
}

function Progress({ pos, dur, onSeek }: { pos: number; dur: number; onSeek: (t: number) => void }) {
  return <div className="pbar" role="slider" aria-valuemin={0} aria-valuemax={dur} aria-valuenow={pos} title="posição"
    onClick={e => { const r = e.currentTarget.getBoundingClientRect(); onSeek((e.clientX - r.left) / r.width * dur) }}>
    <i style={{ width: `${Math.min(100, pos / Math.max(dur, 0.001) * 100)}%` }} /></div>
}

function Wave({ dry, wet, dryDur, wetDur, pos, onSeek, mode }: {
  dry: Peaks; wet: Peaks | null; dryDur: number; wetDur: number; pos: number; onSeek: (t: number) => void; mode: 'A' | 'B'
}) {
  const ref = useRef<HTMLCanvasElement>(null)
  const dur = Math.max(dryDur, wetDur, 0.001)
  useEffect(() => {
    const cv = ref.current
    if (!cv) return
    const dpr = devicePixelRatio || 1
    const W = cv.clientWidth, H = cv.clientHeight
    cv.width = W * dpr; cv.height = H * dpr
    const g = cv.getContext('2d')!
    g.scale(dpr, dpr)
    g.clearRect(0, 0, W, H)
    const css = getComputedStyle(cv)
    const draw = (p: Peaks, d: number, color: string, alpha: number) => {
      if (!p.length) return
      g.globalAlpha = alpha; g.fillStyle = color
      const w = W * d / dur
      p.forEach(([lo, hi], i) => {
        const x = i / p.length * w
        const y0 = H / 2 - Math.min(1, hi) * H / 2, y1 = H / 2 - Math.max(-1, lo) * H / 2
        g.fillRect(x, y0, Math.max(1, w / p.length), Math.max(1, y1 - y0))
      })
    }
    draw(dry, dryDur, css.getPropertyValue('--muted'), mode === 'A' ? 0.9 : 0.35)
    if (wet) draw(wet, wetDur, css.getPropertyValue('--accent'), mode === 'B' ? 0.85 : 0.3)
    g.globalAlpha = 1
    g.fillStyle = css.getPropertyValue('--err')
    g.fillRect(W * pos / dur, 0, 1.5, H)
  }, [dry, wet, dryDur, wetDur, pos, mode, dur])
  return <canvas ref={ref} className="wave" style={{ cursor: 'crosshair' }} onClick={e => {
    const r = (e.target as HTMLCanvasElement).getBoundingClientRect()
    onSeek((e.clientX - r.left) / r.width * dur)
  }} />
}

/** Gráfico com legenda e botão de zoom: o mesmo gráfico reaparece grande numa janela (segue tocando e o cursor continua válido). */
function Chart({ title, children, controls }: { title: string; children: () => ReactNode; controls?: { row: ReactNode; bar: ReactNode } }) {
  const [zoom, setZoom] = useState(false)
  return (
    <div className="chart">
      <span className="cap">{title}</span>
      <div className="relative">
        {children()}
        <button type="button" onClick={() => setZoom(true)} title="Ampliar" aria-label={`Ampliar: ${title}`}
          className="absolute bottom-[9px] right-1.5 cursor-zoom-in w-7 h-7 rounded bg-black/50 hover:bg-black/80 text-on-surface-variant hover:text-white flex items-center justify-center transition-colors">
          <span className="material-symbols-outlined text-base">zoom_in</span></button>
      </div>
      {zoom && <Modal label={title} width="max-w-6xl" onClose={() => setZoom(false)}>
        <div className="flex items-center gap-4">
          <h3 className="text-base font-semibold text-white shrink-0">{title}</h3>
          <div className="flex-1 min-w-0">{controls?.row}</div>      {/* the same play / A-B / loop / time controls, live, in the header */}
          <button type="button" onClick={() => setZoom(false)} aria-label="Fechar" className="text-on-surface-variant hover:text-white flex items-center shrink-0">
            <span className="material-symbols-outlined">close</span></button>
        </div>
        {controls?.bar}
        <div className="chart zoomed">{children()}</div>
      </Modal>}
    </div>
  )
}

/** Libera o áudio do navegador: chame dentro de um gesto do usuário (clique, seleção) antes de tocar algo depois. */
export const primeAudio = () => { actx().resume().catch(() => { /* */ }) }

export function Player({ dryUrl, dryPeaks, dryDur, wetUrl, wetPeaks, wetDur, onNeedEffect, processing, playToken }: {
  playToken?: number   // muda → toca o efeito assim que o próximo render chegar
  onNeedEffect?: () => void; processing?: boolean   // B asked for before the effect was processed: ask for it
  dryUrl: string; dryPeaks: Peaks; dryDur: number; wetUrl: string | null; wetPeaks: Peaks | null; wetDur: number
}) {
  const [mode, setMode] = useState<'A' | 'B'>('B')
  const [playing, setPlaying] = useState(false)
  const [loop, setLoop] = useState(true)
  const [pos, setPos] = useState(0)
  const [err, setErr] = useState('')
  const [bufs, setBufs] = useState<{ dry?: AudioBuffer; wet?: AudioBuffer }>({})
  const s = useRef<{
    dry?: AudioBuffer; dryFull?: AudioBuffer; wet?: AudioBuffer; nodes: AudioBufferSourceNode[]; gA?: GainNode; gB?: GainNode
    t0: number; off: number; playing: boolean; loop: boolean; mode: 'A' | 'B'; auto: boolean
  }>({ nodes: [], t0: 0, off: 0, playing: false, loop: true, mode: 'B', auto: false })
  s.current.loop = loop; s.current.mode = mode

  const spDry = useMemo(() => bufs.dry ? spectrum(bufs.dry) : null, [bufs.dry])
  const spWet = useMemo(() => bufs.wet ? spectrum(bufs.wet) : null, [bufs.wet])
  // the spectrogram follows A/B: DRY for A, the effect for B (once it exists)
  const sgSrc = mode === 'B' && bufs.wet ? bufs.wet : bufs.dry
  const sg = useMemo(() => sgSrc ? spectrogram(sgSrc) : null, [sgSrc])

  const length = () => Math.max(s.current.dry?.duration ?? 0, s.current.wet?.duration ?? 0)
  const now = () => {
    const c = s.current
    if (!c.playing) return c.off
    const t = c.off + actx().currentTime - c.t0
    const L = length()
    return c.loop && L ? t % L : Math.min(t, L)
  }

  const stopNodes = () => { s.current.nodes.forEach(n => { n.onended = null; try { n.stop() } catch { /* */ } }); s.current.nodes = [] }

  const startAt = (off: number) => {
    const c = s.current, ctx = actx()
    stopNodes()
    if (!c.dry) return
    const L = Math.max(c.dry.length, c.wet?.length ?? 0)
    c.gA ??= ctx.createGain(); c.gB ??= ctx.createGain()
    c.gA.connect(ctx.destination); c.gB.connect(ctx.destination)
    const mk = (b: AudioBuffer, gain: GainNode) => {
      const n = ctx.createBufferSource()
      n.buffer = padTo(b, L); n.loop = c.loop; n.connect(gain)
      n.start(0, Math.min(off, n.buffer.duration - 0.001))
      return n
    }
    c.nodes = [mk(c.dry, c.gA)]
    if (c.wet) c.nodes.push(mk(c.wet, c.gB))
    c.nodes[0].onended = () => { if (!s.current.loop) { s.current.playing = false; s.current.off = 0; setPlaying(false); stopNodes() } }
    c.t0 = ctx.currentTime; c.off = off; c.playing = true
    applyGains()
  }

  const applyGains = () => {
    const c = s.current, t = actx().currentTime
    const b = c.mode === 'B' && !!c.wet
    c.gA?.gain.setTargetAtTime(b ? 0 : 1, t, 0.005)
    c.gB?.gain.setTargetAtTime(b ? 1 : 0, t, 0.005)
  }

  useEffect(() => {
    load(dryUrl).then(b => {
      s.current.dryFull = b
      const d = s.current.wet ? cropTo(b, s.current.wet.length) : b
      s.current.dry = d; setBufs(x => ({ ...x, dry: d })); if (s.current.playing) startAt(now())
    }).catch(e => setErr(e.message))
  }, [dryUrl])   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!wetUrl) {
      s.current.wet = undefined
      if (s.current.dryFull) s.current.dry = s.current.dryFull
      setBufs(x => ({ ...x, wet: undefined, dry: s.current.dryFull ?? x.dry })); return
    }
    load(wetUrl).then(b => {
      s.current.wet = b
      const d = s.current.dryFull ? cropTo(s.current.dryFull, b.length) : s.current.dry
      if (d) s.current.dry = d
      setBufs(x => ({ ...x, wet: b, dry: d ?? x.dry }))
      if (s.current.auto && s.current.dry) { s.current.auto = false; setMode('B'); s.current.mode = 'B'; startAt(0); setPlaying(true) }   // escolheu um trecho: toca o efeito
      else if (s.current.playing) startAt(now())
    }).catch(e => setErr(e.message))
  }, [wetUrl])   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (playToken) s.current.auto = true }, [playToken])
  useEffect(applyGains, [mode])
  useEffect(() => { s.current.nodes.forEach(n => { n.loop = loop }) }, [loop])
  useEffect(() => {
    let raf = 0
    const tick = () => { setPos(now()); raf = requestAnimationFrame(tick) }
    tick()
    return () => { cancelAnimationFrame(raf); stopNodes(); s.current.playing = false }
  }, [])   // eslint-disable-line react-hooks/exhaustive-deps
  // keyboard: space = play/stop, A/B = switch (not while typing)
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const t = e.target
      if (t instanceof Element && t.closest('input, textarea, select, .monaco-editor')) return
      if (e.key === 'a' || e.key === 'A') setMode('A')
      else if (e.key === 'b' || e.key === 'B') chooseB()
      else if (e.key === ' ') { e.preventDefault(); toggle() }
    }
    addEventListener('keydown', on)
    return () => removeEventListener('keydown', on)
  })

  // B without a processed effect yet: switch to B and process it right away (the render swaps in when it arrives)
  const chooseB = () => { setMode('B'); if (!s.current.wet && !processing) onNeedEffect?.() }

  const toggle = async () => {
    await actx().resume()
    if (s.current.playing) { s.current.off = now(); s.current.playing = false; stopNodes(); setPlaying(false) }
    else { startAt(s.current.off >= length() - 0.01 ? 0 : s.current.off); setPlaying(true) }
  }
  const seek = (t: number) => { if (s.current.playing) startAt(t); else s.current.off = t; setPos(t) }

  // the transport (play/stop, A/B, loop, time, progress bar): above the charts and again inside a zoomed chart
  const row = (
      <div className="row">
        <button type="button" onClick={toggle} title={playing ? 'Parar (espaço)' : 'Tocar (espaço)'} aria-label={playing ? 'Parar' : 'Tocar'}
          className="w-8 h-8 shrink-0 rounded-full bg-primary hover:bg-secondary text-white flex items-center justify-center transition-colors duration-100">
          <span className="material-symbols-outlined text-lg">{playing ? 'stop' : 'play_arrow'}</span></button>
        <div className="ab">
          <button className={mode === 'A' || !wetUrl ? 'sel' : ''} onClick={() => setMode('A')} title="tecla A">A · DRY</button>
          <button className={mode === 'B' ? 'sel' : ''} onClick={chooseB} disabled={!wetUrl && !!processing}
            title={wetUrl ? 'tecla B' : 'tecla B: processa o efeito e toca'}>{!wetUrl && processing ? 'B · Processando…' : 'B · Efeito'}</button>
        </div>
        <label className="small"><input type="checkbox" checked={loop} onChange={e => setLoop(e.target.checked)} /> loop</label>
        <span className="grow" />
        <span className="num small muted">{pos.toFixed(1)} s</span>
      </div>
  )
  const bar = <Progress pos={pos} dur={Math.max(dryDur, wetDur)} onSeek={seek} />
  const controls = { row, bar }

  return (
    <div className="player">
      {row}
      {bar}
      {err && <p className="err small">{err}</p>}

      {/* os três gráficos, um sob o outro: onda, espectro médio e espectrograma (este segue o A/B) */}
      <Chart title="Forma de onda" controls={controls}>{() =>
        <Wave dry={dryPeaks} wet={wetPeaks} dryDur={dryDur} wetDur={wetDur} pos={pos} onSeek={seek} mode={wetUrl ? mode : 'A'} />}</Chart>
      <Chart title="Espectro médio (FFT)" controls={controls}>{() =>
        <Spectrum dry={spDry} wet={wetUrl ? spWet : null} mode={wetUrl ? mode : 'A'} />}</Chart>
      <Chart title={`Espectrograma · ${sgSrc === bufs.wet && bufs.wet ? 'Efeito' : 'DRY'}`} controls={controls}>{() =>
        <Spectrogram sg={sg} dur={Math.max(dryDur, wetDur)} pos={pos} onSeek={seek} />}</Chart>
    </div>
  )
}
