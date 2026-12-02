import type { MutableRefObject, ReactNode, RefObject } from 'react'
import { Button, Input, Tooltip, Typography } from 'antd'
import type { TextAreaRef } from 'antd/es/input/TextArea'
import { BookOpen, Send, Square, TriangleAlert } from 'lucide-react'

interface ChatComposerProps {
  input: string
  isSending: boolean
  isStreaming: boolean
  sendDisabled: boolean
  inputRef: RefObject<TextAreaRef | null>
  isComposingRef: MutableRefObject<boolean>
  onInputChange: (value: string) => void
  onSend: () => void
  onStop: () => void
  modeLabel?: string
  onSwitchMode?: () => void
  modeSwitchDisabled?: boolean
  notice: string | null
  noticeActions?: ReactNode
  sourceScope?: { open: boolean; disabled: boolean; summary: string | null; onOpen: () => void }
}

export function ChatComposer({
  input,
  isSending,
  isStreaming,
  sendDisabled,
  inputRef,
  isComposingRef,
  onInputChange,
  onSend,
  onStop,
  modeLabel,
  onSwitchMode,
  modeSwitchDisabled,
  notice,
  noticeActions,
  sourceScope,
}: ChatComposerProps) {
  const canSend = input.trim().length > 0 && !isSending && !isStreaming && !sendDisabled

  return (
    <section aria-label="问答输入区" className="chat-composer-shell">
      <div className="chat-composer">
        <Input.TextArea
          autoSize={{ minRows: 1, maxRows: 5 }}
          className="chat-console-input"
          disabled={isStreaming}
          onChange={(event) => onInputChange(event.target.value)}
          onCompositionEnd={() => {
            isComposingRef.current = false
          }}
          onCompositionStart={() => {
            isComposingRef.current = true
          }}
          onPressEnter={(event) => {
            if (isComposingRef.current) return
            if (!event.shiftKey) {
              event.preventDefault()
              if (!canSend) return
              onSend()
            }
          }}
          placeholder="请输入医疗科研问题..."
          ref={inputRef}
          value={input}
        />
        {(notice || noticeActions) && <div className="chat-composer-notice">
          {notice && <span role="status">{notice}</span>}
          {noticeActions}
        </div>}
        <div className="chat-composer-footer">
          <div className="chat-composer-meta">
            {(modeLabel || sourceScope) && <div className="chat-composer-controls">
              {modeLabel && (onSwitchMode
                ? <Button className="chat-composer-mode" size="small" onClick={onSwitchMode} disabled={modeSwitchDisabled}
                    aria-label={`当前${modeLabel}，切换回答方式`}>{modeLabel}</Button>
                : <span className="chat-composer-mode">{modeLabel}</span>)}
              {sourceScope && <div className="chat-collection-scope">
                <Button className="chat-topic-button" icon={<BookOpen size={14} />} type="text"
                  disabled={sourceScope.disabled} onClick={sourceScope.onOpen}
                  aria-haspopup="dialog" aria-expanded={sourceScope.open}>使用资料</Button>
                {sourceScope.summary && <Typography.Text className="chat-topic-button-label" title={sourceScope.summary}>
                  {sourceScope.summary}
                </Typography.Text>}
              </div>}
            </div>}
            <Typography.Text className="chat-disclaimer chat-inline-alert">
              <TriangleAlert size={14} /> 回答仅供健康科普参考，诊疗决策请咨询专业医生。
            </Typography.Text>
          </div>
          <div className="chat-composer-actions">
            <Tooltip title="停止生成">
              <Button aria-label="停止生成" className={`chat-stop-button${isStreaming ? "" : " chat-stop-button-hidden"}`} icon={<Square size={15} />}
                disabled={!isStreaming} onClick={onStop} />
            </Tooltip>
            <Tooltip title="发送">
              <Button
                aria-label="发送"
                className="chat-send-button"
                disabled={!canSend}
                icon={<Send size={17} />}
                loading={isSending}
                onClick={onSend}
                shape="circle"
                type="primary"
              />
            </Tooltip>
          </div>
        </div>
      </div>
    </section>
  )
}
