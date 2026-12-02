import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

interface MarkdownRendererProps {
  content: string
  citationCount?: number
  onCitationClick?: (index: number) => void
}

export function MarkdownRenderer({ content, citationCount = 0, onCitationClick }: MarkdownRendererProps) {
  const linkedContent = citationCount > 0
    ? content.replace(/(?<!\\)\[(?:来源)?(\d+)\]/g, (match, value: string) => {
        const index = Number.parseInt(value, 10)
        return index >= 1 && index <= citationCount ? `[${value}](#citation-${value})` : match
      })
    : content

  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      components={{
        a: ({ children, ...props }) => {
          if (!props.href?.startsWith('#citation-')) {
            return <a {...props} rel="noreferrer" target="_blank">{children}</a>
          }
          const citation = /^#citation-(\d+)$/.exec(props.href)
          const index = citation ? Number(citation[1]) - 1 : -1
          if (index < 0 || index >= citationCount || !onCitationClick) return <>{children}</>
          return <button className="inline-citation-button" onClick={() => onCitationClick(index)}
            title={`查看引用 ${children}`} type="button">[{children}]</button>
        },
      }}
    >
      {linkedContent}
    </ReactMarkdown>
  )
}
