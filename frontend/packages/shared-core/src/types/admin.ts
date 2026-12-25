/**
 * Admin dashboard types — mirrors backend admin_routes.py responses.
 * Used by AdminDashboard to render the management panel.
 */

/** GET /v1/admin/stats */
export interface AdminStatsResponse {
  users: {
    total: number;
    by_tier: Record<string, number>;
    by_role: Record<string, number>;
    early_adopters: number;
    new_today: number;
    new_this_week: number;
    recent: AdminRecentUser[];
  };
  activity: {
    total_queries: number;
    total_quiz_complete?: number;
    total_resumes: number;
    total_jobs: number;
    total_matches: number;
    total_match_items?: number;
    total_poems: number;
    total_applications?: number;
    submitted_applications?: number;
    open_fairs?: number;
    closed_fairs?: number;
    fair_companies?: number;
    companies?: number;
    seeking_active?: number;
    narrative_sessions?: number;
    navigator_memories?: number;
    queries_7d?: { count: number; avg_ms: number; rated: number };
    llm_7d?: {
      calls: number;
      errors: number;
      tokens_in: number;
      tokens_out: number;
      avg_latency_ms: number;
    };
    llm_by_provider?: Array<{ provider: string; calls: number; errors: number }>;
    consents_granted?: Array<{ scope: string; granted: number }>;
    events_30d?: Array<{ name: string; count: number }>;
    dau_trend: AdminDauPoint[];
  };
  collection?: Array<{ key: string; label: string; count: number; ready: boolean }>;
  system: {
    db_size_bytes: number;
    db_size_mb: number;
  };
}

export interface AdminRecentUser {
  id: string;
  email: string | null;
  name: string;
  tier: string;
  role: string;
  created_at: string;
}

export interface AdminDauPoint {
  day: string;
  count: number;
}

/** GET /v1/admin/funnel */
export interface AdminFunnelResponse {
  days: number;
  steps: Record<string, number>;
  conversion: Record<string, number | null>;
  micro_feedback: Array<{
    context: string;
    count: number;
    avg_score: number | null;
  }>;
  other_events: Record<string, number>;
}

/** GET /v1/admin/narrative */
export interface AdminNarrativeResponse {
  total_sessions: number;
  completed_sessions: number;
  completion_rate: number;       // backend returns 0-100 percentage
  feedback_count: number;
  resonance_rate: number;        // backend returns 0-100 percentage
  share_rate: number;            // backend returns 0-100 percentage
  replay_intent_rate: number;    // backend returns 0-100 percentage
  top_quotes: Array<{ quote: string; count: number }>;
  domains: Array<{ domain: string; count: number }>;
  open_feedback: Array<{ domain: string; text: string; at: string }>;
}

/** GET /v1/admin/health */
export interface AdminHealthResponse {
  status: string;
  service: string;
  environment: string;
  python: {
    version: string;
    executable: string;
  };
  platform: string;
  database: {
    size_mb: number;
    journal_mode: string;
    table_counts: Record<string, number>;
  };
  llm: {
    provider: string;
    configured?: boolean;
    provider_order?: string[];
    embedding_model: string;
  };
  process: {
    pid: number;
    start_time: number | null;
  };
}

