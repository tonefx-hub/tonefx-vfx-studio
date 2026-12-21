import { useState } from 'react'
import { api } from '../api'
import { useFeature } from '../auth'
import { Panel } from '../ui/Shell'
import { ClaudeLogin } from '../ui/ClaudeLogin'
import { McpConnection } from '../ui/McpConnection'

export function QuickActions({ workspace, onAi }: { workspace: string; onAi: () => void }) {
  const ai = useFeature('ai')
  const mcp = useFeature('mcp')
  const [mcpOpen, setMcpOpen] = useState(false)
  const [checking, setChecking] = useState(false)
  const [error, setError] = useState('')
  const [loginOpen, setLoginOpen] = useState(false)
  const startAi = async () => {
    setChecking(true)
    setError('')
    try {
      await api.aiReady()
      onAi()
    } catch (e) {
      const message = (e as Error).message
      if (message.includes('not signed in')) setLoginOpen(true)
      else setError(message)
    }
    finally { setChecking(false) }
  }
  return (
    <Panel className="flex flex-col justify-between">
      {mcpOpen && <McpConnection workspace={workspace} onClose={() => setMcpOpen(false)} />}
      {loginOpen && <ClaudeLogin onClose={() => setLoginOpen(false)}
        onReady={() => { setLoginOpen(false); onAi() }} />}
      <div>
        <div className="flex items-center gap-2 mb-2">
          <span className="material-symbols-outlined text-2xl text-warning">bolt</span>
          <span className="font-headline text-headline-sm font-bold text-white">Seu pedal, suas regras</span>
        </div>
        <p className="text-sm text-on-surface-container-low mb-4 leading-relaxed">
          Fuzz que ninguém vende, delay com a sua cara, um drive feito sob medida. {ai ? 'Conte a ideia para a IA ou escreva o código você mesmo' : 'Escreva o código do seu efeito'}:
          o efeito é compilado, testado e fica pronto para publicar.
        </p>
      </div>

      <div className="space-y-2 font-label text-xs">
        {ai && <button type="button" onClick={startAi} disabled={checking} aria-busy={checking}
          className="w-full py-2.5 px-3 bg-tertiary/15 hover:bg-tertiary/25 text-purple-300 border border-tertiary/40 rounded-lg flex items-center justify-between font-semibold transition-colors">
          <span className="flex items-center gap-1.5">
            <span className="material-symbols-outlined text-base text-tertiary">auto_awesome</span>
            <span>{checking ? 'Verificando acesso à IA…' : 'Crie usando Inteligência Artificial'}</span>
          </span>
          <span className="material-symbols-outlined text-sm">arrow_forward</span>
        </button>}
        {error && <p role="alert" className="text-xs font-code text-error">{error}</p>}
        {mcp && <button type="button" onClick={() => setMcpOpen(true)}
          className="w-full py-2.5 px-3 bg-tertiary/15 hover:bg-tertiary/25 text-purple-300 border border-tertiary/40 rounded-lg flex items-center justify-between font-semibold transition-colors">
          <span className="flex items-center gap-1.5">
            <span className="material-symbols-outlined text-base text-tertiary">smart_toy</span>
            <span>Conectar agente de IA (MCP)</span>
          </span>
          <span className="material-symbols-outlined text-sm">arrow_forward</span>
        </button>}
      </div>
    </Panel>
  )
}
