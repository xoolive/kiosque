# Firefox site audit

Additional sites checked on 1 December 2026 using downloaded HTML, without
subscriber credentials. Figaro and Parisien observations are from 30 November.
This records **sample-page observations**, not permanent or site-wide guarantees.
Browser UI testing has not been performed for the five newly enabled adapters.

## Historical experiments — not enabled

Only Rugbyrama and La Dépêche remain enabled. The five open-article adapters
below were removed: reformatting free content did not meet the intended goal.

- **01net**: two articles have a unique `div.entry-content`, with about 2,400
  and 2,760 characters of article text. No JSON-LD articleBody; use DOM text.
  The Python selector was also updated from the obsolete itemprop selector.
- **The Conversation**: two articles have a unique dedicated articleBody
  container, with about 7,700 and 12,000 characters. Use DOM text.
- **Reporterre**: two articles have a unique `article > div.texte`, with about
  9,600 and 2,300 characters. There is also another .texte outside the article,
  so the browser adapter must use the scoped selector.
- **NBC News**: two articles explicitly marked free contain JSON-LD text
  (5,200 and 7,327 characters). Their content is split over several DOM blocks;
  replace only the unique article-body grid container. Recover paragraph
  boundaries from exact DOM/JSON-LD text matches when metadata is one line.
- **The New Yorker**: two articles explicitly marked free supply JSON-LD text
  (25,998 and 7,827 characters), including the closing paragraphs.

NBC News and New Yorker adapters require `isAccessibleForFree: true` in the
selected article metadata. This deliberately does **not** claim that subscriber
articles work. DOM adapters only reformat delivered text and do not remove
subscription blocks.

### Sample URLs

#### 01net

- https://www.01net.com/actualites/starlink-utilise-par-iran-contre-armee-americaine-spacex-pentagone-brisent-silence.html
- https://www.01net.com/actualites/gta-6-fait-fondre-autonomie-votre-manette-ps5-voici-comment-limiter-casse.html

#### theconversation

- https://theconversation.com/noel-les-catalogues-de-jouets-font-ils-encore-rever-les-enfants-297695
- https://theconversation.com/mobilisations-lyceennes-comment-lia-peut-nous-aider-a-archiver-et-a-classer-les-pancartes-des-manifestants-296073

#### nbcnews

- https://www.nbcnews.com/weather/storms/thanksgiving-travel-weekend-ends-foul-weather-forecast-rcna611936
- https://www.nbcnews.com/news/us-news/fort-hood-gunman-goes-court-last-minute-bid-stop-us-militarys-first-ex-rcna611953

#### newyorker

- https://www.newyorker.com/magazine/2026/11/30/is-norways-oil-fund-a-blessing-or-a-curse
- https://www.newyorker.com/news/the-lede/a-medical-journal-retracts-a-paper-that-changed-breast-feeding-guidance

#### reporterre

- https://reporterre.net/Renovation-des-lycees-incoherences-bricolage-et-injustice-au-menu-du-gouvernement
- https://reporterre.net/Marine-Tondelier-annonce-un-accord-de-coalition-entre-Les-Ecologistes-et-LFI

Full publisher HTML was not committed. These sample URLs document the historical
investigation, not current Firefox compatibility.

## Not enabled as full-text subscriber support

- **Le Figaro**: two subscriber articles supply only excerpts in JSON-LD.
  Their subscription blocks advertise 86% and 90% remaining.
- **Le Parisien**: article ZY76YP2TPZEELHM6XSQ33VQR3Q has no JSON-LD articleBody.
  Browser inspection found only two text elements (620 plain-text characters)
  in Fusion.globalContent, with hard-paywall restrictions.
- **Télérama**: subscriber sample below has only 557 characters in JSON-LD,
  with the DOM stopping at a subscription block. Follow-up Chrome inspection
  confirmed that the top-20 article stops during its first film entry; no full
  article was found in the inspected page data. An open archive article
  supplied 15,633 characters; this does not establish subscriber compatibility.
  https://www.telerama.fr/cinema/les-meilleurs-films-de-2026-le-top-20-de-telerama-7034112.php
- **Le Temps**: three ordinary subscriber pages show a paywall and only two
  article paragraphs each (1,144–1,295 characters), with no usable JSON-LD
  articleBody in the retrieved HTML. Follow-up Chrome inspection, after page
  scripts loaded, found the same two paragraphs on all three pages (1,145–1,296
  displayed characters) and no JSON-LD articleBody. The browser displayed an
  account-registration wall offering three articles, rather than a full text
  merely covered by an overlay. No complete article was found in the inspected
  page data. The homepage's live blogs have many separate
  update bodies; they must not be mistaken for a complete normal article.
- **Mediapart**: sampled subscriber articles have no JSON-LD articleBody and
  only a short article DOM excerpt.

## More work or access needed

- **Courrier international**: sampled article-text containers are present, but
  no JSON-LD body or verified subscriber-completeness evidence. Not enabled yet.
- **Quanta Magazine**: full open articles are spread across several content
  sections; a dedicated multi-section adapter would be needed.
- **LA Times / National Geographic**: sampled pages did not provide sufficient
  evidence for a reliable full-text adapter.
- **The Guardian / The Atlantic / Financial Times**: direct requests were
  refused (HTTP 403). **Washington Post**: request failed. No conclusion about
  what a logged-in or ordinary browser may receive.
- Other Kiosque sites were not exercised in this pass.

The presence of a Python extractor alone is never treated as proof that a
standalone Firefox extension can obtain a complete subscriber article.