/** GET /v1/admin/users */
export interface AdminUserListItem {
  id: string;
  email: string | null;
  name: string;
  tier: string;
  role: string;
  is_early_adopter: number | boolean;
  deleted_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface AdminUsersResponse {
  users: AdminUserListItem[];
  total: number;
  page: number;
  page_size: number;
  has_more: boolean;
}

/** GET /v1/admin/users/:id */
export interface AdminUserConsent {
  scope: string;
  purpose: string | null;
  status: string;
  granted_at: string | null;
  revoked_at: string | null;
  created_at: string;
}

export interface AdminUserOrder {
  id: string;
  plan_id: string;
  tier: string;
  amount: number;
  currency: string;
  status: string;
  created_at: string;
  paid_at: string | null;
}

export interface AdminUserDetail extends AdminUserListItem {
  counts: {
    orders: number;
    consents: number;
    granted_consents: number;
  };
  consents: AdminUserConsent[];
  orders: AdminUserOrder[];
}

/** PATCH /v1/admin/users/:id */
export interface AdminUserUpdatePayload {
  role?: string;
  tier?: string;
}

/** GET /v1/admin/audit-log */
export interface AdminAuditLog {
  id: string;
  actor: string;
  action: string;
  resource_type: string;
  resource_id: string;
  metadata: Record<string, unknown>;
  ip: string;
  user_agent: string;
  created_at: string;
}

export interface AdminAuditLogResponse {
  logs: AdminAuditLog[];
  count: number;
  limit: number;
}

/** P1: business objects (read-only) */
export interface AdminCompany {
  id: string;
  name: string;
  booth_no: string | null;
  industry: string | null;
  city: string | null;
  attendance: string | null;
  job_count: number | null;
  created_at: string;
}

export interface AdminJob {
  id: string;
  user_id: string;
  title: string;
  company: string | null;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface AdminFair {
  id: string;
  name: string;
  status: string;
  starts_at: string | null;
  ends_at: string | null;
  created_at: string;
  company_count: number;
}

export interface AdminApplication {
  id: string;
  seeker_user_id: string;
  seeker_email: string | null;
  seeker_name: string | null;
  resume_id: string;
  job_id: string;
  job_title: string | null;
  enterprise_id: string | null;
  status: string;
  created_at: string;
  updated_at: string;
  withdrawn_at: string | null;
}

export interface AdminPagedResponse<T> {
  items?: T[];
  total: number;
  page: number;
  page_size: number;
  has_more: boolean;
}

export type AdminCompaniesResponse = AdminPagedResponse<AdminCompany> & { companies: AdminCompany[] };
export type AdminJobsResponse = AdminPagedResponse<AdminJob> & { jobs: AdminJob[] };
export type AdminFairsResponse = AdminPagedResponse<AdminFair> & { fairs: AdminFair[] };
export type AdminApplicationsResponse = AdminPagedResponse<AdminApplication> & { applications: AdminApplication[] };

/** P1: support ticket desk */
export interface SupportTicketMessage {
  id: string;
  ticket_id: string;
  author_id: string;
  author_role: string;
  author_email: string | null;
  author_name: string | null;
  body: string;
  is_internal: number | boolean;
  created_at: string;
}

export interface SupportTicket {
  id: string;
  ticket_no: string;
  user_id: string | null;
  user_email: string | null;
  user_name: string | null;
  subject: string;
  category: string;
  priority: string;
  status: string;
  assignee_id: string | null;
  assignee_name: string | null;
  created_by: string;
  source: string;
  sla_due_at: string | null;
  first_response_at: string | null;
  resolved_at: string | null;
  closed_at: string | null;
  created_at: string;
  updated_at: string;
  message_count?: number;
}

export interface SupportTicketDetail extends SupportTicket {
  messages: SupportTicketMessage[];
}

export interface AdminSupportTicketsResponse extends AdminPagedResponse<SupportTicket> {
  tickets: SupportTicket[];
}

export interface AdminSupportSummary {
  by_status: Record<string, number>;
  by_priority: Record<string, number>;
  unassigned: number;
  sla_breached: number;
}

export interface SupportTicketCreatePayload {
  subject: string;
  body: string;
  user_id?: string | null;
  category?: string;
  priority?: string;
  assignee_id?: string | null;
  source?: string;
}

export interface SupportTicketUpdatePayload {
  status?: string;
  priority?: string;
  category?: string;
  assignee_id?: string | null;
}

export interface SupportTicketReplyPayload {
  body: string;
  is_internal?: boolean;
}

export interface SupportTicketWriteResponse {
  ok: boolean;
  ticket: SupportTicketDetail;
}

/** Poetry theme repair + "补主题" campaign (admin) */
export interface PoetryThemeProgress {
  total: number;
  themed: number;
  missing: number;
  pending_suggestions: number;
  approved_suggestions: number;
  rejected_suggestions: number;
  contributors: number;
}

export interface PoetryThemeCount {
  name: string;
  count: number;
}

export interface PoetryThemeCampaign {
  enabled: boolean;
  active: boolean;
  title: string;
  subtitle: string;
  ends_at: string;
  updated_at: string;
}

/** GET /v1/admin/poetry/theme-summary */
export interface PoetryThemeSummaryResponse extends PoetryThemeProgress {
  distribution: PoetryThemeCount[];
  campaign: PoetryThemeCampaign;
  themes: string[];
}

export interface AdminPoetryPoem {
  id: number;
  title: string;
  author: string;
  dynasty: string;
  theme: string;
  content_preview: string;
  suggestion_count: number;
}

/** GET /v1/admin/poetry/poems */
export interface AdminPoetryPoemsResponse {
  items: AdminPoetryPoem[];
  total: number;
  page: number;
  page_size: number;
}

export interface AdminPoetrySuggestion {
  id: number;
  poem_id: number;
  user_id: string;
  theme: string;
  note: string | null;
  status: string;
  created_at: string;
  reviewed_at: string | null;
  reviewed_by: string | null;
  poem_title: string;
  poem_author: string;
  poem_dynasty: string;
  poem_theme: string;
  content_preview: string;
  user_email: string | null;
  user_name: string | null;
}

/** GET /v1/admin/poetry/theme-suggestions */
export interface AdminPoetrySuggestionsResponse {
  items: AdminPoetrySuggestion[];
  total: number;
  page: number;
  page_size: number;
}

export interface AdminPoetryPoemUpdateResponse {
  ok: boolean;
  poem: {
    id: number;
    title: string;
    author: string;
    dynasty: string;
    theme: string;
  };
}

export interface AdminPoetrySuggestionActionResponse {
  ok: boolean;
  suggestion_id: number;
  status?: string;
  poem_id?: number;
  theme?: string;
  poem_title?: string;
}

/** PUT /v1/admin/poetry/theme-campaign */
export interface PoetryCampaignUpdatePayload {
  enabled: boolean;
  title: string;
  subtitle: string;
  ends_at: string;
}
