"""Tests naar aanleiding van de tweede feedbackronde van Troxler (december 2026).

1. Signaalwoorden (hoe hard is de eis) en kwalificaties (de "papiertjes") zijn twee lijsten.
2. "Bij twijfel on the job" is aangescherpt: een veiligheidskritische taak is geen twijfel.
"""

from src.classify import (
    alleen_signaalwoorden,
    laad_kader,
    kwalificaties_in,
    regel_oordeel,
    veiligheidskritisch_in,
    vind_vakdiploma,
)


def test_kwalificaties_staan_niet_meer_bij_de_signaalwoorden():
    woorden = laad_kader()["categorieen"]["instroom"]["signaalwoorden"]
    for papiertje in ("diploma", "certificaat", "rijbewijs", "vca", "big-registratie", "nen 3140"):
        assert papiertje not in woorden


def test_kwalificatie_wordt_herkend_en_specifieke_term_gaat_voor():
    assert kwalificaties_in("Je bent in bezit van een geldig VCA-certificaat.")[0] == "vca"
    assert "big-registratie" in kwalificaties_in("Je hebt een geldige BIG-registratie.")


def test_kwalificatie_zonder_signaalwoord_is_instroom():
    advies, reden = regel_oordeel(["Rijbewijs B."])
    assert advies == "instroom"
    assert "kwalificatie" in reden


def test_kwalificatie_met_leer_signaal_is_twijfel():
    advies, reden = regel_oordeel(["VCA-basis (of je haalt het in de eerste maand via ons)."])
    assert advies == "on_the_job"
    assert "twijfel" in reden


def test_weergave_splitst_signaalwoorden_en_kwalificaties():
    assert alleen_signaalwoorden(["vereist", "diploma", "vca", "pré"]) == ["vereist", "pré"]


def test_wondverzorging_bij_de_taken_is_instroom():
    zin = "Je voert verpleegtechnische handelingen uit, zoals medicatie toedienen en wondverzorging."
    advies, reden = regel_oordeel([zin], rubrieken=["taken"])
    assert advies == "instroom"
    assert "veiligheidskritisch" in reden


def test_persoonlijke_verzorging_bij_de_taken_blijft_on_the_job():
    zin = "Je ondersteunt cliënten bij persoonlijke verzorging, zoals wassen, aankleden en eten."
    assert regel_oordeel([zin], rubrieken=["taken"])[0] is None  # geen houvast -> model, bij twijfel on the job


def test_leer_signaal_wint_van_veiligheidskritisch():
    zin = "Wij leiden je op in het installeren van zonnepanelen en laadpalen."
    assert regel_oordeel([zin], rubrieken=["aanbod"])[0] == "on_the_job"


def test_veiligheidskritische_handelingen_komen_uit_het_kader():
    assert "wondverzorging" in veiligheidskritisch_in("Je doet wondverzorging.")
    assert veiligheidskritisch_in("Je zet koffie.") == []


def test_vakdiploma_wordt_gevonden_maar_niet_als_het_een_pre_is():
    assert vind_vakdiploma(["Je beschikt over een diploma Verzorgende IG (mbo niveau 3)."])
    assert vind_vakdiploma(["Een mbo-diploma is een pré."]) is None
