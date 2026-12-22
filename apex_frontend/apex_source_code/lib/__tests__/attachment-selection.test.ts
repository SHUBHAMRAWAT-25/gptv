// Run: node --test lib/__tests__/attachment-selection.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { selectAttachments } from "@/lib/chat/attachment-selection.ts";

const f = (name: string, size = 10, lastModified = 1) => ({ name, size, lastModified });

test("accepts several files when nothing is attached yet", () => {
  const r = selectAttachments([], [f("a.pdf"), f("b.pdf"), f("c.pdf")], 5);
  assert.deepEqual(r.accepted.map((x) => x.name), ["a.pdf", "b.pdf", "c.pdf"]);
  assert.equal(r.overLimit.length, 0);
  assert.equal(r.duplicates.length, 0);
});

test("adds more files when one is already attached (the reported bug)", () => {
  const r = selectAttachments([f("a.pdf")], [f("b.pdf")], 5);
  assert.deepEqual(r.accepted.map((x) => x.name), ["b.pdf"]);
});

test("caps at the free slots and reports the rest as over limit", () => {
  const r = selectAttachments([f("a"), f("b"), f("c")], [f("d"), f("e"), f("g")], 5);
  assert.deepEqual(r.accepted.map((x) => x.name), ["d", "e"]);
  assert.deepEqual(r.overLimit.map((x) => x.name), ["g"]);
});

test("accepts nothing when already at the limit", () => {
  const r = selectAttachments([f("a"), f("b")], [f("c")], 2);
  assert.equal(r.accepted.length, 0);
  assert.deepEqual(r.overLimit.map((x) => x.name), ["c"]);
});

test("skips a file that is already attached", () => {
  const r = selectAttachments([f("a.pdf", 10, 1)], [f("a.pdf", 10, 1), f("b.pdf")], 5);
  assert.deepEqual(r.accepted.map((x) => x.name), ["b.pdf"]);
  assert.deepEqual(r.duplicates.map((x) => x.name), ["a.pdf"]);
});

test("skips a file repeated within the same batch", () => {
  const r = selectAttachments([], [f("a.pdf"), f("a.pdf")], 5);
  assert.equal(r.accepted.length, 1);
  assert.equal(r.duplicates.length, 1);
});

test("same name but different file is not a duplicate", () => {
  const r = selectAttachments([f("a.pdf", 10, 1)], [f("a.pdf", 20, 2)], 5);
  assert.equal(r.accepted.length, 1);
});

test("duplicates do not use up free slots", () => {
  const r = selectAttachments([f("a")], [f("a"), f("b")], 2);
  assert.deepEqual(r.accepted.map((x) => x.name), ["b"]);
  assert.equal(r.overLimit.length, 0);
});
