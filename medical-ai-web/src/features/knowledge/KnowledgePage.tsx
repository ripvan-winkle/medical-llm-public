import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { App, Button, Form, Space, Typography } from 'antd'
import type { UploadProps } from 'antd'
import { RefreshCw, ShieldCheck, UploadCloud } from 'lucide-react'
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { chatApi, knowledgeApi } from '@/shared/api/endpoints'
import { useAuthStore } from '@/features/auth/authStore'
import type { DocumentOperationStatus, DocumentRecord, DocumentVisibility, RAGCitation } from '@/shared/api/types'
import { isDocumentFailed, isDocumentReady } from '@/shared/lib/format'
import { generateId } from '@/shared/lib/id'
import { KnowledgeIngestionLab, type TextFormValues } from './KnowledgeIngestionLab'
import { KnowledgeDocumentManager } from './KnowledgeDocumentManager'
import { WorkspaceManagementDialog } from './WorkspaceManagementDialog'

type PdfAttempt = { file: File; visibility: DocumentVisibility; workspaceKey: string; operationId: string }
type TextAttempt = { values: TextFormValues; visibility: DocumentVisibility; workspaceKey: string; operationId: string }
const PENDING_UPLOAD_KEY = 'medical-ai:pending-document-operation'

export function KnowledgePage() {
  const [form] = Form.useForm<TextFormValues>()
  const [query, setQuery] = useState('')
  const [citations, setCitations] = useState<RAGCitation[]>([])
  const [searchState, setSearchState] = useState<'initial' | 'success' | 'error'>('initial')
  const [highlightId, setHighlightId] = useState<number | null>(null)
  const [textVisibility, setTextVisibility] = useState<DocumentVisibility>('private')
  const [pdfVisibility, setPdfVisibility] = useState<DocumentVisibility>('private')
  const [workspaceSelection, setWorkspaceSelection] = useState('')
  const [workspaceRequired, setWorkspaceRequired] = useState(false)
  const [pdfDraft, setPdfDraft] = useState<File | null>(null)
  const [workspaceManagementOpen, setWorkspaceManagementOpen] = useState(false)
  const [newWorkspaceName, setNewWorkspaceName] = useState('')
  const [visibilityFilter, setVisibilityFilter] = useState<DocumentVisibility | undefined>(undefined)
  const [collectionFilter, setCollectionFilter] = useState('all')
  const [selectedDocumentIds, setSelectedDocumentIds] = useState<number[]>([])
  const [searchText, setSearchText] = useState('')
  const [statusFilter, setStatusFilter] = useState<'all' | 'ready' | 'processing' | 'failed'>('all')
  const [typeFilter, setTypeFilter] = useState<'all' | 'pdf' | 'text'>('all')
  const queryClient = useQueryClient()
  const { message, modal } = App.useApp()
  const currentUser = useAuthStore((state) => state.user)
  const tableRef = useRef<HTMLDivElement | null>(null)
  const uploadRef = useRef<HTMLDivElement | null>(null)
  const prevDocumentIdsRef = useRef<Set<number>>(new Set())
  const startingUploadRef = useRef(false)
  const uploadRecoveryStartedRef = useRef(false)
  const [retryPdf, setRetryPdf] = useState<PdfAttempt | null>(null)
  const [retryText, setRetryText] = useState<TextAttempt | null>(null)
  const [pendingUpload, setPendingUpload] = useState<DocumentOperationStatus | null>(null)
  const [pendingUploadUnknown, setPendingUploadUnknown] = useState(false)

  const documentsQuery = useInfiniteQuery({
    queryKey: ['documents', visibilityFilter],
    queryFn: ({ pageParam }) => knowledgeApi.listDocuments({ visibility: visibilityFilter, cursor: pageParam || undefined }),
    initialPageParam: '',
    getNextPageParam: (page) => page.has_more ? page.next_cursor : undefined,
  })
  const workspacesQuery = useQuery({ queryKey: ['workspaces'], queryFn: () => chatApi.listWorkspaces() })
  const uploadWorkspaceOptions = useMemo(
    () => (workspacesQuery.data ?? []).filter((workspace) => !workspace.is_sample).map((workspace) => ({ label: workspace.display_name, value: workspace.key })),
    [workspacesQuery.data],
  )

  const allDocuments = useMemo(() => documentsQuery.data?.pages.flatMap((page) => page.items) ?? [], [documentsQuery.data])
  const collectionOptions = useMemo(
    () => Array.from(new Set(allDocuments.map((item) => item.collection).filter((value): value is string => Boolean(value))))
      .sort((left, right) => left.localeCompare(right, 'zh-CN'))
      .map((value) => ({ label: value, value })),
    [allDocuments],
  )

  const metrics = useMemo(() => {
    const ready = allDocuments.filter((item) => isDocumentReady(item.status))
    const processing = allDocuments.filter((item) => item.status === 'processing')
    const failed = allDocuments.filter((item) => isDocumentFailed(item.status))
    const chunks = ready.reduce((sum, item) => sum + item.chunk_count, 0)
    return {
      total: allDocuments.length,
      ready: ready.length,
      chunks,
      processing: processing.length,
      failed: failed.length,
    }
  }, [allDocuments])

  const filteredDocuments = useMemo(() => {
    const keyword = searchText.trim().toLowerCase()
    return allDocuments.filter((item) => {
      const name = (item.filename || String(item.meta?.title ?? `文本知识 #${item.id}`)).toLowerCase()
      if (keyword && !name.includes(keyword)) return false
      if (collectionFilter !== 'all' && item.collection !== collectionFilter) return false
      if (typeFilter !== 'all' && item.source_type !== typeFilter) return false
      if (statusFilter === 'ready' && !isDocumentReady(item.status)) return false
      if (statusFilter === 'processing' && item.status !== 'processing') return false
      if (statusFilter === 'failed' && !isDocumentFailed(item.status)) return false
      return true
    })
  }, [allDocuments, collectionFilter, searchText, statusFilter, typeFilter])

  useEffect(() => {
    const documents = allDocuments

    const previousIds = prevDocumentIdsRef.current
    const newDocument = documents.find((item) => !previousIds.has(item.id))
    if (previousIds.size > 0 && newDocument) {
      tableRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
      setHighlightId(newDocument.id)
      window.setTimeout(() => setHighlightId(null), 3000)
    }
    prevDocumentIdsRef.current = new Set(documents.map((item) => item.id))
  }, [allDocuments])

  const workspaceReady = Boolean(workspaceSelection && (workspaceSelection !== '__new__' || newWorkspaceName.trim()))

  async function resolveUploadWorkspace() {
    if (!workspaceReady) throw new Error('请先选择课题或填写新课题名称。')
    if (workspaceSelection !== '__new__') return workspaceSelection
    const displayName = newWorkspaceName.trim()
    const workspace = await chatApi.createWorkspace(displayName)
    setWorkspaceSelection(workspace.key)
    setNewWorkspaceName('')
    await queryClient.invalidateQueries({ queryKey: ['workspaces'] })
    return workspace.key
  }

  function rememberUpload(operationId: string) {
    if (currentUser?.id != null) window.sessionStorage.setItem(PENDING_UPLOAD_KEY, JSON.stringify({ operationId, userId: currentUser.id }))
  }

  const clearUpload = useCallback((operationId?: string) => {
    try {
      const saved = JSON.parse(window.sessionStorage.getItem(PENDING_UPLOAD_KEY) ?? 'null') as { operationId?: string } | null
      if (!operationId || saved?.operationId === operationId) window.sessionStorage.removeItem(PENDING_UPLOAD_KEY)
    } catch { window.sessionStorage.removeItem(PENDING_UPLOAD_KEY) }
    setPendingUpload(null)
    setPendingUploadUnknown(false)
  }, [])

  const checkPendingUpload = useCallback(async () => {
    try {
      const saved = JSON.parse(window.sessionStorage.getItem(PENDING_UPLOAD_KEY) ?? 'null') as { operationId?: string; userId?: number } | null
      if (!saved?.operationId || saved.userId !== currentUser?.id) { clearUpload(); return }
      const status = await knowledgeApi.getOperation(saved.operationId)
      if (status.state === 'complete') {
        clearUpload(saved.operationId)
        await queryClient.invalidateQueries({ queryKey: ['documents'] })
        message.success('上次上传已完成。')
      } else { setPendingUpload(status); setPendingUploadUnknown(false) }
    } catch (error) {
      if ((error as { response?: { status?: number } }).response?.status === 404) {
        setPendingUploadUnknown(true); message.warning('尚无法确认上次上传是否送达，请稍后检查。')
      } else { setPendingUploadUnknown(true); message.warning('暂时无法确认上次上传状态。') }
    }
  }, [clearUpload, currentUser, message, queryClient])

  useEffect(() => {
    if (uploadRecoveryStartedRef.current) return
    uploadRecoveryStartedRef.current = true
    void Promise.resolve().then(checkPendingUpload)
  }, [checkPendingUpload])

  const addTextMutation = useMutation({
    mutationFn: async ({ values, visibility, workspaceKey, operationId }: TextAttempt) =>
      knowledgeApi.addText(
        values.content,
        values.title ? { title: values.title } : undefined,
        visibility,
        workspaceKey,
        operationId,
      ),
    onSuccess: (data, attempt) => {
      setRetryText(null)
      clearUpload(attempt.operationId)
      message.success(data.message)
      form.resetFields()
      queryClient.invalidateQueries({ queryKey: ['documents'] })
      queryClient.invalidateQueries({ queryKey: ['dashboard'] })
    },
    onError: (error, attempt) => {
      setRetryText(attempt)
      message.error(error instanceof Error ? error.message : '文本入库失败')
    },
  })

  const uploadMutation = useMutation({
    mutationFn: async ({ file, visibility, workspaceKey, operationId }: PdfAttempt) => knowledgeApi.uploadPdf(file, visibility, workspaceKey, operationId),
    onSuccess: (data, attempt) => {
      setRetryPdf(null)
      clearUpload(attempt.operationId)
      message.success(data.message)
      queryClient.invalidateQueries({ queryKey: ['documents'] })
      queryClient.invalidateQueries({ queryKey: ['dashboard'] })
    },
    onError: (error, attempt) => {
      setRetryPdf(attempt)
      message.error(error instanceof Error ? error.message : 'PDF 上传失败')
    },
  })

  async function startPdfUpload(file: File) {
    if (startingUploadRef.current || uploadMutation.isPending) return
    if (pendingUploadUnknown || (pendingUpload && (pendingUpload.state !== 'failed' || pendingUpload.source_type !== 'pdf'))) { message.warning('请先处理上次未完成的入库。'); return }
    if (!pendingUpload?.workspace_key && !workspaceReady) {
      setWorkspaceRequired(true)
      setPdfDraft(file)
      return
    }
    startingUploadRef.current = true
    try {
      const workspaceKey = pendingUpload?.workspace_key ?? await resolveUploadWorkspace()
      setPdfDraft(null)
      setRetryPdf(null)
      const attempt = { file, visibility: pendingUpload?.visibility ?? pdfVisibility, workspaceKey, operationId: pendingUpload?.operation_id ?? generateId() }
      rememberUpload(attempt.operationId)
      uploadMutation.mutate(attempt)
    } catch (error) { message.error(error instanceof Error ? error.message : 'PDF 上传失败') }
    finally { startingUploadRef.current = false }
  }

  async function startTextUpload(values: TextFormValues) {
    if (startingUploadRef.current || addTextMutation.isPending) return
    if (pendingUploadUnknown || (pendingUpload && (pendingUpload.state !== 'failed' || pendingUpload.source_type !== 'text'))) { message.warning('请先处理上次未完成的入库。'); return }
    if (!pendingUpload?.workspace_key && !workspaceReady) {
      setWorkspaceRequired(true)
      return
    }
    startingUploadRef.current = true
    try {
      const workspaceKey = pendingUpload?.workspace_key ?? await resolveUploadWorkspace()
      setRetryText(null)
      const attempt = { values, visibility: pendingUpload?.visibility ?? textVisibility, workspaceKey, operationId: pendingUpload?.operation_id ?? generateId() }
      rememberUpload(attempt.operationId)
      addTextMutation.mutate(attempt)
    } catch (error) { message.error(error instanceof Error ? error.message : '文本入库失败') }
    finally { startingUploadRef.current = false }
  }

  const searchMutation = useMutation({
    mutationFn: (content: string) => chatApi.send('rag-chat', { message: content }),
    onSuccess: (data) => {
      setCitations(data.citations)
      setSearchState('success')
      if (!data.used_knowledge_base) {
        message.warning('知识库未命中或检索分数过低')
      }
    },
    onError: (error) => {
      setCitations([])
      setSearchState('error')
      message.error(error instanceof Error ? error.message : '知识库检索失败')
    },
  })

  const deleteMutation = useMutation({
    mutationFn: knowledgeApi.deleteDocument,
    onSuccess: () => {
      message.success('文档已删除')
      setSelectedDocumentIds([])
      queryClient.invalidateQueries({ queryKey: ['documents'] })
      queryClient.invalidateQueries({ queryKey: ['dashboard'] })
    },
    onError: (error) => {
      message.error(error instanceof Error ? error.message : '删除文档失败')
      void queryClient.invalidateQueries({ queryKey: ['documents'] })
    },
  })

  const bulkDeleteMutation = useMutation({
    mutationFn: knowledgeApi.bulkDeleteDocuments,
    onSuccess: (result) => {
      if (result.deleted_count > 0) {
        message.success(`已删除 ${result.deleted_count} 份文档`)
      }
      if (result.rejected_ids.length || result.missing_ids.length || result.failed_ids.length) {
        message.warning('部分文档未删除，请检查权限或稍后重试')
      }
      setSelectedDocumentIds([])
      queryClient.invalidateQueries({ queryKey: ['documents'] })
      queryClient.invalidateQueries({ queryKey: ['dashboard'] })
    },
    onError: (error) => {
      message.error(error instanceof Error ? error.message : '批量删除文档失败')
      void queryClient.invalidateQueries({ queryKey: ['documents'] })
    },
  })

  const updateVisibilityMutation = useMutation({
    mutationFn: ({ id, visibility }: { id: number; visibility: DocumentVisibility }) =>
      knowledgeApi.updateVisibility(id, visibility),
    onSuccess: () => {
      message.success('可见范围已更新')
      queryClient.invalidateQueries({ queryKey: ['documents'] })
    },
    onError: (error) => {
      message.error(error instanceof Error ? error.message : '更新可见范围失败')
      void queryClient.invalidateQueries({ queryKey: ['documents'] })
    },
  })

  const canManageDocument = (record: DocumentRecord) => {
    if (record.status === 'mutation_blocked') return false
    if (!currentUser) return false
    if (record.owner_user_id === currentUser.id) return true
    if (currentUser.role === 'super_admin') return true
    return currentUser.role === 'admin' && record.visibility === 'team' && record.team_value === currentUser.team_value
  }

  const canDeleteDocument = (record: DocumentRecord) => {
    if (record.status === 'mutation_blocked') return false
    if (!currentUser) return false
    if (record.owner_user_id === currentUser.id) return true
    return currentUser.role === 'super_admin'
  }

  const confirmBulkDelete = () => {
    const selectedCount = selectedDocumentIds.length
    if (!selectedCount) return

    modal.confirm({
      title: '批量删除文档',
      content: `确定要删除已选的 ${selectedCount} 份文档？删除后文档及所有切片不可恢复。`,
      okText: '删除',
      cancelText: '取消',
      okButtonProps: { danger: true, loading: bulkDeleteMutation.isPending },
      onOk: () => bulkDeleteMutation.mutateAsync([...selectedDocumentIds]),
    })
  }

  const uploadProps: UploadProps = {
    accept: '.pdf,application/pdf',
    disabled: uploadMutation.isPending,
    maxCount: 1,
    showUploadList: false,
    beforeUpload: (file) => {
      void startPdfUpload(file)
      return false
    },
  }

  return (
    <div className="knowledge-workspace">
      <section className="studio-page-head compact knowledge-head-compact">
        <div>
          <Typography.Title level={2}>医学知识库</Typography.Title>
          <Typography.Paragraph>
            上传、管理和检索医学文档，为 RAG 问答提供可信知识来源。
          </Typography.Paragraph>
        </div>
        <Space wrap>
          {currentUser?.is_active && currentUser.is_guest === false && <Button aria-haspopup="dialog" aria-expanded={workspaceManagementOpen}
            onClick={() => setWorkspaceManagementOpen(true)}>课题管理</Button>}
          <Button
            icon={<UploadCloud size={14} />}
            onClick={() => uploadRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })}
            type="primary"
          >
            上传文档
          </Button>
          <Button
            className="knowledge-refresh-button"
            icon={<RefreshCw size={14} />}
            loading={documentsQuery.isFetching}
            onClick={() => documentsQuery.refetch()}
          >
            刷新
          </Button>
        </Space>
      </section>

      <WorkspaceManagementDialog open={workspaceManagementOpen} onClose={() => setWorkspaceManagementOpen(false)}
        onUnavailable={(workspaceId) => {
          if (workspacesQuery.data?.some((workspace) => workspace.id === workspaceId && workspace.key === workspaceSelection)) {
            setWorkspaceSelection('')
            setNewWorkspaceName('')
          }
        }} />

      {(pendingUpload || pendingUploadUnknown) && <Space wrap><Typography.Text type="warning">{pendingUpload?.state === 'failed' ? (pendingUpload.source_type === 'pdf' ? '上次上传中断，请重新选择同一个 PDF。' : '上次入库中断，请重新填写相同文本。') : '上次入库仍在处理或状态未知，放弃恢复不会取消原请求。'}</Typography.Text><Button size="small" onClick={() => { void checkPendingUpload() }}>检查入库状态</Button><Button size="small" onClick={() => clearUpload()}>放弃恢复</Button></Space>}

      <section ref={uploadRef}>
        <KnowledgeIngestionLab
          form={form}
          workspaceOptions={uploadWorkspaceOptions}
          workspaceSelection={workspaceSelection}
          setWorkspaceSelection={setWorkspaceSelection}
          newWorkspaceName={newWorkspaceName}
          setNewWorkspaceName={setNewWorkspaceName}
          workspaceRequired={workspaceRequired && !workspaceReady}
          pdfDraft={pdfDraft}
          onUploadDraft={() => { if (pdfDraft) void startPdfUpload(pdfDraft) }}
          pdfVisibility={pdfVisibility}
          setPdfVisibility={setPdfVisibility}
          uploadProps={uploadProps}
          uploadPending={uploadMutation.isPending}
          canRetryUpload={Boolean(retryPdf)}
          onRetryUpload={() => retryPdf && uploadMutation.mutate(retryPdf)}
          textVisibility={textVisibility}
          setTextVisibility={setTextVisibility}
          onAddText={(values) => { void startTextUpload(values) }}
          addTextPending={addTextMutation.isPending}
          canRetryText={Boolean(retryText)}
          onRetryText={() => retryText && addTextMutation.mutate(retryText)}
          query={query}
          setQuery={setQuery}
          onSearch={(value) => searchMutation.mutate(value)}
          searchPending={searchMutation.isPending}
          searchState={searchState}
          citations={citations}
        />
      </section>

      <KnowledgeDocumentManager bulkDeletePending={bulkDeleteMutation.isPending} canDeleteDocument={canDeleteDocument} canManageDocument={canManageDocument} collectionFilter={collectionFilter} collectionOptions={collectionOptions} confirmBulkDelete={confirmBulkDelete} deletePending={deleteMutation.isPending} documents={filteredDocuments} hasMore={Boolean(documentsQuery.hasNextPage)} highlightId={highlightId} isLoading={documentsQuery.isLoading} isLoadingMore={documentsQuery.isFetchingNextPage} metrics={metrics} onDelete={(id) => deleteMutation.mutate(id)} onLoadMore={() => documentsQuery.fetchNextPage()} onUpdateVisibility={(id, visibility) => updateVisibilityMutation.mutate({ id, visibility })} selectedDocumentIds={selectedDocumentIds} setCollectionFilter={setCollectionFilter} setSearchText={setSearchText} setSelectedDocumentIds={setSelectedDocumentIds} setStatusFilter={setStatusFilter} setTypeFilter={setTypeFilter} setVisibilityFilter={setVisibilityFilter} statusFilter={statusFilter} tableRef={tableRef} typeFilter={typeFilter} uploadRef={uploadRef} visibilityFilter={visibilityFilter} />

      <div className="knowledge-safety-note">
        <span className="knowledge-safety-note-icon"><ShieldCheck size={16} /></span>
        <p>
          知识库内容仅用于科研和学习辅助，<b>AI 回答不构成诊断、治疗或用药建议</b>。涉及症状、用药或高风险情况请咨询执业医师。
        </p>
      </div>
    </div>
  )
}
