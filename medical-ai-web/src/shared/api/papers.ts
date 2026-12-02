import { apiClient } from './client'

export type PaperStatus = 'pending' | 'pre_read' | 'worth_reading' | 'reading' | 'value_extracted' | 'not_relevant' | 'archived'

export type PaperListItem = {
  id: number
  original_filename: string
  title: string | null
  focus_direction: string | null
  parse_status: string
  pre_read_status: string
  user_status: PaperStatus
  relevance_level: 'high' | 'partial' | 'low' | null
  ai_category: string | null
  resolved_method_profile: { id: 'clinical' | 'medical_imaging' | 'pharmacology' | 'review_or_reanalysis' | 'unknown'; label: string; template_version: string; classification_source: string }
  created_at: string
  updated_at: string
}

export type RecommendedSection = { section_title: string; page_range: string; reason: string }
export type PaperEvidence = {
  fragment_id?: number | null
  method_analysis_id?: number | null
  section_title?: string | null
  location_label: string
  location_precision?: 'page' | 'section'
  original_text: string
  translation?: string | null
  explanation?: string | null
}
export type PaperPanoramaItem = { text: string; evidence: PaperEvidence[] }
export type PaperPanorama = {
  overview: Partial<Record<'background' | 'method' | 'data_validation' | 'results' | 'limitations' | 'highlights', PaperPanoramaItem>>
  research_chain: PaperPanoramaItem[]
  paper_type: string | null
  ai_topics: string[]
  method_tags: string[]
  language: 'zh' | 'en' | 'mixed' | 'other' | null
  page_count: number | null
  analysis_version: number
  source_kind: 'ai_draft' | 'original_guide'
}
export type PaperPreReadContent = {
  summary_one_line: string | null
  research_background: string | null
  core_method: string | null
  main_results: string | null
  limitations: string | null
  relevance: { level: 'high' | 'partial' | 'low'; reason: string }
  recommended_sections: RecommendedSection[]
  ai_category: string | null
  suggested_status: Exclude<PaperStatus, 'pending' | 'pre_read'>
}

export type PaperDetail = PaperListItem & { file_size: number; page_count: number | null; panorama: PaperPanorama | null; parse_error: string | null; pre_read_error: string | null; pre_read_content: PaperPreReadContent | null; method_profile_override: string | null; method_profile_override_reason: string | null }
export type PaperFragment = { id: number; paper_id: number; section_title: string; location_label: string; location_precision: 'page' | 'section'; original_text: string; ai_draft: { translation: string; explanation: string; terms: Array<{ english: string; translation: string }> } | null }
export type PaperFragmentDraft = PaperFragment & { translation: string; explanation: string; terms: Array<{ english: string; translation: string }> }
export type PaperNote = { id: number; paper_id: number; fragment_id: number | null; method_analysis_id: number | null; content: string; created_at: string; updated_at: string }
export type PaperFollowUp = {
  id: number
  paper_id: number
  fragment_id: number | null
  method_analysis_id: number | null
  question: string
  answer: string
  status: 'supported' | 'not_found' | 'out_of_scope'
  contract_version: string | null
  reason_code: string | null
  source_boundary: 'current_evidence' | 'cross_source' | null
  answer_kind: 'grounded_interpretation' | 'explicit_absence' | 'refusal' | 'unavailable' | null
  supporting_span: string | null
  scope: { paper_id: number; anchor_kind: 'fragment' | 'method_evidence'; anchor_id: number; source_hash: string; follow_up_contract_version: string } | null
  evidence: Pick<PaperEvidence, 'fragment_id' | 'method_analysis_id' | 'section_title' | 'location_label' | 'original_text'> | null
}
export type PaperFollowUpEvidenceRef = { kind: 'fragment' | 'method_analysis'; id: number }
export type PaperReadingMemory = { last_route: string | null; last_anchor: string | null; read_fragment_ids: number[] }
export type PaperMethodDimension = { label: string; state: 'supported' | 'not_applicable' | 'not_found'; reason: string | null; fact: string | null; interpretation: string | null; evidence: Array<{ fragment_id: number; section_title: string; location_label: string; original_text: string }> }
export type PaperMethodAnalysis = { id: number; paper_id: number; status: 'pending' | 'running' | 'succeeded' | 'failed'; prompt_version: string; model_name: string | null; profile: { id: string; label: string; template_version: string; classification_source: string }; content: Record<string, PaperMethodDimension> | null; error_message: string | null; created_at: string; updated_at: string }
export type PaperMethodTranslation = { id: number; paper_id: number; method_analysis_id: number; source_kind: 'fact' | 'interpretation' | 'evidence'; source_key: string; source_text: string; status: 'pending' | 'running' | 'succeeded' | 'failed' | 'timed_out'; translated_text: string | null; error_message: string | null; created_at: string; updated_at: string }

