import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import {
  Activity,
  Plus,
  Upload,
  Download,
  ChevronRight,
  ChevronDown,
  ChevronLeft,
  CheckCircle2,
  AlertTriangle,
  Loader2,
  Filter,
  X,
  History,
  Database,
  ArrowLeft,
  ArrowRight,
  RotateCcw,
  LayoutDashboard,
  Calendar,
  TrendingUp,
  PieChart,
  Table2,
  Sparkles,
  Trash2,
  Layers,
  SlidersHorizontal,
  Menu,
  Sun,
  Moon,
} from 'lucide-react';
import LoginPage from './components/LoginPage';
import AIMonitorModal from './components/AIMonitorModal';
import ProfileModal from './components/ProfileModal';
import ConfirmDialog from './components/ConfirmDialog';
import LandingPage from './components/LandingPage';
import ExecutiveSummary from './components/ExecutiveSummary';
import AnalysisEvidence from './components/AnalysisEvidence';
import TeamWorkspaces from './components/TeamWorkspaces';
import ForecastDecisions from './components/ForecastDecisions';
import Plot from './components/Chart';
import TrustAssurancePage from './components/TrustAssurancePage';
import AppSidebar from './components/AppSidebar';
import {
  uploadDataset,
  askAnalyst,
  filterDashboard,
  logoutSession,
  logoutAllDevices,
  logoutCurrentSession,
  getHistory,
  downloadReport,
  type AnalysisResponse,
  type AuthUser,
  type TrustSection,
  listDatasets,
  selectDataset,
  deleteDataset,
  listConversations,
  updateConversation,
  deleteConversation,
  clearConversations,
} from './api';

function ExportToolbar({ filename, analysis }: { filename: string; analysis: AnalysisResponse }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState('');
  const formats = [['pdf', 'PDF'], ['docx', 'Word'], ['xlsx', 'Excel'], ['csv', 'CSV'], ['json', 'JSON'], ['html', 'HTML']] as const;
  return <div className="report-export-toolbar" role="group" aria-label="Download analysis report">
    {formats.map(([key, label]) => {
      const format = key === 'xlsx' ? 'excel' : key as 'pdf' | 'docx' | 'csv' | 'json' | 'html';
      return <button key={key} type="button" disabled={Boolean(busy)} onClick={async () => {
        setBusy(key); setMessage('');
        try { await downloadReport(format, filename, analysis); setMessage(`${label} report downloaded.`); }
        catch { setMessage(`Could not download the ${label} report.`); }
        finally { setBusy(null); }
      }}><Download size={14} />{busy === key ? 'Preparingâ€¦' : label}</button>;
    })}
    <span className="report-export-status" aria-live="polite">{message}</span>
  </div>;
}

function BusinessNarrative({ narrative, linkEvidence }: {
  narrative: AnalysisResponse['narrative']; linkEvidence?: (value: string) => React.ReactNode;
}) {
  if (!narrative) return null;
  const { executive_summary, formatted_summary, key_insights = [], recommendations = [] } = narrative;
  return <>
    <ExecutiveSummary text={executive_summary} formatted={formatted_summary} linkEvidence={linkEvidence} />
    {(key_insights.length > 0 || recommendations.length > 0) && (
      <div className="ai-answer-details">
        {key_insights.length > 0 && <div>
          <h4>Key insights</h4>
          <ul className="space-y-2 text-xs">
            {key_insights.map((item, index) => <li key={index} className="flex items-start gap-2">
              <CheckCircle2 className="w-4 h-4 text-[#0F766E] shrink-0 mt-0.5" />
              <span>{item}</span>
            </li>)}
          </ul>
        </div>}
        {recommendations.length > 0 && <div>
          <h4>Recommended actions</h4>
          <ol className="space-y-2 text-xs list-decimal pl-4">
            {recommendations.map((item, index) => <li key={index}>{item}</li>)}
          </ol>
        </div>}
      </div>
    )}
  </>;
}

interface TaskRun {
  id: string;
  threadId: string;
  question: string;
  status: 'Completed' | 'Needs your input' | 'Blocked' | 'Model refused';
  timestamp: string;
  response: AnalysisResponse;
}

interface SavedAccount {
  user: AuthUser;
  token: string;
  sessionId: string;
}

type DashboardTab = 'overview' | 'breakdowns' | 'trends' | 'matrix';
type TimeGranularity = 'M' | 'Q' | 'Y';

const SUGGESTED_TASKS = [
  { label: 'Summarize the dataset', prompt: 'Summarize this dataset and highlight the most important KPIs.', icon: Table2 },
  { label: 'Find unusual patterns', prompt: 'Find anomalies and outliers in the primary metric.', icon: Activity },
  { label: 'Build a dashboard', prompt: 'Create an interactive dashboard for this dataset.', icon: LayoutDashboard },
];

// Executive Midnight Slate, Royal Indigo & Ocean Cyan Palette
const KPI_THEMES = [
  {
    bar: 'from-indigo-600 to-blue-500',
    badge: 'bg-indigo-50 text-indigo-700 border-indigo-100',
    icon: 'bg-indigo-50 text-indigo-600',
  },
  {
    bar: 'from-sky-500 to-cyan-400',
    badge: 'bg-sky-50 text-sky-700 border-sky-100',
    icon: 'bg-sky-50 text-sky-600',
  },
  {
    bar: 'from-emerald-500 to-teal-400',
    badge: 'bg-emerald-50 text-emerald-700 border-emerald-100',
    icon: 'bg-emerald-50 text-emerald-600',
  },
  {
    bar: 'from-violet-600 to-indigo-400',
    badge: 'bg-violet-50 text-violet-700 border-violet-100',
    icon: 'bg-violet-50 text-violet-600',
  },
  {
    bar: 'from-amber-500 to-orange-400',
    badge: 'bg-amber-50 text-amber-700 border-amber-100',
    icon: 'bg-amber-50 text-amber-600',
  },
  {
    bar: 'from-slate-700 to-slate-500',
    badge: 'bg-slate-100 text-slate-700 border-slate-200',
    icon: 'bg-slate-100 text-slate-600',
  },
];

const BI_PLOTLY_COLORWAY = [
  '#4F46E5', // Royal Indigo
  '#0EA5E9', // Ocean Sky
  '#10B981', // Emerald
  '#F59E0B', // Warm Amber
  '#8B5CF6', // Soft Violet
  '#14B8A6', // Teal
  '#6366F1', // Periwinkle
  '#64748B', // Slate
];

const BAR_GRADIENT_PALETTE = [
  '#4338CA',
  '#4F46E5',
  '#0284C7',
  '#0EA5E9',
  '#0D9488',
  '#10B981',
  '#6366F1',
  '#64748B',
];

const ACCOUNTS_KEY = 'aba_accounts';
const IDLE_TIMEOUT_MS = 20 * 60 * 1000; // 20 minutes of inactivity
const LAST_ACTIVITY_KEY = 'aba_last_activity';

function loadSavedAccounts(): SavedAccount[] {
  try {
    const raw = localStorage.getItem(ACCOUNTS_KEY);
    return raw ? JSON.parse(raw) : [];
  } catch {
    return [];
  }
}

function saveAccountsList(accounts: SavedAccount[]) {
  localStorage.setItem(ACCOUNTS_KEY, JSON.stringify(accounts));
}

function daysBetween(startIso: string, endIso: string): number {
  const s = new Date(startIso).getTime();
  const e = new Date(endIso).getTime();
  if (Number.isNaN(s) || Number.isNaN(e) || e <= s) return 0;
  return Math.round((e - s) / (1000 * 60 * 60 * 24));
}

