import type { ReactNode } from 'react'

interface KickerProps {
  children: ReactNode
  className?: string
}

export function Kicker({ children, className }: KickerProps) {
  return <div className={`studio-kicker-row${className ? ` ${className}` : ''}`}>{children}</div>
}
