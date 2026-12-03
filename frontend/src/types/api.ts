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
  natural_instruction: string;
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