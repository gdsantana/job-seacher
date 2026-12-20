"""Conservative, deterministic opportunity screening."""

import hashlib
import json
import math
import re
import unicodedata
from datetime import date, datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")
PII = re.compile(
    r"(?i)\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b|(?<!\d)(?:\+?\d{1,3}[\s().-]*)?(?:\d[\s().-]*){10,13}(?!\d)"
)
CONTEXT = re.compile(r"(?i)edital|inscri|cronograma|processo seletivo|concurso")
PUBLICATIONS = {
    "abertura",
    "retificacao",
    "resultado",
    "convocacao",
    "homologacao",
    "inscricoes encerradas",
}


def _norm(s):
    s = unicodedata.normalize("NFKD", s.casefold())
    return "".join(c for c in s if not unicodedata.combining(c)).replace("-", " ")


def _deadline(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("deadline deve ser ISO ou dd/mm/aaaa")  # noqa: TRY004
    try:
        return date.fromisoformat(value)
    except ValueError:
        try:
            return datetime.strptime(value, "%d/%m/%Y").date()
        except ValueError:
            try:
                dt = datetime.fromisoformat(value)
                if dt.tzinfo is None:
                    raise ValueError
                return dt.astimezone(TZ)
            except ValueError:
                raise ValueError("deadline deve ser ISO ou dd/mm/aaaa") from None


def is_open(job, now):
    if (
        not isinstance(job, dict)
        or type(now) not in (int, float)
        or not math.isfinite(now)
    ):
        raise ValueError("job/now inválidos")
    deadline = _deadline(job.get("deadline"))
    if deadline is None:
        return False
    current = datetime.fromtimestamp(now, TZ)
    start = _deadline(job.get("registration_start"))
    if start is not None and current.date() < (
        start.date() if isinstance(start, datetime) else start
    ):
        return False
    return deadline >= (
        current.date()
        if isinstance(deadline, date) and not isinstance(deadline, datetime)
        else current
    )


def select_pages(pages: list[dict], profiles: list[dict]) -> list[dict]:
    if not isinstance(pages, list) or not isinstance(profiles, list):
        raise ValueError("pages e profiles devem ser listas")  # noqa: TRY004
    terms = [
        _norm(x)
        for p in profiles
        for x in p.get("keywords", []) + p.get("priority_keywords", [])
        if isinstance(x, str) and x.strip()
    ]
    for i, p in enumerate(pages):
        if (
            not isinstance(p, dict)
            or type(p.get("page")) is not int
            or p["page"] < 0
            or not isinstance(p.get("text"), str)
        ):
            raise ValueError(f"pages[{i}] inválida")
    # Candidate lists can contain names even after removing phone numbers and emails.
    pages = [
        p
        for p in pages
        if not re.search(
            r"(lista|relacao|classificacao) (?:de |dos )?(?:candidatos|inscritos)|\bcpf\b",
            _norm(p["text"]),
        )
    ]
    candidates = [p for p in pages if any(t in _norm(p["text"]) for t in terms)]
    if not candidates:
        return []
    chosen = {p["page"]: p for p in candidates}
    chosen.update({p["page"]: p for p in pages if CONTEXT.search(p["text"])})
    return [
        {"page": p, "text": PII.sub("[removido]", page["text"])[:4000]}
        for p, page in sorted(chosen.items())
    ]


def decision_for_score(score, profile):
    if type(score) is not int or not 0 <= score <= 100 or not isinstance(profile, dict):
        raise ValueError("score/profile inválidos")
    review, keep, notify = (
        profile.get(k)
        for k in ("review_threshold", "keep_threshold", "notify_threshold")
    )
    if (
        any(type(x) is not int or not 0 <= x <= 100 for x in (review, keep, notify))
        or not review < keep <= notify
    ):
        raise ValueError("limiares inválidos")
    return (
        "notify"
        if score >= notify
        else "keep"
        if score >= keep
        else "review"
        if score >= review
        else "archive"
    )


def _verify_job(job, pages):
    ev = job.get("evidence")
    source = {p["page"]: _norm(p["text"]) for p in pages}
    if not isinstance(ev, list) or not ev:
        raise ValueError("evidence obrigatória")
    texts = []
    for item in ev:
        if (
            not isinstance(item, dict)
            or type(item.get("page")) is not int
            or not isinstance(item.get("text"), str)
            or not item["text"].strip()
            or item["page"] not in source
            or _norm(item["text"]) not in source[item["page"]]
        ):
            raise ValueError("evidence não confere com a página indicada")
        texts.append(_norm(item["text"]))
    evidence = " ".join(texts)
    fields = (
        "notice_id",
        "employer",
        "role",
        "specialty",
        "city",
        "state",
        "role_code",
        "modality",
    )
    for field in fields:
        value = job.get(field)
        if field in {"role_code", "specialty"} and value is None:
            continue
        if (
            not isinstance(value, str)
            or not value.strip()
            or _norm(value) not in evidence
        ):
            raise ValueError(f"{field} sem evidência")
    deadline = _deadline(job.get("deadline"))
    if deadline:
        variants = [deadline.strftime("%d/%m/%Y"), deadline.strftime("%Y-%m-%d")]
        if not any(_norm(v) in evidence for v in variants):
            raise ValueError("deadline sem contexto de evidência")
        if (
            isinstance(deadline, datetime)
            and deadline.strftime("%H:%M") not in evidence
        ):
            raise ValueError("deadline sem horário comprovado")
        if not re.search(r"inscri|prazo|cronograma", evidence):
            raise ValueError("deadline sem contexto de inscrição")
    for key, unit in (
        ("weekly_hours", r"h(?:oras)?(?: semanais)?"),
        ("salary_brl", r"(?:r\$|reais)"),
    ):
        value = job.get(key)
        if value is not None:
            if (
                type(value) not in (int, float)
                or not 0 <= value <= 1_000_000_000
                or (key == "weekly_hours" and value == 0)
            ):
                raise ValueError(f"{key} inválido")
            number = (
                str(int(value))
                if float(value).is_integer()
                else str(value).replace(".", ",")
            )
            quoted = re.escape(number)
            match = rf"(?<!\d){quoted}\s*{unit}\b"
            if key == "salary_brl":
                match = rf"(?:r\$\s*{quoted}(?![\d.,])|(?<!\d){quoted}\s*reais\b)"
            if not re.search(match, evidence):
                raise ValueError(f"{key} sem contexto de evidência")
    return deadline


def job_identity(job):
    ident_values = [
        job.get("employer"),
        job.get("notice_id"),
        job.get("role_code") or job.get("role"),
        job.get("specialty") or "",
        job.get("city"),
        job.get("state"),
    ]
    return hashlib.sha256(
        json.dumps(
            [_norm(v) for v in ident_values], ensure_ascii=False, separators=(",", ":")
        ).encode()
    ).hexdigest()


def decide(job, profile, pages, now):
    if (
        not isinstance(job, dict)
        or not isinstance(profile, dict)
        or not isinstance(pages, list)
        or type(now) not in (int, float)
        or not math.isfinite(now)
    ):
        raise ValueError("job/profile/pages/now inválidos")
    if any(
        not isinstance(p, dict)
        or type(p.get("page")) is not int
        or p["page"] < 0
        or not isinstance(p.get("text"), str)
        or not p["text"].strip()
        for p in pages
    ):
        raise ValueError("página inválida")
    publication = job.get("publication_type")
    if (
        not isinstance(publication, str)
        or _norm(publication).replace("_", " ") not in PUBLICATIONS
    ):
        raise ValueError("publication_type inválido")
    publication = _norm(publication).replace("_", " ")
    deadline = _verify_job(job, pages)
    cited = _norm(" ".join(e["text"] for e in job["evidence"]))
    pub_terms = {
        "abertura": ("abertura", "inscricoes", "processo seletivo", "concurso"),
        "retificacao": ("retificacao",),
        "resultado": ("resultado",),
        "convocacao": ("convocacao",),
        "homologacao": ("homologacao",),
        "inscricoes encerradas": ("inscricoes encerradas",),
    }[publication]
    if not any(_norm(term) in cited for term in pub_terms):
        raise ValueError("publication_type sem evidência")
    identity = job_identity(job)

    def result(decision, score, reason):
        return {
            "decision": decision,
            "score": score,
            "reason": reason,
            "identity_key": identity,
        }

    if publication in {
        "resultado",
        "convocacao",
        "homologacao",
        "inscricoes encerradas",
    }:
        return result("archive", 0, "publicação encerrada")
    if publication == "abertura" and re.search(
        r"resultado|homologacao|convocacao|retificacao|inscricoes encerradas", cited
    ):
        return result("review", 0, "evidência contradiz tipo de publicação")
    if publication == "retificacao":
        return result("review", 0, "retificação ou identidade insuficiente")
    if deadline is not None and not is_open(job, now):
        return result("archive", 0, "inscrições encerradas")
    if deadline is None:
        return result("review", 0, "prazo ausente")
    if not profile["preferred_cities"] or not profile["accepted_modalities"]:
        return {**result("review", 0, "perfil incompleto"), "incomplete_profile": True}
    start = re.search(r"inscricoes\s+(?:de|a partir de)\s+(\d{2}/\d{2}/\d{4})", cited)
    if start and _deadline(start[1]) > datetime.fromtimestamp(now, TZ).date():
        return result("review", 0, "inscrições futuras")
    role_text = _norm(f"{job['role']} {job.get('specialty') or ''}")
    role_evidence = _norm(
        " ".join(
            e["text"] for e in job["evidence"] if _norm(job["role"]) in _norm(e["text"])
        )
    )
    if any(_norm(x) in role_evidence for x in profile.get("excluded_terms", [])):
        return result("archive", 0, "termo excluído no cargo")
    if not any(_norm(x) in role_text for x in profile.get("keywords", [])):
        return result("archive", 0, "cargo sem relação com o perfil")
    weights = profile.get("weights")
    if not isinstance(weights, dict):
        raise ValueError("weights inválidos")  # noqa: TRY004
    for key in ("role", "priority_role", "city", "modality"):
        if type(weights.get(key)) is not int or weights[key] < 0:
            raise ValueError("weights inválidos")
    role_points = (
        weights["priority_role"]
        if any(_norm(x) in role_text for x in profile.get("priority_keywords", []))
        else weights["role"]
    )
    city_points = (
        weights["city"]
        if _norm(job["city"]) in {_norm(x) for x in profile["preferred_cities"]}
        else 0
    )
    modality_points = (
        weights["modality"]
        if _norm(job["modality"]) in {_norm(x) for x in profile["accepted_modalities"]}
        else 0
    )
    score = role_points + city_points + modality_points
    decision = decision_for_score(score, profile)
    return result(
        decision,
        score,
        f"cargo +{role_points}, cidade +{city_points}, modalidade +{modality_points}",
    )
