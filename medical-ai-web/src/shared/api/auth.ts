import { apiClient } from './client'
import type { LoginPayload, RegisterPayload, TokenResponse, User } from './types'

export const authApi = {
  async guest() { return (await apiClient.post<TokenResponse>('/api/v1/auth/guest')).data },
  async login(payload: LoginPayload) {
    const { data } = await apiClient.post<TokenResponse>('/api/v1/login', payload)
    return data
  },
  async register(payload: RegisterPayload) {
    const { data } = await apiClient.post<User>('/api/v1/register', payload)
    return data
  },
  async me() {
    const { data } = await apiClient.get<User>('/api/v1/auth/me')
    return data
  },
  async refresh() {
    const { data } = await apiClient.post<TokenResponse>('/api/v1/auth/refresh')
    return data
  },
  async logout() {
    await apiClient.post('/api/v1/auth/logout')
  },
}
