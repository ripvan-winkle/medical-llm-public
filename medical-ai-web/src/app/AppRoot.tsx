import { ConfigProvider, App as AntdApp, theme } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import { QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter } from 'react-router'
import { queryClient } from './queryClient'
import { GuestNotice } from '@/features/auth/GuestNotice'
import { AppRoutes } from './routes'

export function AppRoot() {
  return (
    <ConfigProvider
      locale={zhCN}
      theme={{
        algorithm: theme.defaultAlgorithm,
        token: {
          colorPrimary: '#005ce6',
          colorInfo: '#13c2c2',
          borderRadius: 8,
            fontFamily: 'var(--font-sans)',
          colorBorder: '#e6edf5',
          colorBgLayout: '#ffffff',
          colorText: '#0f172a',
          colorTextSecondary: '#64748b',
          colorTextTertiary: '#475569',
          colorTextPlaceholder: '#64748b',
          controlHeight: 34,
        },
        components: {
          Button: {
            borderRadius: 8,
            controlHeight: 34,
            primaryShadow: '0 8px 18px rgba(22, 119, 255, 0.14)',
          },
          Card: {
            borderRadiusLG: 12,
            headerHeight: 46,
          },
          Input: {
            borderRadius: 8,
            activeBorderColor: '#1677ff',
            hoverBorderColor: '#b9d7ff',
          },
          Layout: {
            bodyBg: '#ffffff',
            headerBg: '#ffffff',
            siderBg: '#fbfdff',
            triggerBg: '#fbfdff',
          },
          Menu: {
            itemBg: '#fbfdff',
            itemColor: '#475569',
            itemHoverBg: '#f1f5f9',
            itemHoverColor: '#1677ff',
            itemSelectedBg: '#eaf4ff',
            itemSelectedColor: '#1677ff',
          },
          Segmented: {
            itemSelectedBg: '#ffffff',
            itemSelectedColor: '#0f172a',
            trackBg: '#f1f5f9',
          },
          Tag: {
            borderRadiusSM: 999,
          },
        },
      }}
    >
      <AntdApp>
        <QueryClientProvider client={queryClient}>
          <BrowserRouter>
            <GuestNotice />
            <AppRoutes />
          </BrowserRouter>
        </QueryClientProvider>
      </AntdApp>
    </ConfigProvider>
  )
}
