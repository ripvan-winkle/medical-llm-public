import { Button, Dropdown, Input, Popconfirm, Select, Space, Table, Tag, Tooltip, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { CheckCircle2, FileText, LoaderCircle, Pencil, Search, Trash2, UploadCloud, XCircle } from 'lucide-react'
import type { Dispatch, RefObject, SetStateAction } from 'react'
import type { DocumentRecord, DocumentVisibility } from '@/shared/api/types'
import { formatDateTime, formatDocumentStatus, formatDocumentType, formatVisibility, isDocumentFailed, isDocumentReady } from '@/shared/lib/format'
import { EmptyState } from '@/shared/ui/EmptyState'
import { StatusTag } from '@/shared/ui/StatusTag'
import type { StatusType } from '@/shared/ui/StatusTag'
import { SurfaceCard } from '@/shared/ui/SurfaceCard'
import { Toolbar } from '@/shared/ui/Toolbar'

type Metrics = { total: number; ready: number; chunks: number; processing: number; failed: number }
type CollectionOption = { label: string; value: string }

interface KnowledgeDocumentManagerProps {
  collectionOptions: CollectionOption[]
  bulkDeletePending: boolean
  collectionFilter: string
  confirmBulkDelete: () => void
  deletePending: boolean
  documents: DocumentRecord[]
  hasMore: boolean
  highlightId: number | null
  isLoading: boolean
  isLoadingMore: boolean
  onDelete: (id: number) => void
  onLoadMore: () => void
  onUpdateVisibility: (id: number, visibility: DocumentVisibility) => void
  selectedDocumentIds: number[]
  setCollectionFilter: Dispatch<SetStateAction<string>>
  setSearchText: Dispatch<SetStateAction<string>>
  setSelectedDocumentIds: Dispatch<SetStateAction<number[]>>
  setStatusFilter: Dispatch<SetStateAction<'all' | 'ready' | 'processing' | 'failed'>>
  setTypeFilter: Dispatch<SetStateAction<'all' | 'pdf' | 'text'>>
  setVisibilityFilter: Dispatch<SetStateAction<DocumentVisibility | undefined>>
  statusFilter: 'all' | 'ready' | 'processing' | 'failed'
  tableRef: RefObject<HTMLDivElement | null>
  typeFilter: 'all' | 'pdf' | 'text'
  uploadRef: RefObject<HTMLDivElement | null>
  visibilityFilter: DocumentVisibility | undefined
  canDeleteDocument: (record: DocumentRecord) => boolean
  canManageDocument: (record: DocumentRecord) => boolean
  metrics: Metrics
}

function documentStatusType(status?: string | null): StatusType {
  if (isDocumentReady(status)) return 'success'
  if (isDocumentFailed(status)) return 'danger'
  if (status === 'processing') return 'info'
  return 'neutral'
}

export function KnowledgeDocumentManager({
  bulkDeletePending, canDeleteDocument, canManageDocument, collectionFilter, collectionOptions, confirmBulkDelete, deletePending,
  documents, hasMore, highlightId, isLoading, isLoadingMore, metrics, onDelete, onLoadMore, onUpdateVisibility, selectedDocumentIds,
  setCollectionFilter, setSearchText, setSelectedDocumentIds, setStatusFilter, setTypeFilter, setVisibilityFilter,
  statusFilter, tableRef, typeFilter, uploadRef, visibilityFilter,
}: KnowledgeDocumentManagerProps) {
  const columns: ColumnsType<DocumentRecord> = [
    { title: '名称', dataIndex: 'filename', render: (_, record) => record.filename || String(record.meta?.title ?? `文本知识 #${record.id}`) },
    { title: '类型', dataIndex: 'source_type', width: 110, render: (value) => <Tag color={value === 'pdf' ? 'blue' : 'cyan'}>{formatDocumentType(value)}</Tag> },
    { title: '课题/项目', dataIndex: 'collection', width: 160, render: (value: string | null | undefined) => value ? <Tag color="geekblue">{value}</Tag> : <Typography.Text type="secondary">未分组</Typography.Text> },
    {
      title: '状态', dataIndex: 'status', width: 150,
      render: (value, record) => {
        const icon = isDocumentReady(value) ? <CheckCircle2 size={13} /> : isDocumentFailed(value) ? <XCircle size={13} /> : <LoaderCircle className="kb-status-spin" size={13} />
        const suffix = value === 'processing' && record.chunk_count ? ` · ${record.chunk_count} 切片` : ''
        return <StatusTag status={documentStatusType(value)} icon={icon}>{formatDocumentStatus(value)}{suffix}</StatusTag>
      },
    },
    { title: '可见范围', dataIndex: 'visibility', width: 120, render: (value: DocumentVisibility) => <StatusTag status={value === 'team' ? 'info' : 'neutral'}>{formatVisibility(value)}</StatusTag> },
    { title: '切片', dataIndex: 'chunk_count', width: 90 },
    { title: '创建时间', dataIndex: 'created_at', width: 180, render: formatDateTime },
    {
      title: '操作', width: 210,
      render: (_, record) => {
        const manageable = canManageDocument(record)
        const deletable = canDeleteDocument(record)
        return <Space size={8}>
          {manageable ? <Dropdown trigger={['click']} menu={{ items: [{ key: 'private', label: '个人可见' }, { key: 'team', label: '团队可见' }], selectable: true, selectedKeys: [record.visibility], onClick: ({ key }) => onUpdateVisibility(record.id, key as DocumentVisibility) }}><Button size="small" type="text" aria-label="编辑可见范围"><Pencil size={16} /></Button></Dropdown> : null}
          {deletable ? <Popconfirm title="删除后文档及所有切片不可恢复" okText="删除" cancelText="取消" onConfirm={() => onDelete(record.id)}><Button danger size="small" type="text" loading={deletePending} aria-label="删除文档"><Trash2 size={16} /></Button></Popconfirm> : manageable ? <Tooltip title="仅上传者本人或超管可删除文档"><Button danger size="small" type="text" disabled aria-label="删除文档"><Trash2 size={16} /></Button></Tooltip> : <Tooltip title="仅上传者、团队管理员或超管可管理可见范围"><Button size="small" disabled>查看</Button></Tooltip>}
        </Space>
      },
    },
  ]

  return <div className="studio-table-section" ref={tableRef}>
    <SurfaceCard className="knowledge-doc-card" icon={<FileText size={15} />} title="医学知识文档" description={`${metrics.total} 份文档 · ${metrics.ready} 可问答 · ${metrics.chunks.toLocaleString()} 切片${metrics.processing ? ` · ${metrics.processing} 解析中` : ''}${metrics.failed ? ` · ${metrics.failed} 失败` : ''}`} bodyStyle={{ padding: 0 }}>
      <Toolbar className="knowledge-doc-toolbar" left={<>
        <Input allowClear aria-label="按文档名称搜索" className="knowledge-doc-search" onChange={(event) => setSearchText(event.target.value)} placeholder="按文档名称搜索" prefix={<Search size={14} />} />
        <Select aria-label="按文档状态筛选" className="knowledge-doc-filter knowledge-filter-select" value={statusFilter} onChange={setStatusFilter} options={[{ label: '全部状态', value: 'all' }, { label: '可问答', value: 'ready' }, { label: '解析中', value: 'processing' }, { label: '失败', value: 'failed' }]} />
        <Select aria-label="按课题筛选" className="knowledge-doc-filter knowledge-filter-select" value={collectionFilter} onChange={setCollectionFilter} options={[{ label: '全部课题', value: 'all' }, { label: '未分组', value: '' }, ...collectionOptions]} />
        <Select aria-label="按文档类型筛选" className="knowledge-doc-filter knowledge-filter-select" value={typeFilter} onChange={setTypeFilter} options={[{ label: '全部类型', value: 'all' }, { label: 'PDF', value: 'pdf' }, { label: '文本', value: 'text' }]} />
        <Select aria-label="按可见范围筛选" className="knowledge-doc-filter knowledge-filter-select" value={visibilityFilter ?? ''} onChange={(value) => setVisibilityFilter((value || undefined) as DocumentVisibility | undefined)} options={[{ label: '全部可见范围', value: '' }, { label: '个人可见', value: 'private' }, { label: '团队可见', value: 'team' }]} />
      </>} right={<><Typography.Text type="secondary">已选 {selectedDocumentIds.length} 项</Typography.Text><Button danger disabled={!selectedDocumentIds.length} loading={bulkDeletePending} onClick={confirmBulkDelete}>批量删除</Button></>} />
      <Table columns={columns} dataSource={documents} loading={isLoading} locale={{ emptyText: <EmptyState icon={<FileText size={24} />} title="还没有医学知识文档" description="上传 PDF、指南、病例资料或医学文本后，可用于知识库增强问答。" action={<Button icon={<UploadCloud size={14} />} onClick={() => uploadRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })} type="primary">上传文档</Button>} /> }} pagination={{ pageSize: 8 }} rowSelection={{ selectedRowKeys: selectedDocumentIds, onChange: (keys) => setSelectedDocumentIds(keys.map((key) => Number(key))), getCheckboxProps: (record) => ({ disabled: !canDeleteDocument(record), 'aria-label': `选择文档 ${record.filename ?? record.id}` }), getTitleCheckboxProps: () => ({ 'aria-label': '选择全部可删除文档' }) }} rowClassName={(record) => record.id === highlightId ? 'kb-row-highlight' : ''} rowKey="id" scroll={{ x: 1080 }} />
      {hasMore ? <div className="knowledge-load-more"><Button loading={isLoadingMore} onClick={onLoadMore}>加载更多文档</Button></div> : null}
    </SurfaceCard>
  </div>
}
