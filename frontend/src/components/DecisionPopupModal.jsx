import React, { useState } from 'react';
import { AlertOctagon, ArrowRightLeft, CheckCircle2, Clock, X } from 'lucide-react';

export default function DecisionPopupModal({ openDecisions = [], rooms = [], onResolve }) {
  const [minimized, setMinimized] = useState(false);
  const [customRoomByDec, setCustomRoomByDec] = useState({});
  const [busyId, setBusyId] = useState(null);

  if (!openDecisions.length) return null;

  const cleanFreeRooms = rooms.filter((r) => !r.occupied_by && r.clean && !r.cleaner_inside);

  const runAction = async (decId, payload) => {
    setBusyId(decId);
    try {
      await onResolve(decId, payload);
    } finally {
      setBusyId(null);
    }
  };

  if (minimized) {
    return (
      <button
        onClick={() => setMinimized(false)}
        className="fixed bottom-16 right-4 z-50 bg-red-600 hover:bg-red-700 text-white px-4 py-2.5 rounded-xl shadow-lg text-xs font-bold flex items-center gap-2"
      >
        <AlertOctagon className="w-4 h-4" />
        <span>Action Required ({openDecisions.length})</span>
      </button>
    );
  }

  const active = openDecisions[0];
  const selectedRoom = customRoomByDec[active.id] || (cleanFreeRooms[0]?.room ? String(cleanFreeRooms[0].room) : '');

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
      <div className="bg-white rounded-xl border-2 border-red-400 shadow-2xl max-w-xl w-full overflow-hidden">
        <div className="bg-red-600 text-white px-4 py-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <AlertOctagon className="w-5 h-5" />
            <div>
              <div className="text-xs uppercase tracking-wider font-bold opacity-90">
                Operator Decision Needed ({openDecisions.length} open)
              </div>
              <div className="text-sm font-bold">{active.title}</div>
            </div>
          </div>
          <button
            onClick={() => setMinimized(true)}
            className="p-1 rounded hover:bg-red-700"
            title="Minimize alert"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-4 space-y-3 text-xs">
          <div className="bg-red-50 border border-red-200 rounded-lg p-3 text-slate-800 space-y-1">
            <div>
              <span className="font-bold">Guest / Booking:</span> {active.guest_name || active.booking_id}{' '}
              <span className="font-mono text-slate-500">({active.booking_id})</span>
              {active.current_room ? ` • Current Room: ${active.current_room}` : ''}
            </div>
            {active.requested_constraint && (
              <div>
                <span className="font-bold">Requirement:</span> {active.requested_constraint}
              </div>
            )}
            <p className="text-slate-700 pt-1">{active.description}</p>
          </div>

          {active.suggested_actions?.length > 0 && (
            <div className="space-y-1.5">
              <div className="font-bold text-slate-700">Suggested Actions (1-Click Execute):</div>
              <div className="space-y-1.5 max-h-40 overflow-y-auto">
                {active.suggested_actions.map((act, idx) => (
                  <button
                    key={idx}
                    disabled={busyId === active.id}
                    onClick={() => runAction(active.id, act)}
                    className="w-full text-left px-3 py-2 rounded-lg border border-blue-200 bg-blue-50 hover:bg-blue-100 text-blue-900 font-semibold flex items-center justify-between gap-2 disabled:opacity-50"
                  >
                    <span>{act.label}</span>
                    <ArrowRightLeft className="w-3.5 h-3.5 shrink-0" />
                  </button>
                ))}
              </div>
            </div>
          )}

          {cleanFreeRooms.length > 0 && (
            <div className="flex items-center gap-2 pt-1 border-t border-slate-200">
              <span className="font-semibold text-slate-700">Assign Specific Clean Room:</span>
              <select
                value={selectedRoom}
                onChange={(e) => setCustomRoomByDec({ ...customRoomByDec, [active.id]: e.target.value })}
                className="border border-slate-300 rounded px-2 py-1 text-xs"
              >
                {cleanFreeRooms.map((r) => (
                  <option key={r.room} value={String(r.room)}>
                    Room {r.room} (Floor {r.floor}, {r.type})
                  </option>
                ))}
              </select>
              <button
                disabled={busyId === active.id || !selectedRoom}
                onClick={() => runAction(active.id, { action_type: 'assign_room', target_room: selectedRoom })}
                className="px-3 py-1 rounded bg-slate-800 hover:bg-slate-900 text-white font-semibold disabled:opacity-50"
              >
                Assign Room
              </button>
            </div>
          )}

          <div className="flex items-center justify-between gap-2 pt-2 border-t border-slate-200">
            <button
              disabled={busyId === active.id}
              onClick={() => runAction(active.id, { action_type: 'agree_upgrade_wait' })}
              className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-semibold inline-flex items-center gap-1.5 disabled:opacity-50"
            >
              <Clock className="w-3.5 h-3.5" />
              Guest Agreed — Move When Bigger Room Free
            </button>

            <button
              disabled={busyId === active.id}
              onClick={() => runAction(active.id, { action_type: 'dismiss', note: 'Handled manually' })}
              className="px-3 py-1.5 rounded-lg border border-slate-300 hover:bg-slate-100 text-slate-700 font-semibold inline-flex items-center gap-1.5 disabled:opacity-50"
            >
              <CheckCircle2 className="w-3.5 h-3.5" />
              Dismiss
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
