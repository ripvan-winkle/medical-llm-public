import type { LocalMessage } from './chatTypes'
import type { StudyProcessing } from '@/shared/api/types'

export function messageResultLabel(message: LocalMessage) {
  const study = message.studyProcessing?.version === 1 ? message.studyProcessing : undefined
  if (study?.outcome === 'failed' && study.citation_binding === 'failed') return '引文绑定失败'
  if (study?.outcome === 'unsupported') return '资料未提供答案'
  if (study?.outcome === 'premise_unverified') return '资料不足以判断前提'
  if (study?.outcome === 'failed') return '资料回答处理失败'

  if (message.mode !== 'member-chat') return null
  if (message.answerMode === 'ordinary') return '普通问答'
  if (message.answerMode === 'auto') {
    if (message.usedKnowledgeBase) return '自动 · 团队资料'
    if (message.fallbackReason === 'no_match') return '自动 · 未找到相关资料，已使用通用回答'
    if (message.fallbackReason === 'retrieval_disabled') return '自动 · 资料功能关闭，已使用通用回答'
    if (message.fallbackReason === 'retrieval_unavailable') return '自动 · 检索暂不可用，已使用通用回答'
  }
  return '历史未记录处理状态'
}

export function studyFailureNotice(study?: StudyProcessing | null) {
  return study?.version === 1 && study.outcome === 'failed' && study.citation_binding === 'failed'
    ? '引文绑定失败，本轮未展示引文。可通过「使用资料」检查或调整资料范围。'
    : null
}
