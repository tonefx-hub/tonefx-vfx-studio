import { useCallback, useEffect, useState } from 'react'
import { api, kb, type Pedal, type PedalBlock, type Reference, type Template } from '../api'
import { Modal } from '../ui/Modal'
import { ideasFor } from '../ideas'
import { ClaudeLogin } from '../ui/ClaudeLogin'
import { ReferenceField } from './ReferenceField'

// escala log (as janelas vão de 512 B a 4 MB), igual ao card de slot de antes
function SlotBar({ name, size, max, on }: { name: string; size: number; max: number; on: boolean }) {
  const w = size ? Math.max(4, 100 * Math.log2(1 + size) / Math.log2(1 + max)) : 0
  return (
    <div className="grid grid-cols-[44px_1fr_48px] items-center gap-2 py-0.5">
      <span className="text-on-surface-container-low">{name}</span>
      <div className="h-1.5 bg-surface-container-high rounded-full overflow-hidden">
        <div className={`h-full rounded-full ${on ? 'bg-secondary' : 'bg-primary'}`} style={{ width: `${w}%` }}></div>
      </div>
      <span className="text-right text-white tabular-nums whitespace-nowrap">{size ? kb(size) : '—'}</span>
    </div>
  )
}

// as três janelas do slot, como no card de antes: Código, OCRAM (fast) e SDRAM (large)
const windowsOf = (b: PedalBlock) => [b.code, b.memory.fast ?? 0, b.memory.large ?? 0]

// taxa de áudio da pedaleira: 44100 -> "44,1 kHz"
const khz = (rate: number) => `${(rate / 1000).toLocaleString('pt-BR')} kHz`

type Step = 1 | 2 | 3 | 4
const label = 'text-label-md font-semibold text-white uppercase tracking-wider font-code'
const ghost = 'px-4 py-2 bg-surface-container-high hover:bg-outline text-on-surface rounded text-label-md font-label transition-colors duration-100'
const primary = 'px-5 py-2 bg-primary hover:bg-blue-600 disabled:opacity-50 disabled:pointer-events-none text-white font-label text-label-md font-semibold rounded shadow-sm transition-colors duration-100 flex items-center gap-2'

