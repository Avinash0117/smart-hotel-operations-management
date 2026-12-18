import React, { useState } from 'react';
import {
  AlertTriangle,
  BellRing,
  CheckCircle2,
  ClipboardList,
  Clock,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Wrench,
} from 'lucide-react';
import StatusBadge from './StatusBadge';

export default function OverviewPanel({ snapshot, onAction, onNavigate }) {
  const [noticeNotes, setNoticeNotes] = useState({});
  const [showManual, setShowManual] = useState(false);
  const rooms = snapshot?.rooms || [];
  const bookings = snapshot?.bookings || [];
  const activeNotices = (snapshot?.notices || []).filter((n) => n.status === 'ACTIVE');

  const occupied = rooms.filter((r) => r.occupied_by).length;
  const dirty = rooms.filter((r) => !r.clean).length;
  const availableClean = rooms.filter((r) => !r.occupied_by && r.clean && !r.cleaner_inside).length;

  const floors = [4, 3, 2, 1];

  const kpis = [
    { label: 'Properties', value: (snapshot?.properties || []).length, color: 'text-blue-700 bg-blue-50 border-blue-200', tab: 'properties' },
    { label: 'Total Rooms', value: rooms.length || 20, color: 'text-slate-800 bg-white border-slate-200', tab: 'rooms' },
    { label: 'Occupied', value: occupied, color: 'text-blue-700 bg-blue-50 border-blue-200', tab: 'rooms' },
    { label: 'Clean & Free', value: availableClean, color: 'text-emerald-700 bg-emerald-50 border-emerald-200', tab: 'rooms' },
    { label: 'Needs Cleaning', value: dirty, color: 'text-amber-700 bg-amber-50 border-amber-200', tab: 'housekeeping' },
    { label: 'Pending HK Tasks', value: snapshot?.housekeeping_pending || 0, color: 'text-amber-700 bg-amber-50 border-amber-200', tab: 'housekeeping' },
    { label: 'Active Incidents', value: snapshot?.incidents_active || 0, color: 'text-orange-700 bg-orange-50 border-orange-200', tab: 'incidents' },
    { label: 'Critical Incidents', value: snapshot?.incidents_critical || 0, color: 'text-red-700 bg-red-50 border-red-200', tab: 'incidents' },
    { label: 'Inventory Alerts', value: snapshot?.inventory_summary?.alerts_count || 0, color: 'text-orange-700 bg-orange-50 border-orange-200', tab: 'inventory' },
    { label: 'Open Complaints', value: snapshot?.complaints_open || 0, color: 'text-red-700 bg-red-50 border-red-200', tab: 'complaints' },
  ];

  return (
    <div className="space-y-6">
      {/* Live Mid-Day Notice Banner */}
      {activeNotices.length > 0 && (
        <div className="bg-red-50 border-2 border-red-400 rounded-xl p-4 shadow-sm">
          <div className="flex items-start gap-3">
            <BellRing className="w-6 h-6 text-red-600 shrink-0 mt-0.5" />
            <div className="flex-1 space-y-2">
              <div className="flex items-center justify-between flex-wrap gap-2">
                <h3 className="text-red-900 font-bold text-base">
                  ACTIVE MID-DAY NOTICE ({activeNotices.length}) — ACTION REQUIRED BEFORE DEADLINE
                </h3>
                <StatusBadge status="CRITICAL" />
              </div>
              {activeNotices.map((n) => (
                <div key={n.id} className="bg-white border border-red-200 rounded-lg p-3 space-y-2">
                  <div className="text-sm font-medium text-slate-900">{n.text}</div>
                  <div className="text-xs text-slate-500">
                    Occurred at hotel time: <strong>{n.occurred_at || '--:--'}</strong>
                    {n.analysis?.detected_actions?.length > 0 && (
                      <span className="ml-2 text-blue-700">
                        Auto-actions: {n.analysis.detected_actions.join(' • ')}
                      </span>
                    )}
                  </div>
                  <div className="flex gap-2 flex-wrap">
                    <input
                      type="text"
                      placeholder="Resolution / action notes..."
                      value={noticeNotes[n.id] || ''}
                      onChange={(e) => setNoticeNotes((p) => ({ ...p, [n.id]: e.target.value }))}
                      className="flex-1 min-w-[200px] border border-slate-300 rounded-md px-2.5 py-1.5 text-sm"
                    />
                    <button
                      onClick={() => onAction('resolveNotice', n.id, noticeNotes[n.id] || 'Handled by operator')}
                      className="bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold px-3 py-1.5 rounded-md"
                    >
                      Mark Notice Resolved
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* KPI Grid */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
        {kpis.map((k) => (
          <button
            key={k.label}
            onClick={() => onNavigate(k.tab)}
            className={`text-left p-3.5 rounded-xl border transition hover:shadow-sm ${k.color}`}
          >
            <div className="text-xs font-medium opacity-80">{k.label}</div>
            <div className="text-2xl font-bold mt-1">{k.value}</div>
          </button>
        ))}
      </div>

      {/* Live 20-Room Visual Hotel Floor Plan */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
        <div className="xl:col-span-2 bg-white border border-slate-200 rounded-xl p-4 shadow-sm">
          <div className="flex items-center justify-between mb-4 flex-wrap gap-2">
            <div>
              <h2 className="font-bold text-slate-900">Live Hotel Room Grid (Floors 4 → 1)</h2>
              <p className="text-xs text-slate-500">
                Blue = Occupied • Yellow = Dirty • Purple = Cleaner Inside • White = Clean & Free • Red Border = Blocked
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={() => setShowManual((v) => !v)}
                className={`inline-flex items-center gap-1.5 text-xs font-semibold px-3 py-1.5 rounded-lg border ${
                  showManual ? 'bg-amber-50 border-amber-300 text-amber-800' : 'bg-white border-slate-200 text-slate-600'
                }`}
              >
                {showManual ? 'Hide Manual Buttons' : 'Manual Override'}
              </button>
              <button
                onClick={() => onAction('sync')}
                className="inline-flex items-center gap-1.5 text-xs font-semibold px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700"
              >
                <RefreshCw className="w-3.5 h-3.5" /> Sync API
              </button>
            </div>
          </div>

          {rooms.length === 0 ? (
            <div className="border border-dashed border-slate-300 rounded-lg p-8 text-center text-sm text-slate-500">
              {snapshot?.simulation_running === false
                ? 'No live simulation day is currently running on the Azzurro API. Start a Practice Day or Final Run on your assessment page, or switch to Simulator Mode in the top bar for offline testing.'
                : 'Waiting for room data from API...'}
            </div>
          ) : (
            <div className="space-y-2.5">
              {floors.map((fl) => {
                const floorRooms = rooms
                  .filter((r) => Number(r.floor || String(r.room)[0]) === fl)
                  .sort((a, b) => Number(a.room) - Number(b.room));
                return (
                  <div key={fl} className="grid grid-cols-5 gap-2">
                    {floorRooms.map((r) => {
                      const isBlocked = (snapshot?.blocked_rooms || []).includes(String(r.room));
                      let cardStyle = 'bg-white border-slate-200 text-slate-800';
                      if (r.cleaner_inside) cardStyle = 'bg-purple-50 border-purple-300 text-purple-900';
                      else if (r.occupied_by) cardStyle = 'bg-blue-50 border-blue-300 text-blue-900';
                      else if (!r.clean) cardStyle = 'bg-amber-50 border-amber-300 text-amber-900';

                      const guest = bookings.find((b) => String(b.booking_id) === String(r.occupied_by));

                      return (
                        <div
                          key={r.room}
                          className={`border rounded-lg p-2.5 text-xs ${cardStyle} ${isBlocked ? 'ring-2 ring-red-500' : ''}`}
                        >
                          <div className="flex items-center justify-between font-bold">
                            <span>{r.room}</span>
                            <span className="text-[10px] uppercase opacity-70">{r.type}</span>
                          </div>
                          <div className="mt-1 truncate font-medium">
                            {r.cleaner_inside
                              ? 'Cleaning...'
                              : guest
                              ? guest.guest
                              : r.occupied_by
                              ? r.occupied_by
                              : r.clean
                              ? 'Free & Clean'
                              : 'Dirty'}
                          </div>
                          {showManual && (
                            <div className="mt-2 flex gap-1">
                              {!r.clean && !r.occupied_by && !r.cleaner_inside && (
                                <button
                                  onClick={() => onAction('clean', r.room)}
                                  className="px-1.5 py-0.5 rounded bg-amber-600 text-white text-[10px] hover:bg-amber-700"
                                >
                                  Clean
                                </button>
                              )}
                              <button
                                onClick={() => onAction('repair', r.room)}
                                className="px-1.5 py-0.5 rounded bg-slate-700 text-white text-[10px] hover:bg-slate-800"
                              >
                                Repair
                              </button>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Live Automation Decisions & Recent Events */}
        <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm flex flex-col max-h-[460px]">
          <h2 className="font-bold text-slate-900 mb-3 flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-blue-600" /> Automation Decisions Feed
          </h2>
          <div className="flex-1 overflow-y-auto space-y-2 pr-1">
            {(snapshot?.decisions || []).length === 0 ? (
              <p className="text-xs text-slate-500">No automated actions recorded yet.</p>
            ) : (
              snapshot.decisions.map((d, idx) => (
                <div key={idx} className="border border-slate-100 bg-slate-50 rounded-lg p-2.5 text-xs">
                  <div className="flex items-center justify-between text-slate-500 mb-0.5">
                    <span className="font-bold text-blue-700">{d.category}</span>
                    <span>{d.hotel_time || '--:--'}</span>
                  </div>
                  <div className="text-slate-800">{d.summary}</div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      {/* Live Guest Messages Replied */}
      <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm">
        <h2 className="font-bold text-slate-900 mb-3">Recent Guest Messages & Automated Replies</h2>
        {(snapshot?.replied_messages || []).length === 0 ? (
          <p className="text-xs text-slate-500">No guest messages received in the current session yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-slate-600 border-b">
                <tr>
                  <th className="p-2">Time</th>
                  <th className="p-2">Booking</th>
                  <th className="p-2">Guest Message</th>
                  <th className="p-2">Topics</th>
                  <th className="p-2">Escalate</th>
                  <th className="p-2">Reply Sent</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {snapshot.replied_messages.map((m) => (
                  <tr key={m.message_id}>
                    <td className="p-2 font-mono">{m.hotel_time || '--:--'}</td>
                    <td className="p-2 font-medium">{m.booking_id}</td>
                    <td className="p-2 max-w-xs">{m.guest_text}</td>
                    <td className="p-2">
                      <div className="flex flex-wrap gap-1">
                        {(m.topics || []).map((t) => (
                          <span key={t} className="px-1.5 py-0.5 bg-blue-50 text-blue-700 rounded border border-blue-200">
                            {t}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className="p-2">
                      <StatusBadge status={m.escalate ? 'ESCALATED' : 'COMPLETED'} />
                    </td>
                    <td className="p-2 max-w-sm text-slate-600">{m.reply_text}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
