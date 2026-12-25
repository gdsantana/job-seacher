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
CPF = re.compile(
    r"(?i)(?<![\w*])[\d*x•]{3}\.[\d*x•]{3}\.[\d*x•]{3}[-\s]?[\d*x•]{2}(?![\w*])"
    r"|(?<!\*)\*{2,}\d{3,6}\*{2,}|\bcpf\D{0,10}\d{11}(?!\d)"
)
CONTEXT = re.compile(r"edital|inscri|cronograma|processo seletivo|concurso")
REGISTRATION = re.compile(r"inscri|cronograma|prazo")
MONTHS = (
    "janeiro",
    "fevereiro",
    "marco",
    "abril",
    "maio",
    "junho",
    "julho",
    "agosto",
    "setembro",
    "outubro",
    "novembro",
    "dezembro",
)
_MONTH = "|".join(MONTHS)
ANY_DATE = re.compile(
    rf"\d{{1,2}}[/.]\d{{1,2}}[/.]\d{{4}}|\d{{4}} \d{{2}} \d{{2}}|(?:{_MONTH})\s+(?:de\s+)?\d{{4}}"
)
REGISTRATION_START = re.compile(
    r"inscric(?:ao|oes)\b(?:(?!isenc|recurs|result|homolog)[^.;\d]){0,50}?"
    r"(?:\bde|\bdo dia|\bentre(?: os dias)?|\ba partir d[eo](?: dia)?|:)\s+(?:dia\s+)?"
    rf"(\d{{1,2}})(?!\d)[o°]?(?:(?:/|\s+de\s+)(\d{{1,2}}|{_MONTH})\b(?:(?:/|\s+de\s+)(\d{{4}}))?)?"
)
# Marks text left out of a page. Evidence is matched inside one excerpt at a time.
OMITTED = "\n[… trecho omitido …]\n"
SMALL_PAGE = 4000
# Characters sent to the model per document. Each limit is cumulative, so role
# excerpts cannot take the room of the registration period and the first page.
ROLE_LIMIT = 24_000
REGISTRATION_LIMIT = 34_000
PROMPT_LIMIT = 40_000
FUTURE = "inscrições futuras"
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


def _flat(s):
    return " ".join(_norm(s).split())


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


def _is_candidate_list(text):
    """Tell a list of candidates from a page that only mentions one."""
    if len(CPF.findall(text)) >= 3:
        return True
    text = _norm(text)
    for match in re.finditer(
        r"(?:lista|relacao|classificacao)\s+(?:de\s+|dos\s+)?(?:candidatos|inscritos)",
        text,
    ):
        after = text[match.end() : match.end() + 150]
        mention = (
            re.search(r"\b(?:d|n|pel)as?\s+$", text[: match.start()][-10:])
            or re.search(
                r"\b(?:sera|serao|estara|estarao|ficara|ficarao|constara|cabera|devera|deverao|podera|poderao|havera)\b",
                after,
            )
            # A schedule row or a link to the list, not the list itself.
            or re.match(r"[^\n:]{0,40}?\d{1,2}/\d{1,2}|[^\n\[]{0,80}\]\(", after)
        )
        if not mention:
            return True
    return False


def _index(text):
    """Return normalized text and the original position of each character."""
    chars, positions = [], []
    for position, char in enumerate(text):
        for c in char.lower() if char.isascii() and char != "-" else _norm(char):
            if c.isspace():
                if chars and chars[-1] == " ":
                    continue
                c = " "
            chars.append(c)
            positions.append(position)
    return "".join(chars), positions


def _window(text, start, end):
    # Never cut a word, date or amount in half.
    start, end = max(start, 0), min(end, len(text))
    while start > 0 and not text[start - 1].isspace():
        start -= 1
    while end < len(text) and not text[end].isspace():
        end += 1
    return start, end


def _merge(windows):
    merged = []
    for start, end in sorted(windows):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def _size(windows):
    return sum(end - start for start, end in windows)


