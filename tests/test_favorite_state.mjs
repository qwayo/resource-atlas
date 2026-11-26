import assert from "node:assert/strict";
import test from "node:test";
import { setImmediate as nextTurn } from "node:timers/promises";
import { createFavoriteState } from "../skills/resource-atlas/assets/portal/favorite-state.mjs";

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((accept, decline) => {
    resolve = accept;
    reject = decline;
  });
  return { promise, resolve, reject };
}

function setup({ onReconcile } = {}) {
  const reads = [];
  const writes = [];
  const state = createFavoriteState({
    readCatalog() {
      const read = deferred();
      reads.push(read);
      return read.promise;
    },
    writeFavorite(request) {
      const write = deferred();
      writes.push({ request, ...write });
      return write.promise;
    },
    onReconcile,
  });
  return { state, reads, writes };
}

function resource(id, fav = false) {
  return { id, title: `资源 ${id}`, fav };
}

function catalog(...resources) {
  return { byId: new Map(resources.map(item => [item.id, item])) };
}

async function requestAt(requests, index = 0) {
  await nextTurn();
  assert.ok(requests[index], `第 ${index + 1} 个请求尚未发出`);
  return requests[index];
}

async function failWrite({ state, writes }, item, message) {
  const index = writes.length;
  const saving = state.toggle(item);
  const write = await requestAt(writes, index);
  write.reject(new Error(message));
  assert.equal((await saving).saved, false);
}

function assertConfirmed(state, item, value) {
  assert.deepEqual(state.get(item), {
    value, selected: value, pending: false, error: "", retry: false,
  });
}

test("保存中目录刷新失败仍能接受收藏写入成功", async () => {
  const { state, reads, writes } = setup();
  const item = resource("a");
  const saving = state.toggle(item);
  const write = await requestAt(writes);
  const refresh = state.loadCatalog();
  const read = await requestAt(reads);

  read.reject(new Error("目录读取失败"));
  await assert.rejects(refresh, /目录读取失败/);
  assert.deepEqual(state.get(item), {
    value: false, selected: true, pending: true, error: "", retry: false,
  });

  write.resolve({ id: "a", fav: true });
  assert.deepEqual(await saving, { saved: true, fav: true });
  assertConfirmed(state, item, true);
});

test("收藏确认后收到之前发起的旧目录时保留收藏值", async () => {
  const { state, reads, writes } = setup();
  const item = resource("a");
  const refresh = state.loadCatalog();
  const read = await requestAt(reads);
  const saving = state.toggle(item);
  const write = await requestAt(writes);
  write.resolve({ id: "a", fav: true });
  await saving;

  read.resolve(catalog(resource("a"), resource("b", true)));
  await refresh;
  assertConfirmed(state, item, true);
  assertConfirmed(state, resource("b"), true);
});

test("新收藏成功后核对目录并清除已恢复收藏的错误", async () => {
  const fixture = setup();
  const { state, reads, writes } = fixture;
  const first = resource("a");
  const next = resource("b");
  await failWrite(fixture, first, "操作日志收尾失败");
  assert.equal(state.get(first).retry, true);

  const saving = state.toggle(next);
  const write = await requestAt(writes, 1);
  write.resolve({ id: "b", fav: true });
  const read = await requestAt(reads);
  read.resolve(catalog(resource("a", true), resource("b", true)));

  assert.deepEqual(await saving, { saved: true, fav: true });
  await nextTurn();
  assert.equal(reads.length, 1);
  assertConfirmed(state, first, true);
  assertConfirmed(state, next, true);
});

test("新收藏成功后的目录核对保留目标尚未满足的错误", async () => {
  const fixture = setup();
  const { state, reads, writes } = fixture;
  const first = resource("a");
  const next = resource("b");
  await failWrite(fixture, first, "操作尚未完成");

  const saving = state.toggle(next);
  const write = await requestAt(writes, 1);
  write.resolve({ id: "b", fav: true });
  const read = await requestAt(reads);
  read.resolve(catalog(resource("a"), resource("b", true)));
  await saving;
  await nextTurn();

  assert.deepEqual(state.get(first), {
    value: false, selected: false, pending: false, error: "操作尚未完成", retry: true,
  });
  assertConfirmed(state, next, true);
});

test("手动刷新已达到取消收藏目标时仍向原目标重试", async () => {
  const fixture = setup();
  const { state, reads, writes } = fixture;
  const item = resource("a", true);
  await failWrite(fixture, item, "操作日志收尾失败");
  assert.deepEqual(writes[0].request, { id: "a", fav: false, expected: true });

  const refresh = state.loadCatalog();
  const read = await requestAt(reads);
  read.resolve(catalog(resource("a")));
  await refresh;
  assert.deepEqual(state.get(item), {
    value: false, selected: false, pending: false, error: "操作日志收尾失败", retry: true,
  });

  const retrying = state.toggle(item);
  const write = await requestAt(writes, 1);
  assert.deepEqual(write.request, { id: "a", fav: false, expected: false });
  write.resolve({ id: "a", fav: false });
  assert.deepEqual(await retrying, { saved: true, fav: false });
  assertConfirmed(state, item, false);
});

