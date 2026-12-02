import { FileText } from 'lucide-react'
import type { RAGCitation } from '@/shared/api/types'
import { compactText } from '@/shared/lib/format'
import type { SelectedCitation } from './chatTypes'
import { citationKey, citationTitle } from './chatUtils'

interface CitationStripProps {
  citations?: RAGCitation[]
  selectedCitation: SelectedCitation | null
  onSelect: (citation: RAGCitation, index: number) => void
}

export function CitationStrip({ citations, selectedCitation, onSelect }: CitationStripProps) {
  if (!citations?.length) return null

  return (
    <div className="citation-strip">
      <div className="citation-strip-title">已匹配的知识库引用</div>
      <div className="citation-card-row hidden-scrollbar">
        {citations.map((citation, index) => {
          const isSelected = selectedCitation?.citation === citation && selectedCitation.index === index
          const previewText = citation.snippet
            ? citation.snippet.length > 60
              ? `${citation.snippet.slice(0, 60)}…`
              : citation.snippet
            : compactText(citation.content, 72)
          return (
            <button
              className={`citation-card ${isSelected ? 'active' : ''}`}
              key={citationKey(citation, index)}
              onClick={() => onSelect(citation, index)}
              type="button"
            >
              <FileText size={15} />
                <span className="citation-card-copy">
                  <span className="citation-card-title">{citationTitle(citation)}</span>
                  <span className="citation-card-meta">{previewText}</span>
              </span>
              <span className="citation-match-dot" />
            </button>
          )
        })}
      </div>
    </div>
  )
}
