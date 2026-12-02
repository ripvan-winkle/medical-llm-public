import { Typography } from 'antd'
import { FileText } from 'lucide-react'
import type { RAGCitation } from '@/shared/api/types'
import { compactText, formatScore } from '@/shared/lib/format'

export function KnowledgeCitationResult({ item, index }: { item: RAGCitation; index: number }) {
  return (
    <div className="knowledge-citation-card">
      <FileText size={16} />
      <div className="knowledge-citation-copy">
        <Typography.Text strong>引用 {index + 1} · 匹配分数 {formatScore(item.rerank_score ?? item.score)}</Typography.Text>
        <Typography.Text type="secondary">
          {compactText(item.filename || '文本知识库', 34)} · 文档 #{item.document_id ?? '-'} · 切片 {item.chunk_index ?? '-'}
        </Typography.Text>
        <Typography.Paragraph>{item.content}</Typography.Paragraph>
      </div>
    </div>
  )
}
