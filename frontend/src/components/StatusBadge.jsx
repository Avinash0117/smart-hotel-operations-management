import React from 'react';

const STYLE_MAP = {
  CRITICAL: 'bg-red-100 text-red-800 border-red-300',
  REQUIRED: 'bg-red-100 text-red-800 border-red-300',
  DUPLICATE_FLAGGED: 'bg-red-100 text-red-800 border-red-300',
  ESCALATED: 'bg-red-100 text-red-800 border-red-300',
  HIGH: 'bg-orange-100 text-orange-800 border-orange-300',
  NEEDS_HUMAN_VERIFICATION: 'bg-orange-100 text-orange-800 border-orange-300',
  NEEDS_VERIFICATION: 'bg-orange-100 text-orange-800 border-orange-300',
  REQUESTED: 'bg-orange-100 text-orange-800 border-orange-300',
  INVESTIGATING_ROOT_CAUSE: 'bg-orange-100 text-orange-800 border-orange-300',
  AWAITING_ROOT_CAUSE: 'bg-orange-100 text-orange-800 border-orange-300',
  PENDING: 'bg-amber-100 text-amber-800 border-amber-300',
  MEDIUM: 'bg-amber-100 text-amber-800 border-amber-300',
  OPEN: 'bg-amber-100 text-amber-800 border-amber-300',
  IN_PROGRESS: 'bg-blue-100 text-blue-800 border-blue-300',
  QUEUED: 'bg-amber-100 text-amber-800 border-amber-300',
  UNKNOWN: 'bg-slate-200 text-slate-800 border-slate-300',
  LOW: 'bg-blue-100 text-blue-800 border-blue-300',
  AVAILABLE: 'bg-emerald-100 text-emerald-800 border-emerald-300',
  COMPLETED: 'bg-emerald-100 text-emerald-800 border-emerald-300',
  VERIFIED: 'bg-emerald-100 text-emerald-800 border-emerald-300',
  RESOLVED: 'bg-emerald-100 text-emerald-800 border-emerald-300',
  ISSUED: 'bg-emerald-100 text-emerald-800 border-emerald-300',
};

export default function StatusBadge({ status }) {
  const key = String(status || 'UNKNOWN').toUpperCase();
  const cls = STYLE_MAP[key] || 'bg-slate-100 text-slate-700 border-slate-300';
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold border ${cls}`}>
      {String(status || 'UNKNOWN').replaceAll('_', ' ')}
    </span>
  );
}
