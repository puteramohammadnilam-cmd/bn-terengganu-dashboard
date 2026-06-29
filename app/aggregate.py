"""
Aggregation helpers — roll PDM-level numbers up to DUN / Parliament / State scope.
Used by /api/summary endpoint.
"""
from __future__ import annotations

import unicodedata
from typing import Any, Iterable


def _norm(s: Any) -> str:
    s = unicodedata.normalize("NFKD", str(s).strip().upper())
    s = "".join(c for c in s if not unicodedata.combining(c))
    while "  " in s:
        s = s.replace("  ", " ")
    return s


# Election-join spelling fixes: normalized PDM name (left) -> normalized daerah
# mengundi name as spelled in the SPR KEPUTUSAN sheet (right). Two SPR sources
# spell the same place differently; without the alias the PDM fails the name
# match and falls back to its DUN total instead of showing its own votes.
_KEPUTUSAN_ALIASES: dict[str, str] = {
    "PARIT SHAFIEE": "PARIT SHAFFIE",  # MUAR / SUNGAI BALANG
}


def _sum_key(items: Iterable[dict], *path: str) -> int:
    total = 0
    for it in items:
        v: Any = it
        for k in path:
            if v is None:
                break
            v = v.get(k) if isinstance(v, dict) else None
        if isinstance(v, (int, float)):
            total += int(v)
    return total


def aggregate_pdms(pdms: list[dict]) -> dict[str, Any]:
    kaum = [p.get("data", {}).get("kaum", {}) for p in pdms]
    muda = [p.get("data", {}).get("muda", {}) for p in pdms]
    umno = [p.get("data", {}).get("umno", {}) for p in pdms]
    felda = [p.get("data", {}).get("felda", {}) for p in pdms]

    daftar = sum(k.get("jumlah", 0) or 0 for k in kaum)
    return {
        "pdm_count": len(pdms),
        "daftar_pemilih": daftar,
        "kaum": {
            "melayu": sum(k.get("melayu", 0) or 0 for k in kaum),
            "cina": sum(k.get("cina", 0) or 0 for k in kaum),
            "india": sum(k.get("india", 0) or 0 for k in kaum),
            "lainlain": sum(k.get("lainlain", 0) or 0 for k in kaum),
            "jumlah": daftar,
        },
        "gender": {
            "lelaki": sum(k.get("lelaki", 0) or 0 for k in kaum),
            "perempuan": sum(k.get("perempuan", 0) or 0 for k in kaum),
        },
        "umur": {
            "a_18_20": sum(k.get("age_18_20", 0) or 0 for k in kaum),
            "a_21_40": sum(k.get("age_21_40", 0) or 0 for k in kaum),
            "a_41_60": sum(k.get("age_41_60", 0) or 0 for k in kaum),
            "a_61_up": sum(k.get("age_61_up", 0) or 0 for k in kaum),
        },
        "muda": {
            "melayu": sum(m.get("melayu_jum", 0) or 0 for m in muda),
            "cina": sum(m.get("cina_jum", 0) or 0 for m in muda),
            "india": sum(m.get("india_jum", 0) or 0 for m in muda),
            "lain": sum(m.get("lain_jum", 0) or 0 for m in muda),
            "melayu_l": sum(m.get("melayu_l", 0) or 0 for m in muda),
            "melayu_p": sum(m.get("melayu_p", 0) or 0 for m in muda),
            "cina_l": sum(m.get("cina_l", 0) or 0 for m in muda),
            "cina_p": sum(m.get("cina_p", 0) or 0 for m in muda),
            "india_l": sum(m.get("india_l", 0) or 0 for m in muda),
            "india_p": sum(m.get("india_p", 0) or 0 for m in muda),
            "lain_l": sum(m.get("lain_l", 0) or 0 for m in muda),
            "lain_p": sum(m.get("lain_p", 0) or 0 for m in muda),
            "jumlah": sum(m.get("jumlah", 0) or 0 for m in muda),
        },
        "umno": {
            "biasa": sum(u.get("ahli_biasa", 0) or 0 for u in umno),
            "wanita": sum(u.get("ahli_wanita", 0) or 0 for u in umno),
            "pemuda": sum(u.get("ahli_pemuda", 0) or 0 for u in umno),
            "puteri": sum(u.get("ahli_puteri", 0) or 0 for u in umno),
            "jumlah": sum(u.get("jumlah_umno", 0) or 0 for u in umno),
        },
        "felda": {
            "melayu": sum(f.get("melayu", 0) or 0 for f in felda),
            "cina": sum(f.get("cina", 0) or 0 for f in felda),
            "india": sum(f.get("india", 0) or 0 for f in felda),
            "lainlain": sum(f.get("lainlain", 0) or 0 for f in felda),
            "jumlah": sum(f.get("jumlah", 0) or 0 for f in felda),
        },
    }


