import { App, Button } from 'antd'
import { useMutation } from '@tanstack/react-query'
import { useNavigate } from 'react-router'
import { authApi } from '@/shared/api/endpoints'
import { useAuthStore } from './authStore'
import { parseGuestError } from './guestErrors'
import { useFeatures } from './useFeatures'

export function GuestLoginButton() {
  const features = useFeatures()
  const navigate = useNavigate()
  const { message } = App.useApp()
  const mutation = useMutation({
    mutationFn: authApi.guest,
    onSuccess: (data) => { useAuthStore.getState().setSession(data.access_token, data.user); navigate('/chat', { replace: true }) },
    onError: (error) => { if (!parseGuestError((error as { response?: { data?: unknown } }).response?.data)) message.error(error.message) },
  })
  return features.data?.guest_enabled ? <Button size="large" loading={mutation.isPending} onClick={() => mutation.mutate()}>游客体验</Button> : null
}
