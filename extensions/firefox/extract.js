/* Shared by the injected reader and the local tests. No remote requests. */
(() => {
  function entities(document, value) {
    // Escape literal brackets before decoding entities: never parse supplied markup.
    const escaped = String(value || "").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    const parser = new document.defaultView.DOMParser();
    return parser.parseFromString(escaped, "text/html").body.textContent;
  }

  function extract(document) {
    const articles = [];
    function visit(value) {
      if (!value || typeof value !== "object") return;
      if (Array.isArray(value)) return value.forEach(visit);
      const types = [].concat(value["@type"] || []);
      if (types.some(type => /^(NewsArticle|Article|ReportageNewsArticle|SportsArticle)$/.test(type)) &&
          typeof value.articleBody === "string" && value.articleBody.trim()) {
        articles.push(value);
      }
      Object.values(value).forEach(visit);
    }
    for (const script of document.querySelectorAll('script[type="application/ld+json"]')) {
      try { visit(JSON.parse(script.textContent)); } catch { /* Ignore malformed blocks. */ }
    }
    const pageUrl = new URL(document.querySelector('link[rel="canonical"]')?.href || document.URL);
    pageUrl.hash = "";
    function matchesPage(value) {
      if (typeof value !== "string") return false;
      try {
        const url = new URL(value, document.URL);
        url.hash = "";
        return url.href === pageUrl.href;
      } catch { return false; }
    }
    const matching = articles.filter(item => [item.url, item["@id"],
      typeof item.mainEntityOfPage === "string" ? item.mainEntityOfPage : item.mainEntityOfPage?.["@id"]]
      .some(matchesPage));
    const candidates = matching.length ? matching : articles;
    // Never substitute a recommended article just because its text is longer.
    if (!matching.length && candidates.length !== 1) return null;
    const article = candidates.sort((a, b) => b.articleBody.length - a.articleBody.length)[0];
    if (!article) return null;
    const title = document.querySelector("h1")?.textContent.trim() ||
      entities(document, article.headline) || document.title;
    return {
      title,
      description: entities(document, article.description),
      paragraphs: entities(document, article.articleBody)
        .split(/\r?\n\s*\r?\n|\r?\n/).map(text => text.trim()).filter(Boolean),
    };
  }
  globalThis.RugbyramaReader = { extract };
})();
