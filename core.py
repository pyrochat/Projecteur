#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Projecteur ACTR — (C) 2026 ACTR et Pierre-Yves Rochat — Licence GNU GPL v3 (voir LICENSE).

core.py — moteur partage du Projecteur ACTR.

Regroupe :
  - la lecture de ACTR.pptm (parsing des slides) ;
  - le regroupement des slides en chants (pages liees par suffixe A/B/...) ;
  - le rendu parametrique des pages (Pillow) ;
  - la generation complete (ex-moulinette) : pages PNG + index.json + listes.

Utilise par projecteur.py (modes Projection et Parametres). Plus de
moulinette.py autonome : tout passe par ce module.
"""

import json
import re
import zipfile
from collections import OrderedDict
from pathlib import Path
from xml.etree import ElementTree as ET

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

CODE_RE = re.compile(r"^([RHEN])\s?(\d{1,4})([A-Z]?)$")
NUM_RE = re.compile(r"^(\d{1,3})\s*[.)]\s*(.*)$")  # "1. ..." numero de verset

HERE = Path(__file__).resolve().parent

# Valeurs par defaut = vraies couleurs ACTR resolues depuis le theme/masque :
# fond noir (tx1=windowText), titre+refrain verts (#A3B68D), versets blancs.
DEFAULT_STYLE = {
    "largeur": 1440,
    "hauteur": 1080,
    "fond": "#000000",
    "couleur_titre": "#A3B68D",
    "couleur_code": "#FFFFFF",
    "couleur_verset": "#FFFFFF",
    "couleur_refrain": "#A3B68D",
    "police": "arial.ttf",
    "police_grasse": "arialbd.ttf",
    "police_titre": "arialbd.ttf",
    "titre_gras": True,
    "corps_gras": False,
    "marge_x": 80,
    "marge_haut": 24,
    "marge_bas": 50,
    "taille_titre": 64,
    "taille_corps_max": 80,
    "taille_corps_min": 22,
    "interligne": 1.16,
    "espace_paragraphe": 0.4,
    "retrait_suspendu": 64,
    "retrait_tab": 72,
    "retrait_refrain": 0,
    "brace_gutter": 120,
    "alignement_vertical": "centre",
    "coupure_ligne": False,
    "afficher_code": True,
    "afficher_titre": True,
    "refrain_hex": ["A3B68D"],
}


# --------------------------------------------------------------------------- #
#  Style
# --------------------------------------------------------------------------- #
def load_style(path):
    s = dict(DEFAULT_STYLE)
    p = Path(path)
    if p.exists():
        try:
            s.update(json.loads(p.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            pass
    # nettoie les anciennes cles non reconnues silencieusement conservees
    return s


def save_style(path, style):
    Path(path).write_text(
        json.dumps(style, ensure_ascii=False, indent=1), encoding="utf-8")


def hex2rgb(h):
    h = str(h).lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


# --------------------------------------------------------------------------- #
#  Lecture du .pptm
# --------------------------------------------------------------------------- #
def slides_in_order(zf):
    pres = ET.fromstring(zf.read("ppt/presentation.xml"))
    rels = ET.fromstring(zf.read("ppt/_rels/presentation.xml.rels"))
    rid2target = {rel.get("Id"): rel.get("Target") for rel in rels}
    order = []
    for sld in pres.iter(f"{{{P}}}sldId"):
        tgt = rid2target.get(sld.get(f"{{{R}}}id"))
        if tgt:
            order.append("ppt/" + tgt.lstrip("/").replace("../", ""))
    return order


def _run_color(run):
    for clr in run.iter(f"{{{A}}}srgbClr"):
        return clr.get("val", "").upper()
    return None


def _paragraph_lines(sp):
    """(texte_brut, couleur) par ligne ; conserve les tabulations de tete."""
    lines = []
    for para in sp.iter(f"{{{A}}}p"):
        parts, color = [], None
        for node in para.iter():
            tag = node.tag.split("}")[-1]
            if tag == "r":
                for t in node.iter(f"{{{A}}}t"):
                    parts.append(t.text or "")
                if color is None:
                    color = _run_color(node)
            elif tag == "br":
                parts.append("\n")
        for chunk in "".join(parts).split("\n"):
            lines.append((chunk.rstrip(), color))
    return lines


def _shape_ph(sp):
    ph = sp.find(f".//{{{P}}}ph")
    if ph is None:
        return None, None
    return ph.get("type"), ph.get("idx")


def parse_slide(xml_bytes, refrain_hexes):
    """-> {title, code:(prefix,num,suffix,raw)|None, lines:[(texte, role)]}."""
    root = ET.fromstring(xml_bytes)
    title, code, body = "", None, []
    for sp in root.iter(f"{{{P}}}sp"):
        ph_type, ph_idx = _shape_ph(sp)
        lines = _paragraph_lines(sp)
        joined = " ".join(t for t, _ in lines if t.strip()).strip()
        if ph_type in ("title", "ctrTitle"):
            title = joined
            continue
        m = CODE_RE.match(joined)
        if code is None and m:
            code = (m.group(1), int(m.group(2)), m.group(3), m.group(0))
            continue
        body.append((ph_idx or "", lines))

    body.sort(key=lambda b: (b[0] is None, b[0]))
    out = []
    for _, lines in body:
        for text, color in lines:
            role = "refrain" if (color in refrain_hexes) else "verset"
            out.append((text, role))
    return {"title": title, "code": code, "lines": out}


def is_empty(sd):
    return (sd["code"] is None and not sd["title"].strip()
            and not any(t.strip() for t, _ in sd["lines"]))


def read_pptm(pptm_path, refrain_hexes):
    with zipfile.ZipFile(pptm_path) as zf:
        order = slides_in_order(zf)
        data = []
        for path in order:
            try:
                data.append(parse_slide(zf.read(path), refrain_hexes))
            except KeyError:
                continue
    return [sd for sd in data if not is_empty(sd)]


# --------------------------------------------------------------------------- #
#  Regroupement en chants
# --------------------------------------------------------------------------- #
def build_songs(slides_data):
    """key -> {prefix,num,display,title, pages:[{code, lines}]}."""
    songs = OrderedDict()
    pending, n_counter, last_title = [], 0, None

    def flush():
        nonlocal n_counter
        if not pending:
            return
        n_counter += 1
        key = f"N{n_counter}"
        songs[key] = {
            "prefix": "N", "num": n_counter, "display": key,
            "title": pending[0]["title"] or f"Nouveau {n_counter}",
            "pages": [{"code": key, "lines": s["lines"]} for s in pending],
        }
        pending.clear()

    for sd in slides_data:
        code = sd["code"]
        if code is None:
            title = sd["title"]
            if pending and title and title == last_title:
                pending.append(sd)
            else:
                flush()
                pending.append(sd)
                last_title = title
            continue
        flush()
        last_title = None
        prefix, num, suffix, raw = code
        key = f"{prefix}{num}"
        song = songs.get(key)
        if song is None:
            song = songs[key] = {
                "prefix": prefix, "num": num, "display": key,
                "title": sd["title"], "pages": [], "_sfx": [],
            }
        song["_sfx"].append(suffix or "")
        song["pages"].append({"code": raw, "lines": sd["lines"]})
        if not song["title"]:
            song["title"] = sd["title"]

    flush()
    for song in songs.values():
        sfx = song.pop("_sfx", None)
        if sfx and len(sfx) == len(song["pages"]):
            order = sorted(range(len(sfx)), key=lambda i: sfx[i] or " ")
            song["pages"] = [song["pages"][i] for i in order]
    return songs


# --------------------------------------------------------------------------- #
#  Modele "chant" decouple (source de verite = chants.json)
#
#  Un chant : {recueil, numero, titre, corps:[bloc...], sauts_page:[idx...]}
#  Un bloc  : {role: couplet|refrain|pont|libre, rep: int, lignes:[str...]}
#    - couplet : numerote automatiquement (1, 2, 3...) au rendu ;
#    - refrain : couleur + retrait constants ;
#    - rep > 1 : repetition (x2/x3) appliquee a TOUT le bloc, marquee "x n".
# --------------------------------------------------------------------------- #
REP_FULL = re.compile(r"^[\(\[]?\s*(?:x|X|×)\s*([2-9])\s*[\)\]]?$")
REP_TRAIL = re.compile(r"\s*[\(\[]?\s*(?:x|X|×)\s*([2-9])\s*[\)\]]?\s*$")
REP_TRAIL2 = re.compile(r"\s*[\(\[]?\s*([2-9])\s*(?:x|X|×)\s*[\)\]]?\s*$")


def convert_song_to_blocks(song):
    """Chant issu de build_songs (pages/lines) -> modele en blocs (au mieux)."""
    corps, sauts, cur = [], [], None

    def flush():
        nonlocal cur
        if cur is not None and cur["lignes"]:
            corps.append(cur)
        cur = None

    for pi, page in enumerate(song["pages"]):
        flush()
        if pi > 0 and (not sauts or sauts[-1] != len(corps)):
            sauts.append(len(corps))
        for text, role in page["lines"]:
            t = text.strip()
            if not t:
                flush()
                continue
            mfull = REP_FULL.match(t)
            if mfull:
                if cur is not None:
                    cur["rep"] = int(mfull.group(1))
                continue
            mnum = NUM_RE.match(t)
            body = mnum.group(2) if mnum else t
            rep = 1
            mtr = REP_TRAIL.search(body) or REP_TRAIL2.search(body)
            if mtr and body[:mtr.start()].strip():
                rep = int(mtr.group(1))
                body = body[:mtr.start()].rstrip()
            if role == "refrain":
                want = "refrain"
            elif mnum:
                want = "couplet"
            elif cur is not None and cur["role"] in ("couplet", "libre"):
                want = cur["role"]
            else:
                want = "libre"
            if cur is None or cur["role"] != want or (mnum and cur["lignes"]):
                flush()
                cur = {"role": want, "rep": 1, "lignes": []}
            if body:
                cur["lignes"].append(body)
            if rep > 1:
                cur["rep"] = rep
        flush()
    return {"recueil": song["prefix"], "numero": song["num"],
            "titre": song["title"], "corps": corps, "sauts_page": sauts}


def import_library(pptm_path, refrain_hexes):
    slides = read_pptm(pptm_path, refrain_hexes)
    songs = build_songs(slides)
    return {key: convert_song_to_blocks(s) for key, s in songs.items()}


def library_sorted(library):
    """Bibliotheque rangee par ordre alphanumerique des codes (recueil puis numero)."""
    return dict(sorted(library.items(),
                       key=lambda kv: (kv[1]["recueil"], kv[1]["numero"])))


def load_library(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save_library(path, library):
    Path(path).write_text(
        json.dumps(library_sorted(library), ensure_ascii=False, indent=1),
        encoding="utf-8")


def song_key(song):
    return f"{song['recueil']}{song['numero']}"


def number_couplets(song):
    nums, n = {}, 0
    for i, b in enumerate(song["corps"]):
        if b["role"] == "couplet":
            n += 1
            nums[i] = n
    return nums


def paginate(song):
    """-> liste de pages ; chaque page = liste de (index_global, bloc)."""
    breaks = set(song.get("sauts_page") or [])
    pages, cur = [], []
    for i, b in enumerate(song["corps"]):
        if i in breaks and cur:
            pages.append(cur)
            cur = []
        cur.append((i, b))
    if cur:
        pages.append(cur)
    return pages or [[]]


def page_codes(song, npages):
    base = song_key(song)
    if npages <= 1:
        return [base]
    return [base + chr(ord("A") + i) for i in range(npages)]


# --------------------------------------------------------------------------- #
#  Rendu (modele en blocs)
# --------------------------------------------------------------------------- #
class Renderer:
    def __init__(self, style):
        from PIL import ImageFont
        self.s = dict(DEFAULT_STYLE)
        self.s.update(style)
        s = self.s
        self.W, self.Hpx = s["largeur"], s["hauteur"]
        self.bg = hex2rgb(s["fond"])
        self.col_titre = hex2rgb(s["couleur_titre"])
        self.col_code = hex2rgb(s["couleur_code"])
        self.col_verset = hex2rgb(s["couleur_verset"])
        self.col_refrain = hex2rgb(s["couleur_refrain"])
        self._fc = {}
        self._ImageFont = ImageFont

    def font(self, size, gras=False):
        s = self.s
        path = s["police_grasse"] if gras else s["police"]
        key = (path, size)
        f = self._fc.get(key)
        if f is None:
            for cand in (path, "arial.ttf", "DejaVuSans.ttf"):
                try:
                    f = self._ImageFont.truetype(cand, size)
                    break
                except OSError:
                    continue
            if f is None:
                f = self._ImageFont.load_default()
            self._fc[key] = f
        return f

    def _wrap(self, draw, text, font, max_w):
        if not text:
            return [""]
        words, out, cur = text.split(" "), [], ""
        for w in words:
            trial = w if not cur else cur + " " + w
            if draw.textlength(trial, font=font) <= max_w or not cur:
                cur = trial
            else:
                out.append(cur)
                cur = w
        out.append(cur)
        return out

    def _block_x_col(self, role, left):
        s = self.s
        if role == "refrain":
            return left + s["retrait_refrain"]
        if role in ("couplet", "suite"):   # 'suite' = continuation non numerotee
            return left + s["retrait_suspendu"]
        return left

    def _build_items(self, draw, page, nums, font, left, right):
        """Pour une page : liste d'items {x, rmax, col, num, rows[], rep, role}."""
        wrap = self.s.get("coupure_ligne", False)
        gut = self.s.get("brace_gutter", 120)
        items = []
        for gi, b in page:
            role = b["role"]
            rep = b.get("rep", 1)
            x = self._block_x_col(role, left)
            rmax = right - (gut if rep > 1 else 0)   # place reservee pour l'accolade
            col = self.col_refrain if role == "refrain" else self.col_verset
            num = f"{nums.get(gi)}." if (role == "couplet" and gi in nums) else None
            rows = []
            for ligne in b["lignes"]:
                rows += self._wrap(draw, ligne, font, rmax - x) if wrap else [ligne]
            items.append({"x": x, "rmax": rmax, "col": col, "num": num,
                          "rows": rows, "rep": rep, "role": role})
        return items

    def _items_height(self, items, lh, gap):
        h = 0.0
        for i, it in enumerate(items):
            if i > 0 and it["role"] != "suite":   # une 'suite' est collee au bloc precedent
                h += gap
            h += len(it["rows"]) * lh
        return h

    def _page_metrics(self, draw, page, nums, size, left, right):
        """(hauteur_totale, debordement_largeur) d'une page a cette taille."""
        font = self.font(size, self.s["corps_gras"])
        lh = size * self.s["interligne"]
        gap = size * self.s["espace_paragraphe"]
        items = self._build_items(draw, page, nums, font, left, right)
        total = self._items_height(items, lh, gap)
        overflow = False
        if not self.s.get("coupure_ligne", False):
            for it in items:
                for seg in it["rows"]:
                    if it["x"] + draw.textlength(seg, font=font) > it["rmax"]:
                        overflow = True
                        break
        return total, overflow

    def _draw_brace(self, draw, right, y0, y1, n, color, size):
        """Accolade droite embrassant les lignes repetees + '× n'."""
        g = self.s.get("brace_gutter", 120)
        xb = right - g + 24
        top, bot = y0 + 4, y1 - 4
        mid = (top + bot) / 2
        w = max(2, int(size / 26))
        draw.line([(xb, top), (xb, bot)], fill=color, width=w)        # barre
        draw.line([(xb, top), (xb - 9, top)], fill=color, width=w)    # serif haut
        draw.line([(xb, bot), (xb - 9, bot)], fill=color, width=w)    # serif bas
        draw.line([(xb, mid), (xb + 10, mid)], fill=color, width=w)   # pointe
        lf = self.font(max(20, int(size * 0.82)), self.s["corps_gras"])
        draw.text((xb + 17, mid), f"× {n}", font=lf, fill=color, anchor="lm")

    def _fit_page(self, draw, page, nums, left, right, max_h):
        s = self.s
        for size in range(s["taille_corps_max"], s["taille_corps_min"] - 1, -2):
            total, overflow = self._page_metrics(draw, page, nums, size, left, right)
            if total <= max_h and not overflow:
                return size
        return s["taille_corps_min"]

    def _title_size(self, draw, song, codes):
        s = self.s
        if not (s["afficher_titre"] and song["titre"]):
            return s["taille_titre"]
        gap = 36
        avail = self.W - 2 * s["marge_x"]
        codes = codes if s["afficher_code"] else [""]
        size = s["taille_titre"]
        while size > 26:
            f = self.font(size, s["titre_gras"])
            code_w = max((draw.textlength(c, font=f) for c in codes), default=0)
            if draw.textlength(song["titre"], font=f) <= avail - code_w - gap:
                break
            size -= 2
        return size

    def _geometry(self, draw, song, codes):
        s = self.s
        left = s["marge_x"]
        right = self.W - s["marge_x"]
        tsize = self._title_size(draw, song, codes)
        title_h = (tsize * 1.35) if (s["afficher_titre"] and song["titre"]) else 0
        body_top = s["marge_haut"] + title_h + 12
        body_bottom = self.Hpx - s["marge_bas"]
        return left, right, body_top, body_bottom, tsize

    def fit_song(self, song):
        from PIL import Image, ImageDraw
        draw = ImageDraw.Draw(Image.new("RGB", (4, 4)))
        nums = number_couplets(song)
        pages = paginate(song)
        codes = page_codes(song, len(pages))
        left, right, bt, bb, _ = self._geometry(draw, song, codes)
        return min(self._fit_page(draw, pg, nums, left, right, bb - bt)
                   for pg in pages)

    def render(self, song, page_index, size=None):
        from PIL import Image, ImageDraw
        s = self.s
        img = Image.new("RGB", (self.W, self.Hpx), self.bg)
        draw = ImageDraw.Draw(img)
        nums = number_couplets(song)
        pages = paginate(song)
        codes = page_codes(song, len(pages))
        page = pages[page_index]
        left, right, body_top, body_bottom, tsize = self._geometry(draw, song, codes)

        tf = self.font(tsize, s["titre_gras"])
        if s["afficher_code"]:
            draw.text((right, s["marge_haut"]), codes[page_index], font=tf,
                      fill=self.col_code, anchor="ra")
        if s["afficher_titre"] and song["titre"]:
            draw.text((left, s["marge_haut"]), song["titre"], font=tf,
                      fill=self.col_titre, anchor="la")

        if size is None:
            size = self.fit_song(song)
        font = self.font(size, s["corps_gras"])
        lh = size * s["interligne"]
        gap = size * s["espace_paragraphe"]
        items = self._build_items(draw, page, nums, font, left, right)
        total = self._items_height(items, lh, gap)
        if s["alignement_vertical"] == "haut":
            y = body_top
        else:
            y = body_top + max(0, (body_bottom - body_top - total) / 2)

        for i, it in enumerate(items):
            if i > 0 and it["role"] != "suite":   # 'suite' collee au bloc precedent
                y += gap
            y0 = y
            for j, seg in enumerate(it["rows"]):
                if j == 0 and it["num"]:
                    draw.text((left, y), it["num"], font=font,
                              fill=self.col_verset, anchor="la")
                draw.text((it["x"], y), seg, font=font, fill=it["col"], anchor="la")
                y += lh
            if it["rep"] > 1 and it["rows"]:
                self._draw_brace(draw, right, y0, y, it["rep"], it["col"], size)
        return img


