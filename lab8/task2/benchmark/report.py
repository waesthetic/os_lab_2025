"""Воспроизведение таблицы и графиков только по исходным измерениям."""
import argparse
import json
from pathlib import Path

from .metrics import aggregate
from .workloads import CLIENTS

LABELS = {
    "write": "Запись", "read": "Чтение", "random": "Случ. чтение",
    "small": "Мелкие файлы", "stat": "Атрибуты", "create": "Создание", "delete": "Удаление",
}
CHARTS = {
    "mb_s": "Пропускная способность, MB/s", "iops": "Производительность, IOPS",
    "avg_ms": "Средняя задержка, мс", "p95_ms": "Задержка p95, мс",
    "p99_ms": "Задержка p99, мс",
}


def summarize_run(data):
    groups = {}
    for series in data["series"]:
        pair = (series["workload"], series["client"])
        groups.setdefault(pair, []).append(series)
    return {pair: aggregate(series) for pair, series in groups.items()}


def table(data, values):
    status = "завершён" if data["complete"] else "НЕПОЛНЫЙ"
    lines = [
        f'Прогон `{data["run_id"]}` ({data["mode"]}) — {status}.', "",
        "| Серия | Клиент | Попытки | Ошибки | Из них несовпадения | MB/s | IOPS | Среднее, мс | p95, мс | p99, мс |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, label in LABELS.items():
        for client in CLIENTS:
            record = values.get((name, client))
            if record is None:
                continue
            row = [label, client, str(record["attempts"]), str(record["errors"]), str(record["mismatches"])]
            for metric in CHARTS:
                value = record[metric]
                row.append(f"{value:.3f}" if value is not None else "—")
            lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines) + "\n"


def plot(values, output):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    colors = ("#00796B", "#C25100", "#4855B8")
    for metric, title in CHARTS.items():
        names = list(LABELS)[:4] if metric == "mb_s" else list(LABELS)
        fig, ax = plt.subplots(figsize=(10, .72 * len(names) + 1.7), layout="constrained")
        for idx, client in enumerate(CLIENTS):
            points = []
            for row, name in enumerate(names):
                value = values.get((name, client), {}).get(metric)
                if value:
                    points.append((value, row + .22 * (idx - 1)))
            ax.scatter([x for x, _ in points], [y for _, y in points], label=client,
                       s=70, color=colors[idx], marker=("o", "s", "^")[idx])
        ax.set_yticks(range(len(names)), labels=[LABELS[n] for n in names])
        ax.set_ylim(len(names) - .55, -.45)
        if ax.has_data() and ax.dataLim.xmax > 0:
            ax.set_xscale("log")
        ax.set_xlabel("Логарифмическая шкала")
        ax.set_title(title, loc="left", weight="bold", pad=15)
        ax.legend(ncols=3, loc="lower right", bbox_to_anchor=(1, 1), frameon=False)
        ax.grid(axis="x", which="both", alpha=.22)
        fig.savefig(output / f"{metric}.png", dpi=150)
        plt.close(fig)


def render(raw: Path, output: Path) -> None:
    data = json.loads(raw.read_text())
    output.mkdir(parents=True, exist_ok=True)
    values = summarize_run(data)
    (output / "summary.md").write_text(table(data, values))
    plot(values, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    render(args.raw, args.output or args.raw.parent)
