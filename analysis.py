import re
import sys
import csv
import argparse
import logging
from pathlib import Path
from collections import defaultdict, deque

logging.getLogger("fastcoref").setLevel(logging.WARNING)
logging.getLogger("transformers").setLevel(logging.WARNING)
logging.getLogger("httpx").setLevel(logging.WARNING)

try:
    import spacy
except ImportError:
    sys.exit("Run: py -3.12 -m pip install spacy && py -3.12 -m spacy download en_core_web_lg")

try:
    import ebooklib
    from ebooklib import epub
    from bs4 import BeautifulSoup
except ImportError:
    sys.exit("Run: py -3.12 -m pip install ebooklib beautifulsoup4")

try:
    from fastcoref import FCoref
except ImportError:
    sys.exit("Run: py -3.12 -m pip install fastcoref transformers")

MIN_VERBS   = 30
CHUNK_WORDS = 2000
T3B_WINDOW  = 2

COGNITION = {
    "accept","acknowledge","analyse","analyze","anticipate","apprehend","ascertain",
    "assess","associate","attend","believe","bewilder","calculate","compare",
    "comprehend","conceive","confuse","consider","contemplate","debate","deduce",
    "deliberate","determine","discern","discover","doubt","envision","evaluate",
    "examine","expect","explore","fathom","figure","foresee","forget","grasp",
    "guess","hypothesise","hypothesize","imagine","infer","interpret","judge",
    "know","learn","link","mean","measure","memorise","memorize","misjudge",
    "misunderstand","mull","overlook","ponder","postulate","presume","pretend",
    "puzzle","rationalise","rationalize","read","realise","realize","recognise",
    "recognize","reconsider","reconstruct","reflect","remember","remind","rethink",
    "solve","speculate","study","subtract","suppose","surmise","survey","theorise",
    "theorize","think","trust","understand","visualise","visualize","weigh","wonder",
    "assume","suspect","recall","predict",
}
EMOTION = {
    "adore","anger","annoy","appal","appall","appreciate","begrudge","brood","calm",
    "care","cheer","cherish","cry","delight","despair","despise","disappoint","disgust",
    "dislike","dismay","disturb","dread","embarrass","empathise","empathize","enjoy",
    "envy","esteem","excite","exult","fear","fret","fume","fuss","gloat","grieve",
    "hate","hurt","lament","laugh","like","loathe","love","mind","mortify","mourn",
    "obsess","offend","panic","pity","regret","rejoice","relish","resent","revere",
    "rue","savor","savour","scorn","suffer","sympathise","sympathize","thank","vex",
    "worry","worship","frustrate","surprise","shock",
}
PERCEPTION = {
    "appear","behold","feel","hear","heed","listen","miss","notice","observe",
    "peer","perceive","register","see","seem","sense","sound",
}
DESIRE = {
    "agree","aim","aspire","choose","confess","consent","covet","crave","dare",
    "decide","decline","desire","elect","hesitate","hope","insist","intend","long",
    "need","pine","plan","prefer","promise","reject","resist","resolve","seek",
    "select","strive","try","venture","want","will","wish","yearn",
}

def get_cat(lemma):
    if lemma in COGNITION:  return "COG"
    if lemma in EMOTION:    return "EMO"
    if lemma in PERCEPTION: return "PER"
    if lemma in DESIRE:     return "DES"
    return None

