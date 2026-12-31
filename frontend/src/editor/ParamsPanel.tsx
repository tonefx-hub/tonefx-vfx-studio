import { useEffect, useState } from 'react'
import type { FieldError, Manifest, Param, Sdk } from '../api'

const UNITS = ['NONE', 'PERCENT', 'DB', 'MS', 'HZ', 'DEGREES', 'PAN', 'KHZ', 'S']
const fe = (errs: FieldError[], f: string) => errs.find(e => e.field === f)?.message
const inp = 'w-full bg-surface-container-high border text-white text-xs font-code rounded px-2 py-1.5 focus:border-secondary focus:outline-none'
const lbl = 'text-[11px] text-on-surface-container-low font-code flex flex-col gap-1'

function Num({ v, on, err, step }: { v: number; on: (n: number) => void; err?: string; step?: number }) {
  const [txt, setTxt] = useState(String(v))
  useEffect(() => { if (Number(txt) !== v) setTxt(String(v)) }, [v])   // eslint-disable-line react-hooks/exhaustive-deps
  return <input className={`${inp} ${err ? 'border-error' : 'border-outline'}`} title={err} value={txt} step={step} type="number"
    onChange={e => { setTxt(e.target.value); if (e.target.value !== '' && !isNaN(+e.target.value)) on(+e.target.value) }} />
}

