// The studio has no login of its own: it answers only this computer (the backend refuses other hosts). Publishing uses
// the SDK's marketplace sign-in (ui/Account.tsx). The screens keep asking useAuth/useFeature as before: here everything is open.
import { createContext, useContext, type ReactNode } from 'react'

export type Feature = 'ai' | 'mcp'
export type Me = { id: string; name: string; email: string | null; admin: boolean; features: Feature[] }
type Ctx = { ready: boolean; me: Me | null; denied: string }

const LOCAL: Me = { id: 'local', name: 'local', email: null, admin: true, features: ['ai', 'mcp'] }
const AuthContext = createContext<Ctx>({ ready: true, me: LOCAL, denied: '' })

export const useAuth = (): Ctx => useContext(AuthContext)

/** does the person have this feature? Here, always (the AI runs with the Claude Code of this computer) */
export const useFeature = (f: Feature): boolean => !!useAuth().me?.features.includes(f)

export function AuthProvider({ children }: { children: ReactNode }) {
  return <AuthContext.Provider value={{ ready: true, me: LOCAL, denied: '' }}>{children}</AuthContext.Provider>
}
