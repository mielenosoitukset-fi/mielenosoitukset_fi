# Bootstrap CSS 5.3.0

The public pages load this exact Bootstrap version from the first-party CDN
(`cdn2.mielenosoitukset.fi/vendor/bootstrap/5.3.0/`). The unmodified stylesheet
is kept here as the input of `scripts/build_public_css.py`, which purges it to
the rules the public React pages can match and bundles the result into
`static/css/public-base.css`. It is not served from here and this is not a
framework upgrade.

- Source: https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css
- Upstream: https://github.com/twbs/bootstrap/tree/v5.3.0
- License: MIT; see `LICENSE`.
- SHA-256: `7f1d37f0d90b6385354c2ac10e2bb91563c46bd7a266ed351222ebcac8496c2a`
  (the same value as in `scripts/upload_vendor_assets.py`).