test("自动核对读取失败时保留本次写入成功并允许稍后核对", async () => {
  let notified = false;
  const fixture = setup({ onReconcile() { notified = true; } });
  const { state, reads, writes } = fixture;
  const first = resource("a");
  const next = resource("b");
  await failWrite(fixture, first, "操作日志收尾失败");

  const saving = state.toggle(next);
  const write = await requestAt(writes, 1);
  write.resolve({ id: "b", fav: true });
  const read = await requestAt(reads);
  read.reject(new Error("目录暂不可读"));
  assert.deepEqual(await saving, { saved: true, fav: true });
  await nextTurn();
  assertConfirmed(state, next, true);
  assert.equal(state.get(first).error, "操作日志收尾失败");
  assert.equal(state.get(first).retry, true);
  assert.equal(notified, false);

  const refresh = state.loadCatalog();
  const freshRead = await requestAt(reads, 1);
  freshRead.resolve(catalog(resource("a", true), resource("b", true)));
  await refresh;
  assertConfirmed(state, first, true);
  await nextTurn();
  assert.equal(notified, false);
});

test("两个资源立即显示保存中并按点击顺序写入，同一资源忽略重复点击", async () => {
  const { state, writes } = setup();
  const first = resource("a");
  const next = resource("b", true);
  const savingFirst = state.toggle(first);
  const savingNext = state.toggle(next);
  assert.deepEqual(state.get(first), {
    value: false, selected: true, pending: true, error: "", retry: false,
  });
  assert.deepEqual(state.get(next), {
    value: true, selected: false, pending: true, error: "", retry: false,
  });
  const duplicateFirst = state.toggle(resource("a"));
  const duplicateNext = state.toggle(resource("b", true));

  const firstWrite = await requestAt(writes);
  assert.equal(writes.length, 1);
  assert.deepEqual(firstWrite.request, { id: "a", fav: true, expected: false });
  firstWrite.resolve({ id: "a", fav: true });
  const nextWrite = await requestAt(writes, 1);
  assert.deepEqual(nextWrite.request, { id: "b", fav: false, expected: true });
  nextWrite.resolve({ id: "b", fav: false });

  const results = await Promise.all([savingFirst, savingNext, duplicateFirst, duplicateNext]);
  assert.deepEqual(results.map(result => result.saved), [true, true, false, false]);
  await nextTurn();
  assert.equal(writes.length, 2);
  assertConfirmed(state, first, true);
  assertConfirmed(state, next, false);
});

test("较早请求的目录晚到时保留较新目录的收藏值", async () => {
  const { state, reads } = setup();
  const item = resource("a");
  const older = state.loadCatalog();
  const newer = state.loadCatalog();

  const newRead = await requestAt(reads, 1);
  newRead.resolve(catalog(resource("a", true)));
  await newer;
  assertConfirmed(state, item, true);

  reads[0].resolve(catalog(resource("a")));
  await older;
  assertConfirmed(state, item, true);
});

test("相同资源 ID 的列表与详情对象共享保存中的反馈和失败回退", async () => {
  const { state, writes } = setup();
  const row = resource("a");
  const detail = { ...resource("a", true), title: "目录更新后的资源 A" };
  assertConfirmed(state, row, false);

  const saving = state.toggle(row);
  assert.deepEqual(state.get(detail), {
    value: false, selected: true, pending: true, error: "", retry: false,
  });

  const write = await requestAt(writes);
  write.reject(new Error("保存被拒绝"));
  assert.equal((await saving).saved, false);
  for (const item of [row, detail]) {
    assert.deepEqual(state.get(item), {
      value: false, selected: false, pending: false, error: "保存被拒绝", retry: true,
    });
  }
});

test("保存中目录读到目标值时仍等待写入确认", async () => {
  const { state, reads, writes } = setup();
  const item = resource("a");
  const saving = state.toggle(item);
  const write = await requestAt(writes);
  const refresh = state.loadCatalog();
  const read = await requestAt(reads);
  read.resolve(catalog(resource("a", true)));
  await refresh;

  assert.deepEqual(state.get(item), {
    value: false, selected: true, pending: true, error: "", retry: false,
  });
  write.resolve({ id: "a", fav: true });
  await saving;
  assertConfirmed(state, item, true);
});

for (const [reason, response] of [
  ["资源 ID 不匹配", { id: "b", fav: true }],
  ["收藏状态不匹配", { id: "a", fav: false }],
  ["收藏状态不是布尔值", { id: "a", fav: "true" }],
]) {
  test(`拒绝成功响应中的${reason}`, async () => {
    const { state, writes } = setup();
    const item = resource("a");
    const saving = state.toggle(item);
    const write = await requestAt(writes);
    write.resolve(response);

    assert.equal((await saving).saved, false);
    const { error, ...status } = state.get(item);
    assert.ok(error);
    assert.deepEqual(status, { value: false, selected: false, pending: false, retry: true });
  });
}

