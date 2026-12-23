// Market Desk has no web-dashboard page. This manifest exists to mount plugin_api.py for the Desktop page;
// the dashboard still loads the entry, so register an empty page.
(function () {
  var plugins = window.__HERMES_PLUGINS__
  if (plugins && typeof plugins.register === 'function') {
    plugins.register('market-desk', function MarketDeskPlaceholder() {
      return null
    })
  }
})()
