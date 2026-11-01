export type Json = Record<string, any>;
export interface Parameters { sqrt_s_GeV: string; cos_theta: string; mt_GeV: string; target_digits: number; execution_mode?: 'research' | 'integration_test' }
export interface RunSummary extends Json { run_id: string; status: string; title?: string; parameters?: Parameters; execution_mode?: string; queued?: boolean }
export interface Task extends Json { task_id: string; label?: string; depends_on?: string[]; process_state?: string; attempt?: number; report?: Json; requires_review?: boolean; job_id?: string; timeout_seconds?: number }
export interface RunDetail extends RunSummary { scope?: string; snapshot?: Json; inspection?: Json; tasks?: Task[]; review?: Json; results?: Json }

export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(path, { ...options, headers: { Accept: 'application/json', ...(options.body ? { 'Content-Type': 'application/json' } : {}), ...options.headers } });
  let value: any;
  try { value = await response.json(); } catch { throw new Error(`服务未返回有效 JSON（HTTP ${response.status}）`); }
  if (!response.ok) throw new Error(typeof value.detail === 'string' ? value.detail : JSON.stringify(value.detail ?? value));
  return value as T;
}
export const post = <T>(path: string, body: Json) => request<T>(path, { method: 'POST', body: JSON.stringify(body) });
export const runPath = (id: string) => `/api/runs/${encodeURIComponent(id)}`;
export const initialParameters: Parameters = { sqrt_s_GeV: '500', cos_theta: '1/3', mt_GeV: '172.69', target_digits: 15 };
export function rational(text: string): number {
  const parts = text.trim().split('/');
  if (parts.length > 2 || parts.some(p => !/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(p.trim()))) return NaN;
  return Number(parts[0]) / (parts.length === 2 ? Number(parts[1]) : 1);
}