test("目录核对期间发生的重试失败会保留新错误", async () => {
  const fixture = setup();
  const { state, reads, writes } = fixture;
  const first = resource("a");
  const next = resource("b");
  await failWrite(fixture, first, "首次保存失败");

  const saving = state.toggle(next);
  const write = await requestAt(writes, 1);
  write.resolve({ id: "b", fav: true });
  const automaticCheck = await requestAt(reads);
  const refresh = state.loadCatalog();
  const read = await requestAt(reads, 1);
  automaticCheck.resolve(catalog(resource("a"), resource("b", true)));
  await saving;
  await nextTurn();

  await failWrite(fixture, first, "再次保存失败");
  read.resolve(catalog(resource("a", true), resource("b", true)));
  await refresh;
  assert.equal(state.get(first).error, "再次保存失败");
  assert.equal(state.get(first).retry, true);
});

test("旧自动核对晚于新目录时保留新目录的值和待重试错误", async () => {
  const fixture = setup();
  const { state, reads, writes } = fixture;
  const first = resource("a");
  const next = resource("b");
  await failWrite(fixture, first, "操作日志收尾失败");

  const saving = state.toggle(next);
  const write = await requestAt(writes, 1);
  write.resolve({ id: "b", fav: true });
  const oldCheck = await requestAt(reads);
  const refresh = state.loadCatalog();
  const freshRead = await requestAt(reads, 1);
  freshRead.resolve(catalog(resource("a"), resource("b", true)));
  await refresh;

  oldCheck.resolve(catalog(resource("a", true), resource("b", true)));
  await saving;
  await nextTurn();
  assert.deepEqual(state.get(first), {
    value: false, selected: false, pending: false, error: "操作日志收尾失败", retry: true,
  });
});

test("后台目录核对等待时已确认的收藏结束保存，后续收藏也能写入", async () => {
  const first = resource("a");
  const next = resource("b");
  const third = resource("c");
  const reconciled = deferred();
  const fixture = setup({ onReconcile() { reconciled.resolve(state.get(first)); } });
  const { state, reads, writes } = fixture;
  await failWrite(fixture, first, "操作日志收尾失败");

  const savingNext = state.toggle(next);
  const nextWrite = await requestAt(writes, 1);
  nextWrite.resolve({ id: "b", fav: true });
  const olderCheck = await requestAt(reads);
  assert.deepEqual(await Promise.race([savingNext, nextTurn()]), { saved: true, fav: true },
    "目录核对等待时，已确认的写入应返回成功");
  assertConfirmed(state, next, true);
  assert.equal(state.get(first).retry, true);

  const savingThird = state.toggle(third);
  const thirdWrite = await requestAt(writes, 2);
  thirdWrite.resolve({ id: "c", fav: true });
  const newerCheck = await requestAt(reads, 1);
  assert.deepEqual(await Promise.race([savingThird, nextTurn()]), { saved: true, fav: true });
  assertConfirmed(state, third, true);

  newerCheck.resolve(catalog(resource("a", true), resource("b", true), resource("c", true)));
  const reported = await Promise.race([reconciled.promise, nextTurn()]);
  assert.deepEqual(reported, { value: true, selected: true, pending: false, error: "", retry: false });

  olderCheck.resolve(catalog(resource("a"), resource("b", true), resource("c")));
  await nextTurn();
  assertConfirmed(state, first, true);
  assertConfirmed(state, next, true);
  assertConfirmed(state, third, true);
});

test("较新的目录核对失败后，较早发起的有效核对仍能清除旧错误", async () => {
  const fixture = setup();
  const { state, reads, writes } = fixture;
  const first = resource("a");
  await failWrite(fixture, first, "操作日志收尾失败");

  const savingNext = state.toggle(resource("b"));
  const nextWrite = await requestAt(writes, 1);
  nextWrite.resolve({ id: "b", fav: true });
  const olderCheck = await requestAt(reads);

  const third = resource("c");
  const savingThird = state.toggle(third);
  const thirdWrite = await requestAt(writes, 2);
  thirdWrite.resolve({ id: "c", fav: true });
  const newerCheck = await requestAt(reads, 1);
  newerCheck.reject(new Error("目录暂不可读"));
  assert.equal((await savingThird).saved, true);
  await nextTurn();
  assert.equal(state.get(first).error, "操作日志收尾失败");

  olderCheck.resolve(catalog(resource("a", true), resource("b", true), resource("c")));
  assert.equal((await savingNext).saved, true);
  await nextTurn();
  assertConfirmed(state, first, true);
  assertConfirmed(state, third, true);
});
