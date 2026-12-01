/* Only the two verified subscriber-text adapters are enabled. */
(() => {
  const adapters = globalThis.KiosqueWebsiteRules.map(rule => ({
    ...rule,
    scope: ".article-full__body",
    overlays: "#paywall, .paywall-container",
  }));
  function find(document) {
    const hostname = new URL(document.URL).hostname;
    for (const adapter of adapters) {
      if (hostname !== adapter.hostname &&
          !hostname.endsWith("." + adapter.hostname)) continue;
      const candidates = document.querySelectorAll(adapter.body);
      if (candidates.length !== 1) continue;
      return { ...adapter, original: candidates[0] };
    }
    return null;
  }
  globalThis.ArticleReaderSites = { find };
})();
