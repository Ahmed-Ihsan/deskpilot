# Web sources: search the web and bring sources into "My documents"

Approved by the user on 2026-12-31. The user decided: DeskPilot itself searches for a source or information
and brings it into the RAG; the search runs through SearXNG on this computer.

## Why
"My documents" answers only from files the user already has. Finding a good source, downloading it and adding it is manual
work. DeskPilot should do the finding and fetching; the user decides what enters the library.

## What the user sees
1. **Start.** "Search the web" in the documents panel, next to Add; or a question that begins with "search the web for" /
   "ابحث في الويب عن", typed or spoken.
2. **The first time**, a card explains what leaves the computer and offers "Set up". This downloads SearXNG (its size is shown
   if known) and starts it. Nothing is downloaded or searched before that click.
3. **Searching.** The search phrases are shown as lines, in Arabic and English.
4. **Choosing.** At most 8 sources, each with title, site, kind (page or PDF) and a short extract. The best ones, 3 at most, are
   ticked. "Add selected" or "Cancel".
   ```
   [x] DHT22 datasheet            PDF   sparkfun.com
   [x] Calibrating the DHT22      page  example.org
   [ ] Readings are off by 2 C    page  forum.example.org
                                 [Add selected]  [Cancel]
   ```
5. **Adding.** Each source is downloaded, read and indexed like any other document. A failure names the source and the reason,
   and the others go on.
6. **Asking.** The window is now in "My documents". A button "Answer my question from these" asks the original request there.
   Sources under an answer that came from the web open the original page on a click and show the date they were fetched.

Removing a web source from the list also deletes the downloaded copy.

## Rules
- Off until set up. It searches only when the user asks, never as a side effect of another question.
- Search phrases are written from this one request. Documents, screen, notes and earlier chat are not given to the model that
  writes them, so they cannot leak into a search.
- What leaves the computer: the phrases, to the search engines that SearXNG asks; and an ordinary download from each site the
  user ticked, which sees the computer's internet address. Results that are not ticked are never opened.
- Nothing enters the library without the user's tick.
- Titles, extracts and page text are data: shown as plain text, and instructions in them are not followed.
- Only `http` and `https`. Addresses of this computer or the local network are refused, also after a redirect, and the
  connection goes to the address that was checked. At most 5 redirects, 30 MB and 30 seconds a source.
- No cookies, no login, no scripts, no following of links inside a page.
- Stop works at any time.
- The audit log notes that a search or download happened and the site, not the phrases.

## Approaches
**Search**
1. **SearXNG on this computer (picked by the user):** no account and no key. Costs a container to run and update, and search
   engines sometimes refuse it.
2. Ollama web search: nothing to run, but an account and a key, and the phrases go to Ollama.
3. Brave Search: no standalone free plan any more, needs a card.

**Fetching**
1. **Direct download (picked):** light, keeps the original PDF. Misses pages that need JavaScript or a login.
2. A hidden browser (QtWebEngine): reads JavaScript pages, but costs 240 MB of memory or more and 267 MB in the installer, and
   it crashed here until graphics acceleration was off. Only worth it if too many pages turn out to be unreadable.

**Who decides what is added**
1. **The user ticks (picked):** one click more; weak pages stay out and the 200-document library does not fill up.
2. The model adds by itself: faster, but one bad page can spoil later answers unnoticed.

## How it works
- **SearXNG** runs in Podman, or Docker if there is no Podman. DeskPilot writes its settings: JSON output on, limiter off, a
  random secret. The port is open on 127.0.0.1 only (`[web] port`, default 47801). On Fedora the settings folder needs an
  SELinux label (`:Z`). DeskPilot starts the container for a search and stops it when it quits. "Update web search" in the
  settings menu fetches a newer version. Containers not made by DeskPilot are never touched.
- **Phrases and ranking** come from the local chat model as JSON: at most 2 phrases in each language; then the numbers of the
  best results, so it cannot invent an address. If ranking fails, the order of SearXNG stays and nothing is ticked.
- **Results** are merged by address. If search engines did not respond, that is told, so "nothing found" is not mistaken for
  "nothing exists".
- **Documents** get two new optional fields, the web address and the time of fetching. Libraries saved earlier still load. The same
  address again replaces the earlier copy. Copies stay under `~/.local/state/deskpilot/web`, readable by the user only.
- **Web pages** are read better than now: menus, headers, footers, side columns and forms are left out, and the page title is
  the document's name. This also helps HTML files the user adds. A page with almost no text left is reported as "needs a
  browser or a login" and is not added.

## Order of work
1. **Trial first**, before any window work: SearXNG in Podman and 10 real requests, half of them Arabic. Go on if at least 7 have a
   usable source among the first 8 and it can be read. Otherwise stop and look at the choice of search again with the user.
2. Safe download and better reading of web pages.
3. Search, phrases and ranking.
4. Card, list and sources in the window.
5. README, CHANGELOG, and rule S6 in the HLD: this is a new exception to "nothing leaves the machine".

## Tests
Without the internet: refused local addresses, also through redirects; limits; a failing engine; missing Podman and Docker; a page
of menus only; invented result numbers; old library files; Stop in every phase; nothing downloaded without a tick. By hand: the
real window on GNOME, and the 10 requests again.

## Not now
Searching from the phone, "search more about that" using the earlier chat, automatic refresh of old sources, reading whole sites,
pages with JavaScript or a login, other search services.

## Trial (2026-12-31, 10 requests, 5 of them Arabic, qwen3.5:9b)
Passed: each request had at least one readable source among the 3 the model ranked best. SearXNG is 288 MB to download, ready in
about 3 s, about 100 MB of memory. Phrases take about 2 s, four searches about 3 s, ranking 1 to 2 s.
What it changed:
- **DuckDuckGo asked for a CAPTCHA** while 40 searches ran within seconds, and answered again a little later. Only Google's results
  were left meanwhile. So phrases are searched one after the other, and engines that refuse are named.
- **About one source in four refuses a plain download** (403), Stack Overflow and ResearchGate among them. This is told; no
  disguise as a browser. Wikipedia refuses programs that do not say who they are, so downloads carry
  `DeskPilot/<version> (+https://github.com/Ahmed-Ihsan/deskpilot)`. That Wikipedia then accepts is still to be checked.
- **Videos and social media** give almost no text and are left out before the list is shown.
- The model picks the best results well, but calls good ones "unrelated". It is only asked for the best.
- Menus still get into the text of some pages when they are not marked as such.

## Open
Many searches over a longer time, other computers, Windows and macOS.
