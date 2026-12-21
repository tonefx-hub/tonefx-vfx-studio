// Vídeo de demonstração de um efeito: só o id de 11 caracteres do YouTube é guardado, nunca o endereço. A mesma regra do backend
// (package.youtube_id) e das regras do Firestore ([A-Za-z0-9_-]{11}).
const ID = /^[A-Za-z0-9_-]{11}$/
const HOSTS = ['youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com', 'youtube-nocookie.com', 'www.youtube-nocookie.com']

/** o id de um endereço do YouTube (watch?v=, youtu.be/, shorts/, embed/, live/) ou o próprio id; '' se vazio; null se for outra coisa */
export function youtubeId(v: string): string | null {
  v = v.trim()
  if (!v) return ''
  if (ID.test(v)) return v
  let u: URL
  try { u = new URL(v.includes('//') ? v : 'https://' + v) } catch { return null }
  if (u.protocol !== 'https:' && u.protocol !== 'http:') return null
  const host = u.hostname.toLowerCase()
  const parts = u.pathname.split('/').filter(Boolean)
  const id = host === 'youtu.be' ? parts[0]
    : HOSTS.includes(host) ? (u.pathname.replace(/\/$/, '') === '/watch' ? u.searchParams.get('v') : ['shorts', 'embed', 'live', 'v'].includes(parts[0]) ? parts[1] : null)
    : null
  return id && ID.test(id) ? id : null
}

export const youtubeThumb = (id: string) => `https://i.ytimg.com/vi/${id}/hqdefault.jpg`
export const youtubeEmbed = (id: string) => `https://www.youtube-nocookie.com/embed/${id}?autoplay=1&rel=0`
export const youtubeWatch = (id: string) => `https://www.youtube.com/watch?v=${id}`
