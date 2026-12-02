import dayjs from 'dayjs'

const byteUnits = ['B', 'KB', 'MB', 'GB', 'TB'] as const

export function formatByteSize(bytes: number) {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  const unitIndex = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), byteUnits.length - 1)
  const value = bytes / 1024 ** unitIndex
  return `${value >= 10 || unitIndex === 0 ? value.toFixed(0) : value.toFixed(1)} ${byteUnits[unitIndex]}`
}

export function formatDateTime(value?: string | null) {
  if (!value) return '-'
  return dayjs(value).format('YYYY-MM-DD HH:mm')
}

export function formatScore(value?: number | null) {
  if (value === undefined || value === null) return '-'
  return value.toFixed(3)
}

export function compactText(value: string, maxLength = 80) {
  if (value.length <= maxLength) return value
  return `${value.slice(0, maxLength)}...`
}

export function formatRoleLabel(role?: string | null) {
  if (role === 'super_admin') return '超管'
  if (role === 'admin') return '管理员'
  if (role === 'user') return '用户'
  if (role === 'assistant') return 'AI'
  return role || '-'
}

export function formatTeamLabel(team?: string | null) {
  if (team === 'medical_affairs') return '医药事务'
  if (team === 'academic_research') return '学术研究'
  return team || '-'
}

export function formatVisibility(value?: string | null) {
  if (value === 'private') return '个人可见'
  if (value === 'team') return '团队可见'
  return value || '-'
}

export function formatDocumentStatus(status?: string | null) {
  if (status === 'mutation_blocked') return '变更待核对'
  if (isDocumentReady(status)) return '可问答'
  if (status === 'processing') return '处理中'
  if (isDocumentFailed(status)) return '失败'
  return status || '-'
}

export function isDocumentReady(status?: string | null) {
  return status === 'indexed' || status === 'ready' || status === 'completed'
}

export function isDocumentFailed(status?: string | null) {
  return status === 'error' || status === 'failed' || status === 'mutation_blocked'
}

export function getDocumentStatusTone(status?: string | null) {
  if (isDocumentReady(status)) return 'success'
  if (status === 'processing') return 'processing'
  if (isDocumentFailed(status)) return 'error'
  return 'default'
}

export function formatDocumentType(type?: string | null) {
  if (type === 'pdf') return 'PDF'
  if (type === 'text') return '文本'
  return type || '-'
}

export function formatHealthStatus(status?: string | null) {
  if (status === 'healthy') return '正常'
  if (status === 'degraded') return '降级'
  if (status === 'ok') return '正常'
  if (status === 'checking') return '检查中'
  if (status === 'error') return '异常'
  return status || '检查中'
}
