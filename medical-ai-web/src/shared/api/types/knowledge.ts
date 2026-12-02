import type { TeamValue } from './auth'
export type DocumentVisibility = 'private' | 'team'
export interface DocumentOperationStatus { operation_id: string; state: string; document_id: number; collection: string; filename: string | null; source_type: 'pdf' | 'text'; workspace_key: string; visibility: DocumentVisibility }
export interface CitationReadability { snippet_zh?: string | null; translation_status: 'translated' | 'unavailable' | 'failed' | 'timed_out' }
export interface ClaimSupport { claim_id: string; text: string; citation_indexes: number[]; support: 'direct' | 'partial' | 'unsupported' | 'unknown' }
export interface RAGCitation { content: string; filename?: string | null; document_id?: number | null; chunk_index?: number | null; vector_id?: string | null; score?: number | null; rerank_score?: number | null; metadata?: Record<string, unknown> | null; snippet?: string | null; match_score?: number | null; page_start?: number | null; page_end?: number | null; section_label?: string | null; readability?: CitationReadability | null }
export interface EvidenceMatrix { entries: Array<{ dimension: string; papers: string[]; consensus_label?: 'consensus' | 'divergent' | 'conflict' | null; entries: Array<{ filename?: string | null; page_start?: number | null; page_end?: number | null; section_label?: string | null; snippet?: string | null }> }>; papers_covered: string[]; degraded: boolean; degraded_reason?: string | null }
export interface DocumentRecord { id: number; user_id: number; owner_user_id: number; visibility: DocumentVisibility; team_value: TeamValue; filename?: string | null; collection?: string | null; source_type: 'text' | 'pdf' | string; status: string; chunk_count: number; meta?: Record<string, unknown> | null; content_preview?: string | null; created_at: string }
export interface DocumentListPage { items: DocumentRecord[]; next_cursor?: string | null; has_more: boolean }
interface DocumentChunk { id: number; document_id: number; chunk_index: number; vector_id: string; meta?: Record<string, unknown> | null; created_at: string }
export interface DocumentCreateResponse { document: DocumentRecord; chunks: DocumentChunk[]; message: string }
export interface BulkDeleteResponse { deleted_ids: number[]; rejected_ids: number[]; missing_ids: number[]; failed_ids: number[]; deleted_count: number }
