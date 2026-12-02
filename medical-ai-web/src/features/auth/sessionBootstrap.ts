import type { TokenResponse } from '../../shared/api/types'

interface BootstrapSessionOptions {
  refresh: () => Promise<TokenResponse>
  setSession: (token: string, user: TokenResponse['user']) => void
  clearSession: () => void
}

let bootstrapPromise: Promise<void> | null = null

export function bootstrapSessionOnce({ refresh, setSession, clearSession }: BootstrapSessionOptions): Promise<void> {
  if (!bootstrapPromise) {
    bootstrapPromise = refresh()
      .then((session) => {
        setSession(session.access_token, session.user)
      })
      .catch((error) => {
        clearSession()
        throw error
      })
      .finally(() => {
        bootstrapPromise = null
      })
  }

  return bootstrapPromise
}
