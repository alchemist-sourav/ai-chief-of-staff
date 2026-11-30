import axios, { AxiosError, AxiosInstance, InternalAxiosRequestConfig } from 'axios';
import type { TokenResponse, UserMeResponse } from '@/types/api';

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
}

export const api = new ApiClient();