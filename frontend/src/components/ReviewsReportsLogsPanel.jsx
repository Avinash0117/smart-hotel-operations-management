import React, { useEffect, useState } from 'react';
import { hotelApi } from '../api/client';
import StatusBadge from './StatusBadge';

export function ReviewsPanel() {
  const [data, setData] = useState({ reviews: [], flagged_rooms_for_review: [], before_after: {} });
  const [form, setForm] = useState({ property_id: 'AZZURRO-MAIN', room_number: '302', rating: 2, category: 'cleanliness', feedback: 'Bathroom had dust and hair on arrival' });
  const [actionMap, setActionMap] = useState({});

  const load = async () => setData(await hotelApi.getReviews());
  useEffect(() => { load(); }, []);

  const submit = async (e) => {
    e.preventDefault();
    await hotelApi.createReview({ ...form, rating: Number(form.rating) });
    await load();
  };

  const saveInv = async (r) => {
    const ed = actionMap[r.id] || {};
    await hotelApi.updateReview(r.id, {
      investigation_status: ed.investigation_status || 'COMPLETED',
      outcome: ed.outcome ?? r.outcome,
      corrective_action: ed.corrective_action ?? r.corrective_action,
    });
    await load();
  };

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
        <div className="bg-white border rounded-xl p-3"><div className="text-xs text-slate-500">Total Reviews</div><div className="text-xl font-bold">{data.total_reviews || 0}</div></div>
        <div className="bg-white border rounded-xl p-3"><div className="text-xs text-slate-500">Avg Rating</div><div className="text-xl font-bold">{data.average_rating || 0}</div></div>
        <div className="bg-white border rounded-xl p-3"><div className="text-xs text-slate-500">Neg. Cleanliness</div><div className="text-xl font-bold text-red-600">{data.negative_cleanliness_reviews || 0}</div></div>
        <div className="bg-white border rounded-xl p-3"><div className="text-xs text-slate-500">HK Verification Rate</div><div className="text-xl font-bold text-emerald-600">{data.housekeeping_verification_rate_pct || 0}%</div></div>
        <div className="bg-white border rounded-xl p-3"><div className="text-xs text-slate-500">Missing Evidence Rate</div><div className="text-xl font-bold text-amber-600">{data.missing_evidence_rate_pct || 0}%</div></div>
      </div>

      <form onSubmit={submit} className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm space-y-3">
        <h3 className="font-bold text-slate-900">Record Guest Review & Auto-Match Operational Evidence</h3>
        <div className="flex flex-wrap gap-2">
          <input
            type="text"
            value={form.room_number}
            onChange={(e) => setForm((f) => ({ ...f, room_number: e.target.value }))}
            placeholder="Room #"
            className="border rounded-lg px-2.5 py-1.5 text-sm w-24"
          />
          <select
            value={form.rating}
            onChange={(e) => setForm((f) => ({ ...f, rating: e.target.value }))}
            className="border rounded-lg px-2.5 py-1.5 text-sm"
          >
            {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n} Star(s)</option>)}
          </select>
          <input
            type="text"
            value={form.feedback}
            onChange={(e) => setForm((f) => ({ ...f, feedback: e.target.value }))}
            placeholder="Guest feedback..."
            className="flex-1 min-w-[220px] border rounded-lg px-3 py-1.5 text-sm"
            required
          />
          <button type="submit" className="bg-blue-600 text-white text-sm font-semibold px-4 py-1.5 rounded-lg">
            Log & Match Evidence
          </button>
        </div>
      </form>

      <div className="space-y-3">
        {(data.reviews || []).map((r) => {
          const ed = actionMap[r.id] || {};
          const ev = r.evidence_summary || {};
          return (
            <div key={r.id} className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm space-y-2">
              <div className="flex items-center justify-between flex-wrap gap-2">
                <div className="font-bold text-sm">Room {r.room_number || 'N/A'} • Rating: {r.rating}/5 ({r.category})</div>
                <StatusBadge status={r.investigation_status} />
              </div>
              <p className="text-xs text-slate-700">{r.feedback}</p>
              <div className="bg-slate-50 border rounded-lg p-2.5 text-xs space-y-1">
                <div>
                  <strong>Matched Evidence:</strong> {ev.matched_housekeeping_tasks?.length || 0} HK task(s) •{' '}
                  {ev.matched_proof_photos?.length || 0} photo(s) •{' '}
                  {ev.prior_reception_complaints?.length || 0} prior reception complaint(s)
                </div>
                {ev.missing_information?.length > 0 && (
                  <div className="text-amber-700">Missing Info: {ev.missing_information.join(' • ')}</div>
                )}
              </div>
              <div className="flex flex-wrap gap-2 text-xs">
                <select
                  value={ed.outcome ?? r.outcome}
                  onChange={(e) => setActionMap((m) => ({ ...m, [r.id]: { ...ed, outcome: e.target.value } }))}
                  className="border rounded px-2 py-1.5"
                >
                  <option value="">Select fair outcome...</option>
                  <option value="CLEANING_NOT_COMPLETED">Cleaning was not completed</option>
                  <option value="QUALITY_INSUFFICIENT">Completed but quality insufficient</option>
                  <option value="EVIDENCE_MISSING">Evidence was missing</option>
                  <option value="COMMUNICATION_FAILED">Communication failed</option>
                  <option value="UNVERIFIED">Cannot be verified</option>
                  <option value="ADDITIONAL_INVESTIGATION_REQUIRED">Additional investigation required</option>
                </select>
                <input
                  type="text"
                  placeholder="Corrective action (training, checklist update...)"
                  value={ed.corrective_action ?? r.corrective_action}
                  onChange={(e) => setActionMap((m) => ({ ...m, [r.id]: { ...ed, corrective_action: e.target.value } }))}
                  className="flex-1 min-w-[200px] border rounded px-2 py-1.5"
                />
                <button
                  onClick={() => saveInv(r)}
                  className="bg-emerald-600 text-white px-3 py-1.5 rounded-lg font-semibold"
                >
                  Complete Fair Review
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function ReportsPanel() {
  const [rep, setRep] = useState(null);
  useEffect(() => { hotelApi.getDailyReport().then(setRep); }, []);

  if (!rep) return <div className="text-sm text-slate-500">Loading daily report...</div>;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-bold text-slate-900">Daily Hotel Operational Report</h2>
        <button onClick={() => hotelApi.getDailyReport().then(setRep)} className="bg-slate-800 text-white text-xs px-3 py-1.5 rounded-lg">
          Refresh Report
        </button>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs">
        <div className="bg-white border rounded-xl p-4 space-y-1">
          <div className="font-bold text-sm text-slate-900">Rooms & Occupancy</div>
          <div>Hotel Time: <strong>{rep.hotel_time || '--:--'}</strong></div>
          <div>Occupied: <strong>{rep.rooms_summary.occupied}</strong> / {rep.rooms_summary.total}</div>
          <div>Clean & Free: <strong>{rep.rooms_summary.available_clean}</strong></div>
          <div>Dirty: <strong>{rep.rooms_summary.dirty}</strong></div>
        </div>
        <div className="bg-white border rounded-xl p-4 space-y-1">
          <div className="font-bold text-sm text-slate-900">Events, Replies & Notices</div>
          <div>Events Processed: <strong>{rep.events_processed}</strong></div>
          <div>Guest Messages Replied: <strong>{rep.messages_replied}</strong></div>
          <div>Notices Received: <strong>{rep.notices.length}</strong></div>
          <div>Active Maintenance: <strong>{rep.maintenance_summary.active}</strong></div>
        </div>
        <div className="bg-white border rounded-xl p-4 space-y-1">
          <div className="font-bold text-sm text-slate-900">Quality & Inventory</div>
          <div>Inventory Decision: <strong>{rep.inventory_report.overall_decision}</strong></div>
          <div>Open Complaints: <strong>{rep.complaints_summary.open}</strong></div>
          <div>Active Incidents: <strong>{rep.incidents_summary.active}</strong></div>
          <div>Avg Guest Rating: <strong>{rep.reviews.average_rating}</strong></div>
        </div>
      </div>
    </div>
  );
}

export function LogsPanel() {
  const [logs, setLogs] = useState({ application_logs: [], api_audit_logs: [] });
  const load = () => hotelApi.getLogs().then(setLogs);
  useEffect(() => { load(); }, []);

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-bold text-slate-900">System & Assessment API Audit Logs</h2>
        <button onClick={load} className="bg-slate-800 text-white text-xs px-3 py-1.5 rounded-lg">Refresh Logs</button>
      </div>
      <div className="bg-white border rounded-xl p-4 overflow-x-auto">
        <h3 className="font-bold text-xs text-slate-700 mb-2">Assessment API Call Audit</h3>
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 border-b">
            <tr>
              <th className="p-2">Time</th>
              <th className="p-2">Method</th>
              <th className="p-2">Endpoint</th>
              <th className="p-2">Status</th>
              <th className="p-2">Hotel Time</th>
              <th className="p-2">Latency</th>
              <th className="p-2">Error</th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {logs.api_audit_logs.slice(0, 40).map((l) => (
              <tr key={l.id}>
                <td className="p-2 font-mono">{l.created_at.slice(11, 19)}</td>
                <td className="p-2 font-bold">{l.method}</td>
                <td className="p-2 font-mono">{l.endpoint}</td>
                <td className="p-2">{l.status_code || 'ERR'}</td>
                <td className="p-2 font-mono">{l.hotel_time || '--:--'}</td>
                <td className="p-2">{l.duration_ms} ms</td>
                <td className="p-2 text-red-600 max-w-xs truncate">{l.error || '-'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
