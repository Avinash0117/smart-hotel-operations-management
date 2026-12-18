import React, { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  BarChart3,
  BedDouble,
  Building2,
  Camera,
  ClipboardCheck,
  Clock,
  FileText,
  LayoutDashboard,
  MessageSquareWarning,
  Package,
  Play,
  Pause,
  ShieldAlert,
  Star,
  Users,
  Wrench,
} from 'lucide-react';
import { hotelApi } from './api/client';
import OverviewPanel from './components/OverviewPanel';
import DecisionPopupModal from './components/DecisionPopupModal';
import { GuestsPanel, MaintenancePanel, PropertiesPanel, RoomsPanel } from './components/OperationsPanels';
import HousekeepingProofPanel from './components/HousekeepingProofPanel';
import InventoryPanel from './components/InventoryPanel';
import { ComplaintsPanel, IncidentsPanel } from './components/ComplaintsIncidentsPanel';
import { LogsPanel, ReportsPanel, ReviewsPanel } from './components/ReviewsReportsLogsPanel';

const NAV_ITEMS = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'properties', label: 'Properties', icon: Building2 },
  { id: 'rooms', label: 'Room Management', icon: BedDouble },
  { id: 'guests', label: 'Guest Management', icon: Users },
  { id: 'housekeeping', label: 'Housekeeping', icon: ClipboardCheck },
  { id: 'proof', label: 'Proof Verification', icon: Camera },
  { id: 'inventory', label: 'Inventory', icon: Package },
  { id: 'complaints', label: 'Guest Complaints', icon: MessageSquareWarning },
  { id: 'incidents', label: '2 AM Incidents', icon: ShieldAlert },
  { id: 'maintenance', label: 'Maintenance', icon: Wrench },
  { id: 'reviews', label: 'Guest Reviews', icon: Star },
  { id: 'reports', label: 'Reports & Analytics', icon: BarChart3 },
  { id: 'logs', label: 'System Logs', icon: FileText },
];

