import { useAuthStore } from '@/features/auth/authStore'
/**
 * V2.3 引用展示改造
 * - 优先展示 snippet（高亮 query 关键词），全文折叠展开
 * - 显示 match_score Badge（相关度百分比）
 * - 无 snippet 时降级展示完整 content
 */
import { useEffect, useRef, useState } from 'react'
import { Button, Divider, Space, Tag, Tooltip, Typography } from 'antd'
import { BookOpen, ChevronDown, ChevronRight, ExternalLink, PanelRightClose } from 'lucide-react'
import { StatusTag } from '@/shared/ui/StatusTag'
import type { SelectedCitation } from './chatTypes'
import { citationLocationLabel, citationSectionLabel, citationSourceLabel } from './chatUtils'
import { highlightTerms, matchScoreColor } from './citationUtils'

interface CitationDrawerProps {
  selectedCitation: SelectedCitation | null
  isOpen: boolean
  onClose: () => void
  disableTranslate?: boolean
  onTranslate: (citation: SelectedCitation['citation']) => Promise<boolean | undefined>
  onVerifyOriginal?: (source: SelectedCitation) => Promise<string | null>
}

function pmcArticleUrl(metadata: Record<string, unknown> | null): string | null {
  const pmcid = typeof metadata?.pmcid === 'string' ? metadata.pmcid.trim() : ''
  return /^PMC\d+$/.test(pmcid) ? `https://www.ncbi.nlm.nih.gov/pmc/articles/${pmcid}/` : null
}

