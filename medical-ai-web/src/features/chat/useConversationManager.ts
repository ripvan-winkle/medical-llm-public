import { useEffect, useMemo, useState } from 'react'
import { App } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router'
import { chatApi } from '@/shared/api/endpoints'
import type { Conversation, MemberAnswerMode } from '@/shared/api/types'
import type { ChatMode, DraftSourceScope, KnowledgeBaseStatus } from './chatTypes'

const LAST_CONVERSATION_ID_KEY = 'medical-ai:last-conversation-id'

function initialConversationId(searchParams: URLSearchParams, storageKey: string) {
  const queryConversationId = Number.parseInt(searchParams.get('conversation') ?? '', 10)
  if (Number.isFinite(queryConversationId)) return queryConversationId
  const storedConversationId = Number.parseInt(window.sessionStorage.getItem(storageKey) ?? '', 10)
  return Number.isFinite(storedConversationId) ? storedConversationId : null
}

function buildConversationTitle(value: string) {
  const normalized = value.split(/\s+/).filter(Boolean).join(' ')
  return normalized ? normalized.slice(0, 40) : '新会话'
}

export function useConversationManager(isGuest: boolean, sourcePickerOpen: boolean, userId?: number) {
  const storageKey = `${LAST_CONVERSATION_ID_KEY}:${userId ?? ''}`
  const [searchParams, setSearchParams] = useSearchParams()
  const [showArchived, setShowArchived] = useState(false), [conversationId, setConversationId] = useState<number | null>(() => initialConversationId(searchParams, storageKey))
  const [draftSourceScope, setDraftSourceScope] = useState<DraftSourceScope | null>(null)
  const [isConversationMutating, setIsConversationMutating] = useState(false)
  const queryClient = useQueryClient()
  const { message } = App.useApp()

  const activeConversationsQuery = useQuery({ queryKey: ['conversations', false], queryFn: () => chatApi.listConversations(false) })
  const archivedConversationsQuery = useQuery({ queryKey: ['conversations', true], queryFn: () => chatApi.listConversations(true) })
  const archivedConversations = useMemo(() => (archivedConversationsQuery.data ?? []).filter((conversation) => conversation.is_archived), [archivedConversationsQuery.data])
  const conversationsQuery = showArchived ? archivedConversationsQuery : activeConversationsQuery
  const currentConversation = useMemo(() => {
    const active = activeConversationsQuery.data ?? [], archived = archivedConversationsQuery.data ?? []
    return active.find((item) => item.id === conversationId) ?? archived.find((item) => item.id === conversationId)
  }, [activeConversationsQuery.data, archivedConversationsQuery.data, conversationId])
  const isModeResolved = conversationId === null || Boolean(currentConversation)
  const isModeUnconfirmed = !isModeResolved && (activeConversationsQuery.isError || archivedConversationsQuery.isError)
  const isModeLoading = !isModeResolved && !isModeUnconfirmed &&
    (activeConversationsQuery.isPending || archivedConversationsQuery.isPending)
  const mode: ChatMode = conversationId === null
    ? isGuest || draftSourceScope ? 'rag-chat' : 'member-chat'
    : currentConversation?.mode ?? 'rag-chat'
  const workspacesQuery = useQuery({
    queryKey: ['workspaces'],
    queryFn: () => chatApi.listWorkspaces(),
    enabled: sourcePickerOpen || (isModeResolved && mode === 'rag-chat'),
  })
  const workspaceOptions = useMemo(() => (workspacesQuery.data ?? []).map((workspace) => ({
    label: workspace.display_name,
    value: workspace.key,
    isSample: workspace.is_sample,
  })), [workspacesQuery.data])

  useEffect(() => {
    const nextParams = new URLSearchParams(searchParams)
    nextParams.delete('mode')
    if (conversationId != null) {
      nextParams.set('conversation', String(conversationId))
      window.sessionStorage.setItem(storageKey, String(conversationId))
    } else {
      nextParams.delete('conversation')
      window.sessionStorage.removeItem(storageKey)
    }
    if (nextParams.toString() !== searchParams.toString()) setSearchParams(nextParams, { replace: true })
  }, [conversationId, searchParams, setSearchParams, storageKey])

  const selectedWorkspaceKey = mode !== 'rag-chat' ? '' : conversationId === null
    ? draftSourceScope?.workspaceKey ?? ''
    : currentConversation?.workspace_key ?? ''

  const visibleScopes = (workspacesQuery.data ?? []).filter(w => !selectedWorkspaceKey || w.key === selectedWorkspaceKey)
  const readyDocumentCount = visibleScopes.reduce((sum, w) => sum + (w.document_count ?? 0), 0)
  const knowledgeBaseStatus: KnowledgeBaseStatus = {
    ready: readyDocumentCount > 0, empty: readyDocumentCount === 0, processingCount: 0,
    readyDocumentCount, chunkCount: 0, latestUpdatedAt: null,
  }

  function invalidateChatData(requestConversationId?: number | null) {
    queryClient.invalidateQueries({ queryKey: ['conversations'] })
    queryClient.invalidateQueries({ queryKey: ['dashboard'] })
    if (requestConversationId) queryClient.invalidateQueries({ queryKey: ['conversation-messages', requestConversationId] })
  }

  function findCachedConversation(targetConversationId: number) {
    const active = queryClient.getQueryData<Conversation[]>(['conversations', false]) ?? []
    const archived = queryClient.getQueryData<Conversation[]>(['conversations', true]) ?? []
    return active.find((item) => item.id === targetConversationId) ?? archived.find((item) => item.id === targetConversationId)
  }

  function upsertConversationCache(requestConversationId: number, firstMessage: string, requestMode: ChatMode, workspaceKey: string, answerMode?: MemberAnswerMode) {
    const existing = findCachedConversation(requestConversationId)
    const now = new Date().toISOString()
    const optimistic: Conversation = {
      ...existing, id: requestConversationId, title: existing?.title ?? buildConversationTitle(firstMessage),
      is_archived: existing?.is_archived ?? false, deleted_at: existing?.deleted_at ?? null,
      created_at: existing?.created_at ?? now, updated_at: now,
      mode: requestMode === 'member-chat' ? 'member-chat' : 'rag-chat',
      workspace_key: workspaceKey || existing?.workspace_key,
      answer_mode: answerMode ?? existing?.answer_mode,
    }
    const upsert = (old: Conversation[] | undefined, includeArchived: boolean) => {
      const rest = (old ?? []).filter((item) => item.id !== requestConversationId)
      return optimistic.is_archived && !includeArchived ? rest : [optimistic, ...rest]
    }
    queryClient.setQueryData<Conversation[]>(['conversations', false], (old) => upsert(old, false))
    queryClient.setQueryData<Conversation[]>(['conversations', true], (old) => upsert(old, true))
  }

  async function saveAnswerMode(answerMode: MemberAnswerMode) {
    if (conversationId === null) return
    const updated = await chatApi.setAnswerMode(conversationId, answerMode)
    for (const includeArchived of [false, true]) {
      queryClient.setQueryData<Conversation[]>(['conversations', includeArchived], (rows) =>
        rows?.map((row) => row.id === updated.id ? updated : row))
    }
  }

  async function renameConversation(conversation: Conversation, title: string) {
    setIsConversationMutating(true)
    try {
      await chatApi.renameConversation(conversation.id, title)
      message.success('会话已重命名')
      invalidateChatData(conversation.id)
    } finally {
      setIsConversationMutating(false)
    }
  }

  async function archiveConversation(conversation: Conversation) {
    setIsConversationMutating(true)
    try {
      const updated = await chatApi.archiveConversation(conversation.id)
      message.success(updated.is_archived ? '会话已归档' : '会话已取消归档')
      if (conversationId === conversation.id && updated.is_archived) setShowArchived(true)
      invalidateChatData(conversation.id)
    } finally {
      setIsConversationMutating(false)
    }
  }

  async function deleteConversation(conversation: Conversation) {
    setIsConversationMutating(true)
    try {
      await chatApi.deleteConversation(conversation.id)
      message.success('会话已删除')
      invalidateChatData(conversation.id)
    } finally {
      setIsConversationMutating(false)
    }
  }

  async function bulkDeleteConversations(conversationIds: number[]) {
    if (!conversationIds.length) return
    setIsConversationMutating(true)
    try {
      const result = await chatApi.bulkDeleteConversations(conversationIds)
      if (result.deleted_count > 0) message.success(`已删除 ${result.deleted_count} 个会话`)
      if (result.rejected_ids.length || result.missing_ids.length || result.failed_ids.length) message.warning('部分会话未删除，请检查权限或刷新后重试')
      for (const deletedId of result.deleted_ids) queryClient.removeQueries({ queryKey: ['conversation-messages', deletedId] })
      invalidateChatData()
    } finally {
      setIsConversationMutating(false)
    }
  }

  return {
    archiveConversation, archivedConversations, archivedConversationsQuery, buildConversationTitle,
    bulkDeleteConversations, conversationId, conversationsQuery, currentConversation,
    deleteConversation, draftSourceScope, invalidateChatData, isModeResolved, isModeUnconfirmed, isModeLoading, knowledgeBaseStatus, mode, isConversationMutating, renameConversation,
    recheckConversationMode() { void activeConversationsQuery.refetch(); void archivedConversationsQuery.refetch() },
    selectedWorkspaceKey, setConversationId, setDraftSourceScope, setShowArchived, showArchived,
    saveAnswerMode, upsertConversationCache, workspaceOptions, workspacesQuery,
  }
}
