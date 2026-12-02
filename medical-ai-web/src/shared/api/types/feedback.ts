import type { RAGCitation } from './knowledge'
export type MessageFeedbackReason = 'inaccurate_citation' | 'irrelevant_answer' | 'outdated_info' | 'other'
export interface MessageFeedback { rating: 'helpful' | 'unhelpful'; reason?: MessageFeedbackReason; timestamp: string }
export interface FeedbackPayload { feedback_type: 'positive' | 'negative'; question: string; answer: string; citations?: RAGCitation[] | null; chat_mode?: 'agent' | 'rag' | 'direct' | string | null; conversation_id?: number | null; message_id?: number | null }
export interface FeedbackSubmitResponse { id: number }
