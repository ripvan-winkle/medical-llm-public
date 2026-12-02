import { GuestLoginButton } from '@/features/auth/GuestLoginButton'
import { Button } from 'antd'
import {
  ArrowUpRight,
  BookOpen,
  FileSearch,
  FlaskConical,
  MessageSquareText,
} from 'lucide-react'
import { useNavigate } from 'react-router'
import { useAuthStore } from '@/features/auth/authStore'

const FEATURES = [
  {
    icon: <BookOpen size={18} />,
    title: '医学知识库',
    desc: '上传医学资料，建立可检索、可引用的研究知识库。',
  },
  {
    icon: <FileSearch size={18} />,
    title: '混合检索与重排',
    desc: '围绕当前课题检索资料，让大模型结合相关证据回答。',
  },
  {
    icon: <MessageSquareText size={18} />,
    title: '引用溯源',
    desc: '查看回答引用的资料标题、页码和原文片段。',
  },
  {
    icon: <FlaskConical size={18} />,
    title: '医疗安全边界',
    desc: '高风险问题优先提示急诊分流与专业就医建议。',
  },
]

export function LandingPage() {
  const navigate = useNavigate()
  const token = useAuthStore((state) => state.token)
  const enter = () => navigate(token ? '/home' : '/login')

  return (
    <div className="landing">
      <header className="landing-nav">
        <div className="landing-brand">
          <span className="landing-brand-mark">
            <FlaskConical size={18} />
          </span>
          <div className="landing-brand-text">
            <strong>BioResearch AI</strong>
            <span>医疗科研知识库问答平台</span>
          </div>
        </div>
        <Button type="primary" onClick={enter}>
          {token ? '进入工作台' : '登录'}
          <ArrowUpRight size={15} />
        </Button>
      </header>

      <main className="landing-main">
        <section className="landing-hero">
          <span className="landing-pill">
            AI 驱动的医学知识检索与问答
          </span>
          <h1>
            基于医学文献的可溯源 LLM / RAG 问答
          </h1>
          <p className="landing-lead">
            结合医学知识库、混合检索与重排，为科研学习提供带原文引用的多轮回答。
            AI 回答仅供科研与学习辅助，不构成诊断、治疗或用药建议；诊疗决策请咨询专业医生。
          </p>
          <div className="landing-cta">
            <Button type="primary" size="large" onClick={enter}>
              {token ? '进入工作台' : '登录进入工作台'}
              <ArrowUpRight size={16} />
            </Button>
            {!token ? <GuestLoginButton /> : null}
          </div>
        </section>

        <section className="landing-features" aria-label="平台能力">
          {FEATURES.map((item) => (
            <article key={item.title} className="landing-feature-card">
              <span className="landing-feature-icon">{item.icon}</span>
              <h3>{item.title}</h3>
              <p>{item.desc}</p>
            </article>
          ))}
        </section>

      </main>

      <footer className="landing-footer">
        <div className="landing-footer-inner">
          <span className="landing-copyright">
            © {new Date().getFullYear()} BioResearch AI · AI + 医疗 LLM / RAG 问答平台
          </span>
          <div className="landing-footer-links">
            <a href="https://beian.miit.gov.cn/" target="_blank" rel="noreferrer">
              粤ICP备2026085147号
            </a>
            <span className="landing-footer-sep" aria-hidden>
              ·
            </span>
            <span>
              投诉举报 / 问题反馈：
              <a href="mailto:448300823@qq.com">448300823@qq.com</a>
            </span>
          </div>
        </div>
      </footer>
    </div>
  )
}
