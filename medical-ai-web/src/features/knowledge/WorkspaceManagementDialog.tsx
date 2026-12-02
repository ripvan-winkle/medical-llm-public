import { Alert, App, Button, Empty, Modal, Space, Typography } from 'antd'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { isAxiosError } from 'axios'
import { useRef } from 'react'
import { useAuthStore } from '@/features/auth/authStore'
import { chatApi } from '@/shared/api/endpoints'
import type { ManagedWorkspace, WorkspaceStatus } from '@/shared/api/types'
import { StatusTag } from '@/shared/ui/StatusTag'

type Action = WorkspaceStatus | 'delete'

const actionLabels: Record<Action, string> = { active: '恢复', archived: '归档', delete: '删除' }
const actionDescriptions: Record<Action, string> = {
  active: '恢复后，拥有访问权限的成员可以继续使用此课题。',
  archived: '归档后课题退出可用课题列表，资料与历史会保留。',
  delete: '删除后无法恢复。只有没有资料或历史记录的课题可以删除。',
}

function workspaceError(error: unknown) {
  const response = isAxiosError<{ detail?: { code?: string } }>(error) ? error.response : undefined
  const status = response?.status
  if (status === 409 && response?.data?.detail?.code === 'WORKSPACE_NOT_EMPTY') return '课题已有资料或历史记录，无法删除。'
  if (status === 403 || status === 404) return '课题已不存在或你已无权管理。'
  return '暂时无法确认操作结果，请刷新后核对课题状态。'
}

export function WorkspaceManagementDialog({ open, onClose, onUnavailable }: {
  open: boolean
  onClose: () => void
  onUnavailable: (workspaceId: number) => void
}) {
  const user = useAuthStore((state) => state.user)
  const contentRef = useRef<HTMLDivElement>(null)
  const { message, modal } = App.useApp()
  const queryClient = useQueryClient()
  const managedWorkspaces = useQuery({
    queryKey: ['workspace-management', user?.id, user?.role, user?.team_value],
    queryFn: chatApi.listManagedWorkspaces,
    enabled: open && user?.is_active === true && user.is_guest === false,
    retry: false,
  })
  const change = useMutation({
    mutationFn: async ({ workspace, action }: { workspace: ManagedWorkspace; action: Action }) => {
      if (action === 'delete') await chatApi.deleteWorkspace(workspace.id)
      else await chatApi.setWorkspaceStatus(workspace.id, action)
    },
    onSuccess: (_, { workspace, action }) => {
      if (action !== 'active') onUnavailable(workspace.id)
      message.success(`课题已${actionLabels[action]}`)
      for (const key of ['workspaces', 'documents', 'dashboard', 'chat-document-search', 'chat-scope-documents', 'conversation-source-scope']) {
        void queryClient.invalidateQueries({ queryKey: [key] })
      }
    },
    onError: (error) => message.error(workspaceError(error)),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ['workspace-management'] }),
  })

  function confirm(workspace: ManagedWorkspace, action: Action) {
    const label = actionLabels[action]
    modal.confirm({
      title: `${label}课题「${workspace.display_name}」？`,
      content: actionDescriptions[action],
      autoFocusButton: 'cancel',
      okButtonProps: { danger: action === 'delete' },
      okText: label,
      cancelText: '取消',
      onOk: () => change.mutateAsync({ workspace, action }).catch(() => undefined),
      afterClose: () => {
        const content = contentRef.current
        if (content && !content.contains(document.activeElement)) content.focus()
      },
    })
  }

  return (
    <Modal title="课题管理" open={open} onCancel={onClose} footer={null} width={680} loading={managedWorkspaces.isPending} destroyOnHidden>
      <div ref={contentRef} tabIndex={-1}>
        {managedWorkspaces.isError ? (
          <Alert type="error" title="课题列表暂时无法读取" action={<Button size="small" onClick={() => void managedWorkspaces.refetch()}>重新读取</Button>} />
        ) : managedWorkspaces.data?.length ? (
          <>
            <Typography.Paragraph type="secondary">归档会保留资料与历史。只有空课题可删除。</Typography.Paragraph>
            <ul className="workspace-management-list" aria-label="可管理的课题">
              {managedWorkspaces.data.map((workspace) => {
                const active = workspace.status === 'active'
                return (
                  <li className="workspace-management-row" key={workspace.id}>
                    <div className="workspace-management-name">
                      <Typography.Text strong>{workspace.display_name}</Typography.Text>
                      {workspace.owner_username && <Typography.Text type="secondary">所有者 {workspace.owner_username}</Typography.Text>}
                    </div>
                    <Space wrap size={8}>
                      <StatusTag status={active ? 'success' : 'neutral'}>{active ? '使用中' : '已归档'}</StatusTag>
                      <Button size="small" disabled={change.isPending} onClick={() => confirm(workspace, active ? 'archived' : 'active')}>
                        {active ? '归档' : '恢复'}
                      </Button>
                      <Button size="small" danger disabled={!workspace.can_delete || change.isPending} onClick={() => confirm(workspace, 'delete')}>删除</Button>
                    </Space>
                  </li>
                )
              })}
            </ul>
          </>
        ) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有可管理的课题" />}
      </div>
    </Modal>
  )
}
