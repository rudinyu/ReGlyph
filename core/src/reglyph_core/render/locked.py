"""LOCKED: the refusals that have no way round, and why. Read this before changing one.

ReGlyph refuses an edit for two different kinds of reason.

1. The result may look bad: the ground is too varied to repair, the old text leaves a
   trace, a character was not read, a stamp may lie over the text. That is the user's own
   document and the user's own risk, and the checks are guesses. Each of these can be
   waived: "edit anyway" (``force``, ``allow_overflow``) and "this is not a stamp"
   (``ignore_stamp``, ``EditSession.set_seal``). Waiving is recorded in the edit.

2. The result would be a forgery: it would make someone else appear to have approved, or
   issued, what they did not. The harm falls on others, not on the user who takes the
   risk, so "at my own risk" is no answer to it. These are LOCKED. No option, setting,
   RPC parameter or project file waives them, and the interface offers no button for them:

   seal_text          The text of a seal itself (a company chop, an invoice or customs
                      seal, a signature stamp) is never changed, moved, recoloured or
                      converted. Changing a seal's words is making a false seal.
                      Judged by ``ocr.seals.seal_content``; refused in
                      ``raster_edit``, ``unread`` and ``column_edit``.

   security_pattern   Text on the fine regular ground of certificates, cheques, tickets
                      and identity papers is never changed. That ground is printed there
                      so that a change shows; a repair of it defeats its only purpose.
                      Judged by ``ground.patterned``; refused in
                      ``EditSession._raster_apply``, before ``force`` is looked at. Such a
                      ground is not taken off with ``render.lift`` either.

   SEAL_BACK          A seal taken off a page (``render.lift``) does not go back over
                      text changed since. It would show its owner approving what they
                      never saw. With nothing changed under it, it goes back as it was.
                      Judged by the edits made meanwhile (``EditSession._made_under``,
                      and ``_under_seal`` for one turned on again once the seal is back);
                      refused in ``EditSession.set_enabled`` and ``set_seal``.
                      What came off in one step (a drawn seal's ring and its words) is one
                      mark: its parts do not count as changes under each other, and they go
                      back together or not at all (``EditSession._lift_of``).
                      The ink taken off is never kept as a cut-out that can be pasted.

What is the user's to decide even here: whether a mark is a seal at all. The guess goes by
colour and shape and is wrong for some logos, watermarks and coloured frames, so the user
may say "not a seal" of something taken off (``set_seal``) or lying over text
(``ignore_stamp``). That is a statement about what the mark is, it is kept in the edit and
in the project, and it does not open ``seal_text`` or ``security_pattern``.

What these do not cover, so that nobody takes them for more than they are: text of a PDF
page (not a scan) that a drawn, pasted or annotated seal lies over can be edited with the
seal in place, as before ADR 0026; edits recorded before a check existed replay as they
were made (ADR 0024); and a project file changed by hand is not proof of anything.

A lock cannot be waived, so a wrong one is a bug in the judgement: make ``seal_content`` or
``ground.patterned`` tell the two apart (``tests/test_false_locks.py``), not a way round.

To change any of this: first change the decision (docs/adr/0026, with 0002 and 0004), as
the project's owner, then this note, then the code and ``tests/test_locked.py``, which
fails when one of these refusals gets a way round.

Set by the project's owner on 2026-12-28.
"""

from __future__ import annotations

SEAL_BACK = ("a seal is not put back over text changed since it was taken off; undo those changes first, "
             "or say that it is not a seal")
