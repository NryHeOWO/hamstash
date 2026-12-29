import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
import test from "node:test";
import ts from "typescript";

const source = ts.transpileModule(
  fs.readFileSync(
    new URL("../../src/custom/jumpTarget.ts", import.meta.url),
    "utf8",
  ),
  {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
    },
  },
).outputText;

function loadJumpTarget() {
  const exports = {};
  vm.runInNewContext(source, { exports });
  return exports;
}

const sampleSeasons = {
  "Season 02": [
    { filename: "01.mkv", rel_path: "clevatess/Season 02/01.mkv" },
    { filename: "S02E01.mkv", rel_path: "clevatess/Season 02/S02E01.mkv" },
  ],
  "Season 01": [
    { filename: "01.mkv", rel_path: "clevatess/Season 01/01.mkv" },
    { filename: "S01E02.mkv", rel_path: "clevatess/Season 01/S01E02.mkv" },
  ],
};

test("resolveLibraryJumpTarget matches duplicate filename inside requested season only", () => {
  const { resolveLibraryJumpTarget } = loadJumpTarget();
  const res = resolveLibraryJumpTarget(sampleSeasons, {
    season: "Season 01",
    filename: "01.mkv",
  });
  assert.deepEqual({ ...res }, {
    episodeRelPath: "clevatess/Season 01/01.mkv",
    seasonName: "Season 01",
  });
});

test("resolveLibraryJumpTarget matches explicit S01E02 in Season 01", () => {
  const { resolveLibraryJumpTarget } = loadJumpTarget();
  const res = resolveLibraryJumpTarget(sampleSeasons, {
    season: "Season 01",
    filename: "S01E02.mkv",
  });
  assert.deepEqual({ ...res }, {
    episodeRelPath: "clevatess/Season 01/S01E02.mkv",
    seasonName: "Season 01",
  });
});

test("resolveLibraryJumpTarget does not fall through to another season when filename missing", () => {
  const { resolveLibraryJumpTarget } = loadJumpTarget();
  const res = resolveLibraryJumpTarget(sampleSeasons, {
    season: "Season 01",
    filename: "missing.mkv",
  });
  assert.deepEqual({ ...res }, {
    episodeRelPath: null,
    seasonName: "Season 01",
  });
});

test("resolveLibraryJumpTarget prefers exact relPath match including backslashes", () => {
  const { resolveLibraryJumpTarget } = loadJumpTarget();
  const res = resolveLibraryJumpTarget(sampleSeasons, {
    season: "Season 02",
    filename: "01.mkv",
    relPath: "clevatess\\Season 01\\01.mkv",
  });
  assert.deepEqual({ ...res }, {
    episodeRelPath: "clevatess/Season 01/01.mkv",
    seasonName: "Season 01",
  });
});

test("resolveLibraryJumpTarget falls back to ascending season order when season omitted", () => {
  const { resolveLibraryJumpTarget } = loadJumpTarget();
  const res = resolveLibraryJumpTarget(sampleSeasons, {
    filename: "01.mkv",
  });
  assert.deepEqual({ ...res }, {
    episodeRelPath: "clevatess/Season 01/01.mkv",
    seasonName: "Season 01",
  });
});
