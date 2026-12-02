import { useEffect, useState } from 'react'
import { Button, Modal, Select } from 'antd'
import { useInfiniteQuery } from '@tanstack/react-query'
import { chatApi, knowledgeApi } from '@/shared/api/endpoints'
import { isDocumentReady } from '@/shared/lib/format'
import type { ChatDocumentChoice, SourceScope, StudyBinding } from '@/shared/api/chat'
import type { DraftSourceScope } from './chatTypes'
import { StudyBindings } from './StudyBindings'

interface SourceScopeDialogProps {
  open: boolean
  saving: boolean
  unavailable: string | null
  workspaces: { value: string; label: string }[]
  workspaceLoading: boolean
  workspaceError: boolean
  retryWorkspaces: () => void
  draftScope: DraftSourceScope | null
  existingWorkspaceKey: string
  existingScope?: SourceScope
  existingScopeError: boolean
  retryExistingScope: () => void
  onCancel: () => void
  onConfirm: (scope: DraftSourceScope) => void
  onUseOrdinary?: () => void
  onSaveStudies: (studies: StudyBinding[]) => void
}

export function SourceScopeDialog(props: SourceScopeDialogProps) {
  return (
    <Modal title="使用资料" open={props.open} footer={null} onCancel={props.onCancel}
      closable={!props.saving} mask={{ closable: !props.saving }} keyboard={!props.saving} destroyOnHidden>
      {props.unavailable ? (
        <div className="chat-scope-form">
          <p role="status">{props.unavailable}</p>
          {props.onUseOrdinary && <Button onClick={props.onUseOrdinary}>转到普通对话</Button>}
        </div>
      ) : <SourceScopeForm {...props} />}
    </Modal>
  )
}

function DocumentFinder({ onPick, disabled }: { onPick: (item: ChatDocumentChoice) => void; disabled: boolean }) {
  const [input, setInput] = useState('')
  const [term, setTerm] = useState('')
  useEffect(() => {
    const timer = window.setTimeout(() => setTerm(input.trim()), 180)
    return () => window.clearTimeout(timer)
  }, [input])
  const results = useInfiniteQuery({
    queryKey: ['chat-document-search', term],
    queryFn: ({ pageParam }) => chatApi.findDocuments(term, pageParam),
    initialPageParam: undefined as number | undefined,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
    retry: false,
  })
  const choices = results.data?.pages.flatMap((page) => page.items) ?? []
  const pending = input.trim() !== term || results.isPending
  return <div className="chat-scope-field">
    <span>按资料名称查找</span>
    <Select aria-label="查找可用资料" placeholder="搜索我的资料和可用的团队资料" disabled={disabled}
      showSearch={{ filterOption: false, onSearch: text => setInput(text.slice(0, 128)) }}
      value={undefined} loading={pending}
      options={pending || results.isError ? [] : choices.map((item) => ({
        value: item.id, label: `${item.name} · ${item.workspace_name} · ${item.source === 'mine' ? '我的资料' : '团队资料'}`,
      }))}
      notFoundContent={pending ? '正在查找…' : results.isError ? '资料暂时无法读取' : '没有匹配的可用资料'}
      onSelect={(id) => { const hit = choices.find((item) => item.id === id); if (hit) onPick(hit) }} />
    {results.isError && <Button size="small" onClick={() => { void results.refetch() }}>重新查找</Button>}
    {results.hasNextPage && <Button size="small" loading={results.isFetchingNextPage}
      onClick={() => { void results.fetchNextPage() }}>更多匹配资料</Button>}
  </div>
}

