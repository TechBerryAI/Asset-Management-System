import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import AgentMap from './AgentMap';

describe('AgentMap', () => {
  it('shows a professional empty state instead of a blank map when coordinates are missing', () => {
    render(
      <AgentMap
        devices={[]}
        emptyTitle="Waiting for first location"
        emptyMessage="No location has been received yet."
      />,
    );
    expect(screen.getByText('Waiting for first location')).toBeInTheDocument();
    expect(document.querySelector('.agent-map')).toBeNull();
  });

  it('rejects Null Island coordinates and keeps the empty state', () => {
    render(
      <AgentMap
        devices={[
          {
            server_device_id: 'dev-1',
            hostname: 'LAPTOP',
            asset_code: 'AST-1',
            last_latitude: 0,
            last_longitude: 0,
            last_accuracy_meters: 10,
            last_location_at: new Date().toISOString(),
            location_is_stale: false,
          },
        ]}
      />,
    );
    expect(document.querySelector('.agent-map')).toBeNull();
    expect(screen.getByText(/No valid location/i)).toBeInTheDocument();
  });

  it('shows sharing-off empty state without inventing a map', () => {
    render(<AgentMap devices={[]} sharingOff />);
    expect(screen.getByText('Location sharing is off')).toBeInTheDocument();
    expect(document.querySelector('.agent-map')).toBeNull();
  });

  it('hides markers for sharing-off devices even when coordinates exist', () => {
    render(
      <AgentMap
        devices={[
          {
            server_device_id: 'dev-1',
            hostname: 'LAPTOP',
            asset_code: 'AST-1',
            employee_name: 'Ada',
            last_latitude: 19.1,
            last_longitude: 72.9,
            last_accuracy_meters: 12,
            last_location_at: new Date().toISOString(),
            location_is_stale: false,
            location_health: 'consent_required',
          },
        ]}
      />,
    );
    expect(document.querySelector('.agent-map')).toBeNull();
    expect(screen.getByText(/No valid location/i)).toBeInTheDocument();
  });
});