SERIES_CONFIGS = {

  "thependerwicks": {
    "male": [
      {"name": "Mr. Penderwick", "pat": r"\bMr\.?\s*Penderwick\b|\bDaddy\b|\bDad\b|\b[Ff]ather\b",
       "aliases": ["penderwick", "mr penderwick", "mr. penderwick", "daddy", "dad", "father"]},
      {"name": "Cagney",         "pat": r"\bCagney\b",  "aliases": ["cagney"]},
      {"name": "Alec",           "pat": r"\bAlec\b",    "aliases": ["alec"]},
      {"name": "Mr. Dupree",     "pat": r"\bMr\.?\s*Dupree\b|\bDupree\b",
       "aliases": ["dupree", "mr dupree", "mr. dupree"]},
    ],
    "female": [
      {"name": "Mrs. Tifton",  "pat": r"\bMrs\.?\s*Tifton\b|\bTifton\b",
       "aliases": ["tifton", "mrs tifton", "mrs. tifton"]},
      {"name": "Churchie",     "pat": r"\bChurchie\b|\bMrs\.?\s*Churchill\b",
       "aliases": ["churchie", "mrs churchill", "mrs. churchill"]},
      {"name": "Iantha",       "pat": r"\bIantha\b",   "aliases": ["iantha"]},
      {"name": "Aunt Claire",  "pat": r"\bAunt\s+Claire\b|\bClaire\b",
       "aliases": ["claire", "aunt claire"]},
    ],
    "male_children":   ["Ben", "Jeffrey", "Tommy", "Nick"],
    "female_children": ["Rosalind", "Skye", "Jane", "Batty", "Lydia"],
  },

  "themysteriousbenedictsociety": {
    "male": [
      {"name": "Mr. Benedict", "pat": r"\bMr\.?\s*Benedict\b|\bBenedict\b",
       "aliases": ["benedict", "mr benedict", "mr. benedict"]},
      {"name": "Mr. Curtain",  "pat": r"\bMr\.?\s*Curtain\b|\bCurtain\b",
       "aliases": ["curtain", "mr curtain", "mr. curtain"]},
      {"name": "Milligan",     "pat": r"\bMilligan\b", "aliases": ["milligan"]},
    ],
    "female": [
      {"name": "Number Two",   "pat": r"\bNumber\s+Two\b", "aliases": ["number two"]},
      {"name": "Rhonda",       "pat": r"\bRhonda\b",        "aliases": ["rhonda"]},
      {"name": "Miss Perumal", "pat": r"\bMiss\s+Perumal\b|\bPerumal\b",
       "aliases": ["perumal", "miss perumal"]},
    ],
    "male_children":   ["Reynie", "Sticky", "George"],
    "female_children": ["Kate", "Constance"],
  },

  "inkheart": {
    "male": [
      {"name": "Mo",         "pat": r"\bMo\b|\bMortimer\b|\bSilvertongue\b",
       "aliases": ["mo", "mortimer", "silvertongue"]},
      {"name": "Dustfinger", "pat": r"\bDustfinger\b", "aliases": ["dustfinger"]},
      {"name": "Fenoglio",   "pat": r"\bFenoglio\b",   "aliases": ["fenoglio"]},
    ],
    "female": [
      {"name": "Elinor", "pat": r"\bElinor\b", "aliases": ["elinor"]},
      {"name": "Resa",   "pat": r"\bResa\b|\bTeresa\b", "aliases": ["resa", "teresa"]},
    ],
    "male_children":   ["Farid"],
    "female_children": ["Meggie"],
  },

  "fablehaven": {
    "male": [
      {"name": "Grandpa Sorenson", "pat": r"\bGrandpa\s+Sorenson\b|\bGrandpa\b|\bSorenson\b",
       "aliases": ["grandpa", "sorenson", "grandpa sorenson"]},
      {"name": "Coulter",          "pat": r"\bCoulter\b", "aliases": ["coulter"]},
      {"name": "Tanu",             "pat": r"\bTanu\b",    "aliases": ["tanu"]},
    ],
    "female": [
      {"name": "Grandma Sorenson", "pat": r"\bGrandma\s+Sorenson\b|\bGrandma\b",
       "aliases": ["grandma", "grandma sorenson"]},
      {"name": "Vanessa",          "pat": r"\bVanessa\b", "aliases": ["vanessa"]},
      {"name": "Lena",             "pat": r"\bLena\b",    "aliases": ["lena"]},
    ],
    "male_children":   ["Seth"],
    "female_children": ["Kendra"],
  },

  "thespiderwickchronicles": {
    "male": [
      {"name": "Arthur Spiderwick", "pat": r"\bArthur\s+Spiderwick\b|\bArthur\b",
       "aliases": ["arthur", "arthur spiderwick"]},
      {"name": "Richard Grace",     "pat": r"\bRichard\s+Grace\b|\bRichard\b",
       "aliases": ["richard", "richard grace"]},
    ],
    "female": [
      {"name": "Helen Grace",        "pat": r"\bHelen\s+Grace\b|\bHelen\b",
       "aliases": ["helen", "helen grace"]},
      {"name": "Lucinda Spiderwick", "pat": r"\bLucinda\s+Spiderwick\b|\bLucinda\b|\bAunt\s+Lucinda\b",
       "aliases": ["lucinda", "lucinda spiderwick", "aunt lucinda"]},
    ],
    "male_children":   ["Jared", "Simon"],
    "female_children": ["Mallory"],
  },

  "thelandofstories": {
    "male": [
      {"name": "Jack",          "pat": r"\bJack\b",                           "aliases": ["jack"]},
      {"name": "King Charming", "pat": r"\bKing\s+Charming\b|\bCharming\b","aliases": ["charming", "king charming"]},
    ],
    "female": [
      {"name": "Charlotte",    "pat": r"\bCharlotte\b",          "aliases": ["charlotte"]},
      {"name": "Mother Goose", "pat": r"\bMother\s+Goose\b",    "aliases": ["mother goose"]},
      {"name": "Red",          "pat": r"\bRed\b|\bRed\s+Riding\s+Hood\b|\bQueen\s+Red\b","aliases": ["red"]},
    ],
    "male_children":   ["Conner"],
    "female_children": ["Alex"],
  },

  "rangersapprentice": {
    "male": [
      {"name": "Halt",        "pat": r"\bHalt\b",              "aliases": ["halt"]},
      {"name": "Crowley",     "pat": r"\bCrowley\b",           "aliases": ["crowley"]},
      {"name": "Gilan",       "pat": r"\bGilan\b",             "aliases": ["gilan"]},
      {"name": "Baron Arald", "pat": r"\bBaron\s+Arald\b|\bArald\b",
       "aliases": ["arald", "baron arald"]},
    ],
    "female": [
      {"name": "Lady Pauline", "pat": r"\bLady\s+Pauline\b|\bPauline\b",
       "aliases": ["pauline", "lady pauline"]},
    ],
    "male_children":   ["Will", "Horace"],
    "female_children": [],
  },

  "keeperofthelostcities": {
    "male": [
      {"name": "Grady",      "pat": r"\bGrady\b",  "aliases": ["grady"]},
      {"name": "Alden",      "pat": r"\bAlden\b",  "aliases": ["alden"]},
      {"name": "Mr. Forkle", "pat": r"\bMr\.?\s*Forkle\b|\bForkle\b",
       "aliases": ["forkle", "mr forkle", "mr. forkle"]},
      {"name": "Elwin",      "pat": r"\bElwin\b",  "aliases": ["elwin"]},
      {"name": "Bronte",     "pat": r"\bBronte\b", "aliases": ["bronte"]},
    ],
    "female": [
      {"name": "Edaline", "pat": r"\bEdaline\b", "aliases": ["edaline"]},
      {"name": "Della",   "pat": r"\bDella\b",   "aliases": ["della"]},
      {"name": "Oralie",  "pat": r"\bOralie\b",  "aliases": ["oralie"]},
    ],
    "male_children":   ["Fitz", "Dex", "Keefe"],
    "female_children": ["Sophie", "Biana"],
  },

  "sistersgrimm": {
    "male": [
      {"name": "Mr. Canis",       "pat": r"\bMr\.?\s*Canis\b|\bCanis\b",
       "aliases": ["canis", "mr canis", "mr. canis"]},
      {"name": "Prince Charming", "pat": r"\bPrince\s+Charming\b|\bMayor\s+Charming\b|\bCharming\b",
       "aliases": ["charming", "prince charming", "mayor charming"]},
      {"name": "Uncle Jake",      "pat": r"\bUncle\s+Jake\b|\bJake\b",
       "aliases": ["jake", "uncle jake"]},
    ],
    "female": [
      {"name": "Granny Relda", "pat": r"\bGranny\s+Relda\b|\bGranny\b|\bRelda\b",
       "aliases": ["relda", "granny", "granny relda"]},
    ],
    "male_children":   ["Puck"],
    "female_children": ["Sabrina", "Daphne"],
  },

  "thechroniclesofnarnia": {
    "male": [
      {"name": "Professor Kirke", "pat": r"\bProfessor\s+Kirke\b|\bKirke\b|\bthe\s+Professor\b",
       "aliases": ["kirke", "professor kirke", "professor"]},
      {"name": "Mr. Beaver",      "pat": r"\bMr\.?\s*Beaver\b",
       "aliases": ["mr beaver", "mr. beaver"]},
      {"name": "Aslan",           "pat": r"\bAslan\b", "aliases": ["aslan"]},
    ],
    "female": [
      {"name": "Mrs. Beaver",  "pat": r"\bMrs\.?\s*Beaver\b",
       "aliases": ["mrs beaver", "mrs. beaver"]},
      {"name": "White Witch",  "pat": r"\bWhite\s+Witch\b|\bJadis\b",
       "aliases": ["jadis", "white witch"]},
    ],
    "male_children":   ["Peter", "Edmund", "Eustace", "Digory", "Shasta"],
    "female_children": ["Susan", "Lucy", "Polly", "Jill", "Aravis"],
  },
}

