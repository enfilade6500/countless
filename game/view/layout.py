"""Where everything goes in a window of any size. Plain numbers, no pygame."""

from collections.abc import Callable
from dataclasses import dataclass

SMALLEST = (480, 360)  # below this the picture is cut off rather than squeezed
ZOOMS = range(-4, 7)

Rect = tuple[int, int, int, int]  # x, y, width, height


@dataclass(frozen=True)
class Layout:
    text: int  # height of ordinary text
    cell: int  # side of a map cell
    map: Rect
    side: Rect
    log: Rect
    bar: Rect  # playback controls; no height while playing
    columns: int  # odd, so that the player stands in the middle
    rows: int

    @property
    def line(self) -> int:
        return round(self.text * 1.3)

    @property
    def pad(self) -> int:
        return self.text // 2 + 2

    def cell_at(self, column: int, row: int) -> tuple[int, int]:
        """The top left corner of a cell. Cells at the edge may stick out of the map."""
        x, y, width, height = self.map
        return (
            x + (width - self.columns * self.cell) // 2 + column * self.cell,
            y + (height - self.rows * self.cell) // 2 + row * self.cell,
        )


def arrange(width: int, height: int, zoom: int = 0, replay: bool = False) -> Layout:
    """Text and cells grow with the window, so a large or high-DPI one stays legible. Zoom adds to that."""
    width, height = max(width, SMALLEST[0]), max(height, SMALLEST[1])
    scale = 1.15**zoom
    text = round(max(16, min(width / 52, height / 38)) * scale)
    text = max(11, min(text, width // 40, height // 26))
    line, pad = round(text * 1.3), text // 2 + 2

    side_width = min(16 * text, width * 2 // 5)
    bar_height = 2 * line + 2 * pad if replay else 0
    log_height = 5 * line + 2 * pad
    map_width, map_height = width - side_width, height - bar_height - log_height
    cell = max(10, round(max(18, min(map_width, map_height) / 21) * scale))
    return Layout(
        text=text,
        cell=cell,
        map=(0, 0, map_width, map_height),
        side=(map_width, 0, side_width, height - bar_height),
        log=(0, map_height, map_width, log_height),
        bar=(0, height - bar_height, width, bar_height),
        columns=_odd(map_width, cell),
        rows=_odd(map_height, cell),
    )


def _odd(length: int, cell: int) -> int:
    count = -(-length // cell)
    return count + 1 - count % 2


def wrap(text: str, width: int, measure: Callable[[str], int]) -> list[str]:
    """Break text into lines no wider than `width`, between words where possible."""
    lines, line = [], ""
    for word in text.split():
        joined = f"{line} {word}" if line else word
        if measure(joined) <= width:
            line = joined
            continue
        if line:
            lines.append(line)
        while measure(word) > width and len(word) > 1:
            cut = next((n for n in range(len(word) - 1, 1, -1) if measure(word[:n]) <= width), 1)
            lines.append(word[:cut])
            word = word[cut:]
        line = word
    return [*lines, line]
