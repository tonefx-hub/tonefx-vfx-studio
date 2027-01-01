// The generation screen's state: a pure reducer over the server's events (the same code replays a
// finished run), and the hook that feeds it from Server-Sent Events.
// Thinking is not part of the stream yet (the server does not forward it).
import { useEffect, useReducer } from 'react'
import type { Diagnostic, Usage } from './api'

export type AiEvent = { seq: number; ts: number; t: string; [k: string]: any }   // eslint-disable-line @typescript-eslint/no-explicit-any

export type Phase = 'understanding' | 'reading' | 'writing' | 'building' | 'fixing' | 'finishing' | 'done' | 'failed'
export type Sound = { peak_db: number | null; rms_db: number | null; diff_db: number | null; clipped: number | null }
export type BuildStep = {
  k: 'build'; n: number; ok: boolean; stage?: string; cost?: number | null; usage?: Usage | null
  errors: string[]; diagnostics: Diagnostic[]; sound?: Sound | null
}
export type Step =
  | { k: 'say'; text: string }
  | { k: 'tool'; id: string; name: string; label: string; state: 'run' | 'ok' | 'err' }
  | BuildStep
export type Final = {
  ok: boolean; name?: string; knobs: string[]; cost?: number | null; usage?: Usage | null
  summary?: string; seconds?: number; note?: string | null; stage?: string; errors: string[]
}
export type Status = 'connecting' | 'queued' | 'running' | 'done' | 'failed' | 'cancelled' | 'empty'
export type CodeView = { file: string; mode: 'write' | 'edit'; text: string; live: boolean }
export type GenState = {
  status: Status; runId?: string; prompt?: string; menu?: string; followup?: boolean; model?: string
  startedAt?: number; endedAt?: number; phase: Phase; stage: number
  steps: Step[]; code: CodeView | null; files: Record<string, string>
  builds: number; final?: Final; message?: string
}

export const terminal = (s: Status) => s === 'done' || s === 'failed' || s === 'cancelled' || s === 'empty'

export const initial: GenState = { status: 'connecting', phase: 'understanding', stage: 0, steps: [], code: null, files: {}, builds: 0 }

const VERB: Record<string, string> = { Read: 'Lendo', Write: 'Escrevendo', Edit: 'Editando', Bash: 'Executando', Glob: 'Procurando arquivos', Grep: 'Procurando no código' }
const MCP = 'mcp__tonefx-studio__'
const STUDIO: Record<string, string> = {                  // the Studio's own tools, MCP_READ in ai.py
  get_sdk: 'Consultando o SDK', list_pedals: 'Consultando as pedaleiras', list_templates: 'Consultando os modelos',
  list_effects: 'Consultando os efeitos', get_effect: 'Consultando um efeito', get_open_effect: 'Consultando o efeito aberto', list_recordings: 'Consultando os áudios de teste',
}
const verb = (name: string) => VERB[name] ?? (name.startsWith(MCP) ? STUDIO[name.slice(MCP.length)] : undefined) ?? name
const STAGE: Record<Phase, number> = { understanding: 0, reading: 0, writing: 1, fixing: 1, building: 2, finishing: 3, done: 4, failed: -1 }

function setPhase(s: GenState, phase: Phase): GenState {
  return { ...s, phase, stage: phase === 'failed' ? s.stage : STAGE[phase] }
}

function patchTool(steps: Step[], id: string, f: (t: Extract<Step, { k: 'tool' }>) => Partial<Extract<Step, { k: 'tool' }>>): Step[] {
  return steps.map(x => x.k === 'tool' && x.id === id ? { ...x, ...f(x) } : x)
}