def build_series_runtime(cfg):
    """
    From a series config dict, build the compiled patterns and lookup
    structures needed for analysis.
    Returns a dict with keys: male_chars, female_chars, all_chars,
    char_pat, alias, child_pat, male_child_pat, female_child_pat
    """
    male_chars   = [e["name"] for e in cfg["male"]]
    female_chars = [e["name"] for e in cfg["female"]]
    all_chars    = male_chars + female_chars

    char_pat = {}
    alias    = {}
    for entry in cfg["male"] + cfg["female"]:
        name = entry["name"]
        char_pat[name] = re.compile(entry["pat"], re.I)
        for a in entry.get("aliases", []):
            alias[a.lower()] = name

    male_ch   = cfg.get("male_children", [])
    female_ch = cfg.get("female_children", [])
    all_ch    = list(set(male_ch + female_ch))

    def make_pat(lst):
        if not lst:
            return re.compile(r"(?!)")
        return re.compile("|".join(rf"\b{re.escape(c)}\b" for c in lst), re.I)

    return {
        "male_chars":      male_chars,
        "female_chars":    female_chars,
        "all_chars":       all_chars,
        "char_pat":        char_pat,
        "alias":           alias,
        "child_pat":       make_pat(all_ch),
        "male_child_pat":  make_pat(male_ch),
        "female_child_pat":make_pat(female_ch),
    }