export function CitationDrawer({ selectedCitation, isOpen, onClose, onTranslate, onVerifyOriginal, disableTranslate = false }: CitationDrawerProps) {
  const isGuest = useAuthStore((state) => state.user?.is_guest)
  const closeRef = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!isOpen || !disableTranslate) return
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null
    closeRef.current?.focus()
    return () => { if (previous?.isConnected) previous.focus() }
  }, [isOpen, disableTranslate])
  const [original, setOriginal] = useState<{ source: SelectedCitation; content: string | null } | null>(null)
  const [isTranslating, setIsTranslating] = useState(false)
  const [translationVisibleFor, setTranslationVisibleFor] = useState<string | null>(null)

  // 切换引用时重置展开状态
  const citationKey = selectedCitation ? `${selectedCitation.index}` : null

  const currentOriginal = isOpen && original?.source === selectedCitation ? original : null
  const isFullTextExpanded = Boolean(currentOriginal?.content)
  const isVerifyingOriginal = Boolean(currentOriginal && currentOriginal.content === null)
  const isTranslationVisible = translationVisibleFor === citationKey

  async function toggleFullText() {
    if (!selectedCitation || !isOpen || isVerifyingOriginal) return
    if (isFullTextExpanded) {
      setOriginal(null)
      return
    }
    const source = selectedCitation
    const pending = { source, content: null }
    setOriginal(pending)
    const content = onVerifyOriginal ? await onVerifyOriginal(source) : source.citation.content
    setOriginal((current) => current === pending ? (content ? { source, content } : null) : current)
  }

  const metadata = selectedCitation?.citation.metadata && typeof selectedCitation.citation.metadata === 'object'
    ? selectedCitation.citation.metadata
    : null
  const diseaseName = typeof metadata?.disease_name === 'string' ? metadata.disease_name : ''
  const teachingSource = metadata?.academic_teaching
  const publisherUri = teachingSource && typeof teachingSource === 'object' && 'uri' in teachingSource
    && typeof teachingSource.uri === 'string' && /^https:\/\//.test(teachingSource.uri) ? teachingSource.uri : null
  const originalUrl = publisherUri ?? pmcArticleUrl(metadata)
  const sectionLabel = selectedCitation ? citationSectionLabel(selectedCitation.citation) : ''
  const sourceLabel = selectedCitation ? citationSourceLabel(selectedCitation.citation) : ''
  const citationLocation = selectedCitation ? citationLocationLabel(selectedCitation.citation) : ''
  const readability = selectedCitation?.citation.readability
  const hasTranslation = readability?.translation_status === 'translated' && readability.snippet_zh

  async function requestTranslation() {
    if (!selectedCitation || isTranslating) return
    setIsTranslating(true)
    try { if (await onTranslate(selectedCitation.citation)) setTranslationVisibleFor((current) => current === citationKey ? null : citationKey) } finally { setIsTranslating(false) }
  }

  return (
    <aside className={`citation-drawer ${isOpen ? 'open' : ''}`}>
      <div className="citation-drawer-head">
        <div>
          <Typography.Title level={5}>知识库引用</Typography.Title>
          <Typography.Text type="secondary">查看来源、相关度和命中片段。</Typography.Text>
        </div>
        <Tooltip title="关闭引用区">
          <Button ref={closeRef} aria-label="关闭引用区" className="chat-icon-button citation-close-button" icon={<PanelRightClose size={16} />} onClick={onClose} />
        </Tooltip>
      </div>

      {selectedCitation ? (
        <div className="citation-drawer-body hidden-scrollbar" key={citationKey}>
          <Tooltip title={citationLocation}>
            {originalUrl ? (
              <a className="citation-location-line citation-original-link" href={originalUrl} rel="noreferrer" target="_blank">
                <span className="citation-location-text">{citationLocation}{publisherUri ? ' · 出版者出处' : ''}</span>
                <ExternalLink size={14} />
              </a>
            ) : (
              <Typography.Text className="citation-location-line">
                <span className="citation-location-text">{citationLocation}</span>
              </Typography.Text>
            )}
          </Tooltip>
          <Space className="citation-drawer-tags" size={6}>
            <StatusTag status="info">引用 {selectedCitation.index + 1}</StatusTag>
            {selectedCitation.citation.match_score != null &&
              matchScoreColor(selectedCitation.citation.match_score) && (
                <Tag color={matchScoreColor(selectedCitation.citation.match_score)}>
                  相关度 {Math.round(selectedCitation.citation.match_score * 100)}%
                </Tag>
              )}
          </Space>
          <div className="citation-drawer-meta-grid">
            <div>
              <span>来源</span>
              <strong>{sourceLabel}</strong>
            </div>
            <div>
              <span>命中片段</span>
              <strong>{sectionLabel || '正文片段'}</strong>
            </div>
            {diseaseName ? (
              <div>
                <span>所属疾病</span>
                <strong>{diseaseName}</strong>
              </div>
            ) : null}
          </div>

          <Divider className="citation-drawer-divider" />

          <div className="citation-block-label">
            <Typography.Text>命中片段</Typography.Text>
            {!isGuest && !disableTranslate ? <Button
              loading={isTranslating}
              size="small"
              type={isTranslationVisible ? 'primary' : 'default'}
              className={`citation-translate-button ${isTranslationVisible ? 'is-active' : ''}`}
              onClick={requestTranslation}
            >
              翻译
            </Button> : null}
          </div>
          <div className="snippet-highlight citation-snippet">
            {highlightTerms(selectedCitation.citation.snippet ?? selectedCitation.citation.content, selectedCitation.query ?? '')}
          </div>
          {hasTranslation && isTranslationVisible ? <div className="citation-translation">{readability.snippet_zh}</div> : null}
          {readability && !hasTranslation ? <Typography.Text type="secondary">暂未提供中文释义</Typography.Text> : null}

          {(selectedCitation.citation.snippet || publisherUri) && (
            <>
              <div className="citation-drawer-collapse-row">
                <button aria-expanded={isFullTextExpanded} aria-disabled={isVerifyingOriginal} aria-busy={isVerifyingOriginal}
                  className="citation-full-text-toggle" onClick={toggleFullText} type="button">
                  <span>查看原始正文</span>
                  {isFullTextExpanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                </button>
              </div>
              {isFullTextExpanded ? (
                <Typography.Paragraph className="citation-full-text">
                  {currentOriginal?.content}
                </Typography.Paragraph>
              ) : null}
            </>
          )}
        </div>
      ) : (
        <div className="citation-drawer-empty">
          <BookOpen size={24} />
          <Typography.Text type="secondary">点击回答下方引用卡片查看原文节选。</Typography.Text>
        </div>
      )}
    </aside>
  )
}
