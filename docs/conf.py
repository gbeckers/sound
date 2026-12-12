"""Sphinx configuration; build with ``sphinx-build -b html docs docs/_build/html``."""

from importlib import metadata

project = "sound"
author = "Gabriël Beckers"
copyright = "2026, Gabriël Beckers"
try:
    release = metadata.version("sound")
except metadata.PackageNotFoundError:  # a source tree that is not installed
    release = ""
version = release

extensions = [
    "myst_parser",  # pages are written in Markdown
    "sphinx.ext.autodoc",  # the reference is made from the docstrings
    "sphinx.ext.napoleon",  # which are in NumPy style
    "sphinx.ext.intersphinx",
    "sphinx.ext.viewcode",
]

exclude_patterns = ["_build"]

# Markdown: headings can be linked to as in browser.md, `[text](#a-heading)`.
myst_heading_anchors = 3
myst_enable_extensions = ["colon_fence"]

autodoc_member_order = "bysource"
autodoc_typehints = "description"
autodoc_typehints_description_target = "documented"
autoclass_content = "class"
napoleon_google_docstring = False

intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
    "numpy": ("https://numpy.org/doc/stable", None),
}


def resolve_short_type_reference(app, env, node, contnode):
    """Link short type names emitted by autodoc to their external references."""
    aliases = {
        "Path": "pathlib.Path",
        "np.dtype": "numpy.dtype",
        "dt.tzinfo": "datetime.tzinfo",
    }
    target = aliases.get(node.get("reftarget"))
    if node.get("refdomain") != "py" or target is None:
        return None
    from sphinx.ext.intersphinx import missing_reference

    reference = node.copy()
    reference["reftarget"] = target
    return missing_reference(app, env, reference, contnode)


def setup(app):
    app.connect("missing-reference", resolve_short_type_reference)


html_theme = "furo"
html_title = f"sound {release}".strip()
