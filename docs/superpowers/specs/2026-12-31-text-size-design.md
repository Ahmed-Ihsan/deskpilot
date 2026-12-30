# Choosing the size of the text

**Why:** on large screens with a high resolution the fixed text sizes are too small. Requested by the user on 2026-12-30.

**What:** Ctrl with `+`, `-` or `0`, or "Text size" in the settings menu, from 80% to 200% in steps of 10.

- All text of the popup changes at once, with its buttons, icons and panels, and the least width of the window.
- The chat stays, also while an answer arrives. The words at the top stay at the top.
- Never so large that a question with its Approve and Reject buttons does not fit on the screen. On a low screen the chat,
  then the picture and the text to approve become lower.
- The size is kept in `window.json`. A window size chosen by dragging is not changed, only shown larger if it has to be.
- Not included: the companion, the pictures of screens, the window for children and the first start.

**Approaches:** (1, chosen) one size in `theme.py` that everything asks for through `px()`; (2) Qt's own scale factor:
less code, but every change needs a restart; (3) only the chat: buttons and menus stay small.

**How:** `ConversationView` remembers what was said and writes it again, because scaling the finished text would add up
rounding errors. Panels with fixed heights have `fit_text()`.
