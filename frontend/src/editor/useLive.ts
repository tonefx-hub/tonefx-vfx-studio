import { useEffect, useRef, useState } from 'react'

/** Segue o efeito aberto: `onChange` a cada mudança nos arquivos (também ao reconectar); devolve a ferramenta MCP em uso nele. */
export function useLive(pid: string, onChange: () => void): string | null {
  const [tool, setTool] = useState<string | null>(null)
  const call = useRef(onChange)
  call.current = onChange
  useEffect(() => {
    let rev = ''
    const es = new EventSource(`/api/projects/${encodeURIComponent(pid)}/live`)
    es.onopen = () => { rev = '' }
    es.onmessage = m => {
      const ev: { rev: string; tool: string | null } = JSON.parse(m.data)
      setTool(ev.tool)
      if (ev.rev !== rev) { rev = ev.rev; call.current() }
    }
    es.onerror = () => setTool(null)
    return () => es.close()
  }, [pid])
  return tool
}