function addDays(startIso: string, days: number): string {
  const d = new Date(startIso);
  if (Number.isNaN(d.getTime())) return startIso;
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

/** Enhances Plotly traces for smoother curves, stepped bar tones, and refined executive donuts */
function enhanceBiTraces(baseTraces: any[], overrideType?: string): any[] {
  return (baseTraces || []).map((tr: any, idx: number) => {
    const color = BI_PLOTLY_COLORWAY[idx % BI_PLOTLY_COLORWAY.length];

    if (overrideType === 'pie' || (!overrideType && tr.type === 'pie')) {
      return {
        ...tr,
        type: 'pie',
        labels: tr.labels || tr.x,
        values: tr.values || tr.y,
        hole: 0.6,
        textinfo: 'percent',
        textposition: 'outside',
        textfont: { size: 11, color: '#334155' },
        marker: {
          colors: BI_PLOTLY_COLORWAY,
          line: { color: '#ffffff', width: 2.5 },
        },
        hovertemplate: '<b>%{label}</b><br>Value: %{value:,.2f}<br>Share: %{percent}<extra></extra>',
      };
    }

    if (overrideType === 'line' || (!overrideType && tr.type === 'scatter')) {
      const isSecondaryLine = idx > 0;
      return {
        ...tr,
        type: 'scatter',
        mode: isSecondaryLine ? 'lines' : 'lines+markers',
        x: tr.x || tr.labels,
        y: tr.y || tr.values,
        line: {
          ...(tr.line || {}),
          shape: 'spline',
          smoothing: 1.2,
          width: isSecondaryLine ? 2 : 3,
          color: isSecondaryLine ? '#F59E0B' : '#4F46E5',
          dash: isSecondaryLine ? 'dot' : 'solid',
        },
        marker: {
          size: 6,
          color: '#ffffff',
          line: { color: isSecondaryLine ? '#F59E0B' : '#4F46E5', width: 2.5 },
        },
        fill: !isSecondaryLine && !overrideType ? 'tozeroy' : tr.fill,
        fillcolor: !isSecondaryLine && !overrideType ? 'rgba(79, 70, 229, 0.08)' : tr.fillcolor,
        hovertemplate: '<b>%{x}</b><br>%{y:,.2f}<extra></extra>',
      };
    }

    if (overrideType === 'bar' || tr.type === 'bar') {
      const xVals = tr.x || tr.labels || [];
      const barColors =
        baseTraces.length === 1 && Array.isArray(xVals)
          ? xVals.map((_: any, i: number) => BAR_GRADIENT_PALETTE[i % BAR_GRADIENT_PALETTE.length])
          : color;
      return {
        ...tr,
        type: 'bar',
        x: xVals,
        y: tr.y || tr.values,
        marker: {
          ...(tr.marker || {}),
          color: barColors,
          opacity: 0.94,
          line: { color: 'rgba(255,255,255,0.6)', width: 1 },
        },
        textfont: { size: 11, color: '#334155' },
        textposition: tr.textposition || 'outside',
        cliponaxis: false,
        hovertemplate: '<b>%{x}</b><br>%{y:,.2f}<extra></extra>',
      };
    }

    if (tr.type === 'histogram') {
      return {
        ...tr,
        marker: {
          color: '#4F46E5',
          opacity: 0.82,
          line: { color: '#ffffff', width: 1.5 },
        },
      };
    }

    return tr;
  });
}

export default function App() {
  const [monitorOpen, setMonitorOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(() => window.location.pathname === '/profile');
  const [navCollapsed, setNavCollapsed] = useState(() => localStorage.getItem('aba_nav_collapsed') === 'true');
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [themeMode, setThemeMode] = useState<'light' | 'dark'>(() =>
    localStorage.getItem('aba_theme') === 'dark' ? 'dark' : 'light'
  );
  const [trustSection, setTrustSection] = useState<TrustSection | null>(() => {
    const match = window.location.pathname.match(/^\/trust\/(overview|safety|evaluations|governance|reporting)\/?$/);
    return match ? match[1] as TrustSection : null;
  });

  // Landing page vs Login gate when unauthenticated
  const [showLogin, setShowLogin] = useState(() => window.location.hash.startsWith('#entra_code='));

  // Collapsible sidebars (left chat/history + right data panel)
  const [leftSidebarOpen, setLeftSidebarOpen] = useState(() => !window.matchMedia('(max-width: 760px)').matches);
  const [rightSidebarOpen, setRightSidebarOpen] = useState(() => !window.matchMedia('(max-width: 760px)').matches);

  useEffect(() => {
    localStorage.setItem('aba_nav_collapsed', String(navCollapsed));
    document.documentElement.dataset.navCollapsed = String(navCollapsed);
  }, [navCollapsed]);

  useEffect(() => {
    document.documentElement.dataset.theme = themeMode;
    localStorage.setItem('aba_theme', themeMode);
  }, [themeMode]);

  useLayoutEffect(() => {
    if (trustSection) return;
    try {
      const nav = document.querySelector<HTMLElement>('.app-primary-nav .app-nav-links');
      const saved = Number(sessionStorage.getItem('agents_primary_nav_scroll') || 0);
      if (nav) nav.scrollTop = saved;
    } catch { /* Keep navigation usable if session storage is unavailable. */ }
  }, [trustSection]);

  useEffect(() => {
    const syncRoute = () => {
      const match = window.location.pathname.match(/^\/trust\/(overview|safety|evaluations|governance|reporting)\/?$/);
      setTrustSection(match ? match[1] as TrustSection : null);
      setProfileOpen(window.location.pathname === '/profile');
    };
    window.addEventListener('popstate', syncRoute);
    return () => window.removeEventListener('popstate', syncRoute);
  }, []);

  const navigateTrust = (section: TrustSection) => {
    window.history.pushState({}, '', `/trust/${section}`);
    setProfileOpen(false);
    setTrustSection(section);
    setDashboardOpen(false);
    setMobileNavOpen(false);
  };

  const navigateHome = () => {
    window.history.pushState({}, '', '/');
    setProfileOpen(false);
    setTrustSection(null);
    setDashboardOpen(false);
    setMobileNavOpen(false);
  };

  const navigateProfile = () => {
    window.history.pushState({}, '', '/profile');
    setProfileOpen(true);
    setTrustSection(null);
    setDashboardOpen(false);
    setMobileNavOpen(false);
  };

  const openTrustHistory = () => { navigateHome(); setLeftSidebarOpen(true); };
  const openTrustDatasets = () => { navigateHome(); setRightSidebarOpen(true); };
  const openTrustDashboard = () => {
    navigateHome();
    if (activeDashboard) setDashboardOpen(true);
    else if (datasetInfo) handleAsk('Create an interactive dashboard for this dataset');
    else setRightSidebarOpen(true);
  };
  const openTrustMonitor = () => { navigateHome(); setMonitorOpen(true); };

  // Multi-dataset state
  const [datasets, setDatasets] = useState<any[]>([]);
  const [datasetInfo, setDatasetInfo] = useState<any>(null);
  const [teamsOpen, setTeamsOpen] = useState(false);
  const datasetRequest = useRef(0);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<string>('');
  const [dragActive, setDragActive] = useState(false);

  const [question, setQuestion] = useState('');
  const [loading, setLoading] = useState(false);
  const [pendingQuestion, setPendingQuestion] = useState('');
  const [error, setError] = useState<string | null>(null);

  // Multi-user auth & account switcher state
  const [savedAccounts, setSavedAccounts] = useState<SavedAccount[]>(() => loadSavedAccounts());
  const [addingAccount, setAddingAccount] = useState(() => window.location.hash.startsWith('#entra_code='));
  const [saveHistory, setSaveHistory] = useState(true);
  const [confirmation, setConfirmation] = useState<null | { title: string; description: string; confirmLabel: string; phrase?: string; onConfirm: () => Promise<void> }>(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [toast, setToast] = useState('');

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(''), 3500);
    return () => window.clearTimeout(timer);
  }, [toast]);

  const [authUser, setAuthUser] = useState<AuthUser | null>(() => {
    try {
      const raw = localStorage.getItem('aba_user');
      return raw && localStorage.getItem('aba_token') ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  });

  // Task history (current user runs + archived DB history)
  const [sessionRuns, setSessionRuns] = useState<TaskRun[]>([]);
  const [activeChatId, setActiveChatId] = useState<string | null>(null);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [archivedHistory, setArchivedHistory] = useState<any[]>([]);
  const [selectedArchive, setSelectedArchive] = useState<any | null>(null);

  // Expandable "How I arrived at this answer" drawer
  const [stepsExpanded, setStepsExpanded] = useState(false);
  const [drawerTab, setDrawerTab] = useState<'steps' | 'data' | 'details'>('steps');

  // Dedicated BI Dashboard Studio state
  const [dashboardOpen, setDashboardOpen] = useState(false);
  const [dashboardTab, setDashboardTab] = useState<DashboardTab>('overview');
  const [dashFilters, setDashFilters] = useState<Record<string, string>>({});
  const [dashMetric, setDashMetric] = useState<string | undefined>(undefined);
  const [dashDateFrom, setDashDateFrom] = useState<string>('');
  const [dashDateTo, setDashDateTo] = useState<string>('');
  const [dashGranularity, setDashGranularity] = useState<TimeGranularity>('M');
  const [dashChartTypes, setDashChartTypes] = useState<Record<string, string>>({});
  const [dashInsightsOpen, setDashInsightsOpen] = useState(false);
  const [slicerLoading, setSlicerLoading] = useState(false);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const chatCanvasRef = useRef<HTMLDivElement | null>(null);
  const newestQuestionRef = useRef<HTMLElement | null>(null);
  const scrollToLatestRef = useRef(false);

  // Refs to avoid stale closures inside the inactivity timer
  const datasetInfoRef = useRef<any>(null);
  const saveHistoryRef = useRef<boolean>(true);
  const savedAccountsRef = useRef<SavedAccount[]>(savedAccounts);

  useEffect(() => {
    datasetInfoRef.current = datasetInfo;
  }, [datasetInfo]);

  useEffect(() => {
    saveHistoryRef.current = saveHistory;
  }, [saveHistory]);

  useEffect(() => {
    savedAccountsRef.current = savedAccounts;
  }, [savedAccounts]);

  const chats = new Map<string, TaskRun[]>();
  for (const run of sessionRuns) {
    const turns = chats.get(run.threadId) ?? [];
    if (!turns.length) chats.set(run.threadId, turns);
    turns.push(run);
  }
  for (const turns of chats.values()) turns.reverse();
  const chatRuns = activeChatId ? chats.get(activeChatId) ?? [] : [];
  const latestRun = chatRuns.at(-1);
  const activeRun = selectedArchive ? null : chatRuns.find((r) => r.id === activeRunId) ?? latestRun ?? null;
  const analysis = activeRun?.response || null;
  const activeDashboard = analysis?.dashboard?.enabled ? analysis.dashboard : null;
  const showChatWelcome = !activeChatId && !selectedArchive && !loading;

  useLayoutEffect(() => {
    if (scrollToLatestRef.current && newestQuestionRef.current) {
      newestQuestionRef.current.scrollIntoView({ block: 'start' });
    } else if (chatCanvasRef.current) {
      chatCanvasRef.current.scrollTop = 0;
    }
  }, [activeChatId, latestRun?.id, pendingQuestion, selectedArchive, dashboardOpen]);

  const selectChat = (threadId: string | null, scrollToLatest = false) => {
    scrollToLatestRef.current = scrollToLatest;
    if (!scrollToLatest && chatCanvasRef.current) chatCanvasRef.current.scrollTop = 0;
    setActiveChatId(threadId);
    setActiveRunId(null);
  };

  const resetDashboardControls = (dash?: any) => {
    setDashFilters(dash?.active_filters || {});
    setDashMetric(dash?.primary_metric || undefined);
    setDashDateFrom(dash?.date_range?.selected_min || dash?.date_range?.min || '');
    setDashDateTo(dash?.date_range?.selected_max || dash?.date_range?.max || '');
    setDashGranularity((dash?.granularity as TimeGranularity) || 'M');
    setDashChartTypes({});
    setDashboardTab('overview');
    setDashInsightsOpen(false);
  };

  const refreshDatasets = async (restoreSelection = true) => {
    const request = ++datasetRequest.current;
    const session = localStorage.getItem('aba_session_id');
    try {
      const res = await listDatasets();
      if (request !== datasetRequest.current || session !== localStorage.getItem('aba_session_id')) return;
      const items = res.datasets || [];
      setDatasets(items);
      if (restoreSelection) setDatasetInfo(items.find((d: any) => d.dataset_id === res.active_dataset_id) || null);
    } catch {
      if (request === datasetRequest.current && session === localStorage.getItem('aba_session_id')) {
        setError('Could not refresh your dataset workspace. Try again.');
      }
    }
  };

  // Register logged-in user, load history & session datasets
  useEffect(() => {
    setTeamsOpen(false);
    setSessionRuns([]);
    setActiveChatId(null);
    setActiveRunId(null);
    setLoading(false);
    setPendingQuestion('');
    if (!authUser) return;
    let active = true;
    setHistoryLoading(true);
    const token = localStorage.getItem('aba_token');
    const sessionId = localStorage.getItem('aba_session_id');
    if (token && sessionId) {
      setSavedAccounts((prev) => {
        const exists = prev.some((a) => a.user.email === authUser.email);
        if (exists) return prev;
        const next = [...prev, { user: authUser, token, sessionId }];
        saveAccountsList(next);
        return next;
      });
    }
    getHistory()
      .then((items) => setArchivedHistory(items))
      .catch(() => {});
    listConversations()
      .then((items) => {
        if (!active) return;
        const runs = items.map((item) => ({
          id: item.id,
          threadId: item.thread_id ?? item.id,
          question: item.question,
          status: item.status,
          timestamp: item.timestamp || '',
          response: item.response,
        })).sort((a, b) => (Date.parse(b.timestamp) || 0) - (Date.parse(a.timestamp) || 0));
        setSessionRuns(runs);
      })
      .catch(() => { if (active) setSessionRuns([]); })
      .finally(() => { if (active) setHistoryLoading(false); });
    refreshDatasets();
    return () => { active = false; };
  }, [authUser]);

  // Enforce 20-minute inactivity auto-logout
  useEffect(() => {
    if (!authUser) return;

    const triggerIdleLogout = async () => {
      try {
        if (datasetInfoRef.current) {
          await logoutSession(saveHistoryRef.current);
        }
      } catch {
        // ignore if session already cleared or token expired
      }
      const remaining = savedAccountsRef.current.filter(
        (a) => a.user.email !== authUser.email
      );
      setSavedAccounts(remaining);
      saveAccountsList(remaining);

      localStorage.removeItem('aba_token');
      localStorage.removeItem('aba_session_id');
      localStorage.removeItem('aba_user');
      localStorage.removeItem(LAST_ACTIVITY_KEY);

      setAuthUser(null);
      setShowLogin(false);
      setAddingAccount(false);
      setMonitorOpen(false);
      setDashboardOpen(false);
      setDatasets([]);
      setDatasetInfo(null);
      setSessionRuns([]);
      setActiveRunId(null);
      setSelectedArchive(null);
      setQuestion('');
      setError(null);
    };

    const now = Date.now();
    const lastActive = Number(localStorage.getItem(LAST_ACTIVITY_KEY) || now);
    if (now - lastActive >= IDLE_TIMEOUT_MS) {
      triggerIdleLogout();
      return;
    }

    localStorage.setItem(LAST_ACTIVITY_KEY, String(now));
    let timeoutId: number;

    const resetTimer = () => {
      localStorage.setItem(LAST_ACTIVITY_KEY, String(Date.now()));
      window.clearTimeout(timeoutId);
      timeoutId = window.setTimeout(() => {
        triggerIdleLogout();
      }, IDLE_TIMEOUT_MS);
    };

    const events: Array<keyof WindowEventMap> = [
      'mousemove',
      'mousedown',
      'keydown',
      'scroll',
      'touchstart',
    ];
    events.forEach((evt) => window.addEventListener(evt, resetTimer, { passive: true }));
    resetTimer();

    const onVisibilityChange = () => {
      if (document.visibilityState === 'visible') {
        const last = Number(localStorage.getItem(LAST_ACTIVITY_KEY) || Date.now());
        if (Date.now() - last >= IDLE_TIMEOUT_MS) {
          triggerIdleLogout();
        }
      }
    };
    document.addEventListener('visibilitychange', onVisibilityChange);

    return () => {
      window.clearTimeout(timeoutId);
      events.forEach((evt) => window.removeEventListener(evt, resetTimer));
      document.removeEventListener('visibilitychange', onVisibilityChange);
    };
  }, [authUser?.email]);

  const handleAuthSuccess = (user: AuthUser, token: string, sessionId: string) => {
    if (window.location.pathname !== '/') window.history.replaceState({}, '', '/');
    setProfileOpen(false);
    setTrustSection(null);
    localStorage.setItem('aba_token', token);
    localStorage.setItem('aba_session_id', sessionId);
    localStorage.setItem('aba_user', JSON.stringify(user));
    localStorage.setItem(LAST_ACTIVITY_KEY, String(Date.now()));

    const updated = [
      ...savedAccounts.filter((a) => a.user.email !== user.email),
      { user, token, sessionId },
    ];
    setSavedAccounts(updated);
    saveAccountsList(updated);

    setAuthUser(user);
    setShowLogin(false);
    setAddingAccount(false);
    setDashboardOpen(false);
    setDatasets([]);
    setDatasetInfo(null);
    setSessionRuns([]);
    setActiveRunId(null);
    setSelectedArchive(null);
    setQuestion('');
    setError(null);
    getHistory().then(setArchivedHistory).catch(() => {});
    refreshDatasets();
  };

  const handleSwitchAccount = (account: SavedAccount) => {
    if (account.user.email === authUser?.email) {
      return;
    }
    localStorage.setItem('aba_token', account.token);
    localStorage.setItem('aba_session_id', account.sessionId);
    localStorage.setItem('aba_user', JSON.stringify(account.user));
    localStorage.setItem(LAST_ACTIVITY_KEY, String(Date.now()));

    setAuthUser(account.user);
    navigateHome();
    setDashboardOpen(false);
    setDatasets([]);
    setDatasetInfo(null);
    setSessionRuns([]);
    setActiveRunId(null);
    setSelectedArchive(null);
    setQuestion('');
    setError(null);
    getHistory().then(setArchivedHistory).catch(() => {});
    refreshDatasets();
  };

  const processFiles = async (fileList: File[]) => {
    if (!fileList.length) return;
    const session = localStorage.getItem('aba_session_id');
    setUploading(true);
    setError(null);
    const failed: string[] = [];

    try {
      let lastUploaded: any = null;
      for (let i = 0; i < fileList.length; i++) {
        if (session !== localStorage.getItem('aba_session_id')) return;
        const file = fileList[i];
        setUploadProgress(
          fileList.length > 1 ? `Uploading ${i + 1}/${fileList.length}...` : 'Processing...'
        );
        try {
          lastUploaded = await uploadDataset(file);
        } catch (err: any) {
          const reason = err.response?.data?.detail || err.message || 'upload failed';
          failed.push(`${file.name}: ${reason}`);
        }
      }

      if (session !== localStorage.getItem('aba_session_id')) return;
      if (lastUploaded) {
        setDatasetInfo(lastUploaded);
        setSelectedArchive(null);
        setDashboardOpen(false);
        resetDashboardControls();
        setStepsExpanded(false);
      }

      await refreshDatasets();

      if (failed.length > 0) {
        setError(`Upload issue â€” ${failed.join(' | ')}`);
      }
    } finally {
      setUploading(false);
      setUploadProgress('');
    }
  };

  const handleSelectDataset = async (datasetId: string) => {
    if (datasetInfo?.dataset_id === datasetId) return;
    const request = ++datasetRequest.current;
    const session = localStorage.getItem('aba_session_id');
    setError(null);
    try {
      const selected = await selectDataset(datasetId);
      if (request !== datasetRequest.current || session !== localStorage.getItem('aba_session_id')) return;
      setDatasetInfo(selected);
      setDatasets((items) => items.some((item) => item.dataset_id === datasetId) ? items : [...items, selected]);
      setSelectedArchive(null);
      setDashboardOpen(false);
      resetDashboardControls();
      setStepsExpanded(false);
    } catch (err: any) {
      if (request === datasetRequest.current && session === localStorage.getItem('aba_session_id')) {
        setError(err.response?.status === 404
          ? 'This conversation’s dataset version is unavailable. Select or upload a dataset to continue.'
          : 'Could not open the dataset workspace. Try again.');
      }
    }
  };

  const performRemoveDataset = async (datasetId: string) => {
    setError(null);
    const session = localStorage.getItem('aba_session_id');
    const res = await deleteDataset(datasetId);
    if (session !== localStorage.getItem('aba_session_id')) return;
    const nextActive = res.active_dataset || null;
    const linkedVersionRemoved = latestRun?.response.dataset_id === datasetId && datasetInfo?.dataset_id === datasetId;
    setDatasetInfo(linkedVersionRemoved ? null : nextActive);
    if (datasetInfo?.dataset_id === datasetId) {
      setActiveRunId(null);
      setDashboardOpen(false);
      resetDashboardControls();
      setStepsExpanded(false);
    }
    await refreshDatasets(!linkedVersionRemoved);
    setToast('Dataset version deleted.');
  };

  const handleRemoveDataset = (e: React.MouseEvent, datasetId: string) => {
    e.stopPropagation();
    const dataset = datasets.find((item) => item.dataset_id === datasetId);
    setConfirmation({
      title: 'Delete dataset?',
      description: `Delete ${dataset?.filename || 'this dataset'}${dataset?.version ? ` version ${dataset.version}` : ''} from your workspace? Saved answers and evidence will still be available.`,
      confirmLabel: 'Delete dataset',
      onConfirm: () => performRemoveDataset(datasetId),
    });
  };

  const handleFileInput = (e: React.ChangeEvent<HTMLInputElement>) => {
    const selected = e.target.files ? Array.from(e.target.files) : [];
    if (selected.length > 0) processFiles(selected);
    e.target.value = '';
  };

  const handleDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragActive(false);
    const dropped = e.dataTransfer.files ? Array.from(e.dataTransfer.files) : [];
    if (dropped.length > 0) processFiles(dropped);
  };

  const handleAsk = async (customQuestion?: string) => {
    const q = (customQuestion ?? question).trim();
    if (!q || loading || historyLoading) return;
    if (!datasetInfo) {
      setQuestion(q);
      setError('Upload a CSV or Excel file before running an analysis.');
      setRightSidebarOpen(true);
      return;
    }

    const threadId = activeChatId ?? crypto.randomUUID();
    const sessionId = localStorage.getItem('aba_session_id');
    scrollToLatestRef.current = true;
    setLoading(true);
    setPendingQuestion(q);
    if (customQuestion === undefined) setQuestion('');
    setError(null);
    setStepsExpanded(false);
    setSelectedArchive(null);
    try {
      const res = await askAnalyst(q, threadId, datasetInfo.dataset_id);
      if (sessionId !== localStorage.getItem('aba_session_id')) return;
      const runStatus = res.guardrail_blocked
        ? 'Blocked'
        : res.response_refused
          ? 'Model refused'
          : res.verification_badges?.sql_valid === false
            ? 'Needs your input'
            : 'Completed';
      const newRun: TaskRun = {
        id: res.saved_turn_id,
        threadId,
        question: res.question || q,
        status: runStatus,
        timestamp: new Date().toISOString(),
        response: res,
      };
      setSessionRuns((prev) => [newRun, ...prev]);
      selectChat(threadId, true);

      if (res.dashboard?.enabled) {
        resetDashboardControls(res.dashboard);
        setDashboardOpen(true);
      } else {
        setDashboardOpen(false);
      }
    } catch (err: any) {
      if (sessionId === localStorage.getItem('aba_session_id')) {
        if (customQuestion === undefined) setQuestion(q);
        const detail = err.response?.data?.detail;
        setError(typeof detail === 'string' ? detail : 'The analysis could not be completed. Please try again.');
      }
    } finally {
      if (sessionId === localStorage.getItem('aba_session_id')) {
        setLoading(false);
        setPendingQuestion('');
      }
    }
  };

  const applyDashboardUpdate = async (opts: {
    filters?: Record<string, string>;
    metric?: string;
    dateFrom?: string;
    dateTo?: string;
    granularity?: TimeGranularity;
  }) => {
    if (!datasetInfo || !activeRun || datasetInfo.dataset_id !== activeRun.response.dataset_id) return;
    const nextFilters = opts.filters ?? dashFilters;
    const nextMetric = opts.metric ?? dashMetric;
    const nextDateFrom = opts.dateFrom !== undefined ? opts.dateFrom : dashDateFrom;
    const nextDateTo = opts.dateTo !== undefined ? opts.dateTo : dashDateTo;
    const nextGranularity = opts.granularity ?? dashGranularity;

    setSlicerLoading(true);
    setError(null);
    try {
      const res = await filterDashboard({
        dataset_id: datasetInfo.dataset_id,
        filters: nextFilters,
        selected_metric: nextMetric,
        active_focus: analysis?.active_focus ?? null,
        date_from: nextDateFrom || undefined,
        date_to: nextDateTo || undefined,
        granularity: nextGranularity,
      });
      if (res?.dashboard) {
        setDashFilters(nextFilters);
        if (opts.metric !== undefined) setDashMetric(opts.metric);
        if (opts.dateFrom !== undefined) setDashDateFrom(opts.dateFrom);
        if (opts.dateTo !== undefined) setDashDateTo(opts.dateTo);
        if (opts.granularity !== undefined) setDashGranularity(opts.granularity);

        const updatedResponse = {
          ...activeRun.response,
          dashboard: res.dashboard,
          kpis: res.dashboard.kpis || activeRun.response.kpis,
        };
        setSessionRuns((prev) => prev.map((run) => run.id === activeRun.id ? { ...run, response: updatedResponse } : run));
        if (!/^\d+$/.test(activeRun.id)) {
          try { await updateConversation(activeRun.id, updatedResponse); }
          catch { setError('Dashboard updated, but the saved conversation could not be refreshed.'); }
        }
      }
    } catch (err: any) {
      setError(err.response?.data?.detail || 'Failed to update dashboard filters.');
    } finally {
      setSlicerLoading(false);
    }
  };

  const removeCurrentAccountAndSwitch = () => {
    navigateHome();
    const remaining = savedAccounts.filter((a) => a.user.email !== authUser?.email);
    setSavedAccounts(remaining);
    saveAccountsList(remaining);

    setDatasets([]);
    setDatasetInfo(null);
    setActiveRunId(null);
    setSelectedArchive(null);
    setDashboardOpen(false);
    setQuestion('');
    setError(null);

    if (remaining.length > 0) {
      const next = remaining[0];
      localStorage.setItem('aba_token', next.token);
      localStorage.setItem('aba_session_id', next.sessionId);
      localStorage.setItem('aba_user', JSON.stringify(next.user));
      localStorage.setItem(LAST_ACTIVITY_KEY, String(Date.now()));
      setAuthUser(next.user);
      setSessionRuns([]);
      getHistory().then(setArchivedHistory).catch(() => {});
      refreshDatasets();
    } else {
      localStorage.removeItem('aba_token');
      localStorage.removeItem('aba_session_id');
      localStorage.removeItem('aba_user');
      localStorage.removeItem(LAST_ACTIVITY_KEY);
      setAuthUser(null);
      setShowLogin(false);
      setSessionRuns([]);
    }
  };

  const updateCurrentProfile = (user: AuthUser) => {
    setAuthUser(user);
    localStorage.setItem('aba_user', JSON.stringify(user));
    const updated = savedAccounts.map((account) =>
      account.user.email === user.email ? { ...account, user } : account
    );
    setSavedAccounts(updated);
    saveAccountsList(updated);
  };

  const handleAccountDeleted = () => {
    setProfileOpen(false);
    removeCurrentAccountAndSwitch();
  };

  const handleLogout = async () => {
    try {
      if (datasetInfo || datasets.length > 0) {
        await logoutSession(saveHistory);
      }
    } catch {
      // ignore if no dataset active
    }
    try { await logoutCurrentSession(); } catch { /* continue local sign-out if the session already expired */ }
    removeCurrentAccountAndSwitch();
  };

  const handleLogoutAll = async () => {
    try {
      if (datasetInfo || datasets.length > 0) {
        await logoutSession(saveHistory);
      }
      await logoutAllDevices();
    } catch {
      // ignore if token already expired
    }
    removeCurrentAccountAndSwitch();
  };

  const requestLogout = () => setConfirmation({
    title: 'Sign out?',
    description: 'You will be signed out of this device. Your saved datasets and conversations will be available when you sign in again.',
    confirmLabel: 'Sign out',
    onConfirm: handleLogout,
  });

  const requestLogoutAll = () => setConfirmation({
    title: 'Sign out all devices?',
    description: 'This revokes every active session for your account, including this one. You will need to sign in again on your devices.',
    confirmLabel: 'Sign out all devices',
    onConfirm: handleLogoutAll,
  });

  const requestDeleteConversation = (run: TaskRun) => setConfirmation({
    title: 'Delete this conversation?',
    description: `â€œ${run.question}â€ will be permanently removed from your conversation history.`,
    confirmLabel: 'Delete conversation',
    onConfirm: async () => {
      await deleteConversation(run.threadId);
      setSessionRuns((items) => items.filter((item) => item.threadId !== run.threadId));
      if (activeChatId === run.threadId) {
        selectChat(null);
        setDashboardOpen(false);
        resetDashboardControls();
      }
      localStorage.removeItem(`aba_runs_${authUser?.email}`);
      setToast('Conversation deleted.');
    },
  });

  const requestClearHistory = () => setConfirmation({
    title: 'Clear all conversation history?',
    description: 'This permanently deletes every saved conversation for your account. Datasets, archived dataset snapshots, and other usersâ€™ conversations are not affected.',
    confirmLabel: 'Clear all history',
    phrase: 'CLEAR HISTORY',
    onConfirm: async () => {
      await clearConversations();
      setSessionRuns([]);
      selectChat(null);
      setSelectedArchive(null);
      setDashboardOpen(false);
      setQuestion('');
      if (authUser?.email) localStorage.removeItem(`aba_runs_${authUser.email}`);
      setToast('Conversation history cleared.');
    },
  });

  const handleNewAnalysis = () => {
    selectChat(null);
    setSelectedArchive(null);
    setDashboardOpen(false);
    resetDashboardControls();
    setQuestion('');
    setError(null);
    setStepsExpanded(false);
    if (window.matchMedia('(max-width: 760px)').matches) setLeftSidebarOpen(false);
    window.requestAnimationFrame(() => composerRef.current?.focus());
  };

  const openTurnDashboard = (run: TaskRun) => {
    if (!run.response.dashboard?.enabled) return;
    setActiveRunId(run.id);
    resetDashboardControls(run.response.dashboard);
    setDashboardOpen(true);
  };

  const totalStepsMs = (analysis?.execution_steps || []).reduce(
    (acc, s) => acc + (s.duration_ms || 0),
    0
  );

  const chatComposer = (
    <div className="ai-query-composer">
      <div className="ai-query-field">
        {showChatWelcome && (
          <button
            type="button"
            className="ai-query-upload"
            title="Upload a dataset"
            aria-label="Upload a dataset"
            disabled={uploading}
            onClick={() => fileInputRef.current?.click()}
          >
            {uploading ? <Loader2 size={17} className="animate-spin" /> : <Plus size={19} />}
          </button>
        )}
        <textarea
          ref={composerRef}
          rows={1}
          aria-label="Ask the AI business analyst a question"
          value={question}
          disabled={loading}
          onChange={(event) => setQuestion(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              handleAsk();
            }
          }}
          placeholder={activeChatId ? 'Ask a follow-up…' : 'Ask your business analyst…'}
          className="ai-query-input"
        />
        <button type="button" onClick={() => handleAsk()} disabled={loading || historyLoading || !question.trim()} className="ai-query-submit">
          {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <ArrowRight className="w-4 h-4" />}
          <span>Run analysis</span>
        </button>
      </div>
      {!showChatWelcome && <p className="ai-query-footnote">Enter to submit · Shift+Enter for a new line</p>}
    </div>
  );

  // ============================================================================
  // 1. PROFESSIONAL LANDING PAGE (SHOWN BEFORE SIGN-IN)
  // ============================================================================
  if (!authUser && !showLogin) {
    return <LandingPage
      themeMode={themeMode}
      onToggleTheme={() => setThemeMode((mode) => mode === 'dark' ? 'light' : 'dark')}
      onSignIn={() => { setShowLogin(true); window.scrollTo(0, 0); }}
    />;
  }

  // ============================================================================
  // 2. LOGIN / ADD ACCOUNT VIEW
  // ============================================================================
  if (!authUser || addingAccount) {
    return (
      <div className="relative">
        <div className="fixed top-4 right-4 z-50">
          <button className="app-theme-toggle" onClick={() => setThemeMode((mode) => mode === 'dark' ? 'light' : 'dark')} aria-label={`Switch to ${themeMode === 'dark' ? 'light' : 'dark'} theme`}>
            {themeMode === 'dark' ? <Sun size={16} /> : <Moon size={16} />} {themeMode === 'dark' ? 'Light' : 'Dark'}
          </button>
        </div>
        <div className="fixed top-4 left-4 z-50">
          <button
            onClick={() => {
              if (addingAccount && authUser) {
                setAddingAccount(false);
              } else {
                setShowLogin(false);
              }
            }}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium bg-white hover:bg-stone-50 border border-stone-200 rounded-xl shadow-sm text-stone-700 cursor-pointer"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            {addingAccount && authUser ? `Back to ${authUser.full_name}` : 'Back to Home'}
          </button>
        </div>
        <LoginPage onAuthSuccess={handleAuthSuccess} />
      </div>
    );
  }

  const otherAccounts = savedAccounts.filter((a) => a.user.email !== authUser.email);
  const sharedSidebar = <AppSidebar onTeams={() => { navigateHome(); setTeamsOpen(true); }} user={authUser} theme={themeMode} onThemeChange={setThemeMode} collapsed={navCollapsed} onToggleCollapsed={() => window.matchMedia('(max-width: 760px)').matches ? setMobileNavOpen((open) => !open) : setNavCollapsed((collapsed) => !collapsed)} mobileOpen={mobileNavOpen} onCloseMobile={() => setMobileNavOpen(false)} location={profileOpen ? 'profile' : dashboardOpen ? 'dashboard' : trustSection ? 'trust' : 'analyst'} trustSection={trustSection} onHome={() => { navigateHome(); }} onHistory={openTrustHistory} onDashboard={openTrustDashboard} onDatasets={openTrustDatasets} onObservability={openTrustMonitor} onTrust={navigateTrust} onProfile={navigateProfile} onLogout={requestLogout} onLogoutAll={requestLogoutAll} onAddAccount={() => setAddingAccount(true)} saveHistory={saveHistory} onSaveHistoryChange={setSaveHistory} accounts={otherAccounts} onSwitchAccount={handleSwitchAccount} status={loading ? 'Analysis in progress' : analysis ? 'Analysis ready' : 'Active'} />;

  if (profileOpen) {
    return <div className="h-screen w-screen overflow-hidden flex bg-[#F6F6F4] text-stone-900 font-sans"><div className="flex-1 flex min-h-0 overflow-hidden">{sharedSidebar}<main className="app-profile-main"><ProfileModal key={authUser.id} user={authUser} onOpenNavigation={() => setMobileNavOpen(true)} onClose={navigateHome} onUpdate={updateCurrentProfile} onDeleted={handleAccountDeleted} /></main></div></div>;
  }

  if (trustSection) {
    return <div className="h-screen w-screen overflow-hidden flex bg-[#F6F6F4] text-stone-900 font-sans"><div className="flex-1 flex min-h-0 overflow-hidden">{sharedSidebar}<TrustAssurancePage section={trustSection} onOpenNavigation={() => setMobileNavOpen(true)} onNavigate={navigateTrust} /></div><AIMonitorModal open={monitorOpen} onClose={() => setMonitorOpen(false)} canManageKillSwitch={authUser.role === 'admin'} />{confirmation && <ConfirmDialog {...confirmation} onClose={() => setConfirmation(null)} />}{toast && <div className="app-toast" role="status" aria-live="polite">{toast}</div>}</div>;
  }

  // ============================================================================
  // 3. EXECUTIVE INTERACTIVE BI STUDIO (MIDNIGHT SLATE, INDIGO & MESH CANVAS)
  // ============================================================================
  if (dashboardOpen && activeDashboard && analysis) {
    const allWidgets: any[] = activeDashboard.widgets || [];
    const slicersList: any[] = (activeDashboard.slicers || []).slice(0, 4);
    const primarySlicer = slicersList[0] || null;

    const filteredWidgets =
      dashboardTab === 'trends'
        ? allWidgets.filter((w) => w.id === 'trend_hero' || w.id === 'metric_distribution')
        : dashboardTab === 'breakdowns'
          ? allWidgets.filter(
              (w) =>
                w.id === 'primary_ranked_bar' ||
                w.id === 'primary_share_donut' ||
                w.id === 'secondary_dim_bar' ||
                w.id === 'pareto_concentration'
            )
          : allWidgets;

    const matrixRows: any[] = activeDashboard.matrix_rows || analysis.verified_table || [];
    const matrixCols = matrixRows.length > 0 ? Object.keys(matrixRows[0]) : [];

    const matrixTotals: Record<string, string | number> = {};
    if (matrixRows.length > 0) {
      matrixCols.forEach((col, idx) => {
        if (idx === 0) {
          matrixTotals[col] = 'Total';
        } else {
          const nums = matrixRows
            .map((r) => r[col])
            .filter((v) => typeof v === 'number' && !Number.isNaN(v));
          matrixTotals[col] = nums.length > 0 ? nums.reduce((acc, n) => acc + n, 0) : '';
        }
      });
    }

    const dateRange = activeDashboard.date_range;
    const effectiveDateFrom = dashDateFrom || dateRange?.selected_min || dateRange?.min || '';
    const effectiveDateTo = dashDateTo || dateRange?.selected_max || dateRange?.max || '';
    const totalDateDays = dateRange ? daysBetween(dateRange.min, dateRange.max) : 0;
    const currentEndOffset =
      dateRange && effectiveDateTo ? daysBetween(dateRange.min, effectiveDateTo) : totalDateDays;

    const hasDateFilter = Boolean(
      dateRange &&
        ((effectiveDateFrom && effectiveDateFrom !== dateRange.min) ||
          (effectiveDateTo && effectiveDateTo !== dateRange.max))
    );
    const hasActiveSlicers = Object.keys(dashFilters).length > 0 || hasDateFilter;

    // Auto-fit KPI grid so 2, 3, 4, or 6 cards always fill 100% width evenly
    const kpiList = (activeDashboard.kpis || []).slice(0, 6);
    const kpiGridCols =
      kpiList.length <= 2
        ? 'grid-cols-1 sm:grid-cols-2'
        : kpiList.length === 3
          ? 'grid-cols-1 sm:grid-cols-3'
          : kpiList.length === 4
            ? 'grid-cols-2 lg:grid-cols-4'
            : 'grid-cols-2 sm:grid-cols-3 xl:grid-cols-6';

    const rowRatioPct =
      activeDashboard.total_rows > 0
        ? Math.min(
            100,
            Math.round(((activeDashboard.row_count ?? 0) / activeDashboard.total_rows) * 100)
          )
        : 100;

    const handleResetAllSlicers = () => {
      setDashChartTypes({});
      applyDashboardUpdate({
        filters: {},
        metric: activeDashboard.available_metrics?.[0]?.column,
        dateFrom: dateRange?.min || '',
        dateTo: dateRange?.max || '',
        granularity: 'M',
      });
    };

    return (
      <div className="h-screen w-screen overflow-hidden flex bg-[#F6F6F4] text-stone-900 font-sans">
        <div className="flex-1 flex min-h-0 overflow-hidden">
        {sharedSidebar}
        {/* RIGHT MAIN SHELL: FROSTED HEADER + SLICERS + GRADIENT CANVAS */}
        <div className="flex-1 flex flex-col min-w-0 overflow-hidden bg-[radial-gradient(ellipse_at_top_right,_rgba(79,70,229,0.08),_transparent_45%),radial-gradient(ellipse_at_bottom_left,_rgba(14,165,233,0.08),_transparent_45%)]">
          {/* FROSTED EXECUTIVE HEADER */}
          <header className="bg-white/85 backdrop-blur-md border-b border-slate-200/80 px-6 py-3 flex flex-wrap items-center justify-between gap-3 shrink-0 z-20">
            <div className="flex items-center gap-3 min-w-0">
              <button className="app-mobile-menu" onClick={() => setMobileNavOpen(true)} aria-label="Open navigation"><Menu size={19} /></button>
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <h1 className="text-base font-bold tracking-tight text-slate-900 truncate">
                    Overall Performance
                  </h1>
                  <span className="hidden sm:inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-semibold bg-indigo-50 text-indigo-700 border border-indigo-100">
                    Live BI
                  </span>
                </div>
                <p className="text-[11px] text-slate-500 truncate mt-0.5">
                  {datasetInfo?.filename || activeDashboard.title}
                </p>
              </div>
              {slicerLoading && (
                <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-indigo-50 text-indigo-700 text-[11px] font-medium">
                  <Loader2 className="w-3 h-3 animate-spin" />
                  Updating visuals...
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {activeDashboard.available_metrics?.length > 0 && (
                <div className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-slate-100/80 border border-slate-200/80">
                  <SlidersHorizontal className="w-3.5 h-3.5 text-indigo-600" />
                  <span className="text-[11px] font-medium text-slate-500">Measure:</span>
                  <select
                    value={dashMetric || activeDashboard.primary_metric || ''}
                    onChange={(e) => applyDashboardUpdate({ metric: e.target.value })}
                    className="text-xs font-semibold text-slate-800 bg-transparent outline-none cursor-pointer"
                  >
                    {activeDashboard.available_metrics.map((m: any) => (
                      <option key={m.column} value={m.column}>
                        {m.label}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              <button
                onClick={() => setDashInsightsOpen((v) => !v)}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium border transition cursor-pointer ${
                  dashInsightsOpen
                    ? 'bg-indigo-50 border-indigo-200 text-indigo-700'
                    : 'bg-white hover:bg-slate-50 border-slate-200 text-slate-700'
                }`}
              >
                <Sparkles className="w-3.5 h-3.5 text-indigo-500" />
                AI Insights
              </button>

              {datasetInfo && <ExportToolbar filename={datasetInfo.filename} analysis={analysis} />}
            </div>
            <nav className="bi-dashboard-view-tabs" aria-label="Dashboard views">
              {([
                { id: 'overview', label: 'Executive Summary', icon: LayoutDashboard },
                { id: 'breakdowns', label: 'Segment Mix', icon: PieChart },
                { id: 'trends', label: 'Trends & Dist.', icon: TrendingUp },
                { id: 'matrix', label: 'Data Matrix', icon: Table2 },
              ] as const).map(({ id, label, icon: Icon }) => <button key={id} className={dashboardTab === id ? 'active' : ''} onClick={() => setDashboardTab(id)}><Icon size={15} /><span>{label}</span></button>)}
              <span className="bi-scope-indicator">Scope <strong>{rowRatioPct}%</strong></span>
              <button className="bi-reset-button" onClick={handleResetAllSlicers}><RotateCcw size={14} /><span>Reset filters</span></button>
            </nav>
          </header>

          {/* COMPACT GLASS SLICER & TIMELINE RIBBON */}
          <div className="bg-white/60 backdrop-blur-sm border-b border-slate-200/70 px-6 py-2.5 shrink-0">
            <div className="grid grid-cols-1 xl:grid-cols-12 gap-2.5 items-center">
              <div className="xl:col-span-8 grid grid-cols-2 sm:grid-cols-4 gap-2">
                {slicersList.length > 0 ? (
                  slicersList.map((slicer: any) => {
                    const isFiltered = Boolean(dashFilters[slicer.column]);
                    return (
                      <div
                        key={slicer.column}
                        className={`rounded-xl px-3 py-1.5 border transition shadow-2xs ${
                          isFiltered
                            ? 'bg-indigo-50/80 border-indigo-300'
                            : 'bg-white/95 border-slate-200/90 hover:border-indigo-300/70'
                        }`}
                      >
                        <label className="block text-[9px] font-bold uppercase tracking-wider text-slate-400 truncate">
                          {slicer.label}
                        </label>
                        <select
                          value={dashFilters[slicer.column] || '__ALL__'}
                          onChange={(e) => {
                            const next = { ...dashFilters };
                            if (e.target.value === '__ALL__') {
                              delete next[slicer.column];
                            } else {
                              next[slicer.column] = e.target.value;
                            }
                            applyDashboardUpdate({ filters: next });
                          }}
                          className="w-full text-xs font-semibold text-slate-800 bg-transparent outline-none cursor-pointer mt-0.5"
                        >
                          <option value="__ALL__">All {slicer.label}</option>
                          {slicer.values.map((val: string) => (
                            <option key={val} value={val}>
                              {val}
                            </option>
                          ))}
                        </select>
                      </div>
                    );
                  })
                ) : (
                  <div className="col-span-4 text-xs text-slate-400 py-1">
                    No categorical slicer columns detected.
                  </div>
                )}
              </div>

              <div className="xl:col-span-4 bg-white/95 border border-slate-200/90 rounded-xl px-3 py-1.5 shadow-2xs">
                <div className="flex items-center justify-between mb-1">
                  <label className="inline-flex items-center gap-1 text-[9px] font-bold uppercase tracking-wider text-slate-400">
                    <Calendar className="w-3 h-3 text-indigo-500" />
                    {dateRange ? dateRange.label : 'Timeline'}
                  </label>
                  {dateRange && (
                    <span className="text-[10px] font-semibold text-indigo-600 tabular-nums">
                      {effectiveDateFrom} â†’ {effectiveDateTo}
                    </span>
                  )}
                </div>

                {dateRange ? (
                  <div className="space-y-1">
                    <div className="flex items-center gap-1.5">
                      <input
                        type="date"
                        value={effectiveDateFrom}
                        min={dateRange.min}
                        max={effectiveDateTo || dateRange.max}
                        onChange={(e) => applyDashboardUpdate({ dateFrom: e.target.value })}
                        className="flex-1 bg-slate-50 border border-slate-200 rounded-lg px-2 py-0.5 text-[11px] font-medium text-slate-700 outline-none focus:border-indigo-500 cursor-pointer"
                      />
                      <span className="text-[10px] text-slate-400">â€“</span>
                      <input
                        type="date"
                        value={effectiveDateTo}
                        min={effectiveDateFrom || dateRange.min}
                        max={dateRange.max}
                        onChange={(e) => applyDashboardUpdate({ dateTo: e.target.value })}
                        className="flex-1 bg-slate-50 border border-slate-200 rounded-lg px-2 py-0.5 text-[11px] font-medium text-slate-700 outline-none focus:border-indigo-500 cursor-pointer"
                      />
                    </div>
                    {totalDateDays > 0 && (
                      <input
                        type="range"
                        min={0}
                        max={totalDateDays}
                        value={Math.max(0, Math.min(totalDateDays, currentEndOffset))}
                        onChange={(e) => {
                          const targetDate = addDays(dateRange.min, Number(e.target.value));
                          setDashDateTo(targetDate);
                        }}
                        onMouseUp={(e) => {
                          const targetDate = addDays(
                            dateRange.min,
                            Number((e.target as HTMLInputElement).value)
                          );
                          applyDashboardUpdate({ dateTo: targetDate });
                        }}
                        onTouchEnd={(e) => {
                          const targetDate = addDays(
                            dateRange.min,
                            Number((e.target as HTMLInputElement).value)
                          );
                          applyDashboardUpdate({ dateTo: targetDate });
                        }}
                        className="w-full h-1 accent-indigo-600 cursor-pointer"
                      />
                    )}
                  </div>
                ) : (
                  <p className="text-[11px] text-slate-400">No date column detected.</p>
                )}
              </div>
            </div>
          </div>

          {/* SCROLLABLE EXECUTIVE CANVAS */}
          <main className="flex-1 overflow-y-auto px-6 py-5 space-y-5">
            {error && (
              <div className="p-3 bg-rose-50 border border-rose-200 text-rose-700 rounded-xl text-xs flex items-center justify-between">
                <span>{error}</span>
                <button onClick={() => setError(null)} className="cursor-pointer">
                  <X className="w-4 h-4" />
                </button>
              </div>
            )}

            {hasActiveSlicers && (
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[11px] font-semibold text-slate-500">Active filters:</span>
                {Object.entries(dashFilters).map(([col, val]) => (
                  <span
                    key={col}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-indigo-50 border border-indigo-200 text-indigo-700 text-xs font-medium shadow-2xs"
                  >
                    {col.replace(/_/g, ' ')}: <strong>{val}</strong>
                    <button
                      onClick={() => {
                        const next = { ...dashFilters };
                        delete next[col];
                        applyDashboardUpdate({ filters: next });
                      }}
                      className="hover:text-slate-900 cursor-pointer"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  </span>
                ))}
                {hasDateFilter && dateRange && (
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-sky-50 border border-sky-200 text-sky-700 text-xs font-medium shadow-2xs">
                    Date:{' '}
                    <strong>
                      {effectiveDateFrom} â†’ {effectiveDateTo}
                    </strong>
                    <button
                      onClick={() =>
                        applyDashboardUpdate({ dateFrom: dateRange.min, dateTo: dateRange.max })
                      }
                      className="hover:text-slate-900 cursor-pointer"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  </span>
                )}
              </div>
            )}

            {dashInsightsOpen && (
              <section className="bg-white/95 backdrop-blur-sm border border-indigo-100 rounded-2xl p-4 shadow-[0_4px_20px_-6px_rgba(79,70,229,0.12)] space-y-2.5">
                <div className="flex items-center justify-between">
                  <h3 className="ai-executive-title flex items-center gap-2">
                    <Sparkles className="w-3.5 h-3.5" />
                    AI Executive Summary
                  </h3>
                  <button
                    onClick={() => setDashInsightsOpen(false)}
                    className="text-slate-400 hover:text-slate-700 cursor-pointer"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>
                <ExecutiveSummary text={analysis.narrative.executive_summary} formatted={analysis.narrative.formatted_summary} />
                <div className="grid md:grid-cols-2 gap-3 pt-1">
                  <ul className="space-y-1 text-xs text-slate-700">
                    {analysis.narrative.key_insights.map((ins, i) => (
                      <li key={i} className="flex gap-1.5">
                        <CheckCircle2 className="w-3.5 h-3.5 text-indigo-600 shrink-0 mt-0.5" />
                        <span>{ins}</span>
                      </li>
                    ))}
                  </ul>
                  <ol className="space-y-1 text-xs text-slate-700 list-decimal pl-4">
                    {analysis.narrative.recommendations.map((rec, i) => (
                      <li key={i}>{rec}</li>
                    ))}
                  </ol>
                </div>
              </section>
            )}

            {/* AUTO-FITTING EXECUTIVE KPI CARDS */}
            {kpiList.length > 0 && (
              <section className={`grid ${kpiGridCols} gap-4`}>
                {kpiList.map((kpi: any, idx: number) => {
                  const theme = KPI_THEMES[idx % KPI_THEMES.length];
                  return (
                    <div
                      key={idx}
                      className="relative bg-white/95 backdrop-blur-sm border border-slate-200/80 rounded-2xl overflow-hidden shadow-[0_2px_12px_-4px_rgba(15,23,42,0.06)] hover:shadow-[0_8px_24px_-6px_rgba(15,23,42,0.1)] transition"
                    >
                      <div className={`h-1 w-full bg-gradient-to-r ${theme.bar}`} />
                      <div className="p-4 flex items-start justify-between gap-3">
                        <div className="min-w-0">
                          <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 truncate">
                            {kpi.label}
                          </p>
                          <p className="text-2xl font-bold tracking-tight text-slate-900 truncate mt-1 tabular-nums">
                            {kpi.value}
                          </p>
                          {kpi.subtext && (
                            <span
                              className={`inline-block mt-2 text-[10px] font-semibold px-2 py-0.5 rounded-full border ${theme.badge}`}
                            >
                              {kpi.subtext}
                            </span>
                          )}
                        </div>
                        <div
                          className={`w-9 h-9 rounded-xl flex items-center justify-center shrink-0 ${theme.icon}`}
                        >
                          {idx === 0 ? (
                            <TrendingUp className="w-4 h-4" />
                          ) : idx === 1 ? (
                            <Activity className="w-4 h-4" />
                          ) : (
                            <Layers className="w-4 h-4" />
                          )}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </section>
            )}

            {dashboardTab === 'matrix' ? (
              <section className="bg-white/95 backdrop-blur-sm border border-slate-200/80 rounded-2xl p-5 shadow-[0_2px_12px_-4px_rgba(15,23,42,0.06)] space-y-3">
                <div className="flex items-center justify-between">
                  <div>
                    <h3 className="text-sm font-bold text-slate-900">
                      Aggregated Segment Performance Matrix
                    </h3>
                    <p className="text-[11px] text-slate-500">
                      Live rollup reflecting all active slicers and timeline filters
                    </p>
                  </div>
                  <span className="text-xs font-semibold text-indigo-600 bg-indigo-50 px-2.5 py-1 rounded-full">
                    {matrixRows.length} rows
                  </span>
                </div>
                <div className="overflow-x-auto border border-slate-200 rounded-xl">
                  {matrixRows.length === 0 ? (
                    <p className="p-6 text-xs text-slate-500 text-center">
                      No aggregated matrix rows available for this slice.
                    </p>
                  ) : (
                    <table className="w-full text-left text-xs border-collapse">
                      <thead>
                        <tr className="bg-[#0F172A] text-slate-100">
                          {matrixCols.map((col) => (
                            <th key={col} className="py-2.5 px-3.5 font-semibold whitespace-nowrap">
                              {col.replace(/_/g, ' ')}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {matrixRows.slice(0, 50).map((row, rIdx) => (
                          <tr
                            key={rIdx}
                            className="border-b border-slate-100 even:bg-slate-50/70 hover:bg-indigo-50/40 transition"
                          >
                            {matrixCols.map((col, cIdx) => {
                              const val = row[col];
                              const isNeg = typeof val === 'number' && val < 0;
                              const isPct =
                                col.toLowerCase().includes('pct') ||
                                col.toLowerCase().includes('margin');
                              return (
                                <td
                                  key={cIdx}
                                  className={`py-2 px-3.5 whitespace-nowrap tabular-nums ${
                                    isPct
                                      ? isNeg
                                        ? 'text-rose-600 font-semibold'
                                        : 'text-emerald-700 font-semibold'
                                      : 'text-slate-700'
                                  }`}
                                >
                                  {typeof val === 'number'
                                    ? `${val.toLocaleString(undefined, { maximumFractionDigits: 2 })}${isPct ? '%' : ''}`
                                    : String(val ?? '')}
                                </td>
                              );
                            })}
                          </tr>
                        ))}
                      </tbody>
                      {matrixRows.length > 0 && (
                        <tfoot>
                          <tr className="bg-slate-100/90 border-t-2 border-slate-300 font-bold text-slate-900">
                            {matrixCols.map((col, cIdx) => {
                              const val = matrixTotals[col];
                              return (
                                <td
                                  key={cIdx}
                                  className="py-2.5 px-3.5 whitespace-nowrap tabular-nums"
                                >
                                  {typeof val === 'number'
                                    ? val.toLocaleString(undefined, { maximumFractionDigits: 2 })
                                    : String(val ?? '')}
                                </td>
                              );
                            })}
                          </tr>
                        </tfoot>
                      )}
                    </table>
                  )}
                </div>
              </section>
            ) : (
              <>
                {/* ELEVATED INTERACTIVE CHART GRID */}
                <section className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                  {filteredWidgets.map((widget: any, idx: number) => {
                    const isFull = widget.span === 'full' || filteredWidgets.length === 1;
                    const widgetKey = widget.id || String(idx);
                    const overrideType = dashChartTypes[widgetKey];
                    const canSwitchType =
                      widget.id !== 'pareto_concentration' && widget.id !== 'metric_distribution';
                    const renderedData = enhanceBiTraces(widget.chart?.data || [], overrideType);

                    return (
                      <div
                        key={widgetKey}
                        className={`bg-white/95 backdrop-blur-sm border border-slate-200/80 rounded-2xl p-5 shadow-[0_2px_12px_-4px_rgba(15,23,42,0.06)] hover:shadow-[0_8px_24px_-6px_rgba(15,23,42,0.1)] transition flex flex-col justify-between ${
                          isFull ? 'lg:col-span-2' : ''
                        }`}
                      >
                        <div>
                          <div className="flex items-start justify-between gap-2 mb-3">
                            <div>
                              <p className="text-sm font-bold text-slate-900 tracking-tight">
                                {widget.title}
                              </p>
                              {widget.subtitle && (
                                <p className="text-[11px] text-slate-500 mt-0.5">
                                  {widget.subtitle}
                                </p>
                              )}
                            </div>
                            {canSwitchType && (
                              <div className="flex items-center gap-0.5 bg-slate-100/90 p-0.5 rounded-lg border border-slate-200/70 shrink-0">
                                {(['bar', 'line', 'pie'] as const).map((t) => (
                                  <button
                                    key={t}
                                    onClick={() =>
                                      setDashChartTypes((prev) => ({ ...prev, [widgetKey]: t }))
                                    }
                                    className={`px-2.5 py-1 rounded-md text-[10px] font-semibold capitalize transition cursor-pointer ${
                                      overrideType === t
                                        ? 'bg-white text-indigo-600 shadow-2xs'
                                        : 'text-slate-500 hover:text-slate-900'
                                    }`}
                                  >
                                    {t === 'pie' ? 'Donut' : t}
                                  </button>
                                ))}
                              </div>
                            )}
                          </div>

                          <Plot
                            data={renderedData}
                            layout={{
                              ...(widget.chart?.layout || {}),
                              autosize: true,
                              paper_bgcolor: 'rgba(0,0,0,0)',
                              plot_bgcolor: 'rgba(0,0,0,0)',
                              hovermode: 'closest',
                              hoverlabel: {
                                bgcolor: '#0F172A',
                                bordercolor: '#0F172A',
                                font: { color: '#ffffff', size: 11 },
                              },
                              font: {
                                color: themeMode === 'dark' ? '#cbd5e1' : '#475569',
                                family: 'Inter, system-ui, sans-serif',
                                size: 11,
                              },
                              xaxis: {
                                ...(widget.chart?.layout?.xaxis || {}),
                                showgrid: false,
                                zeroline: false,
                                linecolor: themeMode === 'dark' ? '#334155' : '#E2E8F0',
                                tickfont: { color: themeMode === 'dark' ? '#94a3b8' : '#64748B', size: 11 },
                              },
                              yaxis: {
                                ...(widget.chart?.layout?.yaxis || {}),
                                gridcolor: themeMode === 'dark' ? '#334155' : '#E2E8F0',
                                griddash: 'dot',
                                zeroline: false,
                                tickfont: { color: themeMode === 'dark' ? '#94a3b8' : '#64748B', size: 11 },
                              },
                              bargap: 0.42,
                              colorway: BI_PLOTLY_COLORWAY,
                              margin: { t: 22, l: 52, r: 24, b: 44 },
                            }}
                            useResizeHandler
                            style={{ width: '100%', height: isFull ? '320px' : '285px' }}
                            config={{
                              responsive: true,
                              displaylogo: false,
                              displayModeBar: 'hover',
                              modeBarButtonsToRemove: ['lasso2d', 'select2d'],
                            }}
                            onClick={(evt: any) => {
                              const pt = evt?.points?.[0];
                              const clickedLabel = pt?.label || pt?.x;
                              if (
                                typeof clickedLabel === 'string' &&
                                clickedLabel.length > 0 &&
                                widget.dimension &&
                                widget.id !== 'trend_hero' &&
                                widget.id !== 'metric_distribution'
                              ) {
                                const next = { ...dashFilters };
                                if (next[widget.dimension] === clickedLabel) {
                                  delete next[widget.dimension];
                                } else {
                                  next[widget.dimension] = clickedLabel;
                                }
                                applyDashboardUpdate({ filters: next });
                              }
                            }}
                          />
                        </div>

                        {widget.id === 'primary_share_donut' && primarySlicer && (
                          <div className="mt-3 pt-2.5 border-t border-slate-100 flex items-center justify-between gap-2">
                            <span className="text-[11px] font-medium text-slate-500">
                              Quick filter by {primarySlicer.label}:
                            </span>
                            <select
                              value={dashFilters[primarySlicer.column] || '__ALL__'}
                              onChange={(e) => {
                                const next = { ...dashFilters };
                                if (e.target.value === '__ALL__') {
                                  delete next[primarySlicer.column];
                                } else {
                                  next[primarySlicer.column] = e.target.value;
                                }
                                applyDashboardUpdate({ filters: next });
                              }}
                              className="text-xs font-semibold text-indigo-700 bg-indigo-50/70 border border-indigo-200 rounded-lg px-2.5 py-1 outline-none cursor-pointer"
                            >
                              <option value="__ALL__">All {primarySlicer.label}</option>
                              {primarySlicer.values.map((v: string) => (
                                <option key={v} value={v}>
                                  {v}
                                </option>
                              ))}
                            </select>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </section>

                {/* BOTTOM SUMMARY ROW: PERIOD SWITCHER + PERFORMANCE MATRIX */}
                {dashboardTab === 'overview' && (
                  <section className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-stretch">
                    <div className="lg:col-span-3 bg-white/95 backdrop-blur-sm border border-slate-200/80 rounded-2xl p-4 shadow-[0_2px_12px_-4px_rgba(15,23,42,0.06)] flex flex-col justify-center gap-2.5">
                      <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400 text-center mb-1">
                        Period Granularity
                      </p>
                      {(
                        [
                          { id: 'Y', label: 'Year-over-Year (YoY)' },
                          { id: 'Q', label: 'Quarter-over-Quarter (QoQ)' },
                          { id: 'M', label: 'Month-over-Month (MoM)' },
                        ] as const
                      ).map((item) => (
                        <button
                          key={item.id}
                          onClick={() => applyDashboardUpdate({ granularity: item.id })}
                          className={`w-full py-2.5 px-3.5 rounded-xl text-xs font-semibold border transition cursor-pointer ${
                            dashGranularity === item.id
                              ? 'bg-gradient-to-r from-indigo-600 to-blue-600 text-white border-transparent shadow-xs'
                              : 'bg-slate-50/80 text-slate-700 border-slate-200 hover:border-indigo-300 hover:bg-indigo-50/50'
                          }`}
                        >
                          {item.label}
                        </button>
                      ))}
                    </div>

                    <div className="lg:col-span-9 bg-white/95 backdrop-blur-sm border border-slate-200/80 rounded-2xl p-4 shadow-[0_2px_12px_-4px_rgba(15,23,42,0.06)] flex flex-col justify-between">
                      <div className="flex items-center justify-between mb-2.5">
                        <div>
                          <h3 className="text-sm font-bold text-slate-900">
                            Segment Performance Breakdown
                          </h3>
                          <p className="text-[11px] text-slate-500">
                            Live aggregated metrics reflecting active slicers and date range
                          </p>
                        </div>
                        <button
                          onClick={() => setDashboardTab('matrix')}
                          className="text-xs font-semibold text-indigo-600 hover:text-indigo-800 cursor-pointer"
                        >
                          Expand table â†’
                        </button>
                      </div>

                      <div className="overflow-x-auto max-h-56 border border-slate-200 rounded-xl">
                        {matrixRows.length === 0 ? (
                          <p className="p-4 text-xs text-slate-500 text-center">
                            No breakdown rows available for this slice.
                          </p>
                        ) : (
                          <table className="w-full text-left text-xs border-collapse">
                            <thead className="sticky top-0 z-10">
                              <tr className="bg-[#0F172A] text-slate-100">
                                {matrixCols.map((col) => (
                                  <th
                                    key={col}
                                    className="py-2 px-3 font-semibold whitespace-nowrap"
                                  >
                                    {col.replace(/_/g, ' ')}
                                  </th>
                                ))}
                              </tr>
                            </thead>
                            <tbody>
                              {matrixRows.slice(0, 8).map((row, rIdx) => (
                                <tr
                                  key={rIdx}
                                  className="border-b border-slate-100 even:bg-slate-50/70 hover:bg-indigo-50/40"
                                >
                                  {matrixCols.map((col, cIdx) => {
                                    const val = row[col];
                                    const isNeg = typeof val === 'number' && val < 0;
                                    const isPct =
                                      col.toLowerCase().includes('pct') ||
                                      col.toLowerCase().includes('margin');
                                    return (
                                      <td
                                        key={cIdx}
                                        className={`py-1.5 px-3 whitespace-nowrap tabular-nums ${
                                          isPct
                                            ? isNeg
                                              ? 'text-rose-600 font-semibold'
                                              : 'text-emerald-700 font-semibold'
                                            : 'text-slate-700'
                                        }`}
                                      >
                                        {typeof val === 'number'
                                          ? `${val.toLocaleString(undefined, { maximumFractionDigits: 2 })}${isPct ? '%' : ''}`
                                          : String(val ?? '')}
                                      </td>
                                    );
                                  })}
                                </tr>
                              ))}
                            </tbody>
                            <tfoot className="sticky bottom-0">
                              <tr className="bg-slate-100 border-t border-slate-300 font-bold text-slate-900">
                                {matrixCols.map((col, cIdx) => {
                                  const val = matrixTotals[col];
                                  return (
                                    <td
                                      key={cIdx}
                                      className="py-2 px-3 whitespace-nowrap tabular-nums"
                                    >
                                      {typeof val === 'number'
                                        ? val.toLocaleString(undefined, {
                                            maximumFractionDigits: 2,
                                          })
                                        : String(val ?? '')}
                                    </td>
                                  );
                                })}
                              </tr>
                            </tfoot>
                          </table>
                        )}
                      </div>
                    </div>
                  </section>
                )}
              </>
            )}
          </main>
        </div>
        </div>

        <AIMonitorModal open={monitorOpen} onClose={() => setMonitorOpen(false)} canManageKillSwitch={authUser?.role === 'admin'} />
        {confirmation && <ConfirmDialog {...confirmation} onClose={() => setConfirmation(null)} />}
        {toast && <div className="app-toast" role="status" aria-live="polite">{toast}</div>}
      </div>
    );
  }

  // ============================================================================
  // 4. NORMAL CHAT & ANALYSIS WORKSPACE
  // ============================================================================
  return (
      <div className="h-screen w-screen overflow-hidden flex bg-[#F6F6F4] text-stone-900 font-sans">
      {teamsOpen && <TeamWorkspaces key={authUser.id} datasets={datasets} traceId={analysis?.trace_id}
        onClose={() => setTeamsOpen(false)} onUpdated={() => { void refreshDatasets(); }} />}
      {/* MAIN 3-COLUMN BODY */}
      <div className="flex-1 flex min-h-0 overflow-hidden">
        {sharedSidebar}
        {/* LEFT SIDEBAR */}
        <aside
          className={`${
            leftSidebarOpen ? 'w-64' : 'w-14'
          } ai-history-sidebar ${leftSidebarOpen ? 'ai-sidebar-expanded' : ''} bg-white border-r border-stone-200 flex flex-col justify-between shrink-0 transition-all duration-200 relative`}
        >
          {leftSidebarOpen ? (
            <>
              <div className="p-3.5 flex flex-col min-h-0 flex-1">
                <div className="flex items-center gap-1.5">
                  <button
                    onClick={handleNewAnalysis}
                    disabled={loading || historyLoading}
                    className="flex-1 flex items-center justify-center gap-2 bg-[#0F766E] hover:bg-[#115E59] text-white text-sm font-medium py-2.5 px-3 rounded-lg transition shadow-xs cursor-pointer"
                  >
                    <Plus className="w-4 h-4" />
                    New chat
                  </button>
                  <button
                    onClick={() => setLeftSidebarOpen(false)}
                    title="Collapse chat history"
                    className="p-2.5 rounded-lg border border-stone-200 bg-stone-50 hover:bg-stone-100 text-stone-600 transition cursor-pointer shrink-0"
                  >
                    <ChevronLeft className="w-4 h-4" />
                  </button>
                </div>

                <div className="mt-5 flex-1 overflow-y-auto space-y-5 pr-1">
                  <div>
                    <div className="flex items-center justify-between px-2 mb-2">
                      <p className="text-[11px] font-semibold tracking-wider text-stone-400 uppercase">
                        Chat History ({chats.size})
                      </p>
                      {sessionRuns.length > 0 && <button type="button" disabled={loading || historyLoading} onClick={requestClearHistory} className="history-clear-button" title="Clear all conversation history">Clear all</button>}
                    </div>
                    {sessionRuns.length === 0 ? (
                      <p className="text-xs text-stone-400 px-2">{historyLoading ? 'Loading your historyâ€¦' : 'No conversations yet.'}</p>
                    ) : (
                      <ul className="space-y-1">
                        {[...chats.values()].map((turns) => {
                          const first = turns[0];
                          const latest = turns[turns.length - 1];
                          const isActive = latest.threadId === activeChatId && !selectedArchive;
                          return (
                            <li key={latest.threadId} className="history-run group">
                              <button
                                disabled={loading || historyLoading}
                                aria-current={isActive ? 'true' : undefined}
                                onClick={() => {
                                  selectChat(latest.threadId);
                                  setSelectedArchive(null);
                                  setStepsExpanded(false);
                                  setError(null);
                                  setQuestion('');
                                  setDashboardOpen(false);
                                  const source = latest.response.dataset_id;
                                  if (source && datasetInfo?.dataset_id !== source) {
                                    setDatasetInfo(null);
                                    void handleSelectDataset(source);
                                  }
                                  if (window.matchMedia('(max-width: 760px)').matches) setLeftSidebarOpen(false);
                                }}
                                className={`w-full text-left px-2.5 py-2 pr-9 rounded-lg transition cursor-pointer ${
                                  isActive
                                    ? 'bg-[#E6F2F0] text-stone-900'
                                    : 'hover:bg-stone-100 text-stone-700'
                                }`}
                              >
                                <p className="text-xs font-medium truncate" title={first.question}>{first.question}</p>
                                <p className="mt-1 text-[11px] text-stone-500">{turns.length} {turns.length === 1 ? 'question' : 'questions'}</p>
                              </button>
                              <button type="button" className="history-delete-button" aria-label={`Delete conversation: ${first.question}`} title="Delete conversation" disabled={loading || historyLoading} onClick={() => requestDeleteConversation(first)}><Trash2 size={14} /></button>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </div>

                  {archivedHistory.length > 0 && (
                    <div>
                      <p className="text-[11px] font-semibold tracking-wider text-stone-400 uppercase px-2 mb-2">
                        Saved Sessions
                      </p>
                      <ul className="space-y-1">
                        {archivedHistory.slice(0, 10).map((item, idx) => {
                          const isSelected = selectedArchive === item;
                          return (
                            <li key={idx}>
                              <button
                                disabled={loading}
                                onClick={() => {
                                  setSelectedArchive(item);
                                  setDashboardOpen(false);
                                }}
                                className={`w-full text-left px-2.5 py-2 rounded-lg transition cursor-pointer ${
                                  isSelected
                                    ? 'bg-[#E6F2F0] text-stone-900'
                                    : 'hover:bg-stone-50 text-stone-700'
                                }`}
                              >
                                <p className="text-xs font-medium truncate">{item.filename}</p>
                                <div className="flex items-center gap-1.5 mt-0.5">
                                  <span className="w-1.5 h-1.5 rounded-full bg-[#0F766E]" />
                                  <span className="text-[11px] text-stone-500">
                                    {item.summary_profile?.row_count?.toLocaleString?.() || 0} rows
                                  </span>
                                </div>
                              </button>
                            </li>
                          );
                        })}
                      </ul>
                    </div>
                  )}
                </div>
              </div>

            </>
          ) : (
            <div className="flex flex-col items-center justify-between h-full py-3.5">
              <div className="flex flex-col items-center gap-2.5">
                <button
                  onClick={() => setLeftSidebarOpen(true)}
                  title="Expand chat history"
                  className="p-2 rounded-lg border border-stone-200 bg-stone-50 hover:bg-[#E6F2F0] text-stone-600 hover:text-[#0F766E] transition cursor-pointer"
                >
                  <ChevronRight className="w-4 h-4" />
                </button>
                <button
                  onClick={handleNewAnalysis}
                  title="New chat"
                  aria-label="New chat"
                  disabled={loading || historyLoading}
                  className="p-2 rounded-lg bg-[#0F766E] hover:bg-[#115E59] text-white transition cursor-pointer"
                >
                  <Plus className="w-4 h-4" />
                </button>
                <button
                  onClick={() => setLeftSidebarOpen(true)}
                  title={`Chat History (${chats.size})`}
                  className="p-2 rounded-lg hover:bg-stone-100 text-stone-500 transition cursor-pointer"
                >
                  <History className="w-4 h-4" />
                </button>
              </div>
            </div>
          )}
        </aside>

        {/* CENTER WORKSPACE */}
        <main className="ai-analyst-workspace flex-1 flex flex-col min-w-0">
          <header className="ai-workspace-header">
            <button className="app-mobile-menu" onClick={() => setMobileNavOpen(true)} aria-label="Open navigation"><Menu size={18} /></button>
            <div className="min-w-0 flex-1">
              <span className="ai-workspace-eyebrow">Workspace / Analysis</span>
              <h1>AI Business Analyst</h1>
              <p>{datasetInfo
                ? `Working with ${datasetInfo.filename}${datasetInfo.version != null ? ` · Version ${datasetInfo.version}` : ''}`
                : 'Upload a CSV or Excel dataset to begin an analysis.'}</p>
            </div>
          </header>
          <div ref={chatCanvasRef} className={`flex-1 overflow-y-auto ai-workspace-canvas${showChatWelcome ? ' ai-workspace-canvas--welcome' : ''}`}>
            <div className="ai-workspace-content">
            {(selectedArchive || analysis?.active_focus) && <div className="ai-current-context flex items-center gap-3 min-w-0">
              {selectedArchive && <h2 className="text-sm font-semibold text-stone-900 ai-current-question">
                {`Archived Session · ${selectedArchive.filename}`}
              </h2>}
              {analysis?.active_focus && (
                <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-[#E6F2F0] text-[#0F766E] text-xs font-medium shrink-0">
                  <Filter className="w-3 h-3" />
                  {analysis.active_focus}
                  <button
                    onClick={() => handleAsk('Reset focus and analyze the entire dataset')}
                    className="hover:text-stone-900 cursor-pointer"
                    title="Clear focus"
                  >
                    <X className="w-3 h-3" />
                  </button>
                </span>
              )}
            </div>}

            {!showChatWelcome && (datasetInfo || !rightSidebarOpen) && <div className="ai-context-actions flex items-center gap-2">
              {datasetInfo && (
                <span className="text-xs text-stone-600 bg-[#F5F5F3] border border-stone-200 px-3 py-1 rounded-full truncate max-w-xs">
                  {datasetInfo.filename}
                </span>
              )}
              {!rightSidebarOpen && (
                <button
                  onClick={() => setRightSidebarOpen(true)}
                  title="Expand Data panel"
                  className="inline-flex items-center gap-1 text-xs font-medium px-2.5 py-1 rounded-lg border border-stone-200 bg-stone-50 hover:bg-[#E6F2F0] text-stone-700 hover:text-[#0F766E] transition cursor-pointer"
                >
                  <ChevronLeft className="w-3.5 h-3.5" />
                  Data ({datasets.length})
                </button>
              )}
            </div>}
              {error && (
                <div className="p-3.5 bg-red-50 border border-red-200 text-red-700 rounded-xl text-xs flex items-center justify-between">
                  <span>{error}</span>
                  <button onClick={() => setError(null)} className="text-red-500 hover:text-red-700">
                    <X className="w-4 h-4" />
                  </button>
                </div>
              )}

              {selectedArchive && !analysis && !loading && (
                <div className="bg-white border border-stone-200 rounded-2xl p-6 space-y-4 shadow-2xs">
                  <div className="flex items-center justify-between">
                    <div>
                      <p className="text-[11px] font-semibold uppercase tracking-wider text-stone-400">
                        Archived Session Snapshot
                      </p>
                      <h3 className="text-base font-semibold text-stone-900 mt-0.5">
                        {selectedArchive.filename}
                      </h3>
                    </div>
                    <button
                      onClick={() => setSelectedArchive(null)}
                      className="text-xs text-[#0F766E] hover:underline cursor-pointer"
                    >
                      Back to chat
                    </button>
                  </div>
                  <div className="grid sm:grid-cols-3 gap-3 text-xs">
                    <div className="bg-[#FAFAF9] border border-stone-200 rounded-xl p-3">
                      <p className="text-stone-400">Rows</p>
                      <p className="text-base font-semibold text-stone-900 mt-0.5">
                        {selectedArchive.summary_profile?.row_count?.toLocaleString?.() ?? 'N/A'}
                      </p>
                    </div>
                    <div className="bg-[#FAFAF9] border border-stone-200 rounded-xl p-3">
                      <p className="text-stone-400">Columns</p>
                      <p className="text-base font-semibold text-stone-900 mt-0.5">
                        {selectedArchive.summary_profile?.column_count ?? 'N/A'}
                      </p>
                    </div>
                    <div className="bg-[#FAFAF9] border border-stone-200 rounded-xl p-3">
                      <p className="text-stone-400">Archived On</p>
                      <p className="text-sm font-semibold text-stone-900 mt-0.5">
                        {selectedArchive.created_at
                          ? new Date(selectedArchive.created_at).toLocaleString()
                          : 'Saved'}
                      </p>
                    </div>
                  </div>
                  <p className="text-xs text-stone-500">
                    This is a saved session summary. Select its dataset version in the Data panel to run new queries.
                  </p>
                </div>
              )}

              {showChatWelcome && (
                <section className="ai-chat-welcome" aria-labelledby="chat-welcome-heading">
                  <div className="ai-chat-welcome-heading">
                    <h2 id="chat-welcome-heading">What should we explore in your data?</h2>
                    <p>{datasetInfo ? 'Ask about performance, patterns, or your next business decision.' : 'Add a CSV or Excel file to start exploring your data.'}</p>
                  </div>
                  {chatComposer}
                  <div className="ai-chat-starters" aria-label="Suggested questions">
                    {SUGGESTED_TASKS.map(({ label, prompt, icon: Icon }) => (
                      <button type="button" key={label} onClick={() => { setQuestion(prompt); composerRef.current?.focus(); }}>
                        <Icon size={15} aria-hidden="true" />
                        {label}
                      </button>
                    ))}
                  </div>
                </section>
              )}

              {!selectedArchive && chatRuns.map((run) => (
                <article className="ai-chat-turn" key={run.id} ref={!pendingQuestion && run.id === latestRun?.id ? newestQuestionRef : undefined}>
                  <div className="ai-chat-question">
                    <div className="ai-chat-message-meta">
                      <span>You</span>
                      {run.timestamp && <time dateTime={run.timestamp}>{new Date(run.timestamp).toLocaleString()}</time>}
                    </div>
                    <p>{run.question}</p>
                  </div>
                  {run.id !== activeRun?.id && (
                    <section className="ai-chat-preview">
                      <div className="ai-chat-reply-label">
                        <span>Business Analyst</span>
                        {run.status !== 'Completed' && <span className="ai-chat-status">{run.status}</span>}
                      </div>
                      <BusinessNarrative narrative={run.response.narrative} />
                      <div className="ai-chat-turn-actions">
                        <button type="button" onClick={() => { setActiveRunId(run.id); setStepsExpanded(false); }}>View analysis</button>
                        {run.response.dashboard?.enabled && <button type="button" onClick={() => openTurnDashboard(run)}>Open dashboard</button>}
                      </div>
                    </section>
                  )}
                  {run.id === activeRun?.id && analysis && (
                <div className="space-y-5">
                  {analysis.kpis && analysis.kpis.length > 0 && (
                    <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3">
                      {analysis.kpis.slice(0, 4).map((kpi, idx) => (
                        <div
                          key={idx}
                          className="bg-white border border-stone-200 rounded-xl p-4 shadow-2xs"
                        >
                          <p className="text-[11px] font-medium text-stone-500 truncate">
                            {kpi.label}
                          </p>
                          <p className="text-xl font-semibold text-stone-900 mt-1 truncate">
                            {kpi.value}
                          </p>
                          {kpi.subtext && (
                            <p className="text-[11px] text-[#0F766E] mt-0.5">{kpi.subtext}</p>
                          )}
                        </div>
                      ))}
                    </div>
                  )}

                  <section className="bg-white border border-stone-200 rounded-2xl p-6 space-y-5 shadow-2xs">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div className="flex items-center flex-wrap gap-2">
                        <h3 className="ai-executive-title">Executive Summary</h3>
                        {run.status !== 'Completed' && <span className="ai-chat-status">{run.status}</span>}
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        {analysis.dashboard?.enabled && <button type="button" className="ai-chat-action" onClick={() => openTurnDashboard(run)}>Open dashboard</button>}
                        <ExportToolbar filename={analysis.dataset_name || datasets.find((item) => item.dataset_id === analysis.dataset_id)?.filename || 'Analysis'} analysis={analysis} />
                      </div>
                    </div>

                    <AnalysisEvidence key={run.id} analysis={analysis}>
                      {(linkEvidence) => <BusinessNarrative narrative={analysis.narrative} linkEvidence={linkEvidence} />}
                    </AnalysisEvidence>

                    {analysis.narrative.follow_up_questions?.length > 0 && (
                      <div className="pt-4 border-t border-stone-100">
                        <p className="text-[11px] font-medium text-stone-400 mb-2">
                          Suggested follow-up tasks
                        </p>
                        <div className="flex flex-wrap gap-2">
                          {analysis.narrative.follow_up_questions.map((fq, idx) => (
                            <button
                              key={idx}
                              onClick={() => handleAsk(fq)}
                              className="text-xs px-3 py-1.5 bg-[#F6F6F4] hover:bg-[#E6F2F0] border border-stone-200 hover:border-[#0F766E]/40 rounded-full text-stone-700 transition cursor-pointer"
                            >
                              {fq}
                            </button>
                          ))}
                        </div>
                      </div>
                    )}
                  </section>

                  {analysis.ml_forecast?.success && (
                    <ForecastDecisions forecast={analysis.ml_forecast} dark={themeMode === 'dark'} />
                  )}

                  {analysis.charts.length > 0 && (
                    <section className="grid md:grid-cols-2 gap-4">
                      {analysis.charts.map((chart, idx) => {
                        const isFull = chart.span === 'full' || analysis.charts.length === 1;
                        return (
                          <div
                            key={idx}
                            className={`bg-white border border-stone-200 rounded-2xl p-5 shadow-2xs ${
                              isFull ? 'md:col-span-2' : ''
                            }`}
                          >
                            <div className="mb-3 px-1">
                              {chart.title && (
                                <p className="text-sm font-semibold text-stone-900">
                                  {chart.title}
                                </p>
                              )}
                              {chart.subtitle && (
                                <p className="text-[11px] text-stone-500 mt-0.5">
                                  {chart.subtitle}
                                </p>
                              )}
                            </div>
                            <Plot
                              data={enhanceBiTraces(chart.data)}
                              layout={{
                                ...chart.layout,
                                autosize: true,
                                paper_bgcolor: themeMode === 'dark' ? '#151d30' : '#ffffff',
                                plot_bgcolor: themeMode === 'dark' ? '#151d30' : '#ffffff',
                                hoverlabel: {
                                  bgcolor: '#0F172A',
                                  bordercolor: '#0F172A',
                                  font: { color: '#ffffff', size: 11 },
                                },
                                font: {
                                  color: themeMode === 'dark' ? '#cbd5e1' : '#475569',
                                  family: 'Inter, system-ui, sans-serif',
                                  size: 11,
                                },
                                xaxis: {
                                  ...(chart.layout?.xaxis || {}),
                                  showgrid: false,
                                  zeroline: false,
                                },
                                yaxis: {
                                  ...(chart.layout?.yaxis || {}),
                                  gridcolor: themeMode === 'dark' ? '#334155' : '#F1F5F9',
                                  zeroline: false,
                                },
                                colorway: BI_PLOTLY_COLORWAY,
                                margin: {
                                  t: 24,
                                  l: chart.layout?.margin?.l ?? 56,
                                  r: chart.layout?.margin?.r ?? 28,
                                  b: chart.layout?.margin?.b ?? 54,
                                },
                              }}
                              useResizeHandler
                              style={{ width: '100%', height: isFull ? '360px' : '310px' }}
                              config={{
                                responsive: true,
                                displaylogo: false,
                                displayModeBar: 'hover',
                                modeBarButtonsToRemove: ['lasso2d', 'select2d'],
                              }}
                              onClick={(evt: any) => {
                                const pt = evt?.points?.[0];
                                const clickedLabel = pt?.label || pt?.y || pt?.x;
                                if (
                                  typeof clickedLabel === 'string' &&
                                  clickedLabel.length > 0 &&
                                  analysis.intent_mode !== 'forecast_ml'
                                ) {
                                  handleAsk(
                                    `Focus only on ${clickedLabel} and break down key metrics`
                                  );
                                }
                              }}
                            />
                          </div>
                        );
                      })}
                    </section>
                  )}

                  {/* COLLAPSIBLE "HOW I ARRIVED AT THIS ANSWER" DRAWER */}
                  <section className="bg-white border border-stone-200 rounded-2xl overflow-hidden shadow-2xs">
                    <button
                      onClick={() => setStepsExpanded((v) => !v)}
                      className="w-full px-5 py-3.5 flex items-center justify-between text-xs font-medium text-stone-700 hover:bg-stone-50 transition cursor-pointer"
                    >
                      <div className="flex items-center gap-2">
                        {stepsExpanded ? (
                          <ChevronDown className="w-4 h-4 text-[#0F766E]" />
                        ) : (
                          <ChevronRight className="w-4 h-4 text-[#0F766E]" />
                        )}
                        <span>
                          How I arrived at this answer (
                          {(analysis.execution_steps || []).length} steps Â·{' '}
                          {(totalStepsMs / 1000).toFixed(2)}s Â· Verified)
                        </span>
                      </div>
                      <span className="text-[11px] text-[#0F766E] font-medium">
                        {stepsExpanded ? 'Hide details' : 'Expand'}
                      </span>
                    </button>

                    {stepsExpanded && (
                      <div className="border-t border-stone-200 p-5 space-y-4 bg-[#FAFAF9]">
                        <div className="flex items-center gap-2 border-b border-stone-200 pb-2.5">
                          {(['steps', 'data', 'details'] as const).map((tab) => (
                            <button
                              key={tab}
                              onClick={() => setDrawerTab(tab)}
                              className={`px-3 py-1 text-xs font-medium rounded-lg transition cursor-pointer ${
                                drawerTab === tab
                                  ? 'bg-[#E6F2F0] text-[#0F766E]'
                                  : 'text-stone-500 hover:text-stone-800'
                              }`}
                            >
                              {tab === 'steps'
                                ? 'Agent Pipeline Steps'
                                : tab === 'data'
                                  ? `Verified Summary Data (${analysis.verified_table.length})`
                                  : 'SQL & Model Details'}
                            </button>
                          ))}
                        </div>

                        {drawerTab === 'steps' && (
                          <ul className="space-y-2.5">
                            {(analysis.execution_steps || []).map((s, idx) => (
                              <li
                                key={idx}
                                className="flex items-start justify-between gap-3 bg-white border border-stone-200 rounded-xl px-3.5 py-2.5 text-xs"
                              >
                                <div className="flex items-start gap-2.5">
                                  {s.status === 'completed' ? (
                                    <CheckCircle2 className="w-4 h-4 text-[#0F766E] shrink-0 mt-0.5" />
                                  ) : (
                                    <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                                  )}
                                  <div>
                                    <p className="font-semibold text-stone-800">{s.step}</p>
                                    <p className="text-stone-500 mt-0.5">{s.detail}</p>
                                  </div>
                                </div>
                                <span className="text-[11px] text-stone-400 shrink-0">
                                  {s.duration_ms} ms
                                </span>
                              </li>
                            ))}
                          </ul>
                        )}

                        {drawerTab === 'data' && (
                          <div className="overflow-x-auto bg-white border border-stone-200 rounded-xl">
                            {analysis.verified_table.length === 0 ? (
                              <p className="p-4 text-xs text-stone-500">No tabular rows returned.</p>
                            ) : (
                              <table className="w-full text-left text-xs border-collapse">
                                <thead>
                                  <tr className="border-b border-stone-200 bg-stone-50 text-stone-500">
                                    {Object.keys(analysis.verified_table[0]).map((col) => (
                                      <th key={col} className="py-2 px-3 font-semibold">
                                        {col}
                                      </th>
                                    ))}
                                  </tr>
                                </thead>
                                <tbody>
                                  {analysis.verified_table.slice(0, 25).map((row, rIdx) => (
                                    <tr
                                      key={rIdx}
                                      className="border-b border-stone-100 hover:bg-stone-50"
                                    >
                                      {Object.values(row).map((val, cIdx) => (
                                        <td key={cIdx} className="py-2 px-3 text-stone-700">
                                          {typeof val === 'number'
                                            ? val.toLocaleString()
                                            : String(val ?? '')}
                                        </td>
                                      ))}
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            )}
                          </div>
                        )}

                        {drawerTab === 'details' && (
                          <div className="space-y-3 text-xs">
                            <div className="bg-white border border-stone-200 rounded-xl p-3.5">
                              <p className="font-semibold text-stone-700 mb-1.5">Executed Query</p>
                              <pre className="text-[11px] text-stone-600 whitespace-pre-wrap font-mono bg-stone-50 p-2.5 rounded-lg">
                                {analysis.sql_executed || 'N/A'}
                              </pre>
                            </div>
                            {analysis.ml_forecast?.success && (
                              <div className="bg-white border border-stone-200 rounded-xl p-3.5 grid grid-cols-2 sm:grid-cols-4 gap-3">
                                <div>
                                  <p className="text-stone-400 text-[11px]">Winning Model</p>
                                  <p className="font-semibold text-stone-800">
                                    {analysis.ml_forecast.model_name}
                                  </p>
                                </div>
                                <div>
                                  <p className="text-stone-400 text-[11px]">Backtest MAPE</p>
                                  <p className="font-semibold text-stone-800">
                                    {analysis.ml_forecast.mape_pct == null ? 'Unavailable' : `${analysis.ml_forecast.mape_pct}%`}
                                  </p>
                                </div>
                                <div>
                                  <p className="text-stone-400 text-[11px]">RMSE</p>
                                  <p className="font-semibold text-stone-800">
                                    {analysis.ml_forecast.rmse?.toLocaleString?.()}
                                  </p>
                                </div>
                                <div>
                                  <p className="text-stone-400 text-[11px]">Horizon</p>
                                  <p className="font-semibold text-stone-800">
                                    {analysis.ml_forecast.horizon_periods ?? analysis.ml_forecast.horizon_months} {analysis.ml_forecast.period_unit ?? 'month'} periods
                                  </p>
                                </div>
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    )}
                  </section>
                </div>
                  )}
                </article>
              ))}
              {loading && pendingQuestion && (
                <article className="ai-chat-turn" ref={newestQuestionRef}>
                  <div className="ai-chat-question">
                    <div className="ai-chat-message-meta"><span>You</span></div>
                    <p>{pendingQuestion}</p>
                  </div>
                  <div className="ai-chat-preview flex items-center gap-3" role="status">
                    <Loader2 className="w-4 h-4 text-[#0F766E] animate-spin shrink-0" />
                    <span>Analyzing your data…</span>
                  </div>
                </article>
              )}
            </div>
          </div>

          {!showChatWelcome && <div className="ai-query-dock">{chatComposer}</div>}
          <input ref={fileInputRef} type="file" multiple accept=".csv,.xlsx,.xls" onChange={handleFileInput} className="hidden" />
        </main>

        {/* RIGHT SIDEBAR: MULTI-DATASET UPLOAD, SWITCHER & REMOVAL */}
        <aside
          className={`${
            rightSidebarOpen ? 'w-72 xl:w-80' : 'w-14'
          } ai-dataset-sidebar ${rightSidebarOpen ? 'ai-sidebar-expanded' : ''} bg-white border-l border-stone-200 flex flex-col shrink-0 transition-all duration-200 overflow-hidden`}
        >
          {rightSidebarOpen ? (
            <div className="p-5 flex flex-col gap-5 overflow-y-auto h-full">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold text-stone-900">Data</h3>
                <button
                  onClick={() => setRightSidebarOpen(false)}
                  title="Collapse Data panel"
                  className="p-1.5 rounded-lg border border-stone-200 bg-stone-50 hover:bg-stone-100 text-stone-500 transition cursor-pointer"
                >
                  <ChevronRight className="w-4 h-4" />
                </button>
              </div>

              <div
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragActive(true);
                }}
                onDragLeave={() => setDragActive(false)}
                onDrop={handleDrop}
                className={`border-2 border-dashed rounded-2xl p-6 text-center transition ${
                  dragActive
                    ? 'border-[#0F766E] bg-[#E6F2F0]/40'
                    : 'border-stone-300 bg-[#FAFAF9]'
                }`}
              >
                <Upload className="w-6 h-6 text-[#0F766E] mx-auto mb-2.5" />
                <p className="text-xs font-semibold text-stone-800">
                  Drop one or more CSV / XLSX files
                </p>
                <p className="text-[11px] text-stone-500 mt-1 leading-relaxed">
                  Up to 50 MB each. Uploaded files stay in your account until you remove their versions.
                </p>
                <button
                  onClick={() => fileInputRef.current?.click()}
                  disabled={uploading}
                  className="mt-4 inline-flex items-center gap-1.5 px-4 py-1.5 text-xs font-medium text-[#0F766E] bg-white hover:bg-[#E6F2F0] border border-[#0F766E]/40 rounded-lg transition cursor-pointer"
                >
                  {uploading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : null}
                  {uploading ? uploadProgress || 'Processing...' : 'Browse files'}
                </button>
              </div>

              {datasets.length > 0 && (
                <div className="space-y-2.5">
                  <p className="text-[10px] font-semibold tracking-wider text-stone-400 uppercase">
                    Uploaded Datasets ({datasets.length})
                  </p>
                  <div className="space-y-2">
                    {datasets.map((ds) => {
                      const isActive = ds.dataset_id === datasetInfo?.dataset_id;
                      const dsPii =
                        ds.profile?.pii_columns?.length ?? ds.pii_columns?.length ?? 0;
                      return (
                        <div
                          key={ds.dataset_id}
                          onClick={() => handleSelectDataset(ds.dataset_id)}
                          className={`border rounded-xl p-3.5 space-y-1.5 transition cursor-pointer ${
                            isActive
                              ? 'border-[#0F766E] bg-[#E6F2F0]/40 shadow-2xs'
                              : 'border-stone-200 bg-white hover:border-stone-300 hover:bg-stone-50'
                          }`}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div className="min-w-0">
                              <div className="flex items-center gap-1.5">
                                {isActive && (
                                  <span className="text-[9px] font-semibold uppercase tracking-wider px-1.5 py-0.5 rounded bg-[#0F766E] text-white shrink-0">
                                    Active
                                  </span>
                                )}
                                <p className="text-xs font-semibold text-stone-900 break-all leading-snug">
                                  {ds.filename}
                                </p>
                              </div>
                              <p className="text-[11px] text-stone-500 mt-1">
                                {ds.profile?.summary?.row_count?.toLocaleString?.() ?? 0} rows Â·{' '}
                                {ds.profile?.summary?.column_count ?? 0} columns
                                {ds.version != null && ` · Version ${ds.version}`}
                              </p>
                            </div>
                            {ds.owned !== false && <button
                              onClick={(e) => handleRemoveDataset(e, ds.dataset_id)}
                              title="Remove dataset"
                              className="p-1.5 rounded-lg text-stone-400 hover:text-red-600 hover:bg-red-50 transition shrink-0 cursor-pointer"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>}
                          </div>
                          <div className="pt-0.5">
                            <span className="inline-block text-[10px] font-medium px-2 py-0.5 rounded-full bg-[#E6F2F0] text-[#0F766E]">
                              {dsPii > 0 ? `${dsPii} PII columns masked` : 'PII columns masked'}
                            </span>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              <p className="text-[11px] text-stone-500 leading-relaxed">
                Datasets are saved to your account. Upload an updated file with the same name to create a version, or select any saved version to analyze it.
              </p>
            </div>
          ) : (
            <div className="flex flex-col items-center py-3.5 gap-3">
              <button
                onClick={() => setRightSidebarOpen(true)}
                title="Expand Data panel"
                className="p-2 rounded-lg border border-stone-200 bg-stone-50 hover:bg-[#E6F2F0] text-stone-600 hover:text-[#0F766E] transition cursor-pointer"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
              <button
                onClick={() => setRightSidebarOpen(true)}
                title={datasetInfo ? `Active: ${datasetInfo.filename}` : 'Upload Dataset'}
                className={`p-2 rounded-lg transition cursor-pointer ${
                  datasetInfo
                    ? 'bg-[#E6F2F0] text-[#0F766E]'
                    : 'hover:bg-stone-100 text-stone-500'
                }`}
              >
                <Database className="w-4 h-4" />
              </button>
            </div>
          )}
        </aside>
      </div>

      <AIMonitorModal open={monitorOpen} onClose={() => setMonitorOpen(false)} canManageKillSwitch={authUser?.role === 'admin'} />
      {confirmation && <ConfirmDialog {...confirmation} onClose={() => setConfirmation(null)} />}
      {toast && <div className="app-toast" role="status" aria-live="polite">{toast}</div>}
    </div>
  );
}
