import { Collapse, Tag } from 'antd'

type EvidenceMatrix = {
  papers_covered: string[]
  degraded: boolean
  entries: Array<{
    dimension: string
    entries: Array<{ filename?: string | null; page_start?: number | null; section_label?: string | null; snippet?: string | null }>
  }>
}

export function EvidenceMatrixPanel({ matrix }: { matrix?: EvidenceMatrix | null }) {
  if (!matrix) return null
  if (matrix.degraded) return <div className="evidence-matrix-warning">证据不足或来源高度同质化，未将其表述为多篇论文共识。</div>
  return (
    <section className="evidence-matrix-panel">
      <div className="evidence-matrix-title">多文献来源</div>
      <div className="evidence-matrix-tags">{matrix.papers_covered.map((paper) => <Tag key={paper}>{paper}</Tag>)}</div>
      <Collapse size="small" items={matrix.entries.map((entry) => ({
        key: entry.dimension,
        label: entry.dimension,
        children: entry.entries.map((item, index) => <div key={`${item.filename}-${index}`}>{item.filename} · {item.page_start ? `第 ${item.page_start} 页` : '页码未提供'} · {item.section_label || '正文片段'}<br />{item.snippet}</div>),
      }))} />
    </section>
  )
}
