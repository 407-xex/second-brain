"""Selectable project constellation with native Streamlit component events."""
from pathlib import Path
import streamlit.components.v1 as components

_network = components.declare_component('folder_network', path=str(Path(__file__).with_name('folder_network')))


def folder_network(projects, key, disabled=False, expanded=False):
    return _network(projects=projects, disabled=disabled, expanded=expanded, key=key, default=None)
