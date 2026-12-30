# Turning the look at the screen on and off

**Why:** privacy. The user decides whether DeskPilot may see the screen, without revoking the system's permission.

**What:** an eye in the popup's header, next to the memory button. Approved by the user on 2026-12-30.

- Off: no picture and no window text is read or sent. A running desktop task or outside agent stops; a talk with the
  companion, documents and lectures go on. On GNOME the portal session is closed, so the system shows no sharing.
  Desktop control is hidden, because it needs the same session. A lesson about the screen says why it cannot start.
- On: the portal session opens again (the system may ask); macOS and Windows ask if permission is missing.
- The choice is kept in `profile.json` (`see_screen`, on by default). Off at the start: nothing is asked or opened.
- Pictures already in the open chat stay in memory until a new chat. New questions go without them; a lesson about the
  screen that has already begun goes on with its picture, on this computer.
- Buttons that ask about the screen say that it is off instead of asking.

**Approaches:** (1) only skip the capture: simple, but GNOME would still show the screen as shared; (2, chosen) also close
the session; (3) an entry in `config.toml`: the program never writes that file, so a button could not keep it.

**Plan**

1. `profile.py`: `see_screen`; `portal_session.py`: `close()` forgets the streams.
2. `orchestrator.py`: `allow_looking(on)`; while off `attach_platform` attaches nothing.
3. `popup.py`, `strings.py`, `theme.py`: the eye, signal `seeing_changed(bool)`, constructor argument `sees`.
4. `app.py`: `_change_seeing(on)`; the portal is checked against the choice before and after its dialog.
5. Tests for each, and `CHANGELOG.md`.
