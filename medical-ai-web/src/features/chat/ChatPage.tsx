import { useAuthStore } from '@/features/auth/authStore'
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import type { DraftSourceScope, SelectedCitation } from './chatTypes'
import type { ReviewDraft } from './MessageReview'
import { removeUnavailableDrafts } from './reviewDrafts'
import { App, Button, Popconfirm, Typography } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { chatApi } from '@/shared/api/endpoints'
import { Link } from 'react-router'
import './styles/index.css'
import { ChatComposer } from './ChatComposer'
import { ChatSidebar } from './ChatSidebar'
import { CitationDrawer } from './CitationDrawer'
import { useChatSession } from './useChatSession'
import { SourceScopeDialog } from './SourceScopeDialog'
import type { StudyBinding } from '@/shared/api/chat'

const MessageThread = lazy(() => import('./MessageThread').then((module) => ({ default: module.MessageThread })))

export function ChatPage() {
  const [sourcePickerOpen, setSourcePickerOpen] = useState(false)
  const chat = useChatSession(sourcePickerOpen)
  const userId = useAuthStore((state) => state.user?.id)
  const [reviewSource, setReviewSource] = useState<SelectedCitation | null>(null)
  const [reviewDrafts] = useState(() => new Map<string, ReviewDraft>())
  useEffect(() => {
    if (!userId || !chat.conversationId || !chat.visibleMessages.length || chat.streamingMessage) return
    removeUnavailableDrafts(reviewDrafts, { userId, conversationId: chat.conversationId, workspaceKey: chat.selectedWorkspaceKey }, chat.visibleMessages)
  }, [chat.conversationId, chat.selectedWorkspaceKey, chat.streamingMessage, chat.visibleMessages, reviewDrafts, userId])
  const sourceSequence = useRef(0)
  const onReviewSourceStart = useCallback(() => { sourceSequence.current += 1; setReviewSource(null); return sourceSequence.current }, [])
  const onReviewSource = useCallback((source: SelectedCitation | null, token?: number) => { if (!source) { sourceSequence.current += 1; setReviewSource(null) } else if (token === sourceSequence.current) setReviewSource(source) }, [])
  useEffect(() => { const clear = () => onReviewSource(null); window.addEventListener('focus', clear); return () => { window.removeEventListener('focus', clear); clear() } }, [chat.conversationId, chat.selectedWorkspaceKey, userId, onReviewSource])
  const isGuest = useAuthStore((state) => state.user?.is_guest)
  const queryClient = useQueryClient()
  const { message } = App.useApp()
  const [scopeSaving, setScopeSaving] = useState(false)
  const scopeSavingRef = useRef(false)
  const isEvidenceMode = chat.isModeResolved && chat.mode === 'rag-chat'
  const evidenceConversationId = isEvidenceMode && isGuest === false ? chat.conversationId : null
  const scopeQuery = useQuery({ queryKey: ['conversation-source-scope', chat.conversationId],
    queryFn: () => chatApi.getSourceScope(chat.conversationId as number),
    enabled: Boolean(evidenceConversationId && chat.evidenceCapability.canSend), retry: false })
  useEffect(() => {
    if (evidenceConversationId && !chat.streamingMessage) {
      void queryClient.invalidateQueries({ queryKey: ['conversation-source-scope', evidenceConversationId] })
    }
  }, [chat.streamingMessage, evidenceConversationId, queryClient])

  const scopeInvalid = Boolean(evidenceConversationId && scopeQuery.data?.invalid)
  const selectedWorkspace = chat.workspaceOptions.find((item) => item.value === chat.selectedWorkspaceKey)
  const scopeName = selectedWorkspace ? `${selectedWorkspace.label}${selectedWorkspace.isSample ? '（示例课题）' : ''}`
    : chat.currentConversation?.workspace_display_name
  const scopeDocumentCount = (evidenceConversationId
    ? scopeQuery.data?.selected_document_ids
    : chat.draftSourceScope?.documentIds)?.length ?? 0
  const sourceSummary = isEvidenceMode && !scopeInvalid
    ? scopeName
      ? evidenceConversationId && !scopeQuery.data ? scopeName
        : `${scopeName} · ${scopeDocumentCount ? `${scopeDocumentCount} 份资料` : '全部可用资料'}`
      : null
    : null
  const scopeBusy = scopeSaving || chat.isSending || Boolean(chat.streamingMessage) || chat.recoveryPending
  const modeLabel = chat.isModeResolved
    ? isGuest ? '示例资料' : isEvidenceMode ? '资料问答' : chat.answerMode === 'auto' ? '自动' : '普通聊天'
    : undefined
  const emptyEvidence = isEvidenceMode && isGuest === false && chat.workspacesQuery.isSuccess &&
    chat.knowledgeBaseStatus.empty && !chat.visibleMessages.length
  const blockingNotice = chat.historyCheckRequired
    ? chat.historyRequestFailed && !chat.historyChecking ? '暂时无法确认会话记录及资料权限。' : '正在检查当前会话记录…'
    : chat.recoveryPending ? '上次回答状态尚未确认。'
      : chat.requestNotice ?? chat.unavailableReason ?? (scopeInvalid ? '先前资料选择已失效，请重新选择。' : null)
  const showEmptyEvidence = !blockingNotice && emptyEvidence
  const notice = blockingNotice ?? (showEmptyEvidence ? '当前课题没有可检索的资料。' :
    chat.answerMode === 'auto' && !chat.autoRetrievalAvailable ? '资料问答暂不可用，自动模式将使用通用回答。' : null)
  const unconfirmedMode = !chat.isModeResolved && !chat.isModeLoading
  const canMoveToOrdinary = isGuest === false && Boolean(chat.noEvidenceQuestion) && !chat.recoveryPending

  async function changeSourceScope(ids: number[], studies?: StudyBinding[]) {
    if (!evidenceConversationId || scopeSavingRef.current || chat.streamingMessage) return false
    const id = evidenceConversationId
    scopeSavingRef.current = true
    setScopeSaving(true)
    try {
      const result = await chatApi.setSourceScope(id, ids, studies)
      queryClient.setQueryData(['conversation-source-scope', id], result)
      message.success(ids.length ? '已限定本会话资料范围' : '已取消资料范围限定')
      return true
    } catch {
      message.error('所选资料已变化或不可访问，请重新选择。')
      void scopeQuery.refetch()
      return false
    }
    finally { scopeSavingRef.current = false; setScopeSaving(false) }
  }

  async function confirmScope(scope: DraftSourceScope) {
    if (scopeBusy || scopeSavingRef.current) return
    chat.closeCitation()
    if (evidenceConversationId && scope.workspaceKey === chat.selectedWorkspaceKey) {
      if (!await changeSourceScope(scope.documentIds)) return
    } else {
      chat.startNewChat(scope)
    }
    setSourcePickerOpen(false)
  }

  function openOrdinaryChat(draft?: string) {
    if (scopeBusy) return
    chat.startNewChat(null, draft, 'ordinary')
    setSourcePickerOpen(false)
  }

  return (
    <div className={`chat-shell ${chat.isCitationDrawerOpen || reviewSource ? 'drawer-open' : ''}`}>
      <ChatSidebar
        conversationId={chat.conversationId}
        conversations={chat.conversationsQuery.data ?? []}
        archivedConversations={chat.archivedConversations}
        isLoading={chat.conversationsQuery.isLoading}
        isMutating={chat.isConversationMutating}
        onArchiveConversation={chat.archiveConversation}
        onBulkDeleteConversations={chat.bulkDeleteConversations}
        onDeleteConversation={chat.deleteConversation}
        onRenameConversation={chat.renameConversation}
        onSelectConversation={chat.selectConversation}
        onStartNewChat={chat.startNewChat}
      />

      <main className="chat-main">
        <header className="chat-workspace-header">
          <div className="chat-workspace-title">
            <Typography.Title level={4}>
              {chat.currentConversation?.title ?? '新建医疗科研问答'}
            </Typography.Title>
          </div>
        </header>

        <Suspense fallback={<section aria-label="正在加载对话" className="chat-thread hidden-scrollbar" />}>
          <MessageThread
            conversationId={chat.conversationId}
            mode={chat.mode}
            workspaceKey={chat.selectedWorkspaceKey}
            reviewDrafts={reviewDrafts}
            evidenceReviewEnabled={chat.evidenceReviewEnabled}
            onReviewSource={onReviewSource}
            onReviewSourceStart={onReviewSourceStart}
            endRef={chat.endRef}
            feedback={chat.feedback}
            isStreaming={Boolean(chat.streamingMessage)}
            canSend={chat.canSend && !chat.recoveryPending && !chat.historyCheckRequired && !scopeInvalid && !scopeSaving}
            knowledgeBaseStatus={chat.knowledgeBaseStatus}
            messages={chat.visibleMessages}
            onEditMessage={chat.editMessage}
            onExampleQuestion={(question) => { if (!scopeSavingRef.current && !scopeInvalid) chat.sendMessage(question) }}
            onFeedback={chat.handleFeedback}
            onSelectCitation={(citation, index, query) => {
              onReviewSource(null)
              chat.preserveThreadScrollPosition()
              void chat.selectCitation(citation, index, query)
            }}
            onThreadScroll={chat.handleThreadScroll}
            onThreadUserScrollStart={chat.handleThreadUserScrollStart}
            selectedCitation={chat.selectedCitation}
            threadRef={chat.threadRef}
          />
        </Suspense>

        <ChatComposer
          input={chat.input}
          inputRef={chat.inputRef}
          isComposingRef={chat.isComposingRef}
          isSending={chat.isSending}
          isStreaming={Boolean(chat.streamingMessage)}
          sendDisabled={!chat.canSend || chat.recoveryPending || chat.historyCheckRequired || scopeSaving || scopeInvalid}
          onInputChange={chat.setInput}
          onSend={() => { if (!scopeSavingRef.current && !scopeInvalid) chat.sendMessage() }}
          onStop={chat.stopStreaming}
          modeLabel={modeLabel}
          onSwitchMode={chat.canUseAuto && !isEvidenceMode && chat.isModeResolved
            ? () => void chat.changeAnswerMode(chat.answerMode === 'auto' ? 'ordinary' : 'auto') : undefined}
          modeSwitchDisabled={scopeBusy || chat.savingAnswerMode}
          notice={notice}
          noticeActions={notice || chat.canRetry ? <>
            {chat.isModeUnconfirmed && <Button size="small" onClick={chat.recheckConversationMode}>重新检查会话</Button>}
            {unconfirmedMode &&
              <Button size="small" onClick={() => chat.startNewChat()}>新建普通对话</Button>}
            {chat.historyCheckRequired && chat.historyRequestFailed &&
              <Button size="small" loading={chat.historyChecking} onClick={chat.recheckHistory}>重新检查会话记录</Button>}
            {chat.recoveryPending && <Button size="small" onClick={() => { void chat.checkPendingOperation() }}>检查上次回答状态</Button>}
            {chat.recoveryPending && chat.canDismissRecovery && <Popconfirm title="结束这次状态检查？"
              description="上次请求的结果仍未知。结束检查后可编辑草稿并发起新的提问。"
              okText="结束检查" cancelText="继续检查" onConfirm={chat.dismissRecovery}>
              <Button size="small" type="link">结束状态检查</Button>
            </Popconfirm>}
            {chat.canRetry && <Button size="small" disabled={scopeSaving || scopeInvalid}
              onClick={() => { if (!scopeSavingRef.current && !scopeInvalid) chat.retryLast() }}>重试上次回答</Button>}
            {canMoveToOrdinary &&
              <Button size="small" disabled={scopeBusy} onClick={() => openOrdinaryChat(chat.noEvidenceQuestion ?? undefined)}>转到普通对话</Button>}
            {showEmptyEvidence && <Link to="/knowledge">去上传资料</Link>}
          </> : undefined}
          sourceScope={isGuest === false ? { open: sourcePickerOpen, disabled: scopeBusy || !chat.isModeResolved,
            summary: sourceSummary, onOpen: () => setSourcePickerOpen(true) } : undefined}
        />
      </main>

      <SourceScopeDialog
        open={sourcePickerOpen && isGuest === false}
        saving={scopeSaving}
        unavailable={chat.evidenceCapability.reason}
        workspaces={chat.workspaceOptions}
        workspaceLoading={chat.workspacesQuery.isPending}
        workspaceError={chat.workspacesQuery.isError}
        retryWorkspaces={() => { void chat.workspacesQuery.refetch() }}
        draftScope={chat.conversationId === null ? chat.draftSourceScope : null}
        existingWorkspaceKey={evidenceConversationId ? chat.selectedWorkspaceKey : ''}
        existingScope={evidenceConversationId ? scopeQuery.data : undefined}
        existingScopeError={scopeQuery.isError}
        retryExistingScope={() => { void scopeQuery.refetch() }}
        onCancel={() => setSourcePickerOpen(false)}
        onConfirm={(scope) => { void confirmScope(scope) }}
        onUseOrdinary={isEvidenceMode ? () => openOrdinaryChat() : undefined}
        onSaveStudies={studies => { if (scopeQuery.data) void changeSourceScope(scopeQuery.data.selected_document_ids, studies) }}
      />

      <CitationDrawer
        isOpen={Boolean(reviewSource) || chat.isCitationDrawerOpen}
        onClose={() => { onReviewSource(null); chat.closeCitation() }}
        onTranslate={chat.translateCitation}
        onVerifyOriginal={reviewSource ? undefined : chat.verifyCitationOriginal}
        disableTranslate={Boolean(reviewSource)}
        selectedCitation={reviewSource ?? chat.selectedCitation}
      />
    </div>
  )
}
