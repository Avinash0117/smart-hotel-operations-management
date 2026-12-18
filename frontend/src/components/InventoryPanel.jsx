import React, { useEffect, useState } from 'react';
import { AlertTriangle, Package } from 'lucide-react';
import { hotelApi } from '../api/client';
import StatusBadge from './StatusBadge';

export default function InventoryPanel() {
  const [report, setReport] = useState({ items: [], requests: [], alerts: [], overall_decision: 'UNKNOWN', summary_message: '' });
  const [reqForm, setReqForm] = useState({ property_id: 'AZZURRO-MAIN', item_name: 'Toilet Rolls', requested_qty: 20, staff_member: 'Cleaner Maya' });
  const [itemForm, setItemForm] = useState({ property_id: 'AZZURRO-MAIN', item_name: '', category: 'consumables', available_qty: '', min_stock_level: 10, stock_known: true });

  const load = async () => {
    setReport(await hotelApi.getInventory());
  };

  useEffect(() => {
    load();
  }, []);

  const submitRequest = async (e) => {
    e.preventDefault();
    await hotelApi.createInventoryRequest({ ...reqForm, requested_qty: Number(reqForm.requested_qty) });
    await load();
  };

  const submitItem = async (e) => {
    e.preventDefault();
    await hotelApi.upsertInventoryItem({
      ...itemForm,
      available_qty: itemForm.stock_known && itemForm.available_qty !== '' ? Number(itemForm.available_qty) : null,
      min_stock_level: Number(itemForm.min_stock_level),
    });
    setItemForm((f) => ({ ...f, item_name: '', available_qty: '' }));
    await load();
  };

  return (
    <div className="space-y-5">
      {/* Intelligent Daily Report Banner */}
      <div
        className={`rounded-xl p-4 border-2 ${
          report.overall_decision === 'ALL_AVAILABLE'
            ? 'bg-emerald-50 border-emerald-300 text-emerald-900'
            : report.overall_decision === 'INSUFFICIENT_INFORMATION'
            ? 'bg-amber-50 border-amber-400 text-amber-900'
            : 'bg-red-50 border-red-300 text-red-900'
        }`}
      >
        <div className="flex items-center justify-between flex-wrap gap-2">
          <div className="flex items-center gap-2 font-bold">
            <Package className="w-5 h-5" />
            Daily "Items Needed" Report: {report.overall_decision.replaceAll('_', ' ')}
          </div>
          <StatusBadge status={report.overall_decision === 'ALL_AVAILABLE' ? 'AVAILABLE' : 'NEEDS_VERIFICATION'} />
        </div>
        <p className="text-xs mt-1">{report.summary_message}</p>
      </div>

      {/* Forms */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <form onSubmit={submitRequest} className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm space-y-3">
          <h3 className="font-bold text-slate-900 text-sm">Log Staff Consumable Request (No Time-Window Blind Spot)</h3>
          <div className="grid grid-cols-2 gap-2">
            <input
              type="text"
              value={reqForm.item_name}
              onChange={(e) => setReqForm((f) => ({ ...f, item_name: e.target.value }))}
              placeholder="Item (e.g. Toilet Rolls, Labels)"
              className="border rounded-lg px-2.5 py-1.5 text-xs"
              required
            />
            <input
              type="number"
              value={reqForm.requested_qty}
              onChange={(e) => setReqForm((f) => ({ ...f, requested_qty: e.target.value }))}
              placeholder="Qty"
              className="border rounded-lg px-2.5 py-1.5 text-xs"
              required
            />
            <input
              type="text"
              value={reqForm.staff_member}
              onChange={(e) => setReqForm((f) => ({ ...f, staff_member: e.target.value }))}
              placeholder="Staff Member"
              className="border rounded-lg px-2.5 py-1.5 text-xs"
              required
            />
            <select
              value={reqForm.property_id}
              onChange={(e) => setReqForm((f) => ({ ...f, property_id: e.target.value }))}
              className="border rounded-lg px-2.5 py-1.5 text-xs"
            >
              <option value="AZZURRO-MAIN">AZZURRO-MAIN</option>
              <option value="PROP-NORTH">PROP-NORTH</option>
              <option value="PROP-HARBOUR">PROP-HARBOUR</option>
              <option value="PROP-GARDEN">PROP-GARDEN</option>
            </select>
          </div>
          <button type="submit" className="bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold px-4 py-2 rounded-lg">
            Submit Staff Request
          </button>
        </form>

        <form onSubmit={submitItem} className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm space-y-3">
          <h3 className="font-bold text-slate-900 text-sm">Update / Register Inventory Stock Level</h3>
          <div className="grid grid-cols-2 gap-2">
            <input
              type="text"
              value={itemForm.item_name}
              onChange={(e) => setItemForm((f) => ({ ...f, item_name: e.target.value }))}
              placeholder="Item Name"
              className="border rounded-lg px-2.5 py-1.5 text-xs"
              required
            />
            <input
              type="number"
              disabled={!itemForm.stock_known}
              value={itemForm.available_qty}
              onChange={(e) => setItemForm((f) => ({ ...f, available_qty: e.target.value }))}
              placeholder="Available Qty"
              className="border rounded-lg px-2.5 py-1.5 text-xs disabled:bg-slate-100"
            />
            <input
              type="number"
              value={itemForm.min_stock_level}
              onChange={(e) => setItemForm((f) => ({ ...f, min_stock_level: e.target.value }))}
              placeholder="Minimum Stock"
              className="border rounded-lg px-2.5 py-1.5 text-xs"
            />
            <label className="flex items-center gap-2 text-xs text-slate-700">
              <input
                type="checkbox"
                checked={!itemForm.stock_known}
                onChange={(e) => setItemForm((f) => ({ ...f, stock_known: !e.target.checked }))}
              />
              Stock Count Unavailable (UNKNOWN)
            </label>
          </div>
          <button type="submit" className="bg-slate-800 hover:bg-slate-900 text-white text-xs font-semibold px-4 py-2 rounded-lg">
            Save Inventory Record
          </button>
        </form>
      </div>

      {/* Inventory Table */}
      <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm overflow-x-auto">
        <h3 className="font-bold text-slate-900 mb-3 text-sm">Reconciled Inventory & Pending Requests</h3>
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 border-b text-slate-600">
            <tr>
              <th className="p-2">Property</th>
              <th className="p-2">Item</th>
              <th className="p-2">Available</th>
              <th className="p-2">Min Level</th>
              <th className="p-2">Pending Req</th>
              <th className="p-2">Issued</th>
              <th className="p-2">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {report.items.map((item) => (
              <tr key={item.id}>
                <td className="p-2 font-mono">{item.property_id}</td>
                <td className="p-2 font-bold">{item.item_name}</td>
                <td className="p-2">{item.stock_known ? item.available_qty : <span className="text-slate-400">Unavailable</span>}</td>
                <td className="p-2">{item.min_stock_level}</td>
                <td className="p-2 font-semibold">{item.pending_requested_qty}</td>
                <td className="p-2">{item.issued_qty}</td>
                <td className="p-2"><StatusBadge status={item.computed_status} /></td>
              </tr>
            ))}
          </tbody>
        </table>

        {report.requests.length > 0 && (
          <div className="mt-5">
            <h4 className="font-bold text-slate-800 text-xs mb-2">Staff Request Queue</h4>
            <div className="space-y-1.5">
              {report.requests.map((r) => (
                <div key={r.id} className="flex items-center justify-between bg-slate-50 border rounded-lg px-3 py-2 text-xs">
                  <div>
                    <strong>{r.item_name}</strong> x{r.requested_qty} requested by {r.staff_member} ({r.property_id})
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusBadge status={r.status} />
                    {r.status === 'PENDING' && (
                      <>
                        <button
                          onClick={async () => { await hotelApi.processInventoryRequest(r.id, 'ISSUE'); load(); }}
                          className="bg-emerald-600 text-white px-2 py-1 rounded font-semibold"
                        >
                          Issue
                        </button>
                        <button
                          onClick={async () => { await hotelApi.processInventoryRequest(r.id, 'ORDER'); load(); }}
                          className="bg-blue-600 text-white px-2 py-1 rounded font-semibold"
                        >
                          Order
                        </button>
                      </>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
