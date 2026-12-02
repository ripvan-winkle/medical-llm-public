import { useState } from 'react'
import { Button, Space, Tag, Typography } from 'antd'
import {
  BarChart3,
  BookOpen,
  ClipboardCheck,
  FileText,
  HeartPulse,
  Layers,
  MessageSquare,
  RefreshCw,
  ShieldAlert,
  UploadCloud,
} from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router'
import { chatApi, knowledgeApi, systemApi } from '@/shared/api/endpoints'
import {
  formatDateTime,
  formatDocumentStatus,
  formatDocumentType,
  formatHealthStatus,
  getDocumentStatusTone,
  isDocumentReady,
} from '@/shared/lib/format'
import { EmptyState } from '@/shared/ui/EmptyState'
import { Kicker } from '@/shared/ui/Kicker'
import { SectionTitle } from '@/shared/ui/SectionTitle'
import { StatusTag } from '@/shared/ui/StatusTag'
import type { StatusType } from '@/shared/ui/StatusTag'
import { SurfaceCard } from '@/shared/ui/SurfaceCard'
import { isAcademicChatMember } from '@/features/chat/ragCapability'
import { useAuthStore } from '@/features/auth/authStore'
import { useFeatures } from '@/features/auth/useFeatures'
import { ragExampleQuestions } from '@/features/chat/chatUtils'
import { DocumentPreviewDrawer } from './DocumentPreviewDrawer'

