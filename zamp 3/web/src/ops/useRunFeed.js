import { useEffect, useRef, useState } from "react";

// Polls one read-only GET and keeps the last good answer on screen when a refresh fails.
// Only polling of the run_log and the invoice list is done here. There is no realtime channel and no login.
//
// key: identifies what is watched. When it changes, the first request is made again. A null or undefined key means no polling.
// load: returns {ok, status, data} (see api.js).
// shouldStop(data): return true to stop polling, for example once a run has finished.
// A 404 stops polling and sets notFound.
export default function useRunFeed({ key, load, intervalMs, shouldStop }) {
  const loadRef = useRef(load);
  const stopRef = useRef(shouldStop);
  loadRef.current = load;
  stopRef.current = shouldStop;
  const [feed, setFeed] = useState({ data: null, error: false, notFound: false });

  useEffect(() => {
    if (key === null || key === undefined) return undefined;
    let live = true;
    let timer = null;

    const tick = async () => {
      const result = await loadRef.current();
      if (!live) return;
      if (result.ok && result.data !== null && result.data !== undefined) {
        setFeed({ data: result.data, error: false, notFound: false });
        if (stopRef.current && stopRef.current(result.data)) return;
      } else if (result.status === 404) {
        setFeed((prev) => ({ ...prev, error: false, notFound: true }));
        return;
      } else {
        setFeed((prev) => ({ ...prev, error: true }));
      }
      timer = window.setTimeout(tick, intervalMs);
    };

    tick();
    return () => {
      live = false;
      if (timer !== null) window.clearTimeout(timer);
    };
  }, [key, intervalMs]);

  return feed;
}