def select_pages(pages: list[dict], profiles: list[dict]) -> list[dict]:
    """Return literal excerpts, without personal data, for the model to read.

    Roles come first, then the registration period, the first page and, while
    there is room, the rest of the relevant context.
    """
    if not isinstance(pages, list) or not isinstance(profiles, list):
        raise ValueError("pages e profiles devem ser listas")  # noqa: TRY004
    terms = [
        re.escape(_flat(x))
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
    if not terms:
        return []
    # Candidate lists can contain names even after removing phone numbers and emails.
    texts = {
        p["page"]: PII.sub("[removido]", CPF.sub("[removido]", p["text"]))
        for p in sorted(pages, key=lambda p: p["page"])
        if p["text"].strip() and not _is_candidate_list(p["text"])
    }
    role = re.compile("|".join(terms))
    roles, dated, registration, context = [], [], [], []
    for page, text in texts.items():
        normalized, positions = _index(text)
        dates = [m.start() for m in ANY_DATE.finditer(normalized)]
        for pattern, found in (
            (role, roles),
            (REGISTRATION, registration),
            (CONTEXT, context),
        ):
            for m in pattern.finditer(normalized):
                near_date = any(abs(d - m.start()) <= 200 for d in dates)
                target = dated if found is registration and near_date else found
                target.append((page, positions[m.start()], positions[m.end() - 1] + 1))
    if not roles:
        return []

    chosen = {}

    def add(page, start, end, limit):
        current = chosen.get(page, [])
        merged = _merge([*current, _window(texts[page], start, end)])
        used = sum(map(_size, chosen.values()))
        if used - _size(current) + _size(merged) <= limit:
            chosen[page] = merged

    for matches, limit in ((roles, ROLE_LIMIT), (dated, REGISTRATION_LIMIT)):
        for page, start, end in matches:
            add(page, start - 500, end + 500, limit)
    first = next(iter(texts))
    if first <= 1:
        add(first, 0, SMALL_PAGE, PROMPT_LIMIT)
    for page, start, end in roles + dated + registration + context:
        if len(texts[page]) <= SMALL_PAGE:
            add(page, 0, len(texts[page]), PROMPT_LIMIT)
        else:
            add(page, start - 2000, end + 2000, PROMPT_LIMIT)
    return [
        {
            "page": page,
            "text": OMITTED.join(texts[page][start:end] for start, end in windows),
        }
        for page, windows in sorted(chosen.items())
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


def score_profile(job, profile):
    """Return (score, reason) for a job already known to match the profile.

    An unknown modality, or a profile without modality preferences, does not
    reduce the score; the reason tells the reader when it was not informed.
    """
    weights = profile.get("weights")
    if not isinstance(weights, dict):
        raise ValueError("weights inválidos")  # noqa: TRY004
    for key in ("role", "priority_role", "city", "modality"):
        if type(weights.get(key)) is not int or weights[key] < 0:
            raise ValueError("weights inválidos")
    role_text = _norm(f"{job['role']} {job.get('specialty') or ''}")
    role_points = (
        weights["priority_role"]
        if any(_norm(x) in role_text for x in profile.get("priority_keywords", []))
        else weights["role"]
    )
    cities = {_norm(x) for x in profile.get("preferred_cities", [])}
    city_points = weights["city"] if _norm(job.get("city") or "") in cities else 0
    modality = _norm(job.get("modality") or "")
    accepted = {_norm(x) for x in profile.get("accepted_modalities", [])}
    modality_points = (
        weights["modality"]
        if not modality or not accepted or modality in accepted
        else 0
    )
    reason = (
        f"cargo +{role_points}, cidade +{city_points}, modalidade +{modality_points}"
    )
    if not modality:
        reason += " (modalidade não informada)"
    return role_points + city_points + modality_points, reason


IDENTITY_FIELDS = {
    "employer": "instituição",
    "notice_id": "número do edital",
    "role": "cargo",
    "city": "município",
}


def _in_evidence(day, evidence):
    """Find a date in numbers or written out in Portuguese."""
    month = MONTHS[day.month - 1]
    return re.search(
        rf"(?<!\d)0?{day.day}(?:[/.]0?{day.month}[/.]|\.?[o°]?\s+(?:de\s+)?{month}\s+(?:de\s+)?){day.year}(?!\d)"
        rf"|(?<!\d){day:%Y %m %d}(?!\d)",
        evidence,
    )


def _registration_start(evidence, deadline):
    """Read when registrations open, or None when it is not stated.

    Month and year may be written only once, at the end of the period.
    """
    match = REGISTRATION_START.search(evidence)
    if match is None or deadline is None:
        return None
    end = deadline.date() if isinstance(deadline, datetime) else deadline
    day, month, year = match.groups()
    if month is None and not re.match(r"\s+(?:a|e|ate)\s+\d", evidence[match.end() :]):
        return None
    if month in MONTHS:
        month = MONTHS.index(month) + 1
    try:
        start = date(int(year or end.year), int(month or end.month), int(day))
        if start > end and month and not year:
            start = start.replace(year=start.year - 1)
    except ValueError:
        return None
    return start if start < end else None


def _verify_job(job, pages):
    ev = job.get("evidence")
    source = {p["page"]: [_flat(x) for x in p["text"].split(OMITTED)] for p in pages}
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
            or not any(_flat(item["text"]) in text for text in source[item["page"]])
        ):
            raise ValueError("evidence não confere com a página indicada")
        texts.append(_flat(item["text"]))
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
        if value is None or value == "":
            if field in IDENTITY_FIELDS:
                raise ValueError(f"{IDENTITY_FIELDS[field]} ausente")
            continue
        if (
            not isinstance(value, str)
            or not value.strip()
            or _flat(value) not in evidence
        ):
            raise ValueError(f"{field} sem evidência")
    deadline = _deadline(job.get("deadline"))
    if deadline:
        if not _in_evidence(deadline, evidence):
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
        ("salary_brl", "reais"),
    ):
        value = job.get(key)
        if value is not None:
            if (
                type(value) not in (int, float)
                or not 0 <= value <= 1_000_000_000
                or (key == "weekly_hours" and value == 0)
            ):
                raise ValueError(f"{key} inválido")
            # Notices write "20 (vinte) horas" and "R$ 3.500,00".
            whole, cents = divmod(round(value * 100), 100)
            grouped = re.escape(f"{whole:,}".replace(",", "."))
            quoted = rf"(?:{whole}|{grouped})" + (
                rf",{cents // 10}{cents % 10 or '0?'}" if cents else "(?:,00?)?"
            )
            match = rf"(?<![\d.,]){quoted}\s*(?:\([^)]*\)\s*)?{unit}\b"
            if key == "salary_brl":
                match = rf"r\$\s*{quoted}(?![.,]?\d)|{match}"
            if not re.search(match, evidence):
                raise ValueError(f"{key} sem contexto de evidência")
    return deadline


