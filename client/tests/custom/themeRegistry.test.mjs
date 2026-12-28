import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
import test from "node:test";
import ts from "typescript";

const source = ts.transpileModule(
  fs.readFileSync(
    new URL("../../src/custom/themes/registry.ts", import.meta.url),
    "utf8",
  ),
  {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
    },
  },
).outputText;

function loadRegistry(initialStorage = {}) {
  const store = new Map(Object.entries(initialStorage));
  const events = [];
  const exports = {};
  const fakeWindow = {
    localStorage: {
      getItem: (key) => (store.has(key) ? store.get(key) : null),
      setItem: (key, value) => store.set(key, String(value)),
    },
    dispatchEvent: (event) => events.push(event),
  };
  class FakeCustomEvent {
    constructor(type, init = {}) {
      this.type = type;
      this.detail = init.detail;
    }
  }
  vm.runInNewContext(source, {
    exports,
    window: fakeWindow,
    CustomEvent: FakeCustomEvent,
  });
  return { api: exports, store, events };
}

test("isValidTheme accepts built-in and GPT-chan themes and rejects unknown IDs", () => {
  const { api } = loadRegistry();
  assert.equal(api.isValidTheme("dark"), true);
  assert.equal(api.isValidTheme("light"), true);
  assert.equal(api.isValidTheme("gpt-chan"), true);
  assert.equal(api.isValidTheme("gpt-chan-dark"), true);

  assert.equal(api.isValidTheme("unknown-theme"), false);
  assert.equal(api.isValidTheme(""), false);
  assert.equal(api.isValidTheme(null), false);
  assert.equal(api.isValidTheme(undefined), false);
  assert.equal(api.isValidTheme(123), false);
});

test("resolveTheme falls back on invalid stored ID and preserves valid switching back to dark/light", () => {
  const { api } = loadRegistry();
  assert.equal(api.resolveTheme("gpt-chan"), "gpt-chan");
  assert.equal(api.resolveTheme("gpt-chan-dark"), "gpt-chan-dark");
  assert.equal(api.resolveTheme("light"), "light");
  assert.equal(api.resolveTheme("dark"), "dark");

  // Invalid stored ID falls back to dark (or valid provided fallback).
  assert.equal(api.resolveTheme("removed-theme"), "dark");
  assert.equal(api.resolveTheme(null), "dark");
  assert.equal(api.resolveTheme("bad-id", "light"), "light");
  assert.equal(api.resolveTheme("bad-id", "also-bad"), "dark");
});

test("clampWallpaperOpacity enforces 0.06..0.35 boundaries and rejects non-finite numbers", () => {
  const { api } = loadRegistry();
  assert.equal(api.clampWallpaperOpacity(0), 0.06);
  assert.equal(api.clampWallpaperOpacity(-1), 0.06);
  assert.equal(api.clampWallpaperOpacity(0.06), 0.06);
  assert.equal(api.clampWallpaperOpacity(0.2), 0.2);
  assert.equal(api.clampWallpaperOpacity(0.35), 0.35);
  assert.equal(api.clampWallpaperOpacity(0.9), 0.35);
  assert.equal(api.clampWallpaperOpacity(Number.NaN), api.DEFAULT_THEME_OPTIONS.wallpaperOpacity);
  assert.equal(api.clampWallpaperOpacity(Number.POSITIVE_INFINITY), api.DEFAULT_THEME_OPTIONS.wallpaperOpacity);
});

test("loadThemeOptions and saveThemeOptions persist clamped values and emit update event", () => {
  const { api, store, events } = loadRegistry({
    "custom-theme-options": JSON.stringify({
      wallpaperEnabled: false,
      wallpaperOpacity: 5,
      mascotEnabled: true,
      mascotPose: "invalid-pose",
    }),
  });
  assert.deepEqual({ ...api.loadThemeOptions() }, {
    wallpaperEnabled: false,
    wallpaperOpacity: 0.35,
    mascotEnabled: true,
    mascotPose: "idle",
  });

  const saved = api.saveThemeOptions({
    wallpaperEnabled: true,
    wallpaperOpacity: 0.01,
    mascotPose: "coffee",
  });
  assert.deepEqual({ ...saved }, {
    wallpaperEnabled: true,
    wallpaperOpacity: 0.06,
    mascotEnabled: true,
    mascotPose: "coffee",
  });
  assert.deepEqual(JSON.parse(store.get(api.THEME_OPTIONS_KEY)), { ...saved });
  assert.equal(events.length, 1);
  assert.equal(events[0].type, api.THEME_OPTIONS_EVENT);
  assert.deepEqual({ ...events[0].detail }, { ...saved });
});

test("gpt-chan theme CSS keeps translucent header/sticky/thead rules scoped away from :root and light", () => {
  const css = fs.readFileSync(
    new URL("../../src/custom/themes/gpt-chan/theme.css", import.meta.url),
    "utf8",
  );
  const component = fs.readFileSync(
    new URL("../../src/custom/themes/GptChanBackdropAndMascot.tsx", import.meta.url),
    "utf8",
  );

  // Check scoped translucent rules required to prevent top wallpaper occlusion.
  assert.match(css, /main \.shrink-0\.bg-ink:not\(\.overflow-hidden\)/);
  assert.match(css, /background-color:\s*transparent/);
  assert.match(css, /var\(--gpt-chan-header-bg\)/);
  assert.match(css, /backdrop-filter:\s*none/);
  assert.match(css, /--gpt-chan-dialog-bg/);
  assert.match(css, /main \.sticky\.bg-ink/);
  assert.match(css, /thead\.bg-surface/);
  assert.match(css, /backdrop-filter:\s*blur\(/);

  // Ensure card surface translucency stays <= 0.55 on GPT-chan themes.
  const surfaceAlphas = [...css.matchAll(/--tone-surface:\s*rgba\([^)]*,\s*([0-9.]+)\)/g)].map((m) => Number(m[1]));
  assert.equal(surfaceAlphas.length, 2);
  for (const alpha of surfaceAlphas) {
    assert.equal(alpha <= 0.55, true);
  }

  // Strip comments before checking no un-scoped :root or [data-theme="light"] rules leaked in.
  const noComments = css.replace(/\/\*[\s\S]*?\*\//g, "");
  assert.equal(/:root\s*\{/.test(noComments), false);
  assert.equal(/\[data-theme="light"\]/.test(noComments), false);

  // Wallpaper must cover viewport and anchor to top.
  assert.match(component, /fixed inset-0/);
  assert.match(component, /center top/);
  assert.match(component, /object-top/);
});
