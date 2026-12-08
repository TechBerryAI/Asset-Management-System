import { NavLink } from 'react-router-dom';

export type SectionTab = { to: string; label: string; end?: boolean; visible?: boolean };

/**
 * Tabs that move between the pages of one area, for example Software and its AI spend
 * view. Each tab is a link, so it has its own address and works with Back.
 * Nothing is shown when only one tab is visible.
 */
export default function SectionTabs({ label, tabs }: { label: string; tabs: SectionTab[] }) {
  const shown = tabs.filter((tab) => tab.visible !== false);
  if (shown.length < 2) return null;
  return (
    <nav className="section-tabs" aria-label={label}>
      {shown.map((tab) => (
        <NavLink key={tab.to} to={tab.to} end={tab.end} className={({ isActive }) => (isActive ? 'active' : '')}>
          {tab.label}
        </NavLink>
      ))}
    </nav>
  );
}
