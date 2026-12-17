import { useState, type ReactNode } from 'react';
import { Activity, ChevronDown, ChevronUp, Database, History, LayoutDashboard, LogOut, Menu, Moon, ShieldCheck, Sun, UserPlus } from 'lucide-react';
import type { AuthUser, TrustSection } from '../api';
import BrandMark from './BrandMark';

export interface SidebarAccount { user: AuthUser; token: string; sessionId: string }
export type AppLocation = 'analyst' | 'dashboard' | 'monitor' | 'trust' | 'profile';

type Props = {
  user: AuthUser; theme: 'light' | 'dark'; onThemeChange: (theme: 'light' | 'dark') => void;
  collapsed: boolean; onToggleCollapsed: () => void; mobileOpen: boolean; onCloseMobile: () => void;
  location: AppLocation; trustSection?: TrustSection | null; onHome: () => void; onTeams?: () => void;
  onHistory: () => void; onDashboard: () => void; onDatasets: () => void; onObservability: () => void;
  onTrust: (section: TrustSection) => void; onProfile: () => void; onLogout: () => void; onLogoutAll: () => void;
  onAddAccount: () => void; saveHistory: boolean; onSaveHistoryChange: (value: boolean) => void;
  accounts: SidebarAccount[]; onSwitchAccount: (account: SidebarAccount) => void; status?: string;
};

const trustLinks: [TrustSection, string][] = [['overview', 'Overview'], ['safety', 'AI Safety'], ['evaluations', 'AI Evaluations'], ['governance', 'AI Governance'], ['reporting', 'AI Reporting']];

export default function AppSidebar(props: Props) {
  const [accountOpen, setAccountOpen] = useState(false);
  const { user, theme, onThemeChange, collapsed, onToggleCollapsed, mobileOpen, onCloseMobile } = props;
  const nav = (label: string, icon: ReactNode, active: boolean, action: () => void) => <button key={label} title={label} className={`app-nav-item ${active ? 'active' : ''}`} onClick={action}>{icon}<span>{label}</span></button>;
  return <>
    {mobileOpen && <button className="app-nav-scrim" aria-label="Close navigation" onClick={onCloseMobile} />}
    <aside className={`app-primary-nav ${collapsed ? 'is-collapsed' : ''} ${mobileOpen ? 'mobile-open' : ''}`} aria-label="Primary navigation">
      <div className="app-nav-brand" title="AI Data Analyst"><button onClick={onToggleCollapsed} aria-label={collapsed ? 'Expand navigation' : 'Collapse navigation'} title={collapsed ? 'Expand navigation' : 'Collapse navigation'}><Menu size={18} /></button><BrandMark />{!collapsed && <div className="app-nav-brand-copy"><strong>AI Data Analyst</strong><small>Autonomous Workspace</small></div>}</div>
      <nav className="app-nav-links" onScroll={(event) => { try { sessionStorage.setItem('agents_primary_nav_scroll', String(event.currentTarget.scrollTop)); } catch { /* optional persistence */ } }}>
        <p className="app-nav-category">WORKSPACE</p>
        {nav('AI Analyst', <Activity size={18} />, props.location === 'analyst', props.onHome)}
        {nav('Analysis history', <History size={18} />, false, props.onHistory)}
        <p className="app-nav-category">BUSINESS INTELLIGENCE</p>
        {nav('BI Dashboard', <LayoutDashboard size={18} />, props.location === 'dashboard', props.onDashboard)}
        <p className="app-nav-category">DATA MANAGEMENT</p>
        {nav('Datasets', <Database size={18} />, false, props.onDatasets)}
        <p className="app-nav-category">PLATFORM</p>
        {props.onTeams && nav('Team workspaces', <UserPlus size={18} />, false, props.onTeams)}
        {nav('AI observability', <Activity size={18} />, props.location === 'monitor', props.onObservability)}
        <p className="app-nav-category">TRUST & ASSURANCE</p>
        {trustLinks.map(([section, label]) => nav(label, <ShieldCheck size={17} />, props.location === 'trust' && props.trustSection === section, () => props.onTrust(section)))}
      </nav>
      <div className="app-nav-account">
        <div className="app-nav-utilities"><div className="app-nav-live-status"><span className={`ai-status-dot ${props.status === 'Analysis in progress' ? 'working' : ''}`} /><span>{props.status || 'Active'}</span></div><button className="app-nav-theme-toggle" onClick={() => onThemeChange(theme === 'dark' ? 'light' : 'dark')} aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`} title={`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`}>{theme === 'dark' ? <Sun size={16} /> : <Moon size={16} />}<span>{theme === 'dark' ? 'Light mode' : 'Dark mode'}</span></button></div>
        <div className="app-nav-profile-wrap">
          {accountOpen && <div className="app-nav-profile-menu"><div className="app-nav-profile-details"><strong>{user.full_name}</strong><span>{user.email}</span><small>{user.mfa_enabled ? 'MFA Active' : 'MFA not enabled'}</small></div>
            {props.accounts.length > 0 && <div className="app-nav-profile-accounts"><span className="app-nav-profile-caption">Switch account</span>{props.accounts.map((account) => <button key={account.user.email} onClick={() => props.onSwitchAccount(account)}><span className="app-nav-avatar">{account.user.full_name.charAt(0).toUpperCase()}</span><span className="app-nav-account-copy"><strong>{account.user.full_name}</strong><small>{account.user.email}</small></span></button>)}</div>}
            <button className="app-nav-profile-action" onClick={() => { setAccountOpen(false); props.onAddAccount(); }}><UserPlus size={15} />Add / Switch account</button><label className="app-nav-history-choice"><input type="checkbox" checked={props.saveHistory} onChange={(event) => props.onSaveHistoryChange(event.target.checked)} />Save to History on Logout</label>
            <button className="app-nav-profile-action" onClick={() => { setAccountOpen(false); props.onProfile(); }}><ShieldCheck size={15} />Profile & security</button><button className="app-nav-profile-action danger" onClick={props.onLogout}><LogOut size={15} />Logout & Clear Session</button><button className="app-nav-profile-action muted" onClick={props.onLogoutAll}>Log out all devices</button>
          </div>}
          <button className={`app-nav-profile-trigger ${props.location === 'profile' ? 'is-active' : ''}`} title={`${user.full_name} · Profile and security`} onClick={() => setAccountOpen((open) => !open)}><span className="app-nav-avatar">{user.full_name.charAt(0).toUpperCase()}</span><span className="app-nav-profile-name">{user.full_name}</span>{accountOpen ? <ChevronDown size={15} /> : <ChevronUp size={15} />}</button>
        </div>
      </div>
    </aside>
  </>;
}
