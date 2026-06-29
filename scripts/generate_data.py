"""
Generate terengganu_dataset.json — fictional but realistic political data
for Terengganu's 8 Parliament seats and 32 DUN seats.

Run:  python3 generate_data.py
Output: ../terengganu_dataset.json
"""

import json
import random
from pathlib import Path

random.seed(42)

# ---------------------------------------------------------------------------
# Constituency map
# ---------------------------------------------------------------------------
PARLIAMENTS = {
    36: {
        "nama": "Besut",
        "duns": {
            1:  "Kota Putera",
            2:  "Jertih",
            3:  "Hulu Besut",
            4:  "Jabi",
        },
        "felda_duns": {3, 4},
    },
    37: {
        "nama": "Setiu",
        "duns": {
            5:  "Permaisuri",
            6:  "Telemong",
            7:  "Ayer Puteh",
            8:  "Seberang Takir",
        },
        "felda_duns": set(),
    },
    38: {
        "nama": "Kuala Nerus",
        "duns": {
            9:  "Batu Buruk",
            10: "Wakaf Mempelam",
            11: "Kuala Nerus",
            12: "Bukit Tunggal",
        },
        "felda_duns": set(),
    },
    39: {
        "nama": "Kuala Terengganu",
        "duns": {
            13: "Bandar",
            14: "Ladang",
            15: "Dato Nik",
            16: "Tepoh",
        },
        "felda_duns": set(),
    },
    40: {
        "nama": "Marang",
        "duns": {
            17: "Ru Rendang",
            18: "Marang",
            19: "Ketengah Jaya",
            20: "Kemasik",
        },
        "felda_duns": {19},
    },
    41: {
        "nama": "Hulu Terengganu",
        "duns": {
            21: "Ajil",
            22: "Seberang Jertih",
            23: "Sulung",
            24: "Ulu Terengganu",
        },
        "felda_duns": {21, 23, 24},
    },
    42: {
        "nama": "Dungun",
        "duns": {
            25: "Bukit Besi",
            26: "Dungun",
            27: "Rasau",
            28: "Paka",
        },
        "felda_duns": set(),
    },
    43: {
        "nama": "Kemaman",
        "duns": {
            29: "Kijal",
            30: "Semambu",
            31: "Chukai",
            32: "Air Putih",
        },
        "felda_duns": {29},
    },
}

# ---------------------------------------------------------------------------
# Name pools
# ---------------------------------------------------------------------------
MALE_FIRST = [
    "Ahmad", "Mohd", "Muhammad", "Azman", "Roslan", "Fauzi", "Hafiz",
    "Zulkifli", "Kamarudin", "Izzuddin", "Fadhli", "Razak", "Hisham",
    "Nordin", "Shafie", "Khairul", "Syafiq", "Azri", "Faris", "Luqman",
]
MALE_SECOND = [
    "Yusoff", "Hassan", "Ibrahim", "Othman", "Ismail", "Bakar", "Amin",
    "Noor", "Rashid", "Ghani", "Hamid", "Zainudin", "Wahab", "Ariffin",
    "Razali", "Daud", "Salleh", "Latif", "Sabri", "Fuad",
]
FEMALE_FIRST = [
    "Norhaida", "Siti", "Fauziah", "Rohani", "Zainab", "Norzila", "Aishah",
    "Mariam", "Norliah", "Rozita", "Hafizah", "Suraya", "Nurul", "Azizah",
    "Ramlah", "Maimunah", "Hasnah", "Fatimah", "Norizan", "Sharifah",
]
FEMALE_SECOND = [
    "Yusoff", "Hassan", "Ibrahim", "Othman", "Ismail", "Bakri", "Amin",
    "Noor", "Rashid", "Ghani", "Hamid", "Zainal", "Wahab", "Ariff",
    "Razali", "Daud", "Salleh", "Latif", "Sabri", "Fuad",
]

