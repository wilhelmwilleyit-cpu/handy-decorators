"""Sphinx configuration for handy-decorators-zmey."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.resolve()))

project = "handy-decorators-zmey"
author = "wilhelmwilleyit-cpu"
release = "0.3.0"

extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.napoleon",
    "sphinx.ext.viewcode",
    "sphinx.ext.intersphinx",
]

try:
    import sphinx_autodoc_typehints  # noqa: F401
    extensions.append("sphinx_autodoc_typehints")
    autodoc_typehints = "description"
except ImportError:
    pass

intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
}

try:
    import sphinx_rtd_theme  # noqa: F401
    html_theme = "sphinx_rtd_theme"
except ImportError:
    html_theme = "alabaster"

# ── autodoc ──
autodoc_default_options = {
    "members": True,
    "undoc-members": False,
    "show-inheritance": True,
    "member-order": "bysource",
}
autodoc_preserve_defaults = True

# ── napoleon: Google-style docstrings ──
napoleon_google_docstring = True
napoleon_numpy_docstring = False
napoleon_use_admonition_for_examples = True   # «Examples:» → красивая рамка
napoleon_use_admonition_for_notes = True      # «Note:» → .. note::
napoleon_use_admonition_for_references = True
napoleon_use_ivar = True

# ── look & feel ──
pygments_style = "sphinx"
html_show_sourcelink = True
html_show_sphinx = False
html_show_copyright = True
html_title = "handy-decorators-zmey"
html_short_title = "handy"

# ── misc ──
templates_path = ["_templates"]
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store"]
html_static_path = [] if not Path("_static").exists() else ["_static"]

# Не ругаться на непроверенные ссылки на внешние классы (например, ParamSpec)
nitpicky = False