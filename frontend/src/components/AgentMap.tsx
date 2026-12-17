import { useEffect, useMemo, useRef, useState } from 'react';
import {
  FullscreenControl,
  LngLatBounds,
  Map as MapLibreMap,
  Marker,
  NavigationControl,
  Popup,
  type GeoJSONSource,
  type StyleSpecification,
} from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import circle from '@turf/circle';
import { api } from '../api/client';
import { formatRelativeTime } from '../format';
import type { AgentDevice, AgentLocationPoint } from '../types';

export type MapDevicePin = Pick<
  AgentDevice,
  | 'server_device_id'
  | 'hostname'
  | 'asset_code'
  | 'last_latitude'
  | 'last_longitude'
  | 'last_accuracy_meters'
  | 'last_location_at'
  | 'location_is_stale'
> &
  Partial<
    Pick<
      AgentDevice,
      | 'employee_name'
      | 'registration_status'
      | 'presence'
      | 'last_location_source'
      | 'location_health'
      | 'location_status'
      | 'policy'
    >
  >;

export type MarkerStatus = 'live' | 'stale' | 'offline' | 'sharing_off';

export type LngLat = { lng: number; lat: number };

export function isValidCoord(lat: number | null | undefined, lng: number | null | undefined): boolean {
  if (lat == null || lng == null) return false;
  if (!Number.isFinite(lat) || !Number.isFinite(lng)) return false;
  if (Math.abs(lat) > 90 || Math.abs(lng) > 180) return false;
  if (Math.abs(lat) < 0.0001 && Math.abs(lng) < 0.0001) return false;
  return true;
}

function isSharingOffDevice(d: MapDevicePin): boolean {
  if (d.policy && !d.policy.location_reporting_enabled) return true;
  if (d.location_health === 'disabled_by_policy') return true;
  if (d.location_health === 'consent_required') return true;
  if (d.location_health === 'waiting_for_permission') return true;
  const key = (d.location_status || '').replace(/[_-]/g, '').toLowerCase();
  return ['denied', 'disabled', 'unavailable', 'notauthorised', 'notauthorized', 'blocked'].includes(
    key,
  );
}

/** Precedence: Sharing off > Offline > Live > Stale */
export function markerStatusForDevice(d: MapDevicePin): MarkerStatus {
  if (isSharingOffDevice(d)) return 'sharing_off';
  if (d.registration_status != null && d.registration_status !== 'registered') return 'offline';
  if (d.presence === 'offline') return 'offline';
  if (d.location_is_stale || d.presence === 'stale') return 'stale';
  return 'live';
}

const STATUS_COLOR: Record<Exclude<MarkerStatus, 'sharing_off'>, string> = {
  live: '#2f9e44',
  stale: '#d97706',
  offline: '#868e96',
};

const STREET_ZOOM = 16;
const ACCURACY_SOURCE = 'agent-accuracy';
const ACCURACY_FILL = 'agent-accuracy-fill';
const ACCURACY_LINE = 'agent-accuracy-line';
const HISTORY_LINE_SOURCE = 'agent-history-line';
const HISTORY_LINE_LAYER = 'agent-history-line-layer';
const HISTORY_POINTS_SOURCE = 'agent-history-points';
const HISTORY_POINTS_LAYER = 'agent-history-points-layer';

/** Keyless OpenFreeMap vector style (no Carto / OSM.org tile API key). */
const OPENFREEMAP_LIBERTY = 'https://tiles.openfreemap.org/styles/liberty';

/**
 * Fallback raster via AMS same-origin proxy (`/api/map/tiles/...`).
 * Upstream is OSM.de / OSM.fr — not Carto (API key) and not tile.openstreetmap.org (403).
 */
function streetRasterStyle(): StyleSpecification {
  return {
    version: 8,
    name: 'Street',
    sources: {
      streets: {
        type: 'raster',
        tiles: ['/api/map/tiles/{z}/{x}/{y}.png'],
        tileSize: 256,
        attribution: '© OpenStreetMap contributors',
        maxzoom: 19,
      },
    },
    layers: [{ id: 'streets', type: 'raster', source: 'streets' }],
  };
}

