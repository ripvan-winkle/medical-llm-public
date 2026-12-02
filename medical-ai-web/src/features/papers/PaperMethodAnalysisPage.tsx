import { Alert, Button, Card, Collapse, Result, Skeleton, Space, Spin, Tag, Typography } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router'
import { papersApi, type PaperEvidence, type PaperMethodAnalysis } from '@/shared/api/papers'
import { MethodEvidenceDisclosure } from './MethodEvidenceDisclosure'
import { PaperEvidenceDrawer } from './PaperEvidenceDrawer'
import { PaperHelpTip } from './PaperHelpTip'
import { PaperNotesDrawer, type PaperNoteContext } from './PaperNotesDrawer'
import { PaperWorkspaceHeader } from './PaperWorkspaceHeader'

type MethodEvidence = NonNullable<PaperMethodAnalysis['content']>[string]['evidence'][number]

function toPaperEvidence(evidence: MethodEvidence, methodAnalysisId: number): PaperEvidence {
  return { ...evidence, method_analysis_id: methodAnalysisId, location_precision: 'section' }
}

export function PaperMethodAnalysisPage() {
  const paperId = Number(useParams().id)
  const analysisId = Number(useParams().analysisId)
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [translations, setTranslations] = useState<Record<string, { status: string; text?: string | null; error?: string | null }>>({})
  const [selectedEvidence, setSelectedEvidence] = useState<PaperEvidence | null>(null)
  const [notesOpen, setNotesOpen] = useState(false)
  const [noteContext, setNoteContext] = useState<PaperNoteContext>({ methodAnalysisId: analysisId })
  const paperQuery = useQuery({ queryKey: ['paper', paperId], queryFn: () => papersApi.get(paperId), enabled: paperId > 0 })
  const query = useQuery({ queryKey: ['paper-method-analysis', paperId, analysisId], queryFn: () => papersApi.getMethodAnalysis(paperId, analysisId), enabled: paperId > 0 && analysisId > 0, refetchInterval: (value) => ['pending', 'running'].includes(value.state.data?.status || '') ? 1500 : false })
  const memoryQuery = useQuery({ queryKey: ['paper-reading-memory', paperId], queryFn: () => papersApi.getReadingMemory(paperId), enabled: paperId > 0 })
  const { data: translationData, refetch: refetchTranslations } = useQuery({ queryKey: ['paper-method-translations', paperId, analysisId], queryFn: () => papersApi.listMethodTranslations(paperId, analysisId), enabled: paperId > 0 && analysisId > 0, refetchInterval: (value) => Object.values(translations).some((item) => ['pending', 'running'].includes(item.status)) || value.state.data?.some((item) => ['pending', 'running'].includes(item.status)) ? 1500 : false })
  const hasActiveTranslations = Object.entries(translations).some(([key, item]) => ['pending', 'running'].includes(item.status) && !translationData?.some((saved) => `${saved.source_kind}:${saved.source_key}:${saved.source_text}` === key && !['pending', 'running'].includes(saved.status)))

  useEffect(() => {
    if (!hasActiveTranslations) return
    const timer = window.setInterval(() => { void refetchTranslations() }, 1500)
    return () => window.clearInterval(timer)
  }, [hasActiveTranslations, refetchTranslations])

  if (query.isLoading || paperQuery.isLoading) return <Spin fullscreen description="正在加载方法精读工作区" />
  if (!query.data || !paperQuery.data) return <Result status="404" title="方法精读不存在、论文不存在或无权访问" />

  const analysis = query.data
  const openNotes = (context: PaperNoteContext = { methodAnalysisId: analysisId }) => { setNoteContext(context); setNotesOpen(true) }
  const openEvidence = (evidence: MethodEvidence) => { setSelectedEvidence(toPaperEvidence(evidence, analysisId)); void papersApi.updateReadingMemory(paperId, `method-analysis/${analysisId}`, evidence.fragment_id ? `fragment-${evidence.fragment_id}` : null, evidence.fragment_id) }
  const requestTranslation = async (sourceKind: 'fact' | 'interpretation' | 'evidence', sourceKey: string, sourceText: string) => {
    const key = `${sourceKind}:${sourceKey}:${sourceText}`
    if (translations[key]?.status === 'pending' || translations[key]?.status === 'running') return
    setTranslations((current) => ({ ...current, [key]: { status: 'pending' } }))
    try {
      const translation = await papersApi.translateMethodSource(paperId, analysisId, sourceKind, sourceKey, sourceText)
      setTranslations((current) => ({ ...current, [key]: { status: translation.status, text: translation.translated_text, error: translation.error_message } }))
      await queryClient.invalidateQueries({ queryKey: ['paper-method-translations', paperId, analysisId] })
    } catch {
      setTranslations((current) => ({ ...current, [key]: { status: 'failed', error: '中文释义暂不可用；英文原文仍可核对。' } }))
    }
  }
  const translationView = (sourceKind: 'fact' | 'interpretation' | 'evidence', sourceKey: string, sourceText: string) => {
    if (sourceText === '原文未找到') return null
    const key = `${sourceKind}:${sourceKey}:${sourceText}`
    const persisted = translationData?.find((item) => item.source_kind === sourceKind && item.source_key === sourceKey && item.source_text === sourceText)
    const local = translations[key]
    const persistedState = persisted ? { status: persisted.status, text: persisted.translated_text, error: persisted.error_message } : undefined
    const state = persistedState && (!local || !['pending', 'running'].includes(persistedState.status)) ? persistedState : local
    return <div className="paper-method-translation"><Button size="small" loading={state?.status === 'pending' || state?.status === 'running'} onClick={() => requestTranslation(sourceKind, sourceKey, sourceText)}>{state?.status === 'succeeded' ? '重新查看中文释义' : state?.status === 'failed' || state?.status === 'timed_out' ? '重试中文释义' : '查看中文释义'}</Button>{state?.text ? <Typography.Paragraph>中文释义：{state.text}</Typography.Paragraph> : null}{state?.error ? <Typography.Text type="danger">{state.error}</Typography.Text> : null}</div>
  }

  const dimensions = analysis.content ? Object.entries(analysis.content).map(([key, item]) => {
    const primaryEvidence = item.evidence[0]
    const isSupported = item.state === 'supported'
    const isNotApplicable = item.state === 'not_applicable'
    return { key, label: item.label, children: <section className="papers-method-dimension">
      <Typography.Text strong>文献事实</Typography.Text>
      {isNotApplicable ? <Alert type="info" showIcon message={`不适用：${item.reason}`} /> : <Typography.Paragraph>{item.fact || '原文未找到'}</Typography.Paragraph>}
      {!isSupported && !isNotApplicable ? <PaperHelpTip guidanceKey="notFound" /> : null}
      {isSupported && item.fact ? <Space wrap>{translationView('fact', key, item.fact)}{primaryEvidence ? <Button onClick={() => openEvidence(primaryEvidence)} size="small">核对事实证据</Button> : null}</Space> : null}
      {isSupported && item.interpretation ? <section className="paper-method-interpretation"><Typography.Text strong>AI 方法解读</Typography.Text><Typography.Paragraph>{item.interpretation}</Typography.Paragraph><Space wrap>{translationView('interpretation', key, item.interpretation)}{primaryEvidence ? <Button onClick={() => openEvidence(primaryEvidence)} size="small">核对解读证据</Button> : null}</Space></section> : null}
      {isSupported ? <section className="paper-method-evidence-list"><Typography.Text strong>本维度原文证据</Typography.Text>{item.evidence.map((evidence, index) => {
        const evidenceKey = `${key}:${evidence.fragment_id}:${index}`
        return <div key={`${evidence.fragment_id}-${index}`}><MethodEvidenceDisclosure evidence={evidence} onOpenEvidence={openEvidence} />{translationView('evidence', evidenceKey, evidence.original_text)}</div>
      })}</section> : null}
    </section> }
  }) : null
  const defaultDimensionKeys = dimensions?.filter((item) => /研究设计|核心方法|任务与方法/.test(item.label)).map((item) => item.key) ?? []

  const retry = () => { void papersApi.startMethodAnalysis(paperId, true).then((next) => navigate(`/papers/${paperId}/method-analyses/${next.id}`)) }

  return <div className="papers-page paper-method-page">
    <PaperWorkspaceHeader paper={paperQuery.data} onOpenNotes={() => openNotes({})} />
    <Space><Button onClick={() => navigate(`/papers/${paperId}`)}>返回论文详情</Button></Space>
    <section className="papers-method-summary papers-method-title"><Typography.Title level={3}>方法精读 <PaperHelpTip guidanceKey="methodRead" /> <Tag color="blue">AI 草稿</Tag><PaperHelpTip guidanceKey="aiDraft" /></Typography.Title><Typography.Text type="secondary">论文类型：{analysis.profile.label}；模板版本：{analysis.profile.template_version}；来源状态：{analysis.status === 'succeeded' ? '分析已完成，可回原文核对' : analysis.status === 'failed' ? '分析未完成，可保留已返回的原文证据' : '正在整理已解析原文'}；AI 草稿版本：{analysis.prompt_version}</Typography.Text>{memoryQuery.data?.last_anchor ? <Typography.Text type="secondary">上次查看：{memoryQuery.data.last_anchor}</Typography.Text> : null}</section>
    <Alert message="英文原文用于核对，锚点始终可见；中文释义仅按需生成，绝不替代原文或个人笔记。" showIcon type="info" />
    {analysis.status === 'pending' || analysis.status === 'running' ? <Card className="papers-method-background-task"><Alert message="方法精读任务会在后台继续；可随时返回论文详情，稍后回到此页恢复查看。" showIcon type="info" /><Skeleton active paragraph={{ rows: 5 }} title={false} /></Card> : null}
    {analysis.status === 'failed' ? <Alert message={analysis.error_message || '方法精读失败；已返回的原文证据仍可继续核对。'} type="error" showIcon action={<Button onClick={retry}>重试</Button>} /> : null}
    {dimensions ? <Collapse className="papers-method-accordion" defaultActiveKey={defaultDimensionKeys} items={dimensions} /> : null}
    {analysis.status === 'succeeded' && !analysis.content ? <Alert message="未获得可展示的方法结果；请回到论文详情检查解析状态后重试。" showIcon type="warning" /> : null}
    <Card title={<Space><span>我的方法笔记</span><PaperHelpTip guidanceKey="researchNote" /></Space>} extra={<Button onClick={() => openNotes({ methodAnalysisId: analysisId })}>打开方法笔记</Button>}><Typography.Text type="secondary">笔记在统一 Drawer 中管理，并与当前方法分析保持关联。</Typography.Text></Card>
    <p className="papers-privacy-notice">原文证据、AI 方法解读和个人笔记彼此隔离；论文仅自己可见。</p>
    <PaperEvidenceDrawer evidence={selectedEvidence} methodAnalysisId={analysisId} onAddNote={openNotes} onClose={() => setSelectedEvidence(null)} open={selectedEvidence !== null} paperId={paperId} />
    <PaperNotesDrawer context={noteContext} key={`${notesOpen}:${noteContext.initialContent || ''}`} onClose={() => setNotesOpen(false)} open={notesOpen} paperId={paperId} />
  </div>
}
