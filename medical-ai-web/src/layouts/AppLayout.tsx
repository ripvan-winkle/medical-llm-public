import { useMemo, useState } from 'react'
import { Avatar, Button, Drawer, Dropdown, Layout, Menu, Space, Tag, Typography } from 'antd'
import { BarChart3, Bell, CloudUpload, LogOut, MessageSquare, PanelLeftClose, PanelLeftOpen, ShieldCheck, Users } from 'lucide-react'
import { Outlet, useLocation, useNavigate } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { authApi, systemApi } from '@/shared/api/endpoints'
import { useAuthStore } from '@/features/auth/authStore'
import { formatHealthStatus } from '@/shared/lib/format'
import { useIsMobileViewport } from '@/shared/lib/useIsMobileViewport'

const { Header, Sider, Content } = Layout

export function AppLayout() {
  const location = useLocation()
  const navigate = useNavigate()
  const user = useAuthStore((state) => state.user)
  const clearSession = useAuthStore((state) => state.clearSession)
  const [collapsed, setCollapsed] = useState(false)
  const [isMobileNavOpen, setIsMobileNavOpen] = useState(false)
  const isMobileNav = useIsMobileViewport(768)

  const healthQuery = useQuery({
    queryKey: ['system-health'],
    queryFn: () => systemApi.health(false),
    refetchInterval: 60_000,
  })

  const selectedKey = useMemo(() => {
    if (location.pathname.startsWith('/chat')) return '/chat'
    if (location.pathname.startsWith('/knowledge')) return '/knowledge'
    // V2.3 D1: /history 已归并到聊天侧边栏，旧路径映射到 /chat 高亮
    if (location.pathname.startsWith('/history')) return '/chat'
    if (location.pathname.startsWith('/admin/users')) return '/admin/users'
    return '/home'
  }, [location.pathname])

  const statusHealthy = healthQuery.data?.status === 'healthy'
  const menuItems = useMemo(
    () => [
      ...(!user?.is_guest ? [{ key: '/home', icon: <BarChart3 size={16} />, label: '首页' }] : []),
      { key: '/chat', icon: <MessageSquare size={16} />, label: '研究问答' },
      ...(!user?.is_guest ? [{ key: '/knowledge', icon: <CloudUpload size={16} />, label: '研究资料' }] : []),
      // V2.3 D1: 历史会话菜单项已移除，历史在聊天侧边栏查看
      ...(!user?.is_guest && (user?.role === 'super_admin' || user?.role === 'admin')
        ? [{ key: '/admin/users', icon: <Users size={16} />, label: '用户与权限管理' }]
        : []),
    ],
    [user?.role, user?.is_guest],
  )

  const handleNavigate = (key: string) => {
    navigate(key)
    if (isMobileNav) setIsMobileNavOpen(false)
  }

  return (
    <Layout className={`app-shell ${collapsed ? 'app-shell-collapsed' : ''}`}>
      {!isMobileNav ? (
        <Sider
          className="app-sider"
          breakpoint="lg"
          collapsed={collapsed}
          collapsedWidth={72}
          collapsible
          onBreakpoint={(broken) => setCollapsed(broken)}
          trigger={null}
          width={236}
        >
          <div className="app-logo">
            <span className="app-logo-mark">
              <ShieldCheck size={18} />
            </span>
            {!collapsed ? <span>Medical AI RAG</span> : null}
          </div>
          <Menu
            theme="light"
            mode="inline"
            selectedKeys={[selectedKey]}
            items={menuItems}
            onClick={(item) => handleNavigate(item.key)}
          />
          <div className="app-sider-footer">
            <Button
              className="app-collapse-button"
              aria-label={collapsed ? '展开导航栏' : '收起导航栏'}
              icon={collapsed ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}
              onClick={() => setCollapsed((value) => !value)}
              type="text"
            >
              {collapsed ? null : null}
            </Button>
          </div>
        </Sider>
      ) : null}
      <Layout className={`app-main-layout ${isMobileNav ? 'app-main-layout-mobile' : ''}`}>
        <Header className={`app-header ${isMobileNav ? 'app-header-mobile' : ''}`}>
          <div className="app-header-left">
            {isMobileNav ? (
              <Button
                className="app-mobile-nav-button"
                aria-label="打开导航菜单"
                icon={<PanelLeftOpen size={18} />}
                onClick={() => setIsMobileNavOpen(true)}
                type="text"
              />
            ) : null}
            <Typography.Text className="app-header-title" onClick={() => navigate('/home')}>
              科研工作台
            </Typography.Text>
          </div>
          <div className="app-header-center" />
          <div className="app-header-right">
            <span className="app-header-divider" />
            <Button aria-label="通知" className="app-bell-button" type="text" icon={<Bell size={18} />} />
            <Dropdown
              placement="bottomRight"
              trigger={['hover']}
              menu={{
                items: [
                  {
                    key: 'profile',
                    disabled: true,
                    label: (
                      <div className="app-user-card">
                        <Space align="center" size={10}>
                          <Avatar className="app-user-avatar" size={36}>
                            {(user?.username ?? 'WK').slice(0, 2).toUpperCase()}
                          </Avatar>
                          <div>
                            <Typography.Text strong>{user?.username ?? '用户'}</Typography.Text>
                            <Typography.Text type="secondary">医疗科研工作区</Typography.Text>
                          </div>
                        </Space>
                        <Space wrap size={6}>
                          <Tag color="blue">{user?.is_guest ? '游客' : '研究成员'}</Tag>
                          <Tag color={statusHealthy ? 'success' : 'warning'}>
                            {formatHealthStatus(healthQuery.data?.status)}
                          </Tag>
                        </Space>
                      </div>
                    ),
                  },
                  { type: 'divider' },
                  { key: 'logout', icon: <LogOut size={16} />, label: '退出登录' },
                ],
                onClick: ({ key }) => {
                  if (key === 'logout') {
                    void authApi.logout()
                      .catch(() => undefined)
                      .finally(() => {
                        clearSession()
                        navigate('/login', { replace: true })
                      })
                  }
                },
              }}
            >
              <Button className="app-user-trigger" type="text">
                <Avatar className="app-user-avatar" size="small">
                  {(user?.username ?? 'WK').slice(0, 2).toUpperCase()}
                </Avatar>
              </Button>
            </Dropdown>
          </div>
        </Header>
        <Content className="app-content">
          <div className="app-content-inner">
            <Outlet />
          </div>
        </Content>
      </Layout>
      <Drawer
        className="app-mobile-nav-drawer"
        closeIcon={null}
        onClose={() => setIsMobileNavOpen(false)}
        open={isMobileNav && isMobileNavOpen}
        placement="left"
        title={(
          <div className="app-logo">
            <span className="app-logo-mark">
              <ShieldCheck size={18} />
            </span>
            <span>Medical AI RAG</span>
          </div>
        )}
        size={280}
      >
        <Menu
          theme="light"
          mode="inline"
          selectedKeys={[selectedKey]}
          items={menuItems}
          onClick={(item) => handleNavigate(item.key)}
        />
      </Drawer>
    </Layout>
  )
}