SERIES_RUNTIME = {s: build_series_runtime(cfg) for s, cfg in SERIES_CONFIGS.items()}

MALE_PRONOUNS   = {"he", "him", "his", "himself"}
FEMALE_PRONOUNS = {"she", "her", "hers", "herself"}
ALL_PRONOUNS    = MALE_PRONOUNS | FEMALE_PRONOUNS

def series_from_path(path):
    stem = Path(path).stem.rstrip("0123456789").strip("_").strip()
    return stem


def token_to_char(tok, rt):
    try:
        two = (tok.text + " " + tok.nbor(1).text).lower()
        if two in rt["alias"]:
            return rt["alias"][two]
    except IndexError:
        pass
    return rt["alias"].get(tok.text.lower())


def find_nsubj(verb_tok):
    for child in verb_tok.children:
        if child.dep_ in ("nsubj", "nsubjpass", "nsubj:pass"):
            return child
    if verb_tok.dep_ == "conj":
        for child in verb_tok.head.children:
            if child.dep_ in ("nsubj", "nsubjpass", "nsubj:pass"):
                return child
    if verb_tok.dep_ in ("xcomp", "ccomp"):
        for child in verb_tok.head.children:
            if child.dep_ in ("nsubj", "nsubjpass", "nsubj:pass"):
                return child
    return None


