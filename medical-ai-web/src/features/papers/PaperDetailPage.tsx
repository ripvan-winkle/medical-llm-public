import { Alert, Button, Card, Input, Popconfirm, Result, Select, Space, Spin, Tag, Typography } from 'antd'
import { LockKeyhole } from 'lucide-react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router'
import { papersApi, type PaperEvidence, type PaperPanorama, type PaperPanoramaItem } from '@/shared/api/papers'
import { formatByteSize } from '@/shared/lib/format'
import { PaperEvidenceDrawer } from './PaperEvidenceDrawer'
import { PaperHelpTip } from './PaperHelpTip'
import { PaperNotesDrawer, type PaperNoteContext } from './PaperNotesDrawer'
import { PaperWorkspaceHeader } from './PaperWorkspaceHeader'

const userStatusOptions = [
  { value: 'pending', label: '待处理' }, { value: 'pre_read', label: 'AI 已预读' }, { value: 'worth_reading', label: '值得精读' },
  { value: 'reading', label: '阅读中' }, { value: 'value_extracted', label: '已提取价值' }, { value: 'not_relevant', label: '暂不相关' }, { value: 'archived', label: '已归档' },
]
const relevanceLabel = { high: '高相关', partial: '部分相关', low: '低相关' }
const relevanceColor = { high: 'green', partial: 'gold', low: 'default' } as const
const parseStatusLabel: Record<string, string> = { parsing: '正在解析', parsed: '解析完成', parse_failed: '解析失败' }
const preReadStatusLabel: Record<string, string> = { pending: '等待预读', pre_reading: 'AI 正在预读', pre_read_done: 'AI 已完成预读', pre_read_failed: 'AI 预读失败' }
const suggestedStatusLabel: Record<string, string> = { worth_reading: '建议精读', not_relevant: '建议暂不相关', archived: '建议归档' }
const overviewLabels: Array<[keyof PaperPanorama['overview'], string]> = [
  ['background', '研究背景与问题'], ['method', '核心方法'], ['data_validation', '数据与验证'], ['results', '主要结果'], ['limitations', '主要局限'], ['highlights', '值得关注'],
]

function hasEvidence(item: PaperPanoramaItem | undefined) {
  return Boolean(item?.evidence?.length)
}