export function DashboardPage() {
  const [previewDocumentId, setPreviewDocumentId] = useState<number | null>(null)
  const navigate = useNavigate()
  const user = useAuthStore((state) => state.user)
  const { data: features } = useFeatures()
  const teamChatReady = isAcademicChatMember(user) && features?.academic_team_auto_chat_enabled === true
    && features.protected_rag_enabled === true

  const dashboardQuery = useQuery({
    queryKey: ['dashboard'],
    queryFn: async () => {
      const [documents, conversations] = await Promise.all([
        knowledgeApi.listDocuments(),
        chatApi.listConversations(),
      ])
      return { documents: documents.items, conversations }
    },
  })

  const healthQuery = useQuery({
    queryKey: ['dashboard-health'],
    queryFn: () => systemApi.health(false),
    staleTime: 60_000,
  })

  const evaluationQuery = useQuery({ queryKey: ['latest-evaluation'], queryFn: systemApi.latestEvaluation })
  const evaluation = evaluationQuery.data

  const documents = dashboardQuery.data?.documents ?? []
  const conversations = dashboardQuery.data?.conversations ?? []
  const countedDocuments = teamChatReady ? documents.filter((item) => (item.owner_user_id ?? item.user_id) === user?.id) : documents
  const readyDocuments = countedDocuments.filter((item) => isDocumentReady(item.status))
  const chunkCount = readyDocuments.reduce((sum, item) => sum + item.chunk_count, 0)
  const isLoading = dashboardQuery.isLoading

  const health = healthQuery.data
  const healthLabel = healthQuery.isLoading ? '检查中' : formatHealthStatus(health?.status)
  const healthStatus: StatusType = health?.status === 'healthy'
    ? 'success'
    : health?.status === 'degraded'
      ? 'warning'
      : healthQuery.isError
        ? 'danger'
        : 'neutral'

  return (
    <div className="dashboard-workspace">
      <section className="studio-page-head">
        <div>
          <Kicker>
            <Tag color="blue">知识库问答入口</Tag>
            <StatusTag status={healthStatus}>系统{healthLabel}</StatusTag>
          </Kicker>
          <Typography.Title level={2}>医学资料知识库问答</Typography.Title>
          <Typography.Paragraph>
            {teamChatReady ? '点击「开始问答」可直接检索团队共享资料并查看引用。需要自己的资料时，可选择上传。'
              : '上传医学文献、论文或临床资料，通过 AI 进行知识库增强问答，并查看引用来源。'}
          </Typography.Paragraph>
        </div>
        <Space className="quick-start-actions" wrap>
          <Button icon={<BookOpen size={14} />} onClick={() => navigate('/chat')} type="primary">
            开始问答
          </Button>
          <Button icon={<UploadCloud size={14} />} onClick={() => navigate('/knowledge')}>
            上传文档
          </Button>
          <Button
            icon={<RefreshCw size={14} />}
            loading={dashboardQuery.isFetching || healthQuery.isFetching}
            onClick={() => {
              void dashboardQuery.refetch()
              void healthQuery.refetch()
            }}
          >
            刷新文档
          </Button>
        </Space>
      </section>

      <section className="studio-metrics">
        <div className="studio-metric">
          <span>{teamChatReady ? '个人可问答文档' : '可问答文档'}</span>
          <strong>{readyDocuments.length}</strong>
          <em>{countedDocuments.length ? `共 ${countedDocuments.length} 份` : '暂无'}</em>
        </div>
        <div className="studio-metric">
          <span>{teamChatReady ? '个人可检索切片' : '可检索切片'}</span>
          <strong>{chunkCount.toLocaleString()}</strong>
          <em>{chunkCount ? '知识库就绪' : teamChatReady ? '暂无个人切片' : '待入库'}</em>
        </div>
        <div className="studio-metric">
          <span>最近问答</span>
          <strong>{conversations.length}</strong>
          <em>{conversations.length ? '可继续追问' : '暂无'}</em>
        </div>
      </section>

      <div className="dashboard-primary">
        <section className="dashboard-block dashboard-grid dashboard-grid-single">
          <div className="quick-start-card">
            <SectionTitle icon={<BookOpen size={17} />} title={teamChatReady ? '使用团队资料开始问答' : '三步开始知识库问答'} />
            <div className="quick-start-steps">
              {teamChatReady ? (
                <article><strong>直接提问</strong><span>自动模式检索团队资料。上传个人资料可选，也可以在输入区切换到普通聊天。</span></article>
              ) : (
                <>
                  <article><strong>1. 上传医学资料</strong><span>在知识库页面上传 PDF 或粘贴医学文本。</span></article>
                  <article><strong>2. 等待处理完成</strong><span>系统自动切片和向量化，状态变为“可问答”。</span></article>
                  <article><strong>3. 开始资料问答</strong><span>在聊天输入区选择「使用资料」，确认课题和范围后提问。</span></article>
                </>
              )}
            </div>
            <div className="quick-start-examples">
              {ragExampleQuestions.slice(0, 4).map((question) => (
                <button
                  className="dashboard-link-btn"
                  key={question}
                  onClick={() => navigate(`/chat?q=${encodeURIComponent(question)}`)}
                  type="button"
                >
                  {question}
                </button>
              ))}
            </div>

          </div>
        </section>

        <section className="dashboard-block">
          <SectionTitle icon={<FileText size={17} />} title="最近知识库文档" />
          <div className={`studio-list-panel${!isLoading && !documents.length ? ' studio-list-panel-empty' : ''}`}>
            {isLoading ? (
              <div className="dashboard-activity-hint">正在加载知识库...</div>
            ) : documents.length ? (
              documents.slice(0, 6).map((item) => (
                <button className="studio-doc-row" key={item.id} onClick={() => setPreviewDocumentId(item.id)} type="button">
                  <div className="studio-doc-main">
                    <span className="studio-doc-icon"><Layers size={16} /></span>
                    <div>
                      <strong>{item.filename || String(item.meta?.title ?? `文本知识 #${item.id}`)}</strong>
                      <small>{formatDocumentType(item.source_type)} · {item.chunk_count} 切片块</small>
                    </div>
                  </div>
                  <span>{formatDateTime(item.created_at)}</span>
                  <Tag color={getDocumentStatusTone(item.status)}>{formatDocumentStatus(item.status)}</Tag>
                </button>
              ))
            ) : (
              <EmptyState
                icon={<FileText size={22} />}
                title="还没有知识库文档"
                description="上传 PDF 或粘贴医学文本后，即可用于知识库增强问答。"
                action={(
                  <Button icon={<UploadCloud size={14} />} onClick={() => navigate('/knowledge')} type="primary">
                    上传文档
                  </Button>
                )}
              />
            )}
          </div>
        </section>

        <div className="dashboard-activity-grid two">
          <section className="dashboard-block">
            <SectionTitle icon={<MessageSquare size={17} />} title="最近问答" />
            <SurfaceCard bodyStyle={{ padding: 0 }}>
              {isLoading ? (
                <div className="dashboard-activity-hint">正在加载...</div>
              ) : conversations.length ? (
                <div className="dashboard-activity-list-wrap">
                  <ul className="dashboard-activity-list">
                    {conversations.slice(0, 5).map((item) => (
                      <li key={item.id}>
                        <button onClick={() => navigate('/chat')} type="button">
                          <span className="dashboard-activity-icon"><MessageSquare size={15} /></span>
                          <span className="dashboard-activity-main">
                            <strong>{item.title || `会话 #${item.id}`}</strong>
                            <small>{formatDateTime(item.updated_at)}</small>
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : (
                <EmptyState icon={<MessageSquare size={22} />} title="还没有问答记录" description="开始一次知识库问答后会显示在这里。" />
              )}
            </SurfaceCard>
          </section>

          <section className="dashboard-block">
            <SectionTitle icon={<BarChart3 size={17} />} title="最近评估" />
            <SurfaceCard bodyStyle={{ padding: 0 }}>
              {evaluation ? <div className="dashboard-evaluation-summary">
                <Typography.Text strong>离线评估 · {formatDateTime(evaluation.evaluated_at)}</Typography.Text>
                <p>数据集：{evaluation.dataset} · 样本数：{evaluation.sample_count}</p>
                <p>语料：{evaluation.corpus}</p><p>模型：{evaluation.model}</p><p>配置：{evaluation.configuration}</p>
                <ul>{Object.entries(evaluation.metrics).map(([name, value]) => <li key={name}>{name}：{value}</li>)}</ul>
                <Typography.Text type="secondary">来源：{evaluation.source}</Typography.Text>
              </div> : <EmptyState
                icon={<ClipboardCheck size={22} />}
                title="暂无评估数据"
                description={evaluationQuery.isError ? '评估摘要读取失败，请稍后重试。' : '仅展示来源可核验的离线评估摘要。'}
              /> }
            </SurfaceCard>
          </section>
        </div>

        <section className="dashboard-block">
          <div className="dashboard-safety">
            <span className="dashboard-safety-icon"><ShieldAlert size={18} /></span>
            <div className="dashboard-safety-body">
              <div className="dashboard-safety-header">
                <strong>医疗安全提示</strong>
                <span className="dashboard-safety-tags">
                  <StatusTag status="warning" icon={<HeartPulse size={12} />}>高风险需就医</StatusTag>
                  <StatusTag status="info">结果仅供科研辅助</StatusTag>
                </span>
              </div>
              <p>
                本平台的 AI 回答仅供科研与学习辅助，<b>不构成诊断、治疗或用药建议</b>。涉及症状、用药或高风险情况，请及时咨询执业医师或前往正规医疗机构就诊。
              </p>
            </div>
          </div>
        </section>
      </div>

      <DocumentPreviewDrawer
        documentId={previewDocumentId}
        open={previewDocumentId !== null}
        onClose={() => setPreviewDocumentId(null)}
      />
    </div>
  )
}