PDM_PREFIXES = [
    "KG", "FELDA", "BANDAR", "KPG", "TAMAN", "KAMPUNG", "PEKAN",
]
PDM_WORDS = [
    "PASIR RAJA", "BUKIT BESI", "BATU PUTIH", "SUNGAI BESAR", "BINJAI",
    "PAYA BESAR", "GONG KAPAS", "KUBANG KERING", "AIR TAWAR", "KOTA LAMA",
    "BUKIT PAYONG", "PADANG KELADI", "CHENDERING", "MENGABANG TELIPOT",
    "LOSONG", "LADANG KECIL", "BUKIT NANAS", "RANTAU ABANG", "PAKA LAUT",
    "KEMASIK BARU", "GELIGA", "KIJAL BARU", "CHUKAI INDAH", "SEMAMBU HILIR",
    "AJIL BARU", "SULUNG JAYA", "JAMBU BONGKOK", "SEBERANG TAKIR MAJU",
    "KUALA BERANG", "LKTP JERANGAU", "FELCRA BUKIT BESAR", "MARANG PANTAI",
    "JABI BARU", "KOTA PUTERA INDAH", "PERMAISURI UTAMA", "TELEMONG LAMA",
    "BUKIT TUNGGAL BARU", "TEPOH DAMAI", "RU RENDANG SEJAHTERA",
    "WAKAF MEMPELAM JAYA", "BATU BURUK PANTAI", "HULU BESUT DALAM",
]
CAWANGAN_WORDS = [
    "Kg Pasir Raja", "Kg Bukit Besi", "Kg Sungai Besar", "Kg Binjai",
    "Kg Paya Besar", "Kg Gong Kapas", "Kg Kubang Kering", "Kg Air Tawar",
    "Kg Kota Lama", "Kg Bukit Payong", "Kg Chendering", "Kg Losong",
    "Kg Ladang Kecil", "Kg Rantau Abang", "Kg Paka Laut", "Kg Kemasik",
    "Kg Geliga", "Kg Jambu Bongkok", "Kg Kuala Berang", "Kg Marang Pantai",
    "Kg Jabi", "Kg Permaisuri", "Kg Telemong", "Kg Tepoh", "Kg Ru Rendang",
    "Felda Jerangau", "Felda Bukit Besar", "Felda Kerteh", "Felda Neram",
    "Taman Chukai Utama", "Taman Sri Kemaman", "Taman Paka Jaya",
]
SCHOOL_NAMES = [
    "SK PASIR RAJA", "SK BUKIT BESI", "SRK GONG KAPAS", "SK SUNGAI BESAR",
    "SK BINJAI", "SK PAYA BESAR", "SK KUBANG KERING", "SK AIR TAWAR",
    "SK KOTA LAMA", "SK BUKIT PAYONG", "SK CHENDERING", "SK LOSONG",
    "SK RANTAU ABANG", "SK PAKA LAUT", "SK KEMASIK", "SK GELIGA",
    "SK JAMBU BONGKOK", "SK KUALA BERANG", "SRK MARANG", "SK JABI",
    "DEWAN ORANG RAMAI", "BALAI RAYA KG BARU", "SRK PERMAISURI",
    "SK TEPOH", "SK RU RENDANG", "SK BUKIT TUNGGAL", "SK CHUKAI",
    "SK SEMAMBU", "SK KIJAL", "SK AIR PUTIH", "SK AJIL", "SK SULUNG",
]

# ---------------------------------------------------------------------------
# Name generators
# ---------------------------------------------------------------------------
def male_name():
    f = random.choice(MALE_FIRST)
    s = random.choice(MALE_SECOND)
    return f"{f} bin {s}"

def female_name():
    f = random.choice(FEMALE_FIRST)
    s = random.choice(FEMALE_SECOND)
    return f"{f} binti {s}"

def any_name():
    if random.random() < 0.65:
        return male_name()
    return female_name()

