# Security policy

ReGlyph opens untrusted files (PDFs and images), so parser bugs can be security bugs.

## Reporting a vulnerability

Please report privately through GitHub: **Security → Report a vulnerability** on
<https://github.com/rudinyu/ReGlyph>. Do not open a public issue for a vulnerability.

Include the ReGlyph version, the platform, and a file or steps that reproduce the
problem. Remove any personal or confidential content from sample files first.

You will get an acknowledgement within 7 days. Fixes are released as soon as
practical, and the advisory is published once a fixed version is available.

## Scope

- Crashes, hangs or memory corruption when opening or editing a crafted file.
- Anything that makes ReGlyph write to the original file, send data off the
  machine, or run code from a document.
- Update packages accepted without a valid signature, or a downgrade to an
  older signed release.

Vulnerabilities in bundled components (MuPDF, FreeType, ONNX Runtime, OpenCV,
the WebView) are in scope when ReGlyph exposes them; they are also reported
upstream.

## Supported versions

Only the latest release receives security fixes.
