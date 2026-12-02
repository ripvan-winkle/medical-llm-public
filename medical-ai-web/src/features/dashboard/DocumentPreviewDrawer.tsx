import { Button, Drawer, Skeleton, Space, Tag, Typography } from 'antd'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router'
import { knowledgeApi } from '@/shared/api/endpoints'
import { formatDateTime, formatDocumentType, formatVisibility } from '@/shared/lib/format'

interface DocumentPreviewDrawerProps {
  documentId: number | null
  open: boolean
  onClose: () => void
}

export function DocumentPreviewDrawer({ documentId, open, onClose }: DocumentPreviewDrawerProps) {
  const navigate = useNavigate()
  const documentQuery = useQuery({
    enabled: open && Boolean(documentId),
    queryKey: ['document-preview', documentId],
    queryFn: () => knowledgeApi.getDocument(documentId as number),
  })
  const document = documentQuery.data
  const title = document?.filename || String(document?.meta?.title ?? (document ? `文本知识 #${document.id}` : '文档预览'))

  return (
    <Drawer
      title={title}
      open={open}
      onClose={onClose}
      size="large"
      footer={
        <Button
          type="primary"
          disabled={!document}
          onClick={() => {
            if (!document) return
            onClose()
            navigate(`/knowledge?doc=${document.id}`)
          }}
        >
          在知识库中查看
        </Button>
      }
    >
      {documentQuery.isLoading ? (
        <Skeleton active paragraph={{ rows: 8 }} />
      ) : document ? (
        <div className="document-preview-drawer">
          <Space wrap size={8}>
            <Tag color={document.source_type === 'pdf' ? 'blue' : 'cyan'}>{formatDocumentType(document.source_type)}</Tag>
            <Tag color={document.visibility === 'team' ? 'green' : 'blue'}>{formatVisibility(document.visibility)}</Tag>
            <Typography.Text type="secondary">{formatDateTime(document.created_at)}</Typography.Text>
          </Space>
          <Typography.Paragraph className="document-preview-content">
            {document.content_preview?.trim() || '暂无预览内容'}
          </Typography.Paragraph>
        </div>
      ) : (
        <Typography.Text type="secondary">暂无预览内容</Typography.Text>
      )}
    </Drawer>
  )
}
