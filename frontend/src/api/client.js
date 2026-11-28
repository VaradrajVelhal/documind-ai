import axios from 'axios';

const SESSION_AUTH_KEY = 'documind_basic_auth';

export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000';

export function getStoredCredentials() {
  try {
    const raw = sessionStorage.getItem(SESSION_AUTH_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (parsed?.username && parsed?.password) {
      return parsed;
    }
    return null;
  } catch {
    return null;
  }
}

export function setStoredCredentials(username, password) {
  sessionStorage.setItem(
    SESSION_AUTH_KEY,
    JSON.stringify({ username, password }),
  );
}

export function clearStoredCredentials() {
  sessionStorage.removeItem(SESSION_AUTH_KEY);
}

function encodeBasicToken(username, password) {
  const bytes = new TextEncoder().encode(`${username}:${password}`);
  let binary = '';
  bytes.forEach((b) => {
    binary += String.fromCharCode(b);
  });
  return btoa(binary);
}

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 120000,
});

apiClient.interceptors.request.use((config) => {
  const creds = getStoredCredentials();
  if (creds) {
    config.headers.Authorization = `Basic ${encodeBasicToken(
      creds.username,
      creds.password,
    )}`;
  }
  return config;
});

export async function uploadDocument({ file, title, onUploadProgress }) {
  const formData = new FormData();
  formData.append('file', file);
  if (title?.trim()) {
    formData.append('title', title.trim());
  }

  const response = await apiClient.post('/api/documents/upload/', formData, {
    headers: {
      'Content-Type': 'multipart/form-data',
    },
    onUploadProgress,
  });
  return response.data;
}

export async function deleteDocument(documentId) {
  await apiClient.delete(`/api/documents/${documentId}/`);
}

export async function askQuestion({ question, documentId }) {
  const payload = { question };
  if (documentId !== null && documentId !== undefined) {
    payload.document_id = documentId;
  }

  const response = await apiClient.post('/api/chat/ask/', payload, {
    headers: {
      'Content-Type': 'application/json',
    },
  });
  return response.data;
}

export async function askQuestionStream({
  question,
  documentId,
  signal,
  onStart,
  onToken,
  onCitations,
  onComplete,
}) {
  const payload = { question };
  if (documentId !== null && documentId !== undefined) {
    payload.document_id = documentId;
  }

  const headers = {
    'Content-Type': 'application/json',
  };
  const creds = getStoredCredentials();
  if (creds) {
    headers.Authorization = `Basic ${encodeBasicToken(
      creds.username,
      creds.password,
    )}`;
  }

  let response;
  try {
    response = await fetch(`${API_BASE_URL}/api/chat/stream/`, {
      method: 'POST',
      headers,
      body: JSON.stringify(payload),
      signal,
    });
  } catch (networkErr) {
    const err = new Error(
      `Unable to reach the backend at ${API_BASE_URL}. Ensure the Django server is running.`,
    );
    err.retryable = true;
    throw err;
  }

  if (!response.ok) {
    let data = null;
    try {
      data = await response.json();
    } catch {
      // Ignore non-JSON body
    }
    const err = new Error(
      response.status === 401 || response.status === 403
        ? 'Authentication failed. Please check your username and password.'
        : data?.detail || `Request failed with status ${response.status}.`,
    );
    err.status = response.status;
    err.retryable = data?.retryable === true || response.status === 503;
    throw err;
  }

  if (!response.body) {
    throw new Error('Streaming is not supported by this browser.');
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() ?? '';

      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed) continue;

        const event = JSON.parse(trimmed);
        if (event.type === 'start') {
          onStart?.();
        } else if (event.type === 'token') {
          onToken?.(event.text || '');
        } else if (event.type === 'citations') {
          onCitations?.(event.citations || []);
        } else if (event.type === 'error') {
          const err = new Error(
            event.detail || 'An error occurred while streaming the response.',
          );
          err.retryable = Boolean(event.retryable);
          throw err;
        } else if (event.type === 'complete') {
          onComplete?.();
        }
      }
    }

    const trailing = buffer.trim();
    if (trailing) {
      const event = JSON.parse(trailing);
      if (event.type === 'token') {
        onToken?.(event.text || '');
      } else if (event.type === 'citations') {
        onCitations?.(event.citations || []);
      } else if (event.type === 'error') {
        const err = new Error(
          event.detail || 'An error occurred while streaming the response.',
        );
        err.retryable = Boolean(event.retryable);
        throw err;
      } else if (event.type === 'complete') {
        onComplete?.();
      }
    }
  } finally {
    reader.releaseLock();
  }
}

export function extractApiError(error) {
  if (!error) return 'An unexpected error occurred.';

  if (error.response) {
    const { status, data } = error.response;
    if (status === 401 || status === 403) {
      return 'Authentication failed. Please check your username and password.';
    }
    if (typeof data === 'string' && data.trim()) {
      return data;
    }
    if (data?.detail) {
      return data.detail;
    }
    if (data && typeof data === 'object') {
      const messages = Object.entries(data)
        .flatMap(([field, val]) => {
          const list = Array.isArray(val) ? val : [val];
          return list.map((msg) => `${field}: ${msg}`);
        })
        .filter(Boolean);
      if (messages.length > 0) {
        return messages.join(' ');
      }
    }
    return `Request failed with status ${status}.`;
  }

  if (error.request) {
    return `Unable to reach the backend at ${API_BASE_URL}. Ensure the Django server is running.`;
  }

  return error.message || 'An unexpected error occurred.';
}

export function isRetryableError(error) {
  if (!error) return false;
  if (error.retryable === true) return true;
  if (error.response?.data?.retryable === true) return true;
  if (error.response?.status === 503 || error.status === 503) return true;
  return Boolean(error.request && !error.response);
}
