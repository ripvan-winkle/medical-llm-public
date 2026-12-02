import { Button, Drawer, type DrawerProps } from 'antd'
import { useEffect, useRef, type ReactNode } from 'react'

type PaperWorkspaceDrawerProps = {
  children: ReactNode
  className: string
  closeLabel: string
  footer?: DrawerProps['footer']
  open: boolean
  onClose: () => void
  title: DrawerProps['title']
}

export function PaperWorkspaceDrawer({ children, className, closeLabel, footer, open, onClose, title }: PaperWorkspaceDrawerProps) {
  const openerRef = useRef<HTMLElement | null>(null)
  const wasOpenRef = useRef(false)

  useEffect(() => {
    if (open && !wasOpenRef.current && document.activeElement instanceof HTMLElement) openerRef.current = document.activeElement
    wasOpenRef.current = open
  }, [open])

  return <Drawer
    afterOpenChange={(visible) => { if (!visible) requestAnimationFrame(() => openerRef.current?.focus()) }}
    className={`paper-workspace-drawer ${className}`}
    classNames={{ root: 'paper-workspace-drawer-root' }}
    closable={false}
    extra={<Button aria-label={`关闭${closeLabel}`} onClick={onClose}>关闭</Button>}
    footer={footer}
    onClose={onClose}
    open={open}
    title={title}
    width="min(560px, 100vw)"
  >
    {children}
  </Drawer>
}