export const papersApi = {
  async list(page = 1, statusFilter?: 'pre_read_done' | 'worth_reading' | 'pre_read') {
    const { data } = await apiClient.get<{ items: PaperListItem[]; total: number }>('/api/v1/papers', { params: { page, status_filter: statusFilter } })
    return data
  },
  async get(paperId: number) {
    const { data } = await apiClient.get<PaperDetail>(`/api/v1/papers/${paperId}`)
    return data
  },
  async upload(file: File, focusDirection?: string) {
    const formData = new FormData()
    formData.append('file', file)
    if (focusDirection) formData.append('focus_direction', focusDirection)
    const { data } = await apiClient.post<PaperDetail>('/api/v1/papers/upload', formData, { headers: { 'Content-Type': 'multipart/form-data' } })
    return data
  },
  async retryParse(paperId: number) {
    const { data } = await apiClient.post<PaperDetail>(`/api/v1/papers/${paperId}/retry-parse`)
    return data
  },
  async preRead(paperId: number, force = false) {
    const { data } = await apiClient.post<PaperDetail>(`/api/v1/papers/${paperId}/pre-read`, { force })
    return data
  },
  async updateFocusDirection(paperId: number, focusDirection: string | null) {
    const { data } = await apiClient.patch<PaperDetail>(`/api/v1/papers/${paperId}/focus-direction`, { focus_direction: focusDirection })
    return data
  },
  async updateMethodProfileOverride(paperId: number, profileId: 'clinical' | 'medical_imaging' | 'pharmacology' | 'review_or_reanalysis' | 'unknown', reason: string) {
    const { data } = await apiClient.patch<PaperDetail>(`/api/v1/papers/${paperId}/method-profile-override`, { profile_id: profileId, reason })
    return data
  },
  async getReadingMemory(paperId: number) {
    const { data } = await apiClient.get<PaperReadingMemory>(`/api/v1/papers/${paperId}/reading-memory`)
    return data
  },
  async updateReadingMemory(paperId: number, route: string | null, anchor?: string | null, fragmentId?: number | null) {
    const { data } = await apiClient.put<PaperReadingMemory>(`/api/v1/papers/${paperId}/reading-memory`, { route, anchor: anchor || null, fragment_id: fragmentId || null })
    return data
  },
  async createFollowUp(paperId: number, question: string, evidenceRef: PaperFollowUpEvidenceRef) {
    const { data } = await apiClient.post<PaperFollowUp>(`/api/v1/papers/${paperId}/follow-ups`, { question, evidence_ref: evidenceRef })
    return data
  },
  async updateStatus(paperId: number, userStatus: PaperStatus) {
    const { data } = await apiClient.patch<PaperDetail>(`/api/v1/papers/${paperId}/status`, { user_status: userStatus })
    return data
  },
  async startMethodAnalysis(paperId: number, retry = false) {
    const { data } = await apiClient.post<PaperMethodAnalysis>(`/api/v1/papers/${paperId}/method-analyses`, undefined, { params: { retry } })
    return data
  },
  async getMethodAnalysis(paperId: number, analysisId: number) {
    const { data } = await apiClient.get<PaperMethodAnalysis>(`/api/v1/papers/${paperId}/method-analyses/${analysisId}`)
    return data
  },
  async translateMethodSource(paperId: number, analysisId: number, sourceKind: PaperMethodTranslation['source_kind'], sourceKey: string, sourceText: string) {
    const { data } = await apiClient.post<PaperMethodTranslation>(`/api/v1/papers/${paperId}/method-analyses/${analysisId}/translations`, { source_kind: sourceKind, source_key: sourceKey, source_text: sourceText })
    return data
  },
  async listMethodTranslations(paperId: number, analysisId: number) {
    const { data } = await apiClient.get<PaperMethodTranslation[]>(`/api/v1/papers/${paperId}/method-analyses/${analysisId}/translations`)
    return data
  },
  async listFragments(paperId: number) {
    const { data } = await apiClient.get<PaperFragment[]>(`/api/v1/papers/${paperId}/fragments`)
    return data
  },
  async getFragment(paperId: number, fragmentId: number) {
    const { data } = await apiClient.get<PaperFragment>(`/api/v1/papers/${paperId}/fragments/${fragmentId}`)
    return data
  },
  async generateFragmentDraft(paperId: number, fragmentId: number) {
    const { data } = await apiClient.post<PaperFragmentDraft>(`/api/v1/papers/${paperId}/fragments/${fragmentId}/draft`)
    return data
  },
  async listNotes(paperId: number) {
    const { data } = await apiClient.get<PaperNote[]>(`/api/v1/papers/${paperId}/notes`)
    return data
  },
  async createNote(paperId: number, content: string, fragmentId?: number, methodAnalysisId?: number) {
    const { data } = await apiClient.post<PaperNote>(`/api/v1/papers/${paperId}/notes`, { content, fragment_id: fragmentId, method_analysis_id: methodAnalysisId })
    return data
  },
  async updateNote(paperId: number, noteId: number, content: string) {
    const { data } = await apiClient.patch<PaperNote>(`/api/v1/papers/${paperId}/notes/${noteId}`, { content })
    return data
  },
  async deleteNote(paperId: number, noteId: number) { await apiClient.delete(`/api/v1/papers/${paperId}/notes/${noteId}`) },
  fileUrl(paperId: number) { return `/api/v1/papers/${paperId}/file` },
  async statistics() {
    const { data } = await apiClient.get<{ total: number; pre_read_done: number; worth_reading: number }>('/api/v1/papers/statistics')
    return data
  },
  async delete(paperId: number) { await apiClient.delete(`/api/v1/papers/${paperId}`) },
}
