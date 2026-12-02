import type { CSSProperties, ReactNode } from 'react'
import clsx from 'clsx'

interface EmptyStateProps {
  /** 顶部图标（如 lucide 图标） */
  icon?: ReactNode
  /** 主标题 */
  title: ReactNode
  /** 辅助说明 */
  description?: ReactNode
  /** 操作区（按钮、链接等） */
  action?: ReactNode
  className?: string
  style?: CSSProperties
}

const rootStyle: CSSProperties = {
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  justifyContent: 'center',
  gap: 'var(--space-2)',
  padding: 'var(--space-8) var(--space-5)',
  textAlign: 'center',
}

const iconStyle: CSSProperties = {
  display: 'grid',
  placeItems: 'center',
  marginBottom: 'var(--space-1)',
  color: 'var(--color-slate-400)',
}

const titleStyle: CSSProperties = {
  color: 'var(--color-text)',
  fontFamily: 'var(--font-display)',
  fontSize: '15px',
  fontWeight: 600,
  lineHeight: 1.4,
}

const descStyle: CSSProperties = {
  maxWidth: '360px',
  color: 'var(--color-text-muted)',
  fontSize: '13px',
  lineHeight: 1.5,
}

const actionStyle: CSSProperties = {
  marginTop: 'var(--space-3)',
}

/**
 * 空状态占位：统一空文档、空会话、空评估结果等场景。
 * 可复用于 Dashboard、知识库、RAG Chat、评估页。
 */
export function EmptyState({ icon, title, description, action, className, style }: EmptyStateProps) {
  const mergedRootStyle = { ...rootStyle, ...style }
  return (
    <div className={clsx('empty-state', className)} style={mergedRootStyle}>
      {icon != null ? <div style={iconStyle}>{icon}</div> : null}
      <div style={titleStyle}>{title}</div>
      {description != null ? <div style={descStyle}>{description}</div> : null}
      {action != null ? <div style={actionStyle}>{action}</div> : null}
    </div>
  )
}
