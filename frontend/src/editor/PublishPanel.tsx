// Aba Publicação: o envio ao marketplace é do SDK (`vfx-sdk publish`), com a conta de quem está entrado.
import { useEffect, useState } from 'react'
import { api, LICENSES, type Manifest, type Report, type Session } from '../api'
import { Account } from '../ui/Account'

const input = 'bg-surface-container-low border border-outline focus:border-secondary rounded-md px-3 py-2 text-sm text-white focus:outline-none'

export function PublishPanel({ pid, manifest, report, dirty, save }: {
  pid: string; manifest: Manifest; report: Report | null; dirty: boolean; save: () => Promise<boolean>
}) {
  const [session, setSession] = useState<Session | null>(null)
  const [description, setDescription] = useState('')
  const [price, setPrice] = useState('0')
  const [openSource, setOpenSource] = useState(false)
  const [license, setLicense] = useState<string>(LICENSES[0])
  const [tested, setTested] = useState(false)
  const [busy, setBusy] = useState(false)
  const [out, setOut] = useState('')
  const [err, setErr] = useState('')

  useEffect(() => { api.session().then(setSession).catch(() => setSession({ signed_in: false })) }, [])

  const checking = session === null                       // o SDK confere a conta num processo à parte: leva um momento
  const why = checking ? 'Verificando a conta…'
    : !session.signed_in ? 'Entre no marketplace (canto superior) para publicar.'
    : !report?.ok ? 'Compile o efeito antes de publicar (Build e testar).'
    : dirty ? 'Salve as alterações antes de publicar.'
    : !description.trim() ? 'Escreva a descrição do efeito.'
    : ''

  const send = async (dry: boolean) => {
    setErr(''); setOut('')
    if (!dry && !confirm(`Enviar "${manifest.name}" ao marketplace para revisão de um administrador?`)) return
    if (!(await save())) return
    setBusy(true)
    try {
      const r = await api.publish(pid, {
        description: description.trim(), price: Number(price.replace(',', '.')) || 0,
        license: openSource ? license : '', tested_on_device: tested, dry_run: dry, yes: !dry,
      })
      setOut(typeof r.result === 'string' ? r.result : dry ? 'Simulação: nada foi enviado.' : 'Enviado para revisão.')
    } catch (e) { setErr((e as Error).message) }
    setBusy(false)
  }

  return (
    <div className="flex flex-col gap-4">
      {checking && <p className="text-xs font-code text-on-surface-container-low">Verificando a conta…</p>}
      {session && !session.signed_in && (
        <div className="flex flex-col gap-2 bg-surface-container-low border border-outline rounded-md p-3">
          <p className="text-xs text-on-surface-container-low">Para publicar é preciso entrar com a sua conta do marketplace.</p>
          <div><Account /></div>
        </div>)}

      <div className="flex flex-col gap-3">
        <label className="flex flex-col gap-1 text-xs text-on-surface-container-low">Preço (R$)
          <input className={`${input} w-32`} inputMode="decimal" value={price} onChange={e => setPrice(e.target.value)} /></label>
        <label className="flex flex-col gap-1 text-xs text-on-surface-container-low">Descrição ({description.trim().length}/1000)
          <textarea id="pub-desc" className={`${input} h-28 resize-none`} value={description} maxLength={1000} onChange={e => setDescription(e.target.value)}
            placeholder="O que o efeito faz, como soa, para que serve." /></label>
        <div className="flex flex-col gap-2 bg-surface-container-low border border-outline rounded-md px-3 py-2.5">
          <label className="flex items-center gap-2 text-xs text-white cursor-pointer">
            <input type="checkbox" checked={openSource} onChange={e => setOpenSource(e.target.checked)}
              className="form-checkbox rounded bg-surface-container border-outline text-primary focus:ring-0" />
            <span className="font-semibold">O código é open source</span>
          </label>
          {openSource
            ? <>
                <label className="flex items-center gap-2 text-xs text-on-surface-container-low">Licença
                  <select value={license} onChange={e => setLicense(e.target.value)} aria-label="Licença do código"
                    className="form-select bg-surface-container-high border border-outline text-white rounded px-2 py-1 text-xs focus:border-secondary focus:outline-none">
                    {LICENSES.map(l => <option key={l} value={l}>{l}</option>)}</select></label>
                <p className="text-[11px] text-on-surface-container-low">O <code>effect.c</code> fica público sob essa licença. Declare só se você é o autor e tem o direito de licenciar.</p>
              </>
            : <p className="text-[11px] text-on-surface-container-low">Sem a marca, o código fica privado.</p>}
        </div>
        <label className="flex items-center gap-2 text-xs text-white cursor-pointer">
          <input type="checkbox" checked={tested} onChange={e => setTested(e.target.checked)}
            className="form-checkbox rounded bg-surface-container border-outline text-primary focus:ring-0" />
          <span className="font-semibold">Ouvi este efeito no pedal</span>
        </label>
        {why && <p className="text-[11px] text-warning">{why}</p>}
        {err && <p role="alert" className="text-xs text-error">{err}</p>}
        {out && <pre className="text-xs font-code text-on-surface-container-low whitespace-pre-wrap">{out}</pre>}
        <div className="flex items-center gap-2">
          <button type="button" onClick={() => send(true)} disabled={busy || !!why}
            className="px-3.5 py-2 bg-surface-container-high hover:bg-outline disabled:opacity-60 disabled:pointer-events-none text-white font-label text-label-md font-semibold rounded transition-colors">
            Simular envio</button>
          <button type="button" onClick={() => send(false)} disabled={busy || !!why}
            className="px-3.5 py-2 bg-primary hover:bg-blue-600 disabled:opacity-60 disabled:pointer-events-none text-white font-label text-label-md font-semibold rounded transition-colors">
            {busy ? 'Enviando…' : 'Enviar para revisão'}</button>
        </div>
      </div>
    </div>
  )
}