def tier3a_check(sent_text, verb_surface, rt):
    verb_match = re.search(r'\b' + re.escape(verb_surface) + r'\b', sent_text)
    if not verb_match:
        return []
    prefix = sent_text[:verb_match.start()]
    if not prefix.strip():
        return []

    found_chars = set()
    for char in rt["all_chars"]:
        if rt["char_pat"][char].search(prefix):
            found_chars.add(char)
    if not found_chars:
        return []

    child_present = bool(rt["child_pat"].search(prefix))
    denom  = len(found_chars) + (1 if child_present else 0)
    weight = 1.0 / denom
    return [(char, weight) for char in found_chars]

def build_coref_map(chunk_text, coref_model, rt):
    coref_map = {}
    try:
        results = coref_model.predict(texts=[chunk_text])
        if not results:
            return coref_map
        result = results[0]
        clusters_spans   = result.get_clusters(as_strings=False)
        clusters_strings = result.get_clusters(as_strings=True)
        if not clusters_spans or not clusters_strings:
            return coref_map
    except Exception:
        return coref_map

    for cl_spans, cl_strings in zip(clusters_spans, clusters_strings):
        resolved = None
        for span_text in cl_strings:
            for char in rt["all_chars"]:
                if rt["char_pat"][char].search(span_text):
                    resolved = char
                    break
            if resolved:
                break
            if rt["child_pat"].search(span_text):
                resolved = "CHILD"
                break
        if resolved is None:
            continue
        for (start, _), span_text in zip(cl_spans, cl_strings):
            if span_text.lower().strip() in ALL_PRONOUNS:
                coref_map[start] = resolved

    return coref_map

def extract_text(epub_path):
    book  = epub.read_epub(epub_path)
    parts = []
    for item in book.get_items():
        if item.get_type() == ebooklib.ITEM_DOCUMENT:
            soup = BeautifulSoup(item.get_content(), "html.parser")
            parts.append(soup.get_text(separator=" "))
    return "\n".join(parts)


def make_chunks(text, max_words=CHUNK_WORDS):
    sentences = re.split(r'(?<=[.!?])\s+', text)
    chunks, current, cur_words = [], [], 0
    for sent in sentences:
        n = len(sent.split())
        if cur_words + n > max_words and current:
            chunks.append(" ".join(current))
            current, cur_words = [sent], n
        else:
            current.append(sent)
            cur_words += n
    if current:
        chunks.append(" ".join(current))
    return chunks