def pdm_name_pool():
    used = set()
    while True:
        prefix = random.choice(["KG", "KG", "KG", "FELDA", "BANDAR", "TAMAN", "PEKAN"])
        word = random.choice(PDM_WORDS)
        name = f"{prefix} {word}"
        if name not in used:
            used.add(name)
            yield name

# ---------------------------------------------------------------------------
# Kaum data generator
# ---------------------------------------------------------------------------
def gen_kaum(total_voters: int, felda_mode: bool = False) -> dict:
    """Generate ethnic breakdown for a PDM. Terengganu is ~95% Malay."""
    melayu_pct = random.uniform(0.90, 0.97)
    melayu = round(total_voters * melayu_pct)
    remaining = total_voters - melayu
    # Chinese slightly higher in oil-belt (Dungun/Kemaman) but still tiny
    cina = random.randint(0, max(1, round(remaining * 0.60)))
    india = random.randint(0, max(1, round(remaining * 0.30)))
    lainlain = total_voters - melayu - cina - india
    if lainlain < 0:
        lainlain = 0
        india = total_voters - melayu - cina
    jumlah = melayu + cina + india + lainlain

    # Gender split ~49/51
    perempuan = round(jumlah * random.uniform(0.49, 0.52))
    lelaki = jumlah - perempuan

    # Age cohorts must sum to jumlah
    age_18_20 = round(jumlah * random.uniform(0.04, 0.08))
    age_21_40 = round(jumlah * random.uniform(0.32, 0.40))
    age_41_60 = round(jumlah * random.uniform(0.33, 0.40))
    age_61_up = jumlah - age_18_20 - age_21_40 - age_41_60
    if age_61_up < 0:
        age_61_up = 0
        age_41_60 = jumlah - age_18_20 - age_21_40

    return {
        "melayu":    melayu,
        "cina":      cina,
        "india":     india,
        "lainlain":  lainlain,
        "jumlah":    jumlah,
        "lelaki":    lelaki,
        "perempuan": perempuan,
        "age_18_20": age_18_20,
        "age_21_40": age_21_40,
        "age_41_60": age_41_60,
        "age_61_up": age_61_up,
    }

# ---------------------------------------------------------------------------
# Muda data generator
# ---------------------------------------------------------------------------
def gen_muda(kaum: dict) -> dict:
    """Youth voters (18-40) breakdown. age_18_20 + fraction of age_21_40."""
    total_youth = kaum["age_18_20"] + round(kaum["age_21_40"] * 0.55)
    jumlah = total_youth

    m_ratio = kaum["melayu"] / max(kaum["jumlah"], 1)
    c_ratio = kaum["cina"] / max(kaum["jumlah"], 1)
    i_ratio = kaum["india"] / max(kaum["jumlah"], 1)

    melayu_jum = round(jumlah * m_ratio)
    cina_jum   = round(jumlah * c_ratio)
    india_jum  = round(jumlah * i_ratio)
    lain_jum   = jumlah - melayu_jum - cina_jum - india_jum
    if lain_jum < 0:
        lain_jum = 0
        india_jum = jumlah - melayu_jum - cina_jum

    melayu_p = round(melayu_jum * random.uniform(0.48, 0.52))
    melayu_l = melayu_jum - melayu_p
    cina_p   = round(cina_jum * 0.5)
    cina_l   = cina_jum - cina_p
    india_p  = round(india_jum * 0.5)
    india_l  = india_jum - india_p
    lain_p   = round(lain_jum * 0.5)
    lain_l   = lain_jum - lain_p

    return {
        "melayu_jum": melayu_jum,
        "cina_jum":   cina_jum,
        "india_jum":  india_jum,
        "lain_jum":   lain_jum,
        "melayu_l":   melayu_l,
        "melayu_p":   melayu_p,
        "cina_l":     cina_l,
        "cina_p":     cina_p,
        "india_l":    india_l,
        "india_p":    india_p,
        "lain_l":     lain_l,
        "lain_p":     lain_p,
        "jumlah":     jumlah,
    }

# ---------------------------------------------------------------------------
# UMNO data generator
# ---------------------------------------------------------------------------
def gen_umno(kaum: dict) -> dict:
    """UMNO membership for a PDM. ~15-30% of Malay voters."""
    melayu = kaum["melayu"]
    membership_rate = random.uniform(0.15, 0.30)
    total = round(melayu * membership_rate)

    # Wing distribution
    wanita_pct  = random.uniform(0.20, 0.30)
    pemuda_pct  = random.uniform(0.15, 0.22)
    puteri_pct  = random.uniform(0.08, 0.14)
    biasa = round(total * (1 - wanita_pct - pemuda_pct - puteri_pct))
    wanita  = round(total * wanita_pct)
    pemuda  = round(total * pemuda_pct)
    puteri  = round(total * puteri_pct)
    # Reconcile
    biasa = total - wanita - pemuda - puteri
    if biasa < 0:
        biasa = 0

    return {
        "ahli_biasa":   biasa,
        "ahli_wanita":  wanita,
        "ahli_pemuda":  pemuda,
        "ahli_puteri":  puteri,
        "jumlah_umno":  biasa + wanita + pemuda + puteri,
    }

# ---------------------------------------------------------------------------
# FELDA data generator
# ---------------------------------------------------------------------------
def gen_felda(kaum: dict, is_felda: bool) -> dict:
    if not is_felda:
        return {"melayu": 0, "cina": 0, "india": 0, "lainlain": 0, "jumlah": 0}
    # FELDA settlers — typically 200-600 households * ~2.5 eligible voters
    felda_melayu = random.randint(180, 550)
    felda_cina   = random.randint(0, 5)
    felda_india  = random.randint(0, 3)
    felda_lain   = random.randint(0, 3)
    return {
        "melayu":   felda_melayu,
        "cina":     felda_cina,
        "india":    felda_india,
        "lainlain": felda_lain,
        "jumlah":   felda_melayu + felda_cina + felda_india + felda_lain,
    }

# ---------------------------------------------------------------------------
# Election results generator
# ---------------------------------------------------------------------------
# BN wins outright: Dungun (P042) DUNs and most Kemaman (P043) DUNs
BN_WIN_DUNS = {25, 26, 27, 28, 29, 31}  # Bukit Besi, Dungun, Rasau, Paka, Kijal, Chukai

def gen_keputusan(dun_kod: int, total_voters: int) -> dict:
    """Generate PRN15 and PRU15 results for a locality.

    Narrative:
      - PAS (PN) won Terengganu state in PRN15 2023.
      - BN is competitive but loses most seats.
      - BN wins DUNs 25-28 (Dungun) and 29,31 (some Kemaman).
      - Overall state: PN ~60%, BN ~35%, others ~5%.
    """
    turnout = random.uniform(0.72, 0.88)
    valid = round(total_voters * turnout)

    bn_win = dun_kod in BN_WIN_DUNS

    if bn_win:
        bn_share = random.uniform(0.42, 0.55)
        pn_share = random.uniform(0.32, 0.45)
        # Ensure bn > pn
        if pn_share >= bn_share:
            pn_share = bn_share - random.uniform(0.05, 0.12)
    else:
        pn_share = random.uniform(0.48, 0.65)
        bn_share = random.uniform(0.28, 0.42)
        if bn_share >= pn_share:
            bn_share = pn_share - random.uniform(0.08, 0.15)

    pn   = round(valid * pn_share)
    bn   = round(valid * bn_share)
    ph   = round(valid * random.uniform(0.02, 0.06))
    pejuang = round(valid * random.uniform(0.00, 0.02)) if dun_kod in range(36, 44) else 0
    warisan = 0
    others  = valid - pn - bn - ph - pejuang - warisan
    if others < 0:
        others = 0
        ph = valid - pn - bn - pejuang

    winner = "bn" if bn > pn else "pn"

    # PRU15 (federal): slightly different swing — PN still dominant
    pru_pn = round(pn * random.uniform(0.90, 1.08))
    pru_bn = round(bn * random.uniform(0.88, 1.10))
    pru_ph = round(ph * random.uniform(0.85, 1.15))
    pru_pejuang = round(pejuang * random.uniform(0.70, 1.00))
    pru_jumlah = pru_pn + pru_bn + pru_ph + pru_pejuang
    pru_winner = "bn" if pru_bn > pru_pn else "pn"

    return {
        "prn15": {
            "bn":      bn,
            "pn":      pn,
            "ph":      ph,
            "pejuang": pejuang,
            "warisan": warisan,
            "jumlah":  pn + bn + ph + pejuang + warisan + others,
            "winner":  winner,
        },
        "pru15": {
            "bn":      pru_bn,
            "pn":      pru_pn,
            "ph":      pru_ph,
            "pejuang": pru_pejuang,
            "warisan": 0,
            "jumlah":  pru_jumlah,
            "winner":  pru_winner,
        },
    }

