import { CATEGORIES, MENU_DATA } from '../data/menu';
import type { Catalogue } from './types';

const INTERNAL_BACKEND_URL = process.env.BACKEND_URL?.trim() || 'http://127.0.0.1:8000';

function backendUrl(path: string): string {
  return `${INTERNAL_BACKEND_URL.replace(/\/$/, '')}${path}`;
}

export const API_PREFIX = process.env.NEXT_PUBLIC_API_BASE_URL?.trim() || '/backend';

export function apiPath(path: string): string {
  return `${API_PREFIX.replace(/\/$/, '')}${path}`;
}

export function fallbackCatalogue(): Catalogue {
  return {
    categories: CATEGORIES.map((category) => ({
      id: category.id,
      name: category.name,
      icon: category.icon,
      note: 'note' in category ? category.note : null,
    })),
    products: MENU_DATA,
  };
}

export async function getPublicCatalogue(): Promise<Catalogue> {
  try {
    const response = await fetch(backendUrl('/api/v1/public/catalogue'), {
      cache: 'no-store',
      signal: AbortSignal.timeout(4000),
    });
    if (!response.ok) {
      return fallbackCatalogue();
    }
    const data = (await response.json()) as Catalogue;
    if (!data.products?.length) {
      return fallbackCatalogue();
    }
    return data;
  } catch {
    // The existing static catalogue keeps the storefront usable while the API is offline.
    return fallbackCatalogue();
  }
}

export async function publicApiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(apiPath(path), {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(init.headers || {}),
    },
    credentials: 'include',
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || `Request failed (${response.status})`);
  }
  return (await response.json()) as T;
}
