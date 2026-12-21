// Aba Publicação: o envio ao marketplace é do SDK (`vfx-sdk publish`), com a conta de quem está entrado.
import { useEffect, useState } from 'react'
import { api, LICENSES, type Manifest, type Project, type Report, type Session, type TestSettings } from '../api'
import { Account } from '../ui/Account'
import { CoverField } from './CoverField'
import { youtubeId } from '../ui/youtube'
import { usePublicationDraft } from './usePublicationDraft'

const input = 'bg-surface-container-low border border-outline focus:border-secondary rounded-md px-3 py-2 text-sm text-white focus:outline-none'

export function PublishPanel({ pid, manifest, report, dirty, save, testSettings, onProject }: {
  pid: string; manifest: Manifest; report: Report | null; dirty: boolean; save: () => Promise<boolean>
  testSettings: TestSettings; onProject: (project: Project) => void
}) {
  const [session, setSession] = useState<Session | null>(null)
  const { draft, edit, ready, error: draftError } = usePublicationDraft(pid)
  const { description, price, promo_price: promoPrice, license, video, cover, knob_defaults: knobDefaults, tested_on_device: tested } = draft
  const openSource = !!license
  const [busy, setBusy] = useState(false)
  const [out, setOut] = useState('')
  const [err, setErr] = useState('')

  useEffect(() => { api.session().then(setSession).catch(() => setSession({ signed_in: false })) }, [])

  const checking = session === null
  const amount = Number(price.replace(',', '.'))
  const promo = promoPrice.trim() === '' ? null : Number(promoPrice.replace(',', '.'))
  const validPromo = promo === null || (Number.isFinite(promo) && Math.round(promo * 100) > 0 && Math.round(promo * 100) < Math.round(amount * 100))
  const invalidDetails = !price.trim() || !Number.isFinite(amount) || amount < 0 || amount > 999.99
    ? 'O preço deve estar entre R$ 0 e R$ 999,99.'
    : !validPromo ? 'O preço com desconto deve ser maior que zero e menor que o preço normal.'
    : youtubeId(video) === null ? 'Informe um endereço válido do YouTube.' : ''
  const why = !ready ? 'Carregando o rascunho…'
    : checking ? 'Verificando a conta…'
    : !session.signed_in ? 'Entre no marketplace (canto superior) para publicar.'
    : session.canPublish === false ? 'Sua conta ainda não tem permissão para publicar.'
    : !report?.ok ? 'Compile o efeito antes de publicar (Build e testar).'
    : dirty ? 'Salve as alterações antes de publicar.'
    : description.trim().length < 10 ? 'Escreva a descrição do efeito (mínimo de 10 caracteres).'
    : invalidDetails

  const details = () => ({ ...draft, description: description.trim(), price: amount, promo_price: promo, video: youtubeId(video) ?? '' })

  const saveDraft = async () => {
    setBusy(true); setErr(''); setOut('')
    try { await api.savePublication(pid, details()); setOut('Rascunho salvo no workspace.') }
    catch (e) { setErr((e as Error).message) }
    finally { setBusy(false) }
  }

  const send = async (dry: boolean) => {
    setErr(''); setOut('')
    if (!dry && !confirm(`Enviar "${manifest.name}" ao marketplace para revisão de um administrador?`)) return
    setBusy(true)
    try {
      if (!(await save())) return
      const r = await api.publish(pid, {
        ...details(), ...testSettings, dry_run: dry, yes: !dry,
      })
      if (r.project) onProject(r.project)
      setOut(typeof r.result === 'string' ? r.result : dry ? 'Simulação: nada foi enviado.' : 'Enviado para revisão.')
    } catch (e) {
      setErr((e as Error).message)
      api.project(pid).then(onProject).catch(() => undefined)
    } finally { setBusy(false) }
  }

  return (
    <div className="flex flex-col gap-4">
      {checking && <p className="text-xs font-code text-on-surface-container-low">Verificando a conta…</p>}
      {session && !session.signed_in && (
        <div className="flex flex-col gap-2 bg-surface-container-low border border-outline rounded-md p-3">
          <p className="text-xs text-on-surface-container-low">Para publicar é preciso entrar com a sua conta do marketplace.</p>
          <div><Account onSignedIn={() => { api.session().then(setSession).catch(() => undefined) }} /></div>
        </div>)}

      <fieldset disabled={busy || !ready} className="flex flex-col gap-3 min-w-0">
        <div className="flex flex-wrap gap-3">
        <label className="flex flex-col gap-1 text-xs text-on-surface-container-low">Preço (R$)
          <input className={`${input} w-32`} inputMode="decimal" value={price} onChange={e => edit({ price: e.target.value })} /></label>
        <label className="flex flex-col gap-1 text-xs text-on-surface-container-low">Preço com desconto (R$, opcional)
          <input className={`${input} w-40 ${validPromo ? '' : 'border-error'}`} inputMode="decimal" value={promoPrice}
            onChange={e => edit({ promo_price: e.target.value })} placeholder="Sem desconto" aria-invalid={!validPromo} /></label>
        </div>
        {validPromo && promo !== null && amount > 0 && <p className="text-xs text-secondary">{Math.round((1 - promo / amount) * 100)}% de desconto</p>}
        <label className="flex flex-col gap-1 text-xs text-on-surface-container-low">Descrição ({description.trim().length}/1000)
          <textarea id="pub-desc" className={`${input} h-28 resize-none`} value={description} maxLength={1000} onChange={e => edit({ description: e.target.value })}
            placeholder="O que o efeito faz, como soa, para que serve." /></label>
        <label className="flex flex-col gap-1 text-xs text-on-surface-container-low">Vídeo de demonstração no YouTube (opcional)
          <input id="pub-video" className={`${input} ${youtubeId(video) === null ? 'border-error' : ''}`} value={video}
            onChange={e => edit({ video: e.target.value })} inputMode="url" aria-invalid={youtubeId(video) === null}
            placeholder="https://www.youtube.com/watch?v=… ou https://youtu.be/…" />
          <span className="text-[11px]">{youtubeId(video) === null ? 'Esse endereço não é do YouTube.' : 'Mostre o efeito tocando ou um teste. O vídeo aparece no marketplace.'}</span>
        </label>
        <CoverField cover={cover} setCover={value => edit({ cover: value })} name={manifest.name}
          slot={manifest.menu || report?.menu || ''} knobs={manifest.params.map(p => p.name)} />
        <div className="flex flex-col gap-2 bg-surface-container-low border border-outline rounded-md px-3 py-2.5">
          <label className="flex items-center gap-2 text-xs text-white cursor-pointer">
            <input type="checkbox" checked={openSource} onChange={e => edit({ license: e.target.checked ? LICENSES[0] : null })}
              className="form-checkbox rounded bg-surface-container border-outline text-primary focus:ring-0" />
            <span className="font-semibold">O código é open source</span>
          </label>
          {openSource
            ? <>
                <label className="flex items-center gap-2 text-xs text-on-surface-container-low">Licença
                  <select value={license ?? LICENSES[0]} onChange={e => edit({ license: e.target.value })} aria-label="Licença do código"
                    className="form-select bg-surface-container-high border border-outline text-white rounded px-2 py-1 text-xs focus:border-secondary focus:outline-none">
                    {LICENSES.map(l => <option key={l} value={l}>{l}</option>)}</select></label>
                <p className="text-[11px] text-on-surface-container-low">O <code>effect.c</code> fica público sob essa licença. Declare só se você é o autor e tem o direito de licenciar.</p>
              </>
            : <p className="text-[11px] text-on-surface-container-low">Sem a marca, o código fica privado.</p>}
        </div>
        <label className="flex items-center gap-2 text-xs text-white cursor-pointer">
          <input type="checkbox" checked={knobDefaults} onChange={e => edit({ knob_defaults: e.target.checked })}
            className="form-checkbox rounded bg-surface-container border-outline text-primary focus:ring-0" />
          <span className="font-semibold">Usar os valores atuais dos knobs como padrão</span>
        </label>
        <p className="text-[11px] text-on-surface-container-low">Os valores da aba Teste serão usados como padrão do efeito ao enviar.</p>
        <label className="flex items-center gap-2 text-xs text-white cursor-pointer">
          <input type="checkbox" checked={tested} onChange={e => edit({ tested_on_device: e.target.checked })}
            className="form-checkbox rounded bg-surface-container border-outline text-primary focus:ring-0" />
          <span className="font-semibold">Ouvi este efeito no pedal</span>
        </label>
        {why && <p className="text-[11px] text-warning">{why}</p>}
        {(err || draftError) && <p role="alert" className="text-xs text-error">{err || draftError}</p>}
        {out && <pre className="text-xs font-code text-on-surface-container-low whitespace-pre-wrap">{out}</pre>}
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" onClick={saveDraft} disabled={busy || !ready || !!invalidDetails}
            className="px-3.5 py-2 bg-surface-container-high hover:bg-outline disabled:opacity-60 text-white font-label text-label-md font-semibold rounded">Salvar rascunho</button>
          <button type="button" onClick={() => send(true)} disabled={busy || !!why}
            className="px-3.5 py-2 bg-surface-container-high hover:bg-outline disabled:opacity-60 disabled:pointer-events-none text-white font-label text-label-md font-semibold rounded transition-colors">
            Simular envio</button>
          <button type="button" onClick={() => send(false)} disabled={busy || !!why}
            className="px-3.5 py-2 bg-primary hover:bg-blue-600 disabled:opacity-60 disabled:pointer-events-none text-white font-label text-label-md font-semibold rounded transition-colors">
            {busy ? 'Enviando…' : 'Enviar para revisão'}</button>
        </div>
      </fieldset>
    </div>
  )
}
