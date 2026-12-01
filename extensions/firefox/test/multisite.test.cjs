const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { JSDOM } = require("jsdom");
const source = name => fs.readFileSync(path.join(__dirname, "..", name), "utf8");
function page(markup, data, url = "https://example.org/article") {
  const w = new JSDOM("<!doctype html>" + markup, {
    runScripts: "outside-only", url,
  }).window;
  const script = w.document.createElement("script");
  script.type = "application/ld+json";
  script.textContent = JSON.stringify(data || { "@type": "Article", articleBody: "Texte transmis" });
  w.document.head.append(script);
  w.eval(source("website-rules.js"));
  w.eval(source("sites.js"));
  w.eval(source("extract.js"));
  return w;
}
test("generic and formerly enabled domains are deliberately unsupported", () => {
  for (const host of ["example.org", "www.01net.com", "theconversation.com", "reporterre.net", "www.nbcnews.com", "www.newyorker.com", "rugbyrama.fr.attacker.test"]) {
    const w = page('<article><div class="article-full__body-content" itemprop="articleBody"><p>Extrait</p></div></article>', null, "https://" + host + "/article");
    const before = w.document.body.innerHTML;
    assert.equal(w.ArticleReaderSites.find(w.document), null);
    assert.throws(() => w.eval(source("reader.js")));
    assert.equal(w.document.body.innerHTML, before);
  }
});
test("unrecognized, ambiguous and whole-article targets fail without changing the page", () => {
  for (const markup of [
    "<article><p>Extrait</p></article>",
    '<div itemprop="articleBody">Un</div><div itemprop="articleBody">Deux</div>',
    '<article itemprop="articleBody"><h1>Titre</h1><p>Extrait</p></article>',
  ]) {
    const w = page(markup);
    const before = w.document.body.innerHTML;
    assert.throws(() => w.eval(source("reader.js")));
    assert.equal(w.document.body.innerHTML, before);
  }
});
test("selects the current article rather than a longer recommended article", () => {
  const w = page("", [
    { "@type": "NewsArticle", url: "https://example.org/other", articleBody: "Autre article beaucoup plus long" },
    { "@type": "NewsArticle", mainEntityOfPage: { "@id": "https://example.org/article" }, articleBody: "Le bon" },
  ]);
  assert.equal(w.RugbyramaReader.extract(w.document).paragraphs[0], "Le bon");
});
test("ambiguous structured articles are rejected", () => {
  const w = page("", [
    { "@type": "Article", articleBody: "Un" },
    { "@type": "Article", articleBody: "Deux" },
  ]);
  assert.equal(w.RugbyramaReader.extract(w.document), null);
});
test("La Dépêche downloaded article works inline and can be restored", { skip: !process.env.LADEPECHE_HTML }, () => {
  const w = new JSDOM(fs.readFileSync(process.env.LADEPECHE_HTML, "utf8"), {
    runScripts: "outside-only", url: "https://www.ladepeche.fr/",
  }).window;
  w.eval(source("website-rules.js"));
  w.eval(source("sites.js"));
  w.eval(source("extract.js"));
  const original = w.document.querySelector(".article-full__body-content");
  const title = w.document.querySelector("h1").textContent;
  w.eval(source("reader.js"));
  assert.match(w.document.getElementById("rugbyrama-reader-extension").textContent, /Il y a des coïncidences étranges/);
  assert.equal(w.document.querySelector("h1").textContent, title);
  w.eval(source("reader.js"));
  assert.equal(w.document.querySelector(".article-full__body-content"), original);
});
