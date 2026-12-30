# ReGlyph user guide

[繁體中文](../user-guide.md) · [简体中文](../zh-CN/user-guide.md)

ReGlyph edits the text in PDFs and images: open a file, click the text to change, type the new content, check the preview and save to a new file. The font and layout follow the original document. Everything runs on your computer; no network is needed.

This guide follows the order you work in. Button names are those of the English interface.

## 1. Installing and opening files

- **macOS (Apple Silicon)**: download `ReGlyph-X.Y.Z-macos-arm64.dmg` from [GitHub Releases](https://github.com/rudinyu/ReGlyph/releases), open it and drag ReGlyph to Applications. It is notarized by Apple and opens normally. There is no Intel Mac build.
- **Windows x64**: download `ReGlyph-X.Y.Z-windows-x64-portable.zip`, **extract all of it** and run `ReGlyph\reglyph.exe`; nothing is installed. WebView2 is needed (usually present on Windows 10 and 11). The zip is not code-signed, so Windows may warn the first time.
- These are previews without auto-update: download new versions from the same page.

To open a file, press Open (⌘O / Ctrl+O) or drop the file on the window. ReGlyph opens PDFs, images (PNG, JPEG, TIFF, WebP, BMP) and its own project files (`.reglyph`).

- **Password-protected PDFs** ask for the password to open them. A copy you save is encrypted with the same password; the password is used only while the file is open and never stored. A file that allows no changes can only be viewed and searched.
- **Digitally signed PDFs** show a warning, and ReGlyph asks again before the first edit. Any edit invalidates the signature; that is what signatures are for.
- **Unsaved edits**: after a crash or a forced quit, ReGlyph offers to restore them the next time you open the same file.

## 2. The window

- **Toolbar**: Open, Save As, Save Project, Undo / Redo, Edits, Find, Add text, Copy part, Rebuild page, Text boxes, Document fonts, Plugins, zoom (Zoom in, Zoom out, Fit width) and the page number.
- **Edits** lists every change; each can be turned off and on again to compare.
- **Compare**: available once something is edited. Each page is shown as it was opened on the left and as edited on the right; the two scroll together, and the places that differ are framed. Previous and Next go through them one by one. The right one can be edited as usual. Press Compare again, or Stop comparing, to go back.
- **Text boxes** outlines the text that can be edited; on a scanned page it reads the whole page first.
- **Document fonts** lists the fonts a PDF uses, marks those not installed on this computer, and says whether the file carries a subset and whether the font is free to download. When the original is not here, ReGlyph only ever says "similar font"; it is not guaranteed to be the original.

## 3. Editing text in a PDF

1. Click the text to change. The word under the pointer is selected (a number as a whole) and the edit box opens.
2. Type the new text. The page shows a live preview.
3. Press Enter or Apply. Esc or Cancel discards it.

In the edit box:

- **Select all of it**: select the whole text in the dashed box instead of one word.
- **Delete this line**: remove the whole line (it happens on Apply and can be undone).
- **Longer box**: which way the box grows when the text does not fit. Automatic looks for the side with room; numbers in a table keep their right end. In a table with lines, text does not go over the lines of its cell. If it does not fit, ReGlyph says so; shorten the text, make it smaller, or tick “Allow going over the line”. This works in scans too, but dotted, dashed, faint or broken lines cannot be told surely there: look at the preview.
- **Alignment**: the side a shorter text stands at; numbers can be aligned on the decimal point.
- **Width, Height**: the new text's width and height, in percent.
- **Wrap**: wrap inside a box of a given width; Shift+Enter starts a new line.
- **Text colour**: the old text's colour unless you pick another; only the text you edit changes colour. Original colour puts it back.
- Drag the grip above the edit box to move the text, or use the arrow keys (Shift for bigger steps).

Also:

- **Numbers** are written as you type them; ReGlyph does not change their format. Where the document writes its numbers in another way (thousands separators, decimals, currency sign), the edit box tells you, for example "This document would write it as 1,250.00", and **Use this** takes that form. The document's way is read from the original number, then from its column, and for amounts with a currency sign or decimals from the page; in a column whose numbers have different counts of decimals, such as quantities and unit prices, no zeros are suggested. `1,234.56`, `1.234,56`, `1 234,56`, `1'234.50` and `12,34,567` are recognised. There is no hint for numbers that start with 0 (telephone numbers, codes) or for numbers in pictures and scans.
- **Characters the embedded font lacks** come from an installed font; choose which under Fallback font.
- **Hidden text** (a white box over an amount, say): a click says what hides it; preview it, then press Send behind text to show it.
- **Text that cannot be edited** comes with the reason, such as text drawn as shapes or a damaged content stream.

## 4. Editing text in scans and images

Click a line of text on a scanned page or in an image. ReGlyph reads that line (Traditional Chinese, Simplified Chinese, English) and opens the edit box.

- Recognised text, at the top, is what was read. Change the text in the box below.
- **Copy the page's own letters**: each changed character is copied from the same character printed on this page, so its shape, weight and grey match. Characters the page lacks are listed: frame one elsewhere on the page for it to use, or let the font draw it.
- **Colour**: select a few characters in the recognised text or in the box, then pick a colour, and only those change; with nothing selected, the whole line changes.
- **Vertical Chinese**: click a column to edit it. New characters go where they belong, what follows moves down or up, and marks stand where vertical text has them. You are told when there is not enough room below. A column cannot be moved, resized or changed with the page's own letters only.
- **Push on to the next line** (images and scans): when the text gets too long for its paragraph, tick "Push on to the next line" and what follows moves on from line to line. When it gets shorter, "Fill up from the next line" pulls text back. Neither is ticked for you; look at the preview before applying, and one undo brings everything back. The characters already on the page are moved, not redrawn. When a line more is needed and there is no clear paper below, you are told how many characters do not fit. It is not offered in tables and forms, or where no paragraph can be told.
- **Correct reading**: change what the line reads as, without changing the picture. Search, copy and searchable PDFs then use the corrected text.
- **Characters recognition missed** stay in the picture, and move with their neighbours when you add or remove text before them; typing a missed character back does not put it in twice. If you replace the text on both sides of one, there is no telling where it belongs, and ReGlyph says so: add it with Correct reading first, then edit.
- **Add to word list**: add the line (or the selected text) to your personal word list; later, a misreading of one or two characters is written as in the list, and the changed characters are marked.
- Text under a stamp or seal is left alone by default. When it is not a stamp you can confirm and edit it anyway; when it is one, take it off first with "Take off the upper layer" in Copy part.
- Text is refused at first, with the reason, on a busy background (a photo), where its outline or shadow cannot be removed, or where a character was not read. "Edit anyway" makes the edit at your own risk: look at the preview before applying, and undo it if needed.
- The text of a seal itself and text on a security pattern can never be edited; there is no option to allow it.
- Traditional and Simplified Chinese are never converted into each other. A character read in the other writing system is flagged for you to confirm. Where poor print made a character look like the other form and the picture gives enough evidence, the fitting one is taken and listed (请→請) for you to check.

Text in a picture on an ordinary PDF page (a logo in a printed web page, say) is edited the same way.

## 5. Adding text and formulas

- Press Add text, then click anywhere on the page to type there. Choose the font, size and colour, and drag the text to move it. Enter applies; Tab applies and goes to the next blank; Shift+Enter starts a new line.
- With Text boxes on, the blanks above ruled lines and in tables are marked: click one to fill it in.
- Adding text to an image file first turns it into a PDF copy; the image itself does not change.
- With the formula plugin you can add formulas of mathematics, physics and chemistry, and replace the picture of a one-line formula with one that can be edited. See [plugins](plugins.md).

## 6. Copy part

Copy part works like a clipboard, on any page:

1. Press Copy part and frame a part of the page (zoom in first when the text is small).
2. Press Copy (⌘C / Ctrl+C) or Cut (⌘X / Ctrl+X).
3. Point where it goes, on this page or another, and press Paste (⌘V / Ctrl+V) or click. Drag it or use the arrow keys to place it exactly; Enter or Apply keeps it.
4. Delete erases the framed part; Done ends.

- On a scan the part is pasted as pixels, and an erased place is filled like the paper around it.
- On a page of PDF text, Delete removes the characters, comments and form fields in the part; lines stay unless Cut lines too is ticked. Text pasted from a page of PDF text stays text that can be found, and can be edited again when its font is installed.
- **Take off the upper layer (stamp, watermark)** removes what lies over the text in the part and leaves the text. On a scan a coloured stamp or pen mark is told from the black print; on a page of PDF text stamps, pictures, comments and coloured text and shapes go. On such a page the frame may cut the edge of the stamp: one at least half in the frame goes whole. When the frame only touches it, nothing changes and you are asked to frame all of it. The same holds for a stamp on bare paper. When there is neither a stamp nor anything over the text in the part, all the coloured text and shapes in it go, so frame only what you want to remove. Where a piece of a photo on a scan is in the part, ReGlyph first says that it would turn grey or lose a corner; "Take it off anyway" takes it off all the same. Under a very thick stamp on a blurred or strongly compressed scan the text can lose strokes: check it against the original with Compare. Scans at 300 dpi work best.
- **Put back**, in Edits, puts it back where it was. The program guesses whether it is a seal and you decide with "This is a seal". What is not a seal goes back over changed text too; a seal does not, until those changes are undone.
- **Replace text on the page** puts the framed text in place of other text on the page, aligned left, centre or right.

## 7. Rebuild page (faxes and scans)

Rebuild page writes every text line of the page again as PDF text, which you can then edit, find and copy like any PDF. It suits faxed and scanned forms.

1. Press Rebuild page. A document of several pages asks whether to rebuild them all (one font for the whole document) or only the page in view.
2. Choose what happens to what is not text (table lines, logos, photos, seals, signatures):
   - **Split into objects**: table lines become vector lines, the other parts pictures of their own with the paper transparent, and the page turns white.
   - **Keep as one picture**: only the text is taken off the picture.
3. Check the result: Apply keeps it, Cancel puts the page back, and Show original compares the two.
4. Afterwards click a line to fix anything that was read wrongly.

macOS has a layout model built in that keeps each photo, chart and seal one object. On Windows install the layout plugin (about 130 MB); without it the parts are grouped by how close they are.

### Moving or deleting the split-off objects

After a rebuild with Split into objects, click a picture or a line where there is no text to pick it:

- **Drag** it to move it, or use the **arrow keys**: 1 pt a press, 10 pt with **Shift** (presses in a row become one edit after a pause of about half a second).
- **Delete** takes it off the page; **Esc** or Done ends. The right-click menu has Delete too.
- Undo takes back each move or deletion.
- A project with a moved or deleted object needs version 0.1.57 or later.

## 8. Find and replace

Press Find (⌘F / Ctrl+F).

- Options: Match case, This page only, and Regular expression (in the replacement, `\1` or `\g<name>` inserts a group).
- **Replace all** checks every occurrence first and replaces only those that can be replaced safely, as one step to undo.
- Text in images and scans is found too. Pages not read yet are read one by one, and their results appear as they come. With Also match doubtful characters, characters that are hard to read are also compared by their other possible readings.
- Replacing in images is done on its own: Check replacements in images tries each one, then Replace N in images. Every changed line is read again, and one that does not read as the new text is left alone.

### Traditional / Simplified

ReGlyph never converts between Traditional and Simplified on its own, only when you ask for it here.

1. Press Find, switch to Traditional / Simplified, and choose the direction.
2. "Change the words too" also changes vocabulary (軟體 ↔ 软件, 滑鼠 ↔ 鼠标); unticked, only the characters change.
3. Press "Find what changes". Every place is listed with its new form; untick what should stay.
4. Press "Check all", then "Convert". The progress is shown, and you can cancel. It is one step, undone at once.
5. Text in images and scans is listed below, and checked and converted apart, about 1 to 3 seconds a line; lines printed alike are drawn in one font. Doubtful readings are not converted: click the page number to open that line yourself. Seals, stamped company names and lines of Japanese are left alone too.

The conversion follows OpenCC's dictionaries; but everyday words (項目, 設備, 文件, 行程) are not turned into computing terms. Still look over the words (台湾 is written 臺灣).

## 9. Saving

- **Save As** (⇧⌘S / Ctrl+Shift+S) writes a new PDF or image; **the original is never overwritten**. A PDF records "modified by ReGlyph", the version and the time in its XMP metadata, nothing of its content.
- An image saved as a PDF carries the recognised text as an invisible layer, so it can be searched and copied.
- **Save Project** (⌘S / Ctrl+S) keeps your edits in a `.reglyph` project to go on with later. A project holds only the edits: keep the original where it was, or move it together with the project.
- Closing the window with unsaved edits asks first.

## 10. Your own data (kept on this computer only)

These are in the Plugins panel, off until you turn them on, and can be deleted at any time:

- **Personal word list**: a text file with one word per line (company names, products, part numbers). Open word list file to edit it, then Refresh.
- **Record of corrections**: when on, each corrected line is kept with its picture, to test and improve recognition later. It can be exported or deleted.
- **Glyph library**: with Keep letters of scanned pages on, the letters of scanned pages are kept by style (one fax machine, one typeface and size). When letters are copied one by one, a character this page lacks can come from your other documents printed the same way. Collect from old documents reads whole folders at once, and a library from another computer can be merged.
- The **ReGlyph Glyph Library** app (macOS and Windows, self-contained) collects letters on other computers and makes a style with enough letters into a font file for font matching. See [glyph library](glyph-library.md).

## 11. Plugins

Plugins are downloaded separately from the same release page as ReGlyph, with names such as `ReGlyph-formula-1.0.0.rgplugin`, and installed in the Plugins panel. ReGlyph takes only plugin files published with it and downloads nothing by itself. There are two:

- **Formula**: adds formulas of mathematics, physics and chemistry.
- **Layout** (Windows only): tells photos, charts and seals apart when a rebuilt page is split into objects.

See [plugins](plugins.md).

## 12. Right-click menus

- **On a page**: Edit the text here, Edit the whole line, Edit only this character (PDF); Copy the line's text; Correct the reading and Add to the word list (scanned pages); Add text here (PDF); Copy or cut a part.
- **In an edit box**: black, red, blue or another colour for the text, or its own back; Cut, Copy, Paste and Select all in the box; and the box's other buttons.
- **In Copy part**: Copy, Cut, Paste where you right-clicked, Delete, and the panel's other buttons.
- **On a picked object**: Delete, Done.

## 13. Keyboard shortcuts

On Windows use Ctrl where macOS uses ⌘.

| Action | Keys |
| --- | --- |
| Open | ⌘O |
| Save Project | ⌘S |
| Save As | ⇧⌘S |
| Undo / Redo | ⌘Z / ⇧⌘Z |
| Find | ⌘F |
| Zoom in / Zoom out / Fit width | ⌘= / ⌘- / ⌘0 |
| Apply / Cancel (edit box) | Enter / Esc |
| Add text: new line / apply and go to the next blank | Shift+Enter / Tab |
| Copy part: Copy / Cut / Paste | ⌘C / ⌘X / ⌘V |
| Move picked text or an object | Arrow keys (Shift: bigger steps) |
| Delete a picked object | Delete |

## 14. Privacy

- Documents are processed only on your computer; nothing about their content or your use is uploaded or collected.
- Update checking is off by default.
- Only fonts installed on the computer are read; ReGlyph bundles no operating-system proprietary fonts.

## 15. What it cannot do, or not well

When ReGlyph cannot do something well it says so, rather than giving a result that looks right but is flawed. The main limits:

- With fewer than 5 Chinese characters, or a scan below 200 dpi, similar Hei or Song typefaces cannot be told apart reliably.
- When the original font is not on the computer, a substitute Chinese font may visibly differ in stroke style.
- Text on security patterns is refused; text on photographs needs "Edit anyway", and the repair may show. Very fine straight lines in colour are sometimes taken for a security pattern.
- Very small or blurred print in photographs is often read wrongly. When the characters to change are not found in the picture you are told, and nothing is applied.
- In some PDFs one shape stands for two or three letters, such as a joined "fi", or letters that touched in a scan. You can edit them like any other text. When you change only one of these letters, the others are cut out of that shape, so the word keeps its look. Where the scanning software read the letters wrongly, the cut can be in the wrong place: check the preview. To change their size, place or colour, select all the letters of the shape.
- Vertical Chinese in images and scans can be edited within a column, but a column cannot be moved or resized, and one whose characters are not evenly spaced can only be read. Text is reflowed within one paragraph only: paragraphs below are not pushed down, and it does not go on to another column of text or page. Table structure is not supported yet (vertical and rotated PDF text can be edited).
- A black stamp on black print cannot be told apart from it. Two stamps of different colours over the same text leave smudges when taken off.
- Editing a digitally signed PDF always invalidates the signature.

For more see the [README](../../README.md), the [changelog](../../CHANGELOG.md) and the [quality report](quality-report.md).
