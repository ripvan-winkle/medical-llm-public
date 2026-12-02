import { apiClient } from './client'
import type { BulkDeleteResponse, DocumentCreateResponse, DocumentListPage, DocumentOperationStatus, DocumentRecord, DocumentVisibility } from './types'

export const knowledgeApi = {
  async addText(content: string, metadata: Record<string, unknown> | undefined, visibility: DocumentVisibility, workspaceKey: string, operationId?: string) {
    const { data } = await apiClient.post<DocumentCreateResponse>('/api/v1/add-text', {
      content,
      metadata,
      visibility,
      workspace_key: workspaceKey,
      operation_id: operationId,
    })
    return data
  },
  async uploadPdf(file: File, visibility: DocumentVisibility, workspaceKey: string, operationId?: string) {
    const formData = new FormData()
    formData.append('file', file)
    formData.append('visibility', visibility)
    formData.append('workspace_key', workspaceKey)
    if (operationId) formData.append('operation_id', operationId)
    const { data } = await apiClient.post<DocumentCreateResponse>('/api/v1/upload-pdf', formData, { headers: { 'Content-Type': 'multipart/form-data' } })
    return data
  },
  async listDocuments(params?: { visibility?: DocumentVisibility; collection?: string; workspace_key?: string; cursor?: string; limit?: number }) {
    const { data } = await apiClient.get<DocumentListPage>('/api/v1/documents', { params })
    return data
  },
  async getOperation(operationId: string) { return (await apiClient.get<DocumentOperationStatus>(`/api/v1/document-operations/${encodeURIComponent(operationId)}`)).data },
  async getDocument(documentId: number) {
    const { data } = await apiClient.get<DocumentRecord>(`/api/v1/documents/${documentId}`)
    return data
  },
  async deleteDocument(documentId: number) { await apiClient.delete(`/api/v1/documents/${documentId}`) },
  async bulkDeleteDocuments(documentIds: number[]) {
    const { data } = await apiClient.post<BulkDeleteResponse>('/api/v1/documents/bulk-delete', { document_ids: documentIds })
    return data
  },
  async updateVisibility(documentId: number, visibility: DocumentVisibility) {
    const { data } = await apiClient.patch<DocumentRecord>(`/api/v1/documents/${documentId}/visibility`, { visibility })
    return data
  },
}
