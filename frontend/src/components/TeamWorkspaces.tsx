import { useEffect, useRef, useState } from 'react';
import { downloadTeamReport, teamRequest } from '../api';

type Role = 'admin' | 'analyst' | 'viewer';
type Team = { id: string; name: string; role: Role };
type Detail = {
  id: string; role: Role;
  members: Array<{ id: number; name: string; role: Role }>;
  shares: Array<{ kind: 'dataset' | 'report'; id: string; label: string; version?: number }>;
  invites: Array<{ id: string; role: Role; expires: string }>;
};
type Event = { id: string; action: string; actor_id?: number; resource?: string; created_at: string; details: Record<string, unknown> };

export default function TeamWorkspaces({ onClose, datasets, traceId, onUpdated }: {
  onClose: () => void; datasets: Array<{ dataset_id: string; filename: string; version?: number; owned?: boolean }>;
  traceId?: string; onUpdated: () => void;
}) {
  const [teams, setTeams] = useState<Team[]>([]);
  const [selected, setSelected] = useState('');
  const [detail, setDetail] = useState<Detail | null>(null);
  const [events, setEvents] = useState<Event[]>([]);
  const [personalEvents, setPersonalEvents] = useState<Event[]>([]);
  const [name, setName] = useState('');
  const [code, setCode] = useState('');
  const [invitation, setInvitation] = useState('');
  const [inviteRole, setInviteRole] = useState<Role>('viewer');
  const [source, setSource] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const dialog = useRef<HTMLElement>(null);
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    dialog.current?.focus();
    return () => previous?.focus();
  }, []);

  async function refresh(team = selected) {
    const next = await teamRequest<Team[]>();
    setTeams(next);
    const id = team || next[0]?.id || '';
    setSelected(id);
    if (id) {
      const current = await teamRequest<Detail>(`/${id}`);
      setDetail(current);
      setEvents(current.role === 'admin' ? await teamRequest<Event[]>(`/${id}/audit`) : []);
    } else {
      setDetail(null);
      setEvents(await teamRequest<Event[]>('/activity'));
    }
    onUpdated();
  }
  useEffect(() => { refresh().catch(() => setMessage('Could not load your teams. Try again.')); }, []);
  async function act(operation: () => Promise<unknown>) {
    setBusy(true);
    setMessage('');
    try {
      const preferred = await operation();
      await refresh(typeof preferred === 'string' ? preferred : selected);
    }
    catch (error) {
      const detail = (error as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
      setMessage(typeof detail === 'string' ? detail : 'The action failed. Please try again.');
    } finally { setBusy(false); }
  }
  const input = 'w-full rounded-lg border border-[var(--line)] bg-[var(--surface)] p-2 text-sm';
  const button = 'rounded-lg border border-[var(--line)] px-3 py-2 text-sm disabled:opacity-50';
  return <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-3" onKeyDown={(event) => {
    if (event.key === 'Escape' && !busy) onClose();
    if (event.key === 'Tab') {
      const nodes = dialog.current?.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), select:not(:disabled), summary');
      if (nodes?.length) {
        const first = nodes[0], last = nodes[nodes.length - 1];
        if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog.current)) {
          event.preventDefault(); last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault(); first.focus();
        }
      }
    }
  }}>
    <section ref={dialog} tabIndex={-1} role="dialog" aria-modal="true" aria-label="Team workspaces"
      className="max-h-[90vh] w-full max-w-3xl overflow-y-auto rounded-2xl border border-[var(--line)] bg-[var(--surface)] p-5 text-[var(--ink)] shadow-xl">
      <div className="flex items-center justify-between"><h2 className="text-xl font-semibold">Team workspaces</h2>
        <button className={button} disabled={busy} onClick={onClose}>Close</button></div>
      <p className="my-3 text-sm text-[var(--muted)]">Share selected datasets and reports with your organization. Admins manage access, Analysts run analyses, and Viewers read shared reports.</p>
      {message && <p role="alert" className="my-3 text-sm text-[var(--danger)]">{message}</p>}
      <fieldset disabled={busy} className="space-y-5">
        <div className="grid gap-4 sm:grid-cols-2">
          <form className="space-y-2" onSubmit={(event) => { event.preventDefault(); void act(async () => {
            const created = await teamRequest<Team>('', 'POST', { name }); setName(''); return created.id;
          }); }}>
            <label className="block text-sm">Create an organization<input className={input} minLength={2} maxLength={100} required value={name} onChange={(e) => setName(e.target.value)} /></label>
            <button className={button}>Create organization</button>
          </form>
          <form className="space-y-2" onSubmit={(event) => { event.preventDefault(); void act(async () => {
            const joined = await teamRequest<{ joined: string }>('/join', 'POST', { code }); setCode(''); return joined.joined;
          }); }}>
            <label className="block text-sm">Invitation code<input className={input} required value={code} onChange={(e) => setCode(e.target.value)} /></label>
            <button className={button}>Join organization</button>
          </form>
        </div>
        {teams.length > 0 && <label className="block text-sm">Organization
          <select className={input} value={selected} onChange={(e) => { const id = e.target.value; setInvitation(''); void act(async () => id); }}>
            {teams.map((team) => <option key={team.id} value={team.id}>{team.name} · {team.role}</option>)}
          </select>
        </label>}
        {detail && <>
          <h3 className="font-semibold">Members</h3>
          <div className="space-y-2">{detail.members.map((member) => <div key={member.id} className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--line)] pb-2 text-sm">
            <span>{member.name}</span>
            {detail.role === 'admin' ? <div className="flex gap-2">
              <select aria-label={`Role for ${member.name}`} className={input} value={member.role}
                onChange={(e) => void act(() => teamRequest(`/${selected}/members/${member.id}`, 'PATCH', { role: e.target.value }))}>
                {(['admin', 'analyst', 'viewer'] as const).map((role) => <option key={role}>{role}</option>)}
              </select>
              <button className={button} onClick={() => {
                if (window.confirm(`Remove ${member.name} from this organization?`)) void act(() => teamRequest(`/${selected}/members/${member.id}`, 'DELETE'));
              }}>Remove</button>
            </div> : <span>{member.role}</span>}
          </div>)}</div>
          {detail.role === 'admin' && <div className="space-y-2">
            <label className="flex items-center gap-2 text-sm">Invite as
              <select value={inviteRole} onChange={(e) => setInviteRole(e.target.value as Role)} className={input}>
                {(['viewer', 'analyst', 'admin'] as const).map((role) => <option key={role}>{role}</option>)}
              </select>
            </label>
            <button className={button} onClick={() => void act(async () => {
              const invite = await teamRequest<{ code: string }>(`/${selected}/invites`, 'POST', { role: inviteRole }); setInvitation(invite.code);
            })}>Create invitation</button>
            {invitation && <label className="block text-xs">Share this single-use code privately. It expires in 48 hours.<input readOnly className={input} value={invitation} onFocus={(e) => e.target.select()} /></label>}
            {detail.invites.map((invite) => <div key={invite.id} className="flex items-center justify-between text-xs">
              <span>{invite.role} invitation · Expires {new Date(invite.expires).toLocaleString()}</span>
              <button className={button} onClick={() => void act(() => teamRequest(`/${selected}/invites/${invite.id}`, 'DELETE'))}>Revoke invitation</button>
            </div>)}
          </div>}
          {detail.role !== 'viewer' && <div className="space-y-2">
            <h3 className="font-semibold">Share with this organization</h3>
            <label className="block text-sm">Your dataset
              <select className={input} value={source} onChange={(e) => setSource(e.target.value)}>
                <option value="">Select a version</option>
                {datasets.filter((item) => item.owned !== false).map((item) =>
                  <option key={item.dataset_id} value={item.dataset_id}>{item.filename} · Version {item.version ?? 1}</option>)}
              </select>
            </label>
            <button className={button} disabled={!source} onClick={() => void act(() => teamRequest(`/${selected}/shares`, 'POST', { kind: 'dataset', resource_id: source }))}>Share dataset</button>
            {traceId && <button className={button} onClick={() => void act(() => teamRequest(`/${selected}/shares`, 'POST', { kind: 'report', resource_id: traceId }))}>Share current report</button>}
          </div>}
          <div className="space-y-2"><h3 className="font-semibold">Shared resources</h3>
            {detail.shares.length === 0 && <p className="text-sm text-[var(--muted)]">Your organization has no shared resources yet.</p>}
            {detail.shares.map((share) => <div key={share.kind + share.id} className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--line)] py-2 text-sm">
              <span>{share.label}{share.version != null && ` · Version ${share.version}`} · {share.kind}</span>
              <div className="flex gap-2">
                {share.kind === 'report' && <button className={button} onClick={() => void act(() => downloadTeamReport(share.id))}>Download report</button>}
                {detail.role === 'admin' && <button className={button} onClick={() => void act(() => teamRequest(`/${selected}/shares/${share.kind}/${share.id}`, 'DELETE'))}>Revoke sharing</button>}
              </div>
            </div>)}
          </div>
        </>}
        {(!detail || detail.role === 'admin') && <details><summary className="cursor-pointer font-semibold">{detail ? 'Organization audit log' : 'Your activity log'}</summary>
          <p className="my-2 text-xs text-[var(--muted)]">Most recent 200 recorded events.</p>
          <ul className="space-y-2 text-xs">{events.map((event) => <li key={event.id} className="border-b border-[var(--line)] py-2">
            <strong>{event.action}</strong> · {new Date(event.created_at).toLocaleString()}
            {event.actor_id != null && ` · User ${event.actor_id}`}
            <p className="break-all text-[var(--muted)]">{event.resource}</p>
          </li>)}</ul>
        </details>}
        {detail && <details onToggle={(event) => {
          if (event.currentTarget.open) teamRequest<Event[]>('/activity').then(setPersonalEvents).catch(() => setMessage('Could not load your activity.'));
        }}><summary className="cursor-pointer font-semibold">Your activity log</summary>
          <ul className="space-y-2 py-2 text-xs">{personalEvents.map((event) =>
            <li key={event.id}><strong>{event.action}</strong> · {new Date(event.created_at).toLocaleString()}</li>)}</ul>
        </details>}
      </fieldset>
    </section>
  </div>;
}
