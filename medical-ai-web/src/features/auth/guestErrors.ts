import { create } from 'zustand'
import { createGuestNoticeController } from './guestPolicy'
import type { GuestError } from './guestPolicy'
export { parseGuestError } from './guestPolicy'

export const useGuestNotice = create<{ notice: GuestError | null }>(() => ({ notice: null }))
export const guestNoticeController = createGuestNoticeController((notice) => useGuestNotice.setState({ notice }))
export const handleGuestError = guestNoticeController.handle
