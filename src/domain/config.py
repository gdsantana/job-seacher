"""Loading and validation for source and search-profile YAML configuration."""

import hashlib
import ipaddress
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from bs4 import BeautifulSoup

_ID = re.compile(r"^[a-z][a-z0-9_]*$")
GUPY_BOARD = re.compile(r"https://[a-z0-9-]+\.gupy\.io/")
_SOURCE_KEYS = {
    "id",
    "name",
    "enabled",
    "listing_url",
    "adapter",
    "allowed_domains",
    "interval_minutes",
    "ocr",
    "link_selector",
    "empty_selector",
    "next_selector",
    "attachment_selector",
    "max_pages",
    "wait_for_ms",
    "structured",
    "notice_url",
    "schedule_url",
    "boards",
}
_PROFILE_KEYS = {
    "id",
    "enabled",
    "keywords",
    "priority_keywords",
    "preferred_cities",
    "accepted_modalities",
    "excluded_terms",
    "source_ids",
    "weights",
    "review_threshold",
    "keep_threshold",
    "notify_threshold",
}
_WEIGHTS = {"priority_role", "role", "city", "modality"}


def _fail(where, message):
    raise ValueError(f"{where}: {message}")


def _yaml(path, root):
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        _fail(path.name, f"não foi possível ler YAML ({type(exc).__name__})")
    if (
        not isinstance(value, dict)
        or set(value) != {root}
        or not isinstance(value[root], list)
    ):
        _fail(path.name, f"esperado objeto contendo a lista {root}")
    return value[root]


def _domain(value, where):
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or ":" in value
        or "/" in value
    ):
        _fail(where, "domínio inválido")
    host = value.rstrip(".").lower()
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if len(host) > 253 or not all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
            for part in host.split(".")
        ):
            _fail(where, "domínio inválido")
    return host


def _public_url(value, domains, where):
    if not isinstance(value, str):
        _fail(where, "URL HTTP(S) pública obrigatória")
    try:
        parsed = urlsplit(value)
        _ = parsed.port
        host = (parsed.hostname or "").lower().rstrip(".")
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
    except ValueError:
        _fail(where, "URL inválida")
    if (
        parsed.scheme not in ("http", "https")
        or not host
        or parsed.username
        or parsed.password
    ):
        _fail(where, "URL HTTP(S) pública obrigatória")
    if ip is not None and not ip.is_global:
        _fail(where, "URL deve usar host público")
    if ip is None and (
        "." not in host
        or host == "localhost"
        or host.endswith((".localhost", ".local", ".internal", ".test", ".invalid"))
    ):
        _fail(where, "URL deve usar host público")
    if host not in domains:
        _fail(where, "host não está em allowed_domains")


