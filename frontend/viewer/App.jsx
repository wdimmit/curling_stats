/* The viewer.
 *
 * React owns what the charter is looking at. A plain module owns what the
 * server has (runtime/overridesStore). Refs own what the pointer is doing
 * (runtime/dragStore) and the video (runtime/player). The split is not
 * stylistic: each of those three is a machine whose correctness does not want
 * React's scheduling in the middle of it.
 */
import {
  useCallback, useEffect, useLayoutEffect, useMemo, useReducer, useRef, useState,
  useSyncExternalStore,
} from "react";
import {
  PHONE_QUERY, TABLET_QUERY, TABLETDELIVERYBOX, TABLETSPEEDBOX,
  buildGameView, chartedNotice, cumulativeThinking, cursor as cursorOf, endKey, flagPlace,
  gatherStats, gatherThinking, formatWarning,
  identity, isBlank, isGraded, liveGame, nextBlankAfter, chartedNext, blankQueue, peekMode,
  renumberNotice, shotLink, shotVideo, videoShift, overrides as edit,
  stepRock, parseHash, formatHash, cursorFromHash, withHash, teamNames, typedTeamNames, shortOf,
  shotClipName, shotClipsOffered, bundledClip, houseImageCaption, houseImageName, endChoices, switchedEnds,
  chartSwapOff, endIdentity, restPassed,
} from "../core/index.mjs";
import { shotToTry, encodeTry, tryFromUrl } from "../core/tryshot.mjs";
import { accountsOn, whoIsSignedIn } from "../runtime/auth.mjs";
import { saveSwitchedEnds } from "../runtime/switched.mjs";
import * as store from "../runtime/overridesStore.mjs";
import * as player from "../runtime/player.mjs";
import * as wideStore from "../runtime/wide.mjs";
import * as tabletStore from "../runtime/tablet.mjs";
import { writeBodyState } from "../runtime/bodyState.mjs";
import { loadPrefs, savePrefs, saveCursor } from "../runtime/prefs.mjs";
import { houseImage, keepImage } from "../runtime/houseImage.mjs";
import { House } from "./House.jsx";
import { DeskDetail } from "./Detail.jsx";
import { ChartPanel, EndBox, GradingBar } from "./ChartPanel.jsx";
import { FiguresCard, LineCard } from "./Side.jsx";
import { Report } from "./Report.jsx";
import { FlagDialog } from "./Flag.jsx";
import { PlayedDialog } from "./Played.jsx";
import { TeamsDialog } from "./Teams.jsx";
import { ShotClipDialog } from "./ShotClip.jsx";
import { DeliveryDialog, typeName } from "./DeliveryDialog.jsx";
import { ThinkingDialog } from "./ThinkingDialog.jsx";
import { EndDialog } from "./EndDialog.jsx";
import { Watch } from "./Watch.jsx";
import { ViewOnly } from "./ViewOnly.jsx";
import { useSwipe } from "./Pager.jsx";
import { SlideDialog } from "./SlideDialog.jsx";

const phone = () => matchMedia(PHONE_QUERY).matches;
const tabletNow = () => matchMedia(TABLET_QUERY).matches;

const GEAR = (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} aria-hidden="true">
    <circle cx="12" cy="12" r="3" />
    <path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z" />
  </svg>
);

/* The portrait iPad's "open the house large" (spec 2026-10-16 §4). */
const OPEN_LARGE = (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2}
       aria-hidden="true"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7" /></svg>
);

/* The rock a hash names, in the game as it is now charted. The hash is written
 * from the view with the overrides applied, so it is read back against the
 * same: after a rock is moved under Order, its number in a link is its new
 * number, not the one the detector gave it. */
function linked(doc, hash) {
  const ov = store.getOverrides();
  return cursorFromHash(hash, gi => buildGameView(doc, gi, ov), doc.games.length);
}

function reducer(s, a) {
  switch (a.type) {
    case "goTo":
      return { ...s, ei: a.ei, si: a.si, selStone: null,
               notice: a.notice !== undefined ? a.notice : s.notice };
    case "stone":  return { ...s, selStone: a.i };
    case "set":    return { ...s, ...a.patch };
    default:       return s;
  }
}