def analyse_book(epub_path, nlp, coref_model, rt, book_label):
    print(f"  [{book_label}] extracting ...", end="\r", flush=True)
    raw    = extract_text(epub_path)
    chunks = make_chunks(raw)
    total  = len(chunks)

    all_chars = rt["all_chars"]
    msv_counts  = {c: {"COG":0.0,"EMO":0.0,"PER":0.0,"DES":0.0} for c in all_chars}
    verb_totals = {c: 0.0 for c in all_chars}
    tier_counts = {c: {"T1":0,"T2":0,"T3a":0,"T3b":0} for c in all_chars}

    sent_history = deque(maxlen=T3B_WINDOW)
    last_male:   str = None
    last_female: str = None

    for idx, chunk in enumerate(chunks, 1):
        print(f"  [{book_label}] chunk {idx}/{total} ...", end="\r", flush=True)
        coref_map = build_coref_map(chunk, coref_model, rt)
        doc       = nlp(chunk)

        for sent in doc.sents:
            st = sent.text
            s_male_adults     = set(c for c in rt["male_chars"]   if rt["char_pat"][c].search(st))
            s_female_adults   = set(c for c in rt["female_chars"] if rt["char_pat"][c].search(st))
            s_male_children   = bool(rt["male_child_pat"].search(st))
            s_female_children = bool(rt["female_child_pat"].search(st))

            if s_male_adults:   last_male   = list(s_male_adults)[-1]
            if s_female_adults: last_female = list(s_female_adults)[-1]

            sent_history.append({
                "male_adults":    s_male_adults,
                "female_adults":  s_female_adults,
                "male_children":  s_male_children,
                "female_children":s_female_children,
            })

            for tok in sent:
                if tok.pos_ != "VERB":
                    continue

                lemma  = tok.lemma_.lower()
                char   = None
                tier   = None
                weight = 1.0
                subj   = find_nsubj(tok)

                if subj is not None:
                    char = token_to_char(subj, rt)
                    if char:
                        tier = "T1"

                pronoun_fallthrough = False
                if char is None and subj is not None:
                    sl = subj.text.lower()
                    if sl in ALL_PRONOUNS:
                        resolved = coref_map.get(subj.idx)
                        if resolved and resolved != "CHILD":
                            char = resolved
                            tier = "T2"
                        else:
                            pronoun_fallthrough = True

                if char is None and pronoun_fallthrough:
                    t3a = tier3a_check(st, tok.text, rt)
                    if t3a:
                        for tc, tw in t3a:
                            verb_totals[tc] += tw
                            tier_counts[tc]["T3a"] += 1
                            cat = get_cat(lemma)
                            if cat:
                                msv_counts[tc][cat] += tw
                        continue

                if char is None and pronoun_fallthrough and T3B_WINDOW > 0:
                    sl = subj.text.lower()
                    if sl in MALE_PRONOUNS and last_male:
                        ma, mc = set(), False
                        for s in sent_history:
                            ma |= s["male_adults"]
                            if s["male_children"]: mc = True
                        a = len(ma); c = 1 if mc else 0
                        if a > 0:
                            weight = a/(a+c); char = last_male; tier = "T3b"
                    elif sl in FEMALE_PRONOUNS and last_female:
                        fa, fc = set(), False
                        for s in sent_history:
                            fa |= s["female_adults"]
                            if s["female_children"]: fc = True
                        a = len(fa); c = 1 if fc else 0
                        if a > 0:
                            weight = a/(a+c); char = last_female; tier = "T3b"

                if char is None:
                    continue

                verb_totals[char] += weight
                tier_counts[char][tier] += 1
                cat = get_cat(lemma)
                if cat:
                    msv_counts[char][cat] += weight

    print(f"  [{book_label}] done.           ", flush=True)
    return msv_counts, verb_totals, tier_counts

def aggregate(book_results, all_chars):
    msv   = {c: {"COG":0.0,"EMO":0.0,"PER":0.0,"DES":0.0} for c in all_chars}
    verbs = {c: 0.0 for c in all_chars}
    tiers = {c: {"T1":0,"T2":0,"T3a":0,"T3b":0} for c in all_chars}
    for bm, bv, bt in book_results:
        for c in all_chars:
            for cat in ("COG","EMO","PER","DES"):
                msv[c][cat] += bm[c][cat]
            verbs[c] += bv[c]
            for t in ("T1","T2","T3a","T3b"):
                tiers[c][t] += bt[c][t]
    return msv, verbs, tiers

