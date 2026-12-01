(() => {
  const id = "rugbyrama-reader-extension";
  const existing = document.getElementById(id);
  if (existing) {
    existing.dispatchEvent(new Event("rugbyrama-restore"));
    return;
  }
  const adapter = globalThis.ArticleReaderSites.find(document);
  const article = globalThis.RugbyramaReader.extract(document);
  const original = adapter?.original;
  if (!article || !original) {
    throw new Error("Aucun texte ou corps d’article exploitable trouvé sur cette page.");
  }
  const scope = original.closest(adapter.scope) || original.parentElement;
  const replacement = document.createElement("div");
  replacement.id = id;
  replacement.className = adapter.className ?? original.className;
  const style = document.createElement("style");
  style.textContent = `
    #${id} { display: block !important; height: auto !important;
      max-height: none !important; overflow: visible !important;
      mask: none !important; -webkit-mask: none !important;
      filter: none !important; clip-path: none !important;
      opacity: 1 !important; visibility: visible !important;
      user-select: text !important; -webkit-user-select: text !important; }
    #${id}::before, #${id}::after { display: none !important; }
    #${id} p { white-space: pre-wrap; }
  `;
  replacement.append(style);
  // Retain the site's heading hierarchy when the same heading appears in JSON-LD.
  const headings = new Map(Array.from(original.querySelectorAll("h2, h3, h4"),
    node => [node.textContent.replace(/\s+/g, " ").trim(), node.tagName.toLowerCase()]));
  for (const paragraph of article.paragraphs) {
    const tag = headings.get(paragraph.replace(/\s+/g, " ").trim()) || "p";
    const element = document.createElement(tag);
    if (tag !== "p") element.className = "txt-int";
    element.textContent = paragraph;
    replacement.append(element);
  }
  const overlays = adapter.overlays
    ? Array.from(scope.querySelectorAll(adapter.overlays))
      .filter(node => !original.contains(node))
    : [];
  const previousStyles = overlays.map(node => [node, node.getAttribute("style")]);
  replacement.addEventListener("rugbyrama-restore", () => {
    replacement.replaceWith(original);
    for (const [node, previous] of previousStyles) {
      if (previous === null) node.removeAttribute("style");
      else node.setAttribute("style", previous);
    }
  }, { once: true });
  original.replaceWith(replacement);
  for (const node of overlays) node.style.setProperty("display", "none", "important");
})();
