import { Modal } from 'antd'
import { useNavigate } from 'react-router'
import { useAuthStore } from './authStore'
import { guestNoticeController, useGuestNotice } from './guestErrors'

export function GuestNotice() {
  const notice = useGuestNotice((state) => state.notice)
  const navigate = useNavigate()
  const acknowledge = () => {
    if (notice?.code === 'GUEST_EXPIRED') {
      useAuthStore.getState().clearSession()
      navigate('/login', { replace: true })
    }
    guestNoticeController.acknowledge()
  }
  return <Modal open={Boolean(notice)} title={notice?.code === 'GUEST_EXPIRED' ? '游客体验已到期' : '游客体验提示'} closable={false} maskClosable={false} keyboard={false} onOk={acknowledge} okText="知道了" cancelButtonProps={{ style: { display: 'none' } }}><p>{notice?.message}</p></Modal>
}
