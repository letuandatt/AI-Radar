import { useEffect, useRef, useState, type FormEvent } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  listAccounts, listSecurityEvents, reauthenticate, revokeAccountSessions, setAccountRole,
  setAccountStatus, type DirectoryEntry, type ListAccountsParams, type ListSecurityEventsParams,
} from '../../api/generated';
import { ApiError } from '../../api/http';
import { useAccess } from '../../identity';
import { Heading, refresh } from './shared';

type Action = 'Make admin' | 'Make reader' | 'Disable' | 'Enable' | 'End sessions';
type Selection = { person: DirectoryEntry; action: Action };

function Confirmation({ selection, close }: { selection: Selection; close(saved: boolean): void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [verify, setVerify] = useState(false);
  const [error, setError] = useState('');
  const { rotate } = useAccess();
  const { person, action } = selection;
  useEffect(() => { dialog.current?.showModal(); }, []);
  async function confirm(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    const form = e.currentTarget;
    setBusy(true); setError('');
    try {
      if (verify) {
        const current_password = String(new FormData(form).get('password'));
        form.reset();
        rotate(await reauthenticate({ current_password }));
      }
      switch (action) {
        case 'End sessions': await revokeAccountSessions(person.id, {}); break;
        case 'Make admin': case 'Make reader':
          await setAccountRole(person.id, { role: action === 'Make admin' ? 'admin' : 'user' }); break;
        default: await setAccountStatus(person.id, { status: action === 'Enable' ? 'active' : 'disabled' });
      }
      close(true);
    } catch (e) {
      const code = e instanceof ApiError ? e.status : 0;
      if (code === 403) setVerify(true);
      setError(code === 403 ? 'Confirm your password to continue.' : code === 400 ? 'Check your password.' :
        code === 409 ? 'An active administrator is required.' : code === 429 ? 'Too many attempts. Try again later.' :
        'Could not confirm this change. Refresh the directory before trying again.');
    } finally { setBusy(false); }
  }
  return <dialog className="account-confirm" aria-labelledby="action-title" ref={dialog}
    onCancel={e => { e.preventDefault(); if (!busy) close(false); }}>
    <form onSubmit={confirm}>
      <span className="eyebrow">ACCOUNT ACCESS</span>
      <h2 id="action-title">{action} · {person.display_name}?</h2>
      <p>{person.masked_email} · {person.id}</p>
      <p>This ends all sessions for this account and invalidates unused reset links.</p>
      {error && <p role="alert">{error}</p>}
      {verify && <label>Your password<input name="password" required type="password" autoComplete="current-password" /></label>}
      <div className="adm-actions">
        <button className="pill-button" disabled={busy}>{busy ? 'Saving…' : 'Confirm'}</button>
        <button type="button" className="text-link" disabled={busy} onClick={() => close(false)}>Cancel</button>
      </div>
    </form>
  </dialog>;
}

function Audit() {
  const [filter, set] = useState<ListSecurityEventsParams>({});
  const history = useQuery({ ...refresh, queryKey: ['admin', 'audit', filter],
    queryFn: ({ signal }) => listSecurityEvents(filter, { signal }) });
  return <>
    <form className="account-filter" onSubmit={e => {
      e.preventDefault();
      const data = new FormData(e.currentTarget);
      set({ day: String(data.get('day')) || undefined, action: String(data.get('action')).trim() || undefined,
        outcome: (data.get('outcome') || undefined) as ListSecurityEventsParams['outcome'] });
    }}>
      <label>UTC date<input type="date" name="day" /></label>
      <label>Event<input name="action" placeholder="account_role" /></label>
      <label>Result<select name="outcome"><option value="">All</option><option value="ok">Success</option><option value="denied">Denied</option></select></label>
      <button className="adm-control">Apply</button>
    </form>
    {history.isPending && <p role="status">Loading activity…</p>}
    {history.isError && <button className="text-link" onClick={() => history.refetch()}>Retry activity</button>}
    {history.data?.items.length === 0 && <p>No matching activity.</p>}
    {history.data?.items.map(event => <details className="account-row" key={event.request_id}>
      <summary>{event.action.replaceAll('_', ' ')} <span>{event.outcome} · {new Date(event.occurred_at).toLocaleString()}</span></summary>
      {event.old_value && <p>{event.old_value} → {event.new_value}</p>}
      <p>Actor · {event.actor_id ?? 'Unknown'}<br />Target · {event.target_id ?? '—'}<br />Request · {event.request_id}</p>
    </details>)}
    {history.data?.next_cursor && <button className="text-link" onClick={() => set({ ...filter, cursor: history.data?.next_cursor })}>Older activity →</button>}
  </>;
}

function Directory() {
  const { viewer } = useAccess();
  const cache = useQueryClient();
  const [filter, set] = useState<ListAccountsParams>({});
  const [selected, choose] = useState<Selection>();
  const [saved, notice] = useState('');
  const query = useQuery({ ...refresh, queryKey: ['admin', 'accounts', filter],
    queryFn: ({ signal }) => listAccounts(filter, { signal }) });
  return <>
    <div className="account-filter">
      <label>Role<select value={filter.role ?? ''} onChange={e => set({ status: filter.status, role: e.target.value as DirectoryEntry['role'] || undefined })}>
        <option value="">All roles</option><option value="admin">Admin</option><option value="user">Reader</option>
      </select></label>
      <label>Status<select value={filter.status ?? ''} onChange={e => set({ role: filter.role, status: e.target.value as DirectoryEntry['status'] || undefined })}>
        <option value="">All accounts</option><option value="active">Active</option><option value="disabled">Disabled</option>
      </select></label>
      {filter.cursor && <button className="text-link" onClick={() => set({ ...filter, cursor: undefined })}>First page</button>}
    </div>
    {saved && <p role="status">{saved}</p>}
    {query.isPending && <p role="status">Loading accounts…</p>}
    {query.isError && <button className="text-link" onClick={() => query.refetch()}>Retry accounts</button>}
    {query.data?.items.length === 0 && <p>No matching accounts.</p>}
    {query.data?.items.map(person => {
      const actions: Action[] = [person.role === 'user' ? 'Make admin' : 'Make reader',
        person.status === 'active' ? 'Disable' : 'Enable', 'End sessions'];
      return <details key={person.id} className="account-row">
        <summary>{person.display_name}<span>{person.role} · {person.status}</span></summary>
        <p>{person.masked_email} · Joined {new Date(person.created_at).toLocaleDateString()}<br />{person.id}</p>
        {viewer?.id === person.id ? <p>Your administrator account</p> :
          <div className="adm-actions">{actions.map(action => <button key={action} className="adm-control"
            onClick={() => { notice(''); choose({ person, action }); }}>{action}</button>)}</div>}
      </details>;
    })}
    {query.data?.next_cursor && <button className="text-link" onClick={() => set({ ...filter, cursor: query.data?.next_cursor })}>More accounts →</button>}
    {selected && <Confirmation selection={selected} close={done => {
      choose(undefined);
      if (done) { notice('Account updated.'); void cache.invalidateQueries({ queryKey: ['admin'] }); }
    }} />}
  </>;
}

export function Accounts() {
  const [audit, setAudit] = useState(false);
  return <>
    <Heading title="Account" accent="access">
      <div className="adm-period">
        <button aria-pressed={!audit} onClick={() => setAudit(false)}>People</button>
        <button aria-pressed={audit} onClick={() => setAudit(true)}>Security events</button>
      </div>
    </Heading>
    {audit ? <Audit /> : <Directory />}
  </>;
}
