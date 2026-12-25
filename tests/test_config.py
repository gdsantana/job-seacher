from pathlib import Path

import pytest

from domain.config import active_profiles, load_config, profile_version

ROOT = Path(__file__).parents[1]


def test_shipped_configuration_is_pending_and_selects_profile():
    sources, profiles = load_config(ROOT / "config", {"firecrawl": object()})
    assert sources and all(not source["enabled"] for source in sources)
    assert [p["id"] for p in active_profiles(profiles, "vila_nova")] == ["odontologia"]
    assert profile_version(profiles[0]) == profile_version(
        dict(reversed(list(profiles[0].items())))
    )


def test_rejects_active_source_with_unallowed_host(tmp_path):
    (tmp_path / "sources.yaml").write_text("""sources:
  - id: teste
    name: Teste
    enabled: true
    listing_url: https://example.net/jobs
    adapter: firecrawl
    allowed_domains: [example.org]
    interval_minutes: 20
    ocr: auto
    link_selector: a
""")
    (tmp_path / "profiles.yaml").write_text((ROOT / "config/profiles.yaml").read_text())
    with pytest.raises(ValueError, match="host não está"):
        load_config(tmp_path, {"firecrawl": object()})


def test_rejects_boolean_weight(tmp_path):
    (tmp_path / "sources.yaml").write_text((ROOT / "config/sources.yaml").read_text())
    (tmp_path / "profiles.yaml").write_text(
        (ROOT / "config/profiles.yaml")
        .read_text()
        .replace("priority_role: 50", "priority_role: true")
    )
    with pytest.raises(ValueError, match="pesos"):
        load_config(tmp_path, {"firecrawl": object()})


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("id", "upa_operadora_2"),
        ("enabled", True),
        ("interval_minutes", -1),
        ("wait_for_ms", -1),
        ("wait_for_ms", True),
        ("wait_for_ms", 30001),
    ],
)
def test_invalid_source(tmp_path, key, value):
    import yaml

    sources = yaml.safe_load((ROOT / "config/sources.yaml").read_text())
    next(s for s in sources["sources"] if s["id"] == "vila_nova")[key] = value
    (tmp_path / "sources.yaml").write_text(yaml.safe_dump(sources))
    (tmp_path / "profiles.yaml").write_text((ROOT / "config/profiles.yaml").read_text())
    with pytest.raises(ValueError):
        load_config(tmp_path, {"firecrawl": object()})


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("source_ids: []", "source_ids: [unknown]"),
        ("notify_threshold: 85", "notify_threshold: 55"),
    ],
)
def test_invalid_profile(tmp_path, before, after):
    (tmp_path / "sources.yaml").write_text((ROOT / "config/sources.yaml").read_text())
    (tmp_path / "profiles.yaml").write_text(
        (ROOT / "config/profiles.yaml").read_text().replace(before, after)
    )
    with pytest.raises(ValueError):
        load_config(tmp_path, {"firecrawl": object()})


def test_unregistered_adapter_fails_before_collection():
    with pytest.raises(ValueError, match="adaptador desconhecido"):
        load_config(ROOT / "config", {})


def test_prefeitura_structured_urls(tmp_path):
    import yaml

    data = yaml.safe_load((ROOT / "config/sources.yaml").read_text())
    source = next(s for s in data["sources"] if s["id"] == "prefeitura_poa")
    source.update(
        structured=True,
        notice_url="https://prefeitura.poa.br/a.pdf",
        schedule_url="https://prefeitura.poa.br/b.pdf",
    )
    (tmp_path / "profiles.yaml").write_text((ROOT / "config/profiles.yaml").read_text())

    def validate():
        (tmp_path / "sources.yaml").write_text(yaml.safe_dump(data))
        return load_config(tmp_path, {"firecrawl": object()})

    validate()
    for key, value in [
        ("schedule_url", source["notice_url"]),
        ("notice_url", "http://prefeitura.poa.br/a.pdf"),
        ("structured", "true"),
    ]:
        original = source[key]
        source[key] = value
        with pytest.raises(ValueError):
            validate()
        source[key] = original


def gupy_config(tmp_path, **fields):
    import yaml

    data = yaml.safe_load((ROOT / "config/sources.yaml").read_text())
    source = next(s for s in data["sources"] if s["id"] == "gupy")
    source.update(fields)
    (tmp_path / "sources.yaml").write_text(yaml.safe_dump(data))
    (tmp_path / "profiles.yaml").write_text((ROOT / "config/profiles.yaml").read_text())
    return load_config(tmp_path, {"firecrawl": object()})


def test_several_gupy_boards_are_accepted(tmp_path):
    boards = ["https://oralsin.gupy.io/", "https://outra.gupy.io/"]
    domains = ["oralsin.gupy.io", "outra.gupy.io"]
    sources, _ = gupy_config(tmp_path, boards=boards, allowed_domains=domains)
    assert next(s for s in sources if s["id"] == "gupy")["boards"] == boards


@pytest.mark.parametrize(
    "boards",
    [
        [],
        "https://oralsin.gupy.io/",
        ["https://oralsin.gupy.io/", "https://outra.gupy.io/"],
        ["https://oralsin.gupy.io/", "https://*.gupy.io/"],
        ["https://oralsin.gupy.io/"] * 2,
        ["https://oralsin.gupy.io/jobs"],
        ["http://oralsin.gupy.io/"],
        [None],
    ],
)
def test_invalid_gupy_boards(tmp_path, boards):
    with pytest.raises(ValueError, match="boards"):
        gupy_config(tmp_path, boards=boards)


def test_threshold_message_uses_current_names(tmp_path):
    (tmp_path / "sources.yaml").write_text((ROOT / "config/sources.yaml").read_text())
    (tmp_path / "profiles.yaml").write_text(
        (ROOT / "config/profiles.yaml")
        .read_text()
        .replace("keep_threshold: 60", "keep_threshold: 30")
    )
    with pytest.raises(ValueError, match="review < keep <= notify"):
        load_config(tmp_path, {"firecrawl": object()})


@pytest.mark.parametrize(
    ("role", "expected"),
    [
        ("Dentista", True),
        ("Dentista Responsável Técnico", True),
        ("Dentista Avaliador (a)", True),
        ("Cirurgiã-Dentista", True),
        ("CIRURGIÃO DENTISTA - ESF", True),
        ("Odontóloga", True),
        ("Ortodontista", True),
        ("Endodontista", True),
        ("Implantodontista", True),
        ("Periodontista", True),
        ("Protesista", True),
        ("Professor de Odontologia", True),
        ("Auxiliar de Cirurgião-Dentista", False),
        ("Auxiliar em Saúde Bucal - Odontologia", False),
        ("Técnica em Saúde Bucal (Odontologia)", False),
        ("Recepcionista de clínica de odontologia", False),
        ("Assistente de Dentista", False),
        ("Ortoprotesista", False),
        ("Enfermeiro", False),
    ],
)
def test_shipped_profile_matches_dentists_only(role, expected):
    from domain.ingest import matches_profile

    _, (profile,) = load_config(ROOT / "config", {"firecrawl": object()})
    assert matches_profile({"role": role}, profile) is expected
    assert set(profile["priority_keywords"]) <= set(profile["keywords"])
