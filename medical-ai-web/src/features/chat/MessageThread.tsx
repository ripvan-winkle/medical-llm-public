import { useAuthStore } from '@/features/auth/authStore'
import { RetrievalSummaryPanel } from './RetrievalSummaryPanel'
import { RetrievalTraceStrip } from './RetrievalTraceStrip'
import { useState } from 'react'
import type { RefObject } from 'react'
import { App, Tag, Tooltip, Typography } from 'antd'
import { Check, Copy, Pencil, Sparkles, Stethoscope, ThumbsDown, ThumbsUp, UserRound } from 'lucide-react'
import type { MessageFeedbackReason, RAGCitation } from '@/shared/api/types'
import type { ChatMode, FeedbackState, KnowledgeBaseStatus, LocalMessage, SelectedCitation } from './chatTypes'
import { guestExampleQuestions, ragExampleQuestions } from './chatUtils'
import { CitationStrip } from './CitationStrip'
import { EvidenceContent, EvidenceToggle, MessageContent } from './MessageContent'
import { parseAnswerLayers } from './answerLayers'
import { KGSubgraph } from './KGSubgraph'
import { EvidenceMatrixPanel } from './EvidenceMatrixPanel'
import { EvidenceStatusPanel } from './EvidenceStatusPanel'
import { messageResultLabel } from './messageResultLabel'
import { MessageReview } from './MessageReview'
import type { ReviewDraft } from './MessageReview'

interface MessageThreadProps {
  messages: LocalMessage[]
  mode: ChatMode
  conversationId: number | null
  workspaceKey: string
  reviewDrafts: Map<string, ReviewDraft>
  evidenceReviewEnabled: boolean
  onReviewSource: (source: SelectedCitation | null, token?: number) => void
  onReviewSourceStart: () => number
  selectedCitation: SelectedCitation | null
  isStreaming: boolean
  canSend: boolean
  threadRef: RefObject<HTMLElement | null>
  endRef: RefObject<HTMLDivElement | null>
  knowledgeBaseStatus: KnowledgeBaseStatus
  feedback: FeedbackState
  onSelectCitation: (citation: RAGCitation, index: number, query?: string) => void
  onExampleQuestion: (question: string) => void
  onEditMessage: (content: string) => void
  onFeedback: (messageId: string, rating: 'helpful' | 'unhelpful', reason?: MessageFeedbackReason) => void | Promise<void>
  onThreadScroll: () => void
  onThreadUserScrollStart: () => void
}

