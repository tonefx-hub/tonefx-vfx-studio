import { useEffect, useRef, useState } from 'react'
import { Modal } from './Modal'

/** `effect`: aberto pelo editor, o pedido de exemplo fala desse efeito. */
export function McpConnection({ workspace, effect, onClose }: { workspace: string; effect?: { id: string; name: string }; onClose: () => void }) {
  const ask = effect ? `Use o tonefx-studio para editar o efeito aberto no editor ("${effect.name}"), compile e teste. Quero mudar: `
    : 'Use o tonefx-studio para criar um overdrive para a GP-150, compile e teste.'
  const [openCopied, setOpenCopied] = useState(false)
  const [askCopied, setAskCopied] = useState(false)
  const [manual, setManual] = useState(false)
  const [tab, setTab] = useState<'claude' | 'codex' | 'cursor' | 'vscode'>('claude')
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState('')
  const [downloading, setDownloading] = useState(false)
  const downloadUrl = useRef<string | null>(null)
  useEffect(() => () => {
    if (downloadUrl.current) URL.revokeObjectURL(downloadUrl.current)
  }, [])
  const url = `${location.origin}/mcp/`
  const headers = { 'x-tonefx-studio': '1' }
  const configs = {
    claude: `claude mcp add --transport http tonefx-studio ${url} --header "x-tonefx-studio: 1"`,
    codex: `[mcp_servers.tonefx-studio]\nurl = ${JSON.stringify(url)}\nhttp_headers = { "x-tonefx-studio" = "1" }\ntool_timeout_sec = 600`,
    cursor: JSON.stringify({ mcpServers: { 'tonefx-studio': { url, headers } } }, null, 2),
    vscode: JSON.stringify({ servers: { 'tonefx-studio': { type: 'http', url, headers } } }, null, 2),
  }
  const instructions = {
    claude: 'Execute no terminal:',
    codex: 'Adicione à configuração do Codex (~/.codex/config.toml) e reinicie a sessão:',
    cursor: 'Adicione à configuração MCP do Cursor (.cursor/mcp.json):',
    vscode: 'Adicione à configuração MCP do VS Code (.vscode/mcp.json):',
  }
  const copy = async () => {
    setCopied(false); setError('')
    try { await navigator.clipboard.writeText(configs[tab]); setCopied(true) }
    catch { setError('Não foi possível copiar. Selecione e copie o texto abaixo.') }
  }
  const openHere = `cd "${workspace}"\nclaude`
  const copyOpen = async () => {
    setOpenCopied(false); setError('')
    try { await navigator.clipboard.writeText(openHere); setOpenCopied(true) }
    catch { setError('Não foi possível copiar. Selecione e copie os comandos.') }
  }
  const copyAsk = async () => {
    setAskCopied(false); setError('')
    try { await navigator.clipboard.writeText(ask); setAskCopied(true) }
    catch { setError('Não foi possível copiar. Selecione e copie o pedido.') }
  }
  const download = async () => {
    setDownloading(true); setError('')
    try {
      const response = await fetch('/api/mcp/desktop-extension', { headers: { 'x-tonefx-studio': '1' } })
      if (!response.ok) throw new Error(`O servidor respondeu HTTP ${response.status}. Atualize a página e tente novamente.`)
      const blob = await response.blob()
      const signature = new Uint8Array(await blob.slice(0, 4).arrayBuffer())
      if (signature.join(',') !== '80,75,3,4') throw new Error('O servidor não retornou um pacote MCPB válido.')
      if (downloadUrl.current) URL.revokeObjectURL(downloadUrl.current)
      downloadUrl.current = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = downloadUrl.current
      link.download = 'tonefx-studio.mcpb'
      document.body.appendChild(link)
      link.click()
      link.remove()
    } catch (e) { setError(`Não foi possível baixar a extensão. ${(e as Error).message}`) }
    finally { setDownloading(false) }
  }
  return (
    <Modal label="Conectar agente de IA (MCP)" onClose={onClose} width="max-w-2xl">
      <div>
        <h2 className="text-headline-sm font-bold text-white">Conectar agente de IA (MCP)</h2>
        <p className="text-sm text-on-surface-container-low mt-2">
          Use seu agente para criar, editar, compilar e testar efeitos neste Studio.
        </p>
      </div>
      <div className="space-y-3 rounded-lg border border-outline p-4 text-sm text-on-surface-container-low">
        <h3 className="font-semibold text-white">Claude Desktop</h3>
        <ol className="list-decimal pl-5 space-y-1">
          <li>Baixe a extensão (<code>tonefx-studio.mcpb</code>).</li>
          <li>No Claude Desktop, abra <strong className="text-white">Configurações → Aplicativo para desktop</strong>.</li>
          <li>Vá até o final da página e, em <strong className="text-white">Extensões</strong>, clique em <strong className="text-white">Gerenciar</strong>.</li>
          <li>Em <strong className="text-white">Configurações avançadas</strong>, clique em <strong className="text-white">Instalar extensão</strong> e escolha o arquivo baixado.</li>
          <li>Confirme a instalação. O endereço do Studio já vem preenchido.</li>
        </ol>
        <button type="button" onClick={download} disabled={downloading} aria-busy={downloading}
          className="inline-flex items-center gap-2 px-4 py-2 rounded bg-primary text-white hover:bg-blue-600 disabled:opacity-50">
          <span className="material-symbols-outlined text-base" aria-hidden="true">download</span>
          {downloading ? 'Preparando download…' : 'Baixar extensão'}
        </button>
        <p className="text-xs">Não use “Fazer upload de plugin” nem anexe o arquivo a uma conversa: a extensão só é instalada pelo caminho acima.</p>
        <p className="text-xs">Mantenha o Studio aberto no mesmo computador enquanto usa a extensão.</p>
      </div>
      {error && <p role="alert" className="text-xs text-error">{error}</p>}
      <div className="space-y-3 text-sm text-on-surface-container-low">
        <h3 className="font-semibold text-white">Claude Code</h3>
        <p>A pasta dos seus efeitos já vem conectada ao Studio. Basta abrir o Claude Code <strong className="text-white">dentro dela</strong>: nada muda na sua configuração.</p>
        {workspace ? <>
          <ol className="list-decimal pl-5 space-y-1">
            <li>Com o Studio aberto, abra um terminal e execute:</li>
          </ol>
          <pre className="p-3 rounded border border-outline bg-black/40 text-xs font-code text-white whitespace-pre-wrap break-all">{openHere}</pre>
          <button type="button" onClick={copyOpen} className="px-4 py-2 rounded bg-primary text-white hover:bg-blue-600">
            {openCopied ? 'Copiado!' : 'Copiar comandos'}
          </button>
          <ol start={2} className="list-decimal pl-5 space-y-1">
            <li>Na primeira vez, confie na pasta e aprove o servidor <code>tonefx-studio</code>.</li>
            <li>Peça o efeito. Se o Studio estava fechado, abra-o e reconecte com <code>/mcp</code>.</li>
          </ol>
        </> : <p>Consulte a pasta do workspace na Biblioteca de Efeitos.</p>}
        <p className="text-xs">Em outros agentes e editores, abra essa mesma pasta. Se ele não ler o <code>.mcp.json</code> que está nela, use a configuração manual.</p>
      </div>
      <button type="button" onClick={() => setManual(value => !value)} aria-expanded={manual} aria-controls="mcp-manual-config"
        className="self-start px-4 py-2 rounded border border-outline text-sm text-secondary hover:bg-surface-container-high">
        {manual ? 'Ocultar configuração manual' : 'Ver configuração manual'}
      </button>
      {manual && <div id="mcp-manual-config" className="flex flex-col gap-4">
      <div className="flex flex-wrap gap-2" role="tablist" aria-label="Cliente MCP">
        {([['claude', 'Claude Code'], ['codex', 'Codex'], ['cursor', 'Cursor'], ['vscode', 'VS Code']] as const).map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key}
            onClick={() => { setTab(key); setCopied(false); setError('') }}
            className={`px-3 py-2 text-xs rounded border ${tab === key ? 'bg-surface-container-high text-white border-primary' : 'text-on-surface-container-low border-outline'}`}>
            {label}
          </button>
        ))}
      </div>
      <p className="text-sm text-on-surface-container-low">
        {instructions[tab]}
      </p>
      <pre className="p-3 rounded border border-outline bg-black/40 text-xs font-code text-white whitespace-pre-wrap break-all">{configs[tab]}</pre>
      <button type="button" onClick={copy} className="self-start px-4 py-2 rounded bg-primary text-white text-sm">
        {copied ? 'Copiado!' : 'Copiar configuração'}
      </button>
      </div>}
      <div className="text-sm text-on-surface-container-low">
        Mantenha o Studio aberto e execute o agente neste computador. Depois, peça:
        <em className="block mt-2 text-white">{ask}</em>
        <button type="button" onClick={copyAsk} className="mt-2 px-4 py-2 rounded border border-outline text-secondary hover:bg-surface-container-high">
          {askCopied ? 'Copiado!' : 'Copiar pedido'}
        </button>
        {effect && <p className="mt-2 text-xs">O agente enxerga o efeito aberto, e o que ele mudar aparece no editor na hora.</p>}
      </div>
      <button type="button" onClick={onClose} className="self-end text-sm text-on-surface-container-low hover:text-white">Fechar</button>
    </Modal>
  )
}