# ---------------------------------------------------------------------------
# Cawangan generator
# ---------------------------------------------------------------------------
_cawangan_pool = CAWANGAN_WORDS[:]

def gen_cawangan(parl_nama: str, count: int) -> list:
    cawangans = []
    used_names = set()
    pool = _cawangan_pool[:]
    random.shuffle(pool)
    for i in range(count):
        if pool:
            nama = "Cawangan " + pool.pop()
        else:
            nama = f"Cawangan {parl_nama} {i+1}"
        if nama in used_names:
            nama += f" {random.randint(2, 9)}"
        used_names.add(nama)
        cawangans.append({
            "nama":       nama,
            "pengerusi":  any_name(),
            "setiausaha": any_name(),
            "bendahari":  any_name(),
            "ahli_biasa": random.randint(40, 180),
            "ahli_wanita": random.randint(15, 80),
        })
    return cawangans

# ---------------------------------------------------------------------------
# Biropol generator
# ---------------------------------------------------------------------------
BIROPOL_POSITIONS = [
    "Penyelaras BN",
    "Timbalan Penyelaras",
    "Penolong Penyelaras",
    "Pegawai Penerangan",
    "Pegawai Perhubungan",
]

def gen_biropol(count: int = 5) -> list:
    positions = BIROPOL_POSITIONS[:count]
    return [{"nama": any_name(), "jawatan": pos} for pos in positions]

# ---------------------------------------------------------------------------
# Component parties (MCA / MIC) per parliament
# ---------------------------------------------------------------------------
CHINESE_NAMES = [
    "Tan Ah Kow", "Lee Chee Wah", "Wong Boon Hock", "Lim Ah Seng",
    "Ng Chin Huat", "Chong Swee Lim", "Ong Bak Chuan", "Yap Chee Keong",
]
INDIAN_NAMES = [
    "Muthu Krishnan", "Raju Suppiah", "Siva Nadarajah", "Balan Arumugam",
    "Velu Ramasamy", "Kumar Pillay", "Anand Sundaram", "Selvam Gopal",
]

def gen_components() -> dict:
    return {
        "mca": {
            "pengerusi": random.choice(CHINESE_NAMES),
            "setiausaha": random.choice(CHINESE_NAMES),
            "bendahari": random.choice(CHINESE_NAMES),
            "ahli": random.randint(3, 18),
        },
        "mic": {
            "pengerusi": random.choice(INDIAN_NAMES),
            "setiausaha": random.choice(INDIAN_NAMES),
            "bendahari": random.choice(INDIAN_NAMES),
            "ahli": random.randint(2, 12),
        },
    }

