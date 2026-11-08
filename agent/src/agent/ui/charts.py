"""ECharts option builders for the Funnel / Analytics page."""

from __future__ import annotations

from typing import Any


def funnel_option(stages: list[dict[str, Any]]) -> dict[str, Any]:
    """ECharts funnel from ``[{stage, n}]`` rows."""
    return {
        "tooltip": {"trigger": "item", "formatter": "{b}: {c}"},
        "series": [
            {
                "type": "funnel",
                "sort": "none",
                "label": {"show": True, "formatter": "{b}: {c}"},
                "data": [{"name": str(r["stage"]), "value": int(r["n"])} for r in stages],
            }
        ],
    }


def sankey_option(links: list[dict[str, Any]]) -> dict[str, Any]:
    """ECharts Sankey from ``[{source, target, value}]`` links."""
    nodes = sorted({str(lnk["source"]) for lnk in links} | {str(lnk["target"]) for lnk in links})
    return {
        "tooltip": {"trigger": "item", "triggerOn": "mousemove"},
        "series": [
            {
                "type": "sankey",
                "emphasis": {"focus": "adjacency"},
                "lineStyle": {"color": "gradient", "curveness": 0.5},
                "label": {"color": "#c9d1d9", "fontSize": 11},
                "data": [{"name": n} for n in nodes],
                "links": [
                    {
                        "source": str(lnk["source"]),
                        "target": str(lnk["target"]),
                        "value": int(lnk["value"]),
                    }
                    for lnk in links
                ],
            }
        ],
    }


def bar_option(
    rows: list[dict[str, Any]], name_key: str, value_key: str, title: str = ""
) -> dict[str, Any]:
    """Simple horizontal bar chart."""
    return {
        "title": {"text": title, "textStyle": {"fontSize": 14}},
        "tooltip": {},
        "xAxis": {"type": "value"},
        "yAxis": {
            "type": "category",
            "data": [str(r[name_key]) for r in reversed(rows)],
        },
        "series": [
            {
                "type": "bar",
                "data": [float(r[value_key]) for r in reversed(rows)],
            }
        ],
        "grid": {"containLabel": True},
    }
