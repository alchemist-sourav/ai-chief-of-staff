import axios, { AxiosError, AxiosInstance, InternalAxiosRequestConfig } from 'axios';
import type {
  TokenResponse,
  UserMeResponse,
  GmailConnectResponse,
  GmailStatusResponse,
  N8NStatusResponse,
  N8NWorkflowInfo,
  TriggerN8NWorkflowResponse,
  AutomationHistoryItem,
  AutomationHistoryResponse,
  GenerateProposalRequest,
  GenerateProposalResponse,
  EmailSummary,
  EmailFull,
  EmailClassification,
  SyncedEmail,
  EmailDraft,
  SyncStatus,
  SyncResult,
  OlostepEnrichResult,
  OlostepStatusResponse,
  OlostepValidateUrlResponse,
} from '@/types/api';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api/v1';

class ApiClient {
  private client: AxiosInstance;
  private accessToken: string | null = null;

  constructor() {
    this.client = axios.create({
      baseURL: API_URL,
      headers: {
        'Content-Type': 'application/json',
      },
      timeout: 60000,
    });

    this.setupInterceptors();
    this.loadTokenFromStorage();
  }

  private setupInterceptors() {
    this.client.interceptors.request.use(
      (config: InternalAxiosRequestConfig) => {
        if (this.accessToken) {
          config.headers.Authorization = `Bearer ${this.accessToken}`;
        }
        return config;
      },
      (error) => Promise.reject(error)
    );

    this.client.interceptors.response.use(
      (response) => response,
      async (error: AxiosError) => {
        if (error.response?.status === 401) {
          this.clearToken();
          if (typeof window !== 'undefined') {
            window.location.href = '/login';
          }
        }
        return Promise.reject(error);
      }
    );
  }

  private loadTokenFromStorage() {
    if (typeof window !== 'undefined') {
      const token = localStorage.getItem('access_token');
      if (token) {
        this.accessToken = token;
      }
    }
  }

  private saveTokenToStorage(token: string) {
    if (typeof window !== 'undefined') {
      localStorage.setItem('access_token', token);
    }
    this.accessToken = token;
  }

  private clearTokenInternal() {
    if (typeof window !== 'undefined') {
      localStorage.removeItem('access_token');
    }
    this.accessToken = null;
  }

  setToken(token: string) {
    this.saveTokenToStorage(token);
  }

  clearToken() {
    this.clearTokenInternal();
  }

  getToken(): string | null {
    return this.accessToken;
  }

  isAuthenticated(): boolean {
    return !!this.accessToken;
  }

  async register(data: { email: string; password: string; full_name?: string }) {
    // Backend returns UserMeResponse (user info), not TokenResponse
    // We need to call login after register to get the token
    await this.client.post<UserMeResponse>('/auth/register', data);
    const loginResponse = await this.client.post<TokenResponse>('/auth/login', {
      email: data.email,
      password: data.password,
    });
    this.saveTokenToStorage(loginResponse.data.access_token);
    return loginResponse.data;
  }

  async login(data: { email: string; password: string }) {
    const response = await this.client.post<TokenResponse>('/auth/login', data);
    this.saveTokenToStorage(response.data.access_token);
    return response.data;
  }

  async logout() {
    this.clearToken();
  }

  async getMe() {
    const response = await this.client.get<UserMeResponse>('/auth/me');
    return response.data;
  }

  async getTasks(params?: { status?: string; priority?: string; limit?: number }) {
    const response = await this.client.get('/tasks', { params });
    return response.data;
  }

  async createTask(data: { title: string; description?: string; priority?: string; status?: string; due_date?: string }) {
    const response = await this.client.post('/tasks', data);
    return response.data;
  }

  async updateTask(id: string, data: Partial<{ title: string; description: string; priority: string; status: string; due_date: string | null }>) {
    const response = await this.client.patch(`/tasks/${id}`, data);
    return response.data;
  }

  async deleteTask(id: string) {
    const response = await this.client.delete(`/tasks/${id}`);
    return response.data;
  }

  async getMemories(params?: { category?: string; limit?: number }) {
    const response = await this.client.get('/memory', { params });
    return response.data;
  }

  async createMemory(data: { category: string; key: string; value: string; metadata_json?: Record<string, unknown>; is_active?: boolean }) {
    const response = await this.client.post('/memory', data);
    return response.data;
  }

  async getConversations(params?: { limit?: number }) {
    const response = await this.client.get('/conversations', { params });
    return response.data;
  }

  async getConversationMessages(conversationId: string, params?: { limit?: number }) {
    const response = await this.client.get(`/conversations/${conversationId}/messages`, { params });
    return response.data;
  }

  async aiChat(data: { message: string; conversation_id?: string; include_memory?: boolean; model?: string }) {
    const response = await this.client.post('/ai/chat', data);
    return response.data;
  }

  async agentChat(data: { message: string; conversation_id?: string; include_memory?: boolean; model?: string }) {
    const response = await this.client.post('/agent/chat', data);
    return response.data;
  }

  async getApprovals(params?: { status?: string; limit?: number }) {
    const response = await this.client.get('/approvals', { params });
    return response.data;
  }

  async getApproval(id: string) {
    const response = await this.client.get(`/approvals/${id}`);
    return response.data;
  }

  async approveApproval(id: string, comment?: string) {
    const response = await this.client.post(`/approvals/${id}/approve`, { comment });
    return response.data;
  }

  async rejectApproval(id: string, comment?: string) {
    const response = await this.client.post(`/approvals/${id}/reject`, { comment });
    return response.data;
  }

  async healthCheck() {
    const response = await this.client.get('/health');
    return response.data;
  }

