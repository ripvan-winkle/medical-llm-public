import { Button, Input, Select, Space } from 'antd'
import { StatusTag } from '@/shared/ui/StatusTag'
import type { HumanDecision, ReviewState } from './reviewState'
import { displaySupport, updateReviewClaim } from './reviewState'
import './evidence-review.css'

const executionLabels = { not_started: '未开始', running: '核对中', completed: '完成', failed: '失败', interrupted: '中断' } as const
const supportLabels = { supported: '有支持', contradicted: '存在矛盾', insufficient: '证据不足', modified_pending: '修改后待核对', unchecked: '未核对' } as const
const decisions: { label: string; value: HumanDecision }[] = [{ label: '待处理', value: 'pending' }, { label: '保留', value: 'keep' }, { label: '修改', value: 'modify' }, { label: '排除', value: 'exclude' }]

export function EvidenceReview({ state, onChange, onOpenSource }: { state: ReviewState; onChange: (next: ReviewState) => void; onOpenSource: (sourceId: string) => void }) {
  return <section className="evidence-review" aria-label="关键结论核对">
    <header className="evidence-review-header"><div><strong>关键结论核对</strong><p>仅检查以下 {state.claims.length} 条结论；判断仅针对所列资料。</p></div><StatusTag status={state.execution === 'failed' ? 'danger' : state.execution === 'completed' ? 'success' : 'neutral'}>{executionLabels[state.execution]}</StatusTag></header>
    {state.error && <p role="alert" className="evidence-review-error">{state.error}</p>}
    {!state.claims.length && <p>当前回答没有可核对的结论。</p>}
    <ol className="evidence-review-list">{state.claims.map((claim, index) => {
      const currentSupport = displaySupport(claim)
      const support = state.execution === 'completed' || currentSupport === 'modified_pending' ? currentSupport : 'unchecked'
      const result = state.execution === 'completed' && support !== 'modified_pending' ? claim.result : null
      return <li key={claim.id} className="evidence-review-item">
        <div className="evidence-review-item-heading"><strong>回答第 {index + 1} 条</strong><StatusTag status={support === 'supported' ? 'success' : support === 'contradicted' ? 'danger' : support === 'insufficient' || support === 'modified_pending' ? 'warning' : 'neutral'}>{supportLabels[support]}</StatusTag></div>
        <p className="evidence-review-claim">{claim.original}</p>
        {result && <p className="evidence-review-reason">{result.reason}</p>}
        {result?.sourceIds.length ? <ul className="evidence-review-sources">{result.sourceIds.map((id) => { const source = state.sources.find((item) => item.id === id); return source ? <li key={id}><Button type="link" onClick={() => onOpenSource(id)}>{source.title}{source.location ? ` · ${source.location}` : ''}</Button><p>{source.excerpt}</p></li> : null })}</ul> : <p className="evidence-review-muted">{result ? '暂无可引用的原文' : '尚无有效核对来源'}</p>}
        <Space wrap className="evidence-review-actions"><label htmlFor={`decision-${claim.id}`}>人工处理</label><Select id={`decision-${claim.id}`} aria-label={`第 ${index + 1} 条人工处理`} value={claim.decision} options={decisions} onChange={(decision: HumanDecision) => onChange(updateReviewClaim(state, claim.id, { decision }))} /></Space>
        {(claim.decision === 'modify' || claim.editedText !== claim.original) && <label className="evidence-review-field">修改结论<Input.TextArea aria-label={`修改第 ${index + 1} 条结论`} value={claim.editedText} autoSize onChange={(event) => onChange(updateReviewClaim(state, claim.id, { editedText: event.target.value }))} /></label>}
        <label className="evidence-review-field">人工意见<Input.TextArea aria-label={`第 ${index + 1} 条人工意见`} value={claim.note} autoSize onChange={(event) => onChange(updateReviewClaim(state, claim.id, { note: event.target.value }))} /></label>
      </li>
    })}</ol>
  </section>
}
