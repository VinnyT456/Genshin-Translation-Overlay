"""A hand-off slot between the main thread and a worker thread where only the newest item matters.

Both background workers (OCR of game frames, translation of dialogue) are slower than the
things that feed them, so there is no point in queueing: a newer item replaces one that nobody
has picked up yet.
"""

from __future__ import annotations

import contextlib
import queue


class LatestQueue(queue.Queue):
    """A queue that holds at most one item. `replace` swaps in a newer one.

    Only one thread ever calls `replace` or `drop` (the main thread), and the worker thread only
    takes items out, so the slot can never fill up between emptying it and refilling it.
    """

    def __init__(self) -> None:
        super().__init__(maxsize=1)

    def drop(self) -> None:
        """Throw away the waiting item, if there is one."""
        with contextlib.suppress(queue.Empty):
            self.get_nowait()

    def replace(self, item) -> None:
        """Put `item` in the slot, throwing away an older one that is still waiting."""
        self.drop()
        self.put_nowait(item)
