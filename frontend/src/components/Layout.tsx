import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { NavLink, Outlet, useNavigate } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { navTarget, visibleNav } from '../navigation';
import BrandLogo from './BrandLogo';
import SilentRefreshHost from '../refresh/SilentRefreshHost';

function IconMenu() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" aria-hidden="true">
      <path d="M4 7h16M4 12h16M4 17h16" />
    </svg>
  );
}

export default function Layout() {
  const { logout, canRead, isAdmin } = useAuth();
  const navigate = useNavigate();
  const groups = visibleNav(canRead, isAdmin);
  // Requests waiting for this person's approval, shown beside Approvals.
  const [waiting, setWaiting] = useState(0);
  useEffect(() => {
    let alive = true;
    const check = () =>
      api<{ count: number }>('/api/approvals/waiting/count', { headers: { 'X-Session-Activity': 'background' } })
        .then((r) => alive && setWaiting(r.count))
        .catch(() => undefined);
    void check();
    const timer = window.setInterval(check, 60_000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, []);
  const [sidebarOpen, setSidebarOpen] = useState(() => {
    const stored = localStorage.getItem('ams-sidebar');
    if (stored === 'hidden') return false;
    if (stored === 'open') return true;
    return window.innerWidth > 860;
  });

  function setOpen(next: boolean) {
    setSidebarOpen(next);
    localStorage.setItem('ams-sidebar', next ? 'open' : 'hidden');
  }

  function onNavClick() {
    if (window.innerWidth <= 860) setSidebarOpen(false);
  }

  return (
    <div className={`app-shell${sidebarOpen ? '' : ' is-collapsed'}`}>
      <SilentRefreshHost />
      <aside className="sidebar">
        <div className="brand">
          <BrandLogo size={38} />
          <div>
            <strong>Asset Management</strong>
            <small>Lifecycle Tracking</small>
          </div>
          <button
            type="button"
            className="sidebar-toggle"
            aria-label="Hide sidebar"
            aria-expanded={sidebarOpen}
            onClick={() => setOpen(false)}
          >
            <IconMenu />
          </button>
        </div>
        <nav aria-label="Main">
          {groups.map((group, index) => (
            <div key={group.label ?? `group-${index}`} className="nav-group" role="group" aria-label={group.label ?? undefined}>
              {group.label ? <span className="nav-group-label">{group.label}</span> : null}
              {group.items.map((link) => {
                const to = navTarget(link, canRead);
                return (
                  <NavLink
                    key={link.to}
                    to={to}
                    end={link.end}
                    className={({ isActive }) => (isActive ? 'nav-link active' : 'nav-link')}
                    onClick={onNavClick}
                  >
                    {link.label}
                    {link.to === '/approvals' && waiting > 0 ? (
                      <span className="count-pill" aria-label={`${waiting} waiting for you`}>
                        {waiting}
                      </span>
                    ) : null}
                  </NavLink>
                );
              })}
            </div>
          ))}
        </nav>
        <button
          type="button"
          className="logout-btn"
          onClick={() => {
            logout();
            navigate('/login');
          }}
        >
          Log out
        </button>
      </aside>
      {sidebarOpen ? (
        <button
          type="button"
          className="sidebar-backdrop"
          aria-label="Close menu"
          onClick={() => setSidebarOpen(false)}
        />
      ) : null}
      <main className="main">
        <Outlet />
      </main>
      {!sidebarOpen ? (
        <button
          type="button"
          className="sidebar-fab"
          aria-label="Show sidebar"
          onClick={() => setOpen(true)}
        >
          <IconMenu />
        </button>
      ) : null}
    </div>
  );
}
