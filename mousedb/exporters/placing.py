"""Put a finished file under its final name, trying again when Windows refuses.

WHY THIS EXISTS
---------------
Every export file is written under a temporary name and then renamed onto its
final name, so a reader sees the previous file or the new one and never half
of one. On Windows the rename is refused (PermissionError, WinError 32 "being
used by another process", or WinError 5) for as long as any other program has
the final file open: a person with the file open in a viewer, a backup or
sync job reading it, a virus scanner, the share itself for a moment after a
write. Almost every such hold lasts seconds.

Before this module one refused rename ended the whole per-reach export: every
cohort already built that night was thrown away, the record of what had been
written (the ledger, exporters.incremental) was not saved, and the next night
started the same hours of work again -- for a file that would have been free
a few seconds later.

So a refused rename is tried again: RETRY_WAITS seconds apart, five more
tries over two minutes. Only when the file is still held after that does the
rename fail, and the caller then fails the ONE thing that file belongs to (one
cohort's files, one combined file), reports it, and carries on with the rest
(exporters.odc_reaches.export).

Only a refusal is retried. Any other error (no such folder, disk full) is not
a wait-and-see fault and is raised at once.
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Callable, Optional, Sequence

# Seconds to wait before each further try: five more tries, two minutes in all.
RETRY_WAITS: Sequence[float] = (5, 15, 30, 30, 40)

# Replaced in tests, so no test waits two minutes.
_sleep: Callable[[float], None] = time.sleep


def replace_file(tmp, final, waits: Optional[Sequence[float]] = None) -> int:
    """Rename ``tmp`` onto ``final``. Returns how many times it had to wait.

    A refusal (PermissionError) is tried again after each of ``waits`` seconds
    (default RETRY_WAITS). When the last try is refused too, the temporary
    file is removed if it can be (a leftover ``.tmp`` beside the data would be
    one more thing for a person to wonder about) and the refusal is raised.
    ``final`` is then still the previous file, whole."""
    tmp, final = Path(tmp), Path(final)
    waits = RETRY_WAITS if waits is None else waits
    waited = 0
    while True:
        try:
            os.replace(tmp, final)
            return waited
        except PermissionError:
            if waited >= len(waits):
                try:
                    tmp.unlink()
                except OSError:
                    pass
                raise
            _sleep(waits[waited])
            waited += 1
