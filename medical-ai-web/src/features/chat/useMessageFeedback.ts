import { App } from 'antd'
import { useState } from 'react'
import { feedbackApi } from '@/shared/api/endpoints'
import type { FeedbackPayload, MessageFeedbackReason } from '@/shared/api/types'
import type { ChatMode, FeedbackState, LocalMessage } from './chatTypes'

function feedbackChatMode(requestMode?: ChatMode) {
  if (requestMode === 'agent-chat') return 'agent'
  if (requestMode === 'rag-chat') return 'rag'
  return 'direct'
}

function localFeedbackKey(messageId: string) {
  return `medical-ai-feedback:${messageId}`
}

export function useMessageFeedback({
  conversationId,
  visibleMessages,
}: {
  conversationId: number | null
  visibleMessages: LocalMessage[]
}) {
  const [feedback, setFeedback] = useState<FeedbackState>({})
  const { message } = App.useApp()

  async function handleFeedback(messageId: string, rating: 'helpful' | 'unhelpful', reason?: MessageFeedbackReason) {
    const timestamp = new Date().toISOString()
    setFeedback((prev) => ({ ...prev, [messageId]: { rating, reason, timestamp } }))

    const assistantIndex = visibleMessages.findIndex((item) => item.id === messageId)
    const assistantMessage = visibleMessages[assistantIndex]
    const questionMessage = visibleMessages
      .slice(0, assistantIndex)
      .reverse()
      .find((item) => item.role === 'user')

    if (!assistantMessage || !questionMessage) return

    const messageIdNumber = /^\d+$/.test(messageId) ? Number(messageId) : null
    const payload: FeedbackPayload = {
      feedback_type: rating === 'helpful' ? 'positive' : 'negative',
      question: questionMessage.content,
      answer: assistantMessage.content,
      citations: assistantMessage.citations ?? [],
      chat_mode: feedbackChatMode(assistantMessage.mode),
      conversation_id: conversationId,
      message_id: messageIdNumber,
    }

    try {
      await feedbackApi.submit(payload)
    } catch {
      window.localStorage.setItem(localFeedbackKey(messageId), JSON.stringify({ ...payload, reason, timestamp }))
      message.warning('反馈已本地暂存，请稍后重试')
    }
  }

  return { feedback, handleFeedback }
}
