/* DishaSaarthi IndexedDB store: trip packs, queued alerts, and sync metadata. */

(function (root) {
  const DB_NAME = "disha-saarthi";
  const DB_VERSION = 1;

  function openDb() {
    return new Promise((resolve, reject) => {
      const request = indexedDB.open(DB_NAME, DB_VERSION);
      request.onupgradeneeded = () => {
        const db = request.result;
        if (!db.objectStoreNames.contains("tripPacks")) {
          db.createObjectStore("tripPacks", { keyPath: "trip_id" });
        }
        if (!db.objectStoreNames.contains("alertQueue")) {
          db.createObjectStore("alertQueue", { autoIncrement: true });
        }
        if (!db.objectStoreNames.contains("meta")) {
          db.createObjectStore("meta", { keyPath: "key" });
        }
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
  }

  function tx(storeName, mode, run) {
    return openDb().then(
      (db) =>
        new Promise((resolve, reject) => {
          const transaction = db.transaction(storeName, mode);
          const store = transaction.objectStore(storeName);
          let result;
          try {
            result = run(store);
          } catch (err) {
            reject(err);
            return;
          }
          transaction.oncomplete = () => {
            db.close();
            resolve(result && result.result !== undefined ? result.result : result);
          };
          transaction.onerror = () => reject(transaction.error);
        })
    );
  }

  function requestToPromise(request) {
    return new Promise((resolve, reject) => {
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
  }

  async function withStore(storeName, mode, run) {
    const db = await openDb();
    try {
      return await new Promise((resolve, reject) => {
        const transaction = db.transaction(storeName, mode);
        const store = transaction.objectStore(storeName);
        let outcome;
        const finish = (value) => {
          outcome = value;
        };
        try {
          run(store, finish);
        } catch (err) {
          reject(err);
          return;
        }
        transaction.oncomplete = () => resolve(outcome);
        transaction.onerror = () => reject(transaction.error);
      });
    } finally {
      db.close();
    }
  }

  const store = {
    savePack(pack) {
      const record = Object.assign({}, pack, {
        downloaded_at: new Date().toISOString(),
      });
      return withStore("tripPacks", "readwrite", (s, finish) => {
        finish(requestToPromise(s.put(record)));
      }).then(() => record);
    },

    getPack(tripId) {
      return withStore("tripPacks", "readonly", (s, finish) => {
        finish(requestToPromise(s.get(tripId)));
      }).then((record) => record || null);
    },

    listPacks() {
      return withStore("tripPacks", "readonly", (s, finish) => {
        finish(requestToPromise(s.getAll()));
      }).then((records) => records || []);
    },

    deletePack(tripId) {
      return withStore("tripPacks", "readwrite", (s, finish) => {
        finish(requestToPromise(s.delete(tripId)));
      });
    },

    setManualDelay(tripId, delayMinutes) {
      return store.getPack(tripId).then((pack) => {
        if (!pack) return null;
        pack.user_delay_minutes = delayMinutes;
        pack.user_delay_updated_at = new Date().toISOString();
        return withStore("tripPacks", "readwrite", (s, finish) => {
          finish(requestToPromise(s.put(pack)));
        }).then(() => pack);
      });
    },

    enqueueAlert(payload) {
      const record = Object.assign({}, payload, {
        created_at: new Date().toISOString(),
        attempts: 0,
        last_error: null,
      });
      return withStore("alertQueue", "readwrite", (s, finish) => {
        finish(requestToPromise(s.add(record)));
      }).then((id) => Object.assign({ id }, record));
    },

    listQueuedAlerts() {
      return withStore("alertQueue", "readonly", (s, finish) => {
        finish(requestToPromise(s.getAll()));
      }).then((records) => records || []);
    },

    removeAlert(id) {
      return withStore("alertQueue", "readwrite", (s, finish) => {
        finish(requestToPromise(s.delete(id)));
      });
    },

    markAlertAttempt(id, errorText) {
      return withStore("alertQueue", "readwrite", (s, finish) => {
        const getReq = s.get(id);
        getReq.onsuccess = () => {
          const record = getReq.result;
          if (!record) return;
          record.attempts += 1;
          record.last_error = errorText || null;
          s.put(record);
        };
        finish(Promise.resolve(true));
      });
    },

    setMeta(key, value) {
      return withStore("meta", "readwrite", (s, finish) => {
        finish(requestToPromise(s.put({ key: key, value: value })));
      });
    },

    getMeta(key) {
      return withStore("meta", "readonly", (s, finish) => {
        finish(requestToPromise(s.get(key)));
      }).then((record) => (record ? record.value : null));
    },
  };

  const api = { store: store, openDb: openDb };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.DishaStore = api;
  }
})(typeof self !== "undefined" ? self : this);
