import { Button, Input, Popconfirm, Space, Tag, Typography } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { papersApi, type PaperNote } from '@/shared/api/papers'
import { PaperHelpTip } from './PaperHelpTip'
import { PaperWorkspaceDrawer } from './PaperWorkspaceDrawer'

export type PaperNoteContext = { fragmentId?: number; methodAnalysisId?: number; initialContent?: string }

type PaperNotesDrawerProps = {
  paperId: number
  context?: PaperNoteContext
  open: boolean
  onClose: () => void
}

function matchesContext(note: PaperNote, context: PaperNoteContext) {
  if (context.fragmentId !== undefined && context.methodAnalysisId !== undefined) return note.fragment_id === context.fragmentId && note.method_analysis_id === context.methodAnalysisId
  if (context.fragmentId !== undefined) return note.fragment_id === context.fragmentId
  if (context.methodAnalysisId !== undefined) return note.method_analysis_id === context.methodAnalysisId
  return note.fragment_id === null && note.method_analysis_id === null
}

function noteSourceLabels(note: PaperNote) {
  const labels: string[] = []
  if (note.fragment_id !== null) labels.push('关联证据片段')
  if (note.method_analysis_id !== null) labels.push('当前方法分析')
  return labels.length ? labels : ['论文整体']
}

export function PaperNotesDrawer({ paperId, context = {}, open, onClose }: PaperNotesDrawerProps) {
  const queryClient = useQueryClient()
  const [content, setContent] = useState(context.initialContent ?? '')
  const [editingId, setEditingId] = useState<number | null>(null)
  const [editingContent, setEditingContent] = useState('')
  const [isSaving, setIsSaving] = useState(false)
  const notesQuery = useQuery({ queryKey: ['paper-notes', paperId], queryFn: () => papersApi.listNotes(paperId), enabled: open && paperId > 0 })

  const handleClose = () => { setContent(''); setEditingId(null); setEditingContent(''); onClose() }
  const refreshNotes = async () => { await queryClient.invalidateQueries({ queryKey: ['paper-notes', paperId] }) }
  const saveNote = async () => {
    const trimmed = content.trim()
    if (!trimmed || isSaving) return
    setIsSaving(true)
    try {
      await papersApi.createNote(paperId, trimmed, context.fragmentId, context.methodAnalysisId)
      setContent('')
      await refreshNotes()
    } finally { setIsSaving(false) }
  }
  const updateNote = async () => {
    const trimmed = editingContent.trim()
    if (editingId === null || !trimmed || isSaving) return
    setIsSaving(true)
    try { await papersApi.updateNote(paperId, editingId, trimmed); setEditingId(null); setEditingContent(''); await refreshNotes() } finally { setIsSaving(false) }
  }
  const notes = (notesQuery.data ?? []).filter((note) => matchesContext(note, context))
  const title = context.fragmentId !== undefined && context.methodAnalysisId !== undefined ? '方法片段笔记' : context.fragmentId !== undefined ? '片段笔记' : context.methodAnalysisId !== undefined ? '方法笔记' : '论文笔记'

  return <PaperWorkspaceDrawer className="paper-notes-drawer" closeLabel="笔记" onClose={handleClose} open={open} title={<Space><span>{title}</span><PaperHelpTip guidanceKey="researchNote" /></Space>}>
    <Input.TextArea aria-label={title} maxLength={10000} onChange={(event) => setContent(event.target.value)} placeholder="记录你的研究判断、启发或后续问题" rows={4} value={content} />
    <Button className="paper-note-save" disabled={!content.trim()} loading={isSaving} onClick={saveNote} type="primary">保存笔记</Button>
    <div className="paper-note-list">{notes.map((note) => <article key={note.id}>
      {editingId === note.id ? <><Input.TextArea maxLength={10000} onChange={(event) => setEditingContent(event.target.value)} rows={3} value={editingContent} /><Space><Button loading={isSaving} onClick={updateNote} size="small" type="primary">保存修改</Button><Button onClick={() => setEditingId(null)} size="small">取消</Button></Space></> : <><Typography.Paragraph>{note.content}</Typography.Paragraph><Space wrap>{noteSourceLabels(note).map((label) => <Tag key={label}>{label}</Tag>)}<Typography.Text type="secondary">更新于 {new Date(note.updated_at).toLocaleString()}</Typography.Text><Button onClick={() => { setEditingId(note.id); setEditingContent(note.content) }} size="small">编辑</Button><Popconfirm cancelText="取消" okButtonProps={{ danger: true }} okText="删除" onConfirm={async () => { await papersApi.deleteNote(paperId, note.id); await refreshNotes() }} title="删除此笔记？"><Button danger size="small">删除</Button></Popconfirm></Space></>}
    </article>)}</div>
  </PaperWorkspaceDrawer>
}
