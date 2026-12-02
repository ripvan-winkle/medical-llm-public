import { Button, Form, Input, Radio, Select, Space, Tag, Tooltip, Typography, Upload } from 'antd'
import type { FormInstance, UploadProps } from 'antd'
import { CircleHelp, Database, LoaderCircle, Search, SlidersHorizontal, UploadCloud } from 'lucide-react'
import type { Dispatch, SetStateAction } from 'react'
import type { DocumentVisibility, RAGCitation } from '@/shared/api/types'
import { KnowledgeCitationResult } from './KnowledgeCitationResult'

export interface TextFormValues {
  title: string
  content: string
}

interface KnowledgeIngestionLabProps {
  form: FormInstance<TextFormValues>
  workspaceOptions: Array<{ label: string; value: string }>
  workspaceSelection: string
  setWorkspaceSelection: Dispatch<SetStateAction<string>>
  newWorkspaceName: string
  workspaceRequired: boolean
  pdfDraft: File | null
  onUploadDraft: () => void
  setNewWorkspaceName: Dispatch<SetStateAction<string>>
  pdfVisibility: DocumentVisibility
  setPdfVisibility: Dispatch<SetStateAction<DocumentVisibility>>
  uploadProps: UploadProps
  uploadPending: boolean
  canRetryUpload: boolean
  onRetryUpload: () => void
  textVisibility: DocumentVisibility
  setTextVisibility: Dispatch<SetStateAction<DocumentVisibility>>
  onAddText: (values: TextFormValues) => void
  addTextPending: boolean
  canRetryText: boolean
  onRetryText: () => void
  query: string
  setQuery: Dispatch<SetStateAction<string>>
  onSearch: (query: string) => void
  searchPending: boolean
  searchState: 'initial' | 'success' | 'error'
  citations: RAGCitation[]
}

const visibilityOptions = [
  { label: '个人可见', value: 'private' },
  { label: '团队可见', value: 'team' },
]

