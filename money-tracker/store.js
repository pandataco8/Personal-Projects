// Storage, behind one small interface so the rest of the app doesn't care where entries live:
//   store.subscribe(onEntries, onError)   store.put(id | null, data)   store.remove(id)   store.kind
// On claude.ai the page uses Claude's artifact database, private to the signed-in user.
// Anywhere else (GitHub Pages, a local file) it falls back to this browser's localStorage.
(function (root) {
  const LOCAL_KEY = "money-tracker:entries";

  function localStore() {
    let listener = () => {};
    const read = () => { try { return JSON.parse(localStorage.getItem(LOCAL_KEY)) || []; } catch { return []; } };
    const write = (list) => {
      try { localStorage.setItem(LOCAL_KEY, JSON.stringify(list)); }
      catch { throw Object.assign(new Error("Browser storage is unavailable or full."), { code: "quota_exceeded" }); }
      listener(list);
    };
    const newId = () => "e" + Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
    return {
      kind: "local",
      subscribe(onEntries) { listener = onEntries; onEntries(read()); },
      async put(id, data) { const nid = id || newId(); write(read().filter((e) => e.id !== nid).concat({ id: nid, ...data })); },
      async remove(id) { write(read().filter((e) => e.id !== id)); },
    };
  }

  function claudeStore(db, uid) {
    const col = db.collection("data/users/" + uid); // private to this user
    return {
      kind: "claude",
      subscribe(onEntries, onError) { col.onSnapshot((snap) => onEntries(snap.docs.map((d) => ({ id: d.id, ...d.data() }))), onError); },
      async put(id, data) { if (id) await col.doc(id).set(data); else await col.add(data); },
      async remove(id) { await col.doc(id).delete(); },
    };
  }

  // Resolves to the Claude store when it's available, otherwise the local one (within 10 seconds).
  async function createStore() {
    const use = root.claude && root.claude.use;
    if (!use) return localStore();
    try {
      const timeout = new Promise((resolve) => setTimeout(() => resolve([null, null]), 10000));
      const [db, user] = await Promise.race([Promise.all([root.claude.use("db"), root.claude.use("user")]), timeout]);
      if (db && user) return claudeStore(db, await user.id());
    } catch { /* fall through */ }
    return localStore();
  }

  root.createStore = createStore;
})(window);
