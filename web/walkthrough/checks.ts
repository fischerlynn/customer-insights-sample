import type { Locator, Page } from "@playwright/test";
import type { AxeResult } from "./recorder";

// What the look and faults parts look for on a page, worded for a product owner.

/**
 * Waits two frames, so a change of size or colour scheme has been laid out and painted, then for
 * any CSS transition it started (colours fade when the scheme changes) to end, at most 2 seconds:
 * reading colours mid-fade reports contrast no reader sees once the page has settled.
 */
export async function settle(page: Page): Promise<void> {
  await page.evaluate(
    () =>
      new Promise<void>((resolve) => {
        requestAnimationFrame(() => {
          requestAnimationFrame(() => {
            resolve();
          });
        });
      }),
  );
  await page.evaluate(async () => {
    const fading = document.getAnimations().filter((animation) => animation instanceof CSSTransition);
    await Promise.race([
      Promise.allSettled(fading.map((animation) => animation.finished)),
      new Promise((resolve) => setTimeout(resolve, 2_000)),
    ]);
  });
}

/** At most `limit` items, then how many more there were. */
function some(items: readonly string[], limit = 4): string {
  const shown = items.slice(0, limit).join("; ");
  return items.length > limit ? `${shown}; and ${String(items.length - limit)} more` : shown;
}

export interface LayoutOptions {
  /** The page's main heading must be in view without scrolling. */
  headingInView: boolean;
}

interface LayoutReport {
  pageWidth: number;
  windowWidth: number;
  windowHeight: number;
  offEdge: string[];
  clipped: string[];
  overlaps: string[];
  heading: { text: string; top: number; bottom: number } | null;
}

/** Sideways scroll, clipped or off-screen text and controls, overlaps and, if asked, the main heading out of view. */
export async function layoutProblems(page: Page, options: LayoutOptions): Promise<string[]> {
  const report = await page.evaluate((): LayoutReport => {
    window.scrollTo({ top: 0, left: 0, behavior: "instant" });
    const doc = document.documentElement;
    const windowWidth = doc.clientWidth;
    const windowHeight = window.innerHeight;

    interface Box {
      left: number;
      right: number;
      top: number;
      bottom: number;
    }
    const edges = ({ left, right, top, bottom }: Box): Box => ({ left, right, top, bottom });

    const hiddenForScreenReaders = (el: Element): boolean => el.closest(".visually-hidden, [hidden]") !== null;
    const shown = (el: Element): boolean => {
      if (hiddenForScreenReaders(el)) return false;
      if (!el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) return false;
      const rect = el.getBoundingClientRect();
      return rect.width > 1 && rect.height > 1;
    };
    const name = (el: Element): string => {
      const label =
        el.getAttribute("aria-label") ??
        (el instanceof HTMLInputElement && el.labels?.[0] ? el.labels[0].textContent : null) ??
        el.textContent;
      const text = label.replace(/\s+/g, " ").trim().slice(0, 50);
      return text === "" ? `a ${el.tagName.toLowerCase()} element` : `“${text}”`;
    };
    const scrollsSideways = (el: Element): boolean => {
      for (let parent = el.parentElement; parent && parent !== document.body; parent = parent.parentElement) {
        const overflow = getComputedStyle(parent).overflowX;
        if (overflow === "auto" || overflow === "scroll") return true;
      }
      return false;
    };

    const controls = Array.from(
      document.querySelectorAll(
        "a[href], button, input:not([type=hidden]), select, textarea, summary, h1, h2, h3, .pill",
      ),
    ).filter(shown);

    const offEdge: string[] = [];
    for (const el of controls) {
      if (scrollsSideways(el)) continue;
      const rect = el.getBoundingClientRect();
      if (rect.right > windowWidth + 1) offEdge.push(`${name(el)} runs past the right edge`);
      else if (rect.left < -1) offEdge.push(`${name(el)} starts left of the window`);
    }

    const clipped: string[] = [];
    for (const el of Array.from(document.body.querySelectorAll("*"))) {
      if (el instanceof HTMLInputElement || el instanceof HTMLSelectElement || el instanceof HTMLTextAreaElement) continue;
      if (el instanceof SVGElement || el instanceof HTMLImageElement) continue;
      if (!shown(el) || el.textContent.trim() === "") continue;
      const style = getComputedStyle(el);
      const hidesX = style.overflowX === "hidden" || style.overflowX === "clip";
      const hidesY = style.overflowY === "hidden" || style.overflowY === "clip";
      const cutX = hidesX && el.scrollWidth > el.clientWidth + 1;
      const cutY = hidesY && el.scrollHeight > el.clientHeight + 1;
      if (cutX || cutY) clipped.push(`${name(el)} is cut off`);
    }

    // What a scrolling or clipping box hides is not on screen, so it overlaps nothing outside the box.
    const visibleRects = (el: Element): Box[] => {
      let rects: Box[] = Array.from(el.getClientRects());
      for (let parent = el.parentElement; parent && parent !== document.body; parent = parent.parentElement) {
        const style = getComputedStyle(parent);
        const clip = parent.getBoundingClientRect();
        if (style.overflowX !== "visible") {
          rects = rects.map((r) => ({ ...edges(r), left: Math.max(r.left, clip.left), right: Math.min(r.right, clip.right) }));
        }
        if (style.overflowY !== "visible") {
          rects = rects.map((r) => ({ ...edges(r), top: Math.max(r.top, clip.top), bottom: Math.min(r.bottom, clip.bottom) }));
        }
      }
      return rects.filter((r) => r.right > r.left && r.bottom > r.top);
    };

    const overlaps: string[] = [];
    const boxes = controls
      .filter((el) => !el.matches("h1, h2, h3") || el.closest("a, button") === null)
      .map((el) => ({ el, rects: visibleRects(el) }));
    for (let i = 0; i < boxes.length; i += 1) {
      for (let j = i + 1; j < boxes.length; j += 1) {
        const a = boxes[i];
        const b = boxes[j];
        if (!a || !b || a.el.contains(b.el) || b.el.contains(a.el)) continue;
        const hit = a.rects.some((ra) =>
          b.rects.some(
            (rb) =>
              Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left) > 2 &&
              Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top) > 2,
          ),
        );
        if (hit) overlaps.push(`${name(a.el)} overlaps ${name(b.el)}`);
      }
    }

    const h1 = Array.from(document.querySelectorAll("h1")).find(shown);
    const box = h1?.getBoundingClientRect();
    return {
      pageWidth: doc.scrollWidth,
      windowWidth,
      windowHeight,
      offEdge,
      clipped,
      overlaps,
      heading: h1 && box ? { text: name(h1), top: Math.round(box.top), bottom: Math.round(box.bottom) } : null,
    };
  });

  const problems: string[] = [];
  if (report.pageWidth > report.windowWidth + 1) {
    problems.push(
      `The page scrolls sideways: its content is ${String(report.pageWidth)} pixels wide in a ${String(report.windowWidth)}-pixel window.`,
    );
  }
  if (report.offEdge.length > 0) problems.push(`Controls or headings do not fit the window: ${some(report.offEdge)}.`);
  if (report.clipped.length > 0) problems.push(`Text is clipped: ${some(report.clipped)}.`);
  if (report.overlaps.length > 0) problems.push(`Controls overlap: ${some(report.overlaps)}.`);
  if (report.heading === null) {
    problems.push("The page shows no main heading.");
  } else if (options.headingInView && (report.heading.top < 0 || report.heading.bottom > report.windowHeight)) {
    problems.push(
      `The main heading ${report.heading.text} is not in view without scrolling: it starts ${String(report.heading.top)} pixels down a ${String(report.windowHeight)}-pixel-high window.`,
    );
  }
  return problems;
}

