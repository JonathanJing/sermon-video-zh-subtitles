// What was played, as facts to report. A page calls `tick` while its audio plays; the tracker
// turns that into stretches ({from, to, rate, basis}) and hands each to `send` when it is long
// enough, when the playing stops, or when the page is about to go away. Nothing here decides
// whether the track "was heard": that is computed from everyone's stretches (fold.mjs).
//
// Two ways of measuring, and the stretch says which:
//   timeupdate     the page watched the playhead move (foreground).
//   played_ranges  the browser says it played this, and the page did not watch it (a phone with the
//                  screen off delivers few or no timeupdate events). Reported for what is missing
//                  from the watched stretches, never twice.
// Pure logic, no DOM, so it is unit-tested with node.

const same = (a, b) => Math.abs(a - b) < 0.01;

export function createListenTracker({ send, flushSeconds = 10 } = {}) {
  let open = null;             // the stretch being played: { from, to, rate }
  let reported = [];           // [from, to] already sent, merged and sorted
  let offNormal = null;        // a speed other than 1x used since the last look at the browser's ranges

  function remember(from, to) {
    const all = [...reported, [from, to]].sort((a, b) => a[0] - b[0]);
    reported = [];
    for (const [start, end] of all) {
      const last = reported[reported.length - 1];
      if (last && start <= last[1] + 0.05) last[1] = Math.max(last[1], end);
      else reported.push([start, end]);
    }
  }
  function emit(from, to, rate, basis) {
    if (!(to - from >= 0.05)) return;        // a tap on play and pause is not listening
    remember(from, to);
    send({ from: Math.round(from * 100) / 100, to: Math.round(to * 100) / 100, rate, basis });
  }
  function close() {
    if (open) emit(open.from, open.to, open.rate, "timeupdate");
    open = null;
  }

  return {
    // On every timeupdate while the audio plays.
    tick(position, rate = 1) {
      if (!Number.isFinite(position) || position < 0) return;
      if (!same(rate, 1)) offNormal = rate;
      // A jump back, or forward by more than two seconds of playing, is a seek or a gap in what the
      // page saw: the stretch ends where it was last seen. A change of speed ends it too.
      const continues = open && same(open.rate, rate) && position >= open.to && position - open.to <= 2 * Math.max(1, rate);
      if (!continues) {
        close();
        open = { from: position, to: position, rate };
        return;
      }
      open.to = position;
      if (open.to - open.from >= flushSeconds * Math.max(1, rate)) {
        close();
        open = { from: position, to: position, rate };
      }
    },
    // On pause, seeking, ended, a change of speed, and when the page is hidden or left.
    stop() { close(); },
    // The stretch not sent yet, for display: what the listener is hearing right now.
    current() { return open && open.to - open.from >= 0.05 ? { from: open.from, to: open.to, rate: open.rate, basis: "timeupdate" } : null; },
    // `ranges`: [[from, to], ...] from the audio element's `played`. Reports what the browser played
    // and the page did not watch. If any speed other than 1x was used since the last call the gap is
    // reported at that speed: the browser does not say which part was played at which.
    reconcile(ranges) {
      close();
      const rate = offNormal === null ? 1 : offNormal;
      // Less than a second is the playhead moving on after the last timeupdate, not something unwatched.
      const gap = (from, to) => { if (to - from >= 1) emit(from, to, rate, "played_ranges"); };
      for (const [from, to] of ranges) {
        let at = from;
        for (const [start, end] of reported.map(range => [...range])) {
          if (end <= at) continue;
          if (start >= to) break;
          if (start > at) gap(at, Math.min(start, to));
          at = Math.max(at, end);
        }
        if (at < to) gap(at, to);
      }
      offNormal = null;
    },
    reported: () => reported.map(range => [...range]),
  };
}

// An audio element's `played` as plain pairs.
export function playedRanges(audio) {
  const out = [], played = audio && audio.played;
  for (let i = 0; played && i < played.length; i += 1) out.push([played.start(i), played.end(i)]);
  return out;
}
