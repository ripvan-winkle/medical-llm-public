import { App } from 'antd'
import { useAuthStore } from '@/features/auth/authStore'
import { parseGuestError } from '@/features/auth/guestErrors'
import type { TextAreaRef } from 'antd/es/input/TextArea'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { chatApi } from '@/shared/api/endpoints'
import type { KGCitation, KGEntity, MemberAnswerMode, RAGCitation } from '@/shared/api/types'
import { generateId } from '@/shared/lib/id'
import { mapRemoteMessage } from './chatUtils'
import type { ChatMode, DraftSourceScope, LocalMessage, SelectedCitation } from './chatTypes'
import { streamDurationSeconds } from './streamTiming'
import { isProtectedError } from '@/shared/api/protectedErrors'
import { studyFailureNotice } from './messageResultLabel'

function sameCitation(left: RAGCitation, right: RAGCitation) {
  if (left.document_id != null && left.chunk_index != null) return left.document_id === right.document_id && left.chunk_index === right.chunk_index
  return left.filename === right.filename && left.snippet === right.snippet
}

interface UseChatStreamArgs { answerMode?: MemberAnswerMode; conversationId: number | null; mode: ChatMode; canSend: boolean; selectedWorkspaceKey: string; draftSourceScope: DraftSourceScope | null; setConversationId: (value: number | null) => void; upsertConversationCache: (conversationId: number, firstMessage: string, mode: ChatMode, workspaceKey: string, answerMode?: MemberAnswerMode) => void; invalidateChatData: (conversationId?: number | null) => void }
interface RetryOperation { answerMode?: MemberAnswerMode; content: string; originalConversationId: number | null; currentConversationId: number | null; mode: ChatMode; workspaceKey: string; operationId: string; attemptId?: string | null; retryAttemptId?: string }
interface PendingOperation { operationId: string; userId: number; mode?: ChatMode; providerOutcomeUnknown?: boolean; confirmedFailureConversationId?: number }
const PENDING_OPERATION_KEY = 'medical-ai:pending-chat-operation'
const requestNextSteps: Record<string, string> = {
  ACCESS_CHANGED: '请检查当前账号和课题权限。',
  EVIDENCE_CHANGED: '请选择仍可访问的资料后再提问。',
  NO_DOCUMENTS: '请上传相关资料，或切换到有资料的课题。',
  NO_MATCH: '请调整关键词，或在当前课题补充相关资料。',
  CONVERSATION_MODE_MISMATCH: '请在相同模式的会话中继续，或打开新会话。',
}

const memberFailureNotices: Record<string, string> = {
  ANSWER_TOO_LONG: '回答达到长度上限。问题已保留，可缩小范围再发送。',
  MODEL_UNAVAILABLE: '普通聊天模型暂不可用。问题已保留，请稍后再试。',
  STOPPED: '已停止生成，问题已保留。',
  ANSWER_MODE_CHANGED: '回答方式已变化。问题已保留，请重新确认后发送。',
  ACCESS_CHANGED: '当前账号或会话权限已变化，无法继续此轮回答。',
  AUTHORIZATION_UNAVAILABLE: '暂时无法确认账号或会话权限。问题已保留，请稍后再试。',
}

function readPendingOperation() {
  try {
    const saved = JSON.parse(window.sessionStorage.getItem(PENDING_OPERATION_KEY) ?? 'null') as PendingOperation | null
    if (!saved || typeof saved.operationId !== 'string' || !saved.operationId ||
        typeof saved.userId !== 'number' || saved.userId !== useAuthStore.getState().user?.id) return null
    return saved
  } catch { return null }
}

function clearPendingOperation(operationId: string) {
  if (readPendingOperation()?.operationId === operationId) window.sessionStorage.removeItem(PENDING_OPERATION_KEY)
}

function isDefinitiveFailure(code: string, didStart: boolean) {
  if (code === 'PROVIDER_OUTCOME_UNKNOWN' || code === 'OPERATION_CONFLICT') return false
  if (code === 'AUTHORIZATION_UNAVAILABLE') return !didStart
  return code === 'ANSWER_MODE_CHANGED' || isProtectedError(code) || code === 'SESSION_REFRESHED' || code.startsWith('GUEST_')
}

