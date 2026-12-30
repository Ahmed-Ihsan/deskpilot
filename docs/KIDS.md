# Little Engineer: notes for trainers

`deskpilot kids` opens a window for children of the Little Engineer courses. Read this before children use it.

## The missions are drafts

There was no written curriculum, so Claude wrote all 48 missions. A trainer must read them and try them with the real parts
and materials first, above all chemistry and wiring. The window says that they are drafts. The texts are in
`src/deskpilot/kids/missions/*.json`; set `"draft"` to `false` in the file of a course once it has been reviewed.

## How the courses work

- Four courses in order: Scratch, Arduino, chemistry, 3D printing. Each has four missions for each age group: 6 to 8, 9 to 11
  and 12 to 15.
- A course opens only when the one before it is finished. A trainer cannot open another one from the window yet.
- Help comes in steps: a question, a hint, a similar example, then only the next step. The oldest group stops at the example.
  The full solution is never shown.

## What the trainer has to provide

- **A grown-up.** Hands-on chemistry and the circuits for ages 6 to 8 ask the child to confirm that one is there. This is only
  a button; the program cannot check it.
- **Wiring diagrams.** The Arduino drawings show the result, not how to connect the parts.

## Not tried yet

- With children, or on a real Mac or Windows PC.
- On a real Arduino board or 3D printer. No experiment was carried out.
- Reading aloud with a real Arabic voice; it needs one on the computer.

## What is kept

`little-engineer.json` in the state folder keeps the companion, form of address, age group and finished missions: no name and
no exact age. The window uses no AI model, account, internet, screen or microphone.
