import { DictionaryClient } from './client.mjs';

const client = new DictionaryClient(new URL('../api/v1/', import.meta.url));
const actions = {
  async initialize() {
    const [manifest, stats, categories] = await Promise.all([client.manifest(), client.stats(), client.categories()]);
    return { manifest, stats, categories, offline: Boolean(await client.cache()) };
  },
  translate({ text, direction, mode }) {
    return client.translate(text, direction, { mode });
  },
  search({ text, direction, mode, category, page }) {
    return client.search(text, { direction, mode, category, page });
  },
  async offline(_, progress) {
    await client.saveOffline(progress);
  },
};

self.addEventListener('message', async ({ data: { id, action, payload } }) => {
  try {
    if (!Object.hasOwn(actions, action)) throw new Error('Unknown action');
    const result = await actions[action](payload, (done, total) => self.postMessage({ id, progress: { done, total } }));
    self.postMessage({ id, result });
  } catch (error) {
    self.postMessage({ id, error: error.message });
  }
});
