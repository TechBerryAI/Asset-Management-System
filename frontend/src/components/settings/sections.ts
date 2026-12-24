export type WorkspaceSection = 'approvals';

/** Admin-only Settings tabs that hold workspace configuration (not day-to-day work). */
export const WORKSPACE_SECTIONS: { key: WorkspaceSection; label: string }[] = [
  { key: 'approvals', label: 'Approval rules' },
];
