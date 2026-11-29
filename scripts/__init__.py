"""Repository-level helper scripts.

This file makes ``scripts`` a regular package. Without it ``scripts`` was a
namespace package, and a regular package of the same name
(``mielenosoitukset_fi/scripts``) found anywhere on ``sys.path`` wins over a
namespace package. Importing ``mielenosoitukset_fi.scripts.in_past`` appends
``mielenosoitukset_fi/`` to ``sys.path``, so afterwards ``import scripts.x``
failed in whichever xdist worker had run such a test first.
"""
