const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function setup(results = [{ result: null }]) {
  let click;
  const calls = [];
  const record = name => async value => { calls.push({ name, value }); };
  const browser = {
    action: {
      onClicked: { addListener: handler => { click = handler; } },
      setBadgeText: record("badge"),
      setBadgeBackgroundColor: record("color"),
      setTitle: record("title"),
    },
    scripting: {
      executeScript: async value => {
        calls.push({ name: "inject", value });
        return results;
      },
    },
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../background.js"), "utf8"), { browser, URL });
  return { run: url => click({ id: 42, url }), calls };
}

test("click injects packaged files in dependency order, only in the active tab", async () => {
  const { run, calls } = setup();
  await run("https://www.ladepeche.fr/article.php");
  const injection = calls.find(call => call.name === "inject").value;
  assert.equal(injection.target.tabId, 42);
  assert.equal(Array.from(injection.files).join(","), "website-rules.js,sites.js,extract.js,reader.js");
  assert.equal(calls.find(call => call.name === "badge").value.text, "");
});

test("unsupported protocols never inject scripts", async () => {
  const { run, calls } = setup();
  await run("about:debugging");
  assert.equal(calls.some(call => call.name === "inject"), false);
  assert.equal(calls.find(call => call.name === "badge").value.text, "!");
});

test("Firefox injection errors surface in the badge and tooltip", async () => {
  const { run, calls } = setup([{ error: { message: "Structure inconnue" } }]);
  await run("https://www.rugbyrama.fr/article");
  assert.equal(calls.find(call => call.name === "badge").value.text, "!");
  assert.equal(calls.find(call => call.name === "title").value.title, "Structure inconnue");
});