  // ============================================================================
  // n8n Automation API Methods
  // ============================================================================

  async getAutomationsStatus() {
    const response = await this.client.get<N8NStatusResponse>('/automations/status');
    return response.data;
  }

  async getAutomationWorkflows() {
    const response = await this.client.get<N8NWorkflowInfo[]>('/automations/workflows');
    return response.data;
  }

  async requestWorkflowTrigger(
    workflowId: string,
    data?: { input?: Record<string, unknown>; reason?: string }
  ) {
    const response = await this.client.post<TriggerN8NWorkflowResponse>(
      `/automations/workflows/${workflowId}/request`,
      data
    );
    return response.data;
  }

  async getAutomationHistory(
    params?: { page?: number; page_size?: number; status?: string }
  ) {
    const response = await this.client.get<AutomationHistoryResponse>('/automations/history', { params });
    return response.data;
  }

  async getAutomationHistoryItem(requestId: string) {
    const response = await this.client.get<AutomationHistoryItem>(`/automations/history/${requestId}`);
    return response.data;
  }

  async generateWorkflowProposal(
    data: GenerateProposalRequest
  ): Promise<GenerateProposalResponse> {
    const response = await this.client.post<GenerateProposalResponse>(
      '/automations/generate-proposal',
      data
    );
    return response.data;
  }

  // ============================================================================
  // Gmail OAuth API Methods
  // ============================================================================

  async gmailConnect(): Promise<GmailConnectResponse> {
    const response = await this.client.get<GmailConnectResponse>('/auth/gmail/connect');
    return response.data;
  }

  async gmailStatus(): Promise<GmailStatusResponse> {
    const response = await this.client.get<GmailStatusResponse>('/auth/gmail/status');
    return response.data;
  }

  async gmailDisconnect() {
    const response = await this.client.post('/auth/gmail/disconnect');
    return response.data;
  }

  async gmailCallback({ code, state }: { code: string; state: string }) {
    const response = await this.client.get('/auth/gmail/callback', {
      params: { code, state },
    });
    return response.data;
  }

  async gmailSendRequest(
    recipient: string,
    subject: string,
    body: string,
    body_html?: string | null
  ) {
    const response = await this.client.post('/auth/gmail/send-request', {
      recipient,
      subject,
      body,
      body_html,
    });
    return response.data;
  }

  // ============================================================================
  // Gmail Intelligence API Methods
  // ============================================================================

  async getEmails(params?: { max_results?: number; query?: string }): Promise<EmailSummary[]> {
    const response = await this.client.get<EmailSummary[]>('/gmail/emails', { params });
    return response.data;
  }

  async getEmail(emailId: string): Promise<EmailFull> {
    const response = await this.client.get<EmailFull>(`/gmail/emails/${emailId}`);
    return response.data;
  }

  async getSyncedEmails(params?: { limit?: number }): Promise<SyncedEmail[]> {
    const response = await this.client.get<SyncedEmail[]>('/gmail/synced-emails', { params });
    return response.data;
  }

  async getClassifications(): Promise<Record<string, EmailClassification>> {
    const response = await this.client.get<Record<string, EmailClassification>>('/gmail/classifications');
    return response.data;
  }

  async getSyncStatus(): Promise<SyncStatus> {
    const response = await this.client.get<SyncStatus>('/gmail/sync-status');
    return response.data;
  }

  async triggerSync(): Promise<SyncResult> {
    const response = await this.client.post<SyncResult>('/gmail/sync');
    return response.data;
  }

  async analyzeScheduled(): Promise<any> {
    const response = await this.client.post('/gmail/analyze-scheduled');
    return response.data;
  }

  async generateDraft(emailId: string): Promise<EmailDraft> {
    const response = await this.client.post<{
      draft_id: string;
      approval_id: string;
      recipient: string;
      subject: string;
      body: string;
      body_html?: string;
      thread_id?: string;
      email_id?: string;
      status: string;
    }>(`/gmail/emails/${emailId}/draft`);
    const d = response.data;
    return {
      id: d.draft_id,
      user_id: "",
      email_id: d.email_id,
      thread_id: d.thread_id,
      recipient: d.recipient,
      subject: d.subject,
      body: d.body,
      body_html: d.body_html || undefined,
      approval_id: d.approval_id,
      status: d.status as EmailDraft["status"],
      created_at: "",
      updated_at: "",
    };
  }

  async approveDraft(draftId: string, decision?: { recipient?: string; subject?: string; body?: string; body_html?: string | null; comment?: string }): Promise<any> {
    const response = await this.client.post(`/approvals/${draftId}/approve`, decision);
    return response.data;
  }

  async sendDraft(draftId: string): Promise<any> {
    const response = await this.client.post(`/gmail/drafts/${draftId}/send`);
    return response.data;
  }

  // ============================================================================
  // Olostep Email Context Enrichment API Methods
  // ============================================================================

  async olostepStatus(): Promise<OlostepStatusResponse> {
    const response = await this.client.get<OlostepStatusResponse>('/olostep/status');
    return response.data;
  }

  async olostepEnrich(topic: string, approvedUrl?: string | null): Promise<OlostepEnrichResult> {
    const response = await this.client.post<OlostepEnrichResult>(
      '/olostep/enrich',
      undefined,
      { params: { topic, ...(approvedUrl ? { approved_url: approvedUrl } : {}) } },
    );
    return response.data;
  }

  async olostepValidateUrl(url: string): Promise<OlostepValidateUrlResponse> {
    const response = await this.client.post<OlostepValidateUrlResponse>(
      '/olostep/validate-url',
      undefined,
      { params: { url } },
    );
    return response.data;
  }
}

export const api = new ApiClient();