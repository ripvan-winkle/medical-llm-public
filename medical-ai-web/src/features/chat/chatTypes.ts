import type { ChatEndpoint, RetrievalSummary, ClaimSupport, EvidenceMatrix, KGCitation, KGEntity, MessageFeedback, RAGCitation, StudyProcessing } from '@/shared/api/types'

export type ChatMode = ChatEndpoint

export interface DraftSourceScope {
  workspaceKey: string
  documentIds: number[]
}

export interface LocalMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  mode?: ChatMode
  citations?: RAGCitation[]
  answerMode?: 'auto' | 'ordinary'
  usedKnowledgeBase?: boolean
  sourceUnavailable?: boolean
  fallbackReason?: string | null
  kgUsed?: boolean
  kgHits?: KGEntity[]
  kgCitations?: KGCitation[]
  evidenceMatrix?: EvidenceMatrix | null
  claimSupport?: ClaimSupport[]
  retrievalSummary?: RetrievalSummary | null
  studyProcessing?: StudyProcessing | null
  isStreaming?: boolean
  createdAt?: string
  // 生成用时（秒，浮点），由流式响应与历史消息 metadata 共同提供。
  duration?: number
  // V2.4+ placeholder: true deep mode with reasoning model
  // deepMode?: boolean
}

export interface SelectedCitation {
  citation: RAGCitation
  index: number
  query?: string
}

export interface KnowledgeBaseStatus {
  ready: boolean
  empty: boolean
  processingCount: number
  readyDocumentCount: number
  chunkCount: number
  latestUpdatedAt?: string | null
}

export type FeedbackState = Record<string, MessageFeedback>
