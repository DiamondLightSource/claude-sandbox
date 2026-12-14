# Sphinx configuration for the claude-sandbox documentation site.
# Docs-only build: the claude_sandbox package is not autodoc'd.
# Keep this file stdlib-only (docs/requirements.txt is the whole toolchain).

import os

# -- Project information -----------------------------------------------------
project = "claude-sandbox"
author = "Giles Knap"
html_title = "claude-sandbox"

# The published version this build is for: the docs workflow sets it to the
# branch or tag name (ADR 32). Local builds are "main".
docs_version = os.environ.get("DOCS_VERSION", "main")
# The theme's version banner calls a version containing "dev" an unstable
# development version. Tags are compared with the latest release instead.
release = version = "dev" if docs_version == "main" else docs_version

# -- General configuration ---------------------------------------------------
extensions = [
    "myst_parser",
    "sphinx_design",
    "sphinx_copybutton",
    "sphinxcontrib.mermaid",
]

master_doc = "index"
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store", "_snippets/*"]

# Don't fail the build on missing cross-references.
nitpicky = False

# -- MyST configuration ------------------------------------------------------
myst_enable_extensions = [
    "colon_fence",
    "deflist",
    "substitution",
    "attrs_inline",
]
myst_heading_anchors = 3

# -- HTML output -------------------------------------------------------------
html_theme = "pydata_sphinx_theme"
html_static_path = ["_static"]
html_css_files = ["custom.css"]
html_show_sphinx = False

html_theme_options = {
    "github_url": "https://github.com/DiamondLightSource/claude-sandbox",
    "use_edit_page_button": True,
    "navigation_with_keys": False,
    "icon_links": [],
    "logo": {"text": "claude-sandbox"},
    "navbar_end": ["version-switcher", "theme-switcher", "navbar-icon-links"],
    # switcher.json sits at the site root on gh-pages, written by
    # .github/pages/make_switcher.py when a version is published.
    "switcher": {
        # DOCS_SWITCHER_URL points a local preview at its own switcher.json.
        "json_url": os.environ.get(
            "DOCS_SWITCHER_URL",
            "https://diamondlightsource.github.io/claude-sandbox/switcher.json",
        ),
        "version_match": docs_version,
    },
    # Don't fetch it at build time: it is absent before the first publish
    # and offline, and -W would fail the build.
    "check_switcher": False,
    # A banner on every version but the one switcher.json marks preferred
    # (the latest full release), linking to the same page there.
    "show_version_warning_banner": True,
}

# Wires up the "edit this page" button.
html_context = {
    "github_user": "DiamondLightSource",
    "github_repo": "claude-sandbox",
    "github_version": "main",
    "doc_path": "docs",
}

# -- sphinx-copybutton -------------------------------------------------------
# Strip common interactive prompts so copied snippets are runnable.
copybutton_prompt_text = r">>> |\.\.\. |\$ |# "
copybutton_prompt_is_regexp = True

# -- sphinxcontrib-mermaid ---------------------------------------------------
# 11.6+ fixes the subgraph-title / nested-box overlap seen in 11.4.x.
mermaid_version = "11.15.0"
