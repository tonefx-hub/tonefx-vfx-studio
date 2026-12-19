// The generation animation: a dry guitar-like signal flows into an effect box and comes out
// processed. The box reacts to what the AI is doing: understanding (idle pulse), writing (the output
// morphs), building (a scan line sweeps), fixing (red jitter), done (settles, green), failed (flat, red).
import { useEffect, useRef } from 'react'
import type { Phase } from '../aiStream'

type Targets = { drive: number; morph: number; scan: number; err: number; ok: number; amp: number }
const TARGET: Record<Phase, Targets> = {
  understanding: { drive: 0.05, morph: 0.1, scan: 0, err: 0, ok: 0, amp: 0.55 },
  reading:       { drive: 0.1,  morph: 0.2, scan: 0, err: 0, ok: 0, amp: 0.6 },
  writing:       { drive: 0.9,  morph: 1,   scan: 0, err: 0, ok: 0, amp: 0.8 },
  building:      { drive: 0.5,  morph: 0.4, scan: 1, err: 0, ok: 0, amp: 0.75 },
  fixing:        { drive: 0.6,  morph: 0.8, scan: 0, err: 1, ok: 0, amp: 0.7 },
  finishing:     { drive: 0.4,  morph: 0.2, scan: 1, err: 0, ok: 0, amp: 0.75 },
  done:          { drive: 0.35, morph: 0.1, scan: 0, err: 0, ok: 1, amp: 0.8 },
  failed:        { drive: 0,    morph: 0,   scan: 0, err: 1, ok: 0, amp: 0.05 },
}

const input = (u: number, t: number) =>                       // a plucked-string-ish mix of partials
  0.6 * Math.sin(2 * Math.PI * (3.2 * u - 0.55 * t)) + 0.28 * Math.sin(2 * Math.PI * (6.4 * u - 1.1 * t) + 1.3) +
  0.12 * Math.sin(2 * Math.PI * (9.6 * u - 1.65 * t) + 0.4)