def print_series(series_name, num_books, msv, verbs, tiers, rt, log_file=None):
    W = 80
    def out(s=""):
        print(s)
        if log_file:
            log_file.write(str(s) + "\n")
            log_file.flush()
    out(f"\n{'='*W}")
    out(f"  {series_name.upper()}  ({num_books} book{'s' if num_books>1 else ''})")
    out(f"  Ratio = MSV / VERB_total  |  * = below {MIN_VERBS} verb threshold")
    out(f"{'='*W}")

    for group, chars, icon in [
        ("MALE",   rt["male_chars"],   "M"),
        ("FEMALE", rt["female_chars"], "F"),
    ]:
        g = {"COG":0.0,"EMO":0.0,"PER":0.0,"DES":0.0,"MSV":0.0,"VERB":0.0}
        out(f"\n  [{icon}] {group}")
        out(f"  {'Character':<22} {'COG':>5} {'EMO':>5} {'PER':>5} {'DES':>5}"
              f" {'MSV':>6} {'VERB':>6} {'T1':>5} {'T2':>5} {'T3a':>5} {'T3b':>5} {'RATIO':>8}")
        out(f"  {'─'*76}")

        for c in chars:
            cog,emo,per,des = (msv[c][k] for k in ("COG","EMO","PER","DES"))
            mv  = cog+emo+per+des
            vt  = verbs[c]
            t1,t2,t3a,t3b = (tiers[c][k] for k in ("T1","T2","T3a","T3b"))
            below     = vt < MIN_VERBS
            ratio_str = f"{mv/(vt-mv):>8.4f}" if vt > mv > 0 else ("  0.0000" if vt > 0 else "     n/a")
            flag      = "*" if below else " "
            g["COG"]+=cog; g["EMO"]+=emo; g["PER"]+=per; g["DES"]+=des
            g["MSV"]+=mv;  g["VERB"]+=vt
            print(f"  {c:<22} {round(cog):>5} {round(emo):>5} {round(per):>5} {round(des):>5}"
                  f" {round(mv):>6} {round(vt):>6} {t1:>5} {t2:>5} {t3a:>5} {t3b:>5} {ratio_str}{flag}")

        gd     = g["VERB"]
        gr_str = f"{g['MSV']/(gd-g['MSV']):>8.4f}" if gd > g["MSV"] > 0 else ("  0.0000" if gd > 0 else "     n/a")
        out(f"  {'─'*76}")
        out(f"  {'GROUP TOTAL':<22} {round(g['COG']):>5} {round(g['EMO']):>5}"
              f" {round(g['PER']):>5} {round(g['DES']):>5}"
              f" {round(g['MSV']):>6} {round(g['VERB']):>6} {'':>5} {'':>5} {'':>5} {'':>5} {gr_str}")

    m_msv  = sum(sum(msv[c][k] for k in ("COG","EMO","PER","DES")) for c in rt["male_chars"])
    m_verb = sum(verbs[c] for c in rt["male_chars"])
    f_msv  = sum(sum(msv[c][k] for k in ("COG","EMO","PER","DES")) for c in rt["female_chars"])
    f_verb = sum(verbs[c] for c in rt["female_chars"])
    m_r = m_msv/(m_verb-m_msv) if m_verb > m_msv > 0 else None
    f_r = f_msv/(f_verb-f_msv) if f_verb > f_msv > 0 else None
    gap = (f_r - m_r) if (m_r and f_r) else None
    fs  = f_verb/(m_verb+f_verb) if (m_verb+f_verb) > 0 else None

    out(f"\n  Gender summary:")
    out(f"    Male ratio:    {m_r:.4f}" if m_r else "    Male ratio:    n/a")
    out(f"    Female ratio:  {f_r:.4f}" if f_r else "    Female ratio:  n/a")
    out(f"    Gap (F - M):   {gap:+.4f}" if gap else "    Gap (F - M):   n/a")
    out(f"    Female share:  {fs:.3f}" if fs else "    Female share:  n/a")

