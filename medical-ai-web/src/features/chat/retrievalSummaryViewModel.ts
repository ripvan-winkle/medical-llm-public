import type { RetrievalSummary } from '@/shared/api/types'

type RetrievalStageState = 'recorded' | 'degraded' | 'not_recorded'

interface RetrievalStageView {
  key: 'retrieval' | 'rerank' | 'selection'
  label: string
  count: number | null
  durationMs: number | null
  state: RetrievalStageState
}

export interface RetrievalTraceView {
  title: string
  showStages: boolean
  scopeLabel: string
  stages: RetrievalStageView[]
  degradations: string[]
  fallbackLabel: string | null
}

const scopeLabels = { selected_collection: '当前课题资料', permitted_knowledge_base: '有权访问的知识库' } as const
const degradationLabels: Record<string, string> = { hybrid_to_dense: '混合检索已降级为向量检索', reranker_to_keyword: '重排已降级为关键词重排' }
const fallbackLabels: Record<string, string> = { safety_risk: '安全风险提示', below_display_threshold: '未达到知识库展示阈值' }

const finiteNonNegative = (value: unknown): number | null => typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : null

export function buildRetrievalTrace(summary: RetrievalSummary): RetrievalTraceView {
  const degradations = (summary.degradations ?? []).map((code) => degradationLabels[code] ?? '发生未分类降级')
  const hasRerankFallback = summary.degradations?.includes('reranker_to_keyword') ?? false
  return {
    title: summary.fallback_reason ? '本次处理' : '本次 RAG',
    showStages: !summary.fallback_reason,
    scopeLabel: summary.scope ? scopeLabels[summary.scope] : '未记录',
    stages: [
      { key: 'retrieval', label: '检索', count: finiteNonNegative(summary.candidate_count), durationMs: finiteNonNegative(summary.durations_ms?.retrieval), state: finiteNonNegative(summary.candidate_count) === null ? 'not_recorded' : 'recorded' },
      { key: 'rerank', label: '重排', count: finiteNonNegative(summary.reranked_count), durationMs: finiteNonNegative(summary.durations_ms?.rerank), state: hasRerankFallback ? 'degraded' : finiteNonNegative(summary.reranked_count) === null ? 'not_recorded' : 'recorded' },
      { key: 'selection', label: '采用', count: finiteNonNegative(summary.selected_count), durationMs: null, state: finiteNonNegative(summary.selected_count) === null ? 'not_recorded' : 'recorded' },
    ],
    degradations,
    fallbackLabel: summary.fallback_reason ? fallbackLabels[summary.fallback_reason] ?? '发生未分类降级' : null,
  }
}
