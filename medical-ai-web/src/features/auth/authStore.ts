import { guestNoticeController } from './guestErrors'
import { isolateSession } from './guestPolicy'
import { queryClient } from '@/app/queryClient'
import { create } from 'zustand'
import type { User } from '@/shared/api/types'

interface AuthState {
  token: string | null
  user: User | null
  initialized: boolean
  setSession: (token: string, user: User) => void
  clearSession: () => void
  markInitialized: () => void
}

export const useAuthStore = create<AuthState>()((set) => ({
  token: null,
  user: null,
  initialized: false,
  setSession: (token, user) => {
    const previousId = useAuthStore.getState().user?.id
    isolateSession(previousId, user.id, () => queryClient.clear(), () => { window.sessionStorage.removeItem('medical-ai:last-conversation-id'); if (previousId !== undefined) { window.sessionStorage.removeItem('medical-ai:pending-chat-operation'); window.sessionStorage.removeItem('medical-ai:pending-document-operation') } })
    if (previousId !== user.id) guestNoticeController.reset()
    set({ token, user, initialized: true })
  },
  clearSession: () => { guestNoticeController.invalidate(); isolateSession(useAuthStore.getState().user?.id, undefined, () => queryClient.clear(), () => { window.sessionStorage.removeItem('medical-ai:last-conversation-id'); window.sessionStorage.removeItem('medical-ai:pending-chat-operation'); window.sessionStorage.removeItem('medical-ai:pending-document-operation') }); set({ token: null, user: null, initialized: true }) },
  markInitialized: () => set({ initialized: true }),
}))