/**
 * Prefer VITE_MAP_STYLE_URL when set.
 * Default: OpenFreeMap Liberty (free, no API key). Raster proxy is fallback only.
 */
function resolveMapStyle(): string | StyleSpecification {
  const fromEnv = (import.meta.env.VITE_MAP_STYLE_URL as string | undefined)?.trim();
  if (fromEnv) return fromEnv;
  return OPENFREEMAP_LIBERTY;
}

function lerp(a: number, b: number, t: number) {
  return a + (b - a) * t;
}

function prefersReducedMotion() {
  return typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

function laptopMarkup(color: string, pulse: boolean) {
  return `
    <span class="agent-ml-marker${pulse ? ' is-pulsing' : ''}" style="--marker-color:${color}">
      <span class="agent-ml-marker-ring" aria-hidden="true"></span>
      <span class="agent-ml-marker-ring agent-ml-marker-ring-delayed" aria-hidden="true"></span>
      <span class="agent-ml-marker-core">
        <svg viewBox="0 0 32 32" width="22" height="22" aria-hidden="true">
          <rect x="4" y="6" width="24" height="16" rx="2" fill="${color}"></rect>
          <rect x="6" y="8" width="20" height="12" rx="1" fill="#fff"></rect>
          <rect x="2" y="22" width="28" height="3" rx="1" fill="${color}"></rect>
          <circle cx="16" cy="14" r="1.5" fill="${color}"></circle>
        </svg>
      </span>
    </span>
  `;
}

type PopupAddress = {
  address: string;
  mapsUrl?: string;
};

function popupHtml(
  device: MapDevicePin,
  lat: number,
  lng: number,
  addressInfo?: PopupAddress | null,
) {
  const accuracy =
    device.last_accuracy_meters != null
      ? `±${Math.round(device.last_accuracy_meters)} m`
      : 'Accuracy unknown';
  const coords = `${lat.toFixed(6)}, ${lng.toFixed(6)}`;
  const addressLine =
    addressInfo == null
      ? 'Looking up exact address…'
      : addressInfo.address.trim() || 'Address unavailable';
  const mapsUrl =
    addressInfo?.mapsUrl ||
    `https://www.openstreetmap.org/?mlat=${lat.toFixed(7)}&mlon=${lng.toFixed(7)}#map=19/${lat.toFixed(7)}/${lng.toFixed(7)}`;
  return `
    <div class="agent-map-popup">
      <strong>${escapeHtml(device.asset_code || '—')}</strong>
      <div>${escapeHtml(device.employee_name || 'Unassigned')}</div>
      <div class="agent-map-popup-address">${escapeHtml(addressLine)}</div>
      <div class="agent-map-popup-coords">Exact: ${escapeHtml(coords)}</div>
      <div>${escapeHtml(device.last_location_source || 'Unknown source')} · ${escapeHtml(accuracy)}</div>
      <div>updated ${escapeHtml(formatRelativeTime(device.last_location_at))}</div>
      <a class="agent-map-popup-link" href="${escapeHtml(mapsUrl)}" target="_blank" rel="noopener noreferrer">Open exact location</a>
    </div>
  `;
}

const addressCache = new Map<string, PopupAddress>();
const addressInflight = new Map<string, Promise<PopupAddress>>();

function addressCacheKey(lat: number, lng: number) {
  return `${lat.toFixed(5)},${lng.toFixed(5)}`;
}

async function lookupAddress(lat: number, lng: number): Promise<PopupAddress> {
  const key = addressCacheKey(lat, lng);
  const cached = addressCache.get(key);
  if (cached) return cached;
  const pending = addressInflight.get(key);
  if (pending) return pending;

  const request = api<{ address: string; maps_url?: string }>(
    `/api/agent/geocode/reverse?lat=${encodeURIComponent(String(lat))}&lng=${encodeURIComponent(String(lng))}`,
  )
    .then((row) => {
      const info: PopupAddress = {
        address: (row.address || '').trim() || 'Address unavailable',
        mapsUrl: row.maps_url || undefined,
      };
      addressCache.set(key, info);
      return info;
    })
    .catch(() => {
      const fallback: PopupAddress = { address: 'Address unavailable' };
      addressCache.set(key, fallback);
      return fallback;
    })
    .finally(() => {
      addressInflight.delete(key);
    });

  addressInflight.set(key, request);
  return request;
}

function bindPopupAddress(marker: Marker, device: MapDevicePin, lat: number, lng: number) {
  const popup = marker.getPopup();
  if (!popup) return;
  const key = addressCacheKey(lat, lng);
  const cached = addressCache.get(key);
  popup.setHTML(popupHtml(device, lat, lng, cached ?? null));
  if (cached) return;
  void lookupAddress(lat, lng).then((info) => {
    const here = marker.getLngLat();
    if (addressCacheKey(here.lat, here.lng) !== key) return;
    popup.setHTML(popupHtml(device, lat, lng, info));
  });
}

function escapeHtml(value: string) {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function emptyFeatureCollection(): GeoJSON.FeatureCollection {
  return { type: 'FeatureCollection', features: [] };
}

function accuracyCollection(
  center: LngLat | null,
  radiusMeters: number | null,
): GeoJSON.FeatureCollection {
  if (!center || radiusMeters == null || radiusMeters <= 0) return emptyFeatureCollection();
  const poly = circle([center.lng, center.lat], radiusMeters / 1000, {
    steps: 64,
    units: 'kilometers',
  });
  return { type: 'FeatureCollection', features: [poly] };
}

function historyLineCollection(points: AgentLocationPoint[]): GeoJSON.FeatureCollection {
  if (points.length < 2) return emptyFeatureCollection();
  const sorted = [...points].sort((a, b) => a.recorded_at.localeCompare(b.recorded_at));
  return {
    type: 'FeatureCollection',
    features: [
      {
        type: 'Feature',
        properties: {},
        geometry: {
          type: 'LineString',
          coordinates: sorted.map((p) => [p.longitude, p.latitude]),
        },
      },
    ],
  };
}

function historyPointsCollection(points: AgentLocationPoint[]): GeoJSON.FeatureCollection {
  return {
    type: 'FeatureCollection',
    features: points.map((p) => ({
      type: 'Feature',
      properties: { event_id: p.event_id, recorded_at: p.recorded_at },
      geometry: { type: 'Point', coordinates: [p.longitude, p.latitude] },
    })),
  };
}

function ensureGeoJsonSource(map: MapLibreMap, id: string, data: GeoJSON.FeatureCollection) {
  const existing = map.getSource(id) as GeoJSONSource | undefined;
  if (existing) {
    existing.setData(data);
    return;
  }
  map.addSource(id, { type: 'geojson', data });
}

function ensureAccuracyLayers(map: MapLibreMap, color: string) {
  ensureGeoJsonSource(map, ACCURACY_SOURCE, emptyFeatureCollection());
  if (!map.getLayer(ACCURACY_FILL)) {
    map.addLayer({
      id: ACCURACY_FILL,
      type: 'fill',
      source: ACCURACY_SOURCE,
      paint: {
        'fill-color': color,
        'fill-opacity': 0.15,
      },
    });
  } else {
    map.setPaintProperty(ACCURACY_FILL, 'fill-color', color);
  }
  if (!map.getLayer(ACCURACY_LINE)) {
    map.addLayer({
      id: ACCURACY_LINE,
      type: 'line',
      source: ACCURACY_SOURCE,
      paint: {
        'line-color': color,
        'line-width': 1,
        'line-opacity': 0.55,
      },
    });
  } else {
    map.setPaintProperty(ACCURACY_LINE, 'line-color', color);
  }
}

function ensureHistoryLayers(map: MapLibreMap) {
  ensureGeoJsonSource(map, HISTORY_LINE_SOURCE, emptyFeatureCollection());
  ensureGeoJsonSource(map, HISTORY_POINTS_SOURCE, emptyFeatureCollection());
  if (!map.getLayer(HISTORY_LINE_LAYER)) {
    map.addLayer({
      id: HISTORY_LINE_LAYER,
      type: 'line',
      source: HISTORY_LINE_SOURCE,
      layout: { 'line-cap': 'round', 'line-join': 'round' },
      paint: {
        'line-color': '#5a8fb0',
        'line-width': 3,
        'line-opacity': 0.9,
      },
    });
  }
  if (!map.getLayer(HISTORY_POINTS_LAYER)) {
    map.addLayer({
      id: HISTORY_POINTS_LAYER,
      type: 'circle',
      source: HISTORY_POINTS_SOURCE,
      paint: {
        'circle-radius': 4,
        'circle-color': '#5a8fb0',
        'circle-stroke-width': 2,
        'circle-stroke-color': '#ffffff',
      },
    });
  }
}

function animateMarkerTo(marker: Marker, to: LngLat, durationMs = 500) {
  const from = marker.getLngLat();
  if (from.lng === to.lng && from.lat === to.lat) return () => undefined;
  if (prefersReducedMotion()) {
    marker.setLngLat(to);
    return () => undefined;
  }
  let frame = 0;
  const start = performance.now();
  const tick = (now: number) => {
    const t = Math.min(1, (now - start) / durationMs);
    const eased = 1 - (1 - t) * (1 - t);
    marker.setLngLat({
      lng: lerp(from.lng, to.lng, eased),
      lat: lerp(from.lat, to.lat, eased),
    });
    if (t < 1) frame = requestAnimationFrame(tick);
  };
  frame = requestAnimationFrame(tick);
  return () => cancelAnimationFrame(frame);
}

type DesiredCamera =
  | { kind: 'center'; center: [number, number]; zoom: number }
  | { kind: 'bounds'; points: LngLat[] };

function mapHasSize(map: MapLibreMap) {
  const el = map.getContainer();
  return el.clientWidth >= 40 && el.clientHeight >= 40;
}

function applyCamera(map: MapLibreMap, desired: DesiredCamera, animated: boolean) {
  if (!mapHasSize(map)) return false;
  if (desired.kind === 'center') {
    if (animated) {
      map.easeTo({
        center: desired.center,
        zoom: desired.zoom,
        duration: 500,
        essential: true,
        bearing: 0,
        pitch: 0,
      });
    } else {
      map.jumpTo({
        center: desired.center,
        zoom: desired.zoom,
        bearing: 0,
        pitch: 0,
      });
    }
    return true;
  }
  const bounds = new LngLatBounds();
  for (const p of desired.points) bounds.extend([p.lng, p.lat]);
  map.fitBounds(bounds, {
    padding: 60,
    maxZoom: STREET_ZOOM,
    duration: animated ? 500 : 0,
    essential: true,
    bearing: 0,
    pitch: 0,
  });
  return true;
}

function cameraForPoints(mode: 'fleet' | 'device', points: LngLat[]): DesiredCamera | null {
  if (points.length === 0) return null;
  if (mode === 'device' || points.length === 1) {
    return {
      kind: 'center',
      center: [points[0].lng, points[0].lat],
      zoom: STREET_ZOOM,
    };
  }
  return { kind: 'bounds', points };
}

type PinRow = {
  device: MapDevicePin;
  status: Exclude<MarkerStatus, 'sharing_off'>;
  position: LngLat;
};

function MapCanvas({
  mode,
  devices,
  history,
  showHistory,
  onToggleHistory,
  height,
}: {
  mode: 'fleet' | 'device';
  devices: MapDevicePin[];
  history: AgentLocationPoint[];
  showHistory: boolean;
  onToggleHistory: () => void;
  height: number | string;
}) {
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const markersRef = useRef<Map<string, Marker>>(new Map());
  const animCleanupsRef = useRef<Map<string, () => void>>(new Map());
  const pinsRef = useRef<PinRow[]>([]);
  const fittedSetKeyRef = useRef<string>('');
  const desiredCameraRef = useRef<DesiredCamera | null>(null);
  const [mapReady, setMapReady] = useState(false);
  const [styleReady, setStyleReady] = useState(false);
  const mapStyle = resolveMapStyle();

  const pins: PinRow[] = useMemo(() => {
    return devices
      .map((d) => ({ device: d, status: markerStatusForDevice(d) }))
      .filter((row): row is { device: MapDevicePin; status: Exclude<MarkerStatus, 'sharing_off'> } => {
        return row.status !== 'sharing_off';
      })
      .filter((row) => isValidCoord(row.device.last_latitude, row.device.last_longitude))
      .map((row) => ({
        ...row,
        position: {
          lat: row.device.last_latitude as number,
          lng: row.device.last_longitude as number,
        },
      }));
  }, [devices]);

  pinsRef.current = pins;

  const historyPins = useMemo(
    () => history.filter((p) => isValidCoord(p.latitude, p.longitude)),
    [history],
  );

  const primary = pins[0] || null;
  const pointsKey = pins.map((p) => `${p.device.server_device_id}:${p.position.lat},${p.position.lng}`).join('|');
  const deviceSetKey = pins
    .map((p) => p.device.server_device_id)
    .sort()
    .join(',');
  const accuracyKey = primary
    ? `${primary.position.lat},${primary.position.lng},${primary.device.last_accuracy_meters ?? ''},${primary.status}`
    : '';

  useEffect(() => {
    const container = containerRef.current;
    const wrapper = wrapperRef.current;
    if (!container || mapRef.current) return;

    let cancelled = false;
    let ro: ResizeObserver | null = null;
    let map: MapLibreMap | null = null;
    const timers: number[] = [];

    const startPins = pinsRef.current;
    const start = startPins[0];
    desiredCameraRef.current = cameraForPoints(
      mode,
      startPins.map((p) => p.position),
    );

    const syncCamera = (animated: boolean) => {
      if (!map || cancelled) return;
      const desired =
        desiredCameraRef.current ||
        cameraForPoints(
          mode,
          pinsRef.current.map((p) => p.position),
        );
      if (!desired) return;
      desiredCameraRef.current = desired;
      applyCamera(map, desired, animated);
    };

    const resize = () => {
      if (!map || cancelled) return;
      try {
        map.resize();
      } catch {
        return;
      }
      // Re-apply street-level camera after layout changes (fixes world-view after 0-size init).
      syncCamera(false);
    };

    const boot = () => {
      if (cancelled || mapRef.current) return;
      if (container.clientWidth < 40 || container.clientHeight < 40) {
        timers.push(window.setTimeout(boot, 50));
        return;
      }

      map = new MapLibreMap({
        container,
        style: mapStyle,
        center: start ? [start.position.lng, start.position.lat] : [72.8777, 19.076],
        zoom: STREET_ZOOM,
        minZoom: 2,
        maxZoom: 19,
        pitch: 0,
        bearing: 0,
        dragRotate: false,
        pitchWithRotate: false,
        renderWorldCopies: false,
        attributionControl: {
          compact: true,
          customAttribution: '© OpenStreetMap contributors',
        },
      });

      map.addControl(new NavigationControl({ showCompass: false }), 'top-right');
      map.addControl(
        new FullscreenControl({ container: wrapper || undefined }),
        'top-right',
      );

      const onLoad = () => {
        if (!map || cancelled) return;
        const current = pinsRef.current;
        const head = current[0];
        ensureAccuracyLayers(map, head ? STATUS_COLOR[head.status] : STATUS_COLOR.live);
        ensureHistoryLayers(map);
        setStyleReady(true);
        fittedSetKeyRef.current = current
          .map((p) => p.device.server_device_id)
          .sort()
          .join(',');
        desiredCameraRef.current = cameraForPoints(
          mode,
          current.map((p) => p.position),
        );
        resize();
        timers.push(window.setTimeout(() => syncCamera(false), 50));
        timers.push(window.setTimeout(() => syncCamera(false), 250));
      };

      // If OpenFreeMap style fails (network/CSP), fall back once to proxied raster tiles.
      let usedRasterFallback = false;
      const onStyleError = () => {
        if (!map || cancelled || usedRasterFallback) return;
        usedRasterFallback = true;
        try {
          map.setStyle(streetRasterStyle());
        } catch {
          /* ignore */
        }
      };

      map.on('load', onLoad);
      map.once('error', onStyleError);
      mapRef.current = map;
      setMapReady(true);

      const onFullscreenChange = () => {
        requestAnimationFrame(resize);
        timers.push(window.setTimeout(resize, 120));
      };
      document.addEventListener('fullscreenchange', onFullscreenChange);
      document.addEventListener('webkitfullscreenchange', onFullscreenChange);

      ro =
        typeof ResizeObserver !== 'undefined'
          ? new ResizeObserver(() => resize())
          : null;
      if (wrapper) ro?.observe(wrapper);
      else ro?.observe(container);

      timers.push(window.setTimeout(resize, 0));
      timers.push(window.setTimeout(resize, 100));

      // Stash cleanup extras on the map instance path via closure.
      (map as unknown as { __agentCleanup?: () => void }).__agentCleanup = () => {
        document.removeEventListener('fullscreenchange', onFullscreenChange);
        document.removeEventListener('webkitfullscreenchange', onFullscreenChange);
        map?.off('load', onLoad);
      };
    };

    boot();

    const animCleanups = animCleanupsRef.current;
    const markers = markersRef.current;
    return () => {
      cancelled = true;
      for (const t of timers) window.clearTimeout(t);
      ro?.disconnect();
      const live = mapRef.current;
      if (live) {
        (live as unknown as { __agentCleanup?: () => void }).__agentCleanup?.();
      }
      for (const stop of animCleanups.values()) stop();
      animCleanups.clear();
      for (const marker of markers.values()) marker.remove();
      markers.clear();
      live?.remove();
      mapRef.current = null;
      fittedSetKeyRef.current = '';
      desiredCameraRef.current = null;
      setMapReady(false);
      setStyleReady(false);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Keep the camera tight when the fleet set changes (not on every SSE coordinate tick).
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleReady || pins.length === 0) return;
    if (fittedSetKeyRef.current === deviceSetKey) return;
    fittedSetKeyRef.current = deviceSetKey;
    const desired = cameraForPoints(
      mode,
      pins.map((p) => p.position),
    );
    desiredCameraRef.current = desired;
    map.resize();
    if (desired) applyCamera(map, desired, false);
  }, [styleReady, deviceSetKey, mode, pins]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;

    const seen = new Set<string>();
    for (const pin of pins) {
      seen.add(pin.device.server_device_id);
      let marker = markersRef.current.get(pin.device.server_device_id);
      const color = STATUS_COLOR[pin.status];
      // Always pulse so the pin is easy to spot on fleet/device maps (live/stale/offline).
      const pulse = true;

      if (!marker) {
        const el = document.createElement('button');
        el.type = 'button';
        el.className = 'agent-ml-marker-wrap';
        el.setAttribute('aria-label', pin.device.hostname || pin.device.asset_code || 'Device');
        el.innerHTML = laptopMarkup(color, pulse);

        const popup = new Popup({ offset: 22, maxWidth: '340px', closeButton: true }).setHTML(
          popupHtml(pin.device, pin.position.lat, pin.position.lng, null),
        );
        const created = new Marker({ element: el, anchor: 'bottom', pitchAlignment: 'viewport' })
          .setLngLat([pin.position.lng, pin.position.lat])
          .setPopup(popup)
          .addTo(map);
        markersRef.current.set(pin.device.server_device_id, created);
        bindPopupAddress(created, pin.device, pin.position.lat, pin.position.lng);
      } else {
        const el = marker.getElement();
        el.innerHTML = laptopMarkup(color, pulse);
        const prev = marker.getLngLat();
        if (prev.lng !== pin.position.lng || prev.lat !== pin.position.lat) {
          animCleanupsRef.current.get(pin.device.server_device_id)?.();
          const stop = animateMarkerTo(marker, pin.position, 500);
          animCleanupsRef.current.set(pin.device.server_device_id, stop);
        }
        bindPopupAddress(marker, pin.device, pin.position.lat, pin.position.lng);
      }
    }

    for (const [id, marker] of markersRef.current) {
      if (!seen.has(id)) {
        animCleanupsRef.current.get(id)?.();
        animCleanupsRef.current.delete(id);
        marker.remove();
        markersRef.current.delete(id);
      }
    }
  }, [pins, mapReady, pointsKey]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleReady) return;
    const color = primary ? STATUS_COLOR[primary.status] : STATUS_COLOR.live;
    ensureAccuracyLayers(map, color);
    const radius =
      mode === 'device' && primary?.device.last_accuracy_meters != null
        ? primary.device.last_accuracy_meters
        : null;
    const data = accuracyCollection(primary?.position ?? null, radius);
    (map.getSource(ACCURACY_SOURCE) as GeoJSONSource | undefined)?.setData(data);
  }, [styleReady, mode, accuracyKey, primary]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleReady) return;
    ensureHistoryLayers(map);
    const lineData = showHistory ? historyLineCollection(historyPins) : emptyFeatureCollection();
    const pointData = showHistory ? historyPointsCollection(historyPins) : emptyFeatureCollection();
    (map.getSource(HISTORY_LINE_SOURCE) as GeoJSONSource | undefined)?.setData(lineData);
    (map.getSource(HISTORY_POINTS_SOURCE) as GeoJSONSource | undefined)?.setData(pointData);
  }, [styleReady, showHistory, historyPins]);

  function centerOnDevice() {
    const map = mapRef.current;
    if (!map) return;
    const desired = cameraForPoints(
      mode,
      pins.map((p) => p.position),
    );
    desiredCameraRef.current = desired;
    map.resize();
    if (desired) applyCamera(map, desired, true);
  }

  return (
    <div ref={wrapperRef} className="agent-map" style={{ height }}>
      <div ref={containerRef} className="agent-map-canvas" role="presentation" />
      <div className="agent-map-controls agent-map-controls-history" role="toolbar" aria-label="Map controls">
        {historyPins.length > 0 ? (
          <button
            type="button"
            className={`btn compact${showHistory ? ' primary' : ''}`}
            onClick={onToggleHistory}
          >
            History trail
          </button>
        ) : null}
      </div>
      <button
        type="button"
        className="btn compact agent-map-center-btn"
        onClick={centerOnDevice}
        disabled={pins.length === 0}
      >
        Center on device
      </button>
    </div>
  );
}

