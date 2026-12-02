import { Button, Typography } from 'antd'
import type { PaperMethodAnalysis } from '@/shared/api/papers'

type MethodEvidence = NonNullable<PaperMethodAnalysis['content']>[string]['evidence'][number]

type Props = {
  evidence: MethodEvidence
  onOpenEvidence: (evidence: MethodEvidence) => void
}

export function MethodEvidenceDisclosure({ evidence, onOpenEvidence }: Props) {
  return <div className="paper-method-evidence-trigger"><Typography.Text type="secondary">{evidence.section_title} · {evidence.location_label}</Typography.Text><Button onClick={() => onOpenEvidence(evidence)} size="small">核对原文证据</Button></div>
}
