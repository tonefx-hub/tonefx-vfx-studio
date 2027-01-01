import { useCallback, useEffect, useState } from 'react'
import { ApiError, api, type Pedal, type PedalSlot } from '../api'
import { Modal } from '../ui/Modal'

const ghost = 'px-4 py-2 rounded-lg border border-outline text-xs font-semibold text-on-surface hover:bg-surface-container-high disabled:opacity-50'
const primary = 'px-4 py-2 rounded-lg bg-primary hover:bg-blue-600 disabled:opacity-50 disabled:pointer-events-none text-white text-xs font-semibold inline-flex items-center gap-2'
const sameId = (a: string | null, b: string) => a !== null && Number(a) === Number(b)

/** Testar no Pedal: escolhe o slot do pedal conectado e grava nele o efeito já compilado. */
export function PedalModal({ pid, name, effectId, pedals, onClose }: {
  pid: string; name: string; effectId: string; pedals: Pedal[]; onClose: () => void
}) {
  const [target, setTarget] = useState(pedals[0]?.id ?? '')
  const pedal = pedals.find(p => p.id === target)
  const [slots, setSlots] = useState<PedalSlot[] | null>(null)
  const [slot, setSlot] = useState<number | null>(null)
  const [replace, setReplace] = useState<number[]>([])      // slots de outro efeito que a pessoa aceitou perder
  const [blocked, setBlocked] = useState<number[]>([])      // o que o pedal disse estar ocupado (um efeito grande usa vários slots)
  const [restart, setRestart] = useState(true)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [done, setDone] = useState<{ restarted: boolean; warning: string | null } | null>(null)

  const choose = (n: number) => { setSlot(n); setReplace([]); setBlocked([]); setErr('') }
  const read = useCallback(async () => {
    if (!target) return
    setSlots(null); setErr(''); setReplace([]); setBlocked([])
    try {
      const list = await api.pedalSlots(target)
      setSlots(list)
      // o slot onde este efeito já está; senão, o primeiro vazio
      setSlot((list.find(s => sameId(s.id, effectId)) ?? list.find(s => s.empty))?.slot ?? null)
    } catch (e) { setErr((e as Error).message) }
  }, [target, effectId])
  useEffect(() => { void read() }, [read])

  const mine = slots?.filter(s => sameId(s.id, effectId)).map(s => s.slot) ?? []
  const chosen = slots?.find(s => s.slot === slot)
  const updating = slot !== null && mine.includes(slot)
  const others = blocked.length ? blocked.filter(n => !mine.includes(n)) : chosen && !chosen.empty && !updating ? [chosen.slot] : []
  const agreed = others.every(n => replace.includes(n))
  const label = (n: number) => { const s = slots?.find(x => x.slot === n); return `slot ${n}${s?.name ? ` (${s.name})` : ''}` }

  const write = async () => {
    if (slot === null || !pedal) return
    setBusy(true); setErr('')
    try {
      setDone(await api.install(pid, { target, slot, replace: [...mine, ...replace], restart: restart && pedal.restart, yes: true }))
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) setBlocked(e.fields.map(f => Number(f.message)))
      setErr((e as Error).message)
    }
    setBusy(false)
  }

  return (
    <Modal label="Testar no Pedal" onClose={() => { if (!busy) onClose() }}>
      <div>
        <h3 className="text-headline-sm font-bold text-white flex items-center gap-2">
          <span className="material-symbols-outlined text-secondary" aria-hidden="true">usb</span>Testar no Pedal</h3>
        <p className="text-xs text-on-surface-container-low mt-1">Grava <b className="text-white">{name}</b> no pedal conectado por USB.</p>
      </div>

      {!pedal ? <p className="text-xs text-warning">Este efeito não foi compilado para um pedal que o Studio consegue gravar.</p>
        : done ? (
          <div role="status" className="text-xs flex flex-col gap-2">
            <p className="text-success flex items-center gap-1.5"><span className="material-symbols-outlined text-base" aria-hidden="true">check_circle</span>Gravado no slot {slot}.</p>
            <p className={done.warning ? 'text-warning' : 'text-on-surface'}>{done.warning
              ?? (done.restarted ? 'O pedal está reiniciando. Quando ele voltar, escolha o efeito na lista do bloco e toque.'
                : `${pedal.restart ? 'Reinicie' : 'Desligue e ligue'} o pedal para o efeito aparecer na lista do bloco.`)}</p>
          </div>)
        : <>
            {pedals.length > 1 && <label className="text-xs text-on-surface flex flex-col gap-1.5">Pedal
              <select value={target} disabled={busy} onChange={e => setTarget(e.target.value)}
                className="form-select bg-surface-container-high border border-outline text-white text-xs rounded px-3 py-2">
                {pedals.map(p => <option key={p.id} value={p.id}>{p.title}</option>)}</select></label>}
            {slots === null && !err && <p role="status" className="text-xs text-on-surface-container-low flex items-center gap-2"><i className="spin" />Lendo os slots do pedal…</p>}
            {slots && <label className="text-xs text-on-surface flex flex-col gap-1.5">Slot
              <select value={slot ?? ''} disabled={busy} onChange={e => choose(Number(e.target.value))}
                className="form-select bg-surface-container-high border border-outline text-white text-xs rounded px-3 py-2">
                {slot === null && <option value="">Escolha um slot…</option>}
                {slots.map(s => <option key={s.slot} value={s.slot}>
                  {s.slot} · {s.empty ? 'vazio' : `${s.name ?? 'ocupado'}${mine.includes(s.slot) ? ' (este efeito)' : ''}`}</option>)}</select></label>}
            {updating && <p className="text-xs text-on-surface-container-low">Este efeito já está no pedal: a versão antiga será substituída.</p>}
            {slots && !updating && mine.length > 0 && <p className="text-xs text-warning">
              Este efeito já está no slot {mine.join(', ')}. Com duas cópias, o pedal mostra só uma delas.</p>}
            {others.length > 0 && <label className="text-xs text-warning flex items-start gap-2">
              <input type="checkbox" checked={agreed} disabled={busy} onChange={e => setReplace(e.target.checked ? others : [])} className="mt-0.5" />
              <span>Substituir {others.map(label).join(', ')}. O que está lá será perdido.</span></label>}
            {slots && pedal.restart && <label className="text-xs text-on-surface flex items-start gap-2">
              <input type="checkbox" checked={restart} disabled={busy} onChange={e => setRestart(e.target.checked)} className="mt-0.5" />
              <span>Reiniciar o pedal depois de gravar, para o efeito aparecer na lista.
                <span className="block text-on-surface-container-low">Mudanças de preset não salvas no pedal serão perdidas.</span></span></label>}
            {busy && <p role="status" className="text-xs text-secondary flex items-center gap-2"><i className="spin" />Gravando… não desligue o pedal nem tire o cabo.</p>}
          </>}
      {err && <p role="alert" className="text-xs text-error">{err}</p>}

      <div className="flex justify-end gap-3 border-t border-outline pt-4">
        <button type="button" onClick={onClose} disabled={busy} className={ghost}>{done || !pedal ? 'Fechar' : 'Cancelar'}</button>
        {pedal && !done && (slots === null
          ? err && <button type="button" onClick={read} className={primary}>Tentar de novo</button>
          : <button type="button" onClick={write} disabled={busy || slot === null || !agreed} className={primary}>{updating ? 'Atualizar no pedal' : 'Gravar no pedal'}</button>)}
      </div>
    </Modal>
  )
}
