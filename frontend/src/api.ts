import axios from 'axios';

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? (import.meta.env.DEV ? 'http://localhost:8000' : '');

const api = axios.create({
  baseURL: API_BASE,
});

export const microsoftSignInUrl = `${API_BASE}/api/auth/entra/start`;
export async function microsoftSignInEnabled() {
  return (await api.get('/api/auth/entra/config')).data.enabled as boolean;
}
export async function exchangeMicrosoftSignIn(code: string) {
  return (await api.post('/api/auth/entra/exchange', { code }, { withCredentials: true })).data;
}
export async function teamRequest<T>(path = '', method = 'GET', data?: unknown): Promise<T> {
  return (await api.request({ url: `/api/teams${path}`, method, data })).data;
}
export async function downloadTeamReport(traceId: string) {
  const response = await api.post('/api/export/json', { trace_id: traceId }, { responseType: 'blob' });
  const url = URL.createObjectURL(response.data);
  const link = document.createElement('a');
  link.href = url;
  link.download = 'team-analysis.json';
  link.click();
  URL.revokeObjectURL(url);
}

// Automatically attach JWT token & per-login session_id
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('aba_token');
  const sessionId = localStorage.getItem('aba_session_id') || 'default_user';
  config.headers['x-session-id'] = sessionId;
  if (token) {
    config.headers['Authorization'] = `Bearer ${token}`;
  }
  return config;
});

// Auto-logout if JWT expires or session is revoked (401 Unauthorized)
api.interceptors.response.use(
  (response) => response,
  (error) => {
    const status = error?.response?.status;
    const url = error?.config?.url || '';
    if (status === 401 && !url.includes('/api/auth/')) {
      const expiredToken = localStorage.getItem('aba_token');
      try {
        const raw = localStorage.getItem('aba_accounts');
        if (raw && expiredToken) {
          const remaining = JSON.parse(raw).filter((a: any) => a.token !== expiredToken);
          localStorage.setItem('aba_accounts', JSON.stringify(remaining));
        }
      } catch {
        // ignore storage parse errors
      }
      localStorage.removeItem('aba_token');
      localStorage.removeItem('aba_session_id');
      localStorage.removeItem('aba_user');
      localStorage.removeItem('aba_last_activity');
      window.location.reload();
    }
    return Promise.reject(error);
  }
);

export interface KpiCard {
  label: string;
  value: string;
  subtext?: string;
  raw?: number;
}

export interface ExecutionStep {
  step: string;
  status: 'completed' | 'warning' | 'blocked';
  duration_ms: number;
  detail: string;
}

export interface ForecastScenarioInputs {
  price: boolean;
  volume: boolean;
  discount: { baseline_rate: number } | null;
}

export interface ForecastPoint {
  period: string;
  forecast: number;
  lower_95: number;
  upper_95: number;
}

export interface ForecastResult {
  success: boolean;
  target_metric?: string;
  model_name?: string;
  horizon_periods?: number;
  horizon_months?: number;
  period_unit?: string;
  projected_total?: number;
  last_training_period?: string;
  last_observed_period?: string;
  historical_projection?: boolean;
  low_confidence?: boolean;
  missing_metric_records?: number;
  backtest_windows?: number;
  backtest_horizon_periods?: number;
  backtest_error_count?: number;
  mae?: number;
  baseline_mae?: number;
  rmse?: number;
  mape_pct?: number | null;
  wape_pct?: number | null;
  interval_note?: string;
  forecast?: Array<ForecastPoint | { group: string; projected_total: number }>;
  group_forecasts?: Array<ForecastResult & { group: string }>;
  scenario_inputs?: ForecastScenarioInputs;
}

export interface AnalysisEvidenceSnapshot {
  source: {
    dataset_id: string;
    filename: string;
    version?: number | null;
    uploaded_at?: string | null;
    date_coverage?: { column: string; start: string; end: string } | null;
  };
  focus?: string | null;
  forecast_period?: { start: string; end: string };
  dashboard_period?: { start?: string | null; end?: string | null };
  dashboard_filters?: Record<string, string>;
  training_end?: string;
  metric_definitions: Array<{ label: string; expression: string }>;
  headline_metrics?: Array<{ label: string; value: number | null }>;
  queries: Array<{
    label: string;
    filters: string[];
    date_bounds: string[];
    metrics: Array<{ label: string; expression: string }>;
    sql: string;
  }>;
}

