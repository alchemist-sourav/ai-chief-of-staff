export interface User {
  id: string;
  email: string;
  full_name: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface UserMeResponse {
  id: string;
  email: string;
  full_name: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
}

export interface RegisterRequest {
  email: string;
  password: string;
  full_name?: string;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface Task {
  id: string;
  user_id: string;
  title: string;
  description: string | null;
  priority: 'LOW' | 'MEDIUM' | 'HIGH' | 'URGENT';
  status: 'TODO' | 'IN_PROGRESS' | 'DONE' | 'ARCHIVED';
  due_date: string | null;
  created_at: string;
  updated_at: string;
}

export interface TaskCreate {
  title: string;
  description?: string;
  priority?: 'LOW' | 'MEDIUM' | 'HIGH' | 'URGENT';
  status?: 'TODO' | 'IN_PROGRESS' | 'DONE' | 'ARCHIVED';
  due_date?: string;
}

export interface TaskUpdate {
  title?: string;
  description?: string;
  priority?: 'LOW' | 'MEDIUM' | 'HIGH' | 'URGENT';
  status?: 'TODO' | 'IN_PROGRESS' | 'DONE' | 'ARCHIVED';
  due_date?: string | null;
}

export interface UserMemory {
  id: string;
  user_id: string;
  category: 'PREFERENCE' | 'FACT' | 'WORK_STYLE' | 'CONTACT';
  key: string;
  value: string;
  metadata_json: Record<string, unknown> | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface UserMemoryCreate {
  category: 'PREFERENCE' | 'FACT' | 'WORK_STYLE' | 'CONTACT';
  key: string;
  value: string;
  metadata_json?: Record<string, unknown>;
  is_active?: boolean;
}

export interface Message {
  id: string;
  conversation_id: string;
  sender_role: 'user' | 'assistant' | 'system';
  content: string;
  model: string | null;
  created_at: string;
}

export interface Conversation {
  id: string;
  user_id: string;
  title: string;
  created_at: string;
  updated_at: string;
  messages?: Message[];
}

export interface AIChatRequest {
  message: string;
  conversation_id?: string;
  include_memory?: boolean;
  model?: string;
}

export interface AIChatResponse {
  conversation_id: string;
  user_message_id: string;
  assistant_message_id: string;
  model: string;
  reply: string;
  memories_used: string[];
  usage?: Record<string, unknown>;
}

export interface ToolCallInfo {
  tool_name: string;
  arguments: Record<string, unknown>;
  tool_call_id?: string;
  requires_approval: boolean;
  result?: unknown;
}

export interface AgentStepLog {
  step: number;
  action_type: string;
  detail: string;
}

export interface AgentChatRequest {
  message: string;
  conversation_id?: string;
  include_memory?: boolean;
  model?: string;
}

export interface AgentChatResponse {
  conversation_id: string;
  user_message_id: string;
  assistant_message_id: string;
  model: string;
  reply: string;
  tool_calls_executed: ToolCallInfo[];
  pending_approval_id?: string;
  execution_steps: AgentStepLog[];
  usage?: Record<string, unknown>;
}

export type ApprovalStatus = 'PENDING' | 'APPROVED' | 'EXECUTING' | 'EXECUTED' | 'REJECTED' | 'FAILED';

export interface ApprovalRequest {
  id: string;
  user_id: string;
  action_type: string;
  summary: string;
  proposed_payload: Record<string, unknown>;
  payload_hash: string;
  status: ApprovalStatus;
  user_comment?: string;
  execution_result?: Record<string, unknown>;
  error_message?: string;
  resolved_at?: string;
  executed_at?: string;
  created_at: string;
  updated_at: string;
}

export interface ApprovalDecisionRequest {
  comment?: string;
}

export interface ApprovalExecutionResult {
  request_id: string;
  action_type: string;
  status: ApprovalStatus;
  executed_at?: string;
  result_data?: Record<string, unknown>;
  error_message?: string;
}

export interface HealthResponse {
  status: string;
  service: string;
  version: string;
  environment: string;
  database_connected: boolean;
  groq_configured: boolean;
  default_model: string;
}

export interface PaginatedResponse<T> {
  data: T[];
  total?: number;
  page?: number;
  page_size?: number;
}

// ============================================================================
// n8n Automation Types
// ============================================================================

export interface N8NWorkflowInfo {
  id: string;
  name: string;
  description: string;
  parameters?: {
    properties?: Record<string, {
      type?: string;
      format?: string;
      title?: string;
      description?: string;
      default?: unknown;
    }>;
    required?: string[];
  };
}

export interface N8NStatusResponse {
  enabled: boolean;
  configured: boolean;
  base_url_configured: boolean;
  auth_configured: boolean;
  workflow_count: number;
  enabled_workflow_count: number;
  workflows: N8NWorkflowInfo[];
}

export interface TriggerN8NWorkflowRequest {
  input?: Record<string, unknown>;
  reason?: string;
}

export interface TriggerN8NWorkflowResponse {
  request_id: string;
  action_type: string;
  summary: string;
  status: string;
  workflow_id: string;
  workflow_name: string;
  created_at: string;
}

export interface AutomationHistoryItem {
  request_id: string;
  workflow_id: string;
  workflow_name: string;
  status: string;
  execution_status?: string;
  created_at: string;
  executed_at?: string;
  summary: string;
  result_data?: Record<string, unknown>;
  error_message?: string;
}

export interface AutomationHistoryResponse {
  items: AutomationHistoryItem[];
  total: number;
  page: number;
  page_size: number;
}

export type AutomationExecutionStatus =
  | 'PENDING'
  | 'APPROVED'
  | 'EXECUTING'
  | 'EXECUTED'
  | 'REJECTED'
  | 'FAILED'
  | 'ACCEPTED'
  | 'COMPLETED'
  | 'UNKNOWN';

// ============================================================================
// Gmail OAuth Types
// ============================================================================

export interface GmailConnectResponse {
  authorization_url: string;
  expires_in: number;
}

export interface GmailStatusResponse {
  connected: boolean;
  user_email: string | null;
  scope: string | null;
  connected_at: string | null;
  user_id: string;
}

export interface GmailDisconnectResponse {
  connected: false;
  scope: string | null;
  connected_at: string | null;
  user_id: string;
  user_email: string | null;
}

export interface GmailSendRequestResponse {
  request_id: string;
  action_type: string;
  summary: string;
  status: string;
  created_at: string;
}

// ============================================================================
// n8n Workflow Proposal Types
// ============================================================================

export interface GenerateProposalRequest {
  workflow_id: string;
  natural_instruction?: string;
  input?: Record<string, unknown>;
  reason?: string;
}

export interface GenerateProposalResponse {
  workflow_id: string;
  workflow_name: string;
  natural_instruction: string;
  structured_payload: Record<string, unknown>;
  human_readable_summary: string;
  payload_hash: string;
}

// ============================================================================
// Gmail Intelligence Types
// ============================================================================

export type EmailCategory = 'important' | 'normal' | 'spam' | 'suspicious';

export interface EmailClassification {
  category: EmailCategory;
  confidence: number;
  reason: string;
  summary: string;
  action_items: string[];
  deadlines: { description: string; date: string }[];
  suggested_action: string;
  reply_required: boolean;
}

export interface EmailSummary {
  id: string;
  thread_id: string;
  subject: string;
  sender: string;
  recipient: string;
  date: string;
  snippet: string;
  labels: string[];
  importance: string;
}

export interface EmailFull {
  id: string;
  thread_id: string;
  subject: string;
  sender: string;
  recipient: string;
  cc?: string;
  date: string;
  date_raw?: string;
  body: string;
  body_html?: string;
  labels: string[];
  snippet: string;
}

export interface SyncedEmail {
  id: string;
  thread_id?: string | null;
  subject?: string | null;
  sender?: string | null;
  recipient?: string | null;
  date?: string | null;
  snippet?: string | null;
  labels: string[];
  importance: string;
  classification?: EmailClassification | null;
}

export interface EmailDraft {
  id: string;
  user_id: string;
  email_id?: string;
  thread_id?: string;
  recipient: string;
  subject: string;
  body: string;
  body_html?: string;
  approval_id?: string;
  status: 'draft' | 'approved' | 'sent' | 'failed';
  created_at: string;
  updated_at: string;
}

export interface SyncStatus {
  status: 'syncing' | 'completed' | 'partial' | 'error' | 'no_changes' | 'never';
  last_history_id: string | null;
  last_sync_at: string | null;
  last_sync_status: string | null;
  last_sync_error: string | null;
  emails_processed: number;
}

export interface SyncResult {
  status: 'completed' | 'partial' | 'error' | 'no_changes';
  new_emails: number;
  errors: number;
  last_history_id: string | null;
  message?: string;
}

// ============================================================================
// Olostep Email Context Enrichment Types
// ============================================================================

export interface OlostepSource {
  title: string;
  url: string;
}

export interface OlostepEnrichResult {
  enabled: boolean;
  available: boolean;
  summary: string;
  facts: string[];
  sources: OlostepSource[];
  retrieval_status: 'not_attempted' | 'ok' | 'partial' | 'failed' | 'unavailable';
  error?: string;
  raw?: Record<string, unknown>;
}

export interface OlostepStatusResponse {
  enabled: boolean;
  available: boolean;
  configured: boolean;
  base_url_configured: boolean;
}

export interface OlostepValidateUrlResponse {
  allowed: boolean;
  normalized_url?: string;
  reason?: string;
}