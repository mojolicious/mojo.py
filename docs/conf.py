"""Sphinx configuration for the mojo.py documentation."""

from mojolicious.version import __version__

project = 'mojo.py'
author = 'Sebastian Riedel'
copyright = '2026, Sebastian Riedel'
release = __version__

extensions = [
    'myst_parser',
    'sphinx.ext.autodoc',
    'sphinx.ext.intersphinx',
    'sphinx.ext.napoleon',
    'sphinx_copybutton',
]
source_suffix = {'.md': 'markdown'}
root_doc = 'index'
exclude_patterns = ['_build', 'README.md']
myst_heading_anchors = 3
default_role = 'literal'
suppress_warnings = ['myst.xref_missing']

autodoc_member_order = 'alphabetical'
autodoc_typehints = 'signature'
autodoc_default_options = {'members': True, 'undoc-members': False}
intersphinx_mapping = {
    'python': ('https://docs.python.org/3', None),
    'jinja': ('https://jinja.palletsprojects.com/en/stable/', None),
}

html_theme = 'furo'
html_title = f'mojo.py {release}'
html_static_path = ['images']
html_favicon = '../src/mojolicious/resources/public/mojo/favicon.ico'
html_theme_options = {
    'light_logo': 'logo.png',
    'dark_logo': 'logo-dark.png',
    'sidebar_hide_name': True,
    'source_repository': 'https://github.com/mojolicious/mojo.py/',
    'source_branch': 'main',
    'source_directory': 'docs/',
}
copybutton_prompt_text = r'\$ |>>> '
copybutton_prompt_is_regexp = True
