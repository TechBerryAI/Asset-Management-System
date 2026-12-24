import { useState, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import { changePassword } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import AccountsPanel from '../components/settings/AccountsPanel';
import AdminAccessPanel from '../components/settings/AdminAccessPanel';
import FloorMapPanel from '../components/settings/FloorMapPanel';
import UserManualPanel from '../components/settings/UserManualPanel';
import WorkspacePanel from '../components/settings/WorkspacePanel';
import { WORKSPACE_SECTIONS, type WorkspaceSection } from '../components/settings/sections';
import { IconEye, IconEyeOff } from '../components/icons';
import PageHeader from '../components/PageHeader';
import StatusBadge from '../components/StatusBadge';
import { useNotice } from '../notice/NoticeContext';
import { PASSWORD_RULES } from '../format';

type Tab = 'profile' | 'users' | 'manual' | 'floor' | 'admin-access' | WorkspaceSection;

const USER_TABS: { key: Tab; label: string }[] = [
  { key: 'profile', label: 'Profile' },
  { key: 'manual', label: 'User manual' },
  { key: 'floor', label: 'Maps' },
];

const ADMIN_TABS: { key: Tab; label: string }[] = [
  { key: 'profile', label: 'Profile' },
  { key: 'users', label: 'Users' },
  ...WORKSPACE_SECTIONS,
  { key: 'manual', label: 'User manual' },
  { key: 'floor', label: 'Maps' },
  { key: 'admin-access', label: 'Admin access' },
];

export default function Settings() {
  const { user, isAdmin } = useAuth();
  const { notify } = useNotice();
  // The tab is in the address (?tab=approvals) so other pages can link straight to a section.
  const [params, setParams] = useSearchParams();
  const requested = params.get('tab') as Tab | null;
  const tabs = isAdmin ? ADMIN_TABS : USER_TABS;
  const tab: Tab = requested && tabs.some((t) => t.key === requested) ? requested : 'profile';
  const setTab = (next: Tab) => setParams(next === 'profile' ? {} : { tab: next }, { replace: true });
  const [error, setError] = useState('');
  const [showCurrent, setShowCurrent] = useState(false);
  const [showNew, setShowNew] = useState(false);

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError('');
    // React clears currentTarget once the handler yields, so keep the form for after the request.
    const formEl = e.currentTarget;
    const fd = new FormData(formEl);
    const currentPassword = String(fd.get('current_password') || '');
    const newPassword = String(fd.get('new_password') || '');
    if (newPassword === currentPassword) {
      setError('New password must be different from the current password.');
      return;
    }
    try {
      await changePassword(currentPassword, newPassword);
      setShowCurrent(false);
      setShowNew(false);
      formEl.reset();
      notify('Password changed. You stay signed in here; other sessions were signed out.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed');
    }
  }

  return (
    <div>
      <PageHeader
        title="Settings"
        subtitle={
          isAdmin
            ? 'Your account, users, the rules the workspace runs on, the user manual, maps, and Admin access'
            : 'Your account, the user manual, and maps'
        }
      />

      {tabs.length > 0 ? (
        <div className="settings-tabs" role="tablist" aria-label="Settings sections">
          {tabs.map((t) => (
            <button
              key={t.key}
              type="button"
              role="tab"
              aria-selected={tab === t.key}
              className={tab === t.key ? 'active' : ''}
              onClick={() => setTab(t.key)}
            >
              {t.label}
            </button>
          ))}
        </div>
      ) : null}

      {tab === 'profile' ? (
        <div className="two-col">
          <section className="panel">
            <h2>Account</h2>
            <dl className="detail-list">
              <div>
                <dt>Name</dt>
                <dd>{user?.full_name}</dd>
              </div>
              <div>
                <dt>Email</dt>
                <dd>{user?.email}</dd>
              </div>
              <div>
                <dt>Role</dt>
                <dd>
                  <StatusBadge status={user?.role === 'Admin' ? 'Admin' : 'User'} />
                </dd>
              </div>
            </dl>
          </section>

          <form className="panel form-grid" onSubmit={onSubmit}>
            <h2 className="full">Password</h2>
            {error ? <div className="alert error full">{error}</div> : null}
            <label>
              Current password
              <span className="password-field">
                <input
                  name="current_password"
                  type={showCurrent ? 'text' : 'password'}
                  autoComplete="current-password"
                  required
                />
                <button
                  type="button"
                  className="password-toggle"
                  onClick={() => setShowCurrent((v) => !v)}
                  aria-label={showCurrent ? 'Hide current password' : 'Show current password'}
                >
                  {showCurrent ? <IconEyeOff /> : <IconEye />}
                </button>
              </span>
            </label>
            <div className="field-with-hint">
            <label>
              New password
              <span className="password-field">
                <input
                  name="new_password"
                  type={showNew ? 'text' : 'password'}
                  minLength={8}
                  aria-describedby="new-password-rules"
                  autoComplete="new-password"
                  required
                />
                <button
                  type="button"
                  className="password-toggle"
                  onClick={() => setShowNew((v) => !v)}
                  aria-label={showNew ? 'Hide new password' : 'Show new password'}
                >
                  {showNew ? <IconEyeOff /> : <IconEye />}
                </button>
              </span>
            </label>
            <small id="new-password-rules" className="muted field-hint">
              {PASSWORD_RULES}
            </small>
            </div>
            <div className="form-actions">
              <button className="btn primary" type="submit">
                Update password
              </button>
            </div>
          </form>
        </div>
      ) : tab === 'users' ? (
        <AccountsPanel />
      ) : tab === 'manual' ? (
        <UserManualPanel />
      ) : tab === 'floor' ? (
        <FloorMapPanel />
      ) : tab === 'admin-access' ? (
        <AdminAccessPanel />
      ) : (
        <WorkspacePanel section={tab} />
      )}
    </div>
  );
}
