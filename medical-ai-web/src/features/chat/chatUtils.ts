import type { RetrievalSummary, ClaimSupport, DocumentRecord, EvidenceMatrix, KGCitation, KGEntity, Message, RAGCitation, StudyProcessing } from '@/shared/api/types'
import { compactText } from '@/shared/lib/format'
import { isDocumentFailed, isDocumentReady } from '@/shared/lib/format'
import type { KnowledgeBaseStatus, LocalMessage } from './chatTypes'

export const modeOptions = [
  { label: '普通聊天', value: 'ai-chat' },
  { label: 'RAG 问答', value: 'rag-chat' },
  { label: 'Agent 模式', value: 'agent-chat' },
] as const

// V2.7 C5 U7:
// 4 道示例题分别对齐当前 KB 语料：
// - malaria
// - hypertension-zh
// - transitions
// - MD-015
export const guestExampleQuestions = [
  'What is AI-assisted drug discovery?',
  '什么是 AI 辅助药物发现？请结合示例资料给出引用。',
  '突发胸痛伴呼吸困难时应该怎么办？',
]

export const ragExampleQuestions = [
  'WHO 疟疾指南汇编涵盖哪些预防、诊断、治疗和监测内容？',
  '高血压的一线用药控制原则是什么？',
  '青少年从儿科过渡到成人医疗时，核心护理原则是什么？',
  '糖尿病患者早期饮食管理应重点关注哪些方面？',
]

export function citationKey(citation: RAGCitation, index: number) {
  return `${citation.vector_id ?? citation.document_id ?? citation.filename ?? 'citation'}-${citation.chunk_index ?? index}`
}

function citationMetadata(citation: RAGCitation): Record<string, unknown> {
  return citation.metadata && typeof citation.metadata === 'object' ? citation.metadata : {}
}

const PAPER_SECTION_LABELS: Record<string, string> = {
  abstract: '摘要',
  introduction: '引言',
  methods: '方法',
  results: '结果',
  discussion: '讨论',
  conclusion: '结论',
  references: '参考文献',
  acknowledgements: '致谢',
}

export function citationSectionLabel(citation: RAGCitation) {
  const metadata = citationMetadata(citation)
  const teaching = metadata.academic_teaching
  const publisherSection = teaching && typeof teaching === 'object' && 'publisher_locator' in teaching
    && typeof teaching.publisher_locator === 'string' ? teaching.publisher_locator : undefined
  const section = String(citation.section_label ?? publisherSection ?? metadata.section_label ?? metadata.section ?? '').trim()
  if (section === 'symptom') return '常见症状'
  if (section === 'treatment') return '治疗建议'
  return PAPER_SECTION_LABELS[section] ?? section
}

export function citationLocationLabel(citation: RAGCitation) {
  const metadata = citationMetadata(citation)
  const pageStart = Number(citation.page_start ?? metadata.page_start)
  const pageEnd = Number(citation.page_end ?? metadata.page_end)
  const parts = [citation.filename || `文档 ${citation.document_id ?? '-'}`]
  if (Number.isInteger(pageStart) && pageStart > 0) {
    parts.push(
      Number.isInteger(pageEnd) && pageEnd > pageStart
        ? `第 ${pageStart}-${pageEnd} 页`
        : `第 ${pageStart} 页`,
    )
  }
  const section = citationSectionLabel(citation)
  if (section) parts.push(section)
  return parts.join(' · ')
}

export function citationTitle(citation: RAGCitation) {
  const metadata = citationMetadata(citation)
  const diseaseName = String(metadata.disease_name ?? '').trim()
  const sectionLabel = citationSectionLabel(citation)
  if (diseaseName && sectionLabel) {
    return compactText(`${diseaseName} · ${sectionLabel}`, 34)
  }
  if (diseaseName) {
    return compactText(diseaseName, 34)
  }
  return compactText(citation.filename || `文档 ${citation.document_id ?? '-'}`, 34)
}

export function citationSourceLabel(citation: RAGCitation) {
  const metadata = citationMetadata(citation)
  const dataset = String(metadata.source_dataset ?? '').trim()
  if (dataset === 'disease_database_zh') {
    return 'Disease_Database'
  }
  return citation.filename || `文档 ${citation.document_id ?? '-'}`
}

export function extractCitations(message: Message): RAGCitation[] | undefined {
  const meta = message.meta
  if (!meta || !Array.isArray(meta.citations)) return undefined
  return meta.citations as RAGCitation[]
}

