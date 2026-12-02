export interface GuestError { code: string; message: string }
const guestCodes = new Set(['GUEST_CLOSED', 'GUEST_EXPIRED', 'GUEST_FORBIDDEN', 'GUEST_LIMIT', 'GUEST_CONCURRENCY'])

export function parseGuestError(payload: unknown): GuestError | null {
  if (!payload || typeof payload !== 'object') return null
  const root = payload as Record<string, unknown>
  const detail = root.detail && typeof root.detail === 'object' ? root.detail as Record<string, unknown> : root
  return typeof detail.code === 'string' && guestCodes.has(detail.code)
    ? { code: detail.code, message: typeof detail.message === 'string' ? detail.message : '游客请求暂不可用，请稍后重试。' }
    : null
}

export function createGuestNoticeController(publish: (notice: GuestError | null) => void) {
  let current: GuestError | null = null
  let expirySeen = false
  let epoch = 0
  return {
    epoch: () => epoch,
    handle(payload: unknown, requestEpoch = epoch) {
      const error = parseGuestError(payload)
      if (error && requestEpoch === epoch && !expirySeen && (!current || error.code === 'GUEST_EXPIRED')) {
        current = error
        if (error.code === 'GUEST_EXPIRED') expirySeen = true
        publish(error)
      }
      return error
    },
    invalidate() { epoch += 1 },
    acknowledge() { current = null; publish(null) },
    reset() { epoch += 1; expirySeen = false; current = null; publish(null) },
  }
}

export function isolateSession(previousId: number | undefined, nextId: number | undefined, clearCache: () => void, clearConversation: () => void) {
  if (nextId === undefined || previousId !== nextId) { clearCache(); clearConversation() }
}
