// Review snapshots are bigger than the working draft and its compact undo history.
let opening;

function store() {
  opening ??= new Promise((resolve, reject) => {
    const request = indexedDB.open("subtitle-studio", 1);
    request.onupgradeneeded = () => request.result.createObjectStore("review");
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  }).catch((error) => {
    opening = undefined;
    throw error;
  });
  return opening;
}

export async function readProjectRecord(key) {
  const database = await store();
  return new Promise((resolve, reject) => {
    const request = database.transaction("review").objectStore("review").get(key);
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

export async function writeProjectRecord(key, value) {
  const database = await store();
  await new Promise((resolve, reject) => {
    const transaction = database.transaction("review", "readwrite");
    transaction.oncomplete = () => resolve();
    transaction.onabort = () => reject(transaction.error);
    transaction.objectStore("review").put(value, key);
  });
}
