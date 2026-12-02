import type { ReviewOperation, ReviewSnapshot } from './types/review'
import type { ReviewSource } from '@/features/chat/reviewState'
import { guestNoticeController, handleGuestError } from '@/features/auth/guestErrors'
import { apiClient, extractApiErrorMessage, getApiBaseUrl } from './client'
import { useAuthStore } from '@/features/auth/authStore'
import { authApi } from './auth'
import { parseProtectedError } from './protectedErrors'
import type { MemberAnswerMode, BulkDeleteResponse, ChatEndpoint, ChatOperationStatus, ChatRequest, ChatResponse, CitationReadabilityResponse, Conversation, MemberChatRequest, Message, RAGCitation, SSEEvent, StreamCallbacks, Workspace } from './types'
import type { ManagedWorkspace, WorkspaceStatus } from './types'

export type StudyBinding = { document_id: number; study_type: 'human' | 'animal' | 'other'; species?: 'mouse' | 'unknown' }
export type SourceScope = { selected_document_ids: number[]; available: Array<{ id: number; label: string; preview: string }>; revision: number; invalid: boolean; studies: StudyBinding[]; active_document_ids: number[] }

export interface ChatDocumentChoice {
  id: number
  name: string
  workspace_key: string
  workspace_name: string
  source: 'mine' | 'team'
}