export default function App() {
  const [activeTab, setActiveTab] = useState('overview');
  const [snapshot, setSnapshot] = useState(null);
  const [maintenance, setMaintenance] = useState([]);
  const [toast, setToast] = useState(null);
  const [backendError, setBackendError] = useState(null);

  const showToast = (msg, type = 'info') => {
    setToast({ msg, type });
    setTimeout(() => setToast(null), 4000);
  };

  const refresh = useCallback(async () => {
    try {
      const [snap, maint] = await Promise.all([hotelApi.getSnapshot(), hotelApi.getMaintenance()]);
      setSnapshot(snap);
      setMaintenance(maint);
      setBackendError(null);
    } catch (e) {
      setBackendError(e.message || 'Cannot reach FastAPI backend on port 8000');
    }
  }, []);

  useEffect(() => {
    refresh();
    const id = setInterval(refresh, 2500);
    return () => clearInterval(id);
  }, [refresh]);

  const handleAction = async (type, ...args) => {
    try {
      if (type === 'sync') {
        await hotelApi.syncNow();
        showToast('Synchronized with hotel API');
      } else if (type === 'clean') {
        await hotelApi.cleanRoom(args[0]);
        showToast(`Dispatched cleaner to room ${args[0]}`);
      } else if (type === 'repair') {
        await hotelApi.repairRoom(args[0], args[1]);
        showToast(`Dispatched repair person to room ${args[0]}`);
      } else if (type === 'assign') {
        await hotelApi.assignRoom(args[0], args[1]);
        showToast(`Assigned booking ${args[0]} to room ${args[1]}`);
      } else if (type === 'resolveNotice') {
        await hotelApi.resolveNotice(args[0], args[1]);
        showToast('Mid-day notice marked resolved');
      } else if (type === 'resolveDecision') {
        await hotelApi.resolveDecision(args[0], args[1]);
        showToast('Operator decision executed');
      }
      await refresh();
    } catch (e) {
      showToast(e.response?.data?.detail || e.message, 'error');
    }
  };

  const toggleAutoPilot = async () => {
    const next = !snapshot?.auto_pilot;
    await hotelApi.toggleAutoPilot(next);
    showToast(`Auto-Pilot ${next ? 'ENABLED' : 'PAUSED'}`);
    await refresh();
  };

  const switchMode = async (mode) => {
    await hotelApi.switchMode(mode);
    showToast(`Switched backend mode to ${mode.toUpperCase()}`);
    await refresh();
  };

  return (
    <div className="min-h-screen flex flex-col lg:flex-row bg-slate-50">
      {/* Sidebar */}
      <aside className="lg:w-64 bg-slate-900 text-slate-100 shrink-0 flex flex-col">
        <div className="p-4 border-b border-slate-800">
          <div className="font-bold text-base tracking-tight text-white">Azzurro Hotel Ops</div>
          <div className="text-[11px] text-slate-400">Smart Operations & Automation</div>
        </div>
        <nav className="flex-1 p-2 flex lg:flex-col gap-1 overflow-x-auto">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                onClick={() => setActiveTab(item.id)}
                className={`flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs font-medium whitespace-nowrap transition ${
                  active ? 'bg-blue-600 text-white' : 'text-slate-300 hover:bg-slate-800'
                }`}
              >
                <Icon className="w-4 h-4 shrink-0" />
                <span>{item.label}</span>
              </button>
            );
          })}
        </nav>
      </aside>

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Status Bar */}
        <header className="bg-white border-b border-slate-200 px-4 py-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3 flex-wrap">
            <div className="inline-flex items-center gap-1.5 bg-slate-900 text-white px-3 py-1 rounded-lg text-sm font-mono font-bold">
              <Clock className="w-4 h-4 text-blue-400" />
              <span>{snapshot?.hotel_time || '--:--'}</span>
            </div>
            <span
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold ${
                snapshot?.simulation_running
                  ? 'bg-emerald-100 text-emerald-800'
                  : 'bg-amber-100 text-amber-800'
              }`}
            >
              <Activity className="w-3.5 h-3.5" />
              {snapshot?.simulation_running ? 'Simulation Running' : snapshot?.simulation_finished ? 'Day Finished' : 'Waiting for Day Start'}
            </span>
            {snapshot?.last_error && !snapshot?.simulation_running && (
              <span className="text-xs text-amber-700 max-w-md truncate">{snapshot.last_error}</span>
            )}
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            <div className="inline-flex rounded-lg border border-slate-300 overflow-hidden text-xs">
              <button
                onClick={() => switchMode('live')}
                className={`px-2.5 py-1 font-semibold ${
                  snapshot?.mode !== 'simulator' ? 'bg-blue-600 text-white' : 'bg-white text-slate-700'
                }`}
              >
                Live Assessment API
              </button>
              <button
                onClick={() => switchMode('simulator')}
                className={`px-2.5 py-1 font-semibold ${
                  snapshot?.mode === 'simulator' ? 'bg-purple-600 text-white' : 'bg-white text-slate-700'
                }`}
              >
                Local Simulator
              </button>
            </div>

            <button
              onClick={toggleAutoPilot}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-bold text-white ${
                snapshot?.auto_pilot ? 'bg-emerald-600 hover:bg-emerald-700' : 'bg-slate-600 hover:bg-slate-700'
              }`}
            >
              {snapshot?.auto_pilot ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
              Auto-Pilot: {snapshot?.auto_pilot ? 'ON' : 'OFF'}
            </button>
          </div>
        </header>

        {backendError && (
          <div className="mx-4 mt-4 bg-red-50 border border-red-300 text-red-800 px-4 py-2.5 rounded-lg text-xs flex items-center gap-2">
            <AlertTriangle className="w-4 h-4" /> Backend Connection Error: {backendError}
          </div>
        )}

        {toast && (
          <div
            className={`fixed bottom-4 right-4 z-50 px-4 py-2.5 rounded-lg shadow-lg text-xs font-semibold text-white ${
              toast.type === 'error' ? 'bg-red-600' : 'bg-slate-900'
            }`}
          >
            {toast.msg}
          </div>
        )}

        <DecisionPopupModal
          openDecisions={(snapshot?.pending_decisions || []).filter((d) => d.status === 'OPEN')}
          rooms={snapshot?.rooms || []}
          onResolve={(id, payload) => handleAction('resolveDecision', id, payload)}
        />

        <main className="p-4 lg:p-6 flex-1 overflow-y-auto">
          {activeTab === 'overview' && (
            <OverviewPanel snapshot={snapshot} onAction={handleAction} onNavigate={setActiveTab} />
          )}
          {activeTab === 'properties' && <PropertiesPanel properties={snapshot?.properties} />}
          {activeTab === 'rooms' && <RoomsPanel snapshot={snapshot} onAction={handleAction} />}
          {activeTab === 'guests' && <GuestsPanel snapshot={snapshot} onAction={handleAction} />}
          {activeTab === 'housekeeping' && (
            <HousekeepingProofPanel mode="housekeeping" onRefreshSnapshot={refresh} />
          )}
          {activeTab === 'proof' && (
            <HousekeepingProofPanel mode="proof" onRefreshSnapshot={refresh} />
          )}
          {activeTab === 'inventory' && <InventoryPanel />}
          {activeTab === 'complaints' && <ComplaintsPanel />}
          {activeTab === 'incidents' && <IncidentsPanel />}
          {activeTab === 'maintenance' && (
            <MaintenancePanel maintenance={maintenance} onAction={handleAction} />
          )}
          {activeTab === 'reviews' && <ReviewsPanel />}
          {activeTab === 'reports' && <ReportsPanel />}
          {activeTab === 'logs' && <LogsPanel />}
        </main>
      </div>
    </div>
  );
}
