- Added a receiver and daily storage for anonymous page render signals, to later
  measure how many page views run no JavaScript. It is switched off
  (`SITE_ANALYTICS_RENDER_SIGNALS_ENABLED`), no page sends signals yet, and it
  adds database migration `011_render_signals`.