export interface AnalysisResponse {
  trace_id?: string;
  guardrail_blocked?: boolean;
  response_refused?: boolean;
  question?: string;
  dataset_metadata?: Record<string, unknown>;
  dataset_id: string;
  dataset_name?: string;
  dataset_version?: number | null;
  analysis_evidence?: AnalysisEvidenceSnapshot | null;
  saved_turn_id?: string;
  active_focus: string | null;
  narrative: {
    executive_summary: string;
    formatted_summary?: string;
    key_insights: string[];
    recommendations: string[];
    follow_up_questions: string[];
  };
  charts: Array<{
    title?: string;
    subtitle?: string;
    span?: 'full' | 'half';
    data: any[];
    layout?: Record<string, any>;
  }>;
  verified_table: Array<Record<string, any>>;
  sql_executed: string | null;
  intent_mode?: string;
  active_provider?: string;
  kpis?: KpiCard[];
  top_performers?: Array<Record<string, any>>;
  ml_forecast?: ForecastResult | null;
  execution_steps?: ExecutionStep[];
  verification_badges?: Record<string, any>;
  dashboard?: Record<string, any>;
}

export async function uploadDataset(file: File) {
  const formData = new FormData();
  formData.append('file', file);
  const res = await api.post('/api/datasets/upload', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return res.data;
}

export async function askAnalyst(question: string, threadId: string, datasetId: string): Promise<AnalysisResponse & { saved_turn_id: string }> {
  const res = await api.post('/api/analysis/ask', { question, thread_id: threadId, dataset_id: datasetId });
  return res.data;
}

export async function logoutSession(saveToHistory: boolean) {
  const res = await api.post(`/api/datasets/logout?save_to_history=${saveToHistory}`);
  return res.data;
}

export async function getHistory() {
  const res = await api.get('/api/datasets/history');
  return res.data.history || [];
}

export async function downloadReport(
  format: 'pdf' | 'docx' | 'csv' | 'json' | 'excel' | 'html',
  filename: string,
  analysis: AnalysisResponse
) {
  const res = await api.post(
    `/api/export/${format}`,
    {
      filename,
      trace_id: analysis.trace_id,
      active_focus: analysis.active_focus,
      question: analysis.question,
      dataset_metadata: analysis.dataset_metadata,
      intent_mode: analysis.intent_mode,
      active_provider: analysis.active_provider,
      execution_steps: analysis.execution_steps,
      sql_executed: analysis.sql_executed,
      executive_summary: analysis.narrative.executive_summary,
      key_insights: analysis.narrative.key_insights,
      recommendations: analysis.narrative.recommendations,
      verified_table: analysis.verified_table,
      kpis: analysis.kpis,
      charts: analysis.charts,
      verification_badges: analysis.verification_badges,
    },
    { responseType: 'blob' }
  );

  const ext = format === 'excel' ? 'xlsx' : format;
  const url = window.URL.createObjectURL(new Blob([res.data], { type: String(res.headers['content-type'] || '') }));
  const link = document.createElement('a');
  link.href = url;
  link.setAttribute('download', `${filename.replace(/\.[^/.]+$/, '')}_report.${ext}`);
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => window.URL.revokeObjectURL(url), 1000);
}

export interface AuthUser {
  id: number;
  full_name: string;
  email: string;
  role: string;
  mfa_enabled: boolean;
}

export async function registerUser(full_name: string, email: string, password: string) {
  const res = await api.post('/api/auth/register', { full_name, email, password });
  return res.data;
}

export async function verifyMfaSetup(mfa_token: string, code: string) {
  const res = await api.post('/api/auth/mfa/verify-setup', { mfa_token, code });
  return res.data;
}

export async function loginUser(email: string, password: string) {
  const res = await api.post('/api/auth/login', { email, password });
  return res.data;
}

export async function verifyMfaLogin(mfa_token: string, code: string) {
  const res = await api.post('/api/auth/mfa/login', { mfa_token, code });
  return res.data;
}

export async function logoutAllDevices() {
  const res = await api.post('/api/auth/logout-all');
  return res.data;
}

