import type { CSSProperties, ReactNode } from 'react'
import clsx from 'clsx'

interface ToolbarProps {
  /** 左侧区域：通常放搜索框、筛选器 */
  left?: ReactNode
  /** 右侧区域：通常放操作按钮 */
  right?: ReactNode
  /** 备用：直接传入子节点时等价于 left */
  children?: ReactNode
  className?: string
  style?: CSSProperties
}

const rootStyle: CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  gap: 'var(--space-4)',
  flexWrap: 'wrap',
}

const groupStyle: CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: 'var(--space-2)',
  flexWrap: 'wrap',
  minWidth: 0,
}

/**
 * 页面顶部工具条：左侧筛选/搜索、右侧操作按钮，窄屏自动换行。
 * 可复用于知识库文档筛选、评估页运行控制、Chat 会话操作等。
 */
export function Toolbar({ left, right, children, className, style }: ToolbarProps) {
  const leftContent = left ?? children
  const mergedRootStyle = { ...rootStyle, ...style }
  const rightGroupStyle = { ...groupStyle, justifyContent: 'flex-end' as const }
  return (
    <div className={clsx('toolbar', className)} style={mergedRootStyle}>
      <div style={groupStyle}>{leftContent}</div>
      {right != null ? <div style={rightGroupStyle}>{right}</div> : null}
    </div>
  )
}