// Novo efeito: pedaleira -> slot compatível -> ponto de partida (IA ou modelo) -> nome (e a descrição, se for a IA).
export function NewEffectModal({ initialTemplate, onCreated, onClose }: {
  initialTemplate: string; onCreated: (id: string) => void; onClose: () => void
}) {
  const [step, setStep] = useState<Step>(1)
  const [pedals, setPedals] = useState<Pedal[]>([])
  const [pedal, setPedal] = useState<Pedal | null>(null)
  const [block, setBlock] = useState<PedalBlock | null>(null)
  const [tpls, setTpls] = useState<Template[]>([])
  const [tpl, setTpl] = useState(initialTemplate === 'ai' ? 'blank' : initialTemplate)
  const [useAi, setUseAi] = useState(initialTemplate === 'ai')     // a IA: pelo botão da tela inicial, ou pelo cartão da etapa 3
  const [prompt, setPrompt] = useState('')
  const [title, setTitle] = useState('')
  const [docs, setDocs] = useState<Reference[]>([])
  const [audio, setAudio] = useState<Reference[]>([])
  const [uploading, setUploading] = useState(0)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [loginOpen, setLoginOpen] = useState(false)
  useEffect(() => {
    api.pedals().then(setPedals).catch(e => setErr(e.message))
    api.templates().then(setTpls).catch(e => setErr(e.message))
  }, [])
  const max = Math.max(1, ...(pedal?.blocks ?? []).flatMap(windowsOf))

  const chooseAi = async () => {
    setErr('')
    setBusy(true)
    try {
      await api.aiReady()
      setUseAi(true)
      setStep(4)
    } catch (e) {
      const message = (e as Error).message
      if (message.includes('not signed in')) setLoginOpen(true)
      else setErr(message)
    }
    finally { setBusy(false) }
  }

  // para onde dá para ir com o que já foi escolhido; a 4 pela primeira vez confere se a IA está pronta
  const reachable = (n: Step) => n === 1 || (n === 2 ? !!pedal : !!block)
  const goTo = (n: Step) => {
    if (n === step || busy || !reachable(n)) return
    setErr('')
    if (n === 4 && !useAi) chooseAi()
    else setStep(n)
  }
  const onUploading = useCallback((d: number) => setUploading(n => n + d), [])

  const create = async () => {
    setErr('')
    if (!title.trim()) { setErr('Dê um nome ao efeito.'); return }
    if (useAi && !prompt.trim()) { setErr('Descreva o efeito que você quer.'); return }
    setBusy(true)
    try {
      onCreated((await api.create({
        title, template: useAi ? 'blank' : tpl, pedal: pedal?.id, block: block?.block,
        prompt: useAi ? prompt : undefined,
        references: useAi ? [...docs, ...audio].map(r => r.id) : undefined,
      })).id)
    } catch (e) { setErr((e as Error).message); setBusy(false) }
  }

  const heads: Record<Step, [string, string]> = {
    1: ['Novo Efeito para sua Pedaleira', 'Escolha a pedaleira. Os slots mostram só o que ela aceita.'],
    2: ['Slot do efeito', `Onde o efeito fica na ${pedal?.title ?? 'pedaleira'}.`],
    3: ['Ponto de partida', `Como o efeito de ${block?.menu ?? 'slot'} começa: pela IA, em branco ou a partir de um modelo pronto.`],
    4: ['Descreva o efeito', 'Conte o som que você quer. A IA escreve o código em C, compila e corrige até passar nos testes.'],
  }
  const stepper: [Step, string][] = [[1, 'Pedaleira'], [2, 'Slot'], [3, 'Ponto de partida'], [4, 'Descrição (IA)']]

  const nameField = (
    <div className="flex-1 max-w-sm">
      <label htmlFor="fx-name" className="text-xs text-on-surface-container-low block mb-1 font-code">Nome do efeito:</label>
      <input id="fx-name" type="text" placeholder="Ex: Soft Drive" maxLength={40} value={title} onChange={e => setTitle(e.target.value)}
        onKeyDown={e => e.key === 'Enter' && !busy && uploading === 0 && (step === 4 || !useAi) && create()}
        className="form-input w-full bg-surface-container-high border border-outline text-white text-body-sm font-code rounded px-3 py-1.5 focus:border-secondary focus:outline-none" />
    </div>
  )

  return (
    <Modal label="Novo efeito" onClose={() => { if (!loginOpen) onClose() }} width="max-w-4xl">
      {loginOpen && <ClaudeLogin onClose={() => setLoginOpen(false)}
        onReady={() => { setLoginOpen(false); setUseAi(true); setStep(4) }} />}
      <div className="flex items-center justify-between border-b border-outline pb-4">
        <div>
          <h2 className="text-headline-md font-bold text-white">{heads[step][0]}</h2>
          <p className="text-body-sm text-on-surface-container-low">{heads[step][1]}</p>
        </div>
        <button type="button" onClick={onClose} aria-label="Fechar" className="text-on-surface-container-low hover:text-white p-1 rounded hover:bg-surface-container-high transition-colors duration-100">
          <span className="material-symbols-outlined text-xl">close</span>
        </button>
      </div>

      {/* etapas: clicáveis assim que o que vem antes foi escolhido; a 4ª leva à IA */}
      <ol className="flex items-center gap-1.5 sm:gap-2 font-code text-xs -my-2">
        {stepper.map(([n, name], i) => {
          const open = reachable(n)
          const now = n === step
          const done = n < step
          return (
            <li key={n} className="flex items-center gap-2">
              {i > 0 && <span className="w-3 sm:w-6 h-px bg-outline"></span>}
              <button type="button" onClick={() => goTo(n)} disabled={!open || busy} aria-current={now ? 'step' : undefined} aria-label={`Etapa ${n}: ${name}`}
                title={open ? undefined : pedal ? 'Escolha o slot primeiro' : 'Escolha a pedaleira primeiro'}
                className={`group flex items-center gap-2 rounded py-1 ${open ? 'cursor-pointer' : 'opacity-40 cursor-not-allowed'}`}>
              <span className={`w-5 h-5 rounded-full flex items-center justify-center text-[11px] font-bold ${now ? 'bg-primary text-white' : done ? 'bg-success/20 text-success border border-success/40' : 'bg-surface-container-high text-on-surface-container-low border border-outline'}`}>
                {done ? <span className="material-symbols-outlined text-[13px]">check</span> : n}</span>
              <span className={now ? 'text-white font-semibold' : `text-on-surface-container-low hidden sm:inline ${open ? 'group-hover:text-white group-hover:underline' : ''}`}>{name}</span>
              </button>
            </li>)
        })}
      </ol>

      {step === 1 && (
        <>
          <div>
            <span className={`${label} block mb-3`}>1. Pedaleira</span>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 font-code text-xs">
              {pedals.map(p => {
                const on = pedal?.id === p.id
                return (
                  <button key={p.id} type="button" onClick={() => { if (!on) { setPedal(p); setBlock(null) } setStep(2) }} aria-pressed={on}
                    className={`p-3.5 text-left rounded-lg transition-colors duration-100 ${on ? 'bg-primary/10 border-2 border-primary' : 'bg-surface-container-low hover:bg-surface-container-high border border-outline cursor-pointer'}`}>
                    <div className={`font-bold text-sm mb-1 ${on ? 'text-secondary' : 'text-white'}`}>{p.title}</div>
                    <div className="text-on-surface-container-low">{p.blocks.length} slots · {p.rate ? khz(p.rate) : '—'}</div>
                  </button>)
              })}
              {pedals.length === 0 && <p className="text-on-surface-container-low">Nenhuma pedaleira no SDK instalado.</p>}
            </div>
          </div>
          <div className="border-t border-outline pt-4 flex items-center justify-end gap-3">
            <button type="button" onClick={onClose} className={ghost}>Cancelar</button>
          </div>
        </>)}

      {step === 2 && pedal && (
        <>
          <div>
            <span className={`${label} block mb-3`}>2. Slot compatível com a {pedal.title}</span>
            <div className="grid grid-cols-1 min-[420px]:grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3 font-code text-xs">
              {pedal.blocks.map(b => {
                const on = block?.block === b.block
                return (
                  <button key={b.block} type="button" onClick={() => { setBlock(b); setStep(useAi ? 4 : 3) }} aria-pressed={on}
                    title={`Slot ${b.menu}: o efeito é .block = VFX_${b.block}`}
                    className={`p-3 text-left rounded-lg transition-colors duration-100 ${on ? 'bg-primary/10 border-2 border-primary' : 'bg-surface-container-low hover:bg-surface-container-high border border-outline cursor-pointer'}`}>
                    <div className={`flex justify-between items-baseline font-bold text-sm mb-2 ${on ? 'text-secondary' : 'text-white'}`}>
                      <span>{b.menu}</span>
                      <span className={`font-normal text-xs ${on ? 'text-secondary' : 'text-on-surface-container-low'}`}>{b.block.toLowerCase()}</span>
                    </div>
                    <SlotBar name="Código" size={b.code} max={max} on={on} />
                    <SlotBar name="OCRAM" size={b.memory.fast ?? 0} max={max} on={on} />
                    <SlotBar name="SDRAM" size={b.memory.large ?? 0} max={max} on={on} />
                  </button>
                )
              })}
            </div>
          </div>
          <div className="border-t border-outline pt-4 flex items-center justify-end gap-3">
            <button type="button" onClick={() => setStep(1)} className={ghost}>Voltar</button>
          </div>
        </>)}

      {step === 3 && (
        <>
          <div>
            <span className={`${label} block mb-3`}>3. Ponto de Partida</span>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <button type="button" onClick={chooseAi} disabled={busy} aria-busy={busy} aria-pressed={useAi}
                className={`p-3.5 text-left rounded-lg cursor-pointer transition-colors duration-100 flex flex-col justify-between ${useAi ? 'bg-tertiary/10 border-2 border-tertiary' : 'bg-surface-container-low hover:bg-tertiary/10 border border-tertiary/40'}`}>
                <div>
                  <div className="flex items-center gap-1.5 text-purple-300 font-bold text-body-md mb-1">
                    <span className="material-symbols-outlined text-base">auto_awesome</span><span>Descrever com IA</span></div>
                  <p className="text-xs text-on-surface-container-low">Conte o som que você quer: a IA escreve, compila e testa.</p>
                </div>
                <span className="text-[10px] text-purple-300 font-code mt-2">Recomendado</span>
              </button>
              {tpls.filter(t => !t.ai).map(t => {
                const on = !useAi && t.id === tpl
                return (
                  <button key={t.id} type="button" onClick={() => { setUseAi(false); setTpl(t.id) }} aria-pressed={on}
                    className={`p-3.5 text-left rounded-lg cursor-pointer transition-colors duration-100 flex flex-col justify-between ${on ? 'bg-primary/10 border-2 border-primary' : 'bg-surface-container-low hover:bg-surface-container-high border border-outline'}`}>
                    <div>
                      <h4 className="font-bold text-white text-body-md mb-1">{t.title}</h4>
                      <p className="text-xs text-on-surface-container-low">{t.description}</p>
                    </div>
                    <span className="text-[10px] text-on-surface-container-low font-code mt-2">{t.params.length ? `knobs: ${t.params.join(', ')}` : 'sem knobs'}</span>
                  </button>)
              })}
            </div>
          </div>
          <div className="border-t border-outline pt-4 flex flex-col gap-3">
            <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
              {nameField}
              <div className="flex items-center gap-3 self-end">
                <button type="button" onClick={() => setStep(2)} className={ghost}>Voltar</button>
                <button type="button" onClick={useAi ? chooseAi : create} disabled={busy} className={primary}>
                  <span className="material-symbols-outlined text-base">arrow_forward</span>{useAi ? 'Continuar com a IA' : busy ? 'Criando…' : 'Criar e abrir editor'}</button>
              </div>
            </div>
          </div>
        </>)}

      {step === 4 && (
        <>
          <div className="p-3 bg-surface-container-low border border-tertiary/40 rounded-lg">
            <label htmlFor="fx-prompt" className="text-xs font-semibold text-purple-300 flex items-center justify-between mb-1.5 font-code">
              <span>Descreva o efeito desejado:</span>
              <span className="text-on-surface-container-low">{prompt.length} / 2000 carac.</span>
            </label>
            <textarea id="fx-prompt" rows={5} maxLength={2000} value={prompt} onChange={e => setPrompt(e.target.value)} autoFocus
              placeholder={`Ex.: um ${block?.block.toLowerCase() ?? 'drive'} suave com tom e nível, que sature como uma válvula`}
              className="form-textarea w-full bg-surface-container-high border border-outline text-white text-xs font-code rounded p-2.5 focus:border-tertiary focus:outline-none" />
            <p className="text-[11px] font-code text-on-surface-container-low mt-2">
              A IA escreve para a {pedal?.title} no slot {block?.menu}.</p>
            <p className="text-[11px] font-code text-on-surface-container-low mt-2">Sugestões para o slot {block?.menu}:</p>
            <div className="flex flex-wrap gap-1.5 mt-1.5">
              {block && ideasFor(block.menu).map(i => (
                <button key={i} type="button" onClick={() => setPrompt(i)}
                  className="px-2 py-0.5 rounded bg-surface-container-high hover:bg-tertiary/20 border border-outline text-[11px] font-code text-purple-300 text-left transition-colors duration-100">{i}</button>))}
            </div>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <ReferenceField kind="document" title="Imagens de referência ou instruções" icon="description" hint="imagens, pdf ou txt, até 5 arquivos"
              accept="image/*,.pdf,.txt" max={5} files={docs} onChange={setDocs} onUploading={onUploading} />
            <ReferenceField kind="audio" title="Áudio de referência" icon="graphic_eq" hint="wav, mp3, flac ou ogg, até 60 MB"
              note="A IA não ouve o áudio: ela mede timbre, dinâmica e ecos. Guitarra isolada funciona melhor."
              accept=".wav,.mp3,.flac,.ogg" max={1} files={audio} onChange={setAudio} onUploading={onUploading} />
          </div>
          <div className="border-t border-outline pt-4 flex flex-col gap-3">
            <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
              {nameField}
              <div className="flex items-center gap-3 self-end">
                <button type="button" onClick={() => setStep(useAi && initialTemplate === 'ai' ? 2 : 3)} className={ghost}>Voltar</button>
                <button type="button" onClick={create} disabled={busy || uploading > 0} className={primary}>
                  <span className="material-symbols-outlined text-base">auto_awesome</span>{uploading > 0 ? 'Enviando anexos…' : busy ? 'Criando…' : 'Criar e gerar com a IA'}</button>
              </div>
            </div>
          </div>
        </>)}
      {err && <p role="alert" className="text-xs font-code text-error">{err}</p>}
    </Modal>
  )
}
