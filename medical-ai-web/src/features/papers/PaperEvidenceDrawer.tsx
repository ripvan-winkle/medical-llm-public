import { Alert, Button, Input, Segmented, Space, Tag, Typography } from 'antd'
import { ExternalLink, NotebookPen } from 'lucide-react'
import { useRef, useState } from 'react'
import { papersApi, type PaperEvidence, type PaperFollowUp, type PaperFollowUpEvidenceRef } from '@/shared/api/papers'
import { PaperWorkspaceDrawer } from './PaperWorkspaceDrawer'

type PaperEvidenceDrawerProps = {
  paperId: number
  evidence: PaperEvidence | null
  open: boolean
  onClose: () => void
  onAddNote?: (context: { fragmentId?: number; methodAnalysisId?: number; initialContent?: string }) => void
  methodAnalysisId?: number
}

const evidenceSourceHash = async (originalText: string) => {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(originalText))
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('')
}

const followUpMatchesEvidence = async (followUp: PaperFollowUp, paperId: number, evidenceRef: PaperFollowUpEvidenceRef, evidence: PaperEvidence | null) => {
  const anchorKind = evidenceRef.kind === 'fragment' ? 'fragment' : 'method_evidence'
  if (!evidence?.original_text || !followUp.scope?.source_hash) return false
  return followUp.contract_version === 'v5' && followUp.source_boundary !== null && followUp.answer_kind !== null && followUp.scope.follow_up_contract_version === followUp.contract_version && followUp.scope.paper_id === paperId && followUp.scope.anchor_kind === anchorKind && followUp.scope.anchor_id === evidenceRef.id && followUp.scope.source_hash === await evidenceSourceHash(evidence.original_text) && followUp.evidence?.original_text === evidence.original_text
}

