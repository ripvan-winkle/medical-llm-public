import type { RetrievalSummary } from '@/shared/api/types'
import { buildRetrievalTrace } from './retrievalSummaryViewModel'

const count = (value: number | null) => value === null ? '未记录' : String(value)

export function RetrievalSummaryPanel({ summary }: { summary?: RetrievalSummary | null }) {
  const trace = summary ? buildRetrievalTrace(summary) : null
  return (
    <details className="retrieval-summary">
      <summary>本次检索过程</summary>
      {!trace ? <p>未记录</p> : <>
        <p>检索范围：{trace.scopeLabel}</p>
        {trace.showStages ? <p>召回 {count(trace.stages[0].count)} · 重排 {count(trace.stages[1].count)} · 采用 {count(trace.stages[2].count)}</p> : null}
        <p>召回与重排数量按实际检索累计，可能包含重复候选；采用数量为最终引用数量。</p>
        {trace.showStages ? <ul>{trace.stages.slice(0, 2).map((stage) => <li key={stage.key}>{stage.label}耗时：{stage.durationMs === null ? '未记录' : `${stage.durationMs.toFixed(1)} ms`}</li>)}</ul> : null}
        {!trace.showStages ? <p>{trace.fallbackLabel ?? '未记录'}</p> : null}
        {trace.degradations.length ? <ul>{trace.degradations.map((reason, index) => <li key={`${reason}-${index}`}>{reason}</li>)}</ul> : null}
      </>}
    </details>
  )
}
