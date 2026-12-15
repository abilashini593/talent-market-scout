import axios from "axios";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 300000,
  headers: {
    "Content-Type": "application/json",
  },
});

export async function startScoutRun(payload) {
  const { data } = await apiClient.post("/api/runs", payload);
  return data;
}

export async function resumeScoutRun(threadId, payload) {
  const { data } = await apiClient.post(`/api/runs/${threadId}/resume`, payload);
  return data;
}

export async function fetchSamples() {
  const { data } = await apiClient.get("/api/samples");
  return data;
}

export async function checkBackendHealth() {
  const { data } = await apiClient.get("/health");
  return data;
}
