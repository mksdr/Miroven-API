import type { components, operations } from '../../contracts/api';

type Schemas = components['schemas'];
export type Session = Schemas['SessionResponse'];
export type Stats = Schemas['AdminStatsResponse'];
export type Member = Schemas['AdminUserSummary'];
export type Subscription = Schemas['SubscriptionUpdate'];
export type FailedDeletion = Schemas['FailedDeletionItem'];
export type MemberQuery = NonNullable<operations['list_users_api_v1_admin_users_get']['parameters']['query']>;

export class ApiFailure extends Error {
  constructor(readonly status: number, readonly code: string | undefined, message: string) {
    super(message);
  }
}

export function errorMessage(error: unknown, fallback: string): string {
  if (!(error instanceof ApiFailure)) return fallback;
  if (error.code === 'account_deleting') return '삭제 중인 계정은 변경할 수 없습니다.';
  if (error.code === 'deletion_not_failed') return '다른 요청에서 작업 상태가 변경되었습니다. 목록을 새로고침하세요.';
  if (error.status === 401) return '세션이 만료되었습니다. 다시 로그인하세요.';
  if (error.status === 403) return '요청을 완료할 권한이 없습니다.';
  if (error.status === 422) return '입력값의 범위와 구독 기간을 확인하세요.';
  if (error.status === 429) return '요청이 너무 많습니다. 잠시 후 다시 시도하세요.';
  return fallback;
}

export class AdminApi {
  csrfToken = '';

  constructor(private onAccessLost: (error: ApiFailure) => void) {}

  private async request<T>(
    path: string,
    options: { method?: 'POST' | 'PUT'; body?: object; signal?: AbortSignal } = {},
  ): Promise<T> {
    const token = this.csrfToken;
    const headers = new Headers();
    if (options.body) headers.set('Content-Type', 'application/json');
    if (options.method && token) headers.set('X-CSRF-Token', token);
    const response = await fetch(path, {
      credentials: 'same-origin',
      cache: 'no-store',
      method: options.method,
      body: options.body ? JSON.stringify(options.body) : undefined,
      signal: options.signal,
      headers,
    });
    const data = response.status === 204 ? undefined : await response.json().catch(() => undefined);
    if (!response.ok) {
      const error = new ApiFailure(response.status, data?.code, data?.message ?? response.statusText);
      if (!options.signal?.aborted && token === this.csrfToken && path.startsWith('/api/v1/admin/') &&
        (error.status === 401 || error.code === 'admin_required')) {
        this.onAccessLost(error);
      }
      throw error;
    }
    return data as T;
  }

  session = () => this.request<Session>('/api/v1/auth/session');

  requestCode(email: string) {
    const body: Schemas['CodeRequest'] = { email };
    return this.request('/api/v1/auth/code/request', { method: 'POST', body });
  }

  verifyCode(email: string, code: string) {
    const body: Schemas['CodeVerify'] = { email, code };
    return this.request<Session>('/api/v1/auth/code/verify', { method: 'POST', body });
  }

  logout = () => this.request('/api/v1/auth/logout', { method: 'POST' });

  stats = (signal?: AbortSignal) => this.request<Stats>('/api/v1/admin/stats', { signal });

  members(query: MemberQuery, signal: AbortSignal) {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined && value !== '') params.set(key, String(value));
    }
    return this.request<Schemas['AdminUserPage']>(`/api/v1/admin/users?${params}`, { signal });
  }

  member = (id: string, signal: AbortSignal) =>
    this.request<Member>(`/api/v1/admin/users/${encodeURIComponent(id)}`, { signal });

  saveMember(id: string, body: Subscription) {
    return this.request<Member>(`/api/v1/admin/users/${encodeURIComponent(id)}/subscription`, { method: 'PUT', body });
  }

  retryDeletion(id: string) {
    return this.request<Schemas['DeletionStatus']>(`/api/v1/admin/deletions/${encodeURIComponent(id)}/retry`, { method: 'POST' });
  }
}
