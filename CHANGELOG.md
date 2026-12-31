# Changelog

All notable changes are listed here. Versions follow [Semantic Versioning](https://semver.org/).

## 0.1.76

- Fixed: some PDFs set their letters apart one by one. Changing one character of such a word drew the whole word together, and letters that were not changed moved. They now keep their spacing, and a new letter takes the spacing of the word. When the new text would not fit, the letters move together only as far as they must.
- Fixed: after text of a PDF was cut and pasted, the check after saving could say that the old text was still there, although the file was right. Text that really stayed behind is still reported.

## 0.1.75

- Fixed: in a word with two or more shapes that stand for several letters each, changing a letter of one could set the whole word in another font, such as Times New Roman. All of them are now cut into their letters, so that the word keeps its look.
- Letters cut out of such a shape that still stand side by side no longer show a hairline between them.

## 0.1.74

- Fixed: in some PDFs made by scanning software, changing one letter of a word could change the shape of letters that were not touched, such as an I that became a T. They now keep their own shape.
- Text in which one shape of the font stands for several letters, such as "fi" in many typeset PDFs, or letters that touched when a page was scanned, can now be edited like any other text. A click on it used to say that it cannot be edited. Letters you do not change keep their shape; when you change one letter of such a shape, the others are cut out of it, so that the word keeps its look. Where the scanning software read such letters wrongly, the cut can be in the wrong place: check the preview.
- Fixed: some edits of text in a picture said they were done and changed nothing on the page: very small print in a photo that was read wrongly, and text of the page itself drawn over a picture. ReGlyph now says why and applies nothing.

## 0.1.73

- Fixed: on a page of PDF text, a number whose font lacks a new digit was set in Times New Roman whatever the font was, so that a price in Microsoft JhengHei came out with serifs. The number now takes an installed font of the same kind, and of a sans font the one whose strokes are about as thick. Ming, Kai and unknown fonts still take Times New Roman first, as before. DengXian, Segoe UI, Aptos, Trebuchet and other common fonts whose names do not say their kind are known too.
- Fixed: some fonts in PDFs call their hyphen a soft hyphen (U+00AD). The minus sign of an amount was then missing from the edit box, the search list and the history, although the page shows it; searching for "-338" did not find it, and a typed hyphen came out in another font.
- "Take off the upper layer" on a scan now says so before a piece of a photo in the frame would turn grey or lose a corner. "Take it off anyway" takes it off all the same.
- Fixed: the panel of "Copy part" covered what was framed near the top middle of the page, and could not be moved. It now steps aside, also for the place where a copy is pasted or text is replaced.
- Fixed: in a compressed colour scan, taking off a stamp in thick ink could take strokes of the print under it, or leave grey marks where the ink ended. The print now stays far more complete, and where fine print stood under thick ink ReGlyph asks to compare it with the original.
- Fixed: in a scan, a digit, letter or mark that was not read was often not noticed either, because the characters beside it were taken to be wider, so that an edit of the line could wipe it out without a warning. Most are now noticed and kept, and where it is not certain ReGlyph asks to check the preview. Scanned pages read before are read once more.
- Fixed: doubling a letter beside one that was not read said it was done and changed nothing.
- Fixed: on faxes and poor scans, a new digit or letter could come out much too large, too small, on the rule below the line or above it, when a pattern, a rule or a neighbouring line was in the line's box, and where letters run together the rest of the word could be drawn again in another font. Size and place now come from the letters of the line that agree with each other.
- ReGlyph now also asks to check the preview when a new character stands clearly off the line or in another size, and always when the line could hardly be read.

## 0.1.72

- Fixed: on a page of PDF text, a frame that cut the edge of a stamp left the stamp and took the page's own coloured print instead, such as an invoice's red title, without a warning. A stamp that is at least half in the frame now goes whole. One the frame only touches stays, and so does the print: ReGlyph asks to frame all of it.
- Fixed: the same happened when the stamp is one object that several pages share. ReGlyph now says why it cannot be taken off one page.
- Fixed: a see-through picture across more than half of a page of PDF text was taken for the page's scan, so the watermark stayed and the page's coloured text went.
- Fixed: on a colour scan of 200 dpi or less, taking off a stamp broke the thin strokes of the black print under it, so that a number could be misread, without a warning. They now stay whole. Under very thick, wet ink in a strongly compressed JPEG a stroke can still be lost: compare with the original there.
- Fixed: on a page that is both turned and cropped, text you add landed off by the margin that is cropped, text covered by a shape was not recognised, and a stamp framed whole could be refused.
- Fixed: on a page of PDF text, a stamp on bare paper whose edge the frame cut was taken off in part: its words went and its ring stayed, or a piece of the picture was cut out. It now goes whole when at least half of it is in the frame, and stays whole otherwise.
- Fixed: a stamp in the same colour as the form's own title, labels or grid could leave its ring or a word behind, or take letters of the title with it. A stamp with a thick frame could also stay although ReGlyph said it was taken off.
- Fixed: a watermark word framed closely was refused, because its letters' boxes are taller than what one sees.
- Fixed: the edit box showed a wrong font size on pages that scale their text, such as 3.9 pt for text of 11 pt.

## 0.1.71

- Fixed: taking a stamp off a page of PDF text also took off the page's own coloured print beside it, such as the dark red title of an invoice under its seal, without a warning. Coloured text and shapes now only go when they lie over something else. When nothing in the frame does, all the coloured text in it goes, as before.
- Fixed: such a stamp could then not be put back before the text was. What was taken off in one step now goes back in one.
- Fixed: on colour scans, taking off a stamp thinned or broke strokes of black print in the frame, and a frame with black print only was accepted and damaged. ReGlyph now says that there is no coloured ink there, and print the stamp does not touch stays exactly as it was.
- Fixed: in images made by a program, a thin table rule beside or under a stamp lost a piece when the stamp was taken off.

## 0.1.70

- New: "Copy part" can take off what lies over the text and leave the text: a coloured stamp or pen mark on a scan, and stamps, watermarks, pictures, comments and coloured text or shapes on a page of PDF text. A black stamp on black print cannot be told apart from it.
- New: the history puts it back where it was. ReGlyph guesses whether it is a seal; you decide, with "This is a seal". A watermark, a logo or a picture also goes back over text changed meanwhile. A seal goes back only while the text under it has not changed.
- New: "Edit anyway" for text in scans and images that was refused because the background cannot be repaired well, the text has an outline or a shadow, or a character there was not read. It is at your own risk, for that edit only, and can be undone. The text of a seal and text on a security pattern stay refused.
- Fixed: on PDF pages, text drawn more than once in the same place (bold made by drawing it twice, a shadow, an outline, an invisible copy) was changed in one copy only, and the old text stayed visible or could still be found. All copies are now changed together, and Find counts them once.
- Fixed: PDF text that a picture of the whole page covers was edited although the page shows the picture. The picture is now edited instead, as in other scans.
- Fixed: ordinary text in red or blue was refused as the text of a seal when a seal stood near it, or in tables, lists and boxes about as tall as wide, such as the column headings of an invoice. Only text that a seal's frame stands around is refused now. Faint and worn seals are told more often.
- Fixed: halftone print, squared or ruled paper, hatching and brick walls were taken for security printing, and text on them was refused.
- Fixed: a worn 0, 6, 8 or 9 broken from top to bottom could be copied to a new place with a part missing, such as the tail of a 9. It is now compared with the size of the line's other digits.
- Projects that use any of this cannot be opened in earlier versions.

## 0.1.69

- Fixed: after a correct edit of a short line in a scan or image, such as a number in a table cell, ReGlyph often asked you to check it. It now looks a second time, at the line alone, and only warns when neither reading says what you typed. On faxes there are fewer needless warnings too.
- Fixed: an edit that wiped out the character beside the new one could go without a warning where that character had been hard to read before.
- Fixed: in a label of two short lines in a narrow table cell, a narrow character on a line of its own (人 below 付款) could be left unread, and a click on it opened the line beside it. Pages read before are read once more.

## 0.1.68

- Fixed: in scans and images, a new Chinese character in a label with wide spacing (戶　名, 金　額) was put up to a character too far to the left. It now stands where the old one did.
- Fixed: in scans and images, a label of two short lines in a narrow table cell (付款 above 人) was read as one line, and an edit drew the characters over each other. The two lines are now read and edited apart. Pages read before are read once more.
- Fixed: a character taken from such a table cell brought the side of the cell or a part of the line above or below along.
- Fixed: in scans and images, a new character taken from another line of the page was a little blurred, and often a little too large. Where the two lines are printed at one size, its pixels are now used as they are. In screenshots and pictures made by a program it can also come from text of another colour, such as black text for a blue link, and is drawn in the colour of the line.
- Fixed: a character with a gap in the middle (银, 比) could be taken without its left part, and one above an underline could bring specks of the line along.
- Fixed: in a line of two colours, such as a blue link between black brackets, a new character came out gray. It now has the colour of the one it replaces, and characters that move along keep theirs. Coloured text also keeps its hue when a new character is drawn darker.
- Fixed: in small coloured or gray print, a new character came out a little darker than the ones beside it.
- Scans and images: after an edit, ReGlyph now reads the line again. When it does not say what you typed, as can happen on a blurry fax, on print over a pattern or where letters run together, the edit box asks you to check the preview, and a yellow bar says so once more when you apply it anyway. The edit itself is not refused.
- Fixed: on blurry scans and faxes, and in monospaced print, a changed letter or digit often landed beside its place: over its neighbour, half a character off, or in place of a comma. The place of every Latin letter, digit and mark is now taken from its ink. Pages read before are read once more.
- Fixed: on such pages a new letter could come out too small or stand too low. It now follows the size and the baseline of the rest of the line.
- Fixed: where lines stand close together, as on faxes, changing a letter also wiped out the feet of the letters above it, or a piece of the rule beside the line. These now stay.
- Fixed: a scan opened a second time was compared with the fonts of every language, not only those of its own, and could get a worse font than the first time.

## 0.1.67

- Fixed: in scans and images, a changed character could still be taken from a coloured stamp when the line being changed was hard to read, or when the stamp was pale.
- Fixed: a worn 0 broken in two could be copied without its smaller side, looking like a C.

## 0.1.66

- Fixed: in scans and images, a changed digit could be taken from a coloured stamp on the page: pale, in another face, and with a piece of the bracket beside it. Characters are now taken only from print in the same colour; where there is none, a font draws them. "Copy the page's own letters" follows the same rule and asks you to frame the character yourself.
- Fixed: in scans of Traditional Chinese, characters such as 價, 適 and 種 read as 价, 适 and 种 were neither corrected nor marked. They are now treated like other Simplified characters: corrected when the picture shows the Traditional one, and marked for you to check. Words such as 拮据 stay as they are.
- Fixed: after saving a scan, the check could report a change outside the edits when the new text was wider than the old with as many characters (WMWM for till, 件 for a bracket).
- Fixed: on PDF pages, the edge of a photo beside a text was offered as a blank to fill in.

## 0.1.65

- Text recognition: Japanese, Traditional and Simplified Chinese are read with far fewer errors in scans and faxes. In our test pictures of scan quality, wrong characters went from 2.8% to 0.4% in Japanese, from 2.8% to 0.7% in Traditional and from 0.4% to 0.2% in Simplified Chinese. Fewer small kana and characters at the end of a line are left out. Pages read before are read once more.
- Text recognition: a Traditional or Japanese character that the print makes look like the Simplified one (額 and 额) is now read in the form that fits the page, when the picture supports it. Each one is marked and listed for checking. Simplified text in a Traditional document stays as printed; nothing is converted.
- Fixed: in Japanese pages, characters such as 会 and 国 were marked as belonging to another script.
- Fixed: after editing the picture of a searchable PDF, such as one saved by ReGlyph, search and copy could still give the old text. The invisible text now follows the edit, also when it has the words apart, was read without the spaces, or has a character of the line read another way. No real font is added to the file for it any more, so the file stays small.
- Fixed: after an edit in a scan or image, or undoing one, the green box of the line kept its old length. The boxes of the page are now found again. Not on slow computers (without AVX2 or with two CPUs), where the next click would have to wait for it; clicking the text reads the whole line there, as before.
- Fixed: in a scan with a large title, a long stroke of a character could be taken for a line to write on, and a small blue dashed box appeared over the title.
- Fixed: near the right edge of the page the edit box became narrow and cut off the name of the font. It now keeps its width and stays clear of the scroll bars.

## 0.1.64

- Fixed: the box "Allow going over the line" (or "Allow overlapping the next text") disappeared once it was ticked, so it could not be taken back and later text in the same edit box went over without a word. It now stays, ticked, until you untick it.
- Scans and images: what ReGlyph says about an edit, such as that it does not fit or why it is refused, is now right under the text. It was at the end of the edit box, often below the window.

## 0.1.63

- PDF numbers are now written exactly as you type them. ReGlyph used to rewrite them in the format of the original (1250 as 1,250.00). When the document writes its numbers in another way than you typed, the edit box says so, and one click takes that form.
- That form goes by the document, not by country: thousands separators, decimals and currency signs as in the original, and where that does not tell (980 becoming 1250), as in the other numbers of its column, or for amounts those of the page. In a column where each number has the decimals it needs, such as quantities and unit prices (3, 10, 2.5), no zeros are suggested.
- PDF numbers written as 1.234,56, 1 234,56, 1'234.50 or 12,34,567 are now recognised and selected whole, also where thousands are separated from five digits on only, as in Spanish or Polish. ₩, ₹, €, CHF and more currency signs are recognised too, and the decimal comma can be aligned.
- Fixed: a number starting with zero, such as a telephone number, lost the zero when it was edited in a PDF, and the dash of a code (AB-12345678) or a date was taken for a minus sign.
- PDF tables: text that gets longer, is wrapped or made larger no longer goes over the lines of its table cell while the edit is reported as fine. ReGlyph says that it does not fit in the cell; you can still let it go over. Centred text and text at the right of its cell stay set that way when there is no room to the right.
- Scans and images: the same now holds for tables with solid lines. New text stays in its cell, or ReGlyph says that it does not fit; you can still let it go over. Tables with dotted, dashed or broken lines are not covered.
- Fixed: in scans, text of two neighbouring table cells was sometimes read as one line, so a longer first one pushed the second along. Such lines are now cut at the table line. Pages read before are read once more.
- Fixed: in scans and images, a character that text recognition missed vanished, or was drawn over by its neighbours, when text before it on the line was added or removed. It is now kept and moves along with them, and typing it back does not put it in twice. When it stands among characters that are replaced or deleted, ReGlyph says that a character was not read and asks you to correct the reading first.
- Fixed: a line with a missed character was matched too wide, so new text stood too far apart.
- Images and scans: ReGlyph now checks that the old text is really gone and that the repair does not show. Where a flat patch would show, or an outline or a shadow of the old text would stay, it refuses and says why. More text on photos is refused than before; it used to be edited with visible marks. Edits in projects saved earlier stay as they are.
- Images and scans: text on a fine, regular pattern that may be security printing, as on certificates and cheques, is not edited. Before, most of it was, leaving a blank patch in the pattern.
- Fixed: text on colourful photos was often taken for text under a stamp.

## 0.1.62

- Fixed: in scans and images, new Chinese characters could be in another kind of font than the line, most often Song or Hei in a form set in Kai. Each character of the line is now compared with the font, not only the line as a whole.
- Fixed: after about 20 edits of the text on one scanned page (300 dpi A4), every later edit and every undo on it failed.
- Fixed: "Push on to the next lines" said that there was no room below when the full stop at the end of the paragraph had been read by itself.
- Fixed: the check after saving reported changes outside the edited lines in scans with a coloured stamp, for lines that became longer, and in PDFs whose fonts hold traced strokes. It works for JPEG and other image files now, where it could fail or report the whole picture.
- Coloured stamps in JPEG scans keep their colours better when a page is edited and saved again.
- Fixed: a JPEG that is stored turned, as phones do, was edited at the wrong place.
- Fixed: in small table cells and under dirty or crowded lines, new characters could be much too large or stand on the next row.
- Clicking a picture that holds only a line, with no text, no longer ends in an internal error.

## 0.1.61

- Vertical Chinese in scans and images is read: click a column to see and copy its text or correct the reading, and Find looks in it too. Columns are read from right to left, and an image saved as a searchable PDF holds their text. A column whose characters cannot be told apart one by one can be read but not edited, and ReGlyph says so.
- Vertical Chinese in scans and images can be edited: change, add or remove characters, delete a column or give characters another colour. Characters that stay keep their pixels, and what follows moves down or up as it is. Marks such as ，。「」 stand where vertical text has them. Find and replace and Traditional / Simplified conversion change columns too. A character that text recognition left out keeps its place, and typing it does not put it in twice. A column cannot be moved or resized yet.
- Scans and images: text that has become too long for its paragraph can be pushed on to the next lines, and shorter text can be filled up from them, in horizontal and vertical text. Only when ticked, with a preview, as one edit. Characters already on the page are moved, not redrawn. When there is no clear paper for a line more, ReGlyph says how many characters do not fit; it is not offered in forms or where no paragraph can be told.
- Fixed: in blurred scans, new Chinese characters were darker and sharper than the ones beside them, with speckled strokes. They are now as soft as the line itself.
- Fixed: in scans and images, a character borrowed from elsewhere on the page could be much darker than the line it was put in. It now gets that line's own tones.
- Fixed: in blurred scans, the characters pushed along by an insertion lost the dark core of their strokes and looked faded. They now keep their own tones.
- Fixed: in scans and images, a letter borrowed from the page could come out of a joined "ffi" or "fi" and look like another one ("main" like "mafn").
- Quitting no longer waits for text recognition that is still loading or reading a page.
- Fixed: in scans and images, a new Chinese character that the matched font does not have was left out without a word. It is now drawn in a similar font that has it.

## 0.1.60

- Replacing Chinese text in a PDF with a font other than the original: the new characters are now as heavy as those around them. The substitute was chosen by name alone, so bold text could get a thin one and regular text a heavier one. Replacing or converting many places at once is also faster.
- Fixed: with the Find panel open, opening another document left the earlier one on the page beside it, also after Close File.
- Traditional / Simplified conversion of scans: far fewer lines are refused. A line was left alone when OCR misread any character in it, changed or not, or read the lines around it too; only the changed characters count now. New text in Kai print is Kai, commas and numbers between converted characters stay as they are, and each new character stands where the old one was. A company name stamped in a hand of its own is left alone, and so are lines of Japanese.
- Traditional / Simplified conversion with words: everyday words are no longer taken for computing terms. 信用代码 became 信用程式碼, 项目名称 became 專案名稱 and 行程安排 became 进程安排; such words now keep their meaning and change only their characters. Compounds like 源代码 and 应用程序 still change.
- Replacing or converting many places shows how far it is, and can be cancelled until something has changed.
- The Find panel's list is readable after a check: the text no longer shrinks to one character a line beside the status.
- Compare: a large character whose parts stand apart is one place, not two.
- A PDF font with a Chinese name (楷体, 標楷體, 宋体, 微軟正黑體) is recognised, also when the name is stored in a Windows code page: Kai text gets a Kai substitute instead of a Hei one, and the Document fonts panel shows the name.

## 0.1.59

- Traditional / Simplified conversion, in the Find panel: only when asked for, in either direction, with or without changing the words (軟體 / 软件). What would change is listed first with its new form, and what is unticked stays. Text in PDFs and in images and scans; in a scan, lines printed alike are drawn in one font.
- Replacing text in images: a line is no longer refused because reading it back lost a punctuation mark.

## 0.1.58

- Compare: each page as it was opened beside the page as edited, scrolling together, with the places that differ framed and Previous and Next to go through them. The edited one can be edited as usual.
- Editing text in a scan: a character the line lacks is now copied only from other lines of the page printed at the same size and weight. A bold heading's digit or a small footnote's one came out too heavy or too light among the line's own; such characters are now drawn with the font.

## 0.1.57

- The pictures and lines a rebuilt page was split into can be moved and deleted: click one where there is no text, then drag it or use the arrow keys (Shift: 10 pt), or press Delete. Each move is one edit, so Undo puts it back. Projects with such a change need this version or later.
- A user guide in Traditional Chinese, Simplified Chinese and English (`docs/user-guide.md`, `docs/zh-CN/user-guide.md`, `docs/en/user-guide.md`): opening files, editing PDF text and scans, adding text, Copy part, Rebuild page and its objects, find and replace, saving, your own data, plugins, right-click menus and keyboard shortcuts. The READMEs link to it.
- Fixed: an edit could fail with "no such file … work/w…_7.pdf" when another ReGlyph core started on the same computer (a second window, the Glyph Library app, a test run): each core cleared the scratch folders as leftovers, also the working copies and previews of documents open in the others. Now each running core keeps its scratch files in a folder of its own and holds a lock on it; a core that starts clears only the folders of cores that have ended (ADR 0021). The core tests no longer use the cache of the ReGlyph in use.

## 0.1.56

- A right-click menu in the PDF edit box too: black, red, blue or another colour for the text, or its own back; cut, copy, paste and select all in the box; delete the text, edit the whole text, apply, cancel.

## 0.1.55

- Right-click menus. On a page: edit the text here (or the whole line, or one character), copy the line's text, correct the reading or add to the word list (scanned pages), add text here, copy or cut a part. In the image edit box: give the selected characters (or the whole line) black, red, blue or another colour, or their own back; cut, copy, paste and select all in the box. In Copy part: copy, cut, paste where you right-clicked, erase, take the lines too, and the panel's other buttons. The WebView's own menu, whose Reload could drop unsaved edits, now appears only in text fields.

## 0.1.54

- Text colour of image edits: characters selected in the text read above the edit box now count, as well as those selected in the box; only the box's selection counted, so a colour picked after selecting there went to the whole line. With nothing selected, the box now says so beside the colour.

## 0.1.53

- Editing text in a scan: a new Text colour picker in the image edit box. Only the characters selected in the box change colour (one character, a word, or the whole line; with nothing selected, the whole line), whether they were edited or not. They are not redrawn: each keeps its own shape, edges and grain, and only the colour of its ink changes. Text drawn as shapes and a moved or resized line cannot be recoloured yet.

## 0.1.52

- A typewriter font, Courier Prime (SIL OFL 1.1), is now bundled. Editing text in a scan: a line typed on a typewriter or printed by a fax (its characters at an even pitch) is now also tried with the typewriter faces installed (Courier Prime, Courier New, Courier), which matching by outline alone seldom ranked at all; the closest is kept. Such a line redrawn whole came out in an unrelated sans-serif face, notably on Windows, which has no face close to a typewriter's. Rebuild page can also use Courier Prime for typed lines.

## 0.1.51

- Editing text: a new Text colour picker in the edit box. It starts at the text's own colour; another colour applies only to the text you edit, and the rest of the line keeps its own.
- Editing text in PDFs whose fonts keep their widths in an object of their own (`/W [ 0 45 0 R ]`, as some producers write): the widths were misread, so an edit could say it needed thousands of points more room, or push the rest of the line off the page. They are now read correctly.
- Editing text in a scan: when a line had to be redrawn whole with a substitute font (no installed font close to the print's, as can happen on Windows with a typewriter-like print), the new text came out grey and thin beside the lines left alone. The fit to the substitute font makes up for its shapes with a lighter colour and more blur, and the new text was inked with that colour and thinned against that blur. It is now inked with the colour of the line's own strokes and weighted against the blur it is drawn with, so it is as dark as the print.

## 0.1.50

- Copy part: a new option, Cut lines too (off by default), makes Cut and Delete also take off the lines and shapes wholly inside the frame, such as an underline or a tick box; left off, they stay, so a table's rules are not cut. Copy brings the lines as before. The tool is now named 剪貼 / 剪贴 in Chinese (it was 剪貼圖片 / 剪贴图片), since it copies text and lines as well as pictures.
- Copy part on a scan with text drawn over it: a part copied, cut or pasted on its own page is now copied as the page shows it. A page whose scan had its letters taken off and written again as PDF text over it (rebuilt or edited by another program), or with a signature or lines put on it, is still one scanned image, and a part of it was copied from the scan's pixels alone, which are blank paper there: the paste came out empty. The scan's own pixels are pasted as before, and what is drawn over the scan goes on top as it is: text stays text, so it can be searched, and in a font that is installed it becomes added text that can be edited; lines and pictures stay sharp. A PDF producer's font names such as `*Microsoft JhengHei-Bold-7359` are now matched to the installed font. Cutting or erasing such a part also deletes the text over it and erases the pictures in it. See `docs/architecture-plan.md`, section 6.

## 0.1.49

- Copy part: the Paste button puts the paste just below the copied part (on another page, where the part is on its own page). Before, it pasted where the pointer had last left the page on its way to the button, which is under the panel, so the paste looked empty or out of place. The copy that follows the pointer now shows the copied part, not an empty frame.
- Copy part on a searchable scan (a scan with an invisible OCR text layer): the invisible text in the part now goes with it when pasted, on the same page or another, so the pasted text can be searched and copied too; cutting or erasing a part also takes its invisible text off, so search no longer finds text that is no longer shown. See `docs/architecture-plan.md`, section 6.

## 0.1.48

- Windows: a folder or file name with Chinese characters no longer breaks image edits. When the data folder had one (a Chinese Windows user name), image-edit previews were not shown; saving an image as TIFF, BMP or WebP into such a folder failed with "cannot write"; and fonts installed under such a path were left out of font matching and image edits. OpenCV and FreeType cannot open those paths on Windows, so the core now writes pictures and reads fonts through Python. The Windows release check now runs with its data folder under a Chinese name.
- Font files from the glyph library: a style with enough digits, letters and punctuation (at least 16) can be made into a font file in the glyph library tool or in the Plugins panel's Glyph library section (Font files → Make a font). Several samples of each character are combined and traced into smooth outlines; typewriter and fax styles keep one advance for all. Font matching then treats it like any other font. It stays on this computer, for your own use. See ADR 0020.
- Copy part works like a clipboard, on any page: frame a part, Copy (⌘C / Ctrl+C) or Cut (⌘X), point where it goes, on the same page or another, and Paste (⌘V or a click); Enter applies. Delete (or Backspace) erases the framed part, so several lines, a table cell or a stamp can be taken off in one step, and a cut that is never pasted is erased on Done. On a page of PDF text the characters, comments, form fields and stamps in the part are deleted (the rest of their lines stays in place; lines and shapes stay). Pasted from PDF text onto PDF text, a part keeps its lines and pictures sharp, and its text becomes added text that can be edited when its font is installed. Turned pages work as they are shown. A cut to another page is one step to undo. See `docs/architecture-plan.md`, section 6.
- Copy the page's own letters no longer cuts the characters beside the one it changes on lines that are not evenly spaced: Han beside digits (`¥100,000.00元`, `2026年11月16日`), proportional print, or digits set 1 px apart (a 19-digit account number). Such a line is measured character by character: only the changed character's own ink is erased, the ink beside it is kept from the erasing's soft edge, and the new character is set on the middle and bottom of the old one. Monospaced fax and typewriter lines are changed as before. See `docs/architecture-plan.md`, section 6.

## 0.1.47

- A glyph library: when text in a scan is changed by copying the page's letters and the new text has a character the page lacks, the letter can come from your other scans and faxes printed the same way. Turned on in the Plugins panel (off by default), ReGlyph keeps, in the background, the letters OCR is sure of from scanned pages as opened (never from pixels it changed), grouped by style: letters of a group look like each other's (shared letters compared by shape), are as big, as heavy and as soft. A letter is used only from a group whose shared letters look like the line's own; it is sized and set on the baseline by the line's digits and capitals (or Han characters), and laid on in the line's ink. The preview says which characters came from the library, and the edit carries them, so it replays the same without the library. At most 5 samples of a character per group and 100 MB in all, on this computer only. A batch tool, `tools/glyph-library/` (double-click on Windows and macOS, ReGlyph's own Python), reads a whole folder of scans into the library; a library built on another computer is merged from the Plugins panel. The Windows release check runs its `.bat` with the zip's own Python. See ADR 0019 and `docs/glyph-library.md`.
- Collect from old documents in the Plugins panel: add folders of scans, faxes or pictures (the list is kept), find the files whose pages can lend letters (with how many pages are new and which files are passed over: PDFs of text, PDFs that need a password, pictures too small to be a page), and collect them with a progress bar and a Stop. Pages are read after anything clicked, so ReGlyph stays usable meanwhile; a page is collected once. The batch tool shares this search and its folder list (`--find`, `--saved`).
- ReGlyph Glyph Library, a tool app of its own for macOS (DMG) and Windows (portable zip): it carries the core and recognition, so letters of old scans can be collected on any computer without installing ReGlyph. Its window shows what the library holds, the folders to read and the files found in them, collects with progress, the time left and a Stop, and turns the library on, merges or deletes it. It is the same shell and core as ReGlyph with a window and name of its own; the Windows release check starts it.

## 0.1.46

- A private test set: `tools/private-eval/private_eval.py` reads the record of corrections (the exported zip, or the record in ReGlyph's data folder) again with the current OCR pipeline and gives the character error rate of the recorded reading, the current reading and the current reading with the word list, for all lines and for fax, scan and photo lines apart; `--compare` compares with an earlier report line by line. The report holds the user's own text, so it is written only to a folder outside the repository, and `.gitignore` covers the usual names of exported records and reports. ReGlyph's own Python runs it: on Windows double-click `private-eval.bat` beside an unzipped ReGlyph folder, on a Mac `private-eval.command`; each run writes a dated report beside it and is compared with the run before. The Windows release check runs the `.bat` with the zip's own Python. The user's guide is `使用說明.txt` / `HOW-TO-USE.txt` in `tools/private-eval/`; see `docs/private-testset.md`.

## 0.1.45

- Correct reading: in the recognised-text box, a line's reading can be corrected without changing the picture. Search, copy and searchable PDFs use the corrected text; the correction is kept in `readings.json` in the data folder and applies only where the line still reads as it did. A misreading corrected twice is offered for the word list. An optional record of corrections (off by default, asked at the first correction) keeps each corrected line's picture and both readings on this computer, at most 500 MB, for testing and later training; the Plugins panel turns it on or off, exports it as a zip and deletes it. See ADR 0018 and `docs/ocr-corrections.md`.

## 0.1.44

- A personal word list: `lexicon.txt` in ReGlyph's data folder, one word per line, or `wrong => right`. A word of four or more characters that OCR misreads by one character in four (only where that character was uncertain or looks alike) is written as in the list, and marked; digits are never changed into other digits. It applies when results are shown, so saving the file is enough. Open it from the Plugins panel; Add to word list in the recognised-text box adds a line or the selected text. See ADR 0016.
- Password-protected PDFs open: ReGlyph asks for the password (and again when it is wrong), edits an unlocked copy kept in its cache only while the file is open, and encrypts a saved copy with the same password (AES-256, the original's permissions). Opened with the password for reading, a file that allows no changes can be viewed and searched but not edited. The password is never stored. See ADR 0017.
- The GitHub front page is the English README; the Traditional Chinese one is `README.zh-TW.md`. Both said the current version was 0.1.13: `tools/version.py --set` now writes it in both READMEs too, and `--check` fails when they disagree.

## 0.1.43

- Text found in images and scans can be replaced in a batch: below the image matches of Search, "Check replacements in images" fits each line as a single image edit is fitted, and "Replace N in images" applies those that pass, as one undo step. With no preview to look at, each line is also read again by OCR after the edit, in memory; one that does not read as the new text (letters drawn badly, or text beside them wiped out) is left alone and marked "Did not read back". Doubtful readings, lines drawn as shapes and text under stamps are left alone too; a regex search does not replace in images.
- The README's limitations and the roadmap's status are up to date (vertical PDF text, text boxes and outlined text are no longer listed as missing).

## 0.1.42

- A computer check for Windows and macOS (`tools/machine-check`, ReGlyph's own interpreter, no install): the CPU's instruction sets (x86 and ARM), memory and graphics cards, Rosetta or x64 emulation on ARM, and what ReGlyph decides from them; the OCR engine diagnosis, now also with CoreML on a Mac; and the speed test of every ReGlyph beside it. The app itself is unchanged.

## 0.1.41

- On macOS the Plugins panel lists the layout model as Built in, with nothing to install. Before, it was left out, and the plugin for Windows could be thought missing.
- On Windows without the layout plugin, the question of Rebuild page about splitting into objects says that photos, charts and seals are then grouped only by how close their strokes are, and which file to install.

## 0.1.40

- An image saved as a PDF can be searched: what OCR read is written over the picture as invisible text (ADR 0014), every script exactly as read, at a cost of a few kilobytes. A fast computer reads the page while saving (with Cancel); a slow one (ADR 0011) uses a page read before and says how to make the PDF searchable.
- Add text and Rebuild page work on images: the image is first turned into a PDF copy with its edits (the image itself does not change), to be kept with Save As.
- Rebuild page can split what is not text into objects (ADR 0015): table lines become vector lines, logos, photos, seals and signatures pictures of their own with the paper transparent, and the paper turns white. On macOS a layout model (PP-DocLayout_plus-L, Apache-2.0, about 130 MB more in the download) keeps each photo, chart and seal one object; on Windows it is the separate layout plugin `ReGlyph-layout-1.0.0.rgplugin`, and without it the parts are grouped by how close they are. Undone with the rebuild; projects holding it are format 8.
- Rebuild page writes each line in the installed font most like it, as an image edit does (the font matcher's first choice; typewritten lines among monospaced fonts). Before, a font was picked from the text alone, often a serif face for a sans-serif fax. It takes about 0.5 s a line; a slow computer matches only the longest line and uses its font for the page.
- Rebuilt lines stand where the old ones did: each is as wide as the line's own letters in its font and no taller than their ink, and Chinese lines sit on their true baseline. Sized from OCR's boxes, which are taller than the letters, a table's Chinese lines grew out of their cells and its table lines crossed them; Chinese lines were also taken for typewriting and set as Courier columns.
- One font for a whole page: in the box of an added or rebuilt line, "Use this font for all text on the page" gives the chosen font to every added text of the page (a line it lacks letters for keeps its own), undone at once.
- Rebuild page shows its result first: Apply keeps it, Cancel puts the page back as it was, and Show original switches between the two to compare. Until one is chosen the page cannot be edited or saved. Before, the rebuild was applied at once and taken back with Undo.
- A searchable scan (an invisible text layer, as made by ADR 0014 or by scanners) can be rebuilt: invisible text no longer counts as text already on the page.

## 0.1.39

- Smaller download: the Windows zip is 34 MB smaller (305 to 271 MB) and the Mac core 53 MB smaller. The apps carry an OpenCV built with only what ReGlyph uses (ADR 0013), with the same results; the Windows folder no longer carries packages nothing loads, OpenCV's video plugin, or TLS, which an offline app never opens.

## 0.1.38

- The first text read after the app starts comes sooner: what loading the OCR models prepares is kept in ReGlyph's cache folder (`models`) for the next launch, Core ML's compiled recogniser on a Mac (0.6 s less on an M1) and the graph optimised for the computer elsewhere. It is made again when the models, ONNX Runtime or the processor change; deleting it only costs that time once. About 150 MB on a Mac, up to 90 MB on Windows; no document content.
- Scans stored turned (a landscape page kept as a portrait image and shown by turning the page, as many scanners save them) can be edited: changing text in them no longer erases the lower half of the line and draws grey bars, and is quick (a preview took half a minute on a fast Mac; now about a second). Such a scan stored upright on a portrait page turned 90° or 270° is no longer refused as not being one scanned image. The scan is written back turned as it was.
- The first preview of a change to text in a picture is about a third quicker (0.7 s less on a fast Mac, several seconds on an old PC), and adding text beside a line already matched no longer matches it again: a line's font match is kept for the document until its page changes.

## 0.1.37

- Rebuild page, an option for faxes and scans (ADR 0012): every text line of the page is read, taken off the picture and written again as PDF text, typewritten lines in an installed monospaced face on the typewriter's columns, other lines in the font the app picks; rules, logos, signatures and seals stay. It can rebuild all pages, so that the document is one font throughout. Text already on a page is left as it is, and a page that is already text is skipped. Misread characters become typos to fix with a click; Undo takes back one page's rebuild at a time.
- Copy the page's own letters, in the box for changing text in a picture: nothing is drawn with a font; every character that changes is the pixels of the same character on the page (this line first, then one you framed, then another line of the same size, reading the page if need be), set in the typewriter's cells, while the others stay exactly where they are. Numbers keep their right, text its left, or choose. Meant for faxes and typewritten small print, where digits drawn with a font came out thinner and fainter.
- Characters a line lacks can be taken from the page: when changing text in a picture, the box lists them; Take from the page, frame one on the page, and the new text uses it instead of the nearest font. Meant for faxes and typewritten pages, whose letters no installed font matches and which OCR is seldom sure enough to lend from by itself.
- Copy part: on a scanned page or a picture, frame a part, drag the copy where it goes (from anywhere on the page), and Apply; Copy keeps the original and lets the same part be pasted again and again until Done, Move fills its old place like the paper around it. While it is on, clicks on the page do not open the box for changing a line. Replace text on the page swaps a character, a few letters or a line for others: frame the good one, then the one to replace; the old is removed and the new set on its bottom at its height, left, centred or right as chosen, and nudged with the arrow keys; letters touching it are left alone. The copy's paper lets what is under it show through, so no box edge is seen. It can be undone; the history lists it.
- A whole line can be deleted: Delete this line in the box for changing text (or clear the text), check the preview, Apply. PDF text is removed and the other lines stay; in a picture the line's place is filled like the paper around it, refused as an edit is on a seal, under a stamp or where the ground cannot be rebuilt. It can be undone.
- Changing text in a picture no longer waits for the whole page to be read when the new text has characters the line lacks (a minute on a slow computer, before Apply could be pressed). They are drawn with the matched font at once; when the page was read before they are still taken from its other lines. Use the document's own glyphs reads the page and takes them from there. Apply always does what the preview showed.

## 0.1.36

- On a slow computer a click on a scanned page no longer waits minutes behind work the app does ahead of time. Quick requests (a selection, matching a font) have threads of their own and never wait for OCR; the OCR worker takes the newest click first, then a page asked for, then work done ahead; a click cancelled before its turn no longer runs.
- On a computer without AVX2 or with two CPUs, a scanned page is no longer boxed, read and searched for blanks unasked: press Recognize text. On an Intel Core i5 of 2010 reading one line took about 100 seconds there, and a page several minutes. `REGLYPH_READ_AHEAD=1` or `0` overrides the guess.
- Previewing a line of an image changed back to its own text no longer ends with an internal error.
- OCR on CPUs that compute tiny numbers slowly: the models' denormal weights are set to 0 when they are converted. On an Intel Core i5-655K one line took 1.6 s instead of 92 to 171 s; what is read is exactly the same (ADR 0011).
- On a Windows computer without AVX2 text is read with the mobile recogniser, 0.3 s a line on that i5: every quality target met, Simplified Chinese and 150 dpi scans a little behind the server recogniser. `REGLYPH_OCR_REC=server` or `mobile` overrides the choice.

## 0.1.35

- The Plugins panel shows each plugin's version beside its name, and before it is installed the version to download. When a newer plugin comes with a newer ReGlyph it says so. A plugin file for another version of ReGlyph is refused with both versions named. The plugin guide has a table of plugin versions, the ReGlyph versions they work with, and what changed.

## 0.1.34

- Text can be added to a PDF page where there is none, as in the blanks of a form. Click a blank, or press Add text and click anywhere. The text starts with the font, size and colour of the text beside it and stands on the line it is written on; it can be dragged, changed, or deleted later. Enter applies, Tab applies and goes to the next blank. Blanks above a ruled line are shown while Text boxes is on. On a scan the picture itself is not changed. Text cannot be added on a seal, nor to image files yet (ADR 0009).
- Formulas of mathematics, physics and chemistry can be added to a PDF page. In the box for adding text choose Formula and write it the simple way, such as `(-b ± sqrt(b^2-4ac))/(2a)`; or LaTeX; or Chemistry, such as `2H2 + O2 -> 2H2O` (mhchem), with units as `\pu{9.8 m/s2}`. The formula is shown large, and as LaTeX to be copied, and is added only with Apply or Enter. They are drawn as shapes, so they look the same everywhere, and can be found and copied as plain text.
- A picture that shows one line of a formula, as Word makes them, can be replaced by such a formula: click it and press Make a formula. What is read from it is a draft to be checked.
- Formulas are a plugin, installed separately: download `ReGlyph-formula-1.0.0.rgplugin` from the release, press Plugins in the toolbar, then Install…, or drop the file on the window. It is the same file for Windows and macOS. It speaks the languages of the app and follows the one chosen there. Only plugin files published with ReGlyph are taken. See `docs/plugins.md` (ADR 0010).
- Typing new characters in a substitute font no longer shows other characters, or none, in the previews after the first; and with some large Chinese fonts each new character took about 6 seconds, now a fraction of one.
- Clicks and previews on PDF pages with a /Rotate setting are at the right place.
- The log on this computer (`core.log`, never sent anywhere) notes how long slow actions took: only what kind of action, no text and no file names.
- On Windows, after a few edits in a row an edit could end with an error, because an older working copy was still open.
- A picture in a Word document is no longer refused because of the blank Word puts where it stands.

## 0.1.33

- The interface language can be chosen in the toolbar (Auto, 繁體中文, 简体中文, English) and takes effect at once, menus included; it is remembered. Auto follows the system, as before.
- In Chinese, the reasons why something cannot be edited, saved or checked were shown in English; they are now in Traditional or Simplified Chinese, and so are the Yes / No buttons of ReGlyph's questions. Simplified Chinese is drawn with a Simplified font. The system's open and save dialogs on macOS follow the system language.
- Toolbar buttons that are on are filled in blue, so it shows whether Text boxes is on. The text of a scanned page is now boxed as soon as the page is shown, as on other pages, and then read in the background (it can be cancelled, and is not done while Text boxes is off); the button did nothing there before. The boxes stay after an edit. A click on text while the page is being read is answered in between and no longer waits for the whole page. Button labels stay on one line.
- Reading text in scans and images no longer takes minutes on Intel CPUs: a quarter of the recognition model's numbers are so small that these CPUs compute with them many times slower. They now count as zero, which does not change the text read.
- Scanned pages are much faster on computers without Core ML, such as every Windows PC, and no longer end in "core timeout". Reading a whole page takes about a third of the time (measured on a Mac with the CPU only: 27 s to 10 s for a full A4 form) and the OCR process keeps 0.7 GB instead of 2.1 GB afterwards. A click on blank paper no longer reads the whole page (40 s to 1.3 s), a page being read is not queued again for every letter typed, and a click gives way to the next one.

## 0.1.32

- Small print in images (lines under about 32 pixels high: screenshots, scans at 150 dpi) is changed more cleanly. New digits came out blurred, sometimes over remains of the old ones, or in another typeface, because strokes one or two pixels wide cannot be told apart, measured or erased well. Such a line is now edited enlarged three times and read back at its own pixels; what the edit does not touch keeps its exact pixels, and larger print is drawn as before. The same goes for Chinese text, whose new characters now have the softness of the print around them. At about 12 pixels, blurred print can still show small faults. Edits in existing projects are drawn as they were.

## 0.1.31

- Changing 2,269.43 to 30,000.00 in an image could write 30,000,00: the comma was read as a point (2.269.43), and then copied wherever a point was needed. Separators that do not fit their amount are now put right and marked as a correction, when the reading was unsure; the point that is copied is the one read with the most certainty; and a comma or point that may be the other is not copied at all. Pages recognised before are read again.
- Two settings that used to be one: which way the box of a text gets longer ("Grows left", "Automatic", "Grows right"), and where the text stands in its box ("Keep start", "Keep center", "Keep end", decimal point, fit). A longer text follows the first, a shorter one the second, and a text box with line breaks both: it can grow to the left with its lines at the left. The frame keeps its length for a shorter text. A project with such a text box needs this version or later (project format 6).
- Automatic chooses the side with room: figures in a column keep their right end; any other number grows to the right unless text, a table rule, the side of a cell or a picture is there, and then to the left. Text before the number is no longer moved while there is room on its right. 0.1.29 and 0.1.30 always moved "@999.10" to the left. A side that was chosen is kept: without room there the edit says so. The same goes for text in images and text drawn as shapes.
- Moving text is easier. A grip above the selection, and a margin around it, can be grabbed; "Select all of it" selects the whole text in the dashed box instead of one word; the editor steps aside during a drag. Text lines up with other text it is nearly level with, shown by a line (not with Cmd or Ctrl held), Shift keeps it to one direction, and arrow keys move it by 0.5 pt, with Shift by 5 pt. How far it was moved can be typed.
- The frame around the selection follows the new text as it gets longer or shorter.

## 0.1.30

- Text that a page draws as shapes ("converted to outlines", as design programs and some printers write it) can be edited: it was refused with "There is no picture here to edit". Clicking it reads the line; characters the line already has are copies of its own shapes, others come from the installed font that measures most like it, in the same size and colour. Moving, resizing, undo, projects and the check after Save As work as for other text. Still refused, with the reason: shapes whose characters cannot be told apart, and shapes inside embedded objects. A project with such an edit needs this version or later (project format 5).
- A click on a page that consists of shapes alone, without any picture, did nothing.
- Find also searches the text in images: scans, pictures on ordinary pages, and image files. Pages read before are searched at once; the others are read when asked (up to three without asking), the page on screen first, each adding its matches as it is done, and reading can be stopped. A match shows how certain the reading is; clicking its page number opens the line for editing. Blanks are ignored, Traditional and Simplified are not mixed, and "Also match doubtful characters" compares other possible readings too. "Replace all" still changes only the document's own text. What was read stays on this computer, in ReGlyph's cache folder (`ocr`).
- A click up to two line heights beside a piece of text, on a page with pictures, still ended in "There is no picture here to edit" (0.1.29 fixed it only up to 4 pt). It selects that text now.
- After undo, redo or opening a document again with the same edits, a page that was recognised before is not read again.
- The highlighted word in the search results could not be read in dark mode.

## 0.1.29

- Text that a PDF draws in several parts (one for each character, or "@" and "999.10" apart) is found, selected, replaced and boxed as one piece, when the parts look alike and go on from each other. Only the changed text is joined; everything else stays where it was. Parts of another font, size or colour, under another clip, in other marked content, or a word space or more apart are still separate. A project with such an edit needs this version or later (project format 4).
- An amount that cannot grow to the right grows to the left, and what stands right before it makes room: changing @999.10 to @2222.10 at the edge of the page was refused because the @ was in the way. An amount alone on its line with only a sign beside it (@, #, ±, any currency sign such as ¥, €, ₩ or NT$, a code such as USD or 新臺幣, brackets, 元) keeps its right side by default, as an amount without one did. In images, an amount at the right edge grows to the left too.
- "Keep end" and "Centre" also move the text before the edit when there is no room, not only the text after it.
- A click that just misses a piece of text selects it. On pages with pictures it was read by OCR instead, and the edit refused with "There is no picture here to edit".
- Pages that place every character on its own are read and edited faster: their fonts were listed again for each one.
- Blanks drawn on their own move along with text that makes room, so copied text keeps them in the right place.

## 0.1.28

- Fake-bold text (filled and outlined, as Word and WPS write headings) that was resized or wrapped made its whole page uneditable, also after saving and opening the copy: "text on this page is drawn in a way ReGlyph cannot edit yet". Its parts were counted twice. Since 0.1.26.
- Text inside form objects (Form XObjects: the filled-in fields of contracts and invoices, letterheads, watermarks) can be edited like any other text. They are made part of the page when it is first used, which looks the same; pages whose picture or text would change keep theirs. A form that several pages share changes only on the page that is edited. In a project from an older version, a drawing sent behind text from inside such an object may have to be sent behind again.
- One piece of text that cannot be edited no longer locks the whole page: only that piece is refused, with its reason, and the rest is edited as usual.
- Every piece of text on a page has a dashed box that shows what a click selects. "Text boxes" in the toolbar hides them.

## 0.1.27

- A long number can be made short: changing 99009.900990099 to 297029.70 in a PDF wrote 297029.700000000, because the number of decimals was always kept. Decimals that are no format (more than four), or a final zero that was typed, are now taken as typed. 98765.4 in place of 12,345.67 still becomes 98,765.40.
- Text in images is an object too: drag it to move it, drag its corner or type a percentage to resize it, also while changing it. Its own pixels are moved, and the paper is repaired where it was. A longer text only needs room at its new place. PDF text has the same corner handle.
- Shorter numbers in images start where the old one did; they drifted towards its middle, onto what was before them. Digits that touch are cut at their fixed spacing, so a copied 0 no longer comes out as half of one.
- A file saved again under the same name and opened again could show, and be recognised as, its earlier content.

## 0.1.26

- Closing the window with unsaved edits, and confirming, left the app running without a window: its icon stayed in the Dock and opened nothing until it was forced to quit. It quits now.
- PDF text can be made wider, narrower, taller or lower (20 to 500 %), and set in a text box: drag the side of the selection or tick Wrap, and the text breaks into lines of that width, with the line distance of the text around it. Shift+Enter starts a new line. Chinese punctuation does not start a line and numbers are not cut. Text outside the selection does not move, and an edit that would run into the lines above or below is refused unless overlapping is allowed. A project with such edits needs this version or later.
- Vertical text in a PDF can be selected and edited: real vertical fonts, which could not even be clicked, and text turned by 90 degrees, whose free space was measured the wrong way. Longer text grows down the column; in a text box it goes on in the next column to the left. Characters the PDF's font lacks are added in a vertical font, with upright punctuation forms. Width and height are the ones seen on the screen. Pages that place each vertical character on its own are still edited one character at a time.
- Longer text in a PDF makes its own room: when it does not fit, the text that follows closely on the same line or column moves on, by exactly as much as was added. The next column of a table stays where it is, and the edit is refused when there is no room even so. The selected text can also be dragged to another place on the page.
- Clicking three times to select a line could leave only its first word in the editor; applying that removed the rest of the line.
- Small text in a tight table cell (a bank slip at half size) was refused as "background too complex" though the paper is plain white: the rules and letters leave a few dozen clean pixels beside it, fewer than the repair asked for. It now looks farther off, on paper of the same colour. The soft edges of a rule beside the text are no longer erased with it.
- New digits in an image are drawn the way the line's own digits are: the matched faces, the print's softness and its darkness are tried on the digits the line has, and the closest is used. A bitmap Song amount came out in PingFang, and in small print the new digits were a blot. They stand on the pixel grid when the print does, digits are copied through JPEG noise too, and a comma next to a small changed digit is no longer erased.
- Changing @9999.99 to @10000.00 in an image could print the 1 on top of the @. In small print the line was redrawn in a substitute font instead of being moved, because the paper around tightly set text was not recognised as plain and an @ touching the digits was split as if it were as narrow as one; the redrawn digits were then centred on the old ones. Such lines are now moved as they are, and where they must be redrawn the new text starts clear of the character before it. The digits also no longer climb or sink along the line because the @ makes the OCR box lean, and pale hairlines of the characters that follow (the top of a small 元) move with them.
- The popup of a recognised line shows the reason an edit cannot be made in full instead of cutting it off at the window's edge.

## 0.1.25

- New digits in an image (2,269.43 to 4,555.43) could stand up to a pixel higher or lower than each other and than the digits beside them: each was placed by the rows of the digit it replaced, counted in whole pixels, and a small tilt of the OCR box or the fit was followed though the print is level. Their height, baseline and tilt are now read from all the digits of the line together, to a fraction of a pixel.

## 0.1.24

- Raster text edits better match source Han and digit weight, size, and placement. Amount edits also retry background repair with wider page context when the local patch search finds no clean source, while retaining its quality gates.
- Amounts in bitmap-font screenshots (¥2,269.43元 in a bank slip) came out wrong when edited: a comma touching the digit before it made every later character be read one cell off, so the wrong digits were erased. Digits drawn anew were also blurred twice and could be almost invisible (a 1 in SimSun); they now match the darkness of the digits beside them. Han characters (肆仟玖佰玖拾玖元) no longer land on their neighbours when the fitted spacing differs from the print, and a deleted comma no longer stays behind under the next digit. In small or blurred print whose digits run together, the digits are told apart by their widths and OCR positions together, and thin strokes are measured at the level the print is read at, so a new digit no longer comes out oversized or as another digit (a 4 like a 1); an edit could also fail with an internal error there.
- Adding or removing digits (2,269.43 to 12,269.43) redrew everything after the change in a substitute font. What follows is now moved as it is, pixels and all, by the line's own digit spacing; digits the line already shows are copied, and only the others are drawn. Where the digits run into each other and cannot be moved cleanly, the line is redrawn as before. A single replaced Han character is placed where the old one's ink was, not up to 3 pixels beside it.

## 0.1.23

- OCR cut lines of Simplified Chinese into pieces at their punctuation: 凭证举办、事项品质 came back as two lines, 凭证举办、 and 事项品质, so a click picked half a sentence, and an edit or the font match saw only that half. A detected line is split where a blank is at least 0.7 of its ink height, to keep neighbouring table cells apart; Simplified and Japanese fonts draw 、。，： at the left of their cell (and （ at the right), so the blank beside them reaches 0.7-0.95 and was taken for a column. Pieces that meet at such a mark (the first ends with 、。，：；！？）」 and the like, or the next starts with （「 and the like) are now read again as one line when the blank is under 1.3 ink heights; a real cell gap after a mark (合计： | 1200) is still split. OCR results cached by earlier versions are recognised again. Present since 0.1.0; found by the 0.1.22 quality check: every Simplified line of the test set was cut, and left out of the Chinese redraw measure.
- The same split cut Latin text at its word spaces: a line set in Courier came back one word per line (Invoice, Number, Annual, ...), and so did the English words in a line of a Taiwanese CJK font such as TW-Kai or TW-Sung (掛號學校 Report Payment | 100年1月20日). Courier's space is a whole character cell, and the Latin space of those fonts about as wide, 0.71-0.92 of the ink height. A gap under 1.1 ink heights with a Latin letter on either side, a dash standing between spaces (Shipping - 71.6%) or a currency sign before it (NT$ 772,608.17) is now a word space, and the pieces are read again as one line. Between digits and Han characters (數量 24 | 單價 982.70, 技術 | 無) the split is unchanged. Present since 0.1.0.

## 0.1.22

- Text in a picture on an ordinary PDF page, such as a logo in a web page printed from Chrome, could be read with a click but not changed: Apply stayed disabled ("Could not reproduce this line"), because image edits required the page to be one scanned image. Such pictures are now edited at their own pixels, as scans are: the picture under the line is found, the OCR line is mapped into its pixels, and the result is written back into that image object alone, keeping its colour space (CMYK and ICC profiles included), bits per component (1-bit JBIG2 and CCITT pictures stay 1-bit) and soft mask; every pixel the edit did not touch is written back exactly as it was (a JPEG picture is written back losslessly, so the check after Save As finds nothing else changed). A palette picture is written in the colours it stands for. A transparent picture is edited as it is seen, over what lies under it on the page; where the result is the picture's own colour at some opacity, only the opacity changes, so the picture stays transparent and a scaled-down view shows no outline of what was erased. Undo, turning the edit off, project files, replay and the check after Save As work as they do for scans. A picture that cannot be edited in place is refused with the reason: an inline image, one drawn more than once or on other pages too, rotated, mirrored or skewed, with a colour-key or stencil mask, premultiplied or JPEG 2000 transparency, spot colours, Lab or 16 bits per component, or with the page's own text drawn over it.
- The popup for a recognised line said only "Could not reproduce this line" whenever an image edit failed, whatever the reason, and kept offering an edit that could never be applied. It now asks the core first (`raster.check`, quick: no font is fitted) and, when the line cannot be edited, says why in the UI's language (a picture used on other pages too, rotated, masked, the page's own text, no picture there, ...) and makes the edit box read-only; Copy still works. Other preview failures show the core's reason too.
- Light text on a darker ground (a white or coloured logo on a dark band, white text on a dark banner in a scan) was redrawn in the wrong colour and left the old text showing, while the edit reported success: the image editor reads ink as darker than paper. Such a line is now fitted and edited on the negative, and the result turned back.
- After an edit, an undo or turning an edit off on a scanned page whose image was stored compressed (JPEG, Flate, JBIG2, CCITT), the page could render black: PyMuPDF drops /Filter when a stream is put back without compressing it, so the image's bytes were read as raw samples. The filter is now kept when an image is restored or written back. Present since 0.1.0.

## 0.1.21

- A page with text in a Type3 font could not be edited at all, and said so in a way that told nothing ("null: subtype Type3"): one font ReGlyph could not read made the whole page unreadable, so no text on it, in any font, was found or edited. Chrome and Skia write fonts they cannot embed (PingFang, Hiragino, ...) this way when printing a web page, one Type3 font per range of glyphs. Type3 fonts are now read: codes and characters from /Encoding /Differences and /ToUnicode, advances from /Widths through /FontMatrix, and glyphs from /CharProcs (a glyph exists when its procedure draws a path; their outlines size a fallback font like other embedded glyphs). Their text is found and edited with the font's own glyphs; a character the font lacks is drawn with a fallback font, first the installed font named by the font descriptor (PingFang TC for Chrome's PingFang). A Type3 font with a rotated or skewed /FontMatrix is refused with the reason. Chrome draws such text one glyph at a time (a Tj for every glyph, placed with Td), so a word or a number could only be found and edited character by character, and a character of another width could not push the next ones along. When a document is opened, such runs in a Type3 font are now joined into one TJ each whose kerning puts every glyph where it was, and the line start and current point after the run are set back as they were, so the page draws exactly as before (checked glyph by glyph; a page that would move is left alone) and a word or a number is found and edited whole. Runs whose widths are not whole numbers, or that MuPDF would draw with another width, are left as they are. Characters in different Type3 fonts (Chrome uses one per range of glyphs, so a line of Chinese often switches font from character to character) are still edited one font at a time.

## 0.1.20

- On a searchable scan, an image edit left the hidden text layer unchanged, with a notice, whenever OCR read the line without the spaces the layer has (it reads "NT$21,950元" where the layer has "NT$ 21,950 元"), which is common where Chinese meets figures: the picture showed the new amount while search and copy still found the old one. The layer is now searched again with spaces ignored, and only the characters that differ are changed, so the layer keeps its own spacing. Found by hand-testing 0.1.19.
- Find, replace and editing found nothing in text written by PyMuPDF's `insert_font` with an OpenType/CFF font (Source Han Sans, for instance), although MuPDF draws and extracts it: PyMuPDF writes characters outside the BMP into /ToUnicode as their code point in five hex digits, and that one entry made the whole font, and so the page, unreadable. Such entries are now read as code points, and a damaged entry is skipped on its own. Older than 0.1.18.
- Type0 fonts with a CMap other than Identity-H/V were refused, and with them the page's text. That covers PyMuPDF's built-in CJK fonts (`china-t` and the like: UniCNS-UTF16-H with no embedded program) and the predefined CMaps Acrobat and InDesign write for Kozuka, Adobe Ming and similar fonts (90ms-RKSJ-H, ETen-B5-H, GBK-EUC-H, …; Acrobat's own Japanese Adobe ID template is one). These fonts now use MuPDF's own CMap to split codes (1 to 4 bytes, mixed lengths too) and to find each code's CID, so their text is read exactly as MuPDF draws it. With an embedded program, edits use its glyphs, its widths and Tw word spacing as for other fonts; without one, new text needs an installed font, as before.
- When /DescendantFonts was an array object of its own, as Acrobat writes it, a Type0 font's /W widths were not found and every glyph was measured at the default width, which could misplace edited text. They are now read.

## 0.1.19

- On a searchable scan (a page that is one scanned image under an invisible OCR text layer in render mode 3, as Acrobat or a scanner's software write it), find and replace, `reglyph edit` and a click on the text edited only that hidden layer and reported success: the picture still showed the old value while search and copy returned the new one. Invisible text that lies over an image is no longer edited as text. Such a page now counts as a scan (`page.kind`, "Recognise page", `reglyph info`'s `scanned_pages`): a click on a line reads it from the image and edits the image, and the edit also changes the hidden text, so search, copy and the check after Save As agree with the picture; undo, turning the edit off and project files carry both. When the hidden text cannot follow (it reads the line otherwise, or splits the changed words up), a notice says so. `reglyph edit` and replace all skip such matches with the reason (exit status 2), since the command line does not edit images. Invisible text with no image under it is edited as before; on a page that also has drawn text, the hidden text over its image is refused with the reason.

## 0.1.18

- On Windows, the command line stopped with `UnicodeEncodeError` when its output went to a pipe or a file and held a character outside the system's code page, such as a Chinese file name in a `--json` report or in the "wrote …" message: Python writes such output in the code page (cp1252, cp950, …). The command line now always writes UTF-8, as the JSON-RPC core already did. Found by the Windows release check of 0.1.17, whose smoke test runs `send-behind --json` in a folder with a Chinese name.

## 0.1.17

- The packaged core ran the command line only for `find`, `edit` and `info`: `reglyph-core compare`, `covers` and `send-behind` started the app's JSON-RPC sidecar instead and exited without doing anything (from the development environment, `uv run reglyph …`, they worked). Both packaged entry points (macOS and Windows) now take the list of commands from the command line itself, a test runs every command through the macOS entry, and the build's smoke test runs `compare`, `covers` and `send-behind --verify` with the packaged core.

## 0.1.16

- Text hidden under an image or an opaque shape drawn after it (a white box laid over an amount, a picture "in front of text" in Word) can be shown again: clicking it lists what hides it, with a preview, and "Send behind text" moves that drawing to just before the text, like Word's command of that name. Only the order of drawing changes: the text, the drawing and everything else stay as they were, a shape's outline moves with it, and the move is an edit like any other (undo, turn off, project files, the check after Save As). Drawings inside forms are handled too; what cannot be moved exactly (a clip that is not a rectangle, a form other pages also draw) is refused with the reason.
- Thick lines drawn over text are found and moved the same way; dashed lines, and drawings that let what is below show through (transparency, a blend mode such as Multiply, a soft mask), are not taken as hiding text. A clip or transparency setting in force only where the drawing goes is accepted when it changes nothing about the drawing, and colours, line style and text spacing set there are put back to what the drawing had.
- Annotations that hide text (a filled comment box, a text box, a shape drawn on the page) can be sent behind it too. An annotation is drawn after the whole page, so its appearance is drawn into the page just before the text and the annotation itself is hidden: it stays in the file, with its comment, but can no longer be selected as an annotation. Redaction marks, annotations that hold a file or play media, locked ones and ones shown only with some layers are listed with the reason. The page's text can still be edited afterwards.
- `reglyph covers IN.pdf` lists what hides text, and `reglyph send-behind IN.pdf --text "…" -o OUT.pdf` moves it (or `--all`, narrowed by `--kind` and `--page`; with `--dry-run`, `--verify`, `--project` and `--json` as for `edit`).

## 0.1.15

- On Windows, closing ReGlyph during a regular-expression search that was still running (one that backtracks without end, before its five-second limit) left the search's process running at full speed: while `re` matches, a watcher thread in that process cannot run, and Windows has no alarm to end it. The process is now put in a job object that Windows kills with the core, however the core ends.
- The Windows release check covers regular-expression search. The smoke test of the built core runs a regex search, so the search's own child process is started from the frozen core and must exit with it; the time-limit tests no longer need the maintainer's test fonts, so they run on the Windows runner too. `windows-release-check` takes `-f source=<branch or commit>` to run newer core tests against a released zip.

## 0.1.14

- Whether a page of a PDF is a scan is now judged page by page everywhere; 0.1.10 did this only for image edits. "Recognise page" is offered on every scanned page, also behind a native cover page, and no longer on native pages behind a scanned first page. The document fonts panel lists the fonts of the native pages even when the first page is a scan. A click on native text behind a scanned first page is no longer sent to OCR. `reglyph info` reports `scanned_pages` (from 1), and `scanned` now means that every page is a scan.
- Windows checks before a release go further. The smoke test of the built core now edits a number in a PDF and in an image, runs OCR, saves and reads the files back, and runs the command line, all in a folder with a Chinese name. `windows-release-check` also runs the core tests of the released source on Windows, and those tests now fail the run instead of only being reported. Five tests that had failed on Windows needed fonts that the runner lacks; they now skip there, like the other tests that need them.
- On Windows the render and OCR worker processes kept running after ReGlyph closed, each holding the documents it had open: the core leaves with os._exit there, and Windows does not reparent an orphan, so the workers never saw their parent go. They now also watch the parent's process handle and exit with it.
- Find and replace can use a regular expression ("Regular expression" in the search panel, `--regex` on the command line). It matches the same normalised text as a plain search; in the replacement, `\1` or `\g<name>` inserts a group, taken from the original text so full-width digits stay full-width. Each match's replacement is shown in the list before replacing, and "Replace" acts on exactly the matches that were checked. A pattern is checked before any file is opened; a search that runs longer than five seconds (a pattern that backtracks without end) is stopped with a message instead of freezing ReGlyph. `^` and `$` anchor to one piece of text as the PDF draws it, often a cell rather than a whole line.
- `reglyph edit` takes several files or folders (the PDFs directly in them) and writes each result under its own name into the `-o` folder. An output that would be its own original, or two inputs whose names differ only in case, are refused; a failed file does not stop the others. `-o` naming an existing folder writes the single result into it.
- After Save As, ReGlyph reads the saved copy back and compares it with the original: every page is rendered in colour, and any change outside the area each edit changed (its old and new text, with a small margin) is reported with its page, faint ones included; for edits of a PDF's own text it also checks that the old text can no longer be extracted (as many times as it was replaced) and the new text can. The check uses the edits as they were when the copy was written, and the document stays usable while it runs. The result is shown with the save message; a copy that cannot be read back is reported as not checked rather than as a failure (WebP is read back through OpenCV). On the command line, `reglyph edit --verify` does the same for each written file (exit status 1 if a check fails; the file is kept and the summary says it did not pass), and `reglyph compare A B` lists where two files render differently.

## 0.1.13

- Clicking the leading comma of a line in an image or a scan still said "No text found here" on some clicks after 0.1.12: the box detected for the click could start just after the comma, and the whole-page reading used as a fallback leaves the comma out of every piece. A click beside the text now offers the nearest piece of the same row (no farther than two character heights), and a click just inside a row's edge no longer offers the row above. A page already read whole answers clicks the same way, and never offers a piece read as nothing.

## 0.1.12

- Editing one part of a line in an image or a scan erased the character just before it when OCR had read that character as a separate piece (「如」 before 「《企业财税综合服务协议》」): its ink went to the nearest character of the part being edited, and 「《」, drawn off-centre in its cell, reached into it. Ink beside the edited part's first and last characters is now kept.
- Images shown larger than their own pixels look sharper: they are resampled from the image's pixels (Lanczos) instead of MuPDF's smooth magnification, which made a 757 px wide contract scan look visibly softer in ReGlyph than in other viewers. PDFs, and images shown at or below their own size, are drawn as before.
- Clicking text in an image or a scan offered the first piece of the clicked line instead of the piece under the pointer; on a contract the first piece was a comma read as nothing, so every click on the line said "No text found here". The piece under the pointer (or the nearest one) is offered now, and pieces read as nothing never are.

## 0.1.11

- Editing text in an image or a scan with tight line spacing drew the new text twice as large, grey and blurred, and to the left of the line (seen on a contract set solid, 16 px characters 3 px apart). The area read around a line reaches a little above and below it, and the bottoms and tops of the neighbouring lines were taken for its own ink. Only ink that lies mostly within the line's own character boxes is measured now. The same mistake had made a background with light blotches beside the text be refused; such lines are now edited, and blotches dark enough to merge with the text are still refused.
- Clicking a mark that the recogniser reads as nothing no longer offers an empty line to edit, which then failed with an internal error; a line without characters is refused as invalid.

## 0.1.10

- Text of annotations and form fields is only set aside when at least one glyph of the page's own text could be checked against it; a page whose text has no Unicode mapping at all stays refused instead of being guessed.
- Document fonts panel: opening another document no longer shows the previous document's list for a moment, and a slow answer to an earlier request can no longer overwrite a newer one.
- A scanned page that follows a native page in the same PDF can be edited: whether a PDF was a scan was judged from its first page alone, so a scan behind a native cover page could be read but not edited. Each page is now judged by itself.
- Cancelling a page's OCR no longer throws away the reading: the page is read to the end and kept, so asking again does not start over (unless the page was edited meanwhile).
- The OCR results kept between runs are limited to 256 MB (`REGLYPH_OCR_CACHE_MB`); the results used least recently are deleted first. They used to pile up for ever.
- OCR results keep the recogniser's own marks on characters it corrected from its word list or punctuation it put back, with the original reading, so they are underlined for review like other uncertain characters.
- Release builds: the update package is packed and signed after the app's last seal, so it holds exactly the app in the DMG, and its signature must be bound to the version (`packaging/sign_update.sh`). The build itself no longer sees the signing key. Builds look for updates in a fixed release named `updater` (`releases/download/updater/latest.json`), because GitHub's "latest release" skips prereleases. No release is signed for updates yet.

## 0.1.9

- A page with text in a form field, a FreeText comment or a stamp could not be edited at all: the whole page was refused with "text on this page is drawn in a way ReGlyph cannot edit yet". The page's own text is now editable; the text of the annotations and form fields stays as it is. If the page's text and the glyph trace do not agree in any other way, the page is still refused.
- Text drawn with a stroke as well as a fill (the usual fake bold of headings in Word and WPS documents, render mode 2) is no longer counted twice, which made ReGlyph refuse every page that held such text.

## 0.1.8

- Document fonts: a new panel lists the fonts a PDF uses and says which of them are not installed on this computer. For each missing font it says whether the file holds a subset of it (the page looks right but new text cannot be typed in it) or nothing at all, tells you to get the font (download it or buy a licensed copy) and shows the name to look for, with a button that copies it. Only families known to be under an open license are called free; for any other name it says the source is unknown. Where a stand-in will be used for new text it is named and described as a similar font, not guaranteed to be the original. Pictures and scans have no font data and are told so. Nothing goes online.
- Option for the macOS build: `REGLYPH_SIDECAR=capi` builds the core with py2bin's compile-capi instead of freezing CPython and the source (ADR 0007). Not the default: it starts faster, but selecting text and editing take about twice as long. A signed DMG of it was notarized by Apple.

## 0.1.7

- A release build no longer reads the environment variable `REGLYPH_CORE_CMD`, which made ReGlyph run any program named there in place of its core. Anyone who could set environment variables for your apps (for example with `launchctl setenv` or a login item) could have ReGlyph start their program, with the access you gave ReGlyph, every time it opened. Only debug builds (development) read it. Found by exploit testing of 0.1.6.

## 0.1.6

- The macOS core is packaged with py2bin instead of PyInstaller, the same tool the Windows build uses (ADR 0006). The core folder holds the bundled CPython 3.12 and its packages and is started by a small launcher; the app is larger (about 540 MB against 490 MB).
- Project files: when the original and the project share no folder but the disk root, or only one above the home folder (a project on a USB stick, the original in your Documents), the project names the original by file name only. The relative path used since 0.1.5 climbed to the top and spelled out the user name and folders.
- Opening a project whose original does not match no longer leaves that file open in the background, and the whole SHA-256 of the original is compared, not only its first 16 digits.
- A broken project whose member is encrypted or uses an unknown compression is refused as "not a ReGlyph project" instead of an internal error.
- A reply holding an invalid character is sent with U+FFFD in its place, as intended; it was sent as "?".

## 0.1.5

Not published: built and tested, then superseded by 0.1.6, which contains everything below.

- Project files (`.reglyph`) name the original file relative to the project file instead of by its absolute path, so a shared project no longer reveals the folders of the computer it was made on, and a project moved together with its original still opens. Projects saved by earlier versions open as before.
- Project files: a `.reglyph` whose recorded hash of the original is missing, empty or malformed is refused. An empty hash used to match every file, so a shared project could be pointed at any other document on the computer.
- The core answers a malformed request with an error and keeps running. A line that is not a JSON object, an `id` that is not a string or an integer, nesting too deep, a number of thousands of digits, and bytes that are not UTF-8 used to end the process (the app restarted it).
- Project files are read within limits (1 MB of manifest, 128 MB of edits, however small the archive is), so a crafted `.reglyph` can no longer make the core use gigabytes of memory; an edit record that cannot be read is named in the error.
- Save As refuses the original of any open document, not only the document being saved.
- At start the core deletes only its own leftover files (its working copies and previews) from its work and preview folders; a cache folder chosen with `REGLYPH_CACHE_DIR` that sits beside other files no longer loses them, and a folder in there no longer stops the core.
- A PDF whose font name holds an invalid UTF-8 byte no longer leaves the text selection waiting for ever: the reply is sent with the character replaced.

## 0.1.4

- Release files no longer name the build machine's folders: the 0.1.3 builds (and, built the same way, earlier ones) recorded the maintainer's home folder in the Windows byte code and in the app executables. Rust source paths are rewritten, Python byte code records paths inside the app, and the build fails if a published file still names the home folder.
- Windows: the released folder is now built in a Linux container (Apple `container` or Docker), apart from the maintainer's files, and that zip is started on a Windows runner before it is published.

## 0.1.3

- Searching a long document no longer keeps every searched page in memory: only the 32 most recently used pages stay parsed (on a synthetic 3,000-page, 890 MB PDF the peak fell from about 710 MB to 355 MB and stopped growing after about 1,000 pages).
- The limit for work on a document is 300 seconds (0.1.2 allowed 30 minutes).

## 0.1.2

- Large documents: opening, saving, searching, replacing and other work on a document was reported as "core timeout" after 120 seconds although the core was still working; such requests may now take up to 30 minutes. A page tile that waits too long is asked for again.

## 0.1.1

- Windows: at start ReGlyph checks for its core folder, the Visual C++ runtime and the WebView2 Runtime; when one is missing it says which and offers to open Microsoft's download page.

## 0.1.0 (2026-12-04, preview)

The first release: the plan's MVP (architecture plan section 13, phases 1–10).

### Editing
- Native PDF text and number editing in the content stream, keeping the embedded font and kerning; missing glyphs filled from installed fonts (embedded subsets, Type0 / Identity-H).
- Substitute fonts for missing PDF glyphs: SimSun (Ming class) and SimHei (Hei class) come first for Chinese; digits and amounts use Times New Roman, then STXihei, then SimHei, when installed.
- Substitute glyphs are sized and set on the baseline to match the original font's own characters (full-width characters keep their pitch); when a font's name says nothing, the thickness of its strokes decides between Ming/serif and Hei/sans.
- Open-licensed substitute fonts are bundled: Noto Serif CJK TC, Noto Sans CJK TC and Liberation.
- Choose a preferred installed, embeddable fallback font for missing PDF glyphs; each edit keeps its choice through undo/redo, projects and recovery.
- Text in Type 1 fonts can be edited: embedded CFF programs, and the standard Times, Helvetica and Courier fonts that PDFs use without embedding them.
- Number formats kept (thousands separators, decimals, currency); placement modes: keep start, keep end, decimal point, fit box.
- Text in scans and images: PP-OCRv5 OCR (Traditional, Simplified, English), font matching against installed fonts, inverse rendering of size, width, tracking, rotation, blur and colour, plain/gradient background repair, edits written at the image's own resolution.
- Find, and replace all with a check of every match first (one undo step); command line `reglyph find / edit / info`.
- Close File in the toolbar closes the document without closing the window; it asks first when there are unsaved edits.
- When text is taken to lie under a stamp, the user can judge that it does not and edit it anyway (ADR 0004).
- Undo/redo, edit history with on/off per edit, `.reglyph` projects, recovery of unsaved edits after a crash or forced quit.

### Image edits
- Choose the font for new characters in an image line (installed or bundled faces that cover the text); characters the line already shows are still copied from it.
- A detected line that takes in an unread symbol beside the text (such as ⊗ before an amount in words) is cut back to its characters, which had spread the new text over the symbol's width; a digit copied from a line with a rule close below is no longer rejected as too tall; substitute Han glyphs are darkened to the line's ink.
- SimSun and SimHei, when installed or bundled substitutes for them, are always among the faces fitted to a Chinese or amount line; a Chinese character the line already shows is copied from it, and unchanged characters between changed ones are left as they are.
- A table rule or underline close to a number no longer counts as paper noise, which had made a digit be redrawn blurred by a font instead of copied from the line.
- Only the characters that change are erased and redrawn; the rest of the line keeps the scan's own pixels. Same-length edits (numbers) are replaced slot by slot at the old glyphs' positions, sizes, colour and blur, measured from the image.
- New text is blended like ink on paper (multiply) with the image's own grain; textured paper is repaired by cloning clean patches from beside the text, and where no single patch fits (irregular blotches) by content-aware fill (PatchMatch, no AI model); text under a stamp or seal is not changed.
- Image edits on thin or dot-matrix print: a character the line lacks is borrowed from another line of the page (the same print head or typeface), scaled to the line and carried in the edit record so projects replay it exactly; a substitute font glyph is thinned and lightened to the line's stroke width and ink density.
- Image edits are faster to commit and undo: the page image after each chain of edits is kept (within a memory budget), so a change replays only the edits after it, and a commit right after its preview reuses the preview. Results are identical to replaying from the original. Previews of textured paper stop part-way when the text changes, and while typing a quicker draft is shown before the full-quality preview.
- OCR reads the text under red or blue seals: seal ink is made transparent in the image the OCR reads (its own colour channel, rescaled to the paper), so the seal's characters no longer run into the line or hide digits. Only coloured shapes with a ring or frame count as seals; coloured text is left alone. The document itself is never changed.
- OCR reads thousands separators on textured paper: a comma the recogniser dropped between digit groups is put back (flagged as a correction) where the model saw one at a thousands position, and a full-width comma inside a number is written as ",". Numbers without separators (phone numbers, IDs) are left alone.
- OCR of image documents runs at their own resolution (it ran on a ~3x upscaled copy); neighbouring table cells are split into separate lines, words set with wide letter spacing stay whole.

### Fixed
- Windows (folder built on macOS): the core did not start on a PC without the Visual C++ Redistributable. The folder now includes the four Microsoft runtime DLLs it needs.
- Windows (folder built on macOS): when a library failed to load (no Visual C++ Redistributable) the core did not exit but sat silent, and every request ended in "core timeout". It now exits and the log says what to install.
- Windows: opening a file (seen with a JPG) could never finish and ended in "core timeout": new worker processes were handed the pipe the core was reading requests from. The core now reads from a private copy of it.
- Windows: opening a file with a Chinese name stopped the core (the pipes to the shell were read with the system code page), and a console window appeared beside the app.
- Text in a PDF whose font lacks the new characters, with that font not installed (or lacking them too), was refused: an installed face of the same class and weight now stands in, and the editor says so. The refusal, when nothing can stand in, now says why.
- Clicking where an image edit is not possible showed nothing: it now says that no text was found, or that the text is part of a seal, which is never edited (judged by colour and frame shape; level oblong boxes count as forms, and black print a stamp runs across stays editable).
- Image edits: a digit drawn with a font on a clean image (a screenshot) came out speckled, blurry and gray: the soft edges of the old strokes were measured as grain, and the font fit's extra blur was kept. A black digit copied from over a coloured stamp could still bring a gray patch when the text was a small part of the area looked at.
- Clicking a slanted line in an image found nothing or only part of it: a click reads a level strip around the pointer; when that comes back empty or tilted, the whole page is read.
- Image edits: a digit copied from over a coloured stamp or highlight brought it along as a gray patch, with slivers of the neighbouring characters, and could leave the old digit's edge behind.
- Image edits: every new glyph's height is now checked against the one it replaces before it is drawn; a copied or borrowed glyph that does not match is not used, and a font glyph that does not is scaled to it.
- Image edits: a digit borrowed from another line could come out half size, with a speck above it, when stray ink sat above the donor; that ink is now left behind. A donor much smaller than the text being edited is no longer enlarged; the matched font draws the digit instead.
- Image edits: a number changed into digits it already shows now copies them even when the fitted font looks close enough; a substitute font drew a different, lighter 1 and redrew the characters after it.
- Image edits on small print whose OCR boxes sat half a character off: a borrowed or reused digit could be cut in half, or leave a stroke of the old one behind. Characters are now told apart by the line's ink, and a digit the line already has is copied pixel for pixel in same-length number edits.
- Image edits in the app never borrowed a digit from another line unless the whole page had been OCRed: clicking reads only that line, so a font drew the new digit instead. The page is now read when a digit has to be borrowed.
- Image edits: whether a line is level is judged from its digits' ink, not the OCR quad (which can lean on level text), and erasing a character no longer shaves the soft edge of the one beside it.
- Image edits: a character copied from the image no longer gets extra grain added over its own (a copied 1 looked speckled), and a level line whose font fit came out tilted by less than a pixel is taken as level, so the copy is not rounded a pixel up or down.
- Image edits: a glyph borrowed from another line could bring part of the character beside it (close-set print, offset OCR boxes), leaving a stray stroke and pushing the new digit away from its neighbour. A neighbour's ink reaching into the cut is now removed.
- Image edits on close lines photographed slightly askew: the font fit could come out several times too large, and a new glyph drawn with a font took that size and position. When the line's own glyphs agree on the size, they win, and the new glyph is placed where the old glyph's ink was.
- Image edits: a character the line already has (a 1 next to the 1 being added) is reused from the line itself, cut by its ink, even when the font fit is a substitute or the character was read with less certainty; it was drawn with the substitute font. Lines of 32 px and taller (smaller text is cut too coarsely).
- Image edits: a changed digit the line lacks is taken from another line of the page in both edit paths (not only same-length numbers), and the glyph is cut by the ink run that best overlaps its OCR box (an offset box cut glyphs short). Full-width forms OCR returns (￥) no longer shut Latin fonts out of matching, and are drawn with the half-width glyph by fonts that lack them.
- The edit popover was cut off when the line was near the right (or bottom) edge of the window; it now moves left, or above the line, to stay fully visible.
- Opening a copy of an open file (same bytes, another path) replaced the open document: its unsaved edits became unreachable and both shared one recovery file. Each file is now its own document with its own recovery; OCR results of edited pages are also kept apart per session.
- Closing a document while an edit, replay or save was running closed it underneath that work; closing now waits, and requests still queued are refused cleanly.
- The benchmark report method could write to any path, an open document included; it now writes only to the file named by REGLYPH_BENCH_OUT at start.
- PDFs exported from Word: fonts without /ToUnicode could not be edited, and digits unused in the font subset were drawn on top of each other.
- OCR results containing a lexicon-corrected character (謄) failed protocol validation.

### Safety and privacy
- Always Save As; the original file is never written. Warning before editing signed PDFs. Edit record in the PDF's XMP metadata.
- Traditional and Simplified Chinese are never converted silently: characters OCR read in the other script are flagged with their counterparts.
- Fully offline. Update checks are off by default; when enabled they download only the version file.

### Platform
- macOS (Apple Silicon) app and DMG. Windows x64 as a portable folder built on macOS with py2bin and cargo-xwin (ADR 0005); there is no Windows installer.
- Opens files from Finder ("Open With", double-click); menus in zh-TW, zh-CN and en-US.
- Signed updates (Tauri updater with downgrade protection) for release builds.

### Quality
- OCR restores punctuation the decoder dropped (、。，) from the model's own evidence, flagged for review: Traditional Chinese errors at 300 dpi 2.1 % -> 0.5 % on the validation set.
- Latin fonts are matched word by word (serif and high-contrast faces such as Didot can no longer be cut into letters wrongly): top-5 86.7 % -> 96.7 %.
- Level-4 font ranking compares the fitted rendering in grayscale, so blurred Ming (Sung) faces are no longer replaced by sans faces; centred punctuation no longer skews the measured baseline.
- Synthetic test dataset and evaluation against the plan's section 14 metrics (docs/quality-report.md).
- License audit and CycloneDX SBOM of every shipped component; full third-party license texts in the app.
