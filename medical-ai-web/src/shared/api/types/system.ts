export interface HealthResponse { status: 'healthy' | 'degraded' | string; service: string; dependencies_checked: boolean; dependencies?: Record<string, { status: string; detail?: string }> }
