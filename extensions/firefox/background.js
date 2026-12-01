/* Permissions limited to the tab on which the user explicitly clicks. */
browser.action.onClicked.addListener(async (tab) => {
  try {
    const url = new URL(tab.url);
    const supported = ["rugbyrama.fr", "ladepeche.fr"].some(host =>
      url.hostname === host || url.hostname.endsWith("." + host));
    if (url.protocol !== "https:" || !supported) {
      throw new Error("Ouvrez un article sur Rugbyrama ou La Dépêche.");
    }
    const results = await browser.scripting.executeScript({
      target: { tabId: tab.id },
      files: ["website-rules.js", "sites.js", "extract.js", "reader.js"],
    });
    const failure = results.find(result => result.error)?.error;
    if (failure) throw new Error(failure.message || String(failure));
    await browser.action.setBadgeText({ tabId: tab.id, text: "" });
    await browser.action.setTitle({ tabId: tab.id, title: "Kiosque — Lecture intégrée" });
  } catch (error) {
    await browser.action.setBadgeText({ tabId: tab.id, text: "!" });
    await browser.action.setBadgeBackgroundColor({ tabId: tab.id, color: "#a42c28" });
    await browser.action.setTitle({ tabId: tab.id, title: error.message });
  }
});
