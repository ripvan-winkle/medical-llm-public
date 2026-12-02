import { apiClient } from './client'
import type { FeedbackPayload, FeedbackSubmitResponse } from './types'

export const feedbackApi = {
  async submit(payload: FeedbackPayload) {
    const { data } = await apiClient.post<FeedbackSubmitResponse>('/api/v1/feedback', payload)
    return data
  },
}
