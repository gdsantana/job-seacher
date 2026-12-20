"""Collect supported structured portals into an in-memory report."""

from discovery import DiscoveryError


def collect(source: dict, profiles: list[dict]) -> dict:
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

            report = collect_gupy(source, profiles)
            if report["errors"]:
                raise ValueError
        elif source["id"] == "sesc_rs":
            from cli.sesc_poc import collect as collect_sesc

            report = collect_sesc(source, profiles)
        else:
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
