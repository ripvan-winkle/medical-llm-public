import { GuestLoginButton } from '@/features/auth/GuestLoginButton'
import { App, Button, Form, Input, Typography } from 'antd'
import { ArrowUpRight, FlaskConical, Lock, Sparkles, UserRound } from 'lucide-react'
import { useMutation } from '@tanstack/react-query'
import { Navigate, useLocation, useNavigate } from 'react-router'
import { authApi } from '@/shared/api/endpoints'
import { useAuthStore } from './authStore'

interface FormValues {
  username: string
  password: string
}

export function LoginPage() {
  const token = useAuthStore((state) => state.token)
  const setSession = useAuthStore((state) => state.setSession)
  const navigate = useNavigate()
  const location = useLocation()
  const { message } = App.useApp()

  const mutation = useMutation({
    mutationFn: (values: FormValues) => authApi.login(values),
    onSuccess: (data) => {
      setSession(data.access_token, data.user)
      message.success('登录成功')
      const fromLocation = (location.state as { from?: { pathname: string; search?: string } } | null)?.from
      const from = fromLocation ? `${fromLocation.pathname}${fromLocation.search ?? ''}` : '/home'
      navigate(from, { replace: true })
    },
    onError: (error) => {
      const detail = error instanceof Error ? error.message : '认证失败'
      message.error(detail)
    },
  })

  if (token) return <Navigate to="/home" replace />

  return (
    <main className="auth-page auth-page-zip">
      <section className="auth-hero">
        <svg
          className="rag-flow"
          viewBox="0 0 500 520"
          preserveAspectRatio="xMidYMid meet"
          aria-hidden="true"
          focusable="false"
        >
          {/* 文献整理流：资料归集、分类、检索与归档。 */}
          <path className="rag-flow-link" d="M70,95 L200,180" />
          <path className="rag-flow-link" d="M70,180 L200,180" />
          <path className="rag-flow-link" d="M70,265 L200,180" />
          <path className="rag-flow-link" d="M200,180 L315,180" />
          <path className="rag-flow-link" d="M315,180 L405,110" />
          <path className="rag-flow-link" d="M315,180 L405,250" />
          <path className="rag-flow-link" d="M405,110 L300,385" />
          <path className="rag-flow-link" d="M405,250 L300,385" />

          {/* 多篇文献汇入个人资料目录。 */}
          <circle className="rag-node-src" cx="70" cy="95" r="6" />
          <circle className="rag-node-dot" cx="70" cy="95" r="2.2" />
          <circle className="rag-node-src" cx="70" cy="180" r="6" />
          <circle className="rag-node-dot" cx="70" cy="180" r="2.2" />
          <circle className="rag-node-src" cx="70" cy="265" r="6" />
          <circle className="rag-node-dot" cx="70" cy="265" r="2.2" />
          <text className="rag-flow-label" x="70" y="62" textAnchor="middle">DOCUMENT</text>

          <g className="rag-flow-node">
            <circle className="rag-node-halo" cx="200" cy="180" r="17" />
            <circle className="rag-node-ring" cx="200" cy="180" r="10" />
            <circle className="rag-node-core" cx="200" cy="180" r="3.2" />
            <text className="rag-flow-label" x="200" y="210" textAnchor="middle">EMBEDDING</text>
          </g>
          <g className="rag-flow-node">
            <circle className="rag-node-halo" cx="315" cy="180" r="17" />
            <circle className="rag-node-ring" cx="315" cy="180" r="10" />
            <circle className="rag-node-core" cx="315" cy="180" r="3.2" />
            <text className="rag-flow-label" x="315" y="210" textAnchor="middle">RETRIEVAL</text>
          </g>
          <g className="rag-flow-node">
            <circle className="rag-node-halo" cx="405" cy="110" r="17" />
            <circle className="rag-node-ring" cx="405" cy="110" r="10" />
            <circle className="rag-node-core" cx="405" cy="110" r="3.2" />
            <text className="rag-flow-label" x="432" y="180" textAnchor="start">RERANK</text>
          </g>
          <g className="rag-flow-node">
            <circle className="rag-node-halo" cx="405" cy="250" r="17" />
            <circle className="rag-node-ring" cx="405" cy="250" r="10" />
            <circle className="rag-node-core" cx="405" cy="250" r="3.2" />
            <text className="rag-flow-label" x="405" y="280" textAnchor="middle">CITATION</text>
          </g>
          <g className="rag-flow-node">
            <circle className="rag-node-halo" cx="300" cy="385" r="17" />
            <circle className="rag-node-ring" cx="300" cy="385" r="10" />
            <circle className="rag-node-core" cx="300" cy="385" r="3.2" />
            <text className="rag-flow-label" x="300" y="415" textAnchor="middle">ANSWER</text>
          </g>
        </svg>

        <div className="auth-brand">
          <span className="auth-brand-mark">
            <FlaskConical size={18} />
          </span>
          <div>
            <Typography.Text strong>BioResearch AI</Typography.Text>
            <Typography.Text type="secondary">AI + 医疗 LLM / RAG 问答平台</Typography.Text>
          </div>
        </div>

        <div className="auth-copy">
          <span className="auth-version-pill">
            <Sparkles size={13} />
            Medical LLM · RAG
          </span>
          <h1>登录医疗 AI 问答工作台</h1>
          <Typography.Paragraph>
            结合大语言模型与医学知识库，开展可追溯的科研问答。AI 回答仅供科研与学习辅助，不构成诊断、治疗或用药建议；诊疗决策请咨询专业医生。
          </Typography.Paragraph>
        </div>

        <div className="auth-status-grid">
          <div className="auth-status-chip">
            <span className="auth-status-dot" />
            <div>
              <em>MEMBER ACCESS</em>
              <strong>成员访问已启用</strong>
            </div>
          </div>
          <div className="auth-status-chip">
            <span className="auth-status-dot" />
            <div>
              <em>LARGE LANGUAGE MODEL</em>
              <strong>LLM 问答</strong>
            </div>
          </div>
          <div className="auth-status-chip">
            <span className="auth-status-dot blue" />
            <div>
              <em>RETRIEVAL AUGMENTED</em>
              <strong>RAG 检索增强</strong>
            </div>
          </div>
        </div>
      </section>

      <section className="auth-panel">
        <div className="auth-card">
          <Typography.Title level={2}>登录系统</Typography.Title>
          <Typography.Paragraph className="auth-card-subtitle">使用成员账号登录，或从公开示例知识库开始游客体验</Typography.Paragraph>

          <Form layout="vertical" onFinish={(values) => mutation.mutate(values)} requiredMark={false}>
            <Form.Item
              label="用户名"
              name="username"
              rules={[{ required: true, message: '请输入用户名' }, { min: 3, message: '至少 3 个字符' }]}
            >
              <Input autoComplete="username" prefix={<UserRound size={16} />} size="large" placeholder="请输入您的用户名" />
            </Form.Item>
            <Form.Item
              label={
                <span className="auth-password-label">
                  <span>密码</span>
                  <button className="auth-forgot-button" type="button">忘记密码?</button>
                </span>
              }
              name="password"
              rules={[{ required: true, message: '请输入密码' }, { min: 6, message: '至少 6 个字符' }]}
            >
              <Input.Password
                autoComplete="current-password"
                prefix={<Lock size={16} />}
                size="large"
                placeholder="请输入密码"
              />
            </Form.Item>
            <Button block className="auth-submit" htmlType="submit" loading={mutation.isPending} size="large" type="primary">
              <span>进入问答工作台</span>
              <ArrowUpRight size={16} />
            </Button>
          </Form>
          <GuestLoginButton />
        </div>
      </section>

      <footer className="auth-icp-footer">
        <a href="https://beian.miit.gov.cn/" target="_blank" rel="noreferrer">
          粤ICP备2026085147号
        </a>
        <span className="auth-footer-sep" aria-hidden>·</span>
        <span className="auth-footer-contact">
          投诉举报 / 问题反馈：
          <a href="mailto:448300823@qq.com">448300823@qq.com</a>
        </span>
      </footer>
    </main>
  )
}
