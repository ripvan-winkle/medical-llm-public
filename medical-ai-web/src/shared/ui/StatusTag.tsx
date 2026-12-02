import type { ReactNode } from 'react'
import { Tag } from 'antd'
import clsx from 'clsx'

/** 语义状态类型，跨页面统一使用 */
export type StatusType = 'success' | 'warning' | 'danger' | 'info' | 'neutral'

interface StatusTagProps {
  status: StatusType
  children: ReactNode
  /** 可选前置图标（如 lucide 图标） */
  icon?: ReactNode
  className?: string
}

/** StatusType → Ant Design Tag color 映射 */
const STATUS_COLOR: Record<StatusType, string> = {
  success: 'success',
  warning: 'warning',
  danger: 'error',
  info: 'processing',
  neutral: 'default',
}

/**
 * 语义状态标签：封装 Ant Design Tag，收敛 success / warning / danger / info / neutral 五种状态。
 * 保留 AntD Tag 全局样式（见 antd.css .ant-tag），纯展示组件。
 */
export function StatusTag({ status, children, icon, className }: StatusTagProps) {
  return (
    <Tag className={clsx('status-tag', className)} color={STATUS_COLOR[status]} icon={icon}>
      {children}
    </Tag>
  )
}
