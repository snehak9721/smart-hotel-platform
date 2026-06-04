import { useState, useEffect, useCallback, useRef } from 'react';
import { getAllRooms } from '../api/reservationApi';

const BASE = process.env.REACT_APP_API_BASE || 'http://localhost';

/**
 * Rooms hook — hybrid real-time strategy.
 *
 *   1. Initial REST fetch of all rooms.
 *   2. REST polling every `pollMs` (default 10 s) is always active and is
 *      the authoritative source for the full room list.
 *   3. SSE `/api/analytics/stream/rooms` is subscribed for instant single-room
 *      patches (`{ id, status, … }`). Full-list SSE snapshots are only applied
 *      when non-empty — empty snapshots are ignored so stale SSE data never
 *      wipes out good REST data.
 *
 * @param {number} pollMs - REST poll interval in ms (default 10 s)
 */
function useRooms(pollMs = 10000) {
  const [rooms,   setRooms]   = useState([]);
  const [loading, setLoading] = useState(true);
  const [error,   setError]   = useState(null);
  const [streaming, setStreaming] = useState(false);
  const [lastUpdatedId, setLastUpdatedId] = useState(null);

  const esRef     = useRef(null);
  const retryRef  = useRef(1000);
  const pollIdRef = useRef(null);
  const cancelledRef = useRef(false);

  const fetchRooms = useCallback(async () => {
    try {
      const res = await getAllRooms();
      if (cancelledRef.current) return;
      setRooms(Array.isArray(res.data) ? res.data : (res.data?.rooms ?? []));
      setError(null);
    } catch (err) {
      if (!cancelledRef.current) setError('Failed to load rooms');
    } finally {
      if (!cancelledRef.current) setLoading(false);
    }
  }, []);

  // Patch the status of a single room by id (REST) or room_number (SSE).
  // Never adds or removes rooms — REST polling is the list source of truth.
  const patchRoom = useCallback((patch) => {
    if (!patch) return;
    setRooms((prev) => {
      const idx = patch.id != null
        ? prev.findIndex((r) => r.id === patch.id)
        : prev.findIndex((r) => r.room_number === (patch.room_number ?? patch.room_id));
      if (idx === -1) return prev; // unknown room — don't mutate the list
      const next = prev.slice();
      next[idx] = { ...next[idx], ...patch };
      return next;
    });
    if (patch.id != null) setLastUpdatedId(patch.id);
  }, []);

  // Start / stop the REST poll fallback.
  const startPolling = useCallback(() => {
    if (pollIdRef.current) return;
    pollIdRef.current = setInterval(fetchRooms, pollMs);
  }, [fetchRooms, pollMs]);

  const stopPolling = useCallback(() => {
    if (pollIdRef.current) {
      clearInterval(pollIdRef.current);
      pollIdRef.current = null;
    }
  }, []);

  useEffect(() => {
    cancelledRef.current = false;

    // 1. Initial snapshot + always-on polling as source of truth.
    fetchRooms();
    startPolling();

    // 2. SSE stream for instant single-room patches.
    const connect = () => {
      if (cancelledRef.current) return;
      let es;
      try {
        es = new EventSource(`${BASE}/api/analytics/stream/rooms`);
      } catch {
        return; // polling already keeps data fresh
      }
      esRef.current = es;

      es.onopen = () => {
        setStreaming(true);
        retryRef.current = 1000;
        // Polling continues — it remains the source of truth for the full list.
      };

      es.onmessage = (evt) => {
        try {
          const payload = JSON.parse(evt.data);
          // SSE only patches status — it never replaces the room list.
          // REST polling is the sole source of truth for the list.
          if (Array.isArray(payload)) {
            payload.forEach(patchRoom);
          } else if (payload && Array.isArray(payload.rooms)) {
            payload.rooms.forEach(patchRoom);
          } else if (payload) {
            patchRoom(payload);
          }
        } catch {
          /* ignore malformed frames */
        }
      };

      es.onerror = () => {
        setStreaming(false);
        es.close();
        // Polling already running — just retry SSE with backoff.
        const delay = retryRef.current;
        retryRef.current = Math.min(delay * 2, 30000);
        setTimeout(connect, delay);
      };
    };

    connect();

    return () => {
      cancelledRef.current = true;
      esRef.current?.close();
      stopPolling();
    };
  }, [fetchRooms, patchRoom, startPolling, stopPolling]);

  return {
    rooms,
    loading,
    error,
    streaming,
    lastUpdatedId,
    refetch: fetchRooms,
  };
}

export default useRooms;