export default function AgentMap({
  devices = [],
  history = [],
  emptyMessage,
  emptyTitle,
  height = 420,
  showHistoryDefault = false,
  sharingOff = false,
  mode = 'fleet',
}: {
  devices?: MapDevicePin[];
  history?: AgentLocationPoint[];
  selectedEventId?: string | null;
  emptyMessage?: string;
  emptyTitle?: string;
  height?: number;
  allowFullscreen?: boolean;
  showHistoryDefault?: boolean;
  sharingOff?: boolean;
  compactControls?: boolean;
  mode?: 'fleet' | 'device';
}) {
  const [showHistory, setShowHistory] = useState(showHistoryDefault);

  const devicePins = useMemo(
    () =>
      devices.filter(
        (d) =>
          isValidCoord(d.last_latitude, d.last_longitude) &&
          markerStatusForDevice(d) !== 'sharing_off',
      ),
    [devices],
  );

  if (sharingOff) {
    return (
      <div className="agent-map-empty" style={{ minHeight: height }}>
        <div className="agent-map-empty-card">
          <strong>Location sharing is off</strong>
          <p className="muted">
            Map is hidden while location reporting is disabled by consent, permission, or policy.
          </p>
        </div>
      </div>
    );
  }

  if (devicePins.length === 0) {
    return (
      <div className="agent-map-empty" style={{ minHeight: height }}>
        <div className="agent-map-empty-card">
          <strong>{emptyTitle || 'No valid location on the map'}</strong>
          <p>{emptyMessage || 'No accepted latitude/longitude has been received yet.'}</p>
        </div>
      </div>
    );
  }

  return (
    <MapCanvas
      mode={mode}
      devices={devices}
      history={history}
      showHistory={showHistory}
      onToggleHistory={() => setShowHistory((v) => !v)}
      height={height}
    />
  );
}
