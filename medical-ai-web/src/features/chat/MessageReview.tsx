import { useCallback, useEffect, useRef, useState } from 'react'
import { Button, Space } from 'antd'
import { chatApi } from '@/shared/api/endpoints'
import { generateId } from '@/shared/lib/id'
import { EvidenceReview } from './EvidenceReview'
import { isDefinitiveReviewDenial } from './reviewDrafts'
import { beginReview, createReview, endReview, finishReview, updateReviewClaim } from './reviewState'
import type { HumanDecision, ReviewState } from './reviewState'
export interface ReviewDraft { version: string; snapshot: string; claims: Array<{ id: string; decision: HumanDecision; editedText: string; note: string }> }
import type { ReviewOperation } from '@/shared/api/types/review'
import type { SelectedCitation } from './chatTypes'

export function MessageReview({ userId, conversationId, messageId, onSource, onSourceStart, drafts, draftKey }: { userId: number; conversationId: number; messageId: number; drafts: Map<string, ReviewDraft>; draftKey: string; onSource: (source: SelectedCitation | null, token?: number) => void; onSourceStart: () => number }) {
  const key = `medical-ai:review:${userId}:${conversationId}:${messageId}`
  const [operationId, setOperationId] = useState(() => sessionStorage.getItem(key))
  const [review, setReview] = useState<ReviewState | null>(null)
  const [operation, setOperation] = useState<ReviewOperation | null>(null)
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const alive = useRef(true), serial = useRef(0), pending = useRef(false), retained = useRef<ReviewState | null>(null)
  useEffect(() => { if (review) retained.current = review }, [review])
  const clear = useCallback((message: string) => { retained.current = null; drafts.delete(draftKey); setReview(null); onSource(null); setNotice(message) }, [drafts, draftKey, onSource])
  const handleReadError = useCallback((error: unknown, message: string) => {
    const status = (error as { response?: { status?: number } }).response?.status
    if (isDefinitiveReviewDenial(status)) clear(message)
    else { setReview(null); onSource(null); setNotice('暂时无法核验来源或任务状态，请稍后检查。') }
  }, [clear, onSource])
  const restore = useCallback((state: ReviewState) => {
    const draft = drafts.get(draftKey)
    if (!draft || draft.version !== state.answer.version || draft.snapshot !== state.answer.evidenceSnapshotId) { drafts.delete(draftKey); return state }
    return draft.claims.reduce((current, claim) => current.claims.some((item) => item.id === claim.id) ? updateReviewClaim(current, claim.id, { decision: claim.decision, editedText: claim.editedText, note: claim.note }) : current, state)
  }, [drafts, draftKey])
  function change(next: ReviewState) {
    drafts.set(draftKey, { version: next.answer.version, snapshot: next.answer.evidenceSnapshotId, claims: next.claims.map(({ id, decision, editedText, note }) => ({ id, decision, editedText, note })) })
    setReview(next)
  }
  const apply = useCallback((status: ReviewOperation) => {
    setOperation(status)
    if (status.state === 'complete' && status.answer && status.claims && status.sources && status.result) {
      const answer = status.answer, claims = status.claims, sources = status.sources, result = status.result
      setReview((rendered) => {
        const previous = rendered ?? retained.current
        const same = previous && previous.answer.id === answer.id && previous.answer.version === answer.version && previous.answer.evidenceSnapshotId === answer.evidenceSnapshotId
        if (same && previous.execution === 'completed') return previous
        const initial = same ? previous : createReview(answer, claims, sources)
        return restore(finishReview(initial.execution === 'running' ? initial : beginReview(initial, status.operation_id), result))
      })
      setNotice(''); return
    }
    if (status.state === 'failed' || status.state === 'interrupted') {
      setReview((current) => current ? endReview(current, status.operation_id, status.state === 'failed' ? 'failed' : 'interrupted', status.upstream_unknown ? '上游执行状态尚未确认。' : '本次核对未完成。') : current)
      setNotice(status.upstream_unknown ? '上游执行状态尚未确认，请稍后检查。' : status.state === 'failed' ? '核对失败，可重试。' : '核对已中断，可重试。')
    } else setNotice('核对进行中，可检查状态或停止。')
  }, [restore])
  const check = useCallback(async (id: string) => {
    const request = ++serial.current
    try {
      const status = await chatApi.reviewStatus(conversationId, messageId, id)
      const snapshot = status.state === 'complete' ? null : await chatApi.reviewSnapshot(conversationId, messageId)
      if (!alive.current || request !== serial.current) return
      if (snapshot) setReview((current) => current ?? retained.current ?? restore(beginReview(createReview(snapshot.answer, snapshot.claims, snapshot.sources), id)))
      apply(status)
    } catch (error) { if (alive.current && request === serial.current) { setOperation(null); handleReadError(error, '来源不可访问或任务状态尚未确认，请稍后检查。') } }
  }, [apply, conversationId, handleReadError, messageId, restore])
  useEffect(() => {
    alive.current = true
    if (operationId && !pending.current) void Promise.resolve().then(() => check(operationId))
    const onFocus = () => { onSource(null); setReview(null) }
    window.addEventListener('focus', onFocus)
    return () => { alive.current = false; serial.current += 1; window.removeEventListener('focus', onFocus) }
  }, [check, operationId, onSource])
  async function prepare() {
    if (pending.current) return
    pending.current = true; setBusy(true); const request = ++serial.current
    try {
      const snapshot = await chatApi.reviewSnapshot(conversationId, messageId)
      if (!alive.current || request !== serial.current) return
      const next = restore(createReview(snapshot.answer, snapshot.claims, snapshot.sources))
      setReview(next); setNotice(next.claims.length && next.sources.length ? '' : '当前回答缺少可绑定的结论或有效来源，不能发起核对。')
    } catch (error) { if (alive.current && request === serial.current) handleReadError(error, '回答尚未完成、来源不可访问或无法建立核对快照。') }
    finally { pending.current = false; if (alive.current) setBusy(false) }
  }
  async function start() {
    if (!review || pending.current || review.claims.some((claim) => claim.editedText !== claim.original) || (operationId && (!operation || operation.upstream_unknown || !['failed', 'interrupted'].includes(operation.state)))) return
    pending.current = true; setBusy(true)
    const id = operationId ?? generateId(), fresh = !operationId
    try {
      sessionStorage.setItem(key, id); setOperationId(id); setReview((current) => current ? beginReview(current, id) : current)
      const status = await chatApi.startReview(conversationId, messageId, id)
      if (!alive.current) return
      apply(status); if (status.state === 'complete') await check(id)
    } catch (error) {
      if (!alive.current) return
      const code = (error as { response?: { status?: number } }).response?.status
      if (fresh && code === 503) { sessionStorage.removeItem(key); setOperationId(null); setOperation(null); setReview((current) => current ? endReview(current, id, 'failed', '核对服务尚未启用，普通问答可继续。') : current); setNotice('核对服务尚未启用，普通问答可继续。') }
      else { setOperation(null); setNotice('任务状态尚未确认，请检查原任务，避免重复发起。') }
    } finally { pending.current = false; if (alive.current) setBusy(false) }
  }
  async function stop() {
    if (!operationId || !operation?.attempt_id || pending.current) return
    pending.current = true; setBusy(true)
    try { await chatApi.stopReview(conversationId, messageId, operationId, operation.attempt_id); await check(operationId) }
    catch { if (alive.current) { setOperation(null); setNotice('停止结果尚未确认，请检查原任务。') } }
    finally { pending.current = false; if (alive.current) setBusy(false) }
  }
  async function openSource(sourceId: string) {
    if (!operationId) return
    const request = ++serial.current, sourceToken = onSourceStart()
    try { const item = await chatApi.reviewSource(conversationId, messageId, operationId, sourceId); if (alive.current && request === serial.current) onSource({ index: 0, citation: { content: item.excerpt, filename: item.title, section_label: item.location } }, sourceToken) }
    catch (error) { if (alive.current && request === serial.current) { setOperation(null); handleReadError(error, '核对来源已不可访问或发生变化。') } }
  }
  const edited = review?.claims.some((claim) => claim.editedText !== claim.original)
  const canStart = review && review.claims.length > 0 && review.sources.length > 0 && !edited && (!operationId || (operation && !operation.upstream_unknown && ['failed', 'interrupted'].includes(operation.state)))
  return <div className="message-review">
    {!review && !operationId && <Button size="small" loading={busy} onClick={() => void prepare()}>核对关键结论</Button>}
    {review && <><EvidenceReview state={review} onChange={change} onOpenSource={(id) => void openSource(id)} /><p>人工处理仅保留在当前页面，刷新后不会保存。</p>{edited && <p>修改后的结论暂不支持重新核对，仍为待核对状态。</p>}</>}
    {notice && <p role="status">{notice}</p>}
    <Space wrap>
      {canStart && <Button size="small" type="primary" loading={busy} onClick={() => void start()}>{operationId ? '重试核对' : '开始核对'}</Button>}
      {operationId && <Button size="small" disabled={busy} onClick={() => void check(operationId)}>检查核对状态</Button>}
      {operation?.state === 'running' && <Button size="small" disabled={busy} onClick={() => void stop()}>停止核对</Button>}
    </Space>
  </div>
}
