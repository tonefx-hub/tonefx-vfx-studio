import { useCallback, useEffect, useRef, useState } from 'react'
import '../ui/ui.css'
import { ApiError, api, type FieldError, type Manifest, type Project as P, type Pedal, type Report, type Sdk, type TestSettings } from '../api'
import { AiPanel } from '../components/AiPanel'
import { title as aiTitle } from '../components/AiFeed'
import { CEditor } from '../components/CEditor'
import { initial as aiInitial, terminal, useAiStream } from '../aiStream'
import { useFeature } from '../auth'
import { AppHeader, DeviceBadge, StudioNav } from '../ui/AppHeader'
import { McpConnection } from '../ui/McpConnection'
import { Shell } from '../ui/Shell'
import { GenOverlay } from './GenOverlay'
import { ParamsPanel } from './ParamsPanel'
import { BuildDetails, hasDetails, StatusBar } from './StatusBar'
import { PedalModal } from './PedalModal'
import { PublishPanel } from './PublishPanel'
import { TestPanel } from './TestPanel'
import { useLive } from './useLive'
import { CodeActions, NameField, SaveState, type SaveStatus } from './TopBar'

type Tab = 'params' | 'ai' | 'publish'
const AGENT: Record<string, string> = {      // the MCP tools that change or run an effect (mcp.py)
  save_effect: 'escrevendo', edit_effect: 'editando', validate_effect: 'conferindo', build_effect: 'compilando', test_effect: 'testando',
}
const same = (a: P, b: P) => a.source === b.source && JSON.stringify(a.manifest) === JSON.stringify(b.manifest)
type Mode = 'code' | 'test'   // what the left area shows: the C code or the audio test
const TABS: [Tab, string, string][] = [['ai', 'Assistente de IA', 'auto_awesome'], ['params', 'Parâmetros', 'tune'], ['publish', 'Publicação', 'storefront']]

