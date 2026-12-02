import { Tag } from 'antd'
import type { LocalMessage } from './chatTypes'
import { messageResultLabel, studyFailureNotice } from './messageResultLabel'

function sourceState(message: LocalMessage) {
  if (!message.usedKnowledgeBase) return '纯通用'
  return message.fallbackReason ? 'KB+通用' : 'KB 证据'
}

function coverageState(message: LocalMessage) {
  if (message.fallbackReason === 'no_retrieval_candidates' || message.fallbackReason === 'no_documents') return '不覆盖'
  if (message.fallbackReason === 'below_display_threshold') return '部分'
  return '无法判断'
}

function relationshipState(message: LocalMessage) {
  const matrix = message.evidenceMatrix
  if (!matrix || matrix.degraded || matrix.papers_covered.length < 2) return '无法判断'
  if (matrix.entries.some((entry) => entry.consensus_label === 'conflict' || entry.consensus_label === 'divergent')) return '存在差异'
  if (matrix.entries.some((entry) => entry.consensus_label === 'consensus')) return '一致'
  return '无法判断'
}

function nextStep(message: LocalMessage) {
  if (message.fallbackReason === 'safety_risk') return '寻求专业帮助'
  if (!message.usedKnowledgeBase) return '补充资料'
  return '查看证据'
}

const studyOutcomes = {
  answered: '已回答',
  partial: '部分有资料依据',
  contradicted: '已按原文纠正前提',
  unsupported: '资料未提供答案',
  premise_unverified: '资料不足以判断前提',
  failed: '处理失败',
} as const

const bindingStates = {
  checked: '已校验',
  not_applicable: '不适用',
  not_evaluated: '尚未校验',
  failed: '校验失败',
} as const

function StudyProcessingDetails({ message }: { message: LocalMessage }) {
  const study = message.studyProcessing
  return (
    <details className="retrieval-summary">
      <summary>处理详情{study && !messageResultLabel(message) ? ` · ${studyOutcomes[study.outcome]}` : ''}</summary>
      {study ? (
        <ul>
          {studyFailureNotice(study) && <li>可通过「使用资料」检查或调整资料范围。</li>}
          <li>来源范围：{study.source_scope === 'selected_documents' ? '已选资料' : '当前课题'}</li>
          {study.retrieval_hits != null && <li>检索候选：{study.retrieval_hits} 段</li>}
          {study.selected_chunks != null && <li>交给模型的原文：{study.selected_chunks} 段</li>}
          <li>引用绑定：{bindingStates[study.citation_binding]}{study.bound_points ? `（${study.bound_points} 个要点）` : ''}</li>
          <li>独立事实支撑评估：尚未评估</li>
          <li>多文献关系：{study.cross_source_assessment === 'not_applicable' ? '不适用' : '尚未评估'}</li>
        </ul>
      ) : <p>历史未记录处理状态。</p>}
    </details>
  )
}

export function EvidenceStatusPanel({ message }: { message: LocalMessage }) {
  if (message.mode === 'rag-chat' && (message.studyProcessing || !message.retrievalSummary)) {
    return <StudyProcessingDetails message={message} />
  }
  const claimSupport = message.claimSupport?.length
    ? message.claimSupport.map((item) => ({ direct: '直接支撑', partial: '部分支撑', unsupported: '未支撑', unknown: '无法判断' }[item.support] ?? '无法判断')).join('、')
    : '无法判断'
  return (
    <div aria-label="证据状态" className="evidence-status-panel">
      <Tag>来源：{sourceState(message)}</Tag>
      <Tag>资料覆盖：{coverageState(message)}</Tag>
      <Tag>{message.claimSupport?.length ? '模型标注（未核验）' : '主张支撑'}：{claimSupport}</Tag>
      <Tag>多文献关系：{relationshipState(message)}</Tag>
      <Tag color="blue">下一步：{nextStep(message)}</Tag>
    </div>
  )
}
