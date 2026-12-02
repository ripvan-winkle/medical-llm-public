import type { User } from '@/shared/api/types'

export function isAcademicChatMember(user: User | null) {
  return Boolean(user?.is_active && user.is_guest === false && user.role === 'user' && user.team_value === 'academic_research')
}

export function ragCapability(user: { is_active: boolean; is_guest?: boolean } | null, enabled: unknown, pending: boolean, failed: boolean) {
  if (user?.is_guest) return { canSend: false, reason: '游客暂不支持资料问答。' }
  if (!user?.is_active) return { canSend: false, reason: '请先登录有效的成员账号。' }
  if (user.is_guest !== false) return { canSend: false, reason: '无法确认账号类型，请重新登录。' }
  if (failed) return { canSend: false, reason: '无法确认资料问答状态，请稍后重试。' }
  if (pending) return { canSend: false, reason: '正在确认资料问答状态…' }
  if (enabled !== true) return { canSend: false, reason: '资料问答暂不可用，请稍后重试。' }
  return { canSend: true, reason: null }
}

export function memberChatCapability(user: { is_active: boolean; is_guest?: boolean } | null, enabled: unknown) {
  if (!user?.is_active) return { canSend: false, reason: '请先登录有效的成员账号。' }
  if (user.is_guest !== false) return { canSend: false, reason: '无法确认有效的成员账号，请重新登录。' }
  if (enabled === false) return { canSend: false, reason: '普通聊天暂不可用，请稍后再试。' }
  return { canSend: true, reason: null }
}