export function FxAnim({ phase, label }: { phase: Phase; label: string }) {
  const ref = useRef<HTMLCanvasElement>(null)
  const ph = useRef(phase)
  ph.current = phase
  const state = useRef<{ cur: Targets; t0: number }>({ cur: { ...TARGET[phase] }, t0: performance.now() })

  useEffect(() => {
    const cv = ref.current!
    const g = cv.getContext('2d')!
    const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches
    const { cur, t0 } = state.current              // survives phase changes: transitions stay smooth
    let raf = 0
    let lastW = 0, lastH = 0

    const frame = (now: number) => {
      const t = reduce ? 1.2 : (now - t0) / 1000
      const dpr = devicePixelRatio || 1
      const W = cv.clientWidth, H = cv.clientHeight
      if (W !== lastW || H !== lastH) { cv.width = W * dpr; cv.height = H * dpr; lastW = W; lastH = H }
      g.setTransform(dpr, 0, 0, dpr, 0, 0)
      g.clearRect(0, 0, W, H)
      const css = getComputedStyle(cv)
      const col = (n: string) => css.getPropertyValue(n).trim() || '#888'
      const tg = TARGET[ph.current]
      for (const k of Object.keys(tg) as (keyof Targets)[]) cur[k] += (tg[k] - cur[k]) * (reduce ? 1 : 0.05)

      const mid = H / 2, A = H * 0.34 * cur.amp
      const bx0 = W * 0.4, bx1 = W * 0.6
      const jitter = cur.err * (Math.sin(t * 40) * 0.5 + Math.sin(t * 23.7) * 0.5)
      const accent = cur.err > 0.5 ? col('--err') : cur.ok > 0.5 ? col('--ok') : col('--accent')

      // wave = signal(u, t) -> y; the output is the same signal through a "drive" that changes shape
      const out = (u: number) => {
        const s = input(u, t)
        const gain = 1 + cur.drive * 5
        let y = Math.tanh(gain * s) / Math.tanh(gain)
        y *= 1 - 0.55 * cur.morph * (0.5 + 0.5 * Math.sin(2 * Math.PI * (0.9 * t + 2.3 * u)))
        y += 0.22 * cur.morph * Math.sin(2 * Math.PI * (12.8 * u - 2.2 * t) + 2 * Math.sin(t))
        return y * (1 - cur.err * 0.15 * Math.sin(t * 31 + u * 40)) + jitter * 0.08
      }
      const trace = (x0: number, x1: number, f: (u: number) => number, color: string, alpha: number, lw: number) => {
        g.beginPath()
        const n = Math.max(20, Math.floor((x1 - x0) / 2))
        for (let i = 0; i <= n; i++) {
          const x = x0 + (x1 - x0) * i / n
          const y = mid - A * f(x / W)
          i ? g.lineTo(x, y) : g.moveTo(x, y)
        }
        g.globalAlpha = alpha; g.strokeStyle = color; g.lineWidth = lw; g.lineJoin = 'round'; g.stroke()
        g.globalAlpha = 1
      }

      // baseline + the two waves, fading where they meet the box
      g.strokeStyle = col('--line'); g.lineWidth = 1
      g.beginPath(); g.moveTo(0, mid); g.lineTo(W, mid); g.stroke()
      trace(0, bx0, u => input(u, t), col('--muted'), 0.9, 2)
      trace(bx1, W, out, accent, 1, 2.4)

      // the box
      const bw = bx1 - bx0, bh = H * 0.78, by = mid - bh / 2
      const pulse = 0.5 + 0.5 * Math.sin(t * 2.2)
      g.globalAlpha = 0.10 + 0.10 * pulse * (1 - cur.ok)
      g.fillStyle = accent
      g.beginPath(); g.roundRect(bx0, by, bw, bh, 12); g.fill()
      g.globalAlpha = 1
      g.strokeStyle = accent; g.lineWidth = 2 + cur.ok
      g.beginPath(); g.roundRect(bx0, by, bw, bh, 12); g.stroke()
      // equalizer-like bars inside the box: they "work" while the AI writes
      const bars = 9
      for (let i = 0; i < bars; i++) {
        const bwid = bw / (bars * 1.8)
        const x = bx0 + bw * 0.12 + i * (bw * 0.76 / bars) + (bw * 0.76 / bars - bwid) / 2
        const level = 0.18 + 0.82 * Math.abs(Math.sin(t * (1.3 + i * 0.37) + i)) * (0.25 + 0.75 * cur.morph) + cur.ok * 0.1
        const h = bh * 0.38 * Math.min(1, level)
        g.globalAlpha = 0.35 + 0.4 * cur.morph
        g.fillStyle = accent
        g.fillRect(x, mid - h / 2 + 8, bwid, h)
      }
      g.globalAlpha = 1
      g.fillStyle = col('--fg'); g.font = '600 13px system-ui, sans-serif'; g.textAlign = 'center'
      g.fillText(label, (bx0 + bx1) / 2, by + 20)

      // scan line (building / finishing)
      if (cur.scan > 0.05) {
        const sx = bx0 + ((t * 0.55) % 1) * bw
        const grad = g.createLinearGradient(sx - 30, 0, sx + 4, 0)
        grad.addColorStop(0, 'transparent'); grad.addColorStop(1, accent)
        g.globalAlpha = 0.55 * cur.scan; g.fillStyle = grad
        g.fillRect(sx - 30, by + 2, 34, bh - 4)
        g.globalAlpha = 1
      }
      if (!reduce) raf = requestAnimationFrame(frame)
    }
    raf = requestAnimationFrame(frame)
    return () => cancelAnimationFrame(raf)
  }, [label, phase])      // a phase change restarts the loop (state is kept); with reduced motion it redraws once

  return <canvas ref={ref} className="fxanim" role="img" aria-label={`animação: ${label}`} />
}