def _employer_key(value, state):
    text = " ".join(re.sub(r"\W+", " ", _norm(value)).split())
    if state and text.endswith(" " + state):
        text = text[: -len(state) - 1]
    # Only city halls have interchangeable names: "Secretaria Municipal de Saúde"
    # and "Secretaria de Saúde" are different institutions.
    return re.sub(
        r"^prefeitura (?:municipal |do municipio )?(?:d[eao]s? )?", "prefeitura ", text
    )


def _notice_key(value):
    text = _flat(value)
    text = re.sub(r"\bn\.?\s*[o°]?\.?\s*(?=\d)|\bnumero\s+(?=\d)", " ", text)
    text = re.sub(r"\bedital\b(?:\s+de\s+abertura\b)?(?:\s+de\b)?", " ", text)
    text = re.sub(r"\b0*(\d+)\s*/\s*(\d{4})\b", r"\1/\2", text)
    return " ".join(text.split()) or _flat(value)


def job_identity(job):
    """Hash the business identity, tolerating equivalent ways to write it.

    Look jobs up with storage.job_by_identity: it also finds the ones stored
    under an older formula.
    """
    state = _flat(job.get("state") or "")
    ident_values = [
        _employer_key(job.get("employer"), state),
        _notice_key(job.get("notice_id")),
        _flat(job.get("role_code") or job.get("role")),
        _flat(job.get("specialty") or ""),
        _flat(job.get("city")),
        state,
    ]
    return hashlib.sha256(
        json.dumps(ident_values, ensure_ascii=False, separators=(",", ":")).encode()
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
    if publication is not None:
        if (
            not isinstance(publication, str)
            or _norm(publication).replace("_", " ") not in PUBLICATIONS
        ):
            raise ValueError("publication_type inválido")
        publication = _norm(publication).replace("_", " ")
    deadline = _verify_job(job, pages)
    cited = _flat(" ".join(e["text"] for e in job["evidence"]))
    pub_terms = {
        "abertura": ("abertura", "inscricoes", "processo seletivo", "concurso"),
        "retificacao": ("retificacao",),
        "resultado": ("resultado",),
        "convocacao": ("convocacao",),
        "homologacao": ("homologacao",),
        "inscricoes encerradas": ("inscricoes encerradas",),
    }.get(publication)
    if pub_terms and not any(_norm(term) in cited for term in pub_terms):
        raise ValueError("publication_type sem evidência")
    identity = job_identity(job)
    start = _registration_start(cited, deadline)

    def result(decision, score, reason):
        return {
            "decision": decision,
            "score": score,
            "reason": reason,
            "identity_key": identity,
            "publication_type": publication,
            "registration_start": start.isoformat() if start else None,
        }

    if publication in {
        "resultado",
        "convocacao",
        "homologacao",
        "inscricoes encerradas",
    }:
        return result("archive", 0, "publicação encerrada")
    # Test the role itself: its evidence may quote other roles of the same table.
    role_text = _norm(f"{job['role']} {job.get('specialty') or ''}")
    if any(_norm(x) in role_text for x in profile.get("excluded_terms", [])):
        return result("archive", 0, "termo excluído no cargo")
    if not any(_norm(x) in role_text for x in profile.get("keywords", [])):
        return result("archive", 0, "cargo sem relação com o perfil")
    # Reviews carry the score, so that an operator can approve what is pending.
    score, reason = score_profile(job, profile)
    if publication == "abertura" and re.search(
        r"resultado|homologacao|convocacao|retificacao|inscricoes encerradas", cited
    ):
        return result("review", score, "evidência contradiz tipo de publicação")
    if publication == "retificacao":
        return result("review", score, "retificação ou identidade insuficiente")
    if deadline is not None and not is_open({"deadline": job["deadline"]}, now):
        return result("archive", 0, "inscrições encerradas")
    missing = [
        label
        for label, value in (
            ("tipo de publicação", publication),
            ("UF", job.get("state")),
            ("prazo", deadline),
        )
        if not value
    ]
    if missing:
        return result("review", score, ", ".join(f"{x} ausente" for x in missing))
    if not profile["preferred_cities"]:
        return {**result("review", 0, "perfil incompleto"), "incomplete_profile": True}
    if start and start > datetime.fromtimestamp(now, TZ).date():
        return result("review", score, FUTURE)
    return result(decision_for_score(score, profile), score, reason)
