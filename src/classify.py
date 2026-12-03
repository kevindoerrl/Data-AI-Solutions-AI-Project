"""Stap 5: elke gekoppelde skill indelen als "instroom" of "on_the_job".

Werkwijze:
1. Eenvoudige regels (regel_oordeel) kijken naar, in deze volgorde:
   a. signaalwoorden uit config/classificatiekader.yaml ("vereist" -> instroom, "pré" -> on the job)
   b. kwalificaties uit config/kwalificaties.yaml (diploma, VCA, rijbewijs -> instroom)
   c. het kopje waar de zin onder staat (eisen -> instroom, aanbod -> on the job)
   d. veiligheidskritische taken (medicatie, wondverzorging, elektrische installaties) -> instroom
2. Het AI-model krijgt het kader, de bronzin en het regeladvies, en kiest.
3. Vangnetten in code (BIJ TWIJFEL ON THE JOB):
   - het model zegt instroom maar de betrouwbaarheid is laag -> on the job
   - het model zegt instroom maar de regels zeggen on the job  -> on the job
   - het model geeft geen antwoord voor een skill               -> on the job
"""

import json
import re
from functools import lru_cache

import yaml

from src.config import KADER_BESTAND, KWALIFICATIES_BESTAND
from src.llm_providers import LLMProvider, laad_prompt, vraag_gestructureerd
from src.models import ClassificatieResultaat, ProfielSkill