function SourceScopeForm({
  open, saving, workspaces, workspaceLoading, workspaceError, retryWorkspaces, draftScope,
  existingWorkspaceKey, existingScope, existingScopeError, retryExistingScope,
  onCancel, onConfirm, onUseOrdinary, onSaveStudies,
}: SourceScopeDialogProps) {
  const [workspaceKey, setWorkspaceKey] = useState(draftScope?.workspaceKey ?? existingWorkspaceKey)
  const [editedDocumentIds, setEditedDocumentIds] = useState<number[] | null>(null)
  const [foundDocument, setFoundDocument] = useState<ChatDocumentChoice | null>(null)
  const usesExistingScope = Boolean(workspaceKey && workspaceKey === existingWorkspaceKey)
  const documents = useInfiniteQuery({
    queryKey: ['chat-scope-documents', workspaceKey],
    queryFn: ({ pageParam }) => knowledgeApi.listDocuments({ workspace_key: workspaceKey, cursor: pageParam || undefined }),
    initialPageParam: '',
    getNextPageParam: (page) => page.has_more ? page.next_cursor ?? undefined : undefined,
    enabled: open && Boolean(workspaceKey) && !usesExistingScope,
    staleTime: 0,
    retry: false,
  })
  const options = usesExistingScope
    ? (existingScope?.available ?? []).map((item) => ({ value: item.id, label: `${item.label} · ${item.preview}` }))
    : (documents.data?.pages ?? []).flatMap((page) => page.items).filter((item) => isDocumentReady(item.status))
      .map((item) => ({ value: item.id, label: item.filename || `资料 #${item.id}` }))
  if (foundDocument && !options.some((option) => option.value === foundDocument.id)) {
    options.push({ value: foundDocument.id, label: foundDocument.name })
  }
  const initialDocumentIds = usesExistingScope
    ? existingScope?.invalid ? [] : existingScope?.selected_document_ids ?? []
    : draftScope?.workspaceKey === workspaceKey ? draftScope.documentIds : []
  const selectedDocumentIds = editedDocumentIds ?? initialDocumentIds
  const scopeError = usesExistingScope ? existingScopeError : documents.isError
  const scopeLoading = usesExistingScope ? !existingScope && !existingScopeError : documents.isPending
  const validWorkspace = workspaces.some((workspace) => workspace.value === workspaceKey)
  const canConfirm = validWorkspace && !workspaceError && !scopeLoading && !scopeError && !saving

  return (
    <div className="chat-scope-form">
      {open && <DocumentFinder disabled={saving} onPick={(item) => {
        setFoundDocument(item)
        setWorkspaceKey(item.workspace_key)
        setEditedDocumentIds([item.id])
      }} />}
      <div className="chat-scope-field">
        <span>{workspaceKey ? '研究课题' : '或按课题选择'}</span>
        <Select aria-label="研究课题" allowClear placeholder="选择课题" options={workspaces} virtual={false}
          value={workspaceKey || undefined} loading={workspaceLoading} disabled={saving}
          onChange={(key?: string) => { setWorkspaceKey(key ?? ''); setEditedDocumentIds(null); setFoundDocument(null) }} />
      </div>
      {workspaceError && <div className="chat-scope-actions">
        <span role="status">暂时无法读取可用课题。</span>
        <Button size="small" onClick={retryWorkspaces}>重新读取课题</Button>
      </div>}
      {!workspaceLoading && !workspaceError && workspaces.length === 0 &&
        <p role="status">当前没有可用课题。你仍可以使用普通聊天。</p>}
      {workspaceKey && <div className="chat-scope-field">
        <span>资料范围</span>
        <Select aria-label="选择资料" mode="multiple" allowClear maxCount={10} maxTagCount={2}
          placement="topLeft" listHeight={176} placeholder="课题内全部可用资料"
          optionFilterProp="label" options={options} value={selectedDocumentIds}
          loading={scopeLoading} disabled={!validWorkspace || scopeLoading || scopeError || saving} onChange={setEditedDocumentIds} />
        {usesExistingScope && existingScope?.invalid && <span role="status">先前选择已失效，请重新确认可用范围。</span>}
        {scopeError && <div className="chat-scope-actions">
          <span role="status">暂时无法读取资料。</span>
          <Button size="small" onClick={() => { if (usesExistingScope) retryExistingScope(); else void documents.refetch() }}>重新读取资料</Button>
        </div>}
        {!usesExistingScope && documents.hasNextPage &&
          <Button size="small" onClick={() => { void documents.fetchNextPage() }} loading={documents.isFetchingNextPage}>加载更多资料</Button>}
      </div>}
      <div className="chat-scope-actions">
        {onUseOrdinary && <Button onClick={onUseOrdinary} disabled={saving}>转到普通对话</Button>}
        <Button onClick={onCancel} disabled={saving}>取消</Button>
        <Button type="primary" disabled={!canConfirm} loading={saving}
          onClick={() => onConfirm({ workspaceKey, documentIds: selectedDocumentIds })}>确认使用资料</Button>
      </div>
      {usesExistingScope && existingScope && !existingScope.invalid && editedDocumentIds === null &&
        existingScope.selected_document_ids.length > 0 &&
        <StudyBindings key={existingScope.revision} scope={existingScope} disabled={saving} onConfirm={onSaveStudies} />}
    </div>
  )
}