/** Axe's violations in plain words, or null when there are none. */
export function axeProblem(results: readonly AxeResult[]): string | null {
  if (results.length === 0) return null;
  const items = results.map((issue) => `${issue.help} (${issue.impact}, ${String(issue.count)} places)`);
  return `The automated accessibility check found problems: ${some(items, 5)}.`;
}

export interface FocusState {
  lost: boolean;
  name: string;
  indicator: boolean;
  inView: boolean;
}

/** Where keyboard focus is now, and whether a sighted keyboard user can see it. */
export async function focusState(page: Page): Promise<FocusState> {
  return page.evaluate((): FocusState => {
    const el = document.activeElement;
    if (!el || el === document.body || el === document.documentElement) {
      return { lost: true, name: "", indicator: false, inView: false };
    }
    const style = getComputedStyle(el);
    const outline = style.outlineStyle !== "none" && parseFloat(style.outlineWidth) > 0;
    const shadow = style.boxShadow !== "none" && style.boxShadow !== "";
    const rect = el.getBoundingClientRect();
    const inView =
      rect.width > 0 && rect.height > 0 && rect.bottom > 0 && rect.right > 0 && rect.top < innerHeight && rect.left < innerWidth;
    const text = (el.getAttribute("aria-label") ?? el.textContent).replace(/\s+/g, " ").trim().slice(0, 50);
    return { lost: false, name: text === "" ? el.tagName.toLowerCase() : `“${text}”`, indicator: outline || shadow, inView };
  });
}

/** HTTP reason phrases and programmer messages a reader should never be shown. */
const RAW_ERROR =
  /\b(Bad Request|Unauthorized|Forbidden|Not Found|Method Not Allowed|Conflict|Payload Too Large|Content Too Large|Unsupported Media Type|Unprocessable (Entity|Content)|Too Many Requests|Internal Server Error|Bad Gateway|Service Unavailable|Gateway Timeout)\b|Failed to fetch|NetworkError|Load failed|TypeError|SyntaxError|Traceback|Exception\b|Request failed with status|net::ERR_|\{\s*"/;
/** Words that tell a reader what they can do next. */
const NEXT_STEP =
  /\b(try|sign in|upload|choose|check|contact|ask|wait|reload|refresh|retry|go to|go back|open|remove|add|rename|resets?|later|build|restore|use)\b/i;

/** What is wrong with a message shown to a reader: raw error text, or no hint of what to do next. */
export function messageProblems(where: string, text: string): string[] {
  const shown = text.replace(/\s+/g, " ").trim();
  const quoted = `“${shown.slice(0, 240)}${shown.length > 240 ? "…" : ""}”`;
  const problems: string[] = [];
  const raw = RAW_ERROR.exec(shown);
  if (raw) problems.push(`${where} shows raw error text (“${raw[0]}”): ${quoted}.`);
  if (!NEXT_STEP.test(shown)) problems.push(`${where} does not tell the reader what to do next: ${quoted}.`);
  return problems;
}

/** True when the page shows (almost) no text at all. */
export async function isBlank(page: Page): Promise<boolean> {
  const text = await page.evaluate(() => document.body.innerText);
  return text.trim().length < 20;
}

/** The loading indicators still on screen. */
export function spinners(page: Page): Locator {
  return page.locator(".state--loading, [aria-busy='true']");
}