def export_csvs(all_series_results, msv_path="msv_results.csv", tier_path="attribution_stats.csv"):
    msv_rows, tier_rows = [], []

    for series_name, num_books, msv, verbs, tiers, rt in all_series_results:
        for group, chars in [("Male", rt["male_chars"]), ("Female", rt["female_chars"])]:
            for c in chars:
                cog,emo,per,des = (msv[c][k] for k in ("COG","EMO","PER","DES"))
                mv  = cog+emo+per+des
                vt  = verbs[c]
                ratio = round(mv/(vt-mv), 4) if vt > mv > 0 else None
                msv_rows.append({
                    "series":          series_name,
                    "books":           num_books,
                    "gender_group":    group,
                    "character":       c,
                    "COG":             round(cog, 2),
                    "EMO":             round(emo, 2),
                    "PER":             round(per, 2),
                    "DES":             round(des, 2),
                    "MSV_total":       round(mv, 2),
                    "VERB_total":      round(vt, 2),
                    "MSV_ratio":       ratio if ratio is not None else "n/a",
                    "below_threshold": vt < MIN_VERBS,
                })
                tier_rows.append({
                    "series":       series_name,
                    "gender_group": group,
                    "character":    c,
                    "T1":  tiers[c]["T1"],
                    "T2":  tiers[c]["T2"],
                    "T3a": tiers[c]["T3a"],
                    "T3b": tiers[c]["T3b"],
                })

    for path, rows in [(msv_path, msv_rows), (tier_path, tier_rows)]:
        if not rows: continue
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader(); w.writerows(rows)
        print(f"  -> {path}")

def main():
    global MIN_VERBS

    parser = argparse.ArgumentParser(
        description="MSV Attribution Pipeline — All 10 Series"
    )
    parser.add_argument("epubs",       nargs="+", help="Epub files (any mix of series)")
    parser.add_argument("--model",     default="en_core_web_lg")
    parser.add_argument("--min-verbs", type=int, default=30)
    parser.add_argument("--msv-out",   default="msv_results.csv")
    parser.add_argument("--tier-out",  default="attribution_stats.csv")
    args = parser.parse_args()
    MIN_VERBS = args.min_verbs

    # Group epubs by series
    series_books = defaultdict(list)
    for path in args.epubs:
        s = series_from_path(path)
        if s not in SERIES_CONFIGS:
            print(f"  WARNING: unknown series '{s}' for {path} -- skipping")
            continue
        series_books[s].append(path)

    if not series_books:
        sys.exit("No recognised epub files. Check filenames match series keys.")

    print(f"Loading spaCy model '{args.model}' ...", flush=True)
    nlp = spacy.load(args.model, disable=["ner"])
    print("Loading FastCoref model ...", flush=True)
    coref_model = FCoref(device='cpu')
    print(f"Ready. Processing {len(args.epubs)} books across {len(series_books)} series ...\n", flush=True)

    all_series_results = []
    log_file = open("msv_results_full.txt", "w", encoding="utf-8")
    print("Results also writing to: msv_results_full.txt", flush=True)

    for series_name, paths in series_books.items():
        rt = SERIES_RUNTIME[series_name]
        print(f"\n--- {series_name} ({len(paths)} books) ---", flush=True)
        book_results = []
        for i, path in enumerate(paths, 1):
            label = f"Book {i} ({Path(path).stem})"
            bm, bv, bt = analyse_book(path, nlp, coref_model, rt, label)
            book_results.append((bm, bv, bt))

        msv, verbs, tiers = aggregate(book_results, rt["all_chars"])
        print_series(series_name, len(paths), msv, verbs, tiers, rt, log_file=log_file)
        all_series_results.append((series_name, len(paths), msv, verbs, tiers, rt))

    log_file.close()
    print("\n\nWriting output CSVs ...")
    export_csvs(all_series_results, args.msv_out, args.tier_out)
    print("Done.")


if __name__ == "__main__":
    main()