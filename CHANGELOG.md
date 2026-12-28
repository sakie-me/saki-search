# Changes

## 0.2.1-beta (December 2026)

**Privacy**
- Fixed: when you excluded a whole disk, the text of its files was still read into the index on your PC. It was never shown in the results, and now it is not read at all.

**Faster**
- The window opens at once, even when a disk is busy.
- Apps show up without waiting for the files.
- The search stays quick while many files are being copied.
- The search goes first when the processor is overloaded, and reading the text of your files gives way to everything else.
- The index is lighter: the data files of Unity projects are still found by name, but their numbers are no longer read as text.

**Found at last**
- Names with a capital in the middle, such as GitHub, typed in one word.

**Fixed**
- A folder you move leaves its old place in the results.

## 0.2.0-beta (December 2026)

**New**
- Four themes: Ink (the usual look), Night, Amber and Paper (a light one), the same as Saki Home and Saki Phone. They are in the settings, under Appearance.

**Smoother**
- Typing no longer stutters: files, pages and history are now searched in the background. Press Enter as fast as you like, it waits for the right results.
- Unity editors count as programs wherever they are installed, so their thousands of files no longer mix with yours.

**Privacy**
- Fixed: a forbidden folder with brackets, a quote or a backslash in its name had its text read into the index on your PC. It was never shown in the results, and now it is not read at all.

**Found at last**
- Pages of your history whose title has an accent.
- Every form of a word inside your files, even when you type a capital letter.
- Files written right after their folder was created, and files in a new folder that takes the name of a renamed one.
- Synonyms now work on new files too, not only on the ones already in the index.

**Fixed**
- Apps whose file name holds a space or an apostrophe now start, and apps whose file name has capitals are matched with their open windows.
- Text files without an extension open.
- One file with an unreadable name no longer stops the reading of all the others, and a broken link no longer breaks the search for a final version.
- A photo you move keeps its own date.
- Folders allowed again together are no longer listed twice, and a copy of your home folder on another disk is no longer shown as `~`.
- The calculator answers powers such as `2^64` and reads the π sign.

## 0.1.1-beta (December 2026)

- Install with a double-click: no terminal, no command to type. The same file updates and removes Saki Search.
- If a tool is missing, it offers to add it from your distribution.
- The zip now shows only two things: the installer and a folder with everything else.

## 0.1.0-beta (December 2026)

First public version, for KDE Plasma 6.

**What it does**
- The Meta key opens a search for apps, windows, files, text inside files, system settings, browser tabs, bookmarks and system actions.
- It answers calculations, dates and times by itself.
- It runs cut off from the Internet, and refuses to start if your system can't do that. `python3 tools/check_network.py` checks it on your PC.
- English and French.

**What is missing or not perfect**
- Installing takes a terminal. Real packages come with the stable version.
- KDE Plasma only. GNOME, Cinnamon and Xfce come next.
- No email search yet.
- Text inside files on openSUSE needs Recoll from another source.
- Tabs were tested with Firefox and Chrome. Chromium, Brave, Vivaldi and Edge should work the same way, nobody has checked yet.
- It was tested on virtual machines and one real PC. Yours may hold surprises: tell me about them in the [issues](https://github.com/sakie-me/saki-search/issues).
