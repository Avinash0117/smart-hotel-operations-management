import React, { useEffect, useState } from 'react';
import { AlertOctagon, CheckSquare, ShieldAlert } from 'lucide-react';
import { hotelApi } from '../api/client';
import StatusBadge from './StatusBadge';

export function ComplaintsPanel() {
  const [data, setData] = useState({ complaints: [], recurring_patterns: [] });
  const [form, setForm] = useState({ property_id: 'AZZURRO-MAIN', room_number: '203', complaint_type: 'smell', description: '' });
  const [editMap, setEditMap] = useState({});
  const [err, setErr] = useState('');

  const load = async () => setData(await hotelApi.getComplaints());
  useEffect(() => { load(); }, []);

  const submit = async (e) => {
    e.preventDefault();
    setErr('');
    await hotelApi.createComplaint(form);
    setForm((f) => ({ ...f, description: '' }));
    await load();
  };

  const advance = async (c, closeRequested = false) => {
    setErr('');
    const ed = editMap[c.id] || {};
    try {
      await hotelApi.updateComplaint(c.id, {
        workflow_stage: ed.workflow_stage || c.workflow_stage,
        possible_source: ed.possible_source ?? c.possible_source,
        root_cause: ed.root_cause ?? c.root_cause,
        action_taken: ed.action_taken ?? c.action_taken,
        verified_by: ed.verified_by ?? c.verified_by,
        close_requested: closeRequested,
      });
      await load();
    } catch (e) {
      setErr(e.response?.data?.detail || e.message);
    }
  };

  return (
    <div className="space-y-5">
      <form onSubmit={submit} className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm space-y-3">
        <h2 className="text-lg font-bold text-slate-900">Guest Complaints & Root-Cause Investigation</h2>
        <div className="flex flex-wrap gap-2">
          <input
            type="text"
            value={form.room_number}
            onChange={(e) => setForm((f) => ({ ...f, room_number: e.target.value }))}
            placeholder="Room #"
            className="border rounded-lg px-3 py-1.5 text-sm w-24"
            required
          />
          <select
            value={form.complaint_type}
            onChange={(e) => setForm((f) => ({ ...f, complaint_type: e.target.value }))}
            className="border rounded-lg px-3 py-1.5 text-sm"
          >
            <option value="smell">Unpleasant Smell</option>
            <option value="drainage">Drainage / Plumbing</option>
            <option value="cleanliness">Cleanliness</option>
            <option value="ac">Air Conditioning</option>
            <option value="other">Other</option>
          </select>
          <input
            type="text"
            value={form.description}
            onChange={(e) => setForm((f) => ({ ...f, description: e.target.value }))}
            placeholder="Complaint details..."
            className="flex-1 min-w-[240px] border rounded-lg px-3 py-1.5 text-sm"
            required
          />
          <button type="submit" className="bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold px-4 py-1.5 rounded-lg">
            Log Complaint
          </button>
        </div>
        {err && <div className="bg-red-50 border border-red-300 text-red-800 text-xs p-2.5 rounded-lg">{err}</div>}
      </form>

      {data.recurring_patterns.length > 0 && (
        <div className="bg-orange-50 border border-orange-300 rounded-xl p-3 text-xs text-orange-900">
          <strong>Recurring Pattern Detector:</strong>{' '}
          {data.recurring_patterns.map((p) => `Room ${p.room_number} (${p.complaint_type}: ${p.count}x)`).join(' • ')}
        </div>
      )}

      <div className="space-y-3">
        {data.complaints.map((c) => {
          const ed = editMap[c.id] || {};
          return (
            <div key={c.id} className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm space-y-3">
              <div className="flex items-center justify-between flex-wrap gap-2">
                <div className="font-bold text-sm">
                  #{c.id} — Room {c.room_number} ({c.complaint_type})
                  {c.is_recurring && (
                    <span className="ml-2 text-xs bg-red-100 text-red-800 px-2 py-0.5 rounded-full">
                      RECURRING #{c.recurrence_count}
                    </span>
                  )}
                </div>
                <div className="flex gap-2">
                  <StatusBadge status={c.workflow_stage} />
                  <StatusBadge status={c.status} />
                </div>
              </div>
              <p className="text-xs text-slate-700">{c.description}</p>
              <div className="grid grid-cols-1 md:grid-cols-4 gap-2 text-xs">
                <select
                  value={ed.possible_source ?? c.possible_source}
                  onChange={(e) => setEditMap((m) => ({ ...m, [c.id]: { ...ed, possible_source: e.target.value } }))}
                  className="border rounded px-2 py-1.5"
                >
                  <option value="">Select possible source...</option>
                  {(c.possible_sources_catalog || []).map((s) => (
                    <option key={s} value={s}>{s}</option>
                  ))}
                </select>
                <input
                  type="text"
                  placeholder="Identified root cause"
                  value={ed.root_cause ?? c.root_cause}
                  onChange={(e) => setEditMap((m) => ({ ...m, [c.id]: { ...ed, root_cause: e.target.value } }))}
                  className="border rounded px-2 py-1.5"
                />
                <input
                  type="text"
                  placeholder="Corrective action taken"
                  value={ed.action_taken ?? c.action_taken}
                  onChange={(e) => setEditMap((m) => ({ ...m, [c.id]: { ...ed, action_taken: e.target.value } }))}
                  className="border rounded px-2 py-1.5"
                />
                <input
                  type="text"
                  placeholder="Verified by (name)"
                  value={ed.verified_by ?? c.verified_by}
                  onChange={(e) => setEditMap((m) => ({ ...m, [c.id]: { ...ed, verified_by: e.target.value } }))}
                  className="border rounded px-2 py-1.5"
                />
              </div>
              <div className="flex gap-2 flex-wrap text-xs">
                <button
                  onClick={() => advance(c, false)}
                  className="bg-slate-800 text-white px-3 py-1.5 rounded-lg font-semibold"
                >
                  Save Investigation Progress
                </button>
                <button
                  onClick={() => advance(c, true)}
                  className="bg-emerald-600 text-white px-3 py-1.5 rounded-lg font-semibold"
                >
                  Verify & Close Complaint
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function IncidentsPanel() {
  const [incidents, setIncidents] = useState([]);
  const [form, setForm] = useState({
    property_id: 'PROP-NORTH',
    room_number: '204',
    incident_type: 'water_leak',
    description: 'Water coming through ceiling near light fitting at 2 AM',
    trapped_inside: false,
  });

  const load = async () => setIncidents(await hotelApi.getIncidents());
  useEffect(() => { load(); }, []);

  const submit = async (e) => {
    e.preventDefault();
    await hotelApi.createIncident(form);
    await load();
  };

  const doAction = async (id, action, new_status) => {
    await hotelApi.actionIncident(id, { action, new_status });
    await load();
  };

  return (
    <div className="space-y-5">
      <form onSubmit={submit} className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm space-y-3">
        <h2 className="text-lg font-bold text-slate-900">2 AM Multi-Property Incident Triage (1 Overnight Cleaner • Maintenance @ 2 PM)</h2>
        <div className="grid grid-cols-1 md:grid-cols-4 gap-2">
          <select
            value={form.property_id}
            onChange={(e) => setForm((f) => ({ ...f, property_id: e.target.value }))}
            className="border rounded-lg px-2.5 py-1.5 text-sm"
          >
            <option value="AZZURRO-MAIN">AZZURRO-MAIN</option>
            <option value="PROP-NORTH">PROP-NORTH</option>
            <option value="PROP-HARBOUR">PROP-HARBOUR</option>
            <option value="PROP-GARDEN">PROP-GARDEN</option>
          </select>
          <select
            value={form.incident_type}
            onChange={(e) => setForm((f) => ({ ...f, incident_type: e.target.value }))}
            className="border rounded-lg px-2.5 py-1.5 text-sm"
          >
            <option value="water_leak">Water Leak (Ceiling)</option>
            <option value="door_lock">Door Lock Issue</option>
            <option value="noise">Noise Complaint</option>
            <option value="safety">Safety / Medical</option>
          </select>
          <input
            type="text"
            value={form.room_number}
            onChange={(e) => setForm((f) => ({ ...f, room_number: e.target.value }))}
            placeholder="Room #"
            className="border rounded-lg px-2.5 py-1.5 text-sm"
          />
          <label className="flex items-center gap-2 text-xs font-medium">
            <input
              type="checkbox"
              checked={form.trapped_inside}
              onChange={(e) => setForm((f) => ({ ...f, trapped_inside: e.target.checked }))}
            />
            Guest trapped inside / immediate danger
          </label>
        </div>
        <div className="flex gap-2">
          <input
            type="text"
            value={form.description}
            onChange={(e) => setForm((f) => ({ ...f, description: e.target.value }))}
            placeholder="Incident description..."
            className="flex-1 border rounded-lg px-3 py-1.5 text-sm"
            required
          />
          <button type="submit" className="bg-red-600 hover:bg-red-700 text-white text-sm font-semibold px-4 py-1.5 rounded-lg">
            Triage Incident
          </button>
        </div>
      </form>

      <div className="space-y-3">
        {incidents.map((inc) => (
          <div
            key={inc.id}
            className={`border rounded-xl p-4 bg-white shadow-sm space-y-2 ${
              inc.severity === 'CRITICAL' ? 'border-red-400' : 'border-slate-200'
            }`}
          >
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div className="font-bold text-sm">
                [{inc.property_id}] Room {inc.room_number || 'N/A'} — {inc.incident_type}
              </div>
              <div className="flex gap-1.5">
                <StatusBadge status={inc.severity} />
                <StatusBadge status={inc.status} />
                {inc.requires_human_decision && <StatusBadge status="NEEDS_HUMAN_VERIFICATION" />}
              </div>
            </div>
            <p className="text-xs text-slate-700">{inc.description}</p>
            <div className="text-xs bg-slate-50 border rounded-lg p-2.5 text-slate-800">
              <strong>Triage Recommendation:</strong> {inc.recommended_action}
              <div className="mt-1 text-slate-500">Assigned: {inc.assigned_staff}</div>
            </div>
            <div className="flex gap-2 flex-wrap text-xs">
              {inc.status !== 'RESOLVED' && (
                <>
                  <button
                    onClick={() => doAction(inc.id, 'Acknowledged by overnight receptionist', 'ACKNOWLEDGED')}
                    className="bg-blue-600 text-white px-3 py-1 rounded-lg font-semibold"
                  >
                    Acknowledge
                  </button>
                  <button
                    onClick={() => doAction(inc.id, 'Escalated to on-call manager/emergency support', 'ESCALATED')}
                    className="bg-orange-600 text-white px-3 py-1 rounded-lg font-semibold"
                  >
                    Escalate to Manager
                  </button>
                  <button
                    onClick={() => doAction(inc.id, 'Verified safe and resolved', 'RESOLVED')}
                    className="bg-emerald-600 text-white px-3 py-1 rounded-lg font-semibold"
                  >
                    Mark Resolved
                  </button>
                </>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