export function PaperEvidenceDrawer({ paperId, evidence, open, onClose, onAddNote, methodAnalysisId }: PaperEvidenceDrawerProps) {
  const [question, setQuestion] = useState('')
  const [followUp, setFollowUp] = useState<PaperFollowUp | null>(null)
  const [followUpError, setFollowUpError] = useState<string | null>(null)
  const requestSequence = useRef(0)
  const [isAsking, setIsAsking] = useState(false)
  const [activeView, setActiveView] = useState<'original' | 'translation' | 'interpretation'>('translation')
  const resolvedMethodAnalysisId = methodAnalysisId ?? evidence?.method_analysis_id
  const noteContext = {
    ...(evidence?.fragment_id !== undefined && evidence.fragment_id !== null ? { fragmentId: evidence.fragment_id } : {}),
    ...(resolvedMethodAnalysisId !== undefined && resolvedMethodAnalysisId !== null ? { methodAnalysisId: resolvedMethodAnalysisId } : {}),
  }
  const canAsk = noteContext.fragmentId !== undefined || noteContext.methodAnalysisId !== undefined
  const evidenceRef: PaperFollowUpEvidenceRef | null = noteContext.fragmentId !== undefined ? { kind: 'fragment', id: noteContext.fragmentId } : noteContext.methodAnalysisId !== undefined ? { kind: 'method_analysis', id: noteContext.methodAnalysisId } : null
  const visibleView = activeView === 'translation' && !evidence?.translation ? 'original' : activeView
  const ask = async () => {
    const trimmed = question.trim()
    if (!trimmed || isAsking || !canAsk || !evidenceRef) return
    const currentRequest = ++requestSequence.current
    setIsAsking(true)
    setFollowUpError(null)
    try {
      const response = await papersApi.createFollowUp(paperId, trimmed, evidenceRef)
      if (currentRequest !== requestSequence.current || !await followUpMatchesEvidence(response, paperId, evidenceRef, evidence)) {
        setFollowUp(null)
        setFollowUpError('当前证据已变化，请重新提问。')
        return
      }
      setFollowUp(response)
    } finally { setIsAsking(false) }
  }

  return <PaperWorkspaceDrawer
    className="paper-evidence-drawer"
    closeLabel="证据"
    footer={<Space wrap><Button href={papersApi.fileUrl(paperId)} icon={<ExternalLink size={15} />} target="_blank">打开原始 PDF</Button><Button disabled={!onAddNote} icon={<NotebookPen size={15} />} onClick={() => onAddNote?.(noteContext)} type="primary">添加笔记</Button></Space>}
    onClose={onClose}
    open={open}
    title="证据核对"
  >
    {evidence ? <div className="paper-evidence-content">
      <Space size={6} wrap><Tag>{evidence.section_title || '原文片段'}</Tag><Tag color={evidence.location_precision === 'section' ? 'gold' : 'blue'}>{evidence.location_label}</Tag></Space>
      <section className="paper-evidence-layer paper-evidence-why"><Typography.Text strong>为什么引用</Typography.Text><Typography.Paragraph>此片段直接支撑当前研读内容，位置为 {evidence.location_label}；请结合英文原文核对。</Typography.Paragraph></section>
      <Segmented aria-label="证据内容视图" onChange={(value) => setActiveView(value as typeof activeView)} options={[{ label: '原文', value: 'original' }, { label: '中文释义', value: 'translation' }, { label: 'AI 解读', value: 'interpretation' }]} value={visibleView} />
      {visibleView === 'original' ? <section className="paper-evidence-layer"><Typography.Text strong>英文原文</Typography.Text><Typography.Paragraph className="paper-evidence-original">{evidence.original_text}</Typography.Paragraph></section> : null}
      {visibleView === 'translation' ? <section className="paper-evidence-layer paper-evidence-translation"><Typography.Text strong>中文释义</Typography.Text><Typography.Paragraph>{evidence.translation}</Typography.Paragraph></section> : null}
      {visibleView === 'interpretation' ? evidence.explanation ? <section className="paper-evidence-layer paper-evidence-interpretation"><Typography.Text strong>AI 解读</Typography.Text><Typography.Paragraph>{evidence.explanation}</Typography.Paragraph></section> : <Alert message="该证据暂无 AI 解读，请以英文原文为准。" showIcon type="info" /> : null}
      <section className="paper-evidence-layer">
        <Typography.Text strong>仅限当前证据的追问</Typography.Text>
        {canAsk ? <><Input.TextArea aria-label="当前证据追问" maxLength={2000} onChange={(event) => { requestSequence.current += 1; setQuestion(event.target.value); setFollowUp(null); setFollowUpError(null) }} placeholder="针对当前原文证据提问" rows={2} value={question} />
        <Button disabled={!question.trim()} loading={isAsking} onClick={ask} size="small">核对当前原文</Button></> : <Alert message="当前展示仅有章节级原文，尚无稳定片段锚点；请从推荐精读片段或方法证据发起追问。" showIcon type="info" />}
        {followUpError ? <Alert message={followUpError} showIcon type="warning" /> : null}
        {followUp ? <div><Alert message={followUp.answer_kind === 'refusal' ? '该问题超出当前证据范围。' : followUp.answer_kind === 'unavailable' ? '暂时无法核对当前证据。' : '回答仅基于当前论文的当前证据。'} showIcon type={followUp.answer_kind === 'grounded_interpretation' || followUp.answer_kind === 'explicit_absence' ? 'info' : 'warning'} /><Typography.Paragraph>{followUp.answer}</Typography.Paragraph>{followUp.evidence ? <Typography.Text type="secondary">来源：{followUp.evidence.section_title || '当前证据'} · {followUp.evidence.location_label}</Typography.Text> : null}{followUp.answer_kind === 'grounded_interpretation' || followUp.answer_kind === 'explicit_absence' ? <Button icon={<NotebookPen size={15} />} onClick={() => onAddNote?.({ ...noteContext, initialContent: `追问：${followUp.question}\n\n回答：${followUp.answer}\n\n来源：${followUp.evidence?.section_title || '当前证据'} · ${followUp.evidence?.location_label || '当前位置'}` })}>将回答加入笔记</Button> : null}</div> : null}
      </section>
    </div> : <Typography.Text type="secondary">请选择一条有原文锚点的证据进行核对。</Typography.Text>}
  </PaperWorkspaceDrawer>
}
