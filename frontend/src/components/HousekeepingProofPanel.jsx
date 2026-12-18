import React, { useEffect, useState } from 'react';
import { Camera, CheckCircle2, CloudOff, RefreshCw, ShieldAlert, Upload } from 'lucide-react';
import { hotelApi } from '../api/client';
import StatusBadge from './StatusBadge';

const OFFLINE_QUEUE_KEY = 'azzurro_offline_hk_queue_v1';

export default function HousekeepingProofPanel({ mode = 'housekeeping', onRefreshSnapshot }) {
  const [data, setData] = useState({ tasks: [], photos: [], summary: {}, api_limitation_note: '' });
  const [roomNumber, setRoomNumber] = useState('102');
  const [cleanerId, setCleanerId] = useState('cleaner-1');
  const [offlineMode, setOfflineMode] = useState(false);
  const [offlineQueue, setOfflineQueue] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem(OFFLINE_QUEUE_KEY) || '[]');
    } catch {
      return [];
    }
  });
  const [selectedTaskId, setSelectedTaskId] = useState('');
  const [file, setFile] = useState(null);
  const [statusMsg, setStatusMsg] = useState('');

  const load = async () => {
    const res = await hotelApi.getHousekeeping();
    setData(res);
    if (!selectedTaskId && res.tasks.length > 0) setSelectedTaskId(String(res.tasks[0].id));
  };

  useEffect(() => {
    load();
  }, []);

  useEffect(() => {
    localStorage.setItem(OFFLINE_QUEUE_KEY, JSON.stringify(offlineQueue));
  }, [offlineQueue]);

  const handleCreateTask = async (e) => {
    e.preventDefault();
    if (offlineMode) {
      const item = {
        client_submission_id: `offline-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        property_id: 'AZZURRO-MAIN',
        room_number: roomNumber,
        cleaner_id: cleanerId,
        activities: ['Strip & replace linens', 'Sanitize bathroom & drains', 'Restock amenities'],
      };
      setOfflineQueue((q) => [...q, item]);
      setStatusMsg('Saved offline task in local pending synchronization queue.');
      return;
    }
    await hotelApi.createHousekeepingTask({ property_id: 'AZZURRO-MAIN', room_number: roomNumber, cleaner_id: cleanerId });
    setStatusMsg(`Task created for Room ${roomNumber}`);
    await load();
    onRefreshSnapshot?.();
  };

  const handleUploadProof = async (e) => {
    e.preventDefault();
    if (!file) return;
    if (offlineMode) {
      const reader = new FileReader();
      reader.onload = () => {
        setOfflineQueue((q) => [
          ...q,
          {
            client_submission_id: `offline-proof-${Date.now()}`,
            property_id: 'AZZURRO-MAIN',
            room_number: roomNumber,
            cleaner_id: cleanerId,
            filename: file.name,
            photo_base64: reader.result,
          },
        ]);
        setStatusMsg('Weak connectivity mode: Photo proof saved to offline sync queue.');
        setFile(null);
      };
      reader.readAsDataURL(file);
      return;
    }
    if (!selectedTaskId) return;
    const fd = new FormData();
    fd.append('cleaner_id', cleanerId);
    fd.append('client_submission_id', `online-${selectedTaskId}-${Date.now()}`);
    fd.append('photo', file);
    const res = await hotelApi.uploadProof(selectedTaskId, fd);
    setStatusMsg(
      res.duplicate_warning
        ? 'WARNING: Duplicate or highly similar photograph detected — flagged for human review!'
        : 'Proof photo uploaded and queued for fast verification.'
    );
    setFile(null);
    await load();
  };

  const handleSyncOffline = async () => {
    if (offlineQueue.length === 0) return;
    const res = await hotelApi.syncOfflineBatch(offlineQueue);
    setOfflineQueue([]);
    setOfflineMode(false);
    setStatusMsg(`Synchronized ${res.synced_count} offline submission(s) safely with deduplication.`);
    await load();
  };

  const handleReview = async (photoId, review_status) => {
    await hotelApi.reviewPhoto(photoId, { review_status, reviewer_notes: `Reviewed as ${review_status}` });
    await load();
  };

  const sum = data.summary || {};

  return (
    <div className="space-y-5">
      {data.api_limitation_note && (
        <div className="bg-blue-50 border border-blue-200 text-blue-900 rounded-xl p-3 text-xs">
          <strong>API Integration Note:</strong> {data.api_limitation_note}
        </div>
      )}

      {/* Summary KPIs */}
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-2.5">
        {[
          ['Total Tasks', sum.total_tasks || 0],
          ['Pending', sum.pending_tasks || 0],
          ['Completed', sum.completed_tasks || 0],
          ['Awaiting Verif.', sum.awaiting_verification || 0],
          ['Verified', sum.verified_tasks || 0],
          ['Missing Photos', sum.missing_photographs || 0],
          ['Duplicate Alerts', sum.duplicate_photo_warnings || 0],
        ].map(([lbl, val]) => (
          <div key={lbl} className="bg-white border border-slate-200 rounded-lg p-3">
            <div className="text-[11px] text-slate-500">{lbl}</div>
            <div className="text-xl font-bold text-slate-900">{val}</div>
          </div>
        ))}
      </div>

      {/* Offline Toggle + Fast Mobile Cleaner Workflow */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm space-y-3">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <h3 className="font-bold text-slate-900">1-Tap Cleaner Task & Offline Queue</h3>
            <button
              onClick={() => setOfflineMode((v) => !v)}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold ${
                offlineMode ? 'bg-amber-600 text-white' : 'bg-slate-100 text-slate-700'
              }`}
            >
              <CloudOff className="w-3.5 h-3.5" />
              {offlineMode ? 'Offline Mode ON (Basement)' : 'Simulate Weak Connectivity'}
            </button>
          </div>

          <form onSubmit={handleCreateTask} className="flex flex-wrap gap-2">
            <input
              type="text"
              value={roomNumber}
              onChange={(e) => setRoomNumber(e.target.value)}
              placeholder="Room #"
              className="border border-slate-300 rounded-lg px-3 py-2 text-sm w-28"
            />
            <select
              value={cleanerId}
              onChange={(e) => setCleanerId(e.target.value)}
              className="border border-slate-300 rounded-lg px-3 py-2 text-sm"
            >
              <option value="cleaner-1">cleaner-1</option>
              <option value="cleaner-2">cleaner-2</option>
            </select>
            <button type="submit" className="bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold px-4 py-2 rounded-lg">
              Assign / Log Task
            </button>
          </form>

          {offlineQueue.length > 0 && (
            <div className="bg-amber-50 border border-amber-300 rounded-lg p-3 flex items-center justify-between gap-2">
              <div className="text-xs text-amber-900 font-medium">
                {offlineQueue.length} item(s) waiting in offline synchronization queue
              </div>
              <button
                onClick={handleSyncOffline}
                className="inline-flex items-center gap-1 bg-amber-600 hover:bg-amber-700 text-white text-xs font-semibold px-3 py-1.5 rounded-lg"
              >
                <RefreshCw className="w-3.5 h-3.5" /> Sync Now
              </button>
            </div>
          )}
        </div>

        <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm space-y-3">
          <h3 className="font-bold text-slate-900 flex items-center gap-2">
            <Camera className="w-4 h-4 text-blue-600" /> Fast Proof-of-Work Photo Submission (Glove-Friendly)
          </h3>
          <form onSubmit={handleUploadProof} className="space-y-2.5">
            <div className="flex flex-wrap gap-2">
              <select
                value={selectedTaskId}
                onChange={(e) => setSelectedTaskId(e.target.value)}
                className="flex-1 border border-slate-300 rounded-lg px-3 py-2 text-sm"
              >
                {data.tasks.map((t) => (
                  <option key={t.id} value={t.id}>
                    Task #{t.id} — Room {t.room_number} ({t.verification_status})
                  </option>
                ))}
              </select>
              <input
                type="file"
                accept="image/*"
                onChange={(e) => setFile(e.target.files?.[0] || null)}
                className="text-xs border border-slate-300 rounded-lg p-1.5"
              />
            </div>
            <button
              type="submit"
              disabled={!file}
              className="w-full py-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-40 text-white font-bold text-sm"
            >
              Submit Proof Photo & Complete Task
            </button>
          </form>
          {statusMsg && <div className="text-xs font-medium text-blue-800 bg-blue-50 p-2 rounded">{statusMsg}</div>}
        </div>
      </div>

      {/* Reception Verification Queue */}
      <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm">
        <h3 className="font-bold text-slate-900 mb-3">
          {mode === 'proof' ? 'Receptionist Photo Verification & Duplicate Detection Queue' : 'Housekeeping Tasks & Checklists'}
        </h3>
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3 mb-5">
          {data.photos.map((p) => (
            <div
              key={p.id}
              className={`border rounded-xl p-3 space-y-2 ${
                p.duplicate_warning ? 'border-red-400 bg-red-50' : 'border-slate-200 bg-slate-50'
              }`}
            >
              <div className="flex items-center justify-between text-xs">
                <span className="font-bold">Room {p.room_number} • {p.cleaner_id}</span>
                <StatusBadge status={p.review_status} />
              </div>
              {p.duplicate_warning && (
                <div className="text-xs text-red-800 font-semibold flex items-center gap-1">
                  <ShieldAlert className="w-4 h-4" />
                  Similar/duplicate of Photo #{p.similar_to_photo_id} ({Math.round(p.similarity_score * 100)}%) — Human check required
                </div>
              )}
              <img
                src={`/uploads/${p.file_path.split(/[/\\]/).pop()}`}
                alt={`Room ${p.room_number}`}
                className="w-full h-32 object-cover rounded-lg border border-slate-200 bg-white"
              />
              <div className="flex gap-2">
                <button
                  onClick={() => handleReview(p.id, 'VERIFIED')}
                  className="flex-1 bg-emerald-600 text-white text-xs font-semibold py-1.5 rounded-lg"
                >
                  Verify
                </button>
                <button
                  onClick={() => handleReview(p.id, 'NEEDS_RECLEAN')}
                  className="flex-1 bg-orange-600 text-white text-xs font-semibold py-1.5 rounded-lg"
                >
                  Re-Clean
                </button>
              </div>
            </div>
          ))}
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 border-b text-slate-600">
              <tr>
                <th className="p-2">Task</th>
                <th className="p-2">Room</th>
                <th className="p-2">Cleaner</th>
                <th className="p-2">Activities</th>
                <th className="p-2">SLA Deadline</th>
                <th className="p-2">Status</th>
                <th className="p-2">Verification</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {data.tasks.map((t) => (
                <tr key={t.id}>
                  <td className="p-2 font-mono">#{t.id}</td>
                  <td className="p-2 font-bold">{t.room_number}</td>
                  <td className="p-2">{t.cleaner_id}</td>
                  <td className="p-2 max-w-xs">{(t.activities || []).join(', ')}</td>
                  <td className="p-2 font-mono">{t.deadline_hotel_time || '--:--'}</td>
                  <td className="p-2"><StatusBadge status={t.status} /></td>
                  <td className="p-2"><StatusBadge status={t.verification_status} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
