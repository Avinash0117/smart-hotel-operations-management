import axios from 'axios';

const api = axios.create({
  baseURL: '/api',
  timeout: 12000,
});

export const hotelApi = {
  getSnapshot: () => api.get('/dashboard/snapshot').then((r) => r.data),
  syncNow: () => api.post('/simulation/sync').then((r) => r.data),
  toggleAutoPilot: (enabled) => api.post('/simulation/autopilot', { enabled }).then((r) => r.data),
  switchMode: (mode) => api.post('/simulation/mode', { mode }).then((r) => r.data),
  resetCache: () => api.post('/simulation/reset-cache').then((r) => r.data),

  assignRoom: (booking_id, room, reason = 'Manual operator assignment') =>
    api.post('/operations/assign', { booking_id, room, reason }).then((r) => r.data),
  cleanRoom: (room) => api.post('/operations/clean', { room }).then((r) => r.data),
  repairRoom: (room, issue = 'Manual maintenance dispatch') =>
    api.post('/operations/repair', { room, issue }).then((r) => r.data),
  replyMessage: (payload) => api.post('/operations/reply', payload).then((r) => r.data),
  resolveNotice: (id, resolution_notes) =>
    api.post(`/notices/${id}/resolve`, { resolution_notes }).then((r) => r.data),

  getComplaints: (params) => api.get('/complaints', { params }).then((r) => r.data),
  createComplaint: (data) => api.post('/complaints', data).then((r) => r.data),
  updateComplaint: (id, data) => api.patch(`/complaints/${id}`, data).then((r) => r.data),

  getHousekeeping: () => api.get('/housekeeping').then((r) => r.data),
  createHousekeepingTask: (data) => api.post('/housekeeping/tasks', data).then((r) => r.data),
  uploadProof: (taskId, formData) =>
    api.post(`/housekeeping/tasks/${taskId}/proof`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }).then((r) => r.data),
  syncOfflineBatch: (items) => api.post('/housekeeping/offline-sync', { items }).then((r) => r.data),
  reviewPhoto: (photoId, data) => api.patch(`/proof-photos/${photoId}/review`, data).then((r) => r.data),

  getInventory: (property_id) => api.get('/inventory', { params: { property_id } }).then((r) => r.data),
  upsertInventoryItem: (data) => api.post('/inventory/items', data).then((r) => r.data),
  createInventoryRequest: (data) => api.post('/inventory/requests', data).then((r) => r.data),
  processInventoryRequest: (id, action = 'ISSUE') =>
    api.post(`/inventory/requests/${id}/process`, null, { params: { action } }).then((r) => r.data),

  getIncidents: (property_id) => api.get('/incidents', { params: { property_id } }).then((r) => r.data),
  createIncident: (data) => api.post('/incidents', data).then((r) => r.data),
  actionIncident: (id, data) => api.post(`/incidents/${id}/action`, data).then((r) => r.data),

  getMaintenance: () => api.get('/maintenance').then((r) => r.data),

  getReviews: () => api.get('/reviews').then((r) => r.data),
  createReview: (data) => api.post('/reviews', data).then((r) => r.data),
  updateReview: (id, data) => api.patch(`/reviews/${id}`, data).then((r) => r.data),

  getDailyReport: () => api.get('/reports/daily').then((r) => r.data),
  getLogs: () => api.get('/logs').then((r) => r.data),
  resolveDecision: (decisionId, payload) =>
    api.post(`/decisions/${decisionId}/resolve`, payload).then((r) => r.data),
};
