// The studio's API: the screens' shapes, served by the local backend (backend/tonefx_studio/app.py). What the SDK does
// (build, check, preview, publish, sign-in) is reached through it; device things are in extras/ and are not here.

export type Param = {
  name: string; min: number; max: number; step: number; default: number
  /** unit of the SDK's list (PERCENT, DB, MS, HZ, DEGREES, PAN, KHZ, S, NONE) */
  unit?: string
  /** select: labels; the value is the index (min 0, max n-1, step 1) */
  options?: string[]
  suffix?: string
  description?: Record<string, string>
}
export type Manifest = {
  name: string; id: string; menu: string; sources: string[]
  cost: 'auto' | number; params: Param[]
  params_error?: string | null     // por que o params[] do C não pôde ser lido (código no meio da digitação)
  description?: Record<string, string>; origin?: string
}
export type Diagnostic = { file: string; line: number; col: number; severity: 'error' | 'warning' | 'note'; message: string }
export type Usage = { code: number; code_cap: number; const: number; ocram: number; ocram_cap: number; sdram: number; sdram_cap: number }
export type Report = {
  ok: boolean; stage: string; errors: string[]; warnings: string[]; notes: string[]
  diagnostics: Diagnostic[]; usage?: Usage; menu?: string
  cost?: number; seconds?: number; finished?: number
  targets?: { target: string; ok: boolean; message: string }[]
  checks?: { name: string; ok: boolean; detail: string }[]
}
export type ProjectSummary = {
  id: string; title: string; template?: string | null; created: number; updated: number
  menu: string; name: string
  build?: { ok: boolean; stage: string; cost?: number; finished: number } | null
  ai?: AiInfo | null
  stale?: boolean
  target?: string | null; pedals?: string[]
  market?: { version: number; channel: 'community' | 'verified'; changed: boolean } | null   // no ar no marketplace (última sincronização)
}
export type SyncResult = {
  signed_in: boolean; added?: string[]; updated?: string[]; kept?: string[]; removed?: number
  failed?: { name: string; reason: string }[]
}
export type AiInfo = {
  prompt: string; status: 'pending' | 'running' | 'done' | 'failed' | 'cancelled'; created: number
  message?: string | null; followups?: string[]; run?: string
}
export type AiState = { ai: AiInfo | null; running: boolean; run: string | null; model: string | null; available: boolean; signed_in: boolean }
export type Project = ProjectSummary & { manifest: Manifest; source: string; report: Report | null; history: string[]; stale: boolean }
export type Template = { id: string; title: string; description: string; menu: string | null; params: string[]; ai?: boolean }
/** a pedal the SDK builds for (backend/tonefx_studio/pedals.py), with its slots */
export type PedalBlock = { key: string; menu: string; block: string; memory: Record<string, number>; code: number }
export type Pedal = { id: string; title: string; models: string[]; cpu: string | null; rate: number | null; midi: string | null; max_knobs: number | null; max_bytes: number | null; blocks: PedalBlock[]; install: boolean; restart: boolean }
/** a slot of the connected pedal (backend/tonefx_studio/device.py) */
export type PedalSlot = { slot: number; max_bytes: number | null; empty: boolean; block: string | null; id: string | null; name: string | null; part: number | null }
export type SdkSymbol = { name: string; kind: 'function' | 'macro'; signature: string; params: string[]; doc: string }
export type Sdk = {
  files: Record<string, string>; symbols: SdkSymbol[]
  limits: { params: number; cost: number; names: { effect: number; category: number; param: number } }
}
export type Reference = { id: string; name: string; kind: 'document' | 'audio'; size: number }
export type AudioStats = { peak: number; peak_db: number | null; rms_db: number | null; clipped: number }
export type Recording = {
  id: string; name: string; source: 'mic' | 'upload' | 'example'; channel: number | null; seconds: number
  created: number; stats: AudioStats; note: string | null; waveform?: [number, number][]
  alias?: string | null
}
export type RenderResult = {
  ok: boolean; error?: string; id?: string; seconds?: number; knobs?: Record<string, number>
  nonfinite?: number; stats?: AudioStats | null; waveform?: [number, number][]; cached?: boolean; rebuilt?: boolean
}
export type Config = { dry_channel: number; rate: number; auth: string }
export type FieldError = { field: string; message: string }
export type Session = { signed_in: boolean; name?: string; publish?: boolean; canPublish?: boolean; canVerified?: boolean; emailConfirmed?: boolean; fwDev?: boolean; [k: string]: unknown }
export type LoginState = { state: 'idle' | 'waiting' | 'done' | 'failed'; url: string | null; error: string | null }
export type PublicationDetails = {
  channel: 'community' | 'verified'
  price: number; promo_price: number | null; description: string; license: string | null; video: string; cover: string | null
  knob_defaults: boolean; tested_on_device: boolean
}
export type TestSettings = { knobs: Record<string, number>; recording: string | null }
export type PublicationVersion = {
  version: number; channel: 'community' | 'verified'; price: number; promo_price?: number | null
  license?: string | null; publishedAt?: string | null; targets: string[]
}
export type PublicationSubmission = {
  id: string; version: number; status: string; reason?: string | null; createdAt?: string | null
  reviewedAt?: string | null; price?: number; openSource?: boolean; license?: string | null; port?: { target: string } | null
}
export type PublicationStatus = {
  id: string | null; live: (PublicationVersion & { name?: string }) | null
  versions: PublicationVersion[]; submissions: PublicationSubmission[]
}