/** Aba Parâmetros: os knobs do efeito. Eles ficam no bloco `params[]` do código C (o SDK lê de lá). */
export function ParamsPanel({ m, set, errs, sdk }: { m: Manifest; set: (m: Manifest) => void; errs: FieldError[]; sdk: Sdk | null }) {
  const lim = sdk?.limits
  const max = lim?.params ?? 15
  const setP = (i: number, p: Partial<Param>) => set({ ...m, params: m.params.map((q, j) => j === i ? { ...q, ...p } : q) })
  const move = (i: number, d: number) => {
    const ps = [...m.params]; const j = i + d
    if (j < 0 || j >= ps.length) return
    ;[ps[i], ps[j]] = [ps[j], ps[i]]
    set({ ...m, params: ps })
  }
  const maxOpt = 16
  /** select = labels; the value is the option index, so min/max/step follow the list */
  const setOpts = (i: number, o: string[]) => {
    const d = Math.min(m.params[i].default, o.length - 1)
    setP(i, { options: o, min: 0, max: o.length - 1, step: 1, default: Math.max(0, d) })
  }
  return (
    <div className="flex flex-col gap-4">
      <div className="bg-surface-container border border-outline rounded-lg p-3.5 flex flex-col gap-3">
        <div className="flex items-center justify-between">
          <h4 className="text-label-md font-semibold text-white">Knobs do efeito ({m.params.length}/{max})</h4>
          <button type="button" disabled={m.params.length >= max}
            onClick={() => set({ ...m, params: [...m.params, { name: `Knob ${m.params.length + 1}`, min: 0, max: 100, step: 1, default: 50, unit: 'PERCENT' }] })}
            className="text-xs font-code text-secondary hover:underline disabled:opacity-40 disabled:no-underline flex items-center gap-0.5">
            <span className="material-symbols-outlined text-sm">add</span>knob</button>
        </div>
        <p className="text-body-sm text-on-surface-container-low">
          Os knobs aparecem no pedal e chegam ao código em <code>knobs[i]</code>, na ordem daqui. Nomes de até {lim?.names.param ?? 11} caracteres.</p>
        {m.params_error && <p className="text-xs font-code text-warning">Não consegui ler os knobs do código: {m.params_error}. Corrija o <code>params[]</code> no C.</p>}
        {fe(errs, 'params') && <p className="text-xs font-code text-error">{fe(errs, 'params')}</p>}
      </div>

      {m.params.map((p, i) => {
        const k = `params.${i}`
        const pe = errs.filter(e => e.field.startsWith(k + '.'))
        return (
          <div key={i} className={`p-2.5 bg-surface-container-high rounded border flex flex-col gap-2 ${pe.length ? 'border-error' : 'border-outline'}`}>
            <div className="flex items-center gap-2">
              <span className="text-xs font-code text-secondary shrink-0" title="índice em knobs[]">[{i}]</span>
              <input className={`${inp} bg-surface-container font-bold ${fe(errs, k + '.name') ? 'border-error' : 'border-outline'}`} maxLength={lim?.names.param}
                value={p.name} onChange={e => setP(i, { name: e.target.value })} aria-label={`nome do knob ${i}`} />
              <button type="button" title="subir" onClick={() => move(i, -1)} className="p-0.5 text-on-surface-container-low hover:text-white"><span className="material-symbols-outlined text-base">arrow_upward</span></button>
              <button type="button" title="descer" onClick={() => move(i, 1)} className="p-0.5 text-on-surface-container-low hover:text-white"><span className="material-symbols-outlined text-base">arrow_downward</span></button>
              <button type="button" title="remover" onClick={() => set({ ...m, params: m.params.filter((_, j) => j !== i) })} className="p-0.5 text-on-surface-container-low hover:text-error"><span className="material-symbols-outlined text-base">delete</span></button>
            </div>
            <label className={lbl}>tipo
              <select className={`${inp} form-select border-outline`} value={p.options ? 'select' : 'number'}
                onChange={e => e.target.value === 'select'
                  ? setP(i, { options: ['Opção 1', 'Opção 2'], min: 0, max: 1, step: 1, default: 0 })
                  : setP(i, { options: undefined, min: 0, max: 100, step: 1, default: 50, unit: p.unit ?? 'PERCENT' })}>
                <option value="number">número (knob)</option><option value="select">seleção (lista de opções)</option></select></label>
            {p.options ? (
              <div className="flex flex-col gap-1.5">
                <span className={lbl}>opções (o valor em <code>knobs[{i}]</code> é o índice: 0, 1, 2…)</span>
                {p.options.map((o, j) => (
                  <div key={j} className="flex items-center gap-2">
                    <span className="text-xs font-code text-secondary w-5 shrink-0 text-right">{j}</span>
                    <input className={`${inp} ${fe(errs, k + '.options') ? 'border-error' : 'border-outline'}`} maxLength={lim?.names.param}
                      value={o} aria-label={`opção ${j} do knob ${i}`}
                      onChange={e => setOpts(i, p.options!.map((x, n) => n === j ? e.target.value : x))} />
                    <button type="button" title="remover opção" disabled={p.options!.length <= 2}
                      onClick={() => setOpts(i, p.options!.filter((_, n) => n !== j))}
                      className="p-0.5 text-on-surface-container-low hover:text-error disabled:opacity-30"><span className="material-symbols-outlined text-base">close</span></button>
                  </div>))}
                <div className="flex items-center justify-between gap-2">
                  <button type="button" disabled={p.options.length >= maxOpt}
                    onClick={() => setOpts(i, [...p.options!, `Opção ${p.options!.length + 1}`])}
                    className="text-xs font-code text-secondary hover:underline disabled:opacity-40 disabled:no-underline flex items-center gap-0.5">
                    <span className="material-symbols-outlined text-sm">add</span>opção</button>
                  <label className="text-[11px] text-on-surface-container-low font-code flex items-center gap-2">padrão
                    <select className={`${inp} form-select border-outline w-auto`} value={p.default} onChange={e => setP(i, { default: +e.target.value })}>
                      {p.options.map((o, j) => <option key={j} value={j}>{j}: {o}</option>)}</select></label>
                </div>
              </div>
            ) : (
              <>
                <div className="grid grid-cols-4 gap-2">
                  <label className={lbl}>min<Num v={p.min} on={n => setP(i, { min: n })} err={fe(errs, k + '.min')} /></label>
                  <label className={lbl}>max<Num v={p.max} on={n => setP(i, { max: n })} err={fe(errs, k + '.max')} /></label>
                  <label className={lbl}>passo<Num v={p.step} on={n => setP(i, { step: n })} err={fe(errs, k + '.step')} /></label>
                  <label className={lbl}>padrão<Num v={p.default} on={n => setP(i, { default: n })} err={fe(errs, k + '.default')} /></label>
                </div>
                <label className={lbl}>unidade
                  <select className={`${inp} form-select border-outline`} value={p.unit ?? 'NONE'} onChange={e => setP(i, { unit: e.target.value })}>
                    {UNITS.map(u => <option key={u} value={u}>{u === 'NONE' ? 'sem unidade' : u}</option>)}</select></label>
              </>
            )}
            {pe.map(e => <p key={e.field} className="text-[11px] font-code text-error">{e.field.slice(k.length + 1)}: {e.message}</p>)}
          </div>)
      })}
      <p className="text-[11px] text-on-surface-container-low font-code">Mudar a ordem dos knobs muda o que o código lê em <code>knobs[i]</code>: ajuste o C junto.</p>
    </div>
  )
}
