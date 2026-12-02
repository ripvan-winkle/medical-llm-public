import { Button, Select } from 'antd'
import { useState } from 'react'
import type { SourceScope, StudyBinding } from '@/shared/api/chat'

type DraftStudy = { document_id: number; study_type: StudyBinding['study_type'] | null; species?: StudyBinding['species'] }

export function StudyBindings({ scope, disabled, onConfirm }: {
  scope: SourceScope
  disabled: boolean
  onConfirm: (studies: StudyBinding[]) => void
}) {
  const [studies, setStudies] = useState<DraftStudy[]>(() => scope.studies.length
    ? scope.studies : scope.selected_document_ids.map(document_id => ({ document_id, study_type: null })))
  function move(index: number, direction: number) {
    const next = [...studies]
    const target = index + direction
    if (target < 0 || target >= next.length) return
    ;[next[index], next[target]] = [next[target], next[index]]
    setStudies(next)
  }
  return <div className="chat-study-bindings">
    <p>确认研究顺序和类型后，可按“第二项”追问或按研究类型缩小范围。</p>
    {studies.map((study, index) => <div className="chat-study-row" key={study.document_id}>
      <span>第 {index + 1} 项：{scope.available.find(item => item.id === study.document_id)?.label ?? '资料不可用'}</span>
      <Select aria-label={`第 ${index + 1} 项研究类型`} placeholder="选择研究类型" value={study.study_type === 'animal' && study.species === 'mouse' ? 'mouse' : study.study_type ?? undefined}
        disabled={disabled} options={[{ value: 'human', label: '人体研究' }, { value: 'mouse', label: '小鼠实验' }, { value: 'animal', label: '动物实验（物种未确认）' }, { value: 'other', label: '其他' }]}
        onChange={(value: 'human' | 'mouse' | 'animal' | 'other') => setStudies(studies.map(item => item.document_id === study.document_id
          ? { document_id: item.document_id, study_type: value === 'mouse' ? 'animal' : value, ...(value === 'mouse' ? { species: 'mouse' as const } : value === 'animal' ? { species: 'unknown' as const } : {}) } : item))} />
      <Button size="small" disabled={disabled || index === 0} onClick={() => move(index, -1)}>上移</Button>
      <Button size="small" disabled={disabled || index === studies.length - 1} onClick={() => move(index, 1)}>下移</Button>
    </div>)}
    <Button size="small" disabled={disabled || studies.some(item => item.study_type === null)}
      onClick={() => onConfirm(studies as StudyBinding[])}>确认研究顺序与类型</Button>
    {scope.active_document_ids.length > 0 && <span>当前追问范围已缩小至 {scope.active_document_ids.length} 项。</span>}
  </div>
}
