# How the chat shows text

**Why:** answers are hard to read. Tables, quotes, links and rules appear as raw marks, headings look like body text, and
everything has nearly the same spacing. Direction "open page" (text straight on the sky) approved by the user on 2026-12-30.

**What**

- Two sizes of headings; space that ties a heading to its text and a list together; list marks in a column of their own.
- Real tables whose direction follows their language and whose cells wrap inside the window.
- Quotes with a bar at their side; code with its language and a copy button; inline code on a rounded ground.
- `http` and `https` links open in the browser on a click and show their real address on hover. Nothing else is a link.
- One line for each source, under a thin rule.
- While an answer arrives, an unfinished table, link or mark is held back, and the view stays put if the user scrolled up.
- Text is still only inserted as text, never read as HTML. Formulas and Arabic lists stay as PR 14 left them.

**Not included:** colours inside code, pictures, a new look for the window around the chat.

**Approaches:** (1, chosen) keep the one `QTextBrowser` and its cursor: selection across messages and the safety rule stay;
(2) `setMarkdown`: reads HTML, and does not give each line its own direction; (3) one widget per message: no selection
across messages, and heights that must be kept in step. For the look: open page (chosen) or a dark card behind each answer,
which costs width in a window of 520 pixels.

**Plan**

1. `widgets/richtext.py`: blocks (headings, lists, quotes, rules, tables, code) and inline marks; `finished=False` holds
   back what is incomplete.
2. `widgets/conversation.py`: panels, bars, rules, copy buttons, links, sources, following the end.
3. `popup.py`, `strings.py`: sources, answers that arrive whole, words of the copy button.
4. Tests in `tests/unit/test_conversation.py`, `CHANGELOG.md`, pictures before and after.
