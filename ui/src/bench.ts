// Automated scroll benchmark (Spike B). Runs only when the app is launched
// with REGLYPH_BENCH_OUT; drives scrollTop from requestAnimationFrame and
// records frame intervals, blank/blurry frames and tile latencies.

import type { DocumentViewHandle } from "./canvas/DocumentView";
import { tracker } from "./canvas/tiles";

interface FrameSample { dt: number; blank: boolean; blurry: boolean }

const nextFrame = () => new Promise<number>((r) => requestAnimationFrame(r));
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

function pct(xs: number[], p: number): number {
  const s = xs.filter((x) => Number.isFinite(x)).sort((a, b) => a - b);
  if (!s.length) return NaN;
  return s[Math.min(s.length - 1, Math.round((p / 100) * (s.length - 1)))];
}

function summarise(frames: FrameSample[]) {
  const dts = frames.map((f) => f.dt);
  return {
    frames: frames.length,
    frame_ms_p50: pct(dts, 50), frame_ms_p95: pct(dts, 95), frame_ms_p99: pct(dts, 99), frame_ms_max: Math.max(...dts),
    janky_pct: (100 * dts.filter((d) => d > 25).length) / Math.max(1, dts.length), // > 1.5 frames at 60 Hz
    blank_pct: (100 * frames.filter((f) => f.blank).length) / Math.max(1, frames.length),
    blurry_pct: (100 * frames.filter((f) => f.blurry).length) / Math.max(1, frames.length),
  };
}

async function scrollAt(view: DocumentViewHandle, pxPerSec: number, seconds: number) {
  const el = view.scroller!;
  const frames: FrameSample[] = [];
  let last = await nextFrame();
  const end = last + seconds * 1000;
  let pos = el.scrollTop;
  while (true) {
    const now = await nextFrame();
    const dt = now - last;
    last = now;
    const [a, b] = view.visibleRange();
    let blank = false, blurry = false;
    for (let p = a; p <= b; p++) {
      if (!tracker.thumbs.has(p)) blank = true;
      if (!tracker.isSharp(p)) blurry = true;
    }
    frames.push({ dt, blank, blurry });
    if (now >= end) break;
    pos = Math.min(pos + (pxPerSec * dt) / 1000, el.scrollHeight - el.clientHeight);
    el.scrollTop = pos;
  }
  return summarise(frames);
}

async function timeToSharp(view: DocumentViewHandle, timeoutMs = 10000): Promise<number> {
  const t0 = performance.now();
  while (performance.now() - t0 < timeoutMs) {
    await nextFrame();
    const [a, b] = view.visibleRange();
    let ok = b >= a;
    for (let p = a; p <= b; p++) if (!tracker.isSharp(p)) ok = false;
    if (ok) return performance.now() - t0;
  }
  return NaN;
}

export async function runBench(view: DocumentViewHandle, pageCount: number, log: (m: string) => void = () => {}) {
  const el = view.scroller!;
  const firstSharp = await timeToSharp(view, 30000);
  const t0 = performance.now();
  // idle refresh-rate check
  const idle: number[] = [];
  let last = await nextFrame();
  for (let i = 0; i < 120; i++) { const n = await nextFrame(); idle.push(n - last); last = n; }

  const results: Record<string, unknown> = {
    page_count: pageCount,
    viewport_css: [el.clientWidth, el.clientHeight],
    device_pixel_ratio: window.devicePixelRatio,
    user_agent: navigator.userAgent,
    first_page_sharp_ms: firstSharp,
    idle_frame_ms_p50: pct(idle, 50),
  };
  log('read_1200pxps');
  results.read_1200pxps = await scrollAt(view, 1200, 10);
  log('skim_6000pxps');
  results.skim_6000pxps = await scrollAt(view, 6000, 10);
  log('fling_20000pxps');
  results.fling_20000pxps = await scrollAt(view, 20000, 5);
  await sleep(300);

  log('jumps');
  // random jumps (e.g. thumbnail click / page number entry)
  let seed = 42;
  const rnd = () => ((seed = (seed * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff);
  const jumps: number[] = [];
  for (let i = 0; i < 15; i++) {
    const p = Math.floor(rnd() * pageCount);
    el.scrollTop = view.pageTop(p);
    jumps.push(await timeToSharp(view));
  }
  results.jump_to_sharp_ms = { p50: pct(jumps, 50), p95: pct(jumps, 95), max: Math.max(...jumps.filter(Number.isFinite)),
    n: jumps.length, timeouts_10s: jumps.filter((j) => !Number.isFinite(j)).length, all: jumps };

  log('full document');
  // end to end: scroll the whole document top to bottom at 8000 px/s
  el.scrollTop = 0;
  await sleep(200);
  const total = el.scrollHeight - el.clientHeight;
  results.full_document = { ...(await scrollAt(view, 8000, total / 8000)), px: total };

  results.tiles = {
    requested: tracker.requested, loaded: tracker.latencies.length, errors_or_dropped: tracker.errors,
    latency_ms_p50: pct(tracker.latencies, 50), latency_ms_p95: pct(tracker.latencies, 95),
  };
  log('done');
  results.bench_seconds = (performance.now() - t0) / 1000;
  return results;
}