export function PaperDetailPage() {
  const paperId = Number(useParams().id)
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [direction, setDirection] = useState<{ paperId: number; value: string | null }>({ paperId, value: null })
  const [profileOverride, setProfileOverride] = useState<{ paperId: number | null; value: string; reason: string }>({ paperId: null, value: 'unknown', reason: '' })
  const [methodAnalysisId, setMethodAnalysisId] = useState<number | null>(null)
  const [selectedEvidence, setSelectedEvidence] = useState<PaperEvidence | null>(null)
  const [notesOpen, setNotesOpen] = useState(false)
  const [noteContext, setNoteContext] = useState<PaperNoteContext>({})
  const [activeView, setActiveView] = useState<'overview' | 'fragments'>('overview')
  const [managementOpen, setManagementOpen] = useState(false)
  const restoredMemoryRef = useRef(false)
  const mainContentRef = useRef<HTMLElement | null>(null)
  const shouldFocusMainRef = useRef(false)
  const paperQuery = useQuery({
    queryKey: ['paper', paperId], queryFn: () => papersApi.get(paperId), enabled: Number.isInteger(paperId) && paperId > 0,
    refetchInterval: (query) => query.state.data?.parse_status === 'parsing' || query.state.data?.pre_read_status === 'pre_reading' ? 2000 : false,
  })
  const fragmentsQuery = useQuery({ queryKey: ['paper-fragments', paperId], queryFn: () => papersApi.listFragments(paperId), enabled: paperId > 0 })
  const memoryQuery = useQuery({ queryKey: ['paper-reading-memory', paperId], queryFn: () => papersApi.getReadingMemory(paperId), enabled: paperId > 0 })
  useEffect(() => {
    if (shouldFocusMainRef.current) {
      shouldFocusMainRef.current = false
      mainContentRef.current?.focus({ preventScroll: true })
      mainContentRef.current?.scrollIntoView({ block: 'start' })
    }
  }, [activeView])
  useEffect(() => {
    if (restoredMemoryRef.current || memoryQuery.data?.last_route !== 'detail/fragments') return
    restoredMemoryRef.current = true
    setActiveView('fragments')
  }, [memoryQuery.data?.last_route])
  if (paperQuery.isLoading) return <Spin fullscreen description="正在加载论文" />
  if (!paperQuery.data) return <Result status="404" title="论文不存在或无权访问" />
  const paper = paperQuery.data
  const panorama = paper.panorama
  const directionValue = direction.paperId === paper.id && direction.value !== null ? direction.value : paper.focus_direction || ''
  const refresh = async () => { await queryClient.invalidateQueries({ queryKey: ['papers'] }); await paperQuery.refetch() }
  const saveDirection = async () => {
    const nextDirection = directionValue.trim() || null
    await papersApi.updateFocusDirection(paper.id, nextDirection)
    setDirection({ paperId: paper.id, value: nextDirection || '' })
    await refresh()
  }
  const saveProfileOverride = async () => {
    const reason = profileOverride.reason.trim()
    if (!reason) return
    await papersApi.updateMethodProfileOverride(paper.id, profileOverride.value as 'clinical' | 'medical_imaging' | 'pharmacology' | 'review_or_reanalysis' | 'unknown', reason)
    await refresh()
  }
  const startPreRead = async () => { await papersApi.preRead(paper.id, true); await refresh() }
  const openNotes = (context: PaperNoteContext = {}) => { setNoteContext(context); setNotesOpen(true) }
  const openEvidence = (evidence: PaperEvidence) => {
    const fragment = fragmentsQuery.data?.find((item) => item.original_text === evidence.original_text)
    const resolved = { ...evidence, fragment_id: evidence.fragment_id ?? fragment?.id ?? null }
    setSelectedEvidence(resolved)
    void papersApi.updateReadingMemory(paperId, 'detail/fragments', resolved.fragment_id ? `recommended-fragment:${resolved.fragment_id}` : null, resolved.fragment_id)
  }
  const resumeReading = () => {
    const route = memoryQuery.data?.last_route
    if (route === 'detail/fragments') {
      selectView('fragments')
    } else if (route?.startsWith('fragment/') && Number(route.split('/')[1])) navigate(`/papers/${paperId}/fragments/${route.split('/')[1]}`)
    else if (route?.startsWith('method-analysis/') && Number(route.split('/')[1])) navigate(`/papers/${paperId}/method-analyses/${route.split('/')[1]}`)
  }
  const selectView = (view: 'overview' | 'fragments') => {
    setManagementOpen(false)
    shouldFocusMainRef.current = true
    setActiveView(view)
  }
  const fileInformation = <div className="papers-file-information">
    <dl><dt>文件名</dt><dd>{paper.original_filename}</dd><dt>文件大小</dt><dd>{formatByteSize(paper.file_size)}（原始字节数：{paper.file_size} bytes）</dd><dt>上传时间</dt><dd>{new Date(paper.created_at).toLocaleString()}</dd><dt>解析状态</dt><dd>{parseStatusLabel[paper.parse_status] || '状态未知'}</dd><dt>预读状态</dt><dd>{preReadStatusLabel[paper.pre_read_status] || '状态未知'}</dd>{paper.parse_error ? <><dt>解析错误</dt><dd>{paper.parse_error}</dd></> : null}</dl>
  </div>

  return <div className="papers-page papers-detail-workspace">
    <PaperWorkspaceHeader paper={paper} onOpenNotes={() => openNotes()} />
    <section className="papers-detail-status" aria-label="论文隐私与当前状态"><Tag className="papers-private-tag" icon={<LockKeyhole size={13} />}>仅自己可见</Tag><Typography.Text type="secondary">{userStatusOptions.find((item) => item.value === paper.user_status)?.label} · {preReadStatusLabel[paper.pre_read_status] || '状态未知'}</Typography.Text></section>
    <nav className="papers-content-nav" aria-label="论文内容导航"><Button aria-pressed={activeView === 'overview'} onClick={() => selectView('overview')} type={activeView === 'overview' ? 'primary' : 'text'}>论文全景</Button><Button onClick={async () => { const analysis = await papersApi.startMethodAnalysis(paper.id); navigate(`/papers/${paper.id}/method-analyses/${analysis.id}`) }} disabled={paper.parse_status !== 'parsed'} type="text">方法精读</Button><Button aria-pressed={activeView === 'fragments'} onClick={() => selectView('fragments')} type={activeView === 'fragments' ? 'primary' : 'text'}>推荐片段</Button></nav>
    <main aria-live="polite" className="papers-detail-main-content" ref={mainContentRef} tabIndex={-1}>
      {activeView === 'overview' ? <>
        <Card className="papers-research-chain" title="研究链路">
          {panorama?.research_chain?.length ? <ol>{panorama.research_chain.map((item, index) => <li key={`${index}-${item.text}`}><Typography.Text>{item.text || '原文未找到'}</Typography.Text>{hasEvidence(item) ? <Button onClick={() => openEvidence(item.evidence[0])} size="small">核对证据</Button> : null}</li>)}</ol> : <Typography.Text type="secondary">研究链路将在全景生成后显示。</Typography.Text>}
        </Card>
        <Card className="papers-panorama" title={<Space><span>论文全景</span><Tag color="blue">{panorama?.source_kind === 'original_guide' ? '原文导读' : 'AI 草稿'}</Tag><PaperHelpTip guidanceKey="aiDraft" /></Space>}>
          {panorama ? <div className="papers-panorama-overview">{overviewLabels.map(([key, label]) => {
            const item = panorama.overview[key]
            return <section className="papers-panorama-item" key={key}><div className="papers-panorama-item-heading"><Typography.Text strong>{label}</Typography.Text>{hasEvidence(item) ? <Button onClick={() => openEvidence(item!.evidence[0])} size="small" type="link">证据 {item!.evidence.length}</Button> : null}</div><Typography.Paragraph ellipsis={{ rows: 3, expandable: 'collapsible', symbol: '展开' }}>{item?.text || '原文未找到'}</Typography.Paragraph></section>
          })}</div> : <Typography.Text type="secondary">全景将在预读完成后生成；没有可靠原文支撑的项目会显示“原文未找到”。</Typography.Text>}
        </Card>
        <section className="papers-detail-next"><Typography.Text strong>下一步</Typography.Text><Typography.Text type="secondary">根据当前状态选择解析、预读或方法精读；AI 草稿始终可回原文核对。</Typography.Text><Space wrap>
          {memoryQuery.data?.last_route === 'detail/fragments' || memoryQuery.data?.last_route?.startsWith('fragment/') || memoryQuery.data?.last_route?.startsWith('method-analysis/') ? <Button onClick={resumeReading}>继续上次研习</Button> : null}
          {paper.parse_status === 'parse_failed' ? <Button onClick={() => papersApi.retryParse(paper.id).then(refresh)} type="primary">重试解析</Button> : null}
          {paper.parse_status === 'parsed' && paper.pre_read_status !== 'pre_reading' ? <Popconfirm cancelText="取消" okText="重新预读" onConfirm={startPreRead} title="将创建新的 AI 分析版本，是否继续？"><Button type="primary">{paper.pre_read_content ? '重新预读' : '开始快速预读'}</Button></Popconfirm> : null}
          {paper.parse_status === 'parsed' ? <Space.Compact><Button onClick={async () => { const analysis = await papersApi.startMethodAnalysis(paper.id); setMethodAnalysisId(analysis.id); navigate(`/papers/${paper.id}/method-analyses/${analysis.id}`) }}>方法精读</Button><PaperHelpTip guidanceKey="methodRead" /></Space.Compact> : null}
        </Space></section>
        {methodAnalysisId ? <Alert message="方法精读任务已启动，可在结果页查看状态。" showIcon type="info" /> : null}
        {paper.pre_read_status === 'pre_reading' || paper.parse_status === 'parsing' ? <Alert message={paper.parse_status === 'parsing' ? '正在解析论文结构…' : 'AI 正在预读论文…'} showIcon type="info" /> : null}
        {paper.pre_read_status === 'pre_read_failed' ? <Alert message={paper.pre_read_error || 'AI 预读失败，请重试。'} showIcon type="error" /> : null}
      </> : <Card className="papers-pre-read" title={<Space><span>推荐片段</span><PaperHelpTip guidanceKey="closeRead" /><Tag color="blue">AI 草稿</Tag></Space>}>
        {paper.pre_read_content ? <><Typography.Paragraph strong>{paper.pre_read_content.summary_one_line || '暂无摘要'}</Typography.Paragraph><section><Typography.Text strong>相关性</Typography.Text><Typography.Paragraph><Tag color={relevanceColor[paper.pre_read_content.relevance.level]}>{relevanceLabel[paper.pre_read_content.relevance.level]}</Tag>{paper.pre_read_content.relevance.reason}</Typography.Paragraph></section><section><Space><Typography.Text strong>推荐精读片段</Typography.Text><PaperHelpTip guidanceKey="closeRead" /></Space>{paper.pre_read_content.recommended_sections.length ? paper.pre_read_content.recommended_sections.map((item) => { const fragment = fragmentsQuery.data?.find((candidate) => candidate.section_title === item.section_title); const evidence = fragment?.original_text ? { fragment_id: fragment.id, section_title: fragment.section_title, location_label: fragment.location_label, location_precision: fragment.location_precision, original_text: fragment.original_text, translation: fragment.ai_draft?.translation, explanation: fragment.ai_draft?.explanation } : null; return <Typography.Paragraph key={`${item.section_title}-${item.page_range}`}><b>{item.section_title}</b>（{fragment?.location_label || item.page_range}）：{item.reason} {evidence ? <Button onClick={() => openEvidence(evidence)} size="small">核对证据</Button> : fragment ? <Button onClick={() => navigate(`/papers/${paper.id}/fragments/${fragment.id}`)} size="small">查看片段</Button> : null}</Typography.Paragraph> }) : <Typography.Paragraph type="secondary">暂无推荐</Typography.Paragraph>}</section><Typography.Text type="secondary">论文类型：{paper.resolved_method_profile?.label || '待确认类型'}；AI 建议：{suggestedStatusLabel[paper.pre_read_content.suggested_status] || '暂无建议'}</Typography.Text></> : <Typography.Text type="secondary">暂无推荐片段；完成预读后会在这里显示可核对的原文入口。</Typography.Text>}
      </Card>}
      <section className="papers-management-disclosure"><Button aria-expanded={managementOpen} onClick={() => setManagementOpen((open) => !open)}>文件与分析信息</Button>{managementOpen ? <div className="papers-management-content">{fileInformation}<section className="papers-paper-controls"><Select aria-label="个人阅读状态" onChange={async (value) => { await papersApi.updateStatus(paper.id, value); await refresh() }} options={userStatusOptions} value={paper.user_status} /><Space.Compact className="papers-direction-control"><Input maxLength={100} onChange={(event) => setDirection({ paperId: paper.id, value: event.target.value })} placeholder="AI+临床、AI+医学影像、AI+药学或自定义方向" value={directionValue} /><Button onClick={saveDirection}>保存关注方向</Button></Space.Compact><Space.Compact><Select aria-label="论文类型纠正" onChange={(value) => setProfileOverride((current) => ({ ...current, paperId: paper.id, value }))} options={[{ value: 'clinical', label: '临床研究' }, { value: 'medical_imaging', label: '医学影像' }, { value: 'pharmacology', label: '药学研究' }, { value: 'review_or_reanalysis', label: '综述或重分析' }, { value: 'unknown', label: '待确认类型' }]} value={profileOverride.paperId === paper.id ? profileOverride.value : paper.resolved_method_profile?.id || 'unknown'} /><Input aria-label="类型纠正原因" maxLength={255} onChange={(event) => setProfileOverride((current) => ({ ...current, paperId: paper.id, reason: event.target.value }))} placeholder="纠正原因" value={profileOverride.reason} /><Button disabled={!profileOverride.reason.trim()} onClick={saveProfileOverride}>保存论文类型纠正</Button></Space.Compact><Popconfirm cancelText="取消" okButtonProps={{ danger: true }} okText="删除" onConfirm={async () => { await papersApi.delete(paper.id); navigate('/papers/library') }} title="删除后不可恢复，包括原始文件、解析结果和 AI 分析。是否删除？"><Button danger>删除论文</Button></Popconfirm></section></div> : null}</section>
    </main>
    <p className="papers-privacy-notice">论文内容仅自己可见；解析与分析使用外部 API 服务。</p>
    <PaperEvidenceDrawer evidence={selectedEvidence} key={selectedEvidence?.fragment_id ?? 'none'} onAddNote={openNotes} onClose={() => setSelectedEvidence(null)} open={selectedEvidence !== null} paperId={paper.id} />
    <PaperNotesDrawer context={noteContext} key={`${notesOpen}:${noteContext.initialContent || ''}`} onClose={() => setNotesOpen(false)} open={notesOpen} paperId={paper.id} />
  </div>
}
