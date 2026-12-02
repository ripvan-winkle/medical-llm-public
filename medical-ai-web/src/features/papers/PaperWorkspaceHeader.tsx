import { Button, Popover, Space, Tag, Typography } from 'antd'
import { FileText, NotebookPen } from 'lucide-react'
import type { PaperDetail } from '@/shared/api/papers'
import { formatByteSize } from '@/shared/lib/format'

const languageLabel = { zh: '中文', en: '英文', mixed: '中英混合', other: '其他语言' } as const

type PaperWorkspaceHeaderProps = {
  paper: PaperDetail
  onOpenNotes: () => void
}

export function PaperWorkspaceHeader({ paper, onOpenNotes }: PaperWorkspaceHeaderProps) {
  const title = paper.title?.trim() || paper.original_filename
  const pageCount = paper.page_count
  const topics = paper.panorama?.ai_topics ?? []
  const visibleTopics = topics.slice(0, 3)
  const hiddenTopics = topics.slice(3)

  return <header className="paper-workspace-header">
    <div className="paper-workspace-header-copy">
      <Typography.Text className="paper-workspace-kicker">论文全景</Typography.Text>
      <Typography.Title level={2} title={title}>{title}</Typography.Title>
      <Space className="paper-workspace-meta" size={[8, 6]} wrap>
        <span><FileText size={14} /> {pageCount == null ? '页数待解析' : `${pageCount} 页`}</span>
        <span>{formatByteSize(paper.file_size)}</span>
        <Tag color="blue">研习类型：{paper.resolved_method_profile?.label || '待确认类型'}</Tag>
        <Tag>语言：{paper.panorama?.language ? languageLabel[paper.panorama.language] : '未标注'}</Tag>
        {visibleTopics.map((topic) => <Tag color="cyan" key={topic}>AI 主题：{topic}</Tag>)}
        {hiddenTopics.length ? <Popover content={<Space size={[4, 4]} wrap>{hiddenTopics.map((topic) => <Tag color="cyan" key={topic}>AI 主题：{topic}</Tag>)}</Space>} title="其余主题" trigger="click"><Button aria-label={`查看其余 ${hiddenTopics.length} 个主题`} size="small" type="text">另 {hiddenTopics.length} 个主题</Button></Popover> : null}
      </Space>
    </div>
    <Space wrap><Button href={`/api/v1/papers/${paper.id}/file`} target="_blank" type="primary">打开原文</Button><Button icon={<NotebookPen size={16} />} onClick={onOpenNotes}>论文笔记</Button></Space>
  </header>
}
