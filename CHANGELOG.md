# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.1.0] - 2026-12-23

### Added

- Pocket Option and Binolla: `ata.pocket` and `ata.binolla` with assets, candles,
  history, saved candles, timeframes, chart images, result checks, analyzer
  (v4) and market trend. Each broker has its own keys.
- New Quotex calls: `timeframes`, `signal`, `analyzer` (v3 to v6),
  `market_trend`, `future` and `check` (find the asset in a chart image).
- `result` takes a `date`, to check an entry on an older day.
- Chart images: theme, EMA, trend channel, support/resistance, chart patterns
  and zigzag options.
- `MaintenanceError` for the planned-maintenance answer.

### Changed

- Maintenance (503) is reported at once instead of being retried, and 422 is a
  validation error.
- The `timeout` option of the client is now used; it was ignored before.
  Analyzer calls wait up to 60 seconds and the image check up to 190 by
  default.

### Fixed

- `assets` with `refresh` now also updates the cached list.

## [1.0.3] - 2026-11-21

- README badge fix. Older versions are listed on the
  [releases page](https://github.com/alltradingapi/alltradingapi-python/releases).

[1.1.0]: https://github.com/alltradingapi/alltradingapi-python/releases/tag/v1.1.0
