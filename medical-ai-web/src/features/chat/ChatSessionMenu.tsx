import { Button, Dropdown } from 'antd'
import { Archive, MoreHorizontal, Pencil, RotateCcw, Trash2 } from 'lucide-react'
import type { Conversation } from '@/shared/api/types'

interface ChatSessionMenuProps {
  conversation: Conversation
  onArchive: (conversation: Conversation) => void
  onDelete: (conversation: Conversation) => void
  onRename: (conversation: Conversation) => void
}

export function ChatSessionMenu({ conversation, onArchive, onDelete, onRename }: ChatSessionMenuProps) {
  return (
    <Dropdown
      menu={{
        items: [
          { key: 'rename', icon: <Pencil size={14} />, label: '重命名' },
          {
            key: 'archive',
            icon: conversation.is_archived ? <RotateCcw size={14} /> : <Archive size={14} />,
            label: conversation.is_archived ? '取消归档' : '归档',
          },
          { type: 'divider' },
          { key: 'delete', danger: true, icon: <Trash2 size={14} />, label: '删除' },
        ],
        onClick: ({ domEvent, key }) => {
          domEvent.stopPropagation()
          if (key === 'rename') onRename(conversation)
          if (key === 'archive') onArchive(conversation)
          if (key === 'delete') onDelete(conversation)
        },
      }}
      trigger={['click']}
    >
      <Button
        className="chat-session-menu-button"
        icon={<MoreHorizontal size={15} />}
        onClick={(event) => event.stopPropagation()}
        type="text"
      />
    </Dropdown>
  )
}