# --------------------------------------------------------------------------- #
#  Generation complete : rend toute la bibliotheque -> PNG + index.json
# --------------------------------------------------------------------------- #
def render_all(library, style, out_dir, progress=None):
    out = Path(out_dir)
    pages_dir = out / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    for old in pages_dir.glob("*.png"):
        old.unlink()

    renderer = Renderer(style)
    index = {"style": {k: style[k] for k in ("largeur", "hauteur")}, "songs": {}}
    library = library_sorted(library)
    total = len(library)
    for n, (key, song) in enumerate(library.items(), 1):
        size = renderer.fit_song(song)
        npages = len(paginate(song))
        codes = page_codes(song, npages)
        files = []
        for i in range(npages):
            fname = f"{key}_{i + 1}.png"
            renderer.render(song, i, size=size).save(pages_dir / fname)
            files.append(fname)
        index["songs"][key] = {
            "prefix": song["recueil"], "num": song["numero"],
            "display": key, "title": song["titre"],
            "codes": codes, "pages": files,
        }
        if progress:
            progress(n, total, key)

    (out / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    news = [f"{k}\t{v['title']}" for k, v in index["songs"].items()
            if v["prefix"] == "N"]
    (out / "nouveaux.txt").write_text(
        "Ajouts sans numero de recueil (taper N + numero) :\n\n"
        + "\n".join(news) + "\n", encoding="utf-8")
    man = [f"{v['display']:<7} {len(v['pages'])}p  {v['title']}"
           for v in index["songs"].values()]
    (out / "manifest.txt").write_text("\n".join(man) + "\n", encoding="utf-8")
    return library, index


# --------------------------------------------------------------------------- #
#  Export PDF (un chant ou toute la bibliotheque, ordre alphanumerique)
# --------------------------------------------------------------------------- #
def export_pdf(library, style, out_path, keys=None, progress=None):
    """Rend les chants en un PDF multipage. Signets par chant si pypdf dispo.
    Retourne (nb_pages, signets_ajoutes:bool)."""
    renderer = Renderer(style)
    lib = library_sorted(library)
    if keys is not None:
        lib = {k: lib[k] for k in keys if k in lib}

    images, bookmarks = [], []
    total = len(lib)
    for n, (key, song) in enumerate(lib.items(), 1):
        size = renderer.fit_song(song)
        bookmarks.append((f"{key} — {song['titre']}", len(images)))
        for i in range(len(paginate(song))):
            images.append(renderer.render(song, i, size=size).convert("RGB"))
        if progress:
            progress(n, total, key)
    if not images:
        return 0, False

    out_path = str(out_path)
    images[0].save(out_path, save_all=True, append_images=images[1:],
                   format="PDF", resolution=96.0)

    bookmarked = False
    try:
        from pypdf import PdfReader, PdfWriter
        reader = PdfReader(out_path)
        writer = PdfWriter()
        writer.append(reader)
        for title, pidx in bookmarks:
            writer.add_outline_item(title, pidx)
        with open(out_path, "wb") as f:
            writer.write(f)
        bookmarked = True
    except Exception:  # noqa  (pypdf absent ou erreur : PDF reste valide sans signets)
        pass
    return len(images), bookmarked