def aggregate_keputusan(localities: list[dict]) -> dict[str, Any]:
    out = {"prn15": _empty_keputusan(), "pru15": _empty_keputusan()}
    for loc in localities:
        k = loc.get("data", {}).get("keputusan") or {}
        for tag in ("prn15", "pru15"):
            e = k.get(tag) or {}
            for party in ("bn", "pn", "ph", "pejuang", "warisan"):
                raw = e.get(party)
                v = (raw.get("jumlah") if isinstance(raw, dict) else (raw or 0)) or 0
                out[tag][party] += v
            out[tag]["jumlah"] += e.get("jumlah") or 0
    for tag in ("prn15", "pru15"):
        parties = [(p, out[tag][p]) for p in ("bn", "pn", "ph", "pejuang", "warisan")]
        parties.sort(key=lambda x: -x[1])
        out[tag]["ranking"] = [{"party": p, "votes": v} for p, v in parties]
        if parties[0][1] > 0:
            out[tag]["winner"] = parties[0][0]
            out[tag]["majoriti"] = parties[0][1] - (parties[1][1] if len(parties) > 1 else 0)
    return out


def _empty_keputusan() -> dict[str, Any]:
    return {"bn": 0, "pn": 0, "ph": 0, "pejuang": 0, "warisan": 0, "jumlah": 0, "winner": None, "majoriti": 0}


def collect_pdms(scope: dict) -> list[dict]:
    pdms: list[dict] = []
    for parl in scope.get("parliaments", {}).values():
        for dun in parl.get("duns", {}).values():
            pdms.extend(dun.get("pdms", {}).values())
    return pdms


def collect_localities(scope: dict) -> list[dict]:
    locs: list[dict] = []
    for parl in scope.get("parliaments", {}).values():
        for dun in parl.get("duns", {}).values():
            locs.extend(dun.get("localities", {}).values())
    return locs


def summary(tree: dict, parl_kod: int | None = None, dun_kod: int | None = None, pdm_kod: int | None = None) -> dict:
    """Return a snapshot for the requested scope."""
    parls = tree.get("parliaments", {})
    if parl_kod is not None:
        parl = parls.get(str(parl_kod))
        if not parl:
            return {"error": f"parliament {parl_kod} not found"}
        if dun_kod is not None:
            dun = parl.get("duns", {}).get(str(dun_kod))
            if not dun:
                return {"error": f"DUN {dun_kod} not found"}
            if pdm_kod is not None:
                pdm = dun.get("pdms", {}).get(str(pdm_kod))
                if not pdm:
                    return {"error": f"PDM {pdm_kod} not found"}
                agg = aggregate_pdms([pdm])
                # Item 2: tally election at the PDM's own daerah mengundi, matched
                # to the locality sharing its name. Postal/early votes (UNDI POS,
                # UNDI AWAL) have no PDM and stay rolled into DUN scope only.
                locs = dun.get("localities", {})
                loc_by_name = {_norm(v.get("nama", k)): v for k, v in locs.items()}
                pdm_name = _norm(pdm["nama"])
                match = loc_by_name.get(_KEPUTUSAN_ALIASES.get(pdm_name, pdm_name))
                if match is not None:
                    kep = aggregate_keputusan([match])
                    kep_level = "pdm"
                else:
                    kep = aggregate_keputusan(list(locs.values()))
                    kep_level = "dun"
                return {
                    "scope": "pdm",
                    "pdm": {"kod": pdm["kod"], "nama": pdm["nama"]},
                    "ketua_pdm": pdm.get("ketua_pdm"),
                    "agg": agg,
                    "keputusan": kep,
                    "keputusan_level": kep_level,
                    "cawangan": parl.get("cawangan", []),
                    "cawangan_bahagian": parl["nama"],
                    "biropol": parl.get("biropol", []),
                    "components": parl.get("components", {}),
                    "components_state": tree.get("components_state", {}),
                }
            agg = aggregate_pdms(list(dun["pdms"].values()))
            kep = aggregate_keputusan(list(dun["localities"].values()))
            return {"scope": "dun", "dun": {"kod": dun["kod"], "nama": dun["nama"]}, "agg": agg, "keputusan": kep,
                    "cawangan": parl.get("cawangan", []), "cawangan_bahagian": parl["nama"],
                    "biropol": parl.get("biropol", []),
                    "components": parl.get("components", {}),
                    "components_state": tree.get("components_state", {})}
        pdms = collect_pdms({"parliaments": {str(parl_kod): parl}})
        locs = collect_localities({"parliaments": {str(parl_kod): parl}})
        return {
            "scope": "parlimen",
            "parlimen": {"kod": parl["kod"], "nama": parl["nama"], "duns": [
                {"kod": d["kod"], "nama": d["nama"]} for d in parl["duns"].values()
            ]},
            "agg": aggregate_pdms(pdms),
            "keputusan": aggregate_keputusan(locs),
            "cawangan": parl.get("cawangan", []),
            "cawangan_bahagian": parl["nama"],
            "biropol": parl.get("biropol", []),
            "components": parl.get("components", {}),
            "components_state": tree.get("components_state", {}),
        }
    pdms = collect_pdms(tree)
    locs = collect_localities(tree)
    parls_list = [{"kod": p["kod"], "nama": p["nama"], "dun_count": len(p["duns"])} for p in parls.values()]
    parls_list.sort(key=lambda x: x["kod"])
    return {
        "scope": "state",
        "state": tree.get("state"),
        "parliaments": parls_list,
        "agg": aggregate_pdms(pdms),
        "keputusan": aggregate_keputusan(locs),
    }
