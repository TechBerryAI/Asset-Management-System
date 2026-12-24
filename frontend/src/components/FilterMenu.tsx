import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

export type FilterOption = { value: string; label: string };

const SEARCH_AFTER = 8;

export default function FilterMenu({
  label,
  value,
  options,
  onChange,
  disabled,
  compact,
}: {
  label: string;
  value: string;
  options: FilterOption[];
  onChange: (value: string) => void;
  disabled?: boolean;
  compact?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [menuPos, setMenuPos] = useState({ top: 0, left: 0, width: 220 });
  const rootRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const selected = options.find((option) => option.value === value)?.label ?? value;
  const useSearch = options.length > SEARCH_AFTER;
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return options;
    return options.filter((option) => option.label.toLowerCase().includes(q));
  }, [options, query]);

  useLayoutEffect(() => {
    if (!open || !compact) return;
    function place() {
      const box = rootRef.current?.querySelector('button')?.getBoundingClientRect();
      if (!box) return;
      const width = Math.min(320, Math.max(240, box.width));
      const left = box.right - width < 8 ? 8 : box.right - width;
      const maxH = 260;
      const spaceBelow = window.innerHeight - box.bottom - 12;
      const openUp = spaceBelow < 140 && box.top > spaceBelow;
      setMenuPos({
        top: openUp ? Math.max(8, box.top - maxH - 6) : box.bottom + 6,
        left,
        width,
      });
    }
    place();
    window.addEventListener('resize', place);
    window.addEventListener('scroll', place, true);
    return () => {
      window.removeEventListener('resize', place);
      window.removeEventListener('scroll', place, true);
    };
  }, [open, compact, filtered.length]);

  useEffect(() => {
    if (!open) {
      setQuery('');
      return;
    }
    if (useSearch) searchRef.current?.focus();
    function onPointer(event: MouseEvent) {
      const target = event.target as Node;
      if (rootRef.current?.contains(target) || listRef.current?.contains(target)) return;
      setOpen(false);
    }
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') setOpen(false);
    }
    document.addEventListener('mousedown', onPointer);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onPointer);
      document.removeEventListener('keydown', onKey);
    };
  }, [open, useSearch]);

  const list = open ? (
    <div
      ref={listRef}
      className={`filter-menu-list${compact ? ' is-portal' : ''}`}
      role="listbox"
      aria-label={label}
      style={compact ? { top: menuPos.top, left: menuPos.left, width: menuPos.width } : undefined}
    >
      {useSearch ? (
        <input
          ref={searchRef}
          className="filter-menu-search"
          value={query}
          placeholder="Type to search"
          autoComplete="off"
          onChange={(e) => setQuery(e.target.value)}
          onClick={(e) => e.stopPropagation()}
        />
      ) : null}
      {filtered.length === 0 ? (
        <p className="searchable-select-empty">No matches</p>
      ) : (
        filtered.map((option) => (
          <button
            key={option.value}
            type="button"
            role="option"
            aria-selected={option.value === value}
            className={option.value === value ? 'active' : ''}
            onClick={() => {
              setOpen(false);
              onChange(option.value);
            }}
          >
            {option.label}
          </button>
        ))
      )}
    </div>
  ) : null;

  return (
    <div className={`filter-menu${compact ? ' is-compact' : ''}`} ref={rootRef}>
      <button
        type="button"
        className={`btn filter-menu-toggle${open ? ' is-open' : ''}`}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={label}
        disabled={disabled}
        onClick={() => setOpen((next) => !next)}
      >
        <span>{label}</span>
        <strong>{selected}</strong>
      </button>
      {compact && list ? createPortal(list, document.body) : list}
    </div>
  );
}
