"""XMP edit record written into exported files (decision 2026-12-02, plan section 18).

Records that ReGlyph edited the file, the ReGlyph version, the number of
edits and when. Never records document content. Uses its own namespace so
it does not collide with properties other tools already wrote; the user can
turn it off.
"""

from __future__ import annotations

from xml.sax.saxutils import escape

NS = "urn:reglyph:xmp:edit:1.0"

_PACKET = """<?xpacket begin="﻿" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/">
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
{desc}
</rdf:RDF>
</x:xmpmeta>
<?xpacket end="w"?>"""


def _description(version: str, edits: int, when: str) -> str:
    return (f'<rdf:Description rdf:about="" xmlns:reglyph="{NS}">'
            f"<reglyph:EditedWith>ReGlyph {escape(version)}</reglyph:EditedWith>"
            f"<reglyph:EditCount>{int(edits)}</reglyph:EditCount>"
            f"<reglyph:EditDate>{escape(when)}</reglyph:EditDate>"
            "</rdf:Description>")


def add_edit_record(existing: str, version: str, edits: int, when: str) -> str:
    desc = _description(version, edits, when)
    if existing and "</rdf:RDF>" in existing:
        # replace a previous ReGlyph record, keep everything else as it was
        import re

        cleaned = re.sub(r'<rdf:Description[^>]*xmlns:reglyph="' + re.escape(NS) + r'".*?</rdf:Description>\s*',
                         "", existing, flags=re.S)
        return cleaned.replace("</rdf:RDF>", desc + "\n</rdf:RDF>", 1)
    return _PACKET.format(desc=desc)
