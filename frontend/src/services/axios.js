import axios from 'axios';

/**
 * Axios Instance — Centralized HTTP client with JWT interceptor.
 *
 * - Base URL: Set VITE_API_BASE_URL to the running FastAPI server if it is not localhost:8000.
 * - Request interceptor: Automatically attaches the JWT from localStorage
 *   to every outgoing request as an Authorization header.
 * - Response interceptor: If a 401 response is received, the token is
 *   cleared and the user is redirected to /login.
 */

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';

const axiosInstance = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
});

// ── Request Interceptor ────────────────────────────────────────
axiosInstance.interceptors.request.use(
  (config) => {
    const token = localStorage.getItem('token');
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    if (config.data instanceof FormData) {
      delete config.headers['Content-Type'];
    }
    return config;
  },
  (error) => Promise.reject(error),
);

// ── Response Interceptor ───────────────────────────────────────
axiosInstance.interceptors.response.use(
  (response) => response,
  (error) => {
    // If the server returns 401 (Unauthorized), clear auth state
    if (error.response?.status === 401) {
      localStorage.removeItem('token');
      localStorage.removeItem('user');
      // Redirect to login (only if not already there to avoid loops)
      if (window.location.pathname !== '/login') {
        window.location.href = '/login';
      }
    }
    return Promise.reject(error);
  },
);

export default axiosInstance;