export function useChatStream({
  conversationId, mode, answerMode, canSend, selectedWorkspaceKey, draftSourceScope, setConversationId,
  upsertConversationCache, invalidateChatData,
}: UseChatStreamArgs) {
  const [input, setInput] = useState(''), [messages, setMessages] = useState<LocalMessage[]>([])
  const [preferLocalMessages, setPreferLocalMessages] = useState(false), [streamingMessage, setStreamingMessage] = useState<LocalMessage | null>(null)
  const [selectedCitation, setSelectedCitation] = useState<SelectedCitation | null>(null), [isCitationDrawerOpen, setIsCitationDrawerOpen] = useState(false)
  const [isSending, setIsSending] = useState(false)
  const [historyChecks, setHistoryChecks] = useState<Record<number, { lastCheckedAt: number }>>({})
  const [retryOperation, setRetryOperation] = useState<RetryOperation | null>(null)
  const [recoveryPending, setRecoveryPending] = useState(() => {
    const pending = readPendingOperation()
    return Boolean(pending && (pending.confirmedFailureConversationId == null || pending.confirmedFailureConversationId === conversationId))
  })
  const [requestNotice, setRequestNotice] = useState<string | null>(null)
  const [unmatchedQuestion, setUnmatchedQuestion] = useState<string | null>(null)
  const [canDismissRecovery, setCanDismissRecovery] = useState(false)
  const recoveryCheckRef = useRef(false)
  const recoveryDraftRef = useRef<string | null>(null)
  const activeOperationRef = useRef<RetryOperation | null>(null)
  const stopRequestedRef = useRef(false), stopInFlightRef = useRef(false)
  const citationRequestRef = useRef(0)
  const recoveryStartedRef = useRef(false)
  const [isComposingRef] = useState(() => ({ current: false }))
  const { message } = App.useApp()
  const inputRef = useRef<TextAreaRef | null>(null), abortControllerRef = useRef<AbortController | null>(null)
  const streamContentRef = useRef(''), streamCitationsRef = useRef<RAGCitation[]>([])
  const streamKgHitsRef = useRef<KGEntity[]>([]), streamKgCitationsRef = useRef<KGCitation[]>([])
  const streamStartRef = useRef<number | null>(null)

  const messagesQuery = useQuery({ enabled: Boolean(conversationId) && !streamingMessage, queryKey: ['conversation-messages', conversationId], queryFn: () => chatApi.listMessages(conversationId as number) })
  const { dataUpdatedAt, isError: historyRequestFailed, isFetching: historyChecking, refetch: refetchMessages } = messagesQuery
  const historyCheck = conversationId == null ? undefined : historyChecks[conversationId]
  const historyCheckRequired = historyCheck != null && dataUpdatedAt <= historyCheck.lastCheckedAt

  const persistedMessages = useMemo(() => messagesQuery.data?.map(mapRemoteMessage), [messagesQuery.data])
  const activeMessages = persistedMessages && !streamingMessage && !preferLocalMessages ? persistedMessages : messages
  const visibleMessages = useMemo(() => (historyCheckRequired ? [] : streamingMessage ? [...activeMessages, streamingMessage] : activeMessages), [activeMessages, historyCheckRequired, streamingMessage])
  const lastSaved = messagesQuery.data?.at(-1)
  const savedFailure = lastSaved?.role === 'user' ? lastSaved.meta?.retrieval_failure : null
  const savedNotice = savedFailure === 'NO_DOCUMENTS' ? '上次提问时没有可检索的资料。上传资料或选择其他课题后可重新提问。'
    : savedFailure === 'NO_MATCH' ? '上次提问未找到相关证据。可以调整关键词或选择其他资料。' : null
  const noEvidenceQuestion = mode === 'rag-chat' && !isSending && !historyCheckRequired
    ? unmatchedQuestion ?? (savedNotice ? lastSaved?.content ?? null : null) : null


  useEffect(() => () => abortControllerRef.current?.abort(), [])
  useEffect(() => () => { citationRequestRef.current += 1 }, [conversationId])
  const recheckHistory = useCallback(() => {
    if (abortControllerRef.current || !conversationId) return
    const check = { lastCheckedAt: dataUpdatedAt }
    citationRequestRef.current += 1
    setSelectedCitation(null)
    setIsCitationDrawerOpen(false)
    setPreferLocalMessages(false)
    setHistoryChecks((current) => ({ ...current, [conversationId]: check }))
    void refetchMessages().then((result) => {
      if (!result.isSuccess) return
      setHistoryChecks((current) => {
        if (current[conversationId] !== check) return current
        const next = { ...current }
        delete next[conversationId]
        return next
      })
    })
  }, [conversationId, dataUpdatedAt, refetchMessages])
  useEffect(() => {
    window.addEventListener('focus', recheckHistory)
    return () => window.removeEventListener('focus', recheckHistory)
  }, [recheckHistory])

  const checkPendingOperation = useCallback(async () => {
    const pending = readPendingOperation()
    const pendingId = pending?.operationId
    if (!pending || !pendingId || activeOperationRef.current || recoveryCheckRef.current) return
    if (pending.confirmedFailureConversationId != null && pending.confirmedFailureConversationId !== conversationId) return
    recoveryCheckRef.current = true
    setRecoveryPending(true)
    setCanDismissRecovery(false)
    try {
      const status = await chatApi.getOperation(pendingId)
      if (readPendingOperation()?.operationId !== pendingId || status.operation_id !== pendingId) return
      if (pending.mode && status.mode !== pending.mode) {
        setCanDismissRecovery(true)
        message.warning('无法核对原请求所属的会话模式，请检查会话记录。')
        return
      }
      if (status.mode === 'member-chat') {
        upsertConversationCache(status.conversation_id, status.message, status.mode, '', status.answer_mode)
      }
      const bindingNotice = studyFailureNotice(status.study_processing)
      setConversationId(status.conversation_id)
      setPreferLocalMessages(false)
      invalidateChatData(status.conversation_id)
      if (status.state === 'complete') {
        setRequestNotice(bindingNotice)
        clearPendingOperation(pendingId)
        const recoveredDraft = recoveryDraftRef.current
        recoveryDraftRef.current = null
        setInput((current) => current === recoveredDraft ? '' : current)
        setRetryOperation(null)
        setRecoveryPending(false)
      } else if (status.state === 'failed') {
        if (status.mode === 'member-chat') {
          window.sessionStorage.setItem(PENDING_OPERATION_KEY, JSON.stringify({ ...pending, confirmedFailureConversationId: status.conversation_id }))
        } else {
          clearPendingOperation(pendingId)
        }
        recoveryDraftRef.current = null
        setRetryOperation(null)
        if (pending.providerOutcomeUnknown) {
          setRequestNotice('会话未保存完整答复。上游结果仍未知，请先查看会话，再决定是否编辑草稿并发起新的提问。')
        } else if (status.mode === 'member-chat') {
          setRequestNotice(memberFailureNotices[status.error_code ?? ''] ?? '上次回答未完成。问题已保留。')
          if (status.recoverable && status.retry_attempt_id) {
            setRetryOperation({ content: status.message, originalConversationId: status.initial_conversation_id,
              currentConversationId: status.conversation_id, mode: status.mode, workspaceKey: '',
              operationId: status.operation_id, retryAttemptId: status.retry_attempt_id, answerMode: status.answer_mode })
          }
        } else if (status.mode === 'rag-chat' && bindingNotice) {
          setRequestNotice(bindingNotice)
        } else if (status.mode === 'rag-chat' && status.recoverable) {
          setRetryOperation({ content: status.message, originalConversationId: status.initial_conversation_id,
            currentConversationId: status.conversation_id, mode: status.mode,
            workspaceKey: status.workspace_key ?? '', operationId: status.operation_id })
        }
        setInput((current) => current || status.message)
        setRecoveryPending(false)
      } else if (status.state === 'unknown') {
        if (pending.confirmedFailureConversationId != null) {
          window.sessionStorage.setItem(PENDING_OPERATION_KEY, JSON.stringify({ ...pending, confirmedFailureConversationId: undefined }))
        }
        setCanDismissRecovery(true)
        if (status.mode === 'member-chat') setInput((current) => current || status.message)
        message.warning('上次回答的结果仍未知，请稍后再次检查。')
      } else {
        message.info('上次回答尚未确认，请稍后再次检查。')
      }
    } catch (error) {
      if (readPendingOperation()?.operationId !== pendingId) return
      const status = (error as { response?: { status?: number } }).response?.status
      if (status === 403 || status === 404 || status === 410) {
        setCanDismissRecovery(true)
        message.warning('无法查看上次回答状态。你可以稍后再查，或结束检查后继续编辑草稿。')
      } else {
        message.warning('暂时无法确认上次请求状态。')
      }
    } finally {
      recoveryCheckRef.current = false
    }
  }, [conversationId, invalidateChatData, message, setConversationId, upsertConversationCache])

  useEffect(() => {
    if (recoveryStartedRef.current) return
    recoveryStartedRef.current = true
    void Promise.resolve().then(checkPendingOperation)
  }, [checkPendingOperation])

  function resetStreamRefs() { streamContentRef.current = ''; streamCitationsRef.current = []; streamKgHitsRef.current = []; streamKgCitationsRef.current = [] }

  function appendAssistantMessage(messageItem: Omit<LocalMessage, 'id' | 'role'>) {
    setMessages((prev) => [...prev, { id: generateId(), role: 'assistant', ...messageItem }])
  }

  function finishLocalStreamMessage(requestMode: ChatMode, usedKnowledgeBase = false, interrupted = false, duration?: number) {
    const content = streamContentRef.current.trim()
    if (!content) return
    appendAssistantMessage({
      content: interrupted ? `${streamContentRef.current}\n\n[生成中断]` : streamContentRef.current,
      mode: requestMode, citations: streamCitationsRef.current, usedKnowledgeBase,
      kgUsed: streamKgCitationsRef.current.length > 0, kgHits: streamKgHitsRef.current,
      kgCitations: streamKgCitationsRef.current, duration,
    })
  }

  async function sendMessage(messageOverride?: string, chosenRetry?: RetryOperation) {
    const content = (messageOverride ?? input).trim()
    if (!canSend || !content || isSending || streamingMessage || activeOperationRef.current || abortControllerRef.current || stopInFlightRef.current) return
    const pending = readPendingOperation()
    if (historyCheckRequired || recoveryPending || recoveryCheckRef.current || (pending && pending.confirmedFailureConversationId == null)) return
    const retry = chosenRetry ?? (mode === 'member-chat' && retryOperation?.content === content ? retryOperation : null)
    if (retry && (retry.mode !== mode || retry.currentConversationId !== conversationId || retry.workspaceKey !== selectedWorkspaceKey)) return

    const submittedDraft = messageOverride === undefined ? input : content
    function restoreDraft() {
      setInput((current) => current || submittedDraft)
    }

    const requestConversationId = retry?.currentConversationId ?? retry?.originalConversationId ?? (retry ? null : conversationId)
    const requestMode = retry?.mode ?? mode
    const requestWorkspaceKey = retry?.workspaceKey ?? selectedWorkspaceKey
    const ordinary = requestMode === 'member-chat'
    const requestedAnswerMode = retry?.answerMode ?? answerMode
    const operationId = ordinary && retry ? retry.operationId : generateId()
    const activeOperation: RetryOperation = { content, originalConversationId: requestConversationId, currentConversationId: retry?.currentConversationId ?? conversationId, mode: requestMode, workspaceKey: requestWorkspaceKey, operationId, answerMode: requestedAnswerMode }
    activeOperationRef.current = activeOperation
    stopRequestedRef.current = false
    setRetryOperation(null)
    setRequestNotice(null)
    setUnmatchedQuestion(null)
    const userId = useAuthStore.getState().user?.id
    if (userId != null) window.sessionStorage.setItem(PENDING_OPERATION_KEY, JSON.stringify({ operationId, userId, mode: requestMode }))
    const controller = new AbortController()
    abortControllerRef.current = controller
    resetStreamRefs()
    streamStartRef.current = Date.now()
    closeCitation(); setIsSending(true); setPreferLocalMessages(true)
    if (messageOverride === undefined || (retry && input.trim() === content)) setInput('')
    setMessages(retry ? activeMessages : [...activeMessages, { id: generateId(), role: 'user', content, mode: requestMode }])
    setStreamingMessage({ id: generateId(), role: 'assistant', mode: requestMode, content: '', citations: [], kgHits: [], kgCitations: [], isStreaming: true })

    let streamDone = false
    let handledError = false
    let recheckTerminal = false

    function requireStatusCheck(providerOutcomeUnknown = false) {
      const pending = readPendingOperation()
      if (providerOutcomeUnknown && pending?.operationId === operationId) {
        window.sessionStorage.setItem(PENDING_OPERATION_KEY, JSON.stringify({ ...pending, providerOutcomeUnknown }))
      }
      recoveryDraftRef.current = submittedDraft
      restoreDraft()
      setRecoveryPending(true)
      const duration = streamDurationSeconds(streamStartRef.current, Date.now())
      if (ordinary) {
        if (!activeOperation.attemptId) setMessages(activeMessages)
        setPreferLocalMessages(false)
      } else {
        finishLocalStreamMessage(requestMode, false, true, duration)
      }
      setStreamingMessage(null)
      resetStreamRefs()
    }

    try {
      const payload = ordinary
        ? { message: content, operation_id: operationId,
          ...(requestedAnswerMode ? { answer_mode: requestedAnswerMode } : {}),
          ...(requestConversationId !== null ? { conversation_id: requestConversationId } : {}),
          ...(retry?.retryAttemptId ? { retry_attempt_id: retry.retryAttemptId } : {}) }
        : { message: content, conversation_id: requestConversationId, workspace_key: requestWorkspaceKey || undefined,
          operation_id: operationId,
          ...(requestConversationId === null && draftSourceScope?.workspaceKey === requestWorkspaceKey
            ? { source_document_ids: draftSourceScope.documentIds } : {}) }
      await chatApi.stream(requestMode, payload, {
          onStart: (id, attemptId) => { if (abortControllerRef.current !== controller) return; activeOperation.currentConversationId = id; activeOperation.attemptId = attemptId; setConversationId(id); upsertConversationCache(id, content, requestMode, requestWorkspaceKey, requestedAnswerMode); invalidateChatData(id); if (stopRequestedRef.current && attemptId) void requestStop(activeOperation, controller, attemptId) },
          onChunk: (chunk) => { if (abortControllerRef.current !== controller) return; streamContentRef.current += chunk; setStreamingMessage((prev) => (prev ? { ...prev, content: streamContentRef.current } : prev)) },
          onCitation: (citation) => { if (ordinary || abortControllerRef.current !== controller) return; streamCitationsRef.current = [...streamCitationsRef.current, citation] },
          onDone: (meta) => {
            if (abortControllerRef.current !== controller || (ordinary && stopInFlightRef.current)) return
            streamDone = true
            clearPendingOperation(operationId)
            if (meta.finalAnswer != null) {
              streamContentRef.current = meta.finalAnswer
            }
            streamKgHitsRef.current = meta.kgHits
            streamKgCitationsRef.current = meta.kgCitations
            const duration = streamDurationSeconds(streamStartRef.current, Date.now())
            streamStartRef.current = null
            setConversationId(meta.conversationId)
            const evidence = ordinary && requestedAnswerMode !== 'auto' ? {} : { citations: meta.citations.length ? meta.citations : streamCitationsRef.current,
              usedKnowledgeBase: meta.usedKnowledgeBase, fallbackReason: meta.fallbackReason, kgUsed: meta.kgUsed, kgHits: meta.kgHits,
              kgCitations: meta.kgCitations, evidenceMatrix: meta.evidenceMatrix, claimSupport: meta.claimSupport, retrievalSummary: meta.retrievalSummary, studyProcessing: meta.studyProcessing }
            appendAssistantMessage({ content: streamContentRef.current, mode: requestMode, answerMode: meta.answerMode, ...evidence, duration })
            upsertConversationCache(meta.conversationId, content, requestMode, requestWorkspaceKey, requestedAnswerMode)
            setStreamingMessage(null)
            resetStreamRefs()
            invalidateChatData(meta.conversationId)
          },
          onError: (error) => {
            if (abortControllerRef.current !== controller || stopInFlightRef.current || streamDone || handledError) return
            handledError = true
            if (isProtectedError(error.code)) {
              resetStreamRefs()
              closeCitation()
              if (error.code === 'ACCESS_CHANGED' || error.code === 'EVIDENCE_CHANGED') {
                setMessages((previous) => previous.filter((item) => item.role !== 'assistant'))
              }
              invalidateChatData(activeOperation.currentConversationId)
            }
            if (!ordinary && error.studyProcessing && error.code === 'INVALID_ANSWER_STRUCTURE') {
              setPreferLocalMessages(false)
              invalidateChatData(activeOperation.currentConversationId)
            }
            const readOrdinaryTerminal = ordinary && (error.code === 'OPERATION_CONFLICT' ||
              Boolean(activeOperation.attemptId) && ['MODEL_UNAVAILABLE', 'STOPPED', 'AUTHORIZATION_UNAVAILABLE'].includes(error.code) ||
              Boolean(retry?.retryAttemptId) && error.code === 'SESSION_REFRESHED')
            if (readOrdinaryTerminal || !isDefinitiveFailure(error.code, Boolean(activeOperation.attemptId))) {
              requireStatusCheck(error.code === 'PROVIDER_OUTCOME_UNKNOWN')
              if (readOrdinaryTerminal) recheckTerminal = true
              if (ordinary && memberFailureNotices[error.code]) setRequestNotice(memberFailureNotices[error.code])
              else message.error(error.message)
              return
            }
            clearPendingOperation(operationId)
            restoreDraft()
            setStreamingMessage(null)
            if (ordinary && !activeOperation.attemptId) {
              setMessages(activeMessages)
              setPreferLocalMessages(false)
            }
            if (!ordinary && (error.code === 'NO_MATCH' || error.code === 'NO_DOCUMENTS')) setUnmatchedQuestion(content)
            const nextStep = requestNextSteps[error.code]
            const bindingNotice = studyFailureNotice(error.studyProcessing)
            if (ordinary && memberFailureNotices[error.code]) setRequestNotice(memberFailureNotices[error.code])
            else if (!ordinary && bindingNotice) setRequestNotice(bindingNotice)
            else if (nextStep) setRequestNotice(`${error.message} ${nextStep}`)
            else if (!error.code.startsWith('GUEST_')) message.error(error.message)
          },
        },
        controller.signal,
      )
      if (!streamDone && !handledError && !controller.signal.aborted && !stopInFlightRef.current) requireStatusCheck()
    } catch (error) {
      if (!streamDone && !handledError && !controller.signal.aborted && !stopInFlightRef.current) {
        if (parseGuestError((error as { response?: { data?: unknown } }).response?.data)) {
          clearPendingOperation(operationId)
          restoreDraft()
          setStreamingMessage(null)
        } else {
          requireStatusCheck()
        }
      }
    } finally {
      const ownsRequest = abortControllerRef.current === controller
      if (ownsRequest && !stopInFlightRef.current) abortControllerRef.current = null
      if (activeOperationRef.current === activeOperation && !stopInFlightRef.current) activeOperationRef.current = null
      if (ownsRequest && !stopInFlightRef.current) {
        streamStartRef.current = null
        setIsSending(false)
        inputRef.current?.focus()
        if (recheckTerminal) void checkPendingOperation()
      }
    }
  }

  async function requestStop(operation: RetryOperation, controller: AbortController, attemptId: string) {
    if (stopInFlightRef.current) return
    stopInFlightRef.current = true
    try {
      const stopped = await chatApi.stopOperation(operation.operationId, attemptId)
      if (operation.mode === 'member-chat') setInput((current) => current || operation.content)
      if (stopped.partial_state === 'unconfirmed') message.warning('停止时末段交接未能确认，未确认内容不会恢复。')
      else if (stopped.partial_state === 'unavailable') message.warning('部分内容无法通过当前来源校验，已隐藏。')
      else if (stopped.partial_state === 'unknown') message.warning('部分内容状态未知，请查看会话记录。')
      controller.abort()
      if (abortControllerRef.current === controller) abortControllerRef.current = null
      if (activeOperationRef.current === operation) activeOperationRef.current = null
      setStreamingMessage(null); setIsSending(false); setPreferLocalMessages(false); resetStreamRefs()
      await checkPendingOperation()
    } catch {
      stopRequestedRef.current = false
      controller.abort()
      if (abortControllerRef.current === controller) abortControllerRef.current = null
      if (activeOperationRef.current === operation) activeOperationRef.current = null
      setStreamingMessage(null); setIsSending(false); setPreferLocalMessages(false); resetStreamRefs()
      message.warning('停止请求未确认，请检查上次回答状态。')
      setRecoveryPending(true)
      await checkPendingOperation()
    } finally { stopInFlightRef.current = false }
  }

  function stopStreaming() {
    const operation = activeOperationRef.current, controller = abortControllerRef.current
    if (!operation || !controller || stopInFlightRef.current) return
    stopRequestedRef.current = true
    if (operation.attemptId) void requestStop(operation, controller, operation.attemptId)
    else message.info('正在等待生成开始后发送停止请求。')
  }

  function dismissRecovery() {
    if (!canDismissRecovery || recoveryCheckRef.current || activeOperationRef.current) return
    const pendingId = readPendingOperation()?.operationId
    if (pendingId) clearPendingOperation(pendingId)
    recoveryDraftRef.current = null
    setCanDismissRecovery(false)
    setRecoveryPending(false)
    setRetryOperation(null)
    setRequestNotice('已结束状态检查。上次回答结果仍未知，请先查看会话，再决定是否发起新的提问。')
    inputRef.current?.focus()
  }

  function editMessage(content: string) {
    setInput((current) => current ? `${current}\n${content}` : content)
    requestAnimationFrame(() => inputRef.current?.focus())
  }

  function startNewChat() {
    if (streamingMessage || isSending) { message.warning('请先停止当前回答。'); return false }
    citationRequestRef.current += 1
    setRequestNotice(null); setUnmatchedQuestion(null); setRetryOperation(null); setConversationId(null); setMessages([]); setPreferLocalMessages(false); setSelectedCitation(null); setIsCitationDrawerOpen(false)
    inputRef.current?.focus()
    return true
  }

  function selectConversation(id: number) {
    if (streamingMessage || isSending) { message.warning('请先停止当前回答。'); return false }
    citationRequestRef.current += 1
    setRequestNotice(null); setUnmatchedQuestion(null); setRetryOperation(null); setConversationId(id); setMessages([]); setPreferLocalMessages(false); setSelectedCitation(null); setIsCitationDrawerOpen(false)
    return true
  }

  async function withVerifiedCitation<T>(citation: RAGCitation, onVerified: (verified: RAGCitation) => T): Promise<T | null> {
    const userId = useAuthStore.getState().user?.id
    if (!conversationId || userId == null) return null
    const request = ++citationRequestRef.current
    const isCurrent = () => request === citationRequestRef.current && useAuthStore.getState().user?.id === userId
    try {
      const verified = await chatApi.verifyCitation(conversationId, citation)
      if (!isCurrent()) return null
      if (!sameCitation(citation, verified)) throw new Error('Citation identity changed')
      return onVerified(verified)
    } catch {
      if (isCurrent()) {
        closeCitation()
        recheckHistory()
        message.warning('引用来源已不可访问。')
      }
      return null
    }
  }

  async function selectCitation(citation: RAGCitation, index: number, query?: string) {
    closeCitation()
    await withVerifiedCitation(citation, (verified) => {
      setSelectedCitation({ citation: verified, index, query })
      setIsCitationDrawerOpen(true)
    })
  }

  function verifyCitationOriginal(source: SelectedCitation) {
    if (!isCitationDrawerOpen || selectedCitation !== source) return Promise.resolve(null)
    return withVerifiedCitation(source.citation, (verified) => verified.content)
  }

  function closeCitation() {
    citationRequestRef.current += 1
    setSelectedCitation(null)
    setIsCitationDrawerOpen(false)
  }

  async function translateCitation(citation: RAGCitation) {
    if (!conversationId) return
    try {
      const readability = await chatApi.translateCitation(conversationId, citation)
      const apply = (items: LocalMessage[]) => items.map((item) => ({ ...item, citations: item.citations?.map((candidate) => sameCitation(candidate, citation) ? { ...candidate, readability } : candidate) }))
      setMessages(apply)
      setSelectedCitation((current) => current && sameCitation(current.citation, citation) ? { ...current, citation: { ...current.citation, readability } } : current)
      invalidateChatData(conversationId)
      return true
    } catch { setSelectedCitation(null); setIsCitationDrawerOpen(false); invalidateChatData(conversationId); message.error('引用来源已不可访问或暂未提供中文释义'); return false }
  }

  return {
    canRetry: Boolean(canSend && !recoveryPending && !historyCheckRequired && !isSending && retryOperation?.currentConversationId === conversationId && retryOperation.mode === mode && retryOperation.workspaceKey === selectedWorkspaceKey),
    retryLast: () => retryOperation && sendMessage(retryOperation.content, retryOperation),
    recoveryPending, checkPendingOperation, canDismissRecovery, dismissRecovery, noEvidenceQuestion, requestNotice: requestNotice ?? (isSending || historyCheckRequired ? null : savedNotice),
    historyCheckRequired, historyRequestFailed, historyChecking, recheckHistory,
    closeCitation, editMessage, input, inputRef, isComposingRef, isCitationDrawerOpen, isSending, messages, selectCitation,
    selectConversation, selectedCitation, setInput, setIsCitationDrawerOpen, sendMessage,
    startNewChat, stopStreaming, streamingMessage, translateCitation, verifyCitationOriginal, visibleMessages,
  }
}
