import { useEffect, useState } from 'react'
import { api, type Session } from '../api'

/** Conta do marketplace: link para a conta no Hub após o login pelo SDK.
 *  A senha e o token ficam com o SDK; a tela só vê o nome e se pode publicar. */
export function Account({ onSignedIn }: { onSignedIn?: () => void } = {}) {
  const [s, setS] = useState<Session | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const refresh = () => api.session().then(setS).catch(() => setS({ signed_in: false }))
  useEffect(() => { refresh() }, [])

  const signIn = async () => {
    setErr(''); setBusy(true)
    try {
      const st = await api.login()
      if (st.url) window.open(st.url, '_blank', 'noopener')
      for (let i = 0; i < 400; i++) {
        await new Promise(r => setTimeout(r, 1500))
        const now = await api.loginState()
        if (now.state === 'done') { onSignedIn?.(); break }
        if (now.state === 'failed') { setErr(now.error ?? 'não foi possível entrar'); break }
      }
    } catch (e) { setErr((e as Error).message) }
    setBusy(false)
    refresh()
  }
  if (s?.signed_in) return (
    <a href="https://tonefx-hub.com/#/account" target="_blank" rel="noopener noreferrer"
      className="flex items-center gap-1.5 px-3 py-2 rounded-lg bg-surface-container-low border border-outline text-xs font-code text-secondary hover:bg-surface-container-high transition-colors">
      <span className="material-symbols-outlined text-base" aria-hidden="true">account_circle</span>
      Conta
    </a>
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