export const chatApi = {
  async getSourceScope(conversationId: number) { return (await apiClient.get<SourceScope>(`/api/v1/conversations/${conversationId}/source-scope`)).data },
  async setSourceScope(conversationId: number, documentIds: number[], studies?: StudyBinding[]) { return (await apiClient.put<SourceScope>(`/api/v1/conversations/${conversationId}/source-scope`, { document_ids: documentIds, ...(studies ? { studies } : {}) })).data },
  async send(endpoint: 'ai-chat' | 'rag-chat' | 'agent-chat', payload: ChatRequest) {
    const { data } = await apiClient.post<ChatResponse>(`/api/v1/${endpoint}`, payload)
    return data
  },
  async stream(endpoint: ChatEndpoint, payload: ChatRequest | MemberChatRequest, callbacks: StreamCallbacks, signal?: AbortSignal) {
    const requestEpoch = guestNoticeController.epoch()
    const sendRequest = (token: string | null) => fetch(`${getApiBaseUrl()}/api/v1/${endpoint}/stream`, {
      method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) }, body: JSON.stringify(payload), signal,
    })
    let response = await sendRequest(useAuthStore.getState().token)
    if (!response.ok) {
      const payload: unknown = await response.clone().json().catch(() => null)
      const guestError = handleGuestError(payload, requestEpoch)
      if (guestError) { callbacks.onError(guestError); return }
    }
    if (response.status === 401) {
      try {
        const session = await authApi.refresh()
        if (requestEpoch !== guestNoticeController.epoch()) return
        useAuthStore.getState().setSession(session.access_token, session.user)
        if (endpoint === 'rag-chat' || endpoint === 'member-chat') { callbacks.onError({ code: 'SESSION_REFRESHED', message: '登录状态已更新，请手动重试本次提问。' }); return }
        response = await sendRequest(session.access_token)
      } catch (error) {
        if (requestEpoch !== guestNoticeController.epoch()) return
        const guestError = handleGuestError((error as { response?: { data?: unknown } }).response?.data, requestEpoch)
        if (guestError) { callbacks.onError(guestError); return }
        useAuthStore.getState().clearSession()
      }
    }
    if (!response.ok) {
      const payload: unknown = await response.json().catch(() => null)
      const guestError = handleGuestError(payload, requestEpoch)
      callbacks.onError(guestError ?? parseProtectedError(payload) ?? { code: `HTTP_${response.status}`, message: extractApiErrorMessage(payload) || response.statusText })
      return
    }
    const reader = response.body?.getReader()
    if (!reader) { callbacks.onError({ code: 'NO_BODY', message: '响应体为空' }); return }
    const decoder = new TextDecoder()
    let buffer = ''
    let applicationDone = false
    let applicationError = false
    const handleLine = (line: string) => {
      if (applicationError) return false
      if (!line.startsWith('data:')) return false
      try {
        const event = JSON.parse(line.slice(5).trim()) as SSEEvent
        switch (event.type) {
          case 'start': callbacks.onStart?.(event.conversation_id, event.attempt_id); return false
          case 'chunk': callbacks.onChunk(event.content); return false
          case 'citation': callbacks.onCitation?.(event.citation); return false
          case 'done':
            if (applicationDone) return true
            callbacks.onDone({ conversationId: event.conversation_id, answerMode: event.answer_mode === 'auto' || event.answer_mode === 'ordinary' ? event.answer_mode : undefined, citations: event.citations, usedKnowledgeBase: event.used_knowledge_base, fallbackReason: event.fallback_reason, kgUsed: Boolean(event.kg_used), kgHits: event.kg_hits ?? [], kgCitations: event.kg_citations ?? [], finalAnswer: event.answer, evidenceMatrix: event.evidence_matrix, claimSupport: event.claim_support, retrievalSummary: event.retrieval_summary, studyProcessing: event.study_processing })
            applicationDone = true
            return true
          case 'error': applicationError = true; handleGuestError(event, requestEpoch); callbacks.onError({ code: event.code, message: event.message, studyProcessing: event.study_processing }); return false
          default: return false
        }
      } catch { return false }
    }
    try {
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        if (!applicationDone && !applicationError) {
          buffer += decoder.decode(value, { stream: true })
          const lines = buffer.split(/\r?\n/)
          buffer = lines.pop() ?? ''
          for (const line of lines) if (handleLine(line)) break
          if (applicationError) buffer = ''
        }
      }
      if (!applicationDone && !applicationError) for (const line of (buffer + decoder.decode()).split(/\r?\n/)) if (handleLine(line)) break
      if (!applicationDone && !applicationError && !signal?.aborted) callbacks.onError({ code: 'INCOMPLETE_STREAM', message: '连接中断，请检查会话后重试。' })
    } catch (error) {
      if (!(error instanceof DOMException && error.name === 'AbortError')) callbacks.onError({ code: 'NETWORK_ERROR', message: error instanceof Error ? error.message : '网络连接异常' })
    } finally { reader.releaseLock() }
  },
  async listConversations(includeArchived = false) {
    const { data } = await apiClient.get<Conversation[]>('/api/v1/conversations', { params: { include_archived: includeArchived } })
    return data
  },
  async getOperation(operationId: string) { return (await apiClient.get<ChatOperationStatus>(`/api/v1/chat-operations/${encodeURIComponent(operationId)}`)).data },
  async stopOperation(operationId: string, attemptId: string) { return (await apiClient.post<{ state: string; conversation_id: number; partial_state?: 'available' | 'unconfirmed' | 'unavailable' | 'unknown' }>(`/api/v1/chat-operations/${encodeURIComponent(operationId)}/stop`, { attempt_id: attemptId })).data },
  async findDocuments(q: string, before?: number) {
    const { data } = await apiClient.get<{ items: ChatDocumentChoice[]; next_cursor: number | null }>(
      '/api/v1/workspaces/chat-documents', { params: { q, before } },
    )
    return data
  },
  async listWorkspaces() { return (await apiClient.get<Workspace[]>('/api/v1/workspaces')).data },
  async listManagedWorkspaces() {
    const { data } = await apiClient.get<ManagedWorkspace[]>('/api/v1/workspaces/manage')
    if (!Array.isArray(data)) throw new TypeError('课题列表响应格式异常')
    return data
  },
  async setWorkspaceStatus(id: number, status: WorkspaceStatus) { return (await apiClient.patch<ManagedWorkspace>(`/api/v1/workspaces/${id}`, { status })).data },
  async deleteWorkspace(id: number) { await apiClient.delete(`/api/v1/workspaces/${id}`) },
  async createWorkspace(displayName: string) { return (await apiClient.post<Workspace>('/api/v1/workspaces', { display_name: displayName })).data },
  async setConversationWorkspace(conversationId: number, workspaceKey: string) { return (await apiClient.patch<Conversation>(`/api/v1/conversations/${conversationId}/workspace`, { workspace_key: workspaceKey })).data },
  async setAnswerMode(conversationId: number, answerMode: MemberAnswerMode) {
    return (await apiClient.patch<Conversation>(`/api/v1/conversations/${conversationId}/answer-mode`, { answer_mode: answerMode })).data
  },
  async renameConversation(conversationId: number, title: string) { return (await apiClient.patch<Conversation>(`/api/v1/conversations/${conversationId}/rename`, { title })).data },
  async archiveConversation(conversationId: number) { return (await apiClient.patch<Conversation>(`/api/v1/conversations/${conversationId}/archive`)).data },
  async deleteConversation(conversationId: number) { await apiClient.delete(`/api/v1/conversations/${conversationId}`) },
  async bulkDeleteConversations(conversationIds: number[]) { return (await apiClient.post<BulkDeleteResponse>('/api/v1/conversations/bulk-delete', { conversation_ids: conversationIds })).data },
  async reviewSnapshot(c: number, m: number) { return (await apiClient.get<ReviewSnapshot>(`/api/v1/conversations/${c}/messages/${m}/review-snapshot`)).data },
  async startReview(c: number, m: number, id: string) { return (await apiClient.post<ReviewOperation>(`/api/v1/conversations/${c}/messages/${m}/reviews`, { operation_id: id })).data },
  async reviewStatus(c: number, m: number, id: string) { return (await apiClient.get<ReviewOperation>(`/api/v1/conversations/${c}/messages/${m}/reviews/${encodeURIComponent(id)}`)).data },
  async stopReview(c: number, m: number, id: string, attempt: string) { return (await apiClient.post<ReviewOperation>(`/api/v1/conversations/${c}/messages/${m}/reviews/${encodeURIComponent(id)}/stop`, { attempt_id: attempt })).data },
  async reviewSource(c: number, m: number, id: string, source: string) { return (await apiClient.get<ReviewSource>(`/api/v1/conversations/${c}/messages/${m}/reviews/${encodeURIComponent(id)}/sources/${encodeURIComponent(source)}`)).data },
  async listMessages(conversationId: number) { return (await apiClient.get<Message[]>(`/api/v1/conversations/${conversationId}/messages`)).data },
  async verifyCitation(conversationId: number, citation: RAGCitation) {
    const payload = { document_id: citation.document_id, chunk_index: citation.chunk_index, filename: citation.filename, snippet: citation.snippet }
    return (await apiClient.post<RAGCitation>(`/api/v1/conversations/${conversationId}/citations/verify`, payload)).data
  },
  async translateCitation(conversationId: number, citation: RAGCitation) {
    const payload = { document_id: citation.document_id, chunk_index: citation.chunk_index, filename: citation.filename, snippet: citation.snippet }
    return (await apiClient.post<CitationReadabilityResponse>(`/api/v1/conversations/${conversationId}/citations/readability`, payload)).data
  },
}
