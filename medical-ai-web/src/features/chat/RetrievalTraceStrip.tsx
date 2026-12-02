import type { RetrievalSummary } from '@/shared/api/types'
import { buildRetrievalTrace } from './retrievalSummaryViewModel'

const value = (count: number | null, durationMs: number | null) => {
  if (count === null) return '未记录'
  return durationMs === null ? String(count) : `${count} · ${durationMs.toFixed(1)} ms`
}

export function RetrievalTraceStrip({ summary }: { summary: RetrievalSummary }) {
  const trace = buildRetrievalTrace(summary)
  return (
    <div className="retrieval-trace" aria-label={`检索范围：${trace.scopeLabel}`}>
      <span className="retrieval-trace-title">{trace.title}：</span>
      {trace.showStages ? <ol aria-label="本次 RAG 检索流程">
        {trace.stages.map((stage) => <li key={stage.key} data-state={stage.state}><span aria-hidden>•</span>{stage.label} {value(stage.count, stage.durationMs)}</li>)}
      </ol> : null}
      {trace.degradations.length ? <span className="retrieval-trace-degraded">已降级：{trace.degradations.join('；')}</span> : null}
      {trace.fallbackLabel ? <span className="retrieval-trace-fallback">{trace.fallbackLabel}</span> : null}
    </div>
  )
}
