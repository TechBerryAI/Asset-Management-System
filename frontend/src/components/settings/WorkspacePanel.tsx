import ApprovalRulesPanel from './ApprovalRulesPanel';
import EmailSettingsPanel from './EmailSettingsPanel';
import InspectionRulesPanel from './InspectionRulesPanel';
import IntegrationPanel from './IntegrationPanel';
import type { WorkspaceSection } from './sections';

/**
 * Workspace configuration an Admin sets, one section per Settings tab:
 * - Approval rules: chains, amounts, reminders, and whether Dump needs an approved request
 * - Asset policies: which steps need a condition check with photos
 * - Email: SMTP account, templates, and the outbox of everything sent
 * - Integrations: the TasQBerry connection and its event log
 */
export default function WorkspacePanel({ section }: { section: WorkspaceSection }) {
  return (
    <div className="workspace-settings">
      {section === 'approvals' ? <ApprovalRulesPanel /> : null}
      {section === 'policies' ? <InspectionRulesPanel /> : null}
      {section === 'email' ? <EmailSettingsPanel /> : null}
      {section === 'integrations' ? <IntegrationPanel /> : null}
    </div>
  );
}
