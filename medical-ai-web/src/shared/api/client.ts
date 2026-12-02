import axios from 'axios'
import { guestNoticeController, handleGuestError } from '@/features/auth/guestErrors'
import { useAuthStore } from '@/features/auth/authStore'
import type { TokenResponse } from './types'

const configuredApiBaseUrl = import.meta.env.VITE_API_BASE_URL
const API_BASE_URL = configuredApiBaseUrl === '.' || configuredApiBaseUrl === './'
  ? ''
  : configuredApiBaseUrl || ''

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 120_000,
  withCredentials: true,
})

let refreshPromise: Promise<string> | null = null

type ApiErrorPayload = {
  detail?: string | string[] | { code?: string; message?: string }
  errormessage?: string
  message?: string
  errors?: string[]
}

export function extractApiErrorMessage(payload: unknown): string | null {
  if (!payload || typeof payload !== 'object') return null

  const { detail, errormessage, message, errors } = payload as ApiErrorPayload

  if (typeof errormessage === 'string' && errormessage.trim()) return errormessage.trim()
  if (typeof message === 'string' && message.trim()) return message.trim()
  if (detail && typeof detail === 'object' && !Array.isArray(detail) && typeof detail.message === 'string') return detail.message
  if (typeof detail === 'string' && detail.trim()) return detail.trim()
  if (Array.isArray(detail) && detail.length > 0) return detail.join('；')
  if (Array.isArray(errors) && errors.length > 0) return errors.join('；')

  return null
}

apiClient.interceptors.request.use((config) => {
  ;(config as typeof config & { _guestEpoch: number })._guestEpoch = guestNoticeController.epoch()
  const token = useAuthStore.getState().token
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error.config
    if (originalRequest?._guestEpoch !== undefined && originalRequest._guestEpoch !== guestNoticeController.epoch()) return Promise.reject(error)
    const requestUrl = String(originalRequest?.url ?? '')
    const authStore = useAuthStore.getState()
    const apiErrorMessage = extractApiErrorMessage(error.response?.data)

    if (apiErrorMessage) {
      error.message = apiErrorMessage
    }

    if (handleGuestError(error.response?.data)) return Promise.reject(error)

    if (error.response?.status === 401 && /^\/api\/v1\/(?:member-chat|rag-chat)(?:\/stream)?(?:\?|$)/.test(requestUrl)) return Promise.reject(error)

    const isAuthRequest = requestUrl.includes('/api/v1/auth/guest')
      || requestUrl.includes('/api/v1/auth/refresh')
      || requestUrl.includes('/api/v1/auth/logout')
      || requestUrl.includes('/api/v1/login')

    if (
      error.response?.status === 401
      && originalRequest
      && !originalRequest._retry
      && !isAuthRequest
      && authStore.initialized
    ) {
      originalRequest._retry = true
      refreshPromise ??= apiClient
        .post<TokenResponse>('/api/v1/auth/refresh')
        .then(({ data }) => {
          if (originalRequest._guestEpoch !== guestNoticeController.epoch()) throw new Error('会话已切换')
          useAuthStore.getState().setSession(data.access_token, data.user)
          return data.access_token
        })
        .finally(() => {
          refreshPromise = null
        })
      try {
        const token = await refreshPromise
        originalRequest.headers.Authorization = `Bearer ${token}`
        return apiClient(originalRequest)
      } catch (refreshError) {
        if (originalRequest._guestEpoch !== guestNoticeController.epoch()) return Promise.reject(error)
        if (!handleGuestError((refreshError as { response?: { data?: unknown } }).response?.data)) useAuthStore.getState().clearSession()
      }
    } else if (error.response?.status === 401) {
      if (authStore.initialized) {
        useAuthStore.getState().clearSession()
      }
    }
    return Promise.reject(error)
  },
)

export function getApiBaseUrl() {
  return API_BASE_URL
}