def load_config(directory, adapters):
    """Return validated (sources, profiles), raising a safe, actionable ValueError."""
    directory = Path(directory)
    sources = _yaml(directory / "sources.yaml", "sources")
    profiles = _yaml(directory / "profiles.yaml", "profiles")
    source_ids = set()
    for i, src in enumerate(sources):
        where = f"sources[{i}]"
        if not isinstance(src, dict) or set(src) - _SOURCE_KEYS:
            _fail(where, "registro inválido ou campos desconhecidos")
        sid = src.get("id")
        if not isinstance(sid, str) or not _ID.fullmatch(sid) or sid in source_ids:
            _fail(f"{where}.id", "ID inválido ou duplicado")
        source_ids.add(sid)
        if not isinstance(src.get("name"), str) or not src["name"].strip():
            _fail(f"{where}.name", "texto obrigatório")
        if type(src.get("enabled")) is not bool:
            _fail(f"{where}.enabled", "booleano obrigatório")
        if type(src.get("interval_minutes")) is not int or src["interval_minutes"] <= 0:
            _fail(f"{where}.interval_minutes", "inteiro positivo obrigatório")
        if src.get("ocr") != "auto":
            _fail(f"{where}.ocr", "por enquanto, somente auto é aceito")
        domains = src.get("allowed_domains")
        if not isinstance(domains, list):
            _fail(f"{where}.allowed_domains", "lista obrigatória")
        domains = [_domain(d, f"{where}.allowed_domains") for d in domains]
        if len(set(domains)) != len(domains):
            _fail(f"{where}.allowed_domains", "domínios duplicados")
        adapter, url = src.get("adapter"), src.get("listing_url")
        if src["enabled"]:
            if not isinstance(adapter, str) or adapter not in adapters:
                _fail(f"{where}.adapter", "adaptador ativo desconhecido")
            if not domains:
                _fail(f"{where}.allowed_domains", "fonte ativa exige domínios")
            _public_url(url, domains, f"{where}.listing_url")
        elif (adapter is None) != (url is None):
            _fail(
                where,
                "fonte pendente exige adapter e listing_url juntos ou ambos nulos",
            )
        elif adapter is not None:
            if not isinstance(adapter, str) or adapter not in adapters:
                _fail(f"{where}.adapter", "adaptador desconhecido")
            _public_url(url, domains, f"{where}.listing_url")
        if "boards" in src:
            boards = src["boards"]
            if sid != "gupy" or not isinstance(boards, list) or not boards:
                _fail(f"{where}.boards", "lista de portais aceita somente na Gupy")
            for board in boards:
                _public_url(board, domains, f"{where}.boards")
                if not GUPY_BOARD.fullmatch(board):
                    _fail(f"{where}.boards", "use https://EMPRESA.gupy.io/")
            if len(set(boards)) != len(boards) or url not in boards:
                _fail(f"{where}.boards", "inclua listing_url e não repita portais")
        if "structured" in src and type(src["structured"]) is not bool:
            _fail(f"{where}.structured", "booleano obrigatório")
        if src.get("structured"):
            if (
                sid not in {"gupy", "sesc_rs", "prefeitura_poa"}
                or adapter != "firecrawl"
            ):
                _fail(f"{where}.structured", "fonte ou adaptador estruturado inválido")
            if sid == "prefeitura_poa":
                for key in ("notice_url", "schedule_url"):
                    _public_url(src.get(key), domains, f"{where}.{key}")
                    if urlsplit(src[key]).scheme != "https" or not urlsplit(
                        src[key]
                    ).path.lower().endswith(".pdf"):
                        _fail(f"{where}.{key}", "URL HTTPS de PDF obrigatória")
                if src["notice_url"] == src["schedule_url"]:
                    _fail(where, "PDFs devem ser distintos")
        if "wait_for_ms" in src and (
            type(src["wait_for_ms"]) is not int or not 0 <= src["wait_for_ms"] <= 30000
        ):
            _fail(f"{where}.wait_for_ms", "inteiro entre 0 e 30000 obrigatório")
        if adapter == "firecrawl":
            if not src.get("structured") and (
                not isinstance(src.get("link_selector"), str)
                or not src["link_selector"].strip()
            ):
                _fail(f"{where}.link_selector", "seletor obrigatório para Firecrawl")
            for key in (
                "link_selector",
                "empty_selector",
                "next_selector",
                "attachment_selector",
            ):
                if key in src and src[key] is not None:
                    try:
                        BeautifulSoup("<a></a>", "html.parser").select(src[key])
                    except (SyntaxError, TypeError, ValueError):
                        _fail(f"{where}.{key}", "seletor CSS inválido")
        if "max_pages" in src and (
            type(src["max_pages"]) is not int or src["max_pages"] < 1
        ):
            _fail(f"{where}.max_pages", "inteiro positivo obrigatório")
    for i, profile in enumerate(profiles):
        where = f"profiles[{i}]"
        if not isinstance(profile, dict) or set(profile) - _PROFILE_KEYS:
            _fail(where, "registro inválido ou campos desconhecidos")
        pid = profile.get("id")
        if (
            not isinstance(pid, str)
            or not _ID.fullmatch(pid)
            or any(p.get("id") == pid for p in profiles[:i] if isinstance(p, dict))
        ):
            _fail(f"{where}.id", "ID inválido ou duplicado")
        if type(profile.get("enabled")) is not bool:
            _fail(f"{where}.enabled", "booleano obrigatório")
        for key in (
            "keywords",
            "priority_keywords",
            "preferred_cities",
            "accepted_modalities",
            "excluded_terms",
            "source_ids",
        ):
            vals = profile.get(key)
            if not isinstance(vals, list) or any(
                not isinstance(v, str) or not v.strip() for v in vals
            ):
                _fail(f"{where}.{key}", "lista de textos obrigatória")
        if not profile["keywords"]:
            _fail(f"{where}.keywords", "ao menos um termo obrigatório")
        if not set(profile["priority_keywords"]).issubset(profile["keywords"]):
            _fail(f"{where}.priority_keywords", "termos devem constar em keywords")
        if not set(profile["source_ids"]).issubset(source_ids):
            _fail(f"{where}.source_ids", "fonte desconhecida")
        weights = profile.get("weights")
        if (
            not isinstance(weights, dict)
            or set(weights) != _WEIGHTS
            or any(type(v) is not int or v < 0 for v in weights.values())
            or max(weights.get("role", -1), weights.get("priority_role", -1))
            + weights.get("city", -1)
            + weights.get("modality", -1)
            > 100
        ):
            _fail(
                f"{where}.weights",
                "pesos devem ser inteiros não negativos e max(role, priority_role) + city + modality não pode passar de 100",
            )
        thresholds = [
            profile.get(k)
            for k in ("review_threshold", "keep_threshold", "notify_threshold")
        ]
        if (
            any(type(v) is not int or not 0 <= v <= 100 for v in thresholds)
            or not thresholds[0] < thresholds[1] <= thresholds[2]
        ):
            _fail(
                where, "limiares devem satisfazer 0 <= review < keep <= notify <= 100"
            )
    return sources, profiles


def active_profiles(profiles, source_id):
    return [
        p
        for p in profiles
        if p["enabled"] and (not p["source_ids"] or source_id in p["source_ids"])
    ]


def profile_version(profile):
    payload = json.dumps(
        profile, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
