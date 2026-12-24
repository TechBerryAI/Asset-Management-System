import ApprovalRulesPanel from './ApprovalRulesPanel';
import type { WorkspaceSection } from './sections';

/**
 * Workspace configuration an Admin sets, one section per Settings tab:
 * - Approval rules: chains, amounts, reminders, and whether Dump needs an approved request
 */
export default function WorkspacePanel({ section }: { section: WorkspaceSection }) {
  return (
    <div className="workspace-settings">
      {section === 'approvals' ? <ApprovalRulesPanel /> : null}
    </div>
  );
}
