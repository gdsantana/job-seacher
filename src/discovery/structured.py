"""Collect supported structured portals into an in-memory report."""

from discovery import DiscoveryError


def collect(source: dict, profiles: list[dict], known_urls=()) -> dict:
    """Return a report whose `errors` lists the items lost in a partial success.

    known_urls are stored openings to revisit first, used only by Gupy.
    """
    if source["id"] == "prefeitura_poa":
        from discovery.poa import collect as collect_poa

        return collect_poa(source, profiles)
    from datetime import datetime

    from domain.config import active_profiles
    from domain.decision import TZ

    profiles = active_profiles(profiles, source["id"])
    if not profiles:
        report = {
            "collected_at": datetime.now(TZ).isoformat(timespec="seconds"),
            "jobs": [],
        }
        if source["id"] == "gupy":
            report["map"] = {"board": source["listing_url"]}
        elif source["id"] == "sesc_rs":
            report["listing_url"] = source["listing_url"]
        else:
            raise ValueError("Fonte não suportada")
        return report
    try:
        if source["id"] == "gupy":
            from cli.firecrawl_poc import collect as collect_gupy

            report = collect_gupy(source, profiles, known_urls)
        elif source["id"] == "sesc_rs":
            from cli.sesc_poc import collect as collect_sesc

            report = collect_sesc(source, profiles)
        else:
            raise ValueError
        if report["listing_failed"] or 0 < report["attempted"] == report["failed"]:
            raise ValueError
        return report
    except (
        DiscoveryError,
        RuntimeError,
        TypeError,
        ValueError,
        KeyError,
        AttributeError,
    ):
        raise ValueError("Falha ao coletar portal estruturado") from None
