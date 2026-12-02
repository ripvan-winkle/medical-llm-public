import { useId, useRef, useState } from 'react'
import { Button, Typography } from 'antd'
import { CircleHelp } from 'lucide-react'
import { paperGuidance, type PaperGuidanceKey } from './paperGuidance'

export function PaperHelpTip({ guidanceKey }: { guidanceKey: PaperGuidanceKey }) {
  const item = paperGuidance[guidanceKey]
  const tooltipId = useId()
  const pointerFocus = useRef(false)
  const [open, setOpen] = useState(false)

  return <span className="paper-help" onMouseEnter={() => setOpen(true)} onMouseLeave={() => setOpen(false)} onFocusCapture={() => { if (!pointerFocus.current) setOpen(true) }} onBlurCapture={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false) }}>
    <Button aria-describedby={open ? tooltipId : undefined} aria-expanded={open} aria-label={`了解${item.title}`} className="paper-help-trigger" icon={<CircleHelp size={16} />} onKeyDown={(event) => { if (event.key === 'Escape') setOpen(false) }} onMouseDown={() => { pointerFocus.current = true }} onClick={(event) => { pointerFocus.current = false; setOpen(event.detail === 0 ? true : value => !value) }} size="small" type="text" />
    {open && <span className="paper-help-content" id={tooltipId} role="tooltip"><Typography.Text strong>{item.title}</Typography.Text><Typography.Paragraph>{item.description}</Typography.Paragraph></span>}
  </span>
}
