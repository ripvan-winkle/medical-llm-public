import { useMemo, useState } from 'react'
import { Button, Checkbox, Drawer, Dropdown, Input, Modal, Tooltip, Typography } from 'antd'
import {
  Bookmark,
  ChevronDown,
  ChevronUp,
  MessageSquare,
  MoreHorizontal,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
  SquarePen,
  Trash2,
} from 'lucide-react'
import type { Conversation } from '@/shared/api/types'
import { EmptyState } from '@/shared/ui/EmptyState'
import { useIsMobileViewport } from '@/shared/lib/useIsMobileViewport'
import { ConversationItem } from './ConversationItem'
import { RenameModal } from './RenameModal'

type DateGroup = '今天' | '昨天' | '上周' | '更早'

function getDateGroup(dateStr: string): DateGroup {
  const now = new Date()
  const d = new Date(dateStr)
  const todayStart = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  const yesterdayStart = new Date(todayStart.getTime() - 86_400_000)
  const weekStart = new Date(todayStart.getTime() - 7 * 86_400_000)
  if (d >= todayStart) return '今天'
  if (d >= yesterdayStart) return '昨天'
  if (d >= weekStart) return '上周'
  return '更早'
}

function groupByDate(conversations: Conversation[]): { label: DateGroup; items: Conversation[] }[] {
  const ORDER: DateGroup[] = ['今天', '昨天', '上周', '更早']
  const map = new Map<DateGroup, Conversation[]>()
  for (const c of conversations) {
    const g = getDateGroup(c.updated_at || c.created_at)
    if (!map.has(g)) map.set(g, [])
    map.get(g)!.push(c)
  }
  return ORDER.filter((label) => map.has(label)).map((label) => ({
    label,
    items: map.get(label)!,
  }))
}

interface ChatSidebarProps {
  archivedConversations: Conversation[]
  conversationId: number | null
  isLoading: boolean
  conversations: Conversation[]
  isMutating: boolean
  onArchiveConversation: (conversation: Conversation) => Promise<void>
  onBulkDeleteConversations: (conversationIds: number[]) => Promise<void>
  onDeleteConversation: (conversation: Conversation) => Promise<void>
  onRenameConversation: (conversation: Conversation, title: string) => Promise<void>
  onSelectConversation: (id: number) => void
  onStartNewChat: () => void
}

