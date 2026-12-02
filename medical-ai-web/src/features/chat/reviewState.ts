type ReviewExecution = 'not_started' | 'running' | 'completed' | 'failed' | 'interrupted'
export type SupportState = 'supported' | 'contradicted' | 'insufficient'
export type HumanDecision = 'pending' | 'keep' | 'modify' | 'exclude'
export interface ReviewSource { id: string; title: string; excerpt: string; location?: string }
export interface ReviewClaim { id: string; start: number; end: number; original: string }
export interface ReviewAnswer { id: string; version: string; text: string; evidenceSnapshotId: string }
interface ClaimResult { claimId: string; original: string; checkedText: string; start: number; end: number; support: SupportState; reason: string; sourceIds: string[] }
export interface ReviewedClaim extends ReviewClaim { decision: HumanDecision; editedText: string; note: string; revision: number; checkedRevision: number | null; result: ClaimResult | null }
export interface ReviewState { answer: ReviewAnswer; claims: ReviewedClaim[]; sources: ReviewSource[]; execution: ReviewExecution; requestId: string | null; requestRevisions: Record<string, number>; error: string | null }
export interface ReviewResult { answerId: string; answerVersion: string; evidenceSnapshotId: string; requestId: string; claims: ClaimResult[] }

export function createReview(answer: ReviewAnswer, claims: ReviewClaim[], sources: ReviewSource[]): ReviewState {
  if (!answer.id || !answer.version || !answer.evidenceSnapshotId || claims.length > 5 || new Set(claims.map((c) => c.id)).size !== claims.length || new Set(sources.map((s) => s.id)).size !== sources.length) throw new Error('Invalid review identity')
  const ordered = [...claims].sort((a, b) => a.start - b.start)
  if (ordered.some((c, i) => !c.id || !Number.isInteger(c.start) || !Number.isInteger(c.end) || c.start < 0 || c.end <= c.start || answer.text.slice(c.start, c.end) !== c.original || (i > 0 && ordered[i - 1].end > c.start))) throw new Error('Claim does not bind to the answer')
  if (sources.some((s) => !s.id || !s.title || !s.excerpt)) throw new Error('Invalid source')
  return { answer: { ...answer }, claims: ordered.map((c) => ({ ...c, decision: 'pending', editedText: c.original, note: '', revision: 0, checkedRevision: null, result: null })), sources: sources.map((s) => ({ ...s })), execution: 'not_started', requestId: null, requestRevisions: {}, error: null }
}

export function beginReview(state: ReviewState, requestId: string): ReviewState {
  if (!requestId || !state.claims.length || state.execution === 'running') return state
  return { ...state, execution: 'running', requestId, requestRevisions: Object.fromEntries(state.claims.map((c) => [c.id, c.revision])), error: null }
}

export function finishReview(state: ReviewState, result: ReviewResult): ReviewState {
  if (state.execution !== 'running' || result.requestId !== state.requestId || result.answerId !== state.answer.id || result.answerVersion !== state.answer.version || result.evidenceSnapshotId !== state.answer.evidenceSnapshotId) return state
  if (!Array.isArray(result.claims)) return { ...state, execution: 'failed', requestId: null, error: '核对结果格式无效，请重新核对。' }
  const allowed = new Set(state.sources.map((s) => s.id)), ids = new Set(result.claims.map((c) => c?.claimId))
  const valid = result.claims.length === state.claims.length && ids.size === state.claims.length && result.claims.every((r) => {
    if (!r || typeof r.reason !== 'string' || !Array.isArray(r.sourceIds)) return false
    const claim = state.claims.find((c) => c.id === r.claimId)
    return claim && claim.original === r.original && claim.editedText === r.checkedText && claim.start === r.start && claim.end === r.end && state.requestRevisions[claim.id] === claim.revision && ['supported', 'contradicted', 'insufficient'].includes(r.support) && Boolean(r.reason.trim()) && new Set(r.sourceIds).size === r.sourceIds.length && r.sourceIds.every((id) => allowed.has(id)) && (r.support === 'insufficient' || r.sourceIds.length > 0)
  })
  if (!valid) return { ...state, execution: 'failed', requestId: null, error: '核对结果与当前回答或来源不一致，请重新核对。' }
  return { ...state, execution: 'completed', requestId: null, error: null, claims: state.claims.map((claim) => ({ ...claim, result: result.claims.find((item) => item.claimId === claim.id) ?? null, checkedRevision: claim.revision })) }
}

export function endReview(state: ReviewState, requestId: string, execution: 'failed' | 'interrupted', error: string): ReviewState {
  return state.execution === 'running' && state.requestId === requestId ? { ...state, execution, requestId: null, error } : state
}

export function updateReviewClaim(state: ReviewState, id: string, patch: { decision?: HumanDecision; editedText?: string; note?: string }): ReviewState {
  return { ...state, claims: state.claims.map((claim) => {
    if (claim.id !== id) return claim
    const text = patch.editedText ?? claim.editedText
    const changed = text !== claim.editedText
    return { ...claim, ...patch, editedText: text, revision: claim.revision + (changed ? 1 : 0), decision: changed ? 'modify' : (patch.decision ?? claim.decision) }
  }) }
}

export function displaySupport(claim: ReviewedClaim): SupportState | 'modified_pending' | 'unchecked' {
  if (claim.revision !== 0 && claim.checkedRevision !== claim.revision) return 'modified_pending'
  return claim.result && claim.checkedRevision === claim.revision ? claim.result.support : 'unchecked'
}