export function apply(s: GenState, e: AiEvent): GenState {
  switch (e.t) {
    case 'empty': return { ...s, status: 'empty' }
    case 'queued': return { ...s, status: 'queued' }
    case 'start':
      return { ...initial, status: 'running', runId: e.run, prompt: e.prompt, menu: e.menu, followup: e.followup, startedAt: e.ts * 1000 }
    case 'init': return { ...s, model: e.model }
    case 'text': {
      const last = s.steps[s.steps.length - 1]
      if (last?.k === 'say') return { ...s, steps: [...s.steps.slice(0, -1), { k: 'say', text: last.text + e.delta }] }
      return { ...s, steps: [...s.steps, { k: 'say', text: e.delta }] }
    }
    case 'tool_start':      // the shell command is only known at tool_call: until then a neutral label and phase
      return { ...setPhase(s, e.name === 'Read' ? 'reading' : s.phase),
               steps: [...s.steps, { k: 'tool', id: e.id, name: e.name, label: e.name === 'Bash' ? 'Executando um comando' : verb(e.name), state: 'run' }] }
    case 'code_start':
      return { ...setPhase(s, 'writing'), code: { file: e.file, mode: e.mode, text: '', live: true } }
    case 'code':
      return s.code ? { ...s, code: { ...s.code, text: s.code.text + e.delta } } : s
    case 'tool_call': {
      const isBuild = e.name === 'Bash' && String(e.command ?? '').includes('vfx-sdk build')
      const label = e.name === 'Bash' ? (isBuild ? 'Compilando o efeito' : /^python3?\s/.test(String(e.command ?? '')) ? 'Analisando o áudio de referência (Python)' : /^vfx-sdk\s/.test(String(e.command ?? '')) ? `Usando o SDK (${String(e.command ?? '').split('\n')[0].slice(0, 60)})` : `Lendo arquivos (${String(e.command ?? '').split('\n')[0].slice(0, 60)})`)
        : e.name === 'Write' ? `Escrevendo ${e.file}${e.lines ? ` (${e.lines} linhas)` : ''}`
          : `${verb(e.name)} ${e.file ?? ''}`.trim()
      return { ...(isBuild ? setPhase(s, 'building') : e.name === 'Bash' ? setPhase(s, s.phase === 'understanding' ? 'reading' : s.phase) : s),
               steps: patchTool(s.steps, e.id, () => ({ label })) }
    }
    case 'tool_result':
      return { ...s, steps: patchTool(s.steps, e.id, () => ({ state: e.ok ? 'ok' : 'err' })),
               code: s.code && e.name !== 'Bash' && e.name !== 'Read' ? { ...s.code, live: false } : s.code }
    case 'file':
      return { ...s, files: { ...s.files, [e.file]: e.source },
               code: s.code && s.code.file === e.file ? { file: e.file, mode: 'write', text: e.source, live: false } : s.code }
    case 'build': {
      const b: BuildStep = { k: 'build', n: e.n, ok: e.ok, stage: e.stage, cost: e.cost, usage: e.usage,
                             errors: e.errors ?? [], diagnostics: e.diagnostics ?? [], sound: e.sound }
      // a passing build is not the end: the AI may keep editing. Only a failure changes the phase here
      return { ...(e.ok ? s : setPhase(s, 'fixing')), builds: e.n, steps: [...s.steps, b] }
    }
    case 'result': return setPhase(s, 'finishing')        // the AI is done: the server now brings the files in
    case 'final':
      return { ...setPhase(s, 'finishing'), final: { ok: e.ok, name: e.name, knobs: e.knobs ?? [],
        cost: e.cost, usage: e.usage, summary: e.summary, seconds: e.seconds, note: e.note, stage: e.stage, errors: e.errors ?? [] } }
    case 'end': {
      const st = e.status as Status
      return { ...setPhase(s, st === 'done' ? 'done' : 'failed'), status: st, message: e.message, endedAt: e.ts * 1000,
               code: s.code ? { ...s.code, live: false } : s.code }
    }
    default: return s
  }
}

type Action = { type: 'reset' } | { type: 'events'; evs: AiEvent[] }
const reduce = (s: GenState, a: Action): GenState =>
  a.type === 'reset' ? initial : a.evs.reduce(apply, s)

export function useAiStream(pid: string, enabled: boolean, nonce = 0): GenState {
  const [state, dispatch] = useReducer(reduce, initial)
  useEffect(() => {
    if (!enabled) return
    dispatch({ type: 'reset' })
    const es = new EventSource(`/api/projects/${pid}/ai/events`)
    let buf: AiEvent[] = []
    let raf = 0
    // bursts of code deltas are folded into one render per frame
    const flush = () => { raf = 0; const b = buf; buf = []; if (b.length) dispatch({ type: 'events', evs: b }) }
    es.onmessage = m => {
      const ev: AiEvent = JSON.parse(m.data)
      buf.push(ev)
      if (ev.t === 'end' || ev.t === 'empty') { flush(); es.close() }       // the server ends the stream: do not reconnect
      else if (!raf) raf = requestAnimationFrame(flush)
    }
    return () => { es.close(); cancelAnimationFrame(raf) }
  }, [pid, enabled, nonce])
  return state
}
