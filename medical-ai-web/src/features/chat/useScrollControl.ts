import { useEffect, useRef } from 'react'
import type { LocalMessage } from './chatTypes'

export function useScrollControl({
  streamingMessage,
  visibleMessages,
}: {
  streamingMessage: LocalMessage | null
  visibleMessages: LocalMessage[]
}) {
  const threadRef = useRef<HTMLElement | null>(null)
  const endRef = useRef<HTMLDivElement | null>(null)
  const shouldAutoScrollRef = useRef(true)
  const userScrollLockRef = useRef(false)
  const hasMessages = visibleMessages.length > 0

  function isThreadNearBottom(element: HTMLElement) {
    return element.scrollHeight - element.scrollTop - element.clientHeight < 48
  }

  function scrollThreadToBottom(behavior: ScrollBehavior) {
    const thread = threadRef.current
    if (thread) {
      thread.scrollTo({ top: thread.scrollHeight - thread.clientHeight, behavior })
      return
    }
    endRef.current?.scrollIntoView({ behavior, block: 'end' })
  }

  function handleThreadUserScrollStart() {
    userScrollLockRef.current = true
  }

  function pauseAutoScroll() {
    shouldAutoScrollRef.current = false
    userScrollLockRef.current = true
  }

  function preserveThreadScrollPosition() {
    const thread = threadRef.current
    if (!thread) return
    const scrollTop = thread.scrollTop
    pauseAutoScroll()
    window.setTimeout(() => {
      if (threadRef.current === thread) thread.scrollTop = scrollTop
    }, 0)
  }

  function handleThreadScroll() {
    const thread = threadRef.current
    if (!thread) return
    if (isThreadNearBottom(thread)) {
      shouldAutoScrollRef.current = true
      userScrollLockRef.current = false
      return
    }
    if (userScrollLockRef.current) {
      shouldAutoScrollRef.current = false
    }
  }

  useEffect(() => {
    if (!shouldAutoScrollRef.current) return
    window.requestAnimationFrame(() => scrollThreadToBottom('auto'))
  }, [streamingMessage, visibleMessages])

  useEffect(() => {
    const handleResize = () => {
      if (!shouldAutoScrollRef.current) return
      window.requestAnimationFrame(() => scrollThreadToBottom('auto'))
    }

    window.addEventListener('resize', handleResize)
    return () => window.removeEventListener('resize', handleResize)
  }, [])

  useEffect(() => {
    const thread = threadRef.current
    const content = endRef.current?.parentElement
    if (!thread || !content || typeof ResizeObserver === 'undefined') return

    const observer = new ResizeObserver(() => {
      window.requestAnimationFrame(() => {
        if (shouldAutoScrollRef.current) scrollThreadToBottom('auto')
      })
    })

    observer.observe(thread)
    observer.observe(content)
    return () => observer.disconnect()
  }, [hasMessages])

  function resetScrollState() {
    shouldAutoScrollRef.current = true
    userScrollLockRef.current = false
  }

  return {
    endRef,
    handleThreadScroll,
    handleThreadUserScrollStart,
    pauseAutoScroll,
    preserveThreadScrollPosition,
    resetScrollState,
    scrollThreadToBottom,
    shouldAutoScrollRef,
    threadRef,
    userScrollLockRef,
  }
}
