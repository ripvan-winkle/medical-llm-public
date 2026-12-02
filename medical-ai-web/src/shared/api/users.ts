import { apiClient } from './client'
import type { CreateUserPayload, TeamValue, User, UserRole } from './types'

export const usersApi = {
  async create(payload: CreateUserPayload) {
    const { data } = await apiClient.post<User>('/api/v1/users', payload)
    return data
  },
  async list(params?: { team_value?: TeamValue; role?: UserRole; page?: number; page_size?: number }) {
    const { data } = await apiClient.get<unknown>('/api/v1/users', { params })
    if (!Array.isArray(data)) throw new TypeError('用户列表响应格式异常')
    return data as User[]
  },
  async update(userId: number, payload: { role?: UserRole; team_value?: TeamValue }) {
    const { data } = await apiClient.patch<User>(`/api/v1/users/${userId}`, payload)
    return data
  },
  async updateTeam(userId: number, teamValue: TeamValue) {
    const { data } = await apiClient.patch<User>(`/api/v1/users/${userId}/team`, { team_value: teamValue })
    return data
  },
}