function ChatEmptyState({
  knowledgeBaseStatus,
  mode,
  onExampleQuestion,
  canSend,
}: {
  knowledgeBaseStatus: KnowledgeBaseStatus
  mode: ChatMode
  onExampleQuestion: (question: string) => void
  canSend: boolean
}) {
  const isGuest = useAuthStore((state) => state.user?.is_guest)
  if (mode === 'member-chat') {
    return <div className="chat-empty-state">
      <Stethoscope size={28} />
      <Typography.Title level={4}>医疗 AI 科研问答</Typography.Title>
      <Typography.Paragraph type="secondary">输入问题开始对话。</Typography.Paragraph>
    </div>
  }
  return (
    <div className="chat-empty-state">
      <Stethoscope size={28} />
      <Typography.Title level={4}>医疗 AI 科研问答</Typography.Title>
      {!isGuest && <Typography.Paragraph type="secondary">提问将检索当前选择的资料范围。</Typography.Paragraph>}

      {knowledgeBaseStatus.ready ? (
        <div className="chat-example-questions">
          <span>试试这些问题：</span>
          {(isGuest ? guestExampleQuestions : ragExampleQuestions).map((question) => (
            <button key={question} disabled={!canSend} onClick={() => onExampleQuestion(question)} type="button">
              {question}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  )
}

function CopyMessageButton({ content, subject }: { content: string; subject: string }) {
  const [copied, setCopied] = useState(false)
  const { message } = App.useApp()

  const handleCopy = () => {
    navigator.clipboard.writeText(content).then(
      () => {
        setCopied(true)
        void message.success('已复制到剪贴板', 1.5)
        setTimeout(() => setCopied(false), 2000)
      },
      () => message.error('复制失败'),
    )
  }

  return (
    <Tooltip title={copied ? '已复制' : `复制${subject}`}>
      <button
        aria-label={copied ? `已复制${subject}` : `复制${subject}`}
        className={`unified-action-btn ${copied ? 'active' : ''}`}
        onClick={handleCopy}
        type="button"
      >
        {copied ? <Check size={16} /> : <Copy size={16} />}
      </button>
    </Tooltip>
  )
}

function UserMessageActionBar({ content, onEdit }: { content: string; onEdit: (content: string) => void }) {
  return (
    <div className="user-message-action-row">
      <CopyMessageButton content={content} subject="提问" />
      <Tooltip title="编辑提问">
        <button aria-label="编辑提问" className="unified-action-btn" onClick={() => onEdit(content)} type="button">
          <Pencil size={16} />
        </button>
      </Tooltip>
    </div>
  )
}

function MessageFeedbackBar({
  messageId,
  value,
  onFeedback,
}: {
  messageId: string
  value: FeedbackState[string] | undefined
  onFeedback: (messageId: string, rating: 'helpful' | 'unhelpful', reason?: MessageFeedbackReason) => void | Promise<void>
}) {
  const reasons: { label: string; value: MessageFeedbackReason }[] = [
    { label: '引用不准确', value: 'inaccurate_citation' },
    { label: '回答不相关', value: 'irrelevant_answer' },
    { label: '信息过时', value: 'outdated_info' },
    { label: '其他', value: 'other' },
  ]

  const isHelpful = value?.rating === 'helpful'
  const isUnhelpful = value?.rating === 'unhelpful'

  return (
    <div className="unified-feedback-container">
      <Tooltip title="有帮助">
        <button
          aria-label="标记回答有帮助"
          className={`unified-action-btn ${isHelpful ? 'active helpful' : ''}`}
          onClick={() => onFeedback(messageId, 'helpful')}
          type="button"
        >
          <ThumbsUp size={16} />
        </button>
      </Tooltip>
      <Tooltip title="无帮助">
        <button
          aria-label="标记回答无帮助"
          className={`unified-action-btn ${isUnhelpful ? 'active unhelpful' : ''}`}
          onClick={() => onFeedback(messageId, 'unhelpful')}
          type="button"
        >
          <ThumbsDown size={16} />
        </button>
      </Tooltip>
      {isHelpful && <Tag color="success">感谢反馈</Tag>}
      {/* {isUnhelpful && !value.reason && (
        <span className="feedback-hint">请选择原因：</span>
      )} */}
      {/* {isUnhelpful && value.reason && (
        <Tag color="danger">{reasons.find(r => r.value === value.reason)?.label}</Tag>
      )} */}
      {isUnhelpful && (
        <div className="reason-tags">
          {reasons.map((reason) => (
            <Tag
              className="reason-feedback-tag"
              key={reason.value}
              color={value.reason === reason.value ? 'red' : 'default'}
              onClick={() => onFeedback(messageId, 'unhelpful', reason.value)}
            >
              {reason.label}
            </Tag>
          ))}
        </div>
      )}
    </div>
  )
}

function AssistantActionBar({
  content,
  messageId,
  showFallbackTag,
  showFeedback,
  feedbackValue,
  onFeedback,
}: {
  content: string
  messageId: string
  showFallbackTag: boolean
  showFeedback: boolean
  feedbackValue: FeedbackState[string] | undefined
  onFeedback: (messageId: string, rating: 'helpful' | 'unhelpful', reason?: MessageFeedbackReason) => void | Promise<void>
}) {
  return (
    <div className="assistant-action-stack">
      <div className="assistant-action-row">
        {showFallbackTag ? <Tag className="assistant-fallback-tag">非知识库问答</Tag> : null}
        <CopyMessageButton content={content} subject="回答" />
        {showFeedback ? (
          <MessageFeedbackBar
            messageId={messageId}
            value={feedbackValue}
            onFeedback={onFeedback}
          />
        ) : null}
      </div>
    </div>
  )
}

export function MessageThread({
  messages,
  mode,
  conversationId,
  workspaceKey,
  reviewDrafts,
  evidenceReviewEnabled,
  onReviewSource,
  onReviewSourceStart,
  selectedCitation,
  isStreaming,
  canSend,
  threadRef,
  endRef,
  knowledgeBaseStatus,
  feedback,
  onSelectCitation,
  onExampleQuestion,
  onEditMessage,
  onFeedback,
  onThreadScroll,
  onThreadUserScrollStart,
}: MessageThreadProps) {
  const isGuest = useAuthStore((state) => state.user?.is_guest)
  const userId = useAuthStore((state) => state.user?.id)
  const [expandedEvidence, setExpandedEvidence] = useState<Record<string, boolean>>({})

  return (
    <section
      className="chat-thread hidden-scrollbar"
      onScroll={onThreadScroll}
      onTouchMove={onThreadUserScrollStart}
      onWheel={onThreadUserScrollStart}
      ref={threadRef}
    >
      {isStreaming ? <div className="chat-progress" /> : null}
      <div className="chat-thread-inner">
        {messages.length === 0 ? (
          <ChatEmptyState knowledgeBaseStatus={knowledgeBaseStatus} mode={mode} onExampleQuestion={onExampleQuestion} canSend={canSend} />
        ) : (
          messages.map((item, messageIndex) => {
            const showAssistantActions = item.role === 'assistant' && !item.isStreaming && !item.sourceUnavailable
            const hasTrustedCitations = Boolean(item.usedKnowledgeBase && item.citations?.length)
            const isKnowledgeMode = item.mode === 'rag-chat' || item.mode === 'agent-chat'
            const resultLabel = messageResultLabel(item)
            const showFallbackTag =
              showAssistantActions &&
              isKnowledgeMode &&
              !item.studyProcessing &&
              Boolean(item.fallbackReason && item.fallbackReason !== 'safety_risk')
            const showFeedback = !isGuest && showAssistantActions && hasTrustedCitations && !item.fallbackReason
            // V2.3: 取上一条 user 消息作为 query（用于 snippet 高亮）
            const precedingQuery =
              messageIndex > 0 && messages[messageIndex - 1].role === 'user'
                ? messages[messageIndex - 1].content
                : undefined
            const answerLayers = item.role === 'assistant'
              ? parseAnswerLayers(item.content, item.fallbackReason)
              : null
            return (
              <article className={`chat-message ${item.role}`} key={item.id}>
                {item.role === 'assistant' ? (
                  <div className="message-label">
                    <Sparkles size={14} />
                    {answerLayers?.查看证据 ? (
                      <EvidenceToggle
                        expanded={Boolean(expandedEvidence[item.id])}
                        label={item.isStreaming ? '正在生成中…' : item.duration != null ? `用时 ${item.duration}s` : '用时未记录'}
                        onToggle={() => setExpandedEvidence((current) => ({ ...current, [item.id]: !current[item.id] }))}
                      />
                    ) : (
                      <span className="duration-text">
                        {item.isStreaming ? '正在生成中…' : item.duration != null ? `用时 ${item.duration}s` : '用时未记录'}
                      </span>
                    )}
                  </div>
                ) : (
                  <div className="message-label">
                    {item.role === 'user' ? <UserRound size={14} /> : <Sparkles size={14} />}
                  </div>
                )}
                <div className={`message-body prose-medical ${item.isStreaming ? 'streaming' : ''}`}>
                  {item.content ? (
                    item.role === 'assistant' ? (
                      <>
                        {answerLayers?.查看证据 && expandedEvidence[item.id] ? (
                          <EvidenceContent
                            citations={hasTrustedCitations ? item.citations : undefined}
                            content={answerLayers.查看证据}
                            onSelectCitation={(citation, index) => onSelectCitation(citation, index, precedingQuery)}
                          />
                        ) : null}
                        <MessageContent
                          citations={hasTrustedCitations ? item.citations : undefined}
                          content={item.content}
                          fallbackReason={item.fallbackReason}
                          onSelectCitation={(citation, index) => onSelectCitation(citation, index, precedingQuery)}
                        />
                      </>
                    ) : item.content
                  ) : item.isStreaming ? (
                    <span className="typing-dots"><span /><span /><span /></span>
                  ) : null}
                  {item.isStreaming ? <span className="cursor-blink">|</span> : null}
                </div>
                {item.role === 'user' ? <UserMessageActionBar content={item.content} onEdit={onEditMessage} /> : null}
                {item.role === 'assistant' && !item.isStreaming && !item.sourceUnavailable ? (
                  <>
                    {resultLabel && <Typography.Text type="secondary" className="message-answer-mode">{resultLabel}</Typography.Text>}
                    <CitationStrip
                      citations={hasTrustedCitations ? item.citations : undefined}
                      onSelect={(citation, index) => onSelectCitation(citation, index, precedingQuery)}
                      selectedCitation={selectedCitation}
                    />
                    {evidenceReviewEnabled && conversationId && userId && hasTrustedCitations && !item.fallbackReason && /^[1-9]\d*$/.test(item.id) && <MessageReview key={`${userId}:${conversationId}:${workspaceKey}:${item.id}`} userId={userId} conversationId={conversationId} messageId={Number(item.id)} drafts={reviewDrafts} draftKey={`${userId}:${conversationId}:${workspaceKey}:${item.id}`} onSource={onReviewSource} onSourceStart={onReviewSourceStart} />}
                    <KGSubgraph kgCitations={item.kgCitations} kgHits={item.kgHits} kgUsed={item.kgUsed} />
                    {isKnowledgeMode ? <EvidenceStatusPanel message={item} /> : null}
                    <EvidenceMatrixPanel matrix={item.evidenceMatrix} />
                    {(item.mode === 'rag-chat' || item.mode === 'agent-chat') && item.retrievalSummary ? <RetrievalTraceStrip summary={item.retrievalSummary} /> : null}
                    {isKnowledgeMode && (item.mode !== 'rag-chat' || item.retrievalSummary) ? <RetrievalSummaryPanel summary={item.retrievalSummary} /> : null}
                  </>
                ) : null}
                {showAssistantActions ? (
                    <AssistantActionBar
                      content={item.content}
                      feedbackValue={feedback[item.id]}
                      messageId={item.id}
                      onFeedback={onFeedback}
                      showFallbackTag={showFallbackTag}
                      showFeedback={showFeedback}
                  />
                ) : null}
              </article>
            )
          })
        )}
        <div ref={endRef} />
      </div>
    </section>
  )
}
