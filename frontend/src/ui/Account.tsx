import { useEffect, useState } from 'react'
import { api, type Session } from '../api'

/** Conta do marketplace (o login do SDK, `vfx-sdk login`): quem está entrado aparece; senão, o botão de entrar.
 *  A senha e o token ficam com o SDK; a tela só vê o nome e se pode publicar. */
export function Account() {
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
        if (now.state === 'done') break
        if (now.state === 'failed') { setErr(now.error ?? 'não foi possível entrar'); break }
      }
    } catch (e) { setErr((e as Error).message) }
    setBusy(false)
    refresh()
  }
  const signOut = async () => { await api.logout(); refresh() }

  if (s?.signed_in) return (
    <div className="flex items-center gap-2 text-xs font-code">
      <span className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-md bg-surface-container-low border border-outline text-white">
        <span className="material-symbols-outlined text-sm text-secondary">account_circle</span>{s.name ?? 'conta'}
        {!s.publish && <span className="text-on-surface-container-low">· sem publicação</span>}
      </span>
      <button type="button" onClick={signOut} className="text-on-surface-container-low hover:text-white">sair</button>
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
