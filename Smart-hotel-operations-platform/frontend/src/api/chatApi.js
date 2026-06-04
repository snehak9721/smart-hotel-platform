import axios from 'axios';

const BASE = process.env.REACT_APP_API_BASE || 'http://localhost';

// Separate instance with a generous timeout — the agent can take 20-30 s
// when it chains multiple tool calls.
const chatApi = axios.create({ baseURL: BASE, timeout: 90000 });

chatApi.interceptors.request.use((config) => {
  const token = localStorage.getItem('token');
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

// message  — current user text
// history  — [{role, content}] of prior turns, NOT including the current message
export const sendChatMessage = (message, history = []) =>
  chatApi.post('/api/chat/chat', { message, history });
