"""Plot a series of FastMM4 state captures."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import re
import sys


TIMESTAMP = re.compile(r"^fastmm_(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}-\d{3})")
ALLOCATED = re.compile(r"^\s*(\d+)K Allocated\s*$", re.MULTILINE)
DETAIL = re.compile(r"^\s*(\d+) bytes:\s+(.+?) x (\d+)(?: \(\d+ bytes avg\.\))?\s*$")


@dataclass(frozen=True)
class Snapshot:
    timestamp: datetime
    allocated_kib: int
    groups: dict[str, tuple[int, int]]

    def group(self, name: str) -> tuple[int, int]:
        if "." in name:
            return self.groups.get(name, (0, 0))

        blocks_bytes = blocks_count = 0
        for group, (size, count) in self.groups.items():
            if group.rsplit(".", 1)[-1] == name:
                blocks_bytes += size
                blocks_count += count
        return blocks_bytes, blocks_count


def read_snapshot(path: Path) -> Snapshot:
    match = TIMESTAMP.match(path.name)
    if not match:
        raise ValueError("нет даты снимка в имени файла")
    timestamp = datetime.strptime(match[1], "%Y-%m-%d_%H-%M-%S-%f")

    text = path.read_text(encoding="utf-8-sig")
    before, separator, details = text.partition("Usage Detail:")
    allocated = ALLOCATED.search(before)
    if not separator or not before.lstrip().startswith("FastMM State Capture:") or not allocated:
        raise ValueError("файл не похож на отчёт FastMM State Capture")

    groups = {}
    for line in details.splitlines():
        if line.strip() == "Additional Information:":
            break
        detail = DETAIL.fullmatch(line)
        if detail:
            size, name, count = detail.groups()
            old_size, old_count = groups.get(name, (0, 0))
            groups[name] = (old_size + int(size), old_count + int(count))
    return Snapshot(timestamp, int(allocated[1]), groups)


def plot(snapshots: list[Snapshot], groups: list[str], output: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import dates, pyplot

    figure, (total, size, count) = pyplot.subplots(
        3, 1, sharex=True, figsize=(11, 8), layout="constrained"
    )
    timestamps = [snapshot.timestamp for snapshot in snapshots]

    total.plot(timestamps, [snapshot.allocated_kib for snapshot in snapshots],
               marker=".", color="tab:blue")
    total.set(title="Вся память, выделенная FastMM4", ylabel="КиБ")

    for name in groups:
        series = [snapshot.group(name) for snapshot in snapshots]
        size.plot(timestamps, [value[0] / 1024 for value in series], marker=".", label=name)
        count.plot(timestamps, [value[1] for value in series], marker=".", label=name)

    size.set(title="Память выбранных групп", ylabel="КиБ")
    count.set(title="Количество блоков", ylabel="Блоки", xlabel="Дата и время снимка")
    size.legend(loc="best")
    for axis in (total, size, count):
        axis.set_ylim(bottom=0)
        axis.grid(alpha=0.25)

    locator = dates.AutoDateLocator()
    count.xaxis.set_major_locator(locator)
    count.xaxis.set_major_formatter(dates.ConciseDateFormatter(locator))
    try:
        figure.savefig(output, dpi=150)
    finally:
        pyplot.close(figure)


def main() -> None:
    parser = argparse.ArgumentParser(description="График по снимкам FastMM4")
    parser.add_argument("input", type=Path, help="папка Memory или отдельный снимок")
    parser.add_argument("--group", action="append", metavar="ИМЯ",
                        help="группа отчёта, можно указать несколько раз (по умолчанию Unknown)")
    parser.add_argument("-o", "--output", type=Path, default=Path("fastmm_plot.png"),
                        help="файл для графика (по умолчанию fastmm_plot.png)")
    args = parser.parse_args()
    paths = sorted(args.input.glob("fastmm_*.txt")) if args.input.is_dir() else [args.input]
    snapshots = []
    for path in paths:
        try:
            snapshots.append(read_snapshot(path))
        except (OSError, ValueError) as error:
            print(f"Пропущен {path}: {error}", file=sys.stderr)
    if not snapshots:
        parser.error("нет пригодных снимков fastmm_*.txt")

    snapshots.sort(key=lambda snapshot: snapshot.timestamp)
    groups = list(dict.fromkeys(args.group or ["Unknown"]))
    for name in groups:
        if all(snapshot.group(name) == (0, 0) for snapshot in snapshots):
            print(f"Группа {name} отсутствует во всех снимках", file=sys.stderr)

    try:
        plot(snapshots, groups, args.output)
    except ModuleNotFoundError as error:
        if error.name != "matplotlib":
            raise
        parser.error("установите зависимости командой: py -m pip install -r requirements.txt")
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(f"Снимков: {len(snapshots)}. График: {args.output.resolve()}")


if __name__ == "__main__":
    main()
