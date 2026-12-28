/* A phone's Back closes what is open over the page, rather than leaving it.
 *
 * Opening pushes one history entry at the page's own address; Back takes it
 * off again, and so does closing any other way, or the next Back would seem to
 * do nothing. The viewer goes on writing its rock into the address meanwhile
 * (replaceState, on the entry pushed here), so the entry underneath names the
 * rock it was opened on. Going back to that one fires `hashchange`, which the
 * viewer answers by going to the rock named: so that event is kept from it,
 * and the address as it was is put back.
 *
 * The listener that keeps it is added here, as the module loads, and not when
 * something opens: a window calls its listeners in the order they were added,
 * capturing or not, and the viewer adds its own when it mounts. */
const SETTLE_MS = 500;                 // hashchange comes in a task after popstate

export function backCloser(w) {
  let holding = 0;                     // how many openings are up, or just closed
  w.addEventListener("hashchange", e => {
    if (!holding) return;
    e.stopImmediatePropagation();
    w.history.replaceState(null, "", e.oldURL);
  });
  /* Call when something opens; `onBack` closes it. Returns what to call when
   * it has closed, by Back or not. */
  return function pushBack(onBack) {
    let popped = false;
    holding++;
    w.history.pushState(null, "", w.location.href);
    const onPop = () => {
      popped = true;
      w.removeEventListener("popstate", onPop);
      w.setTimeout(() => { holding--; }, SETTLE_MS);
      onBack();
    };
    w.addEventListener("popstate", onPop);
    return () => { if (!popped) w.history.back(); };
  };
}

export const pushBack = typeof window === "undefined" || !window.history ? null : backCloser(window);
