import { lazy, Suspense, useEffect } from 'react'
import type { ReactNode } from 'react'
import { Spin } from 'antd'
import { Navigate, Route, Routes, useLocation } from 'react-router'
import { LandingPage } from '@/features/marketing/LandingPage'
import { LoginPage } from '@/features/auth/LoginPage'
import { useAuthStore } from '@/features/auth/authStore'
import { bootstrapSessionOnce } from '@/features/auth/sessionBootstrap'
import { AppLayout } from '@/layouts/AppLayout'
import { authApi } from '@/shared/api/endpoints'

const DashboardPage = lazy(() =>
  import('@/features/dashboard/DashboardPage').then((module) => ({ default: module.DashboardPage })),
)
const ChatPage = lazy(() => import('@/features/chat/ChatPage').then((module) => ({ default: module.ChatPage })))
const KnowledgePage = lazy(() =>
  import('@/features/knowledge/KnowledgePage').then((module) => ({ default: module.KnowledgePage })),
)
// V2.3 D1: legacy history route redirects to /chat (see route below)
const UserManagementPage = lazy(() =>
  import('@/features/admin/UserManagementPage').then((module) => ({ default: module.UserManagementPage })),
)

function ProtectedApp() {
  const token = useAuthStore((state) => state.token)
  const location = useLocation()
  if (!token) return <Navigate to="/login" state={{ from: location }} replace />
  return <AppLayout />
}

function RequireAdmin({ children }: { children: ReactNode }) {
  const user = useAuthStore((state) => state.user)
  if (user?.role !== 'super_admin' && user?.role !== 'admin') return <Navigate to="/home" replace />
  return children
}

function RequireMember({ children }: { children: ReactNode }) {
  const user = useAuthStore((state) => state.user)
  return user?.is_guest ? <Navigate to="/chat" replace /> : children
}

export function AppRoutes() {
  const setSession = useAuthStore((state) => state.setSession)
  const clearSession = useAuthStore((state) => state.clearSession)
  const initialized = useAuthStore((state) => state.initialized)

  useEffect(() => {
    if (initialized) return
    // React StrictMode 会在开发环境双触发 mount effect；refresh token 又会在后端轮换。
    // 首屏恢复必须单飞，否则第二次 refresh 会携带已失效 cookie，产生伪 401 并清空会话。
    void bootstrapSessionOnce({
      refresh: authApi.refresh,
      setSession,
      clearSession,
    }).catch(() => undefined)
  }, [clearSession, initialized, setSession])

  if (!initialized) return <Spin fullscreen description="正在恢复登录状态" />

  return (
    <Suspense fallback={<Spin fullscreen description="加载中" />}>
      <Routes>
        <Route path="/" element={<LandingPage />} />
        <Route path="/login" element={<LoginPage />} />
        <Route element={<ProtectedApp />}>
          <Route path="/home" element={<RequireMember><DashboardPage /></RequireMember>} />
          <Route path="/chat" element={<ChatPage />} />
          <Route path="/knowledge" element={<RequireMember><KnowledgePage /></RequireMember>} />
          <Route path="/papers/*" element={<Navigate to="/home" replace />} />
          {/* V2.3 D1: 历史已归并到聊天侧边栏，旧路由重定向 */}
          <Route path="/history" element={<Navigate to="/chat" replace />} />
          <Route
            path="/admin/users"
            element={(
              <RequireAdmin>
                <UserManagementPage />
              </RequireAdmin>
            )}
          />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Suspense>
  )
}
