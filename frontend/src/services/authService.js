import axiosInstance from './axios';

function saveSession(data) {
  if (!data.token || !data.user) {
    throw new Error('The authentication service returned an invalid session.');
  }
  localStorage.setItem('token', data.token);
  localStorage.setItem('user', JSON.stringify(data.user));
  return { user: data.user, token: data.token };
}

function rethrowAuthError(error) {
  throw new Error(error.response?.data?.detail || error.message || 'Authentication failed.');
}

const authService = {
  async login(email, password) {
    try {
      const { data } = await axiosInstance.post('/auth/login', { email, password });
      return saveSession(data);
    } catch (error) {
      rethrowAuthError(error);
    }
  },

  async register(user) {
    try {
      const { data } = await axiosInstance.post('/auth/register', user);
      return saveSession(data);
    } catch (error) {
      rethrowAuthError(error);
    }
  },

  logout() {
    localStorage.removeItem('token');
    localStorage.removeItem('user');
  },

  getCurrentUser() {
    const storedUser = localStorage.getItem('user');
    return storedUser ? JSON.parse(storedUser) : null;
  },

  getToken() {
    return localStorage.getItem('token');
  },

  isAuthenticated() {
    return Boolean(localStorage.getItem('token'));
  },
};

export default authService;
