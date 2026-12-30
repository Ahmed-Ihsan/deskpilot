# Choosing the size of the window

**Why:** long answers, tables and code need more room than the fixed 520 pixels. Approved by the user on 2026-12-30.

**What:** the popup is resized by dragging its left, right or bottom edge or a lower corner. The top edge stays for moving
the window and for the companion. Faint lines in one lower corner show that it can be done.

- A chosen size stays: a longer answer scrolls inside it. Only a card or panel that does not fit makes the window taller,
  and it returns afterwards.
- Never smaller than the usual size (520 × 340), never larger than the free area of the screen.
- The extra room goes to the conversation; text, questions and tables follow the new width.
- The size is kept with the position in `window.json`, without the strip the companion stands in. On a smaller screen the
  window is shown smaller, but the kept size does not change.
- "Original size" in the settings menu goes back to the automatic size. Without a chosen size nothing changes.
- Not included: the window for children and the first start.

**Approaches:** (1, chosen) dragging: any size; (2) fixed steps small/medium/large: simpler, but only three sizes;
(3) the chosen size as a minimum that still grows: less scrolling, but the window changes by itself.

**Plan**

1. `place.py`: `WindowPlace.size`, `save_size()`, and `stretched()`, which works out the new rectangle.
2. `chrome.py`: `ResizeHandle(edges)`; on native Wayland the compositor resizes.
3. `popup.py`: five handles over the card; `_fit_height` respects a chosen size and waits while an edge is dragged.
4. `conversation.py`, `system_panel.py`: follow a new width. `strings.py`: the menu entry.
5. Tests for each, and `CHANGELOG.md`.