export function extractKgHits(message: Message): KGEntity[] | undefined {
  const meta = message.meta
  if (!meta || !Array.isArray(meta.kg_hits)) return undefined
  return meta.kg_hits as KGEntity[]
}

export function extractKgCitations(message: Message): KGCitation[] | undefined {
  const meta = message.meta
  if (!meta || !Array.isArray(meta.kg_citations)) return undefined
  return meta.kg_citations as KGCitation[]
}

export function extractEvidenceMatrix(message: Message): EvidenceMatrix | undefined {
  const matrix = message.meta?.evidence_matrix
  return matrix && typeof matrix === 'object' ? matrix as EvidenceMatrix : undefined
}

export function extractClaimSupport(message: Message): ClaimSupport[] | undefined {
  const claimSupport = message.meta?.claim_support
  return Array.isArray(claimSupport) ? claimSupport as ClaimSupport[] : undefined
}

function extractStudyProcessing(message: Message): StudyProcessing | undefined {
  const structure = message.meta?.answer_structure
  if (!structure || typeof structure !== 'object' || !('processing' in structure)) return undefined
  const processing = structure.processing
  return processing && typeof processing === 'object' && 'version' in processing && processing.version === 1
    ? processing as StudyProcessing : undefined
}

export function mapRemoteMessage(message: Message): LocalMessage {
  const endpoint = message.endpoint?.replace('/stream', '')
  if (endpoint === 'member-chat') {
    return { id: String(message.id), role: message.role === 'user' ? 'user' : 'assistant',
      content: message.content, createdAt: message.created_at, mode: endpoint,
      answerMode: message.meta?.answer_mode === 'auto' || message.meta?.answer_mode === 'ordinary'
        ? message.meta.answer_mode : undefined,
      studyProcessing: extractStudyProcessing(message),
      citations: message.meta?.used_knowledge_base === true ? extractCitations(message) : undefined,
      usedKnowledgeBase: message.meta?.used_knowledge_base === true,
      fallbackReason: typeof message.meta?.fallback_reason === 'string' ? message.meta.fallback_reason : undefined,
      sourceUnavailable: message.meta?.citation_status === 'unavailable',
      duration: typeof message.meta?.duration === 'number' ? message.meta.duration : undefined }
  }
  return {
    id: String(message.id),
    role: message.role === 'user' ? 'user' : 'assistant',
    content: message.content,
    createdAt: message.created_at,
    mode: endpoint === 'rag-chat' || endpoint === 'agent-chat' || endpoint === 'ai-chat' ? endpoint : undefined,
    citations: message.meta?.used_knowledge_base === true ? extractCitations(message) : undefined,
    usedKnowledgeBase: Boolean(message.meta?.used_knowledge_base),
    sourceUnavailable: message.meta?.citation_status === 'unavailable',
    fallbackReason: typeof message.meta?.fallback_reason === 'string' ? message.meta.fallback_reason : undefined,
    kgUsed: Boolean(message.meta?.kg_used),
    kgHits: extractKgHits(message),
    kgCitations: extractKgCitations(message),
    evidenceMatrix: extractEvidenceMatrix(message),
    claimSupport: extractClaimSupport(message),
    studyProcessing: extractStudyProcessing(message),
    retrievalSummary: message.meta?.retrieval_summary && typeof message.meta.retrieval_summary === 'object' ? message.meta.retrieval_summary as RetrievalSummary : undefined,
    duration: typeof message.meta?.duration === 'number' ? message.meta.duration : undefined,
  }
}

export function summarizeKnowledgeBase(documents: DocumentRecord[]): KnowledgeBaseStatus {
  const readyDocuments = documents.filter((item) => isDocumentReady(item.status))
  const processingCount = documents.filter((item) => item.status === 'processing').length
  const failedCount = documents.filter((item) => isDocumentFailed(item.status)).length
  const latestUpdatedAt = documents
    .map((item) => item.created_at)
    .filter(Boolean)
    .sort()
    .at(-1)

  return {
    ready: readyDocuments.length > 0,
    empty: documents.length === 0 || documents.length === failedCount,
    processingCount,
    readyDocumentCount: readyDocuments.length,
    chunkCount: readyDocuments.reduce((sum, item) => sum + item.chunk_count, 0),
    latestUpdatedAt,
  }
}
