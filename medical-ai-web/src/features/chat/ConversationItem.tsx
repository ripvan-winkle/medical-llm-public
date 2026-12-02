import { Checkbox, Tooltip } from 'antd'
import type { Conversation } from '@/shared/api/types'
import { ChatSessionMenu } from './ChatSessionMenu'

interface ConversationItemProps {
  conversation: Conversation
  isActive: boolean
  onSelect: (id: number) => void
  onArchive: (conversation: Conversation) => Promise<void>
  onDelete: (conversation: Conversation) => void
  onRename: (conversation: Conversation) => void
  checked: boolean
  showCheckbox: boolean
  onToggleChecked: (conversationId: number, checked: boolean) => void
}

export function ConversationItem({
  conversation,
  isActive,
  onSelect,
  onArchive,
  onDelete,
  onRename,
  checked,
  showCheckbox,
  onToggleChecked,
}: ConversationItemProps) {
  return (
    <div className={`chat-session-item ${isActive ? 'active' : ''}`}>
      {showCheckbox ? (
        <Checkbox checked={checked} onChange={(event) => onToggleChecked(conversation.id, event.target.checked)} />
      ) : null}
      <button className="chat-session-main" onClick={() => onSelect(conversation.id)} type="button">
        <span className="chat-session-copy">
          <Tooltip title={conversation.title || '未命名会话'}>
            <span className="chat-session-title">{conversation.title || '未命名会话'}</span>
          </Tooltip>
        </span>
      </button>
      <ChatSessionMenu conversation={conversation} onArchive={onArchive} onDelete={onDelete} onRename={onRename} />
    </div>
  )
}
