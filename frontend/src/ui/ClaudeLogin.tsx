import { useEffect, useRef, useState } from 'react'
import { api, type LoginState } from '../api'
import { Modal } from './Modal'

export function ClaudeLogin({ onReady, onClose }: { onReady: () => void; onClose: () => void }) {
  const [login, setLogin] = useState<LoginState>({ state: 'idle', url: null, error: null })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [code, setCode] = useState('')
  const ready = useRef(onReady)
  ready.current = onReady

  useEffect(() => {
    if (login.state !== 'waiting') return
    let active = true
    let timer: ReturnType<typeof setTimeout>
    const poll = async () => {
      try {
        const next = await api.aiLoginState()
        if (!active) return
        if (next.state === 'done') {
          await api.aiReady()
          if (active) ready.current()
        } else {
          setLogin(next)
          if (next.state === 'waiting') timer = setTimeout(poll, 1000)
        }
      } catch (e) { if (active) setError((e as Error).message) }
    }
    timer = setTimeout(poll, 500)
    return () => { active = false; clearTimeout(timer) }
  }, [login.state])

  const start = async () => {
    setBusy(true); setError(''); setCode('')
    try { setLogin(await api.aiLogin()) }
    catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }
  const close = async () => {
    setBusy(true)
    try { await api.aiLoginCancel(); onClose() }
    catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }
  const sendCode = async () => {
    setBusy(true); setError('')
    try { setLogin(await api.aiLoginCode(code)); setCode('') }
    catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  return (
    <Modal label="Entrar no Claude" onClose={() => { if (!busy) void close() }}>
      <h2 className="text-headline-md font-bold text-white">Entrar no Claude</h2>
      <p className="text-sm text-on-surface-container-low">
        Entre na sua conta Claude para criar efeitos com Inteligência Artificial. O login é feito na página oficial do Claude.
      </p>
      {login.state === 'waiting' ? <>
        <p role="status" className="text-sm text-on-surface-container-low">Aguardando a autenticação no navegador…</p>
        {login.url && <a href={login.url} target="_blank" rel="noopener noreferrer"
          className="text-sm text-secondary underline">Abrir página de autenticação</a>}
        <details className="text-sm text-on-surface-container-low">
          <summary className="cursor-pointer">O Claude mostrou um código?</summary>
          <label htmlFor="claude-login-code" className="block mt-3 mb-1">Cole o código de autenticação:</label>
          <input id="claude-login-code" type="password" autoComplete="off" value={code}
            onChange={e => setCode(e.target.value)} maxLength={4096}
            className="w-full rounded border border-outline bg-surface-container-low p-2 text-white" />
          <button type="button" onClick={sendCode} disabled={busy || !code.trim()}
            className="mt-2 text-secondary disabled:opacity-50">Enviar código</button>
        </details>
      </> : <button type="button" onClick={start} disabled={busy}
        className="px-4 py-2 rounded bg-primary hover:bg-blue-600 text-white text-sm disabled:opacity-50">
        {busy ? 'Iniciando…' : 'Entrar no Claude'}
      </button>}
      {(error || login.error) && <p role="alert" className="text-xs font-code text-error">{error || login.error}</p>}
      <button type="button" onClick={close} disabled={busy}
        className="self-end text-sm text-on-surface-container-low hover:text-white disabled:opacity-50">Cancelar</button>
    </Modal>
  )
}