/** licenças que o autor pode declarar (as que o SDK aceita) */
export const LICENSES = ['MIT', 'Apache-2.0', 'BSD-2-Clause', 'BSD-3-Clause', 'ISC', 'MPL-2.0', 'GPL-2.0-or-later', 'GPL-3.0-or-later',
  'LGPL-3.0-or-later', 'AGPL-3.0-or-later', 'CC0-1.0', 'Unlicense'] as const

export class ApiError extends Error {
  status: number
  fields: FieldError[]
  code?: string
  constructor(status: number, message: string, fields: FieldError[] = [], code?: string) {
    super(message); this.status = status; this.fields = fields; this.code = code
  }
}

export const UNAUTHORIZED = 'fxs-unauthorized'
const MARK = { 'x-tonefx-studio': '1' }

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = { ...MARK, ...(init?.headers as Record<string, string> | undefined) }
  const r = await fetch(path, { ...init, headers })
  if (r.status === 204) return undefined as T
  const body = await r.json().catch(() => ({}))
  if (!r.ok) {
    const d = body.detail
    if (d && typeof d === 'object' && 'errors' in d) throw new ApiError(r.status, d.message, d.errors, d.code)
    if (d && typeof d === 'object' && 'message' in d) throw new ApiError(r.status, d.message)
    throw new ApiError(r.status, typeof d === 'string' ? d : `${r.status} ${r.statusText}`)
  }
  return body as T
}

const json = (method: string, body: unknown): RequestInit =>
  ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

