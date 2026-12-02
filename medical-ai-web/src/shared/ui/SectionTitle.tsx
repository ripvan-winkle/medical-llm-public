import type { ReactNode } from 'react'

interface SectionTitleProps {
  icon?: ReactNode
  title: ReactNode
  action?: ReactNode
  className?: string
}

export function SectionTitle({ icon, title, action, className }: SectionTitleProps) {
  return (
    <div className={`studio-section-title${className ? ` ${className}` : ''}`}>
      <span>
        {icon}
        {title}
      </span>
      {action ?? null}
    </div>
  )
}
