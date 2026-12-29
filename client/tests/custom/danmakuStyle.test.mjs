import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
import test from "node:test";
import ts from "typescript";

const source = ts.transpileModule(
  fs.readFileSync(
    new URL("../../src/custom/danmakuStyle.ts", import.meta.url),
    "utf8",
  ),
  {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
    },
  },
).outputText;

function loadModule() {
  const exports = {};
  vm.runInNewContext(source, { exports });
  return exports;
}

test("normalizeDanmakuStyle applies legacy fractional values and clamps bounds", () => {
  const { normalizeDanmakuStyle } = loadModule();
  const res = normalizeDanmakuStyle(
    { font_size: 99, outline: 9, shadow: -1, density_percent: 5, horizontal_gap: 200 },
    { danmaku_font: "Noto Sans TC", danmaku_opacity: 0.75, danmaku_area: 0.4, danmaku_speed_sec: 16 },
  );
  assert.equal(res.font_name, "Noto Sans TC");
  assert.equal(res.opacity, 75);
  assert.equal(res.screen_area, 40);
  assert.equal(res.scroll_duration, 16);
  assert.equal(res.font_size, 60);
  assert.equal(res.outline, 4);
  assert.equal(res.shadow, 0);
  assert.equal(res.density_percent, 10);
  assert.equal(res.horizontal_gap, 140);
});

test("applyDanmakuPreset updates preset fields while preserving font_name and blocked_keywords", () => {
  const { DEFAULT_DANMAKU_STYLE, applyDanmakuPreset } = loadModule();
  const current = {
    ...DEFAULT_DANMAKU_STYLE,
    font_name: "Noto Sans TC",
    blocked_keywords: ["劇透"],
  };

  const clean = applyDanmakuPreset(current, "clean");
  assert.equal(clean.font_size, 30);
  assert.equal(clean.scroll_duration, 16);
  assert.equal(clean.screen_area, 40);
  assert.equal(clean.density_percent, 75);
  assert.equal(clean.bottom_mode, "hide");
  assert.equal(clean.font_name, "Noto Sans TC");
  assert.deepEqual([...clean.blocked_keywords], ["劇透"]);

  const standard = applyDanmakuPreset(current, "standard");
  assert.equal(standard.font_size, 36);
  assert.equal(standard.scroll_duration, 12);
  assert.equal(standard.screen_area, 50);
  assert.equal(standard.density_percent, 100);

  const minimal = applyDanmakuPreset(current, "minimal");
  assert.equal(minimal.font_size, 28);
  assert.equal(minimal.scroll_duration, 18);
  assert.equal(minimal.screen_area, 35);
  assert.equal(minimal.density_percent, 50);
  assert.equal(minimal.allow_color, false);
  assert.equal(minimal.top_mode, "hide");
  assert.equal(minimal.bottom_mode, "hide");
});

test("parseBlockedKeywordsInput splits delimiters, trims, and deduplicates case-insensitively", () => {
  const { parseBlockedKeywordsInput } = loadModule();
  const parsed = parseBlockedKeywordsInput(" 劇透 , spam，SPAM\n  廣告 \r\n");
  assert.deepEqual([...parsed], ["劇透", "spam", "廣告"]);
});
