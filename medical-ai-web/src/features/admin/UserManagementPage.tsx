import { useMemo, useState } from 'react'
import { Alert, App, Button, Form, Input, Modal, Select, Switch, Table, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { Edit3, Plus, RefreshCw, ShieldCheck, Users } from 'lucide-react'
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { isAxiosError } from 'axios'
import { systemApi, usersApi } from '@/shared/api/endpoints'
import type { CreateUserPayload, TeamValue, UpdateUserPayload, User, UserRole } from '@/shared/api/types'
import { useAuthStore } from '@/features/auth/authStore'
import { formatDateTime, formatRoleLabel, formatTeamLabel } from '@/shared/lib/format'
import { EmptyState } from '@/shared/ui/EmptyState'
import { StatusTag } from '@/shared/ui/StatusTag'
import type { StatusType } from '@/shared/ui/StatusTag'
import { SurfaceCard } from '@/shared/ui/SurfaceCard'
import { Toolbar } from '@/shared/ui/Toolbar'

const roleOptions: { label: string; value: UserRole }[] = [
  { label: '用户', value: 'user' },
  { label: '管理员', value: 'admin' },
  { label: '超管', value: 'super_admin' },
]

function roleStatusType(role: UserRole): StatusType {
  if (role === 'user') return 'neutral'
  return 'info'
}

function teamStatusType(team: TeamValue): StatusType {
  return team === 'academic_research' ? 'info' : 'neutral'
}

const teamOptions: { label: string; value: TeamValue }[] = [
  { label: '学术研究', value: 'academic_research' },
  { label: '医药事务', value: 'medical_affairs' },
]

const teamFilterOptions: { label: string; value: TeamValue | 'all' }[] = [
  { label: '全部团队', value: 'all' },
  ...teamOptions,
]

const roleFilterOptions: { label: string; value: UserRole | 'all' }[] = [
  { label: '全部角色', value: 'all' },
  ...roleOptions,
]

interface CreateUserForm {
  username: string
  password: string
  confirmPassword: string
  role: UserRole
  team_value: TeamValue
}

const userPageSize = 50

function editUserError(error: unknown, isSuperAdmin: boolean) {
  const status = isAxiosError(error) ? error.response?.status : undefined
  if (isSuperAdmin && error instanceof Error && error.message.includes('唯一的超级管理员')) return error.message
  if (status === 403 || status === 404) return '该用户已不可编辑，请刷新列表后确认权限。'
  if (status === 409) return '用户信息已变化，请重新打开编辑。'
  return '暂时无法确认更新结果，请刷新后核对。'
}

export function UserManagementPage() {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const currentUser = useAuthStore((state) => state.user)
  const isSuperAdmin = currentUser?.role === 'super_admin'
  const canListUsers = isSuperAdmin || currentUser?.role === 'admin'
  const [teamFilter, setTeamFilter] = useState<TeamValue | 'all'>('all')
  const [roleFilter, setRoleFilter] = useState<UserRole | 'all'>('all')
  const [createModalOpen, setCreateModalOpen] = useState(false)
  const [editingUser, setEditingUser] = useState<User | null>(null)
  const [createForm] = Form.useForm<CreateUserForm>()
  const [editForm] = Form.useForm<{ role?: UserRole; team_value: TeamValue }>()
  const effectiveRole = isSuperAdmin ? roleFilter : 'user'
  const usersQuery = useInfiniteQuery({
    enabled: canListUsers,
    queryKey: ['admin-users', currentUser?.id, currentUser?.role, teamFilter, effectiveRole],
    queryFn: ({ pageParam }) => usersApi.list({
      page: pageParam,
      page_size: userPageSize,
      ...(teamFilter === 'all' ? {} : { team_value: teamFilter }),
      ...(effectiveRole === 'all' ? {} : { role: effectiveRole }),
    }),
    initialPageParam: 1,
    getNextPageParam: (lastPage, _pages, pageNumber) => lastPage.length === userPageSize ? pageNumber + 1 : undefined,
  })

  const guestQuery = useQuery({ queryKey: ['guest-access'], queryFn: systemApi.guestAccess })
  const guestMutation = useMutation({
    mutationFn: systemApi.setGuestAccess,
    onSuccess: (data) => { queryClient.setQueryData(['guest-access'], data); void queryClient.invalidateQueries({ queryKey: ['features'] }); message.success('游客入口已更新') },
    onError: (error) => message.error(error.message),
  })

  const users = useMemo(() => {
    if (!canListUsers || usersQuery.isError) return []
    const loaded = usersQuery.data?.pages.flat() ?? []
    return isSuperAdmin ? loaded : loaded.filter((item) => item.role === 'user' && item.is_guest !== true)
  }, [canListUsers, isSuperAdmin, usersQuery.data, usersQuery.isError])
  const stats = useMemo(() => ({
    total: users.length,
    superAdmin: users.filter((item) => item.role === 'super_admin').length,
    admin: users.filter((item) => item.role === 'admin').length,
    member: users.filter((item) => item.role === 'user').length,
  }), [users])

  const createUserMutation = useMutation({
    mutationFn: (payload: CreateUserPayload) => usersApi.create(payload),
    onSuccess: () => {
      message.success('用户创建成功')
      setCreateModalOpen(false)
      createForm.resetFields()
      queryClient.invalidateQueries({ queryKey: ['admin-users'] })
    },
    onError: (error) => {
      const msg = error instanceof Error ? error.message : '创建失败'
      message.error(msg.includes('409') || msg.toLowerCase().includes('already') ? '用户名已存在' : msg)
    },
  })

  function closeEditor() {
    editForm.resetFields()
    setEditingUser(null)
  }

  const updateUserMutation = useMutation({
    mutationFn: async ({ target, payload }: { target: User; payload: UpdateUserPayload }) => {
      if (isSuperAdmin) return usersApi.update(target.id, payload)
      if (currentUser?.role === 'admin' && target.role === 'user' && target.is_guest !== true && payload.team_value) {
        return usersApi.updateTeam(target.id, payload.team_value)
      }
      throw new Error('用户权限已变化')
    },
    onSuccess: (_, variables) => {
      const changes = []
      if (variables.payload.role) changes.push('角色')
      if (variables.payload.team_value) changes.push('团队')
      message.success(`${changes.join('、')}已更新`)
      closeEditor()
      void queryClient.invalidateQueries({ queryKey: ['admin-users'] })
      void queryClient.invalidateQueries({ queryKey: ['workspace-management'] })
    },
    onError: (error) => {
      closeEditor()
      message.error(editUserError(error, isSuperAdmin))
      void queryClient.invalidateQueries({ queryKey: ['admin-users'] })
    },
  })

  const columns: ColumnsType<User> = [
    { title: '用户名', dataIndex: 'username', render: (value) => <Typography.Text strong>{value}</Typography.Text> },
    ...(isSuperAdmin ? [{
      title: '角色',
      dataIndex: 'role',
      width: 105,
      render: (role: UserRole) => (
        <StatusTag status={roleStatusType(role)} icon={role === 'super_admin' ? <ShieldCheck size={12} /> : undefined}>
          {formatRoleLabel(role)}
        </StatusTag>
      ),
    }] : []),
    {
      title: '团队',
      dataIndex: 'team_value',
      width: 112,
      render: (team: TeamValue) => <StatusTag status={teamStatusType(team)}>{formatTeamLabel(team)}</StatusTag>,
    },
    { title: '注册时间', dataIndex: 'created_at', width: 180, responsive: ['md'], render: formatDateTime },
    {
      title: '操作',
      width: 104,
      fixed: 'right',
      render: (_, record) => (
        <Button
          type="link"
          size="small"
          aria-label={`${isSuperAdmin ? '编辑用户' : '调整团队'} ${record.username}`}
          icon={<Edit3 size={14} />}
          onClick={() => {
            setEditingUser(record)
            editForm.setFieldsValue({ role: record.role, team_value: record.team_value })
          }}
        >
          {isSuperAdmin ? '编辑' : '调整团队'}
        </Button>
      ),
    },
  ]

  return (
    <div className="studio-page user-management-page">
      <section className="studio-page-head compact user-head-compact">
        <div>
          <Typography.Title level={2}>用户与权限管理</Typography.Title>
          <Typography.Paragraph>{isSuperAdmin ? '管理成员角色和团队。' : '查看两个团队的普通成员并调整其所属团队。'}</Typography.Paragraph>
        </div>
        <StatusTag status="info" icon={<ShieldCheck size={15} />}>管理员设置</StatusTag>
      </section>

      <SurfaceCard title="游客入口">
        <Switch aria-label="开放游客体验" checked={guestQuery.data?.enabled ?? false} loading={guestQuery.isLoading || guestMutation.isPending} disabled={guestQuery.isError} onChange={(enabled) => guestMutation.mutate(enabled)} />
        <Typography.Text> 开放游客体验</Typography.Text>
        {guestQuery.isError ? <Alert type="error" title="游客设置加载失败" action={<Button onClick={() => void guestQuery.refetch()}>重试</Button>} /> : null}
        {guestQuery.data?.updated_at ? <Typography.Paragraph type="secondary">最近更新：{formatDateTime(guestQuery.data.updated_at)}</Typography.Paragraph> : null}
      </SurfaceCard>

      {canListUsers && <>
      <SurfaceCard
        className="user-management-card"
        icon={<Users size={15} />}
        title="平台成员"
        description={isSuperAdmin ? `已加载 ${stats.total} 位成员 · 超管 ${stats.superAdmin} · 管理员 ${stats.admin} · 普通成员 ${stats.member}` : undefined}
        bodyStyle={{ padding: 0 }}
      >
        <Toolbar
          className="user-management-toolbar-bar"
          left={(
            <>
              <div className="user-management-filter">
                <Typography.Text type="secondary">团队</Typography.Text>
                <Select
                  className="user-team-filter"
                  aria-label="按团队筛选"
                  value={teamFilter}
                  options={teamFilterOptions}
                  onChange={(value) => setTeamFilter(value)}
                />
              </div>
              {isSuperAdmin && <div className="user-management-filter">
                <Typography.Text type="secondary">角色</Typography.Text>
                <Select
                  className="user-role-filter"
                  aria-label="按角色筛选"
                  value={roleFilter}
                  options={roleFilterOptions}
                  onChange={(value) => setRoleFilter(value)}
                />
              </div>}
            </>
          )}
          right={(
            <>
              <Button
                icon={<RefreshCw size={16} />}
                loading={usersQuery.isFetching}
                onClick={() => void usersQuery.refetch()}
              >
                刷新
              </Button>
              {isSuperAdmin && (
                <Button icon={<Plus size={16} />} type="primary" onClick={() => setCreateModalOpen(true)}>
                  添加用户
                </Button>
              )}
            </>
          )}
        />
        {usersQuery.isError ? (
          <Alert
            type="error"
            showIcon
            title="用户列表加载失败"
            description="请刷新后重试。"
          />
        ) : null}
        <Table
          className="user-management-table"
          columns={columns}
          dataSource={users}
          loading={usersQuery.isLoading}
          locale={{
            emptyText: (
              <EmptyState
                icon={<Users size={24} />}
                title="没有匹配的用户"
                description={isSuperAdmin ? '调整团队或角色筛选后重试。' : '调整团队筛选后重试。'}
              />
            ),
          }}
          pagination={{ pageSize: 10, showSizeChanger: false }}
          rowKey="id"
          scroll={{ x: isSuperAdmin ? 600 : 285 }}
          footer={usersQuery.hasNextPage ? () => <Button size="small" loading={usersQuery.isFetchingNextPage} onClick={() => void usersQuery.fetchNextPage()}>加载更多成员</Button> : undefined}
        />
      </SurfaceCard>

      {isSuperAdmin && <Modal
        title="添加用户"
        open={createModalOpen}
        confirmLoading={createUserMutation.isPending}
        onOk={() => createForm.submit()}
        onCancel={() => {
          setCreateModalOpen(false)
          createForm.resetFields()
        }}
        okText="创建"
        cancelText="取消"
        width={440}
      >
        <Form
          form={createForm}
          layout="vertical"
          requiredMark={false}
          initialValues={{ role: 'user', team_value: 'academic_research' }}
          onFinish={(values: CreateUserForm) => {
            createUserMutation.mutate({
              username: values.username,
              password: values.password,
              role: values.role,
              team_value: values.team_value,
            })
          }}
        >
          <Form.Item
            label="用户名"
            name="username"
            rules={[
              { required: true, message: '请输入用户名' },
              { min: 3, message: '至少 3 个字符' },
              { max: 64, message: '最多 64 个字符' },
            ]}
          >
            <Input placeholder="请输入用户名" autoComplete="off" />
          </Form.Item>
          <Form.Item
            label="密码"
            name="password"
            rules={[
              { required: true, message: '请输入密码' },
              { min: 6, message: '至少 6 个字符' },
            ]}
          >
            <Input.Password placeholder="请输入密码" autoComplete="new-password" />
          </Form.Item>
          <Form.Item
            label="确认密码"
            name="confirmPassword"
            dependencies={['password']}
            rules={[
              { required: true, message: '请再次输入密码' },
              ({ getFieldValue }) => ({
                validator(_, value) {
                  if (!value || getFieldValue('password') === value) return Promise.resolve()
                  return Promise.reject(new Error('两次密码不一致'))
                },
              }),
            ]}
          >
            <Input.Password placeholder="请再次输入密码" autoComplete="new-password" />
          </Form.Item>
          <Form.Item label="角色" name="role" rules={[{ required: true }]}>
            <Select options={roleOptions} />
          </Form.Item>
          <Form.Item label="团队" name="team_value" rules={[{ required: true }]}>
            <Select options={teamOptions} />
          </Form.Item>
        </Form>
      </Modal>}

      <Modal
        title={`${isSuperAdmin ? '编辑用户' : '调整团队'} · ${editingUser?.username ?? ''}`}
        open={Boolean(editingUser)}
        confirmLoading={updateUserMutation.isPending}
        closable={!updateUserMutation.isPending}
        mask={{ closable: !updateUserMutation.isPending }}
        keyboard={!updateUserMutation.isPending}
        onOk={() => editForm.submit()}
        onCancel={() => { if (!updateUserMutation.isPending) closeEditor() }}
        okText="保存"
        cancelText="取消"
        width={440}
      >
        <Form
          form={editForm}
          layout="vertical"
          requiredMark={false}
          onFinish={(values: { role?: UserRole; team_value: TeamValue }) => {
            if (!editingUser || updateUserMutation.isPending) return
            const payload: UpdateUserPayload = {}
            if (isSuperAdmin && values.role !== editingUser.role) payload.role = values.role
            if (values.team_value !== editingUser.team_value) payload.team_value = values.team_value
            if (payload.role || payload.team_value) updateUserMutation.mutate({ target: editingUser, payload })
            else closeEditor()
          }}
        >
          {isSuperAdmin && <Form.Item label="角色" name="role" rules={[{ required: true }]}>
            <Select options={roleOptions} />
          </Form.Item>}
          <Form.Item label="团队" name="team_value" rules={[{ required: true }]}>
            <Select options={teamOptions} />
          </Form.Item>
        </Form>
      </Modal>
      </>}
    </div>
  )
}