export function App({ doc, config, cursor, reload }) {
  const [ui, dispatch] = useReducer(reducer, null, () => {
    const prefs = loadPrefs();
    const hash = parseHash(location.hash);
    // A link names its rock; failing that, where this tab last was. A hash or
    // session cursor naming a rock the document no longer has is ignored --
    // the session's cursor is checked against the built view the same way.
    // store.start has already run (main.jsx), so the overrides are in.
    const link = linked(doc, hash);
    const savedView = cursor && doc.games[cursor.gi]
      ? buildGameView(doc, cursor.gi, store.getOverrides()) : null;
    const saved = savedView?.ends[cursor.ei]?.shots[cursor.si] ? cursor : null;
    return {
      gi: 0, ei: 0, si: 0, selStone: null, placeColor: "red", openGroup: null,
      sheet: "peek", houseMode: "", menu: undefined, reporting: false, flagging: null, playing: null,
      naming: null, clipping: null, delivering: null, thinking: false, ending: null, prefs: false,
      sliding: null, notice: null,
      following: true,
      // A link or a restored session names a rock the video is not at yet:
      // seen once, on mount, to seek the player there (below). Not a pref
      // and not part of the saved cursor -- it says nothing once used.
      restored: !!(link ?? saved),
      ...prefs,
      ...(link ?? saved ?? {}),
      tab: hash.tab ?? prefs.tab,
    };
  });

  const overrides = useSyncExternalStore(store.subscribe, store.getOverrides);
  const status = useSyncExternalStore(store.subscribe, store.getStatus);
  // Which desktop layout (spec 2026-10-15): by the stylesheet's own query.
  const wide = useSyncExternalStore(wideStore.subscribe, wideStore.isWide);
  // The portrait iPad (spec 2026-10-16), the same way. It takes the wide
  // layout's pieces but the line chart: `desk` is either.
  const tablet = useSyncExternalStore(tabletStore.subscribe, tabletStore.isTablet);
  const desk = wide || tablet;

  /* One relayout of the game, which the strip, the queue, the clock and the
   * report all read off. */
  const view = useMemo(() => buildGameView(doc, ui.gi, overrides),
                       [doc, ui.gi, overrides]);
  const { shot, raw, key: shotKey } = cursorOf(view, ui.ei, ui.si);
  const series = useMemo(() => cumulativeThinking(view), [view]);
  const stats = useMemo(() => gatherStats(view), [view]);
  const think = useMemo(() => gatherThinking(view), [view]);

  /* Where the charter is on the clock: point 0 is the origin, so the cursor is
   * every rock in the ends before this one, plus this one. */
  const here = useMemo(() => {
    let at = ui.si + 1;
    for (let i = 0; i < ui.ei && i < view.ends.length; i++)
      at += view.ends[i].shots.length;
    return at;
  }, [view, ui.ei, ui.si]);

  const bodyFlags = {
    mode: config.review ? "review" : config.readOnly ? "view" : "",
    peek: peekMode(shot), sheet: ui.sheet, house: ui.houseMode,
    menu: ui.menu, reporting: ui.reporting,
    watch: config.readOnly ? ui.tab : "",
  };

  const noticeTimer = useRef(null);
  const notify = useCallback(text => {
    dispatch({ type: "set", patch: { notice: text } });
    clearTimeout(noticeTimer.current);
    if (text) noticeTimer.current = setTimeout(
      () => dispatch({ type: "set", patch: { notice: null } }), 5000);
  }, []);

  const closeFlag = useCallback(() => dispatch({ type: "set", patch: { flagging: null } }), []);
  const closePlayed = useCallback(() => dispatch({ type: "set", patch: { playing: null } }), []);
  const closeNaming = useCallback(() => dispatch({ type: "set", patch: { naming: null } }), []);
  const closeClipping = useCallback(() => dispatch({ type: "set", patch: { clipping: null } }), []);
  const closeDelivering = useCallback(() => dispatch({ type: "set", patch: { delivering: null } }), []);
  const closeSliding = useCallback(() => dispatch({ type: "set", patch: { sliding: null } }), []);
  const closeThinking = useCallback(() => dispatch({ type: "set", patch: { thinking: false } }), []);
  const closeEnding = useCallback(() => dispatch({ type: "set", patch: { ending: null } }), []);
  // Leaving the desk layouts unmounts the two dialogs only they render, and
  // the playback gear's popover; drop their state so coming back does not
  // reopen a stale one. Only when one is open: a narrow or phone page has
  // nothing to reset.
  const wideOpen = !!(ui.delivering || ui.thinking || ui.prefs);
  useEffect(() => {
    if (!desk && wideOpen) dispatch({ type: "set", patch: { delivering: null, thinking: false, prefs: false } });
  }, [desk, wideOpen]);
  // The end at a glance is the desktop's, every desktop's: the portrait iPad
  // does not render it.
  useEffect(() => {
    if (tablet && ui.ending) dispatch({ type: "set", patch: { ending: null } });
  }, [tablet, ui.ending]);

  /* --------------------------------------------------------------- actions */

  // A shot is played from the video that shows it: the game's own, or a
  // neighbouring stream's for one thrown before this stream began or after it
  // ended (service/streamlinks); none says so over the player.
  const play = useCallback((s, autoplay) => {
    if (!s) return;
    const v = shotVideo(s, ui.leadIn, doc.source.video_id);
    if (v) player.show(v.id, v.t, autoplay);
    else if (s.video === null) player.noStream(true);
  }, [ui.leadIn, doc.source.video_id]);
  const seekTimer = useRef(null);
  const seekSoon = useCallback(s => {
    clearTimeout(seekTimer.current);
    // Holding an arrow key should not fire a seek per shot skipped over.
    seekTimer.current = setTimeout(() => play(s, ui.autoplay), 200);
  }, [play, ui.autoplay]);

  /* Pause after each rock, in every layout: the charter wants the house
     still to place it, and a viewer to read it before the next one. Watched
     closely (a quarter second) so the pause lands near the rest it is for;
     Watch's following holds the rock for as long as the video sits here. */
  useEffect(() => {
    if (!ui.pauseAfterShot) return undefined;
    let last = null;
    const id = setInterval(() => {
      const t = player.isPlaying() && player.onOwnVideo() ? player.currentTime() : null;
      if (restPassed(view, last, t)) player.pause();
      last = t;
    }, 250);
    return () => clearInterval(id);
  }, [view, ui.pauseAfterShot]);

  const goTo = useCallback((ei, si, notice) => {
    dispatch({ type: "goTo", ei, si, notice });
    const at = view.ends[ei];
    seekSoon(at?.shots[si] ?? null);
  }, [view, seekSoon]);

  const patch = useCallback(fields => {
    if (config.readOnly || !shotKey) return;
    store.apply(edit.patch(store.getOverrides(), shotKey, fields), shotKey);
  }, [config.readOnly, shotKey]);

  /* A doubles team's switch on this end. On the hosted site it is the game's
   * (Source.switched_ends), saved through its own route for whoever may
   * change the chart, signed in; answers {ok}, {signin} or {error} for the
   * End box to say. Where there is no game to keep it on -- the local viewer,
   * or accounts switched off -- it is the chart's own end-level override, as
   * it always was. */
  const setSwapped = useCallback(async (color, on) => {
    const at = view.ends[ui.ei];
    if (config.readOnly || !at || !view.format.swappable) return null;
    if (config.hosted && doc.chart?.source_id && await accountsOn()) {
      const who = await whoIsSignedIn();
      if (!who) return { signin: true };
      // One end's tick, applied to what the game holds: quick ticks on two
      // ends both land.
      const res = await saveSwitchedEnds(doc.chart.source_id, {
        path: location.pathname, color, end: endIdentity(at.end), on,
      }, who.token);
      if (!res.ok) return { error: res.error || "Could not save. Try again." };
      // A swap the chart holds itself would keep the box ticked: off too.
      const off = on ? null : chartSwapOff(store.getOverrides(), view.game, at.end, color);
      if (off) store.apply(edit.patch(store.getOverrides(), off.key, off.fields), off.key);
      await reload();
      return { ok: true };
    }
    const key = endKey(view.game, at.end);
    const cur = store.getOverrides()[key]?.roles_swapped || {};
    store.apply(edit.patch(store.getOverrides(), key,
                           { roles_swapped: { ...cur, [color]: on } }), key);
    return { ok: true };
  }, [config.readOnly, config.hosted, doc.chart, view, ui.ei, reload]);

  const setPref = useCallback(patchObj => {
    dispatch({ type: "set", patch: patchObj });
    savePrefs({ ...ui, ...patchObj });
  }, [ui]);

  // Its own callback, not just a property of `actions`: `step` and `setTab`
  // below need to call it too, and an object literal cannot see its own
  // other properties while it is being built.
  const setFollowing = useCallback(on => dispatch({ type: "set", patch: { following: on } }), []);

  const actions = useMemo(() => ({
    goTo,
    patch,
    setSwapped,
    setBusy: store.setBusy,
    rawType: () => raw?.shot_type || "unknown",
    openGroup: g => dispatch({ type: "set", patch: { openGroup: g } }),
    setType: id => patch({ shot_type: id, shot_type_source: "manual" }),
    selectStone: i => dispatch({ type: "stone", i }),
    // The rock as it is now: the video moves on under the open picture.
    openSlide: s => dispatch({ type: "set", patch: { sliding: { shot: s,
      who: [s.label || `shot ${s.number}`, typeName(s)].filter(Boolean).join(" · ") } } }),
    openHouseEditor: () => dispatch({ type: "set", patch: { houseMode: "edit" } }),
    toggleSheet: () => dispatch({ type: "set",
      patch: { sheet: ui.sheet === "open" ? "peek" : "open" } }),
    setClockOpen: open => setPref({ clockOpen: open }),
    setClockBars: bars => setPref({ clockBars: bars }),
    commitStones: stones => patch({ stones, state_known: true }),
    placeStone: stone => {
      if (!shot) return;
      const stones = [...edit.copyStones(shot), stone];
      const at = stones.length - 1;
      dispatch({ type: "stone", i: at });
      const fields = { stones, state_known: true };
      // On a blank shot the first rock of the thrower's colour is, by
      // construction, the one they just threw.
      if (isBlank(shot) && stone.color === shot.color &&
          shot.delivered_stone_index == null) fields.delivered_stone_index = at;
      patch(fields);
    },
    removeStone: i => {
      const fields = shot && edit.removeStone(shot, i);
      if (!fields) return;
      dispatch({ type: "stone", i: null });
      patch(fields);
    },
    moveBefore: value => {
      const was = shot, id = identity(was);
      const next = value === ""
        ? edit.unpatch(store.getOverrides(), shotKey, "before")
        : edit.patch(store.getOverrides(), shotKey, { before: +value });
      store.apply(next, shotKey);
      const shots = buildGameView(doc, ui.gi, next).ends[ui.ei].shots;
      const at = shots.findIndex(x => identity(x) === id);
      // Follow the shot to its new place rather than staying on its old slot.
      if (at >= 0 && at !== ui.si) dispatch({ type: "goTo", ei: ui.ei, si: at });
      notify(renumberNotice(was, at >= 0 ? shots[at] : null));
    },
    goToBar: b => { goTo(b.ei, b.si); },
    /* Watch mode. followTo moves the cursor *without* seeking: the video is
       already there -- it is what said so -- and seeking to where you already
       are would stutter the playback once a second. */
    followTo: (ei, si) => dispatch({ type: "goTo", ei, si }),
    setFollowing,
    // A step seeks the video to the new rock (goTo, via seekSoon), so
    // following should resume, the same as a tap on a Timing row: House and
    // Detail have no "Back to rock" chip to turn it on again by hand.
    step: d => { const n = stepRock(view, ui.ei, ui.si, d); if (n) { setFollowing(true); goTo(n.ei, n.si); } },
    // The pager's end picker: the end's first rock, and the video with it.
    goToEnd: ei => { if (view.ends[ei]?.shots.length) { setFollowing(true); goTo(ei, 0); } },
    setTab: tab => { setPref({ tab }); if (tab !== "timing") setFollowing(true); },
    goToBarFromReport: b => {
      // A bar in the report is still a rock you can go and watch; going there
      // closes the report rather than leaving it over the shot it just
      // took you to.
      dispatch({ type: "set", patch: { reporting: false } });
      goTo(b.ei, b.si);
    },
    // An entered score is merged into the game by the server; ask again.
    reloadDoc: reload,
  }), [goTo, patch, setSwapped, setPref, setFollowing, raw, shot, shotKey, doc, ui.gi, ui.ei, ui.si,
       ui.sheet, notify, view, reload]);

  const houseSwipe = useSwipe(d => { if (phone()) actions.step(d); });

  /* ---------------------------------------------------------------- effects */

  useLayoutEffect(() => { writeBodyState(bodyFlags); });

  useEffect(() => {
    store.setNotice(keys => notify(chartedNotice(keys)));
  }, [notify]);

  useEffect(() => { saveCursor(config.slug, { gi: ui.gi, ei: ui.ei, si: ui.si }); },
            [config.slug, ui.gi, ui.ei, ui.si]);

  /* A linked or restored rock is where the video is, not at 0:00 -- seek there
   * once, on mount, without playing: the first press of play should choose to
   * play, not spend itself catching the video up to a cursor it never asked
   * to move. Empty deps: this is a one-time reconciliation of the video with
   * the cursor the reducer was seeded with, not a response to the cursor
   * moving afterward -- that is what stepping and seekSoon are for. */
  useEffect(() => {
    if (!ui.restored) return;
    play(view.ends[ui.ei]?.shots[ui.si], false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Every surface keeps its rock in the URL, so a copied link -- or the address
  // bar -- opens where it was sent from. Only the phone's watching layout has
  // tabs, so only it names one. replaceState: stepping rocks is not history,
  // and it fires no hashchange for the listener below to answer.
  const written = useRef("");
  useEffect(() => {
    const e = view.ends[ui.ei]?.end?.number, s = view.ends[ui.ei]?.shots[ui.si]?.number;
    if (e == null || s == null) return;
    const tab = config.readOnly && phone() ? ui.tab : undefined;
    written.current = formatHash({ tab, g: ui.gi + 1, e, s });
    history.replaceState(null, "", written.current);
  }, [config.readOnly, view, ui.tab, ui.gi, ui.ei, ui.si]);

  /* A link to this chart opened in a tab already showing it changes only the
   * fragment: no reload, so nothing above runs again. Go to its rock, and put
   * the video there without playing -- the same as a link opened fresh. A
   * hash naming no rock we have leaves the cursor where it is, and the URL
   * goes back to naming it: otherwise the next Copy link would copy the
   * rock that is not there. */
  useEffect(() => {
    const onHash = () => {
      const hash = parseHash(location.hash);
      const to = linked(doc, hash);
      if (!to) {
        history.replaceState(null, "", written.current || location.pathname + location.search);
        return;
      }
      dispatch({ type: "set", patch: { ...to, selStone: null, following: true,
                                        ...(hash.tab ? { tab: hash.tab } : {}) } });
      play(buildGameView(doc, to.gi, store.getOverrides()).ends[to.ei].shots[to.si], false);
    };
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, [doc, play]);

  /* The crop is measured, so it has to be re-measured when the box changes --
   * and a rotation that leaves the phone gate or the portrait iPad's has to
   * put the editor and the sheet down, or the charter is stranded in an editor
   * whose Done button the layout it lands in never draws. Within either, a
   * resize is not a change of layout: Safari's bars coming and going resize
   * the window under an open editor, and it stays open. */
  useEffect(() => {
    const onDown = ev => {
      if (ui.menu !== "open") return;
      if (ev.target.closest("#menuBtn") || ev.target.closest("#menu")
          || ev.target.closest("#more") || ev.target.closest("#playback")) return;
      dispatch({ type: "set", patch: { menu: "" } });
    };
    addEventListener("pointerdown", onDown, true);
    return () => removeEventListener("pointerdown", onDown, true);
  }, [ui.menu]);

  useEffect(() => {
    if (!ui.prefs) return undefined;
    const onDown = ev => {
      if (ev.target.closest("#playPrefs") || ev.target.closest("#playGear")) return;
      dispatch({ type: "set", patch: { prefs: false } });
    };
    addEventListener("pointerdown", onDown, true);
    return () => removeEventListener("pointerdown", onDown, true);
  }, [ui.prefs]);

  useEffect(() => {
    let t;
    const onResize = () => {
      clearTimeout(t);
      t = setTimeout(() => {
        if (!phone() && !tabletNow() && (ui.houseMode || ui.sheet !== "peek"))
          dispatch({ type: "set", patch: { houseMode: "", sheet: "peek" } });
        else dispatch({ type: "set", patch: {} });   // re-measure
      }, 120);
    };
    addEventListener("resize", onResize);
    return () => { removeEventListener("resize", onResize); clearTimeout(t); };
  }, [ui.houseMode, ui.sheet]);

  const shots = view.ends[ui.ei]?.shots ?? [];
  const queue = blankQueue(view).items;

  /* ✔ Charted on the portrait iPad, its button's and the Enter key's (ruling
   * R14): mark the house known, then go on to the next rock after this one
   * whose house still needs charting -- the editor stays open there (goTo
   * keeps houseMode) -- or, with none left, close the editor. The desktop's
   * Mark charted and Enter keep nextBlankAfter. */
  const chartedTablet = useCallback(() => {
    patch({ state_known: true });
    const it = chartedNext(queue, view, ui.ei, ui.si);
    if (it) goTo(it.ei, it.si);
    else if (ui.houseMode === "edit") dispatch({ type: "set", patch: { houseMode: "" } });
  }, [patch, queue, view, ui.ei, ui.si, ui.houseMode, goTo]);

  useEffect(() => {
    const typing = e => {
      const el = e.target;
      return el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.isContentEditable);
    };
    const onKey = ev => {
      // Behind an open dialog -- the flag's, I played…, a score -- nothing
      // steps, grades or seeks: the keys belong to its buttons. Enter on one
      // of them would otherwise also mark the rock behind it charted.
      if (document.querySelector("dialog[open]")) return;
      if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
      if (typing(ev)) { if (ev.key === "Escape") ev.target.blur(); return; }
      switch (ev.key) {
        case "ArrowLeft":  if (ui.si > 0) goTo(ui.ei, ui.si - 1); break;
        case "ArrowRight": if (ui.si < shots.length - 1) goTo(ui.ei, ui.si + 1); break;
        case "n": { const it = nextBlankAfter(queue, ui.ei, ui.si);
                    if (it) goTo(it.ei, it.si); break; }
        case "r": dispatch({ type: "set", patch: { placeColor: "red" } }); break;
        case "y": dispatch({ type: "set", patch: { placeColor: "yellow" } }); break;
        case "t": setPref({ showTrack: !ui.showTrack }); break;
        case "v": play(shot, ui.autoplay); break;
        case "p": player.togglePlay(); break;
        case "x": if (ui.selStone !== null) actions.removeStone(ui.selStone); break;
        case "d": if (ui.selStone !== null) patch({ delivered_stone_index: ui.selStone }); break;
        case "c": if (ui.selStone !== null) {
                    const stones = edit.toggleStoneColor(shot, ui.selStone);
                    if (stones) patch({ stones, state_known: true });
                  } break;
        case "Enter": { if (tablet) { chartedTablet(); break; }
                        patch({ state_known: true });
                        const it = nextBlankAfter(queue, ui.ei, ui.si);
                        if (it) goTo(it.ei, it.si); break; }
        case "Escape": dispatch({ type: "set", patch: { reporting: false, prefs: false,
                                                        ...(wide ? { menu: "" } : {}) } }); break;
        case "0": case "1": case "2": case "3": case "4":
          patch({ user_score: +ev.key }); break;
        default: return;
      }
      ev.preventDefault();
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [ui, shots.length, queue, goTo, patch, play, shot, actions, setPref, tablet, wide, chartedTablet]);

  /* ------------------------------------------------------------------ view */

  const videoRef = useRef(null);
  useEffect(() => {
    player.mount(videoRef.current, doc.source.video_id,
                 { autoplay: () => ui.autoplay, shift: videoShift(doc) });
    // Mounted once and never torn down: YT.Player replaces the element it is
    // given with a cross-origin iframe, and a remount costs the player and
    // the seek. The phone hides it behind the editor with CSS instead.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const href = shot ? (shotLink(shot, ui.leadIn, doc.source.video_id, videoShift(doc))
                      ?? (shot.video === undefined ? shot.youtube_url : null)) : null;

  const others = view.ends[ui.ei]?.shots.filter(x => shot && identity(x) !== identity(shot)) ?? [];
  const prevBtn = (
    <button id="prev" title="Previous shot (←)" disabled={ui.si <= 0}
            onClick={() => goTo(ui.ei, ui.si - 1)}>←</button>
  );
  const nextBtn = (
    <button id="next" title="Next shot (→)" disabled={ui.si >= shots.length - 1}
            onClick={() => goTo(ui.ei, ui.si + 1)}>→</button>
  );
  const replayBtn = (
    <button id="replay" title="Replay from before the throw (v)" onClick={() => play(shot, ui.autoplay)}>↻ Replay</button>
  );
  // One button, in one place per layout: the wide control row, the portrait
  // iPad's house card (it confirms the house), or the narrow control row.
  const markBtn = (
    <button id="markCharted" hidden={config.readOnly}
            onClick={() => { if (tablet) { chartedTablet(); return; }   // the iPad's, as its Enter
                             patch({ state_known: true });
                             const it = nextBlankAfter(queue, ui.ei, ui.si);
                             if (it) goTo(it.ei, it.si); }}>{tablet ? "✔ Charted" : "✔ Mark charted (Enter)"}</button>
  );
  // The portrait iPad's way on (spec 2026-10-16 §6): the next rock, across
  // ends; it grades nothing.
  const nextRockBtn = (
    <button id="nextRock" type="button" disabled={!stepRock(view, ui.ei, ui.si, 1)}
            onClick={() => actions.step(1)}>Next rock →</button>
  );
  // The delivery opened large: the line chart's Expand and the iPad's Line & speed.
  const openDelivery = () => dispatch({ type: "set",
    patch: { delivering: shot ? { opened: Date.now(), shot } : null } });
  const labelEl = (
    <strong id="label" className="grow">
      {shot ? (shot.label || `shot ${shot.number}`) : "no shots detected"}
    </strong>
  );
  const ytLink = (
    <a id="link" target="_blank" rel="noopener" href={href}
       style={{ visibility: href ? "visible" : "hidden" }}>YouTube →</a>
  );
  const playback = (
    <div className="row" id="playback">
      <label className="chk">
        <input type="checkbox" id="autoplay" checked={ui.autoplay}
               onChange={e => setPref({ autoplay: e.target.checked })} /> play on jump
      </label>
      <label className="chk" title="Pause the video once each rock has stopped">
        <input type="checkbox" id="pauseAfter" checked={ui.pauseAfterShot}
               onChange={e => setPref({ pauseAfterShot: e.target.checked })} /> pause after each rock
      </label>
      <label className="chk" title="How long before the release each shot starts">lead-in
        <input type="number" id="leadin" min="0" max="60" step="1"
               style={{ width: 58 }} defaultValue={ui.leadIn}
               onChange={e => setPref({ leadIn: Math.max(0, +e.target.value || 0) })} />s
      </label>
    </div>
  );
  const flags = <Flags doc={doc} shot={shot} trimmed={ui.ei === 0 ? doc.chart?.ends_trimmed : 0} />;
  const shotChips = (
    <div className="shots" id="shots">
      {shots.map((sh, i) => (
        <div key={i} data-i={i} title={sh.label || ""}
             className={`shot ${sh.color} ${isBlank(sh) ? "unknown" : ""} `
                      + `${isGraded(sh) ? "graded" : ""} ${i === ui.si ? "sel" : ""}`}
             onClick={() => goTo(ui.ei, i)}>
          {isBlank(sh) ? "?" : sh.number}
        </div>
      ))}
    </div>
  );

  return (
    <>
      <Header doc={doc} config={config} ui={ui} status={status} queue={queue}
              view={view} shot={shot} dispatch={dispatch} goTo={goTo} desk={desk} tablet={tablet} wide={wide}
              ytLink={ytLink} setPref={setPref} />

      <main>
        <section className="card" id="playCard">
          {/* Zero React children: YT.Player replaces what it is given, so if
              React held a child for that slot one reconciliation would remove
              the iframe. */}
          <div className="video" id="video" ref={videoRef} />
          {desk ? (
            <>
              {/* The portrait iPad's row is the chips and replay: Next rock is
                  in the bar, Charted on the house, and the link and the
                  playback settings behind ⋯ (spec 2026-10-16 §3). */}
              {tablet ? (
                <div className="row transport" id="transport">{shotChips}{replayBtn}</div>
              ) : (
                /* Wraps at the narrow end of the wide layout, never past the
                   card: the arrows stay round the chips, replay and mark
                   charted follow while they fit, and the link and the gear
                   keep together at the right. */
                <div className="row transport" id="transport">
                  <div className="tp-rock">{prevBtn}{shotChips}{nextBtn}</div>
                  {replayBtn}{markBtn}
                  <div className="tp-end">
                    {ytLink}
                    <button id="playGear" type="button" title="Playback: play on jump, pause after each rock, lead-in"
                            aria-label="Playback settings" aria-controls="playPrefs"
                            aria-expanded={String(!!ui.prefs)}
                            onClick={() => dispatch({ type: "set", patch: { prefs: !ui.prefs } })}>{GEAR}</button>
                    {ui.prefs ? <div id="playPrefs">{playback}</div> : null}
                  </div>
                </div>
              )}
              {tablet ? playback : null}
              <GradingBar key={shotKey} shot={shot} shotKey={shotKey} openGroup={ui.openGroup}
                          readOnly={config.readOnly} others={others} notice={ui.notice} actions={actions}
                          sheets={tablet} next={tablet ? nextRockBtn : null} />
            </>
          ) : (
            <>
              <div className="row transport" id="transport">
                {prevBtn}{nextBtn}{replayBtn}{markBtn}{labelEl}{ytLink}
              </div>
              {playback}
              {flags}
              {shotChips}
            </>
          )}
        </section>

        {/* Not in the desk layouts, which draw the figures (and the wide one
            the line chart) instead (spec 2026-10-15). Elsewhere always
            mounted: CSS decides who is visible (hidden on phones). */}
        {!desk ? (
          <section className="card" id="detailCard" aria-label="Shot detail">
            <DeskDetail shot={shot} doc={doc} />
          </section>
        ) : null}

        <section className="card" id="houseCard" {...(config.readOnly ? houseSwipe : {})}
                 {...(wide && !config.readOnly ? { title: "Click the ice to add a stone, drag to move, drag off the sheet to remove." } : {})}>
          {/* The portrait iPad's card is for reading the house: Charted and
              "open it large" on top, the tools only in the editor (spec
              2026-10-16 §4). The hint is the editor's; CSS shows it there. */}
          {tablet ? (
            <div className="hc-head">
              {markBtn}
              <span className="hc-hint">Drag a stone · tap the ice to add one</span>
              <button id="houseOpen" type="button" hidden={config.readOnly} aria-label="Open the house large"
                      onClick={actions.openHouseEditor}>{OPEN_LARGE}</button>
            </div>
          ) : null}
          <div className="tools">
            <button className={`swatchbtn red${ui.placeColor === "red" ? " on" : ""}`}
                    id="pickRed" title="Place red (r)"
                    onClick={() => dispatch({ type: "set", patch: { placeColor: "red" } })} />
            <button className={`swatchbtn yellow${ui.placeColor === "yellow" ? " on" : ""}`}
                    id="pickYellow" title="Place yellow (y)"
                    onClick={() => dispatch({ type: "set", patch: { placeColor: "yellow" } })} />
            <button id="delStone" title="Delete selected stone (x)" hidden={config.readOnly}
                    disabled={ui.selStone === null}
                    onClick={() => actions.removeStone(ui.selStone)}>⌫</button>
            <button id="markThrown" title="Mark selected as the delivered stone (d)"
                    hidden={config.readOnly} disabled={ui.selStone === null}
                    onClick={() => patch({ delivered_stone_index: ui.selStone })}>◎</button>
            <span className="grow" />
            <label className="chk">
              <input type="checkbox" id="showTrack" checked={ui.showTrack}
                     onChange={e => setPref({ showTrack: e.target.checked })} /> track
            </label>
            <button id="resetShot" title="Discard manual edits to this shot"
                    hidden={config.readOnly} disabled={!(shotKey && overrides[shotKey])}
                    onClick={() => store.apply(edit.clearKey(overrides, shotKey), shotKey)}>
              Reset
            </button>
          </div>
          <House shot={shot} shotKey={shotKey} selStone={ui.selStone}
                 houseMode={ui.houseMode} showTrack={ui.showTrack}
                 readOnly={config.readOnly} placeColor={ui.placeColor}
                 bodyFlags={bodyFlags} actions={actions}
                 cropDeps={[ui.sheet, ui.houseMode, ui.ei, ui.si, ui.gi, ui.tab]} />
          <div className="housebar">
            <button id="recolour" title="Swap the selected stone's colour (c)"
                    hidden={config.readOnly}
                    onClick={() => { const st = edit.toggleStoneColor(shot, ui.selStone);
                                     if (st) patch({ stones: st, state_known: true }); }}>⇄</button>
            <button id="houseDone" hidden={config.readOnly}
                    onClick={() => dispatch({ type: "set", patch: { houseMode: "" } })}>Done</button>
          </div>
          {tablet ? (
            <p className="hc-tap" hidden={config.readOnly}>Tap the house to open it large and move stones.</p>
          ) : null}
          {!desk ? (
            <div className="muted" style={{ fontSize: 12, marginTop: 6 }}>
              Click the ice to add a stone, drag to move, drag off the sheet to remove.
            </div>
          ) : null}
        </section>

        {desk ? (
          <>
            <FiguresCard shot={shot} doc={doc} onLine={tablet ? openDelivery : null}>
              {flags}
              {view.format.swappable ? (
                <EndBox view={view} cursor={{ ei: ui.ei, si: ui.si }} config={config} actions={actions}
                        compact={tablet} />
              ) : null}
            </FiguresCard>
            {wide ? <LineCard shot={shot} doc={doc} onExpand={openDelivery} /> : null}
          </>
        ) : (
          <ChartPanel view={view} shot={shot} shotKey={shotKey}
                      cursor={{ ei: ui.ei, si: ui.si }} ui={ui} config={config}
                      series={series} here={here} notice={ui.notice} actions={actions} />
        )}
      </main>

      {/* Always mounted, like #report: CSS decides who is visible, so crossing
          the phone gate on a rotation can never reparent the player. */}
      {config.readOnly
        ? <Watch view={view} ui={ui} config={config} series={series}
                 think={think} here={here} actions={actions} />
        : null}

      <section id="report" className={ui.reporting ? "show" : undefined}>
        <Report view={view} stats={stats} think={think} series={series} actions={actions}
                config={config} open={ui.reporting} />
      </section>
      {/* Outside <main>: the phone's watch layout hides everything in it
          but #playCard, and a dialog inside a hidden parent never shows. */}
      <FlagDialog flagging={ui.flagging} onClose={closeFlag} />
      <PlayedDialog playing={ui.playing} onClose={closePlayed} onSaved={reload} />
      <TeamsDialog naming={ui.naming} onClose={closeNaming} onSaved={reload} />
      <ShotClipDialog clipping={ui.clipping} onClose={closeClipping} />
      {/* Opened from the phone's Delivery tab; here so that turning the phone,
          which hides the tabs, does not hide it while it is open. */}
      <SlideDialog sliding={ui.sliding} onClose={closeSliding} />
      {/* Both are opened only from the desk layouts, so the narrow and phone
          DOM never carries them (spec: byte-identical to before). */}
      {/* The tablet's drawing is narrower; undefined takes the dialog's own defaults. */}
      {desk ? (
        <DeliveryDialog delivering={ui.delivering} onClose={closeDelivering}
                        box={tablet ? TABLETDELIVERYBOX : undefined}
                        speedBox={tablet ? TABLETSPEEDBOX : undefined}
                        hint={tablet ? "Tap outside to close" : undefined} />
      ) : null}
      {desk ? (
        <ThinkingDialog open={ui.thinking} series={series} here={here} bars={ui.clockBars}
                        actions={actions} onClose={closeThinking} />
      ) : null}
      {tablet ? null : (
        <EndDialog ending={ui.ending} view={view} at={ui.ending?.ei === ui.ei ? ui.si : null}
                   showTrack={ui.showTrack} actions={actions} onClose={closeEnding} />
      )}
    </>
  );
}

function Flags({ doc, shot, trimmed }) {
  const flags = [];
  /* First, and about the whole game rather than this rock: the ends do not
   * look like the format they were analysed as. It lives here, not as a child
   * of <main>, because main is a grid whose areas are all spoken for on a
   * desktop -- an extra child drops to a row below the fold -- and on a phone
   * it would push the video down under the fixed house card. */
  const warning = formatWarning(doc);
  // Asked at the first end and nowhere else: "the stream opens with practice,
  // so where are those rocks?" Saying nothing would leave it looking like the
  // detector lost them. No advice on how to get them back, because there is
  // none to give: the boundary belongs to the game now, so every chart and
  // the review link alike start here.
  if (trimmed > 0)
    flags.push(`${trimmed} end${trimmed === 1 ? "" : "s"} of warm-up before the `
             + "game are not shown. This game starts at its first full end.");
  if (isBlank(shot))
    flags.push("This shot's house could not be read. Place the stones as they "
             + "were, then mark it charted — a blank here is not an empty house.");
  if (shot?.missing && typeof shot.t_guess_s === "number")
    flags.push("This rock was never seen, so the video starts at a guess — about "
             + "45 s a shot from the nearest rock that was. If it was really thrown "
             + "earlier in the end, move it under Order.");
  else if (shot?.color_inferred)
    flags.push("No new stone appeared, so the thrower comes from the alternation "
             + "rule rather than from seeing the rock arrive.");
  return (
    <div id="flags">
      {warning ? <div className="warn" id="formatWarning">{warning}</div> : null}
      {flags.map((f, i) => <div key={i} className="warn">{f}</div>)}
    </div>
  );
}

/* The portrait iPad's header is one line (spec 2026-10-16 §2): the End select,
 * Thinking and Report come out of #menu to sit just before ⋯, and the menu
 * gains the YouTube link and, on the view-only surfaces, the track toggle.
 * Everywhere else each stays where it always was. */
function Header({ doc, config, ui, status, queue, view, shot, dispatch, goTo, desk, tablet, wide, ytLink, setPref }) {
  const src = doc.source;
  // Read once: a page left open past the last day keeps its Clip until reloaded.
  const [openedAt] = useState(() => Date.now());
  const clipName = shotClipName(view, ui.ei, ui.si);
  const unplaced = view.game.ends.reduce((n, e) => n + (e.unplaced_shots || 0), 0);
  const blanks = queue.length
    ? `${queue.length} to chart →`
    : unplaced ? `${unplaced} unaccounted for` : "all charted ✓";
  const endSel = (
    <select id="end" aria-label="End" value={ui.ei}
            onChange={e => goTo(+e.target.value, 0)}>
      {view.game.ends.map((e, i) => (
        <option key={i} value={i}>{`End ${e.number} (${e.house})`}</option>
      ))}
    </select>
  );
  const thinkBtn = desk ? (
    <button id="thinkBtn" title="Thinking time, rock by rock"
            onClick={() => dispatch({ type: "set", patch: { thinking: true } })}>Thinking</button>
  ) : null;
  // Every rock's house in this end. Not on the portrait iPad, and CSS keeps
  // it out of the phone's menu: it is the desktop's (2026-10-21).
  const endBtn = tablet ? null : (
    <button id="endBtn" title="Every rock's house in this end"
            disabled={!view.ends[ui.ei]}
            onClick={() => dispatch({ type: "set", patch: { ending: { ei: ui.ei } } })}>Whole end</button>
  );
  // In the wide layout these four are behind ⋯ (2026-10-21): the header has
  // no room left for them there. Everywhere else each stays in #menu.
  const downloadBtn = (
    <button id="download" title="Save overrides.json to disk" hidden={config.readOnly}
            onClick={() => store.download()}>{wide ? "⬇ Save overrides.json" : "⬇"}</button>
  );
  // Which rocks were yours, for My shots. Only where there is a game to keep
  // it against and accounts to keep it with.
  const playedBtn = (
    <button id="playedBtn" title="Say which rocks of this game you threw"
            hidden={!config.hosted || !doc.chart?.source_id}
            onClick={() => dispatch({ type: "set", patch: { playing: {
              opened: Date.now(), sourceId: doc.chart.source_id,
              teams: teamNames(view.game), format: view.format,
              review: !!doc.chart.review,
              // A doubles pair may have switched order: the game's ends,
              // and the ones each team is already marked as switching.
              ends: endChoices(view),
              switched: { red: switchedEnds(view, "red"),
                          yellow: switchedEnds(view, "yellow") } } } })}>
      I played…
    </button>
  );
  // Who played, typed in from here as from the game list: kept on the game, so
  // it needs one, and saving needs someone signed in.
  const teamsBtn = (
    <button id="teamsBtn" title="Say who played this game"
            hidden={!config.hosted || !doc.chart?.source_id}
            onClick={() => dispatch({ type: "set", patch: { naming: {
              opened: Date.now(), sourceId: doc.chart.source_id,
              names: typedTeamNames(view.game),
              short: [...shortOf(view.format)],
              doubles: view.format.name === "doubles" } } })}>
      Teams…
    </button>
  );
  // A clip of this rock, while the game's video is kept: one already cut plays
  // at once, and asking for one needs someone signed in.
  // A static demo brings its clips with it (bundledClip): no API, no sign-in.
  const clipUrl = bundledClip(doc, clipName);
  const clipOffered = !!clipUrl || (config.hosted && !!clipName && shotClipsOffered(doc, openedAt));
  const clipBtn = (
    <button id="clipBtn" title="A clip of this rock, to watch or save"
            hidden={!clipOffered}
            onClick={() => dispatch({ type: "set", patch: { clipping: {
              opened: Date.now(), path: location.pathname, rock: clipName, url: clipUrl,
              text: flagPlace(view, ui.ei, ui.si, view.format).text } } })}>
      Clip…
    </button>
  );
  // The rock on screen on the hit simulator, in a new tab: the house it was thrown
  // into, the rock queued, what really happened shown faintly. A rock never seen
  // has no house to hand over, and a hogged one never reached it.
  const rock = view.ends[ui.ei]?.shots[ui.si];
  const tryable = config.hosted && !!rock && !rock.missing && rock.shot_type !== "hogged";
  const tryBtn = (
    <button id="tryBtn" title="Open Try a shot on this rock's house, with this shot queued"
            hidden={!tryable}
            onClick={() => {
              const prev = ui.si > 0 ? view.ends[ui.ei].shots[ui.si - 1] : null;
              const state = shotToTry(rock, {
                fromUrl: tryFromUrl(location.pathname, location.hash, doc.chart),
                label: flagPlace(view, ui.ei, ui.si, view.format).text,
                // The end's first rock is thrown into the end's start; any later one
                // into what the rock before it left, which may not be known.
                houseKnown: ui.si === 0 || (!!prev && !prev.missing && prev.state_known !== false),
              });
              if (state) window.open(`/hits/try#shot=${encodeTry(state)}`, "_blank", "noopener");
            }}>
      Try this shot
    </button>
  );
  // Whether the wide layout's ⋯ has any of them to offer.
  const more = !config.readOnly || (config.hosted && !!doc.chart?.source_id) || clipOffered || tryable;
  const reportBtn = (
    <button id="reportBtn" className={ui.reporting ? "on" : undefined}
            onClick={() => dispatch({ type: "set", patch: { reporting: !ui.reporting } })}>
      {ui.reporting ? "Close report" : "Report"}
    </button>
  );
  return (
    <header>
      <h1>{config.hosted ? <a href="/games" title="All games">curling.dimmit.net</a>
                         : "curling.dimmit.net"}</h1>
      <span className="muted" id="src">
        sheet {src.sheet ?? "?"} &middot;{" "}
        <a href={src.url} target="_blank" rel="noopener">{src.video_id}</a>
      </span>
      {desk && shot ? (
        <span id="rockName">
          <span className={`chip ${shot.color}${isBlank(shot) ? " unknown" : ""}`}>
            {isBlank(shot) ? "?" : shot.number}
          </span>
          <span className="rn-label">{shot.label || `shot ${shot.number}`}</span>
        </span>
      ) : null}
      {liveGame(doc, view.game)
        ? <span id="livePill" className="pill live"
                title="Still being played: each end appears here once it is over">live</span>
        : null}
      <span id="stoneChip" className={shot ? `chip ${shot.color} ${isBlank(shot) ? "unknown" : ""}` : "chip"}
            hidden={!shot}>{shot ? (isBlank(shot) ? "?" : shot.number) : ""}</span>
      <span className="grow" />
      <button id="blanks" className={`pill ${queue.length || unplaced ? "bad" : "ok"}`}
              title="Jump to the next shot needing charting"
              onClick={() => { const it = nextBlankAfter(queue, ui.ei, ui.si);
                               if (it) goTo(it.ei, it.si); }}>{blanks}</button>
      <span id="save" className={`pill${status.cls === "saved" ? " ok"
                                      : status.cls === "failed" ? " bad" : ""}`}
            hidden={config.readOnly}>{status.text}</span>
      {config.viewOnly ? <ViewOnly why={config.viewOnly} /> : null}
      {tablet ? <>{endSel}{thinkBtn}{reportBtn}</> : null}
      {wide && !more ? null : (
        <button id="menuBtn" title="More"
                onClick={() => dispatch({ type: "set",
                  patch: { menu: ui.menu === "open" ? "" : "open" } })}>⋯</button>
      )}
      {wide && ui.menu === "open" ? (
        <div id="more" onClick={() => dispatch({ type: "set", patch: { menu: "" } })}>
          {downloadBtn}{playedBtn}{teamsBtn}{clipBtn}{tryBtn}
        </div>
      ) : null}
      <div id="menu" onClick={() => dispatch({ type: "set", patch: { menu: "" } })}
           onChange={() => dispatch({ type: "set", patch: { menu: "" } })}>
        {tablet ? null : endSel}
        <CopyButton id="copyLink" title="Copy a link to this rock" label="Copy link"
                    text={() => location.href} />
        <CopyButton id="shareLink" title="Copy a view-only link to this rock"
                    label="View-only link"
                    text={() => withHash(doc.chart.share_url, location.hash)}
                    hidden={!(doc.chart?.share_url && !config.readOnly)} />
        {wide ? null : downloadBtn}
        {endBtn}
        {tablet ? null : <>{thinkBtn}{reportBtn}</>}
        <button id="flagBtn" title="Flag an issue with this rock" hidden={!config.hosted}
                onClick={() => {
                  // `opened` keys the dialog's form, so every opening starts fresh.
                  const at = flagPlace(view, ui.ei, ui.si, view.format);
                  if (at) dispatch({ type: "set",
                    patch: { flagging: { ...at, opened: Date.now() } } });
                }}>
          ⚑ Flag
        </button>
        {wide ? null : <>{playedBtn}{teamsBtn}{clipBtn}{tryBtn}</>}
        {/* The house as a picture to keep, from whichever tab is open. Only
            behind ⋯ -- on the phone and the portrait iPad -- which CSS decides. */}
        {shot ? (
          <button id="houseImgBtn" title="Save the house as a picture"
                  onClick={() => saveHouseImage(view, ui.ei, ui.si)}>
            Save house image
          </button>
        ) : null}
        {tablet ? ytLink : null}
        {/* A view-only surface's house has no tools on the iPad, and the track
            is the one that is a viewing preference (spec 2026-10-16 §4). */}
        {tablet && config.readOnly ? (
          <label className="chk">
            <input type="checkbox" id="trackMenu" checked={ui.showTrack}
                   onChange={e => setPref({ showTrack: e.target.checked })} /> track
          </label>
        ) : null}
      </div>
    </header>
  );
}

async function saveHouseImage(view, ei, si) {
  const svg = document.getElementById("house");
  if (!svg) return;
  try {
    await keepImage(await houseImage(svg, houseImageCaption(view, ei, si)),
                    houseImageName(view, ei, si));
  } catch {
    alert("Could not make the picture. Try again.");
  }
}

function CopyButton({ id, title, label, text, hidden }) {
  const [said, setSaid] = useReducer((_, v) => v, label);
  return (
    <button id={id} title={title} hidden={hidden} onClick={async () => {
      const value = text();
      try { await navigator.clipboard.writeText(value); setSaid("Copied ✓"); }
      catch { prompt(`${label}:`, value); }
      setTimeout(() => setSaid(label), 1500);
    }}>{said}</button>
  );
}
