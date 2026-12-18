import React, { useState } from 'react';
import StatusBadge from './StatusBadge';

export function PropertiesPanel({ properties }) {
  return (
    <div className="space-y-4">
      <h2 className="text-lg font-bold text-slate-900">Managed Hotel Properties</h2>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {(properties || []).map((p) => (
          <div key={p.property_id} className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm">
            <div className="flex items-center justify-between">
              <h3 className="font-bold text-slate-900">{p.name}</h3>
              <span className="text-xs font-mono bg-blue-50 text-blue-700 px-2 py-0.5 rounded">{p.property_id}</span>
            </div>
            <div className="mt-2 text-xs text-slate-600 space-y-1">
              <div>Floors: <strong>{p.floors}</strong> • Rooms: <strong>{p.total_rooms}</strong></div>
              <div>{p.notes}</div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function RoomsPanel({ snapshot, onAction }) {
  const [filter, setFilter] = useState('ALL');
  const [search, setSearch] = useState('');
  const rooms = (snapshot?.rooms || []).filter((r) => {
    if (filter === 'DIRTY' && r.clean) return false;
    if (filter === 'OCCUPIED' && !r.occupied_by) return false;
    if (filter === 'FREE_CLEAN' && (r.occupied_by || !r.clean)) return false;
    if (search && !String(r.room).includes(search) && !String(r.type).includes(search.toLowerCase())) return false;
    return true;
  });

  return (
    <div className="space-y-4 bg-white border border-slate-200 rounded-xl p-4 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-bold text-slate-900">Room Management</h2>
        <div className="flex gap-2 flex-wrap">
          <input
            type="text"
            placeholder="Search room or type..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="border border-slate-300 rounded-lg px-3 py-1.5 text-xs"
          />
          {['ALL', 'FREE_CLEAN', 'OCCUPIED', 'DIRTY'].map((f) => (
            <button
              key={f}
              onClick={() => setFilter(f)}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${
                filter === f ? 'bg-blue-600 text-white' : 'bg-slate-100 text-slate-700'
              }`}
            >
              {f.replace('_', ' ')}
            </button>
          ))}
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 border-b text-slate-600">
            <tr>
              <th className="p-2.5">Room</th>
              <th className="p-2.5">Floor</th>
              <th className="p-2.5">Type</th>
              <th className="p-2.5">Occupancy</th>
              <th className="p-2.5">Cleanliness</th>
              <th className="p-2.5">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {rooms.map((r) => (
              <tr key={r.room}>
                <td className="p-2.5 font-bold">{r.room}</td>
                <td className="p-2.5">Floor {r.floor}</td>
                <td className="p-2.5 capitalize">{r.type}</td>
                <td className="p-2.5">{r.occupied_by || <span className="text-slate-400">Free</span>}</td>
                <td className="p-2.5">
                  <StatusBadge status={r.cleaner_inside ? 'IN_PROGRESS' : r.clean ? 'AVAILABLE' : 'PENDING'} />
                </td>
                <td className="p-2.5 flex gap-2">
                  <button
                    disabled={Boolean(r.occupied_by) || r.cleaner_inside}
                    onClick={() => onAction('clean', r.room)}
                    className="px-2.5 py-1 rounded bg-amber-600 disabled:opacity-40 text-white font-semibold"
                  >
                    Clean
                  </button>
                  <button
                    onClick={() => onAction('repair', r.room)}
                    className="px-2.5 py-1 rounded bg-slate-700 text-white font-semibold"
                  >
                    Repair
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function GuestsPanel({ snapshot, onAction }) {
  const [selectedRoom, setSelectedRoom] = useState({});
  const [search, setSearch] = useState('');
  const cleanFreeRooms = (snapshot?.rooms || []).filter((r) => !r.occupied_by && r.clean && !r.cleaner_inside);
  const bookings = (snapshot?.bookings || []).filter(
    (b) =>
      !search ||
      String(b.guest || '').toLowerCase().includes(search.toLowerCase()) ||
      String(b.booking_id || '').toLowerCase().includes(search.toLowerCase())
  );

  return (
    <div className="space-y-4 bg-white border border-slate-200 rounded-xl p-4 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-bold text-slate-900">Guest Management & Booking Requirements</h2>
        <input
          type="text"
          placeholder="Search guest or booking ID..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="border border-slate-300 rounded-lg px-3 py-1.5 text-xs"
        />
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 border-b text-slate-600">
            <tr>
              <th className="p-2.5">Booking ID</th>
              <th className="p-2.5">Guest</th>
              <th className="p-2.5">Booked Type</th>
              <th className="p-2.5">Step Free</th>
              <th className="p-2.5">Status</th>
              <th className="p-2.5">Room</th>
              <th className="p-2.5">Guest Comment & Parsed Rules</th>
              <th className="p-2.5">Manual Assign</th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {bookings.map((b) => (
              <tr key={b.booking_id}>
                <td className="p-2.5 font-mono">{b.booking_id}</td>
                <td className="p-2.5 font-semibold">{b.guest}</td>
                <td className="p-2.5 capitalize">{b.room_type} {b.children ? `(+${b.children} ch)` : ''}</td>
                <td className="p-2.5">{b.step_free || b.parsed_requirements?.step_free ? 'Floor 1 Required' : 'No'}</td>
                <td className="p-2.5"><StatusBadge status={b.status} /></td>
                <td className="p-2.5 font-bold">{b.room || 'Unassigned'}</td>
                <td className="p-2.5 max-w-xs">
                  <div>{b.comment || <span className="text-slate-400">None</span>}</div>
                  {b.parsed_requirements?.prefer_quiet && <span className="text-[10px] text-blue-700 mr-1">[Quiet]</span>}
                  {b.parsed_requirements?.prefer_high && <span className="text-[10px] text-blue-700 mr-1">[High Floor]</span>}
                  {b.parsed_requirements?.prefer_bigger && <span className="text-[10px] text-blue-700 mr-1">[Bigger]</span>}
                </td>
                <td className="p-2.5">
                  <div className="flex gap-1.5">
                    <select
                      value={selectedRoom[b.booking_id] || ''}
                      onChange={(e) => setSelectedRoom((p) => ({ ...p, [b.booking_id]: e.target.value }))}
                      className="border border-slate-300 rounded px-1.5 py-1 text-xs"
                    >
                      <option value="">Room...</option>
                      {cleanFreeRooms.map((r) => (
                        <option key={r.room} value={r.room}>
                          {r.room} ({r.type})
                        </option>
                      ))}
                    </select>
                    <button
                      disabled={!selectedRoom[b.booking_id]}
                      onClick={() => onAction('assign', b.booking_id, selectedRoom[b.booking_id])}
                      className="px-2 py-1 rounded bg-blue-600 disabled:opacity-40 text-white font-semibold"
                    >
                      Assign
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function MaintenancePanel({ maintenance, onAction }) {
  const [room, setRoom] = useState('101');
  const [issue, setIssue] = useState('');

  return (
    <div className="space-y-4">
      <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm">
        <h2 className="text-lg font-bold text-slate-900 mb-3">Dispatch Maintenance (1 Repair Person • 45m/job • 2h SLA)</h2>
        <div className="flex flex-wrap gap-2">
          <input
            type="text"
            value={room}
            onChange={(e) => setRoom(e.target.value)}
            placeholder="Room #"
            className="border border-slate-300 rounded-lg px-3 py-1.5 text-sm w-28"
          />
          <input
            type="text"
            value={issue}
            onChange={(e) => setIssue(e.target.value)}
            placeholder="Describe repair issue..."
            className="flex-1 min-w-[220px] border border-slate-300 rounded-lg px-3 py-1.5 text-sm"
          />
          <button
            onClick={() => {
              onAction('repair', room, issue || 'Manual maintenance request');
              setIssue('');
            }}
            className="bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold px-4 py-1.5 rounded-lg"
          >
            Send Repair Person
          </button>
        </div>
      </div>

      <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 border-b text-slate-600">
            <tr>
              <th className="p-2.5">ID</th>
              <th className="p-2.5">Property</th>
              <th className="p-2.5">Room</th>
              <th className="p-2.5">Issue</th>
              <th className="p-2.5">Priority</th>
              <th className="p-2.5">SLA Deadline</th>
              <th className="p-2.5">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {(maintenance || []).map((m) => (
              <tr key={m.id}>
                <td className="p-2.5">#{m.id}</td>
                <td className="p-2.5">{m.property_id}</td>
                <td className="p-2.5 font-bold">{m.room_number}</td>
                <td className="p-2.5">{m.issue}</td>
                <td className="p-2.5"><StatusBadge status={m.priority} /></td>
                <td className="p-2.5 font-mono">{m.deadline_hotel_time || '--:--'}</td>
                <td className="p-2.5"><StatusBadge status={m.status} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
