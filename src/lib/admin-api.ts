import type { MenuItem } from '../data/menu';
import { apiPath } from './api';
import type { CatalogueCategory } from './types';

export interface AdminUser {
  id: number;
  email: string;
  name: string;
}

export interface AdminProduct extends MenuItem {
  slug: string;
  categoryName: string;
  imageKey?: string | null;
  imageAlt?: string | null;
  subcategory?: string | null;
  isAvailable: boolean;
  sortOrder: number;
  updatedAt?: string;
}

export interface DashboardSummary {
  todayOrders: number;
  pendingConfirmation: number;
  upcomingDeliveries: number;
  bookedValue: number;
  collectedRevenue: number;
  outstanding: number;
  pendingApprovals: number;
}

export interface OrderCustomer {
  id: number;
  name: string;
  phone: string;
  email?: string | null;
}

export interface OrderItem {
  id: number;
  productId?: string | null;
  name: string;
  unit: string;
  quantity: number;
  unitPrice: number;
  lineTotal: number;
  customizations?: string | null;
  isCustom: boolean;
}

export interface AdminOrder {
  id: number;
  orderNumber: string;
  status: string;
  source: string;
  customer: OrderCustomer;
  items: OrderItem[];
  subtotal: number;
  discount: number;
  delivery: number;
  total: number;
  paidAmount: number;
  balance: number;
  deliveryType: string;
  deliveryDate?: string | null;
  deliveryAddress?: string | null;
  notes?: string | null;
  rawIntakeText?: string | null;
  createdAt?: string | null;
  updatedAt?: string | null;
}

export interface PendingAction {
  id: number;
  agentName: string;
  actionType: string;
  payload: Record<string, unknown>;
  summary: string;
  status: string;
  missingFields: string[];
  idempotencyKey: string;
  createdAt?: string | null;
}

export interface AssistantReply {
  conversation_id: string;
  agent: string;
  message: string;
  proposal_id?: number | null;
  data?: Record<string, unknown> | null;
}

export interface ConversationMessage {
  role: 'user' | 'assistant';
  content: string;
}

export interface ConversationDetail {
  conversationId: string;
  status: string;
  draft: Record<string, unknown>;
  missingFields: string[];
  proposalId?: number | null;
  messages: ConversationMessage[];
  updatedAt?: string | null;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const isForm = init.body instanceof FormData;
  const response = await fetch(apiPath(path), {
    ...init,
    headers: {
      ...(isForm ? {} : { 'Content-Type': 'application/json' }),
      ...(init.headers || {}),
    },
    credentials: 'include',
  });
  if (response.status === 204) return undefined as T;
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = body.detail;
    const error = new Error(typeof detail === 'string' ? detail : `Request failed (${response.status})`) as Error & { status?: number };
    error.status = response.status;
    throw error;
  }
  return body as T;
}

export const adminApi = {
  login: (email: string, password: string) =>
    request<AdminUser>('/api/v1/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    }),
  logout: () => request<void>('/api/v1/auth/logout', { method: 'POST' }),
  me: () => request<AdminUser>('/api/v1/auth/me'),
  summary: () => request<DashboardSummary>('/api/v1/admin/dashboard/summary'),
  categories: () => request<CatalogueCategory[]>('/api/v1/admin/categories'),
  products: (params = '') => request<AdminProduct[]>(`/api/v1/admin/products${params}`),
  createProduct: (payload: Record<string, unknown>) =>
    request<AdminProduct>('/api/v1/admin/products', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateProduct: (slug: string, payload: Record<string, unknown>) =>
    request<AdminProduct>(`/api/v1/admin/products/${slug}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  archiveProduct: (slug: string) =>
    request<AdminProduct>(`/api/v1/admin/products/${slug}`, { method: 'DELETE' }),
  uploadImage: (slug: string, file: File) => {
    const form = new FormData();
    form.append('file', file);
    return request<AdminProduct>(`/api/v1/admin/products/${slug}/image`, {
      method: 'POST',
      body: form,
    });
  },
  orders: (params = '') => request<{ orders: AdminOrder[]; total: number }>(`/api/v1/admin/orders${params}`),
  order: (id: number) => request<AdminOrder>(`/api/v1/admin/orders/${id}`),
  updateOrderStatus: (id: number, status: string) =>
    request<AdminOrder>(`/api/v1/admin/orders/${id}/status`, {
      method: 'POST',
      body: JSON.stringify({ status }),
    }),
  addPayment: (id: number, payload: Record<string, unknown>) =>
    request(`/api/v1/admin/orders/${id}/payments`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  proposals: (status = 'pending') =>
    request<PendingAction[]>(`/api/v1/admin/proposals?status=${encodeURIComponent(status)}`),
  approveProposal: (id: number) =>
    request<AdminOrder>(`/api/v1/admin/proposals/${id}/approve`, { method: 'POST' }),
  rejectProposal: (id: number, reason: string) =>
    request<PendingAction>(`/api/v1/admin/proposals/${id}/reject`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),
  editProposal: (id: number, payload: Record<string, unknown>, summary?: string) =>
    request<PendingAction>(`/api/v1/admin/proposals/${id}`, {
      method: 'PATCH',
      body: JSON.stringify({ payload, summary }),
    }),
  chat: (message: string, mode: string, conversationId?: string) =>
    request<AssistantReply>('/api/v1/admin/assistant/chat', {
      method: 'POST',
      body: JSON.stringify({ message, mode, conversation_id: conversationId }),
    }),
  parseOrder: (message: string, conversationId?: string) =>
    request<AssistantReply>('/api/v1/admin/order-intake/parse', {
      method: 'POST',
      body: JSON.stringify({ message, conversation_id: conversationId }),
    }),
  conversation: (conversationId: string) =>
    request<ConversationDetail>(`/api/v1/admin/assistant/conversations/${encodeURIComponent(conversationId)}`),
};
