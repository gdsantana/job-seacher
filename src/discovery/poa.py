"""Collect the supported Prefeitura edital and its matching schedule."""

import re
from datetime import datetime
from decimal import Decimal

from discovery import DiscoveryError, FirecrawlAdapter, LayoutError
from domain.config import active_profiles
from domain.decision import TZ, _norm, is_open
from extraction import extract


def _one(pattern, text):
    matches = re.findall(pattern, text)
    if len(matches) != 1:
        raise ValueError("Layout do edital ou cronograma não reconhecido")
    return matches[0]


def _registration_dates(first, last):
    end_date = datetime.strptime(last, "%d/%m/%Y").date()
    explicit_start_year = first.count("/") == 2
    start_date = datetime.strptime(
        first if explicit_start_year else f"{first}/{end_date.year}", "%d/%m/%Y"
    ).date()
    if start_date > end_date:
        if not explicit_start_year and start_date.month == 12 and end_date.month == 1:
            start_date = start_date.replace(year=start_date.year - 1)
        else:
            raise ValueError
    return start_date.isoformat(), end_date.isoformat()


def collect(source, profiles):
    now = datetime.now(TZ)
    report = {
        "source_id": "prefeitura_poa",
        "source_url": source["notice_url"],
        "collected_at": now.isoformat(timespec="seconds"),
        "opportunities": [],
    }
    profiles = active_profiles(profiles, source["id"])
    if not profiles:
        return report
    try:
        adapter = FirecrawlAdapter(source)
        documents = []
        for url in (source["notice_url"], source["schedule_url"]):
            result = adapter.fetch({"url": url})
            if result["content_type"] != "application/pdf":
                raise DiscoveryError("O endereço do edital não devolveu um PDF")
            pages = extract(result["content"], result["content_type"])
            documents.append(
                {
                    p["page"]: re.sub(
                        r"(?<=\w)-\s+(?=\w)", "-", " ".join(p["text"].split())
                    )
                    for p in pages
                }
            )
        notice, schedule = documents
        if _one(r"PROCESSO Nº ([\d.-]+)", notice[1]) != _one(
            r"PROCESSO Nº ([\d.-]+)", schedule[1]
        ):
            raise ValueError
        number = _one(r"EDITAL DE ABERTURA Nº (\d+/\d{4})", notice[1])
        employer, city, state = _one(
            r"(Prefeitura Municipal de ([\w ]+))/([A-Z]{2})", notice[1]
        )
        section = notice[2].split("Odontologia; e Registro ")
        if len(section) != 2 or "CRO/RS" not in section[1]:
            raise ValueError
        code, role, count, reserve = _one(
            r"(CP \d+) ([A-Za-zÀ-ÿ-]+(?: [A-Za-zÀ-ÿ-]+)*) (\d+) \+ (C\.R\.)",
            section[1].split("CRO/RS")[0],
        )
        low, high = _one(r"CONCURSOS PÚBLICOS Nº (\d+) A (\d+)", schedule[1])
        if (
            not int(low) <= int(code.split()[1]) <= int(high)
            or role.upper() not in schedule[1]
        ):
            raise ValueError
        _one(r"EDITAL DE RETIFICAÇÃO (\d+/\d{4})", schedule[1])
        hours, salary = _one(
            r"vencimento básico inicial correspondente à carga horária de (\d+) [^,]+, no valor de R\$ ([\d.,]+)",
            notice[4],
        )
        amounts = _one(
            rf"{hours} horas R\$ ([\d.,]+) - R\$ ([\d.,]+) R\$ ([\d.,]+) R\$ ([\d.,]+)",
            notice[5],
        )
        basic, git, food, total = (
            Decimal(n.replace(".", "").replace(",", ".")) for n in amounts
        )
        if amounts[0] != salary or basic + git + food != total:
            raise ValueError
        hour, first, last = _one(
            r"Período de inscrições pela internet,.*?encerram-se às (\d+)h .*?(\d\d/\d\d(?:/\d{4})?) a (\d\d/\d\d/\d{4})",
            schedule[1],
        )
        start_iso, _ = _registration_dates(first, last)
        deadline = datetime.strptime(last + " " + hour, "%d/%m/%Y %H").replace(
            tzinfo=TZ
        )
        if any(
            _norm(keyword) in _norm(role)
            for p in profiles
            for keyword in p.get("keywords", [])
            if keyword.strip()
        ):
            job = {
                "notice_id": number,
                "publication_type": "abertura",
                "employer": employer,
                "city": city,
                "state": state,
                "role_code": code,
                "role": role,
                "specialty": None,
                "immediate_vacancies": int(count),
                "reserve_list": reserve == "C.R.",
                "modality": None,
                "weekly_hours": int(hours),
                "salary_brl": float(basic),
                "git_brl": float(git),
                "meal_allowance_brl": float(food),
                "total_with_allowance_brl": float(total),
                "deadline": deadline.isoformat(timespec="minutes"),
                "registration_start": start_iso,
            }
            job["registration_open"] = (
                None
                if datetime.fromisoformat(job["registration_start"]).date() > now.date()
                else is_open(job, now.timestamp())
            )
            report["opportunities"].append(job)
        return report
    except (ValueError, KeyError, TypeError, IndexError, ArithmeticError):
        # Fetch failures leave as DiscoveryError, so what remains is the document.
        raise LayoutError(
            "Layout do edital ou do cronograma da Prefeitura não reconhecido"
        ) from None
    except RuntimeError:
        raise DiscoveryError(
            "Falha ao obter edital e cronograma da Prefeitura"
        ) from None