export function ChatSidebar({
  archivedConversations,
  conversationId,
  isLoading,
  conversations,
  isMutating,
  onArchiveConversation,
  onBulkDeleteConversations,
  onDeleteConversation,
  onRenameConversation,
  onSelectConversation,
  onStartNewChat,
}: ChatSidebarProps) {
  const [search, setSearch] = useState('')
  const [renamingConversation, setRenamingConversation] = useState<Conversation | null>(null)
  const [isRenameSaving, setIsRenameSaving] = useState(false)
  const [isBulkMode, setIsBulkMode] = useState(false)
  const [isCollapsed, setIsCollapsed] = useState(true)
  const [isMobileDrawerOpen, setIsMobileDrawerOpen] = useState(false)
  const [isFavoritesExpanded, setIsFavoritesExpanded] = useState(false)
  const [selectedConversationIds, setSelectedConversationIds] = useState<number[]>([])
  const isMobileSidebar = useIsMobileViewport(1024)
  const activeConversations = conversations.filter((conversation) => !conversation.is_archived)
  const filteredConversations = activeConversations.filter((conversation) => conversation.title.includes(search))
  const filteredArchivedConversations = archivedConversations.filter((conversation) => conversation.title.includes(search))
  const groupedConversations = useMemo(() => {
    if (search) return null
    return groupByDate(filteredConversations)
  }, [filteredConversations, search])
  const isConversationGroupSelected = (items: Conversation[]) => (
    items.length > 0 && items.every((conversation) => selectedConversationIds.includes(conversation.id))
  )
  const isConversationGroupPartiallySelected = (items: Conversation[]) => (
    !isConversationGroupSelected(items) && items.some((conversation) => selectedConversationIds.includes(conversation.id))
  )

  const handleRename = async (title: string) => {
    if (!renamingConversation) return
    setIsRenameSaving(true)
    try {
      await onRenameConversation(renamingConversation, title)
      setRenamingConversation(null)
    } finally {
      setIsRenameSaving(false)
    }
  }

  const confirmDelete = (conversation: Conversation) => {
    Modal.confirm({
      title: '删除会话',
      content: '删除后会话及消息不可恢复，确定删除？',
      okButtonProps: { danger: true },
      okText: '删除',
      cancelText: '取消',
      onOk: () => onDeleteConversation(conversation),
    })
  }

  const toggleBulkMode = () => {
    setIsBulkMode((current) => !current)
    setSelectedConversationIds([])
  }

  const enterBulkMode = () => {
    setIsBulkMode(true)
    setSelectedConversationIds([])
    setIsCollapsed(false)
  }

  const toggleConversationChecked = (id: number, checked: boolean) => {
    setSelectedConversationIds((current) => {
      if (checked) return current.includes(id) ? current : [...current, id]
      return current.filter((item) => item !== id)
    })
  }

  const toggleGroupConversations = (items: Conversation[]) => {
    const itemIds = items.map((conversation) => conversation.id)
    setSelectedConversationIds((current) => {
      if (itemIds.every((id) => current.includes(id))) return current.filter((id) => !itemIds.includes(id))
      return [...new Set([...current, ...itemIds])]
    })
  }

  const toggleAllVisibleConversations = () => {
    toggleGroupConversations(filteredConversations)
  }

  const confirmBulkDelete = () => {
    if (!selectedConversationIds.length) return
    Modal.confirm({
      title: '批量删除会话',
      content: `确定删除已选的 ${selectedConversationIds.length} 个会话？删除后会话及消息不可恢复。`,
      okButtonProps: { danger: true },
      okText: '删除',
      cancelText: '取消',
      onOk: async () => {
        await onBulkDeleteConversations(selectedConversationIds)
        setSelectedConversationIds([])
        setIsBulkMode(false)
      },
    })
  }

  const handleSelectConversation = (id: number) => {
    onSelectConversation(id)
    if (isMobileSidebar) setIsMobileDrawerOpen(false)
  }

  const handleStartNewChat = () => {
    onStartNewChat()
    if (isMobileSidebar) setIsMobileDrawerOpen(false)
  }

  const renderConversationItems = (items: Conversation[]) => items.map((conversation) => (
    <ConversationItem
      key={conversation.id}
      conversation={conversation}
      isActive={conversationId === conversation.id}
      onSelect={handleSelectConversation}
      onArchive={onArchiveConversation}
      onDelete={confirmDelete}
      onRename={setRenamingConversation}
      checked={selectedConversationIds.includes(conversation.id)}
      showCheckbox={isBulkMode}
      onToggleChecked={toggleConversationChecked}
    />
  ))

  const favoriteSection = (
    <div className={`chat-favorite-section ${isFavoritesExpanded ? 'expanded' : ''}`}>
      <button
        className="chat-favorite-toggle"
        onClick={() => setIsFavoritesExpanded((current) => !current)}
        type="button"
      >
        <span>
          <Bookmark size={15} />
          已收藏
        </span>
        {isFavoritesExpanded ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
      </button>
      {isFavoritesExpanded ? (
        <div className="chat-favorite-list">
          {filteredArchivedConversations.length ? (
            renderConversationItems(filteredArchivedConversations)
          ) : (
            <EmptyState className="chat-sidebar-empty" icon={<Bookmark size={18} />} title="暂无收藏会话" />
          )}
        </div>
      ) : null}
    </div>
  )

  const sidebarContent = (
    <aside className={`chat-sidebar ${!isMobileSidebar && isCollapsed ? 'collapsed' : ''} ${isMobileSidebar ? 'mobile-drawer' : ''}`}>
      <div className="chat-sidebar-head">
        <div>
          <Typography.Title level={5}>会话记录</Typography.Title>
        </div>
        <div className="chat-sidebar-actions">
          {!isMobileSidebar ? (
            <Tooltip title={isCollapsed ? '展开' : '收起'}>
              <Button
                className="chat-sidebar-action-button"
                aria-label={isCollapsed ? '展开会话栏' : '收起会话栏'}
                aria-expanded={!isCollapsed}
                icon={isCollapsed ? <PanelLeftOpen size={15} /> : <PanelLeftClose size={15} />}
                onClick={() => setIsCollapsed((current) => !current)}
                type="text"
              />
            </Tooltip>
          ) : null}
          <Dropdown
            menu={{
              items: [{ key: 'bulk-delete', icon: <Trash2 size={14} />, label: '批量删除' }],
              onClick: enterBulkMode,
            }}
            trigger={['click']}
          >
            <Tooltip title="批量操作">
              <Button
                className="chat-sidebar-action-button"
                aria-label="批量操作会话"
                icon={<MoreHorizontal size={15} />}
                type="text"
              />
            </Tooltip>
          </Dropdown>
          <Tooltip title="创建会话">
            <Button
              className="chat-sidebar-action-button"
              aria-label="创建会话"
              icon={<SquarePen size={15} />}
              onClick={handleStartNewChat}
              type="text"
            />
          </Tooltip>
        </div>
      </div>

      {isMobileSidebar || !isCollapsed ? (
        <>
          {isBulkMode ? (
            <div className="chat-bulk-bar">
              <div className="chat-bulk-selection">
                <Checkbox
                  aria-label="全选当前会话"
                  checked={isConversationGroupSelected(filteredConversations)}
                  disabled={!filteredConversations.length}
                  indeterminate={isConversationGroupPartiallySelected(filteredConversations)}
                  onChange={toggleAllVisibleConversations}
                />
                <Typography.Text type="secondary">已选 {selectedConversationIds.length} 个</Typography.Text>
              </div>
              <div>
                <Button className="chat-bulk-cancel" size="small" type="text" onClick={toggleBulkMode}>
                  取消
                </Button>
                <Button
                  danger
                  disabled={!selectedConversationIds.length}
                  loading={isMutating}
                  size="small"
                  onClick={confirmBulkDelete}
                  type="text"
                >
                  删除
                </Button>
              </div>
            </div>
          ) : null}

          <div className="chat-sidebar-search">
            <Input
              allowClear
              onChange={(event) => setSearch(event.target.value)}
              placeholder="检索历史会话..."
              prefix={<Search size={14} />}
              value={search}
            />
          </div>
        </>
      ) : null}

      <div className="chat-session-list hidden-scrollbar">
        {(isMobileSidebar || !isCollapsed) && isFavoritesExpanded ? favoriteSection : null}
        {isMobileSidebar || !isCollapsed ? (
          <>
            {isLoading ? (
              <Typography.Text type="secondary">正在加载会话...</Typography.Text>
            ) : filteredConversations.length ? (
              groupedConversations ? (
                // V2.3 D1: 分组渲染（活跃会话 + 无搜索词时）
                groupedConversations.map(({ label, items }) => (
                  <div key={label}>
                    <div className="chat-session-group-label">
                      {isBulkMode && (label === '今天' || label === '昨天' || label === '上周' || label === '更早') ? (
                        <Checkbox
                          className="chat-session-group-select"
                          checked={isConversationGroupSelected(items)}
                          indeterminate={isConversationGroupPartiallySelected(items)}
                          onChange={() => toggleGroupConversations(items)}
                        >
                          {label}
                        </Checkbox>
                      ) : label}
                    </div>
                    {renderConversationItems(items)}
                  </div>
                ))
              ) : (
                renderConversationItems(filteredConversations)
              )
            ) : (
              <EmptyState
                className="chat-sidebar-empty"
                icon={<MessageSquare size={18} />}
                title="暂无会话"
              />
            )}
          </>
        ) : null}
        {(isMobileSidebar || !isCollapsed) && !isFavoritesExpanded ? favoriteSection : null}
      </div>

      <RenameModal
        currentTitle={renamingConversation?.title ?? ''}
        isOpen={Boolean(renamingConversation)}
        isSaving={isRenameSaving || isMutating}
        onCancel={() => setRenamingConversation(null)}
        onSubmit={handleRename}
      />
    </aside>
  )

  if (isMobileSidebar) {
    return (
      <>
        <Button
          className="chat-sidebar-mobile-launcher"
          icon={<PanelLeftOpen size={16} />}
          onClick={() => setIsMobileDrawerOpen(true)}
          type="default"
        >
          会话
        </Button>
        <Drawer
          className="chat-sidebar-drawer"
          closeIcon={null}
          onClose={() => setIsMobileDrawerOpen(false)}
          open={isMobileDrawerOpen}
          placement="left"
          title={null}
          size={320}
        >
          {sidebarContent}
        </Drawer>
        <RenameModal
          currentTitle={renamingConversation?.title ?? ''}
          isOpen={Boolean(renamingConversation)}
          isSaving={isRenameSaving || isMutating}
          onCancel={() => setRenamingConversation(null)}
          onSubmit={handleRename}
        />
      </>
    )
  }

  return sidebarContent
}
