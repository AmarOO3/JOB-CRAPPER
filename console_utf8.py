"""
console_utf8.py — make printing safe on a Windows console.

Every module in this project prints box-drawing characters, arrows and emoji.
Windows defaults the console to cp1252, which cannot encode them, so the first
such print raises UnicodeEncodeError. In agent.py that happens inside stage 1:

    try: init_db()
    except Exception as e: print(f"DB init failed: {e}"); return

...so the whole pipeline returned before scraping anything. The database had in
fact been created; only the success message was fatal.

Importing this module reconfigures stdout and stderr to UTF-8 and, where the
console still cannot show a glyph, replaces it instead of raising. Import it
first, before anything that prints.
"""

import sys


def _apply() -> None:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue  # redirected to something without it; nothing to do
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            # Last resort: keep the console's encoding but never raise on it.
            try:
                reconfigure(errors="replace")
            except Exception:
                pass


_apply()
