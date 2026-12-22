import SectionTabs from './SectionTabs';

/** Assets area: the full register and the server-room record. */
export default function AssetsTabs() {
  return (
    <SectionTabs
      label="Asset sections"
      tabs={[
        { to: '/assets', label: 'Assets', end: true },
        { to: '/assets/servers', label: 'Servers' },
      ]}
    />
  );
}
