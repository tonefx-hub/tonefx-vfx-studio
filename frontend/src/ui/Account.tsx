import { useEffect, useState } from 'react'
import { api, type Session } from '../api'

/** disparado na janela quando alguém entra ou sai: cada tela que depende da conta consulta a sessão de novo */
export const ACCOUNT_CHANGED = 'tonefx-account'

/** Conta do marketplace: link para a conta no Hub e saída, após o login pelo SDK.
 *  A senha e o token ficam com o SDK; a tela só vê o nome e se pode publicar.
 *  O login daqui é separado do login do site: sair de um não sai do outro. */
export function Account() {
  const [s, setS] = useState<Session | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const refresh = () => api.session().then(setS).catch(() => setS({ signed_in: false }))
  useEffect(() => {
    refresh()
    addEventListener(ACCOUNT_CHANGED, refresh)
    return () => removeEventListener(ACCOUNT_CHANGED, refresh)
  }, [])

  const signIn = async () => {
    setErr(''); setBusy(true)
    try {
      const st = await api.login()
      if (st.url) window.open(st.url, '_blank', 'noopener')
      for (let i = 0; i < 400; i++) {
        await new Promise(r => setTimeout(r, 1500))
        const now = await api.loginState()
        if (now.state === 'done') { dispatchEvent(new Event(ACCOUNT_CHANGED)); break }
        if (now.state === 'failed') { setErr(now.error ?? 'não foi possível entrar'); break }
      }
    } catch (e) { setErr((e as Error).message) }
    setBusy(false)
    refresh()
  }
  const signOut = async () => {
    if (!confirm('Sair da conta do marketplace neste computador? Os seus efeitos continuam na biblioteca.')) return
    setErr(''); setBusy(true)
    try {
      await api.logout()
      setS({ signed_in: false })
      dispatchEvent(new Event(ACCOUNT_CHANGED))
    } catch (e) { setErr(`Não foi possível sair: ${(e as Error).message}`) }
    setBusy(false)
  }
  if (s?.signed_in) return (
    <div className="flex items-center gap-2">
    {err && <span role="alert" className="text-[11px] font-code text-error">{err}</span>}
    <a href="https://tonefx-hub.com/#/account" target="_blank" rel="noopener noreferrer"
      title={`${s.name ? `${s.name}: ` : ''}abrir a sua conta no tonefx-hub.com`}
      className="flex items-center gap-1.5 px-3 py-2 rounded-lg bg-surface-container-low border border-outline text-xs font-code text-secondary hover:bg-surface-container-high transition-colors">
      <span className="material-symbols-outlined text-base" aria-hidden="true">account_circle</span>
      Conta
    </a>
    <button type="button" onClick={signOut} disabled={busy} title="Sair da conta do marketplace neste computador"
      className="flex items-center gap-1.5 px-3 py-2 rounded-lg bg-surface-container-low border border-outline text-xs font-code text-on-surface-container-low hover:text-error hover:bg-surface-container-high disabled:opacity-50 transition-colors">
      <span className="material-symbols-outlined text-base" aria-hidden="true">logout</span>
      {busy ? 'Saindo…' : 'Sair'}
    </button>
    </div>
  )
  return (
    <div className="flex items-center gap-2">
      {err && <span className="text-[11px] font-code text-error">{err}</span>}
      <button type="button" onClick={signIn} disabled={busy}
        className="px-3.5 py-1.5 rounded-md bg-primary hover:bg-blue-600 disabled:opacity-50 text-white font-label text-xs font-semibold transition-colors">
        {busy ? 'Aguardando o navegador…' : 'Entrar no marketplace'}
      </button>
    </div>
  )
}
