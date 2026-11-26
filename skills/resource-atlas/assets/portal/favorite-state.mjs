// 收藏值、保存目标和失败后的原目标由同一个 module 管理，列表与阅读器共用。
export function createFavoriteState({ readCatalog, writeFavorite, onReconcile = () => {} }) {
  const entries = new Map();
  let version = 0;
  let readSequence = 0;
  let acceptedRead = 0;
  let latestCatalog;
  let writes = Promise.resolve();

  function entryFor(resource) {
    if (!entries.has(resource.id)) {
      entries.set(resource.id, { value: resource.fav === true, pending: null, failure: null, version: 0 });
    }
    return entries.get(resource.id);
  }

  function get(resource) {
    const entry = entryFor(resource);
    return {
      value: entry.value,
      selected: entry.pending?.target ?? entry.value,
      pending: entry.pending !== null,
      error: entry.failure?.message ?? "",
      retry: entry.failure !== null,
    };
  }

  async function loadCatalog() {
    const started = version;
    const sequence = ++readSequence;
    const snapshot = await readCatalog();
    if (sequence > acceptedRead) {
      for (const resource of snapshot.byId.values()) {
        const entry = entryFor(resource);
        // 保存开始或结束后，较早发出的目录请求不能覆盖该资源的新状态。
        // 保存期间读到的值也可能只是部分写入，不能提前完成界面交接。
        if (entry.pending === null && entry.version <= started) {
          entry.value = resource.fav === true;
          const failure = entry.failure;
          if (failure?.recoveredAfter != null && failure.recoveredAfter <= started
              && entry.value === failure.target) {
            entry.failure = null;
          }
        }
      }
      acceptedRead = sequence;
      latestCatalog = snapshot;
    }
    // 后发先至的目录已被接受时，也向调用方返回较新的目录。
    for (const resource of latestCatalog.byId.values()) resource.fav = entryFor(resource).value;
    return latestCatalog;
  }

  function toggle(resource) {
    const entry = entryFor(resource);
    if (entry.pending !== null) return Promise.resolve({ saved: false });
    const target = entry.failure?.target ?? !entry.value;
    entry.pending = { target };
    entry.failure = null;
    entry.version = ++version;

    const saving = writes.then(async () => {
      // 服务端串行执行收藏并先恢复旧请求；浏览器按同一顺序发送，才能核对旧失败。
      const previousFailures = [...entries.values()].filter(item => item.failure)
        .map(item => item.failure);
      let result;
      try {
        result = await writeFavorite({ id: resource.id, fav: target, expected: entry.value });
        if (result?.id !== resource.id || result.fav !== target) {
          throw new Error("收藏保存结果无法确认，请重试原操作。");
        }
      } catch (error) {
        entry.failure = {
          target,
          message: error instanceof TypeError ? "收藏保存结果尚未确认，请确认服务仍在运行后重试。"
            : error.message || "收藏保存结果尚未确认，请重试原操作。",
          recoveredAfter: null,
        };
        entry.pending = null;
        entry.version = ++version;
        return { saved: false };
      }

      entry.value = result.fav;
      entry.pending = null;
      entry.version = ++version;
      if (previousFailures.length) {
        // 只有另一次写入完整成功，才能确认它之前的恢复及日志收尾已经结束。
        // 单独刷新目录只证明属性值，不能据此丢弃失败操作的重试目标。
        for (const failure of previousFailures) failure.recoveredAfter ??= version;
        // 核对不阻塞当前成功或后续写入；读取失败保留旧提示，供后续刷新核对。
        loadCatalog().then(onReconcile, () => {});
      }
      return { saved: true, fav: result.fav };
    });
    writes = saving.catch(() => {});
    return saving;
  }

  return { get, toggle, loadCatalog };
}
