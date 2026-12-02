import { MarkdownRenderer } from '@/components/MarkdownRenderer'
import type { RAGCitation } from '@/shared/api/types'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { parseAnswerLayers } from './answerLayers'

interface MessageContentProps {
  content: string
  citations?: RAGCitation[]
  fallbackReason?: string | null
  onSelectCitation: (citation: RAGCitation, index: number) => void
}

interface EvidenceToggleProps {
  expanded: boolean
  label: string
  onToggle: () => void
}

export function EvidenceToggle({ expanded, label, onToggle }: EvidenceToggleProps) {
  return (
    <button aria-expanded={expanded} aria-label={expanded ? '收起证据' : '展开证据'} className="answer-evidence-toggle" onClick={onToggle} type="button">
      <span>{label}</span>
      {expanded ? <ChevronDown aria-hidden="true" size={15} /> : <ChevronRight aria-hidden="true" size={15} />}
    </button>
  )
}

export function EvidenceContent({ content, citations, onSelectCitation }: Omit<MessageContentProps, 'fallbackReason' | 'hideEvidenceToggle'>) {
  return (
    <div className="answer-evidence-content" data-answer-layer="evidence">
      <MarkdownRenderer
        citationCount={citations?.length ?? 0}
        content={content}
        onCitationClick={(index) => {
          const citation = citations?.[index]
          if (citation) onSelectCitation(citation, index)
        }}
      />
    </div>
  )
}

export function MessageContent({ content, citations, fallbackReason, onSelectCitation }: MessageContentProps) {
  const layers = parseAnswerLayers(content, fallbackReason)
  const renderMarkdown = (layerContent: string) => (
    <MarkdownRenderer
      citationCount={citations?.length ?? 0}
      content={layerContent}
      onCitationClick={(index) => {
        const citation = citations?.[index]
        if (citation) onSelectCitation(citation, index)
      }}
    />
  )

  if (!layers) return renderMarkdown(content)

  return (
    <div className="answer-layers" data-answer-layers="true">
      <section data-answer-layer="conclusion">
        {renderMarkdown(layers.结论)}
      </section>
    </div>
  )
}
