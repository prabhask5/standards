# Look at it

Look at every screen the change touches with your own eyes: open the pictures in `.qa/pictures`, and take those that are missing (phone and computer, day and night, Chromium and WebKit). States are screens too: empty, loading, failed, a very long text, a phone on its side.

- **Broken**: cut off, overlapping, wrapped badly, out of the screen, under the keyboard or the notch.
- **Hard to read**: too small, too pale by day or by night, a state told by its colour alone.
- **Uneven**: spacing, alignment, sizes, corners and colours that differ from what is beside them or from the app's other screens.
- **Moving**: what jumps while it loads, flickers, covers something, or does not answer a press at once.
- **Unclear**: words nobody would use, a button that does not say what it does, nothing said when something is empty or went wrong, no way back.
- **Awkward**: too many steps, too small for a finger, the important thing not the first thing seen.
- **Against its own rules**: the repository's design rules, its design system, and how the screen looked before.
- **It could be any app**: decoration that says nothing, such as coloured stripes beside boxes, or a box around everything.

Judge it against this app and not against another one. Each finding says in `how` the screen and the state, and in `picture` the picture that shows it: one of `.qa/pictures`, or a new one under `.qa/pictures/findings/`.
