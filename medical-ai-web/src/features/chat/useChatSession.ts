import { useConversationManager } from './useConversationManager'
import { useChatStream } from './useChatStream'
import { useMessageFeedback } from './useMessageFeedback'
import { useScrollControl } from './useScrollControl'
import { useAuthStore } from '@/features/auth/authStore'
import { useFeatures } from '@/features/auth/useFeatures'
import { isAcademicChatMember, memberChatCapability, ragCapability } from './ragCapability'
import type { DraftSourceScope } from './chatTypes'
import type { MemberAnswerMode } from '@/shared/api/types'
import { useState } from 'react'
import { App } from 'antd'

export function useChatSession(sourcePickerOpen: boolean) {
  const user = useAuthStore((state) => state.user)
  const features = useFeatures()
  const { message } = App.useApp()
  const [draftAnswerMode, setDraftAnswerMode] = useState<MemberAnswerMode | null>(null)
  const [savingAnswerMode, setSavingAnswerMode] = useState(false)
  const academicMember = isAcademicChatMember(user)
  const canUseAuto = Boolean(academicMember && features.data?.academic_team_auto_chat_enabled === true)
  const evidenceCapability = ragCapability(user, features.data?.protected_rag_enabled, features.isPending, features.isError)
  const conversation = useConversationManager(user?.is_guest === true, sourcePickerOpen && evidenceCapability.canSend, user?.id)
  const capability = conversation.mode === 'member-chat' ? memberChatCapability(user, features.data?.member_chat_enabled) : evidenceCapability
  const answerMode: MemberAnswerMode = canUseAuto
    ? conversation.conversationId === null ? draftAnswerMode ?? 'auto' : conversation.currentConversation?.answer_mode ?? 'ordinary'
    : 'ordinary'
  const canSend = conversation.isModeResolved && capability.canSend && !savingAnswerMode &&
    !(academicMember && conversation.mode === 'member-chat' && features.isPending)
  const stream = useChatStream({
    conversationId: conversation.conversationId,
    mode: conversation.mode,
    answerMode: canUseAuto ? answerMode : undefined,
    canSend,
    selectedWorkspaceKey: conversation.selectedWorkspaceKey,
    draftSourceScope: conversation.draftSourceScope,
    setConversationId: conversation.setConversationId,
    upsertConversationCache: conversation.upsertConversationCache,
    invalidateChatData: conversation.invalidateChatData,
  })
  const scroll = useScrollControl({
    streamingMessage: stream.streamingMessage,
    visibleMessages: stream.visibleMessages,
  })
  const feedback = useMessageFeedback({
    conversationId: conversation.conversationId,
    visibleMessages: stream.visibleMessages,
  })

  return {
    ...conversation,
    ...stream,
    ...scroll,
    ...feedback,
    answerMode, canUseAuto, savingAnswerMode,
    autoRetrievalAvailable: features.data?.protected_rag_enabled === true,
    async changeAnswerMode(next: MemberAnswerMode) {
      if (!canUseAuto || savingAnswerMode || stream.isSending || stream.streamingMessage || stream.recoveryPending) return
      if (conversation.conversationId === null) {
        setDraftAnswerMode(next)
        return
      }
      setSavingAnswerMode(true)
      try {
        await conversation.saveAnswerMode(next)
      } catch {
        message.error('未能切换回答方式，请重试。')
        conversation.recheckConversationMode()
      } finally {
        setSavingAnswerMode(false)
      }
    },
    startNewChat(scope: DraftSourceScope | null = null, draft?: string, preferredMode?: MemberAnswerMode) {
      if (stream.startNewChat()) {
        conversation.setDraftSourceScope(scope)
        setDraftAnswerMode(preferredMode ?? null)
        if (draft !== undefined) stream.setInput(draft)
      }
    },
    selectConversation(id: number) {
      if (stream.selectConversation(id)) conversation.setDraftSourceScope(null)
    },
    evidenceReviewEnabled: features.data?.evidence_review_enabled === true,
    evidenceCapability,
    canSend,
    unavailableReason: conversation.isModeResolved ? capability.reason
      : conversation.isModeLoading ? '正在确认会话模式与权限…'
        : conversation.isModeUnconfirmed ? '暂时无法确认此会话，稍后可重新检查。'
          : '此会话不存在或你已无权访问。',
  }
}
