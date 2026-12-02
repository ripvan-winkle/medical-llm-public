import { Button, Empty, Space, Tag, Typography } from 'antd'
import { FileText, LockKeyhole, UploadCloud } from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router'
import { papersApi, type PaperListItem } from '@/shared/api/papers'
import { PaperStudyGuide } from './PaperStudyGuide'

const userStatusLabel = { pending: '待处理', pre_read: 'AI 已预读', worth_reading: '值得精读', reading: '阅读中', value_extracted: '已提取价值', not_relevant: '暂不相关', archived: '已归档' }
const shortTitleLimit = 34
const dateFormatter = new Intl.DateTimeFormat('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })

function getPaperWorkStatus(paper: PaperListItem) {
  if (paper.parse_status === 'parse_failed') return '解析失败，等待重试'
  if (paper.parse_status !== 'parsed') return '正在解析论文'
  if (paper.pre_read_status === 'pre_read_failed') return '预读失败，等待重试'
  if (paper.pre_read_status === 'pre_reading') return 'AI 正在快速预读'
  if (paper.pre_read_status !== 'pre_read_done') return '等待快速预读'
  return userStatusLabel[paper.user_status]
}

function getPaperNextStep(paper: PaperListItem) {
  if (paper.parse_status === 'parse_failed') return '查看解析状态并重试。'
  if (paper.parse_status !== 'parsed') return '论文正在解析，完成后可继续研读。'
  if (paper.pre_read_status === 'pre_read_failed') return '分析暂未完成，可查看失败状态并重试。'
  if (paper.pre_read_status === 'pre_reading') return 'AI 正在整理研读线索。'
  if (paper.user_status === 'worth_reading' || paper.user_status === 'reading') return '从研究链路、方法或推荐片段继续。'
  if (paper.user_status === 'value_extracted') return '回顾方法结论与证据锚点。'
  return '从论文全景建立阅读主线。'
}

function displayTitle(paper: PaperListItem) {
  const title = paper.title || paper.original_filename
  return title.length > shortTitleLimit ? `${title.slice(0, shortTitleLimit)}…` : title
}

function normalizePaperTitle(paper: PaperListItem) {
  return (paper.title || paper.original_filename).normalize('NFKC').toLocaleLowerCase().replace(/[\s\u2010-\u2015-]+/g, '')
}

export function PapersPage() {
  const navigate = useNavigate()
  const papersQuery = useQuery({ queryKey: ['papers', 'recent'], queryFn: () => papersApi.list(1) })
  const statisticsQuery = useQuery({ queryKey: ['paper-statistics'], queryFn: papersApi.statistics })
  const papers = papersQuery.data?.items ?? []
  const nextPaper = papers[0]
  const nextStep = nextPaper ? getPaperNextStep(nextPaper) : null
  const titleCounts = papers.reduce<Record<string, number>>((counts, paper) => {
    const title = normalizePaperTitle(paper)
    counts[title] = (counts[title] ?? 0) + 1
    return counts
  }, {})

  return (
    <div className="papers-page papers-overview">
      <div className="papers-overview-workspace">
        <section className="papers-page-head">
          <div>
            <Typography.Title level={2}>个人论文研习</Typography.Title>
            <Typography.Paragraph>从一篇论文的当前状态开始，完成预读、精读或方法判断。</Typography.Paragraph>
            <Tag className="papers-private-tag" icon={<LockKeyhole size={13} />}>论文内容仅自己可见</Tag>
          </div>
          <Button onClick={() => navigate('/papers/library')}>管理论文</Button>
        </section>

        <section className="papers-overview-summary" aria-label="论文摘要">
          <span>共 <strong>{statisticsQuery.data?.total ?? 0}</strong> 篇论文</span>
          <span><strong>{statisticsQuery.data?.pre_read_done ?? 0}</strong> 篇已完成快速预读</span>
          <span><strong>{statisticsQuery.data?.worth_reading ?? 0}</strong> 篇值得精读</span>
        </section>

        {nextPaper && nextStep ? <section className="papers-overview-current" aria-label="当前研习">
          <div className="papers-overview-current-copy">
            <Typography.Text className="papers-overview-eyebrow">当前研习</Typography.Text>
            <Typography.Title level={4} title={nextPaper.title || nextPaper.original_filename}>{displayTitle(nextPaper)}</Typography.Title>
            <Typography.Text type="secondary">{getPaperWorkStatus(nextPaper)} · {nextStep}</Typography.Text>
          </div>
          <Button icon={<UploadCloud size={15} />} type="primary" onClick={() => navigate(`/papers/${nextPaper.id}`)}>继续研读</Button>
        </section> : null}

        <section className="papers-overview-recent">
          <div className="papers-section-heading papers-mobile-stack">
            <div><Typography.Title level={4}>最近论文</Typography.Title><Typography.Text type="secondary">按最近活动排序；每篇只保留一个当前工作状态。</Typography.Text></div>
            {papers.length ? <Button onClick={() => navigate('/papers/library')} type="link">管理全部论文</Button> : null}
          </div>
          <div className="papers-list" aria-label="论文列表">
            {papersQuery.isLoading ? <Typography.Text type="secondary">正在加载最近论文…</Typography.Text> : null}
            {papersQuery.isError ? <Empty description="最近论文加载失败" image={Empty.PRESENTED_IMAGE_SIMPLE}><Button onClick={() => papersQuery.refetch()}>重新加载</Button></Empty> : null}
            {!papersQuery.isLoading && !papersQuery.isError && !papers.length ? <Empty description="从一篇论文开始，AI 将帮助你判断下一步" image={Empty.PRESENTED_IMAGE_SIMPLE}><Button onClick={() => navigate('/papers/upload')} icon={<UploadCloud size={15} />} type="primary">上传论文</Button></Empty> : null}
            {papers.map((paper) => {
              const sameTitle = titleCounts[normalizePaperTitle(paper)] > 1
              const step = getPaperNextStep(paper)
              return <div className="papers-list-item" key={paper.id}>
                <FileText size={18} />
                <div className="papers-list-item-copy">
                  <Typography.Text className="papers-list-item-title" strong>{paper.title || paper.original_filename}</Typography.Text>
                  <Typography.Text type="secondary">{sameTitle ? '同名记录 · ' : ''}最近活动 {dateFormatter.format(new Date(paper.updated_at))} · {step}</Typography.Text>
                </div>
                <div className="papers-list-item-status"><Tag color="blue">{getPaperWorkStatus(paper)}</Tag><Space size={4} wrap><Tag>{paper.resolved_method_profile?.label || '待确认类型'}</Tag>{paper.relevance_level ? <Tag color={paper.relevance_level === 'high' ? 'green' : paper.relevance_level === 'partial' ? 'gold' : 'default'}>{paper.relevance_level === 'high' ? '高相关' : paper.relevance_level === 'partial' ? '部分相关' : '低相关'}</Tag> : null}</Space></div>
                <Button onClick={() => navigate(`/papers/${paper.id}`)} size="small">继续研读</Button>
              </div>
            })}
          </div>
        </section>

        {!papers.length ? <PaperStudyGuide /> : null}
        <Typography.Text className="papers-privacy-notice" type="secondary">论文内容仅自己可见；解析与分析使用外部 API 服务。</Typography.Text>
      </div>
    </div>
  )
}