export const api = {
  health: () => call<{ ok: boolean; version: string; workspace: string }>('/api/health'),
  config: () => call<Config>('/api/config'),
  sdk: () => call<Sdk>('/api/sdk'),
  templates: () => call<Template[]>('/api/templates'),
  extras: () => call<{ id: string; title: string; menu: string }[]>('/api/extras'),
  projects: () => call<ProjectSummary[]>('/api/projects'),
  project: (id: string) => call<Project>(`/api/projects/${encodeURIComponent(id)}`),
  pedals: () => call<Pedal[]>('/api/pedals'),
  pedalSlots: (target: string) => call<PedalSlot[]>(`/api/pedals/${encodeURIComponent(target)}/slots`),
  install: (id: string, b: { target: string; slot: number; replace: number[]; restart: boolean; yes: true }) =>
    call<{ ok: boolean; restarted: boolean; warning: string | null }>(`/api/projects/${encodeURIComponent(id)}/install`, json('POST', b)),
  create: (b: { title: string; template: string; prompt?: string; pedal?: string; block?: string; references?: string[] }) => call<Project>('/api/projects', json('POST', b)),
  importProject: (zip: Blob) => call<Project>('/api/projects/import', { method: 'POST', headers: { 'Content-Type': 'application/zip' }, body: zip }),
  save: (id: string, b: { title?: string; manifest?: Partial<Manifest>; source?: string }) =>
    call<Project>(`/api/projects/${encodeURIComponent(id)}`, json('PUT', b)),
  remove: (id: string) => call<void>(`/api/projects/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  build: (id: string) => call<Report>(`/api/projects/${encodeURIComponent(id)}/build`, { method: 'POST' }),
  validate: (id: string) => call<Report>(`/api/projects/${encodeURIComponent(id)}/validate`, { method: 'POST' }),
  recordings: () => call<Recording[]>('/api/recordings'),
  recording: (id: string) => call<Recording>(`/api/recordings/${encodeURIComponent(id)}`),
  uploadRecording: (wav: Blob, q: { name?: string; channel?: number; source: 'mic' | 'upload' }) =>
    call<Recording>(`/api/recordings?${new URLSearchParams({ name: q.name ?? '', channel: String(q.channel ?? 0), source: q.source })}`,
      { method: 'POST', headers: { 'Content-Type': 'audio/wav' }, body: wav }),
  deleteRecording: (id: string) => call<void>(`/api/recordings/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  recordingAudio: (id: string) => `/api/recordings/${encodeURIComponent(id)}/audio`,
  render: (pid: string, b: { recording: string; knobs: Record<string, number>; tail: number }) =>
    call<RenderResult>(`/api/projects/${encodeURIComponent(pid)}/render`, json('POST', b)),
  renderAudio: (pid: string, key: string) => `/api/projects/${encodeURIComponent(pid)}/renders/${encodeURIComponent(key)}/audio`,
  publication: (pid: string) => call<PublicationDetails>(`/api/projects/${encodeURIComponent(pid)}/publication`),
  publicationStatus: (pid: string) => call<PublicationStatus>(`/api/projects/${encodeURIComponent(pid)}/publication/status`),
  publicationWithdraw: (pid: string, submission: string) => call<{ ok: boolean }>(`/api/projects/${encodeURIComponent(pid)}/publication/withdraw`, json('POST', { submission, yes: true })),
  publicationUnlist: (pid: string) => call<{ ok: boolean; result: string }>(`/api/projects/${encodeURIComponent(pid)}/publication/unlist`, json('POST', { yes: true })),
  savePublication: (pid: string, b: PublicationDetails) => call<PublicationDetails>(`/api/projects/${encodeURIComponent(pid)}/publication`, json('PUT', b)),
  publish: (pid: string, b: PublicationDetails & TestSettings & { dry_run?: boolean; yes?: boolean }) =>
    call<{ ok: boolean; result?: string; submission?: unknown; project?: Project; targets?: string[]; leftOut?: { target: string; why: string }[] }>(`/api/projects/${encodeURIComponent(pid)}/publish`, json('POST', b)),
  session: () => call<Session>('/api/marketplace/session'),
  login: () => call<LoginState>('/api/marketplace/login/start', { method: 'POST' }),
  loginState: () => call<LoginState>('/api/marketplace/login'),
  loginCancel: () => call<LoginState>('/api/marketplace/login/cancel', { method: 'POST' }),
  sync: (restore: boolean) => call<SyncResult>(`/api/marketplace/sync?restore=${restore}`, { method: 'POST' }),
  logout: () => call<unknown>('/api/marketplace/logout', { method: 'POST' }),
  aiReady: () => call<{ ready: boolean }>('/api/ai/ready'),
  aiLogin: () => call<LoginState>('/api/ai/login/start', { method: 'POST' }),
  aiLoginState: () => call<LoginState>('/api/ai/login'),
  aiLoginCode: (code: string) => call<LoginState>('/api/ai/login/code', json('POST', { code })),
  aiLoginCancel: () => call<LoginState>('/api/ai/login/cancel', { method: 'POST' }),
  addReference: (f: File, kind: Reference['kind']) =>
    call<Reference>(`/api/ai/references?${new URLSearchParams({ name: f.name, kind })}`,
      { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: f }),
  deleteReference: (id: string) => call<void>(`/api/ai/references/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  aiState: (id: string) => call<AiState>(`/api/projects/${encodeURIComponent(id)}/ai`),
  aiRun: (id: string, prompt?: string) =>
    call<{ run: string; started: boolean }>(`/api/projects/${encodeURIComponent(id)}/ai/run`, json('POST', { prompt: prompt ?? null })),
  aiCancel: (id: string) => call<{ cancelled: boolean }>(`/api/projects/${encodeURIComponent(id)}/ai/cancel`, { method: 'POST' }),
}

export const kb = (n: number) => n >= 1 << 20 ? `${(n / (1 << 20)).toFixed(1)} MB`
  : n >= 1024 ? `${(n / 1024).toFixed(n % 1024 ? 1 : 0)} KB` : `${n} B`

export const ago = (t: number) => {
  const s = Date.now() / 1000 - t
  if (s < 60) return 'agora'
  if (s < 3600) return `há ${Math.round(s / 60)} min`
  if (s < 86400) return `há ${Math.round(s / 3600)} h`
  return new Date(t * 1000).toLocaleDateString('pt-BR')
}
