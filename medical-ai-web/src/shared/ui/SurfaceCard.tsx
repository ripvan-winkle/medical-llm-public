import type { CSSProperties, ReactNode } from 'react'
import clsx from 'clsx'

interface SurfaceCardProps {
  /** 卡片标题 */
  title?: ReactNode
  /** 标题前的图标芯片 */
  icon?: ReactNode
  /** 标题下方的辅助说明 */
  description?: ReactNode
  /** 标题行右侧的操作区（按钮、标签等） */
  extra?: ReactNode
  children?: ReactNode
  className?: string
  /** 根节点样式透传（如控制高度、grid 占位） */
  style?: CSSProperties
  /** 内容区样式透传 */
  bodyStyle?: CSSProperties
}

const rootStyle: CSSProperties = {
  background: 'var(--color-bg)',
  border: '1px solid var(--color-border)',
  borderRadius: 'var(--radius-lg)',
  boxShadow: 'var(--shadow-card)',
  overflow: 'hidden',
}

const headStyle: CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  gap: 'var(--space-4)',
  padding: 'var(--space-4) var(--space-5)',
  background: 'var(--color-bg-subtle)',
  borderBottom: '1px solid var(--color-border)',
}

const headTitleWrapStyle: CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: 'var(--space-3)',
  minWidth: 0,
}

const iconChipStyle: CSSProperties = {
  display: 'grid',
  placeItems: 'center',
  width: '30px',
  height: '30px',
  flex: '0 0 auto',
  color: 'var(--color-primary)',
  background: 'var(--color-primary-soft)',
  borderRadius: 'var(--radius-md)',
}

const titleTextStyle: CSSProperties = {
  color: 'var(--color-text)',
  fontFamily: 'var(--font-display)',
  fontSize: '15px',
  fontWeight: 600,
  lineHeight: 1.4,
}

const descStyle: CSSProperties = {
  marginTop: 'var(--space-1)',
  color: 'var(--color-text-muted)',
  fontSize: '13px',
  lineHeight: 1.5,
}

const bodyBaseStyle: CSSProperties = {
  padding: 'var(--space-5)',
}

/**
 * 统一卡片容器：细边框 + 白 surface + 弱阴影，全部基于 tokens。
 * 可复用于 Dashboard、知识库、RAG Chat、评估页的任意信息分块。
 */
export function SurfaceCard({
  title,
  icon,
  description,
  extra,
  children,
  className,
  style,
  bodyStyle,
}: SurfaceCardProps) {
  const hasHeader = title != null || extra != null
  const mergedRootStyle = { ...rootStyle, ...style }
  const contentWrapStyle: CSSProperties = { minWidth: 0 }
  const extraWrapStyle: CSSProperties = { flex: '0 0 auto' }
  const mergedBodyStyle = { ...bodyBaseStyle, ...bodyStyle }
  return (
    <section className={clsx('surface-card', className)} style={mergedRootStyle}>
      {hasHeader ? (
        <header style={headStyle}>
          <div style={headTitleWrapStyle}>
            {icon != null ? <span style={iconChipStyle}>{icon}</span> : null}
            <div style={contentWrapStyle}>
              {title != null ? <div style={titleTextStyle}>{title}</div> : null}
              {description != null ? <div style={descStyle}>{description}</div> : null}
            </div>
          </div>
          {extra != null ? <div style={extraWrapStyle}>{extra}</div> : null}
        </header>
      ) : null}
      {children != null ? <div style={mergedBodyStyle}>{children}</div> : null}
    </section>
  )
}