// Tela do editor (#/p/<id>): código C à esquerda, abas à direita, estado do build no rodapé.
export function Editor({ id, back }: { id: string; back: () => void }) {
  const [p, setP] = useState<P | null>(null)
  const [sdk, setSdk] = useState<Sdk | null>(null)
  const [pedals, setPedals] = useState<Pedal[]>([])
  const [testSettings, setTestSettings] = useState<TestSettings>({ knobs: {}, recording: null })
  const [source, setSource] = useState('')
  const [manifest, setManifest] = useState<Manifest | null>(null)
  const [dirty, setDirty] = useState({ source: false, manifest: false })
  const [status, setStatus] = useState<SaveStatus>('saved')
  const [errs, setErrs] = useState<FieldError[]>([])
  const [report, setReport] = useState<Report | null>(null)
  const [building, setBuilding] = useState(false)
  const [processRequest, setProcessRequest] = useState(0)
  const [details, setDetails] = useState(false)
  const [cursor, setCursor] = useState<[number, number]>([1, 1])
  const [tab, setTab] = useState<Tab>('params')
  const [mode, setMode] = useState<Mode>('code')
  const [err, setErr] = useState('')
  const canMcp = useFeature('mcp')
  const [mcpOpen, setMcpOpen] = useState(false)
  const [workspace, setWorkspace] = useState('')
  const [pedalOpen, setPedalOpen] = useState(false)
  const openMcp = () => { setMcpOpen(true); api.health().then(h => setWorkspace(h.workspace)).catch(() => undefined) }
  const live = useRef({ source, manifest, dirty })
  const locked = useRef(false)                          // IA escrevendo ou projeto sendo relido: o editor não é do usuário
  live.current = { source, manifest, dirty }
  const base = useRef<P | null>(null)
  const theirs = useRef<P | null>(null)                 // o que o agente gravou enquanto havia algo por salvar aqui
  const [conflict, setConflict] = useState(false)
  const saving = useRef(false)
  const again = useRef(false)
  const refreshNow = useRef<() => void>(() => undefined)
  const take = useCallback((x: P) => {
    base.current = x; theirs.current = null; setConflict(false)
    setP(x); setSource(x.source); setManifest(x.manifest); setReport(x.report)
    setDirty({ source: false, manifest: false }); setStatus('saved'); setErrs([])
  }, [])

  // ---- AI assistant: one run at a time, followed over SSE; the editor is read-only while it writes
  const canAi = useFeature('ai')
  const [aiOn, setAiOn] = useState(false)
  const [aiNonce, setAiNonce] = useState(0)
  const [expect, setExpect] = useState<string | null>(null)
  const [available, setAvailable] = useState(true)
  const [cancelling, setCancelling] = useState(false)
  const [syncing, setSyncing] = useState(false)
  const ai = useAiStream(id, aiOn, aiNonce)
  const mine = expect !== null && ai.runId === expect
  const waiting = expect !== null && !(mine && terminal(ai.status))
  const aiActive = waiting || ai.status === 'running' || ai.status === 'queued'
  const view = expect !== null && !mine ? aiInitial : ai

  useEffect(() => {
    api.project(id).then(take).catch(e => setErr(e.message))
    api.sdk().then(setSdk).catch(() => undefined)
    api.pedals().then(setPedals).catch(() => setPedals([]))
  }, [id, take])

  // the AI writes into the code: bring it into view
  useEffect(() => { if (aiActive) setMode('code') }, [aiActive])
  useEffect(() => { setDetails(!!report && !report.ok && hasDetails(report)) }, [report])

  // on open: start the pending request, attach to a live run, or replay the last one
  const booted = useRef(false)
  useEffect(() => {
    if (!p || booted.current) return
    booted.current = true
    if (!p.ai || !canAi) return
    ;(async () => {
      try {
        const st = await api.aiState(id)
        setAvailable(st.available)
        if (st.running && st.run) { setExpect(st.run); setTab('ai'); setAiOn(true); return }
        if (st.ai?.status === 'pending') {
          setTab('ai')
          if (!st.available) return
          const r = await api.aiRun(id)
          setExpect(r.run); setAiOn(true)
          return
        }
        setAiOn(true)
      } catch (e) { setErr((e as Error).message) }
    })()
  }, [p, id, canAi])

  // our run ended: the server changed effect.c / manifest.json, take them. When the effect built, open Preview and process it
  const built = ai.status === 'done' && !!ai.final?.ok
  useEffect(() => {
    if (expect === null || !mine || !terminal(ai.status)) return
    setExpect(null); setCancelling(false); setSyncing(true)
    api.project(id).then(x => {
      take(x)
      if (built) { setMode('test'); setProcessRequest(request => request + 1) }
    }).catch(e => setErr(e.message)).finally(() => setSyncing(false))
  }, [ai.status, built, mine, expect, id, take])

  const save = useCallback(async (): Promise<boolean> => {
    const { source, manifest, dirty } = live.current
    if (!dirty.source && !dirty.manifest) return true
    if (theirs.current) return false                    // a pessoa ainda não escolheu entre a versão dela e a do agente
    setStatus('saving'); saving.current = true
    try {
      const x = await api.save(id, { source: dirty.source ? source : undefined, manifest: dirty.manifest ? manifest! : undefined })
      // o que foi digitado enquanto salvava continua por salvar (visto antes de trocar o estado)
      const sameSource = live.current.source === source, sameManifest = live.current.manifest === manifest
      setDirty(d => ({ source: d.source && !sameSource, manifest: d.manifest && !sameManifest }))
      setErrs([])
      base.current = x
      setP(x)
      // os knobs moram no C e o servidor mantém os dois lados iguais: pega o que mudou lá, sem apagar o que foi digitado agora
      if (sameSource) setSource(x.source)
      if (sameManifest && !x.manifest.params_error) setManifest(x.manifest)
      setStatus('saved')
      return true
    } catch (e) {
      if (e instanceof ApiError && e.fields.length) setErrs(e.fields)
      else setErr((e as Error).message)
      setStatus('error')
      return false
    } finally {
      saving.current = false
      if (again.current) { again.current = false; refreshNow.current() }
    }
  }, [id])

  // leaving by any link must not lose what is still waiting for the autosave
  useEffect(() => () => { void save() }, [save])

  // the effect changed on disk: our own save, or an agent connected through MCP. `base` is what this editor last read or wrote, so
  // the difference to it is the agent's. With something typed here still unsaved the person chooses, and the autosave waits
  const refresh = useCallback(async () => {
    if (locked.current) return
    if (saving.current) { again.current = true; return }
    try {
      const x = await api.project(id)
      if (locked.current || !base.current) return
      if (saving.current) { again.current = true; return }
      if (same(x, base.current)) { setReport(r => JSON.stringify(r) === JSON.stringify(x.report) ? r : x.report); setP(x); return }
      const { dirty } = live.current
      if (dirty.source || dirty.manifest) { theirs.current = x; setConflict(true) }
      else take(x)
    } catch { /* the studio may be closing: the stream reconnects and asks again */ }
  }, [id, take])
  refreshNow.current = refresh
  const agentTool = useLive(id, refresh)

  // autosave
  useEffect(() => {
    if (!dirty.source && !dirty.manifest) return
    setStatus('unsaved')
    if (conflict) return
    const t = setTimeout(save, 800)
    return () => clearTimeout(t)
  }, [source, manifest, dirty, save, conflict])

  const compile = useCallback(async (): Promise<boolean> => {
    if (building || aiActive) return false
    if (!(await save())) return false
    setBuilding(true); setErr('')
    try {
      const r = await api.build(id)
      setReport(r)
      setP(await api.project(id))
      return r.ok
    } catch (e) { setErr((e as Error).message); return false }
    finally { setBuilding(false) }
  }, [id, save, building, aiActive])

  // Build: compile, then open Preview and process its selected clip.
  const build = useCallback(async () => {
    if (!(await compile())) return
    setMode('test')
    setProcessRequest(request => request + 1)
  }, [compile])

  // Testar no Pedal: what goes to the pedal is always the code on the screen, so it compiles before asking for the slot.
  const testOnPedal = async () => { if (await compile()) setPedalOpen(true) }

  const askAi = useCallback(async (prompt: string) => {
    setErr('')
    if (!(await save())) throw new Error('save')
    try {
      const r = await api.aiRun(id, prompt)
      setExpect(r.run); setAiOn(true); setAiNonce(n => n + 1); setTab('ai')
      api.project(id).then(setP)
    } catch (e) { setErr((e as Error).message); throw e }
  }, [id, save])

  const cancelAi = async () => {
    setCancelling(true)
    try { await api.aiCancel(id) } catch (e) { setErr((e as Error).message); setCancelling(false) }
  }

  const edit = (m: Manifest) => { setManifest(m); setDirty(d => ({ ...d, manifest: true })) }

  if (err && !p) return (
    <Shell fill><div className="p-6 flex flex-col gap-3 items-start">
      <p className="text-sm font-code text-error">{err}</p>
      <button type="button" onClick={back} className="text-xs font-code text-secondary hover:underline">voltar para os efeitos</button></div></Shell>)

  if (!p || !manifest) return <Shell fill><p className="p-6 text-xs font-code text-on-surface-container-low">Carregando…</p></Shell>

  // what the editor shows: the file as the AI types it (a full Write), else the last snapshot, else the project
  const streaming = aiActive && view.code?.file === 'effect.c' && view.code.mode === 'write' && view.code.live
  locked.current = aiActive || syncing
  const shownCode = !aiActive && !syncing ? source : streaming ? view.code!.text : (view.files['effect.c'] ?? source)

  return (
    <Shell fill>
      <AppHeader icon="tune" badge="EDITOR" subtitle={canAi ? 'Editor de Efeitos em C & Assistente de IA' : 'Editor de Efeitos em C'}
        center={<div className="flex items-center gap-3 min-w-0">
          <NameField value={manifest.name} max={sdk?.limits.names.effect} errs={errs} onChange={name => edit({ ...manifest, name })} />
        </div>}>
        {pedals.filter(pedal => !p.pedals?.length || p.pedals.includes(pedal.id)).map(pedal => {
          const cpu = pedal.cpu?.startsWith('cortex_')
            ? `ARM Cortex-${pedal.cpu.slice(7).toUpperCase()}` : pedal.cpu
          const details = [cpu, pedal.rate ? `${pedal.rate / 1000} kHz Estéreo` : null].filter(Boolean).join(' · ')
          return <DeviceBadge key={pedal.id} text={`${pedal.title} SDK`} details={details} />
        })}
        {canMcp && <button type="button" onClick={openMcp} title="Conectar agente de IA (MCP) a este efeito"
          className="px-3.5 py-2 rounded-lg border border-outline bg-surface-container-low font-label text-xs font-semibold text-white hover:bg-surface-container-high transition-colors flex items-center gap-1.5">
          <span className="material-symbols-outlined text-sm text-secondary" aria-hidden="true">hub</span>MCP
        </button>}
        <StudioNav active="studio" extras={false} />
      </AppHeader>
      {mcpOpen && <McpConnection workspace={workspace} effect={{ id, name: manifest.name }} onClose={() => setMcpOpen(false)} />}
      {pedalOpen && <PedalModal pid={id} name={manifest.name} effectId={manifest.id} onClose={() => setPedalOpen(false)}
        pedals={pedals.filter(x => x.install && report?.targets?.some(t => t.ok && t.target === x.id))} />}
      {err && <p className="px-4 py-1.5 text-xs font-code text-error bg-error/10 border-b border-error/30">{err}</p>}

      {conflict && <div role="alert" className="px-4 py-2 text-xs text-white bg-warning/10 border-b border-warning/40 flex flex-wrap items-center gap-3">
        <span>O agente mudou este efeito enquanto você editava. Qual versão fica?</span>
        <button type="button" onClick={() => { if (theirs.current) take(theirs.current) }}
          className="px-2.5 py-1 rounded border border-outline hover:bg-surface-container-high">Usar a do agente</button>
        <button type="button" onClick={() => { base.current = theirs.current; theirs.current = null; setConflict(false) }}
          className="px-2.5 py-1 rounded border border-outline hover:bg-surface-container-high">Manter a minha</button>
      </div>}

      <div role="main" className="flex-1 flex flex-col lg:flex-row min-h-0 overflow-y-auto lg:overflow-hidden">
        {/* código C */}
        <section className="flex-1 flex flex-col border-r border-outline bg-[#070a0f] min-w-0 min-h-[60vh] lg:min-h-0">
          <div className="min-h-11 py-1 bg-surface-container-low border-b border-outline px-3 flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5 text-label-sm font-code text-on-surface-container-low select-none shrink-0">
            <div className="flex items-center gap-2 min-w-0">
              <div role="tablist" aria-label="Modo" className="flex bg-surface-container p-0.5 rounded border border-outline">
                {([['code', 'code', 'effect.c'], ['test', 'graphic_eq', 'Preview']] as [Mode, string, string][]).map(([m, icon, label]) => (
                  <button key={m} type="button" role="tab" aria-selected={mode === m} onClick={() => setMode(m)}
                    title={m === 'code' ? 'Código C do efeito' : 'Ouvir o efeito sobre um trecho de guitarra'}
                    className={`flex items-center gap-1.5 px-2.5 py-1 rounded transition-colors duration-100 ${mode === m ? 'bg-surface-container-high text-white font-medium' : 'text-on-surface-container-low hover:text-white'}`}>
                    <span className={`material-symbols-outlined text-sm ${mode === m ? 'text-secondary' : ''}`}>{icon}</span>{label}</button>))}
              </div>
              {!(agentTool && !aiActive) ? <SaveState status={status} aiActive={aiActive} onOpenAi={() => setTab('ai')} /> : <span role="status" className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-tertiary/15 text-purple-300 border border-tertiary/40 text-label-sm font-code whitespace-nowrap">
                <i className="spin" /> Agente {AGENT[agentTool] ?? 'trabalhando'}</span>}
            </div>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
              {mode === 'code' && <>
                <span className="hidden sm:inline">Ln {cursor[0]}, Col {cursor[1]}</span>
                {!agentTool && <span className="hidden sm:inline">UTF-8</span>}
              </>}
              <CodeActions aiActive={aiActive} building={building} onBuild={build} onPedal={testOnPedal} onPublish={() => setTab('publish')} />
            </div>
          </div>

          {/* o Monaco usa height:100%, que dentro de um item flex pode virar 0: ancora com absolute */}
          <div className={`relative flex-1 min-h-[50vh] lg:min-h-0 ${mode === 'code' ? '' : 'hidden'}`}>
            <div className="absolute inset-0">
              <CEditor value={shownCode} sdk={sdk} diagnostics={aiActive ? [] : report?.diagnostics ?? []}
                readOnly={aiActive || syncing} follow={streaming} onCursor={(l, c) => setCursor([l, c])}
                onChange={v => { if (locked.current) return; setSource(v); setDirty(d => ({ ...d, source: true })) }}
                onSave={save} onBuild={build} />
            </div>
            {aiActive && <GenOverlay phase={view.phase} stage={view.stage} label={`FX · ${manifest.name}`} title={aiTitle(view)}
              startedAt={view.startedAt} onCancel={cancelAi} cancelling={cancelling} />}
          </div>
          {/* o teste de áudio: mesma área do código, escolhida no seletor acima; fica montado para não perder o estado */}
          <div className={`flex-1 min-h-0 overflow-y-auto p-4 bg-surface-container-low ${mode === 'test' ? '' : 'hidden'}`}>
            <fieldset className="plain" disabled={aiActive}>
              <TestPanel pid={id} manifest={manifest} sdk={sdk} beforeRender={save}
                processRequest={processRequest}
                onSettings={setTestSettings}
                onBuild={r => { setReport(r); api.project(id).then(setP) }} />
            </fieldset>
          </div>
          {details && report && !building && <BuildDetails r={report} onJump={() => setMode('code')} />}
        </section>

        {/* abas */}
        <section className="w-full lg:w-[500px] flex flex-col bg-surface-container-low shrink-0 min-h-0">
          <nav className="flex border-b border-outline bg-surface-container px-2 pt-1 gap-1 overflow-x-auto shrink-0" role="tablist">
            {TABS.filter(([k]) => k !== 'ai' || canAi).map(([k, label, icon]) => {
              const on = tab === k
              return (
                <button key={k} type="button" role="tab" aria-selected={on} onClick={() => setTab(k)}
                  className={`flex items-center gap-1.5 px-3 py-2 text-label-sm font-label rounded-t border-b-2 whitespace-nowrap transition-colors duration-100 ${on ? 'border-primary text-secondary bg-surface-container-high/40 font-semibold' : 'border-transparent text-on-surface-container-low hover:text-white'}`}>
                  <span className={`material-symbols-outlined text-base ${k === 'ai' && !on ? 'text-tertiary' : ''}`}>{icon}</span>
                  <span>{label}</span>
                  {k === 'params' && errs.some(e => e.field.startsWith('params')) && <span className="w-1.5 h-1.5 rounded-full bg-error"></span>}
                  {k === 'ai' && aiActive && <i className="spin" />}
                </button>)
            })}
          </nav>

          <div className={`flex-1 min-h-0 ${tab === 'ai' ? 'flex flex-col overflow-hidden' : 'overflow-y-auto p-4'}`}>
            {tab === 'params' && (
              <fieldset className="plain" disabled={aiActive}>
                <ParamsPanel m={manifest} errs={errs} set={edit} sdk={sdk} />
              </fieldset>)}
            {tab === 'ai' && <AiPanel p={p} s={view} active={aiActive} cancelling={cancelling} available={available}
              onAsk={askAi} onCancel={cancelAi} goTab={() => setMode('test')} />}
            {tab === 'publish' && <PublishPanel pid={id} manifest={manifest} report={report} dirty={dirty.source || dirty.manifest} save={save}
              testSettings={testSettings} onProject={updated => {
                setP(updated); base.current = updated
                if (!live.current.dirty.source) setSource(updated.source)
                if (!live.current.dirty.manifest) setManifest(updated.manifest)
              }} />}
          </div>
        </section>
      </div>

      <StatusBar r={report} building={building} open={details} onToggle={() => setDetails(d => !d)} />
    </Shell>
  )
}
