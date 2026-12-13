"""Custom static files storage for production deployments."""

from whitenoise.storage import CompressedManifestStaticFilesStorage


def _strip_sourcemap_patterns(patterns):
    filtered = []
    for ext, pats in patterns:
        kept = tuple(
            p
            for p in pats
            if "sourceMappingURL" not in (p[0] if isinstance(p, tuple) else p)
        )
        if kept:
            filtered.append((ext, kept))
    return tuple(filtered)


class IgnoreMissingSourceMapStorage(CompressedManifestStaticFilesStorage):
    """CompressedManifestStaticFilesStorage that skips sourceMappingURL rewriting.

    Third-party packages such as django-jazzmin ship minified CSS/JS with
    sourceMappingURL comments pointing to .map files that are not packaged,
    which causes Django's HashedFilesMixin post-processing to fail collectstatic.
    """

    patterns = _strip_sourcemap_patterns(CompressedManifestStaticFilesStorage.patterns)
