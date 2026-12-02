const protectedCodes = new Set(['ACCESS_CHANGED', 'EVIDENCE_CHANGED', 'AUTHORIZATION_UNAVAILABLE', 'PROVIDER_OUTCOME_UNKNOWN', 'NO_DOCUMENTS', 'NO_MATCH', 'CLARIFICATION_REQUIRED', 'INVALID_ANSWER_STRUCTURE', 'MODEL_UNAVAILABLE', 'ANSWER_TOO_LONG', 'CONVERSATION_MODE_MISMATCH', 'OPERATION_CONFLICT', 'STOPPED'])

export function isProtectedError(code: string) { return protectedCodes.has(code) }

export function parseProtectedError(payload: unknown): { code: string; message: string } | null {
  if (!payload || typeof payload !== 'object') return null
  const root = payload as Record<string, unknown>
  const detail = root.detail && typeof root.detail === 'object' ? root.detail as Record<string, unknown> : root
  if (typeof detail.code !== 'string' || !isProtectedError(detail.code)) return null
  return { code: detail.code, message: typeof detail.message === 'string' ? detail.message : '当前请求无法继续，请检查权限后重试。' }
}