export async function logoutCurrentSession() {
  const res = await api.post('/api/auth/logout');
  return res.data;
}

export interface SavedConversation {
  id: string;
  thread_id: string;
  question: string;
  status: 'Completed' | 'Needs your input' | 'Blocked' | 'Model refused';
  timestamp: string;
  response: AnalysisResponse;
}

export async function listConversations(): Promise<SavedConversation[]> {
  const res = await api.get('/api/conversations');
  return res.data.conversations;
}

export async function updateConversation(id: string, response: AnalysisResponse) {
  const res = await api.patch(`/api/conversations/${encodeURIComponent(id)}`, { response });
  return res.data as SavedConversation;
}

export async function deleteConversation(id: string) {
  const res = await api.delete(`/api/conversations/threads/${encodeURIComponent(id)}`);
  return res.data;
}

export async function clearConversations() {
  const res = await api.delete('/api/conversations');
  return res.data;
}

export async function updateProfile(full_name: string): Promise<AuthUser> {
  const res = await api.patch('/api/auth/me', { full_name });
  return res.data;
}

export async function getCurrentProfile(): Promise<AuthUser & { recovery_codes_remaining?: number }> {
  const res = await api.get('/api/auth/me');
  return res.data;
}

export interface ActiveSession {
  session_id: string;
  created_at: string | null;
  current: boolean;
}

export async function getActiveSessions(): Promise<ActiveSession[]> {
  const res = await api.get('/api/auth/sessions');
  return res.data.sessions;
}

export async function revokeSession(sessionId: string) {
  const res = await api.delete(`/api/auth/sessions/${encodeURIComponent(sessionId)}`);
  return res.data;
}

export async function changePassword(current_password: string, new_password: string) {
  const res = await api.post('/api/auth/me/change-password', { current_password, new_password });
  return res.data;
}

export async function deleteAccount(password: string) {
  const res = await api.delete('/api/auth/me', { data: { password } });
  return res.data;
}

export async function getMonitorOverview(limit = 50) {
  const res = await api.get(`/api/monitor/overview?limit=${limit}`);
  return res.data;
}

export async function toggleKillSwitch(enabled: boolean) {
  const res = await api.post('/api/monitor/kill-switch', { enabled });
  return res.data;
}

export async function filterDashboard(payload: {
  dataset_id?: string;
  filters: Record<string, string>;
  selected_metric?: string;
  active_focus?: string | null;
  date_from?: string;
  date_to?: string;
  granularity?: 'M' | 'Q' | 'Y';
}) {
  const res = await api.post('/api/analysis/dashboard/filter', payload);
  return res.data;
}

export async function listDatasets() {
  const res = await api.get('/api/datasets/list');
  return res.data; // { active_dataset_id, datasets }
}

export async function selectDataset(datasetId: string) {
  const res = await api.post(`/api/datasets/select/${datasetId}`);
  return res.data;
}

export async function deleteDataset(datasetId: string) {
  const res = await api.delete(`/api/datasets/${datasetId}`);
  return res.data;
}

export type TrustSection = 'overview' | 'safety' | 'evaluations' | 'governance' | 'reporting';

export interface TrustFilters {
  start_date?: string;
  end_date?: string;
  status?: string;
  trace_id?: string;
  dataset?: string;
  control?: string;
  metric?: string;
}

export async function getTrustSection(section: TrustSection, filters: TrustFilters = {}) {
  const endpoint = section === 'reporting' ? 'reports' : section === 'overview' ? 'overview' : section;
  const res = await api.get(`/api/trust/${endpoint}`, { params: filters });
  return res.data;
}

export async function getTrustReport(reportId: string) {
  const res = await api.get(`/api/trust/reports/${encodeURIComponent(reportId)}`);
  return res.data;
}

export async function downloadTrustReport(reportId: string, format: 'json' | 'pdf' | 'docx' | 'csv' | 'html') {
  const res = await api.get(`/api/trust/reports/${encodeURIComponent(reportId)}/${format}`, { responseType: 'blob' });
  const url = window.URL.createObjectURL(new Blob([res.data]));
  const link = document.createElement('a');
  link.href = url;
  link.download = `assurance-${reportId}.${format}`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(url);
}
