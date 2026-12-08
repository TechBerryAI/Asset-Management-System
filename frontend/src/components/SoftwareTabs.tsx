import { useAuth } from '../auth/AuthContext';
import { modulePath } from '../auth/access';
import SectionTabs from './SectionTabs';

/** Software area: the subscription register and the AI spend view built from it. */
export default function SoftwareTabs() {
  const { canRead } = useAuth();
  return (
    <SectionTabs
      label="Software sections"
      tabs={[
        { to: '/software', label: 'Subscriptions', end: true, visible: canRead('software') },
        { to: modulePath('ai_spend'), label: 'AI spend', visible: canRead('ai_spend') },
      ]}
    />
  );
}
