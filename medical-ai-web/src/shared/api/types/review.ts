import type { ReviewAnswer, ReviewClaim, ReviewResult, ReviewSource } from '@/features/chat/reviewState'
export interface ReviewSnapshot { answer: ReviewAnswer; claims: ReviewClaim[]; sources: ReviewSource[] }
export interface ReviewOperation { operation_id: string; state: 'running' | 'complete' | 'failed' | 'interrupted'; attempt_id: string; upstream_unknown: boolean; error_code: string | null; answer?: ReviewAnswer; claims?: ReviewClaim[]; sources?: ReviewSource[]; result?: ReviewResult }
