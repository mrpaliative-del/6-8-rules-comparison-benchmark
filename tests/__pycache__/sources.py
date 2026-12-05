
"""
Provider registry. No provider is scraped automatically.
Use authorized exports/files or a documented/licensed feed.
"""
PROVIDERS = {
    "flashscore": {
        "role": "Primary ingestion format",
        "mode": "JSON/CSV import",
        "status": "ready_for_user_supplied_export",
        "note": "No official public developer API is assumed."
    },
    "football_data": {
        "role": "Historical scores and match statistics",
        "mode": "CSV import adapter",
        "status": "file_import_supported",
        "note": "Use only downloads/access permitted by the provider's terms."
    },
    "espn": {
        "role": "Fixtures and results cross-check",
        "mode": "normalized JSON import",
        "status": "file_import_supported",
        "note": "No undocumented endpoint is called by this build."
    },
    "fbref": {
        "role": "Results and performance enrichment",
        "mode": "normalized JSON/CSV import",
        "status": "file_import_supported",
        "note": "Respect access controls, terms and rate limits."
    },
    "understat": {
        "role": "xG and attacking-performance enrichment",
        "mode": "normalized JSON/CSV import",
        "status": "enrichment_only",
        "note": "xG does not alter the eight rule thresholds."
    },
    "clubelo": {
        "role": "Team-strength enrichment",
        "mode": "normalized JSON/CSV import",
        "status": "enrichment_only",
        "note": "Ratings do not alter the eight rule thresholds."
    }
}
