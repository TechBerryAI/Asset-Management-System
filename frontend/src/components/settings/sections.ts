export type WorkspaceSection = 'approvals' | 'policies' | 'email' | 'integrations';

/** Admin-only Settings tabs that hold workspace configuration (not day-to-day work). */
export const WORKSPACE_SECTIONS: { key: WorkspaceSection; label: string }[] = [
  { key: 'approvals', label: 'Approval rules' },
  { key: 'policies', label: 'Asset policies' },
  { key: 'email', label: 'Email' },
  { key: 'integrations', label: 'Integrations' },
];
