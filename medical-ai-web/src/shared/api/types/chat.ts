export interface RetrievalSummary { scope: 'selected_collection' | 'permitted_knowledge_base' | null; candidate_count: number | null; reranked_count: number | null; selected_count: number | null; durations_ms: Record<string, number>; fallback_reason: string | null; degradations: string[] }
import type { CitationReadability, ClaimSupport, EvidenceMatrix, RAGCitation } from './knowledge'
export interface KGEntity { name: string; type: string }
export interface KGCitation { head: string; rel: string; tail: string; source: string }
export type SSECitation = RAGCitation
export interface SSEStartEvent { type: 'start'; conversation_id: number; operation_id?: string | null; attempt_id?: string | null }
export interface SSEChunkEvent { type: 'chunk'; content: string }
export interface SSECitationEvent { type: 'citation'; citation: SSECitation }
export interface StudyProcessing {
  version: 1
  source_scope: 'selected_documents' | 'workspace'
  outcome: 'answered' | 'partial' | 'contradicted' | 'unsupported' | 'premise_unverified' | 'failed'
  retrieval_hits: number | null
  selected_chunks: number | null
  bound_points: number | null
  citation_binding: 'checked' | 'not_applicable' | 'not_evaluated' | 'failed'
  claim_assessment: 'not_evaluated'
  cross_source_assessment: 'not_applicable' | 'not_evaluated'
}
export interface SSEDoneEvent { answer_mode?: MemberAnswerMode | null; study_processing?: StudyProcessing | null; type: 'done'; conversation_id: number; citations: SSECitation[]; used_knowledge_base: boolean; fallback_reason?: string | null; kg_used?: boolean; kg_hits?: KGEntity[]; kg_citations?: KGCitation[]; answer?: string | null; evidence_matrix?: EvidenceMatrix | null; claim_support?: ClaimSupport[]; retrieval_summary?: RetrievalSummary | null; workspace_id?: number | null; workspace_key?: string | null; workspace_display_name?: string | null; workspace_source?: string | null }
export interface SSEErrorEvent { study_processing?: StudyProcessing | null; type: 'error'; code: string; message: string }
export type SSEEvent = SSEStartEvent | SSEChunkEvent | SSECitationEvent | SSEDoneEvent | SSEErrorEvent
export interface StreamCallbacks { onStart?: (conversationId: number, attemptId?: string | null) => void; onChunk: (content: string) => void; onCitation?: (citation: SSECitation) => void; onDone: (meta: { conversationId: number; answerMode?: MemberAnswerMode; citations: SSECitation[]; usedKnowledgeBase: boolean; fallbackReason?: string | null; kgUsed: boolean; kgHits: KGEntity[]; kgCitations: KGCitation[]; finalAnswer?: string | null; evidenceMatrix?: EvidenceMatrix | null; claimSupport?: ClaimSupport[]; retrievalSummary?: RetrievalSummary | null; studyProcessing?: StudyProcessing | null }) => void; onError: (error: { code: string; message: string; studyProcessing?: StudyProcessing | null }) => void }
export interface ConversationHistoryMessage { role: 'user' | 'assistant' | string; content: string }
export type ChatEndpoint = 'member-chat' | 'ai-chat' | 'rag-chat' | 'agent-chat'
export type MemberAnswerMode = 'auto' | 'ordinary'
export interface MemberChatRequest { answer_mode?: MemberAnswerMode; message: string; operation_id: string; conversation_id?: number; retry_attempt_id?: string }
export interface ChatRequest { message: string; conversation_id?: number | null; conversation_history?: ConversationHistoryMessage[] | null; workspace_key?: string | null; source_document_ids?: number[]; multi_doc_mode?: boolean; operation_id?: string }
export interface ChatOperationStatus { study_processing?: StudyProcessing | null; answer_mode?: MemberAnswerMode; operation_id: string; state: string; conversation_id: number; initial_conversation_id: number | null; message: string; mode: ChatEndpoint | null; workspace_key: string | null; collection: string | null; multi_doc_mode: boolean; recoverable: boolean; error_code?: string | null; retry_attempt_id?: string | null }
export interface ChatResponse { study_processing?: StudyProcessing | null; response: string; conversation_id: number; citations: RAGCitation[]; used_knowledge_base: boolean; fallback_reason?: string | null; kg_used?: boolean; kg_hits?: KGEntity[]; kg_citations?: KGCitation[]; evidence_matrix?: EvidenceMatrix | null; claim_support?: ClaimSupport[]; retrieval_summary?: RetrievalSummary | null; workspace_id?: number | null; workspace_key?: string | null; workspace_display_name?: string | null; workspace_source?: string | null }
export interface Workspace { document_count?: number; id: number; key: string; display_name: string; is_sample: boolean }
export type WorkspaceStatus = 'active' | 'archived'
export interface ManagedWorkspace {
  id: number
  key: string
  display_name: string
  status: WorkspaceStatus
  owner_username: string | null
  can_delete: boolean
}
export interface Conversation { answer_mode?: MemberAnswerMode | null; id: number; title: string; is_archived: boolean; deleted_at?: string | null; created_at: string; updated_at: string; mode?: 'member-chat' | 'rag-chat'; workspace_id?: number | null; workspace_key?: string | null; workspace_display_name?: string | null }
export interface Message { id: number; conversation_id: number; role: 'user' | 'assistant' | string; content: string; endpoint?: string | null; meta?: Record<string, unknown> | null; created_at: string }
export type CitationReadabilityResponse = CitationReadability
