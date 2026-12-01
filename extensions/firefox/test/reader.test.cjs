const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { JSDOM } = require("jsdom");
const source = name => fs.readFileSync(path.join(__dirname, "..", name), "utf8");

function page(data, markup = "") {
  const dom = new JSDOM("<!doctype html><html><body>" + markup + "</body></html>", {
    runScripts: "outside-only", url: "https://www.rugbyrama.fr/test.php"
  });
  const { window } = dom;
  const script = window.document.createElement("script");
  script.type = "application/ld+json";
  script.textContent = JSON.stringify(data);
  window.document.head.append(script);
  window.eval(source("website-rules.js"));
  window.eval(source("sites.js"));
  window.eval(source("extract.js"));
  return window;
}
const article = { "@type": "NewsArticle", headline: "Titre", articleBody: "Premier&nbsp;paragraphe\n\nSecond &amp; dernier" };

test("extracts graph data, decodes entities, prefers the complete h1", () => {
  const w = page({ "@graph": [article] }, "<h1>Titre complet</h1>");
  const result = w.RugbyramaReader.extract(w.document);
  assert.equal(result.title, "Titre complet");
  assert.equal(result.paragraphs.length, 2);
  assert.equal(result.paragraphs[0], "Premier\u00a0paragraphe");
  assert.equal(result.paragraphs[1], "Second & dernier");
});
test("ignores broken JSON and unrelated structured data", () => {
  const w = page({ "@type": "BreadcrumbList" });
  const script = w.document.createElement("script");
  script.type = "application/ld+json";
  script.textContent = "{broken";
  w.document.head.append(script);
  assert.equal(w.RugbyramaReader.extract(w.document), null);
});
test("supports arrays, multiple types and CRLF", () => {
  const w = page([{ ...article, "@type": ["Article", "NewsArticle"], articleBody: "Un\r\n\r\nDeux" }]);
  assert.equal(w.RugbyramaReader.extract(w.document).paragraphs.length, 2);
});
test("keeps hostile markup inert", () => {
  const w = page({ ...article, articleBody: '&lt;img src=x onerror=alert(1)&gt; <script>alert(2)</script>' });
  assert.match(w.RugbyramaReader.extract(w.document).paragraphs[0], /<img/);
  assert.equal(w.document.querySelector("img"), null);
});
const markup = '<nav>Navigation</nav><div class="article-full__body"><p class="article-full__chapo">Introduction</p><div class="article-full__body-content article-paywall" rel="js-article-content" data-state="fixed-height"><h2>Titre de section</h2><p>Extrait</p></div><div id="paywall" style="color: red">Abonnement</div></div><aside id="unrelated" class="paywall-container">Autre bloc</aside>';
test("replaces the article inline, hides only its paywall and retains headings", () => {
  const w = page({ ...article, articleBody: "Titre de section\n\n<img src=x onerror=alert(1)>\n\nSuite complète" }, markup);
  w.eval(source("reader.js"));
  const content = w.document.getElementById("rugbyrama-reader-extension");
  assert.equal(content.parentElement.className, "article-full__body");
  assert.equal(content.querySelector("h2").textContent, "Titre de section");
  assert.equal(content.querySelector("img"), null);
  assert.match(content.textContent, /Suite complète/);
  assert.equal(w.document.querySelector("dialog"), null);
  assert.equal(w.document.querySelector("nav").textContent, "Navigation");
  assert.equal(w.document.querySelector(".article-full__chapo").textContent, "Introduction");
  assert.equal(w.document.getElementById("paywall").style.display, "none");
  assert.equal(w.document.getElementById("unrelated").style.display, "");
});
test("second click restores original nodes, listeners and styles exactly", () => {
  const w = page(article, markup);
  const original = w.document.querySelector('[rel="js-article-content"]');
  const before = w.document.body.innerHTML;
  let clicks = 0;
  original.addEventListener("click", () => clicks++);
  w.eval(source("reader.js"));
  w.eval(source("extract.js"));
  w.eval(source("reader.js"));
  assert.equal(w.document.querySelector('[rel="js-article-content"]'), original);
  original.click();
  assert.equal(clicks, 1);
  assert.equal(w.document.body.innerHTML, before);
});
test("missing data or target leaves the page unchanged", () => {
  for (const w of [page({}, markup), page(article)]) {
    const before = w.document.body.innerHTML;
    assert.throws(() => w.eval(source("reader.js")), /Aucun texte ou corps/);
    assert.equal(w.document.body.innerHTML, before);
  }
});
test("provided Rugbyrama page is expanded inline and restored", { skip: !process.env.RUGBYRAMA_HTML }, () => {
  const w = new JSDOM(fs.readFileSync(process.env.RUGBYRAMA_HTML, "utf8"), { runScripts: "outside-only", url: "https://www.rugbyrama.fr/" }).window;
  w.eval(source("website-rules.js"));
  w.eval(source("sites.js"));
  w.eval(source("extract.js"));
  const result = w.RugbyramaReader.extract(w.document);
  assert.match(result.title, /Florian Verhaeghe/);
  assert.ok(result.paragraphs.length > 15);
  const original = w.document.querySelector('[rel="js-article-content"]');
  w.eval(source("reader.js"));
  const content = w.document.getElementById("rugbyrama-reader-extension");
  assert.equal(content.querySelectorAll("h2").length, 15);
  assert.match(content.textContent, /Jefferson Poirot/);
  assert.equal(w.document.getElementById("paywall").style.display, "none");
  w.eval(source("reader.js"));
  assert.equal(w.document.querySelector('[rel="js-article-content"]'), original);
});
