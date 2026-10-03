"""Render an offline, dependency-free canvas graph inside Streamlit."""

import json
from pathlib import Path

import streamlit.components.v1 as components


def render_graph(graph, sources=(), phase="idle"):
    payload = json.dumps({**graph, "sources": list(sources), "phase": phase},
                         ensure_ascii=True).replace("<", "\\u003c")
    template = Path(__file__).with_name("memory_graph.html").read_text(encoding="utf-8")
    components.html(template.replace("__GRAPH_DATA__", payload), height=520, scrolling=False)
