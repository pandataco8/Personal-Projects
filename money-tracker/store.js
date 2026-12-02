// Storage, behind one small interface so the rest of the app doesn't care where entries live:
//   store.subscribe(onEntries, onError)   store.put(id | null, data)   store.remove(id)   store.kind
// On claude.ai the page uses Claude's artifact database, private to the signed-in user.
// Anywhere else (GitHub Pages, a local file) it uses this browser's localStorage.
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

  // Outside claude.ai: the local store. On claude.ai: the Claude store, or an "unavailable" error.
  // On claude.ai it never falls back to localStorage, so entries can't end up stuck on one device.
  async function createStore() {
    const use = root.claude && root.claude.use;
    if (!use) return localStore();
    let db = null, user = null;
    try { [db, user] = await Promise.all([use("db"), use("user")]); } catch { /* handled below */ }
    if (!db || !user) throw Object.assign(new Error("Saved entries are unavailable."), { code: "unavailable" });
    return claudeStore(db, await user.id());
  }

  root.createStore = createStore;
})(window);