export function KnowledgeIngestionLab({
  form,
  workspaceOptions,
  workspaceSelection,
  setWorkspaceSelection,
  newWorkspaceName,
  setNewWorkspaceName,
  workspaceRequired,
  pdfDraft,
  onUploadDraft,
  pdfVisibility,
  setPdfVisibility,
  uploadProps,
  uploadPending,
  canRetryUpload,
  onRetryUpload,
  textVisibility,
  setTextVisibility,
  onAddText,
  addTextPending,
  canRetryText,
  onRetryText,
  query,
  setQuery,
  onSearch,
  searchPending,
  searchState,
  citations,
}: KnowledgeIngestionLabProps) {
  const submitSearch = () => {
    const value = query.trim()
    if (value) onSearch(value)
  }

  return (
    <section className="knowledge-lab-grid">
      <div className="knowledge-input-column">
        <div className="knowledge-collection-field">
          <Typography.Text className="knowledge-form-label">所属课题</Typography.Text>
          <Select aria-label="入库课题" placeholder="选择课题" options={[...workspaceOptions, { label: '+ 新建课题', value: '__new__' }]} value={workspaceSelection || undefined} onChange={setWorkspaceSelection} />
          {workspaceSelection === '__new__' ? <Input aria-label="新课题名称" placeholder="输入新课题名称" value={newWorkspaceName} onChange={(event) => setNewWorkspaceName(event.target.value)} /> : null}
          <Typography.Text className="knowledge-form-tip" type="secondary">请选择 PDF 和文本共同保存的课题。</Typography.Text>
          {workspaceRequired && <Typography.Text type="danger" role="alert">请先选择课题或填写新课题名称。已填写的内容会保留。</Typography.Text>}
        </div>
        <div className="knowledge-upload-section">
          <div className="knowledge-card-title">
            <Tag color="blue">PDF 入库</Tag>
            <strong>上传 PDF 文档</strong>
            <Tooltip title="上传 PDF 格式的医学指南、说明书和论文，系统自动解析、切分向量化。"><CircleHelp size={16} /></Tooltip>
          </div>
          <Radio.Group aria-label="PDF 可见范围" className="knowledge-visibility-toggle" optionType="button" buttonStyle="solid" value={pdfVisibility} onChange={(event) => setPdfVisibility(event.target.value)} options={visibilityOptions} />
          <Upload.Dragger className="knowledge-upload-dragger" {...uploadProps}>
            <p className="ant-upload-drag-icon">{uploadPending ? <LoaderCircle className="kb-status-spin" size={28} /> : <UploadCloud size={28} />}</p>
            <p className="ant-upload-hint">{uploadPending ? '上传处理中，请稍候...' : '支持医学指南、说明书和论文，点击或拖拽 PDF 文件到此区域'}</p>
          </Upload.Dragger>
          {pdfDraft && <Space wrap>
            <Typography.Text>已选 PDF · {pdfDraft.name}</Typography.Text>
            <Button size="small" onClick={onUploadDraft} disabled={uploadPending}>上传已选 PDF</Button>
          </Space>}
          {canRetryUpload && <Button size="small" onClick={onRetryUpload} disabled={uploadPending}>重试上次上传</Button>}
        </div>
        <div className="knowledge-editor-section">
          <div className="knowledge-card-title">
            <Tag color="blue">文本入库</Tag>
            <strong>粘贴文本到知识库</strong>
            <Tooltip title="将医学指南、说明书、笔记等文本保存到向量知识库，AI 问答时会检索相关内容。"><CircleHelp size={16} /></Tooltip>
          </div>
          <Form form={form} layout="vertical" onFinish={onAddText}>
            <Form.Item label=""><Radio.Group aria-label="文本可见范围" optionType="button" buttonStyle="solid" value={textVisibility} onChange={(event) => setTextVisibility(event.target.value)} options={visibilityOptions} /></Form.Item>
            <Form.Item label="文献/段落标题" name="title" rules={[{ required: true, message: '请输入标题' }]} required><Input placeholder="例如：高血压急症紧急控制及静脉用药安全性分析" /></Form.Item>
            <Form.Item label="医学文本内容" name="content" rules={[{ required: true, message: '请输入知识内容' }]} required><Input.TextArea rows={4} placeholder="粘贴指南、说明书、院内知识或问答内容" /></Form.Item>
            <div className="knowledge-editor-footer"><span><Database size={15} />自动切片滑动窗: 500 字符 (10% 重叠)</span><Button icon={<Database size={16} />} loading={addTextPending} type="primary" htmlType="submit">保存至向量知识库</Button></div>
            {canRetryText && <Button size="small" onClick={onRetryText} disabled={addTextPending}>重试上次文本入库</Button>}
          </Form>
        </div>
      </div>
      <div className="knowledge-tester-column">
        <div className="knowledge-card-title"><SlidersHorizontal size={18} /><strong>快速验证：测试知识库检索</strong><Tooltip title="输入医学问题后执行一次 RAG 检索，用于快速确认知识库是否能命中相关引用。"><CircleHelp size={16} /></Tooltip></div>
        <Typography.Paragraph>输入医学问题，验证知识库是否能检索到相关内容。</Typography.Paragraph>
        <Space.Compact className="knowledge-searchbar"><Input onChange={(event) => setQuery(event.target.value)} onPressEnter={submitSearch} placeholder="输入问题，验证知识库引用命中情况" value={query} /><Button icon={<Search size={16} />} loading={searchPending} onClick={submitSearch} type="primary">检索</Button></Space.Compact>
        <div className={`knowledge-result-canvas ${citations.length ? 'has-results' : ''}`}>
          {searchState === 'error' ? <div className="knowledge-empty" role="alert"><strong>检索失败</strong><span>暂时无法确认是否有匹配资料，请检查服务后重试。</span></div> : citations.length === 0 ? <div className="knowledge-empty"><Search size={28} /><strong>{searchState === 'success' ? '未找到匹配资料' : '暂无匹配结果'}</strong><span>{searchState === 'success' ? '请尝试其他问题或补充资料。' : '输入医学问题后点击“检索”，验证知识库是否能命中相关内容。'}</span></div> : citations.map((item, index) => <KnowledgeCitationResult item={item} index={index} key={`${item.vector_id ?? index}`} />)}
        </div>
      </div>
    </section>
  )
}