@lru_cache(maxsize=1)
def laad_kader() -> dict:
    return yaml.safe_load(KADER_BESTAND.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def laad_kwalificaties() -> list[tuple[str, str, str]]:
    """Alle kwalificaties als (term, soort, sector), de meest specifieke eerst."""
    data = yaml.safe_load(KWALIFICATIES_BESTAND.read_text(encoding="utf-8")) or {}
    lijst = []
    for soort, termen in (data.get("algemeen") or {}).items():
        lijst.extend((str(term), soort, "algemeen") for term in termen or [])
    for sector, soorten in (data.get("sectoren") or {}).items():
        for soort, termen in (soorten or {}).items():
            lijst.extend((str(term), soort, sector) for term in termen or [])
    # Specifiek (sector) vóór algemeen, en lang vóór kort: "vca" zegt meer dan "certificaat"
    return sorted(lijst, key=lambda k: (k[2] == "algemeen", -len(k[0])))


def alle_signaalwoorden(kader: dict) -> list[str]:
    """Signaalwoorden plus kwalificaties: alles waar de extractie op let."""
    woorden = []
    for categorie in kader["categorieen"].values():
        woorden.extend(categorie.get("signaalwoorden", []))
    woorden.extend(term for term, _, _ in laad_kwalificaties())
    return woorden


def kwalificaties_in(tekst: str) -> list[str]:
    """De kwalificaties (papiertjes) in een tekst; een kortere term binnen een langere telt niet apart."""
    gevonden: list[str] = []
    for term, _, _ in laad_kwalificaties():
        if _bevat(tekst, term) and not any(_bevat(g, term) for g in gevonden):
            gevonden.append(term)
    return gevonden


def alleen_signaalwoorden(woorden: list[str]) -> list[str]:
    """Haal kwalificaties uit een lijst signaalwoorden (voor de weergave: twee aparte lijsten)."""
    termen = {term.lower() for term, _, _ in laad_kwalificaties()}
    return [w for w in woorden if w.lower() not in termen]


def vind_vakdiploma(zinnen: list[str], kader: dict | None = None) -> str | None:
    """Geef de zin terug waarin de vacature een vakdiploma als eis stelt, of None.

    Een vakdiploma = een kwalificatie van soort "diploma" in een zin zonder leer-signaal
    ("diploma is een pré" of "je krijgt een opleiding" telt dus niet). Dit is context voor het
    AI-model en voor de uitleg; het maakt taken niet automatisch instroom.
    """
    kader = kader or laad_kader()
    diplomas = [term for term, soort, _ in laad_kwalificaties() if soort == "diploma"]
    leer = kader["categorieen"]["on_the_job"]["signaalwoorden"]
    for zin in zinnen:
        if _gevonden(zin, diplomas) and not _gevonden(zin, leer):
            return zin
    return None


def _bevat(tekst: str, woord: str) -> bool:
    """Komt het woord (of de woordgroep) als los woord voor in de tekst?"""
    return re.search(rf"(?<!\w){re.escape(woord)}(?!\w)", tekst, re.IGNORECASE) is not None


def _gevonden(tekst: str, woorden: list[str]) -> list[str]:
    return [w for w in woorden if _bevat(tekst, w)]


def veiligheidskritisch_in(tekst: str, kader: dict | None = None) -> list[str]:
    """Veiligheidskritische handelingen (uit het kader) die in de tekst staan."""
    kader = kader or laad_kader()
    lijsten = (kader.get("veiligheidskritisch") or {}).get("handelingen") or {}
    termen = sorted({str(t) for lijst in lijsten.values() for t in lijst or []}, key=len, reverse=True)
    gevonden: list[str] = []
    for term in termen:
        if _bevat(tekst, term) and not any(_bevat(g, term) for g in gevonden):
            gevonden.append(term)
    return gevonden


def regel_oordeel(
    bronzinnen: list[str],
    signaalwoorden: list[str] | None = None,
    rubrieken: list[str] | None = None,
    kader: dict | None = None,
    vakdiploma: str | None = None,
) -> tuple[str | None, str]:
    """Geef (advies, reden). Advies is "instroom", "on_the_job" of None (geen houvast).

    1. Leer-signalen ("pré", "wij leiden je op", "via onze app") en eis-signalen ("vereist") of
       kwalificaties ("VCA", "diploma") in de zin(nen). Allebei -> twijfel -> "on_the_job".
    2. Geen signaal? Dan het kopje: "wat bieden wij" -> on the job, "wat vragen wij" -> instroom.
    3. Een veiligheidskritische taak (medicatie, wondverzorging, elektrische installaties) is
       geen twijfelgeval -> instroom.
    4. Anders: geen houvast; dan beslist het model, en bij twijfel on the job.
    """
    kader = kader or laad_kader()
    tekst = " ".join([*bronzinnen, *(signaalwoorden or [])])
    otj = _gevonden(tekst, kader["categorieen"]["on_the_job"]["signaalwoorden"])
    eis = _gevonden(tekst, kader["categorieen"]["instroom"]["signaalwoorden"])
    kwal = kwalificaties_in(" ".join(bronzinnen))
    if otj and (eis or kwal):
        hard = f'eis "{eis[0]}"' if eis else f'kwalificatie "{kwal[0]}"'
        return "on_the_job", f'twijfel: zowel een {hard} als een leer-signaal ("{otj[0]}"); bij twijfel on the job'
    if otj:
        return "on_the_job", f'signaalwoord "{otj[0]}"'
    if kwal and eis:
        return "instroom", f'kwalificatie "{kwal[0]}" met signaalwoord "{eis[0]}"'
    if kwal:
        return "instroom", f'kwalificatie "{kwal[0]}" (formele eis)'
    if eis:
        return "instroom", f'signaalwoord "{eis[0]}"'

    regels = kader.get("rubrieken", {})
    rubrieken = rubrieken or []
    for rubriek in ("aanbod", "eisen"):  # aanbod eerst: bij twijfel on the job
        if rubriek in rubrieken and rubriek in regels:
            return regels[rubriek]["advies"], regels[rubriek]["uitleg"]
    risico = veiligheidskritisch_in(" ".join(bronzinnen), kader)
    if risico:
        uitleg = (kader.get("veiligheidskritisch") or {}).get("uitleg", "veiligheidskritische handeling")
        reden = f'{uitleg} ("{risico[0]}")'
        if vakdiploma:
            reden += "; de vacature vraagt ook een vakdiploma"
        return "instroom", reden
    if "taken" in rubrieken:
        return None, "geen signaalwoord en niet veiligheidskritisch; staat alleen bij de taken"
    return None, "geen signaalwoord gevonden"


def regel_advies(bronzin: str, signaalwoorden: list[str] | None = None, kader: dict | None = None) -> str | None:
    """Kort advies op basis van alleen de signaalwoorden in één zin (zonder kopje)."""
    return regel_oordeel([bronzin], signaalwoorden, None, kader)[0]


def kader_als_tekst(kader: dict) -> str:
    regels = []
    for sleutel, categorie in kader["categorieen"].items():
        regels.append(f"{sleutel} ({categorie['uitleg']})")
        for c in categorie["criteria"]:
            regels.append(f"  - {c['naam']}: {c['omschrijving']} Signaal: {c['signaal']}")
    return "\n".join(regels)


def classificeer(
    skills: list[ProfielSkill],
    provider: LLMProvider,
    hergebruik: dict[str, str] | None = None,
    vakdiploma: str | None = None,
) -> list[ProfielSkill]:
    """Vul categorie, toelichting en betrouwbaarheid in voor elke skill.

    `vakdiploma` is de zin waarin de vacature een vakdiploma eist (zie vind_vakdiploma), of None.
    """
    if not skills:
        return skills
    kader = laad_kader()
    hergebruik = hergebruik or {}

    items = []
    for nummer, s in enumerate(skills, start=1):
        rubrieken = [s.rubriek, *s.extra_rubrieken]
        s.regel_advies, s.regel_reden = regel_oordeel(s.alle_bronzinnen(), s.signaalwoorden, rubrieken, kader, vakdiploma)
        s.kwalificaties = kwalificaties_in(" ".join(s.alle_bronzinnen()))
        s.signaalwoorden = alleen_signaalwoorden(s.signaalwoorden)
        items.append({
            "nummer": nummer,
            "label": s.esco_label,
            "bronzinnen": s.alle_bronzinnen(),
            "rubriek": s.rubriek,
            "signaalwoorden": s.signaalwoorden,
            "kwalificaties": s.kwalificaties,
            "vakdiploma_gevraagd": vakdiploma,
            "esco_hergebruikniveau": hergebruik.get(s.esco_uri, ""),
            "regel_advies": s.regel_advies,
            "regel_reden": s.regel_reden,
        })

    systeem = laad_prompt("classificatie", kader=kader_als_tekst(kader))
    gebruiker = "Items:\n" + json.dumps(items, ensure_ascii=False, indent=1)
    resultaat = vraag_gestructureerd(
        provider, "classificatie", systeem, gebruiker, ClassificatieResultaat, context={"items": items}
    )
    keuzes = {k.nummer: k for k in resultaat.keuzes}

    for nummer, (skill, item) in enumerate(zip(skills, items), start=1):
        keuze = keuzes.get(nummer)
        if keuze is None:
            skill.categorie, skill.betrouwbaarheid = "on_the_job", "laag"
            skill.toelichting = "Geen oordeel van het model; bij twijfel on the job."
            skill.vangnet = "Geen oordeel van het model -> on the job"
            continue

        skill.categorie, skill.toelichting, skill.betrouwbaarheid = keuze.categorie, keuze.toelichting, keuze.betrouwbaarheid
        skill.model_categorie = keuze.categorie

        # Vangnetten: bij twijfel altijd on the job
        if skill.categorie == "instroom" and skill.betrouwbaarheid == "laag":
            skill.categorie = "on_the_job"
            skill.toelichting = f"Bij twijfel on the job (lage betrouwbaarheid). {skill.toelichting}"
            skill.vangnet = "Model zei instroom met lage betrouwbaarheid -> on the job"
        elif skill.categorie == "instroom" and item["regel_advies"] == "on_the_job":
            skill.categorie, skill.betrouwbaarheid = "on_the_job", "midden"
            skill.toelichting = f"De vacature noemt dit als iets wat je leert of als pré; daarom on the job. {skill.toelichting}"
            skill.vangnet = "Model zei instroom, maar de regels vonden een leer-signaal -> on the job"
    return skills
