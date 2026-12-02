export type UserRole = 'user' | 'admin' | 'super_admin'
export type TeamValue = 'medical_affairs' | 'academic_research'
export interface User { is_guest?: boolean; guest_expires_at?: string | null; id: number; username: string; role: UserRole; team_value: TeamValue; is_active: boolean; created_at: string }
export interface TokenResponse { access_token: string; token_type: string; user: User }
export interface LoginPayload { username: string; password: string }
export interface RegisterPayload { username: string; password: string }
export interface CreateUserPayload { username: string; password: string; role: UserRole; team_value: TeamValue }
export interface UpdateUserPayload { role?: UserRole; team_value?: TeamValue }
