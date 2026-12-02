import { apiClient } from './client'
import type { HealthResponse } from './types'

export const systemApi = {
  async features() { return (await apiClient.get<{ guest_enabled: boolean; member_chat_enabled?: boolean; protected_rag_enabled?: boolean; academic_team_auto_chat_enabled?: boolean; evidence_review_enabled?: boolean }>('/api/v1/features')).data },
  async guestAccess() { return (await apiClient.get<{ enabled: boolean; updated_at: string | null; updated_by: number | null }>('/api/v1/admin/guest-access')).data },
  async setGuestAccess(enabled: boolean) { return (await apiClient.patch<{ enabled: boolean; updated_at: string | null; updated_by: number | null }>('/api/v1/admin/guest-access', { enabled })).data },
  async latestEvaluation() { return (await apiClient.get<{ evaluated_at: string; dataset: string; corpus: string; model: string; configuration: string; sample_count: number; metrics: Record<string, number>; source: string } | null>('/api/v1/evaluations/latest')).data },
  async health(checkDependencies = false) {
    const { data } = await apiClient.get<HealthResponse>('/health', { params: { check_dependencies: checkDependencies } })
    return data
  },
}