# ---------------------------------------------------------------------------
# Main builder
# ---------------------------------------------------------------------------
def build_dataset() -> dict:
    pdm_names = pdm_name_pool()
    school_pool = SCHOOL_NAMES[:]
    random.shuffle(school_pool)

    parl_dict = {}
    global_pdm_kod = 1

    for parl_kod, parl_info in PARLIAMENTS.items():
        parl_nama = parl_info["nama"]
        felda_duns = parl_info.get("felda_duns", set())

        dun_dict = {}
        for dun_kod, dun_nama in parl_info["duns"].items():
            is_felda_dun = dun_kod in felda_duns

            # 3 PDMs per DUN
            pdm_dict = {}
            dun_total_voters = 0
            for p in range(3):
                pdm_voters = random.randint(600, 2500)
                is_felda_pdm = is_felda_dun and (p == 0)  # first PDM of a felda DUN is felda
                kaum = gen_kaum(pdm_voters, felda_mode=is_felda_pdm)
                muda = gen_muda(kaum)
                umno = gen_umno(kaum)
                felda = gen_felda(kaum, is_felda_pdm)
                pdm_name = next(pdm_names)
                if is_felda_pdm and not pdm_name.startswith("FELDA"):
                    pdm_name = "FELDA " + pdm_name.split(" ", 1)[-1]

                pdm_dict[str(global_pdm_kod)] = {
                    "kod":       global_pdm_kod,
                    "nama":      pdm_name,
                    "ketua_pdm": any_name(),
                    "data": {
                        "kaum":  kaum,
                        "muda":  muda,
                        "umno":  umno,
                        "felda": felda,
                    },
                }
                dun_total_voters += kaum["jumlah"]
                global_pdm_kod += 1

            # 2 localities per DUN
            locality_dict = {}
            for loc_idx in range(1, 3):
                if school_pool:
                    loc_nama = school_pool.pop()
                else:
                    loc_nama = f"SK {dun_nama.upper()} {loc_idx}"
                loc_voters = round(dun_total_voters * random.uniform(0.40, 0.60))
                locality_dict[str(loc_idx)] = {
                    "nama": loc_nama,
                    "data": {
                        "keputusan": gen_keputusan(dun_kod, loc_voters),
                    },
                }

            dun_dict[str(dun_kod)] = {
                "kod":        dun_kod,
                "nama":       dun_nama,
                "pdms":       pdm_dict,
                "localities": locality_dict,
            }

        # Cawangan: 4-8 per parliament
        num_cawangan = random.randint(4, 8)
        cawangan = gen_cawangan(parl_nama, num_cawangan)

        parl_dict[str(parl_kod)] = {
            "kod":        parl_kod,
            "nama":       parl_nama,
            "duns":       dun_dict,
            "cawangan":   cawangan,
            "biropol":    gen_biropol(random.randint(3, 5)),
            "components": gen_components(),
        }

    return {
        "state": "Terengganu",
        "components_state": {
            "mca": {
                "pengerusi": random.choice(CHINESE_NAMES),
                "setiausaha": random.choice(CHINESE_NAMES),
                "ahli": random.randint(10, 20),
            },
            "mic": {
                "pengerusi": random.choice(INDIAN_NAMES),
                "setiausaha": random.choice(INDIAN_NAMES),
                "ahli": random.randint(6, 14),
            },
            "gerakan": {
                "pengerusi": random.choice(CHINESE_NAMES),
                "setiausaha": random.choice(CHINESE_NAMES),
                "ahli": random.randint(3, 8),
            },
        },
        "parliaments": parl_dict,
    }


if __name__ == "__main__":
    data = build_dataset()
    out_path = Path(__file__).resolve().parent.parent / "terengganu_dataset.json"
    out_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Written: {out_path}  ({out_path.stat().st_size:,} bytes)")

    # Quick sanity check
    parliaments = data["parliaments"]
    total_pdms  = sum(
        len(dun["pdms"])
        for p in parliaments.values()
        for dun in p["duns"].values()
    )
    total_voters = sum(
        pdm["data"]["kaum"]["jumlah"]
        for p in parliaments.values()
        for dun in p["duns"].values()
        for pdm in dun["pdms"].values()
    )
    print(f"Parliaments: {len(parliaments)}, DUNs: {sum(len(p['duns']) for p in parliaments.values())}, PDMs: {total_pdms}")
    print(f"Total voters across all PDMs: {total_voters:,}")
