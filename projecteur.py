#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Projecteur ACTR — (C) 2026 ACTR et Pierre-Yves Rochat — Licence GNU GPL v3 (voir LICENSE).

Projecteur ACTR — affichage instantane des chants + atelier de mise en page.

Deux modes :
  - PROJECTION : saisie au clavier, affichage instantane sur le 2e ecran ;
  - PARAMETRES : reglage du rendu (couleurs, polices, retraits...) avec apercu
    en direct, rendu d'un chant ou regeneration complete.

Le moteur (lecture .pptm + rendu) est dans core.py. Plus de moulinette.py :
la regeneration complete se lance depuis le mode Parametres (ou --render-all).

Grammaire de saisie (prefixe par defaut selon le seuil 500) :
  7 Entree / 40 Entree -> R7 / R40      154 -> R154      524 -> E524
  H 33 Entree -> H33    N 12 Entree -> N12    R154/E524 toleres
  33H -> H33 (suffixe-lettre pour 1-2 chiffres ; pour 3 chiffres : H156)

CLI :
  python projecteur.py                # interface (2 modes)
  python projecteur.py --render-all   # regeneration complete sans interface
  python projecteur.py --selftest     # test de la grammaire
"""

import argparse
import json
import sys
import unicodedata
from pathlib import Path

import core

HERE = Path(__file__).resolve().parent
PREFIXES = ("R", "H", "E", "N")
SEUIL_E = 500
APP_VERSION = "1.0"

HELP_HTML = f"""
<h2>Projecteur ACTR <small>— version {APP_VERSION}</small></h2>
<p><i>Projection des paroles de chants — Église ACTR.</i><br>
© 2026 <b>ACTR</b> &amp; <b>Pierre-Yves Rochat</b> — Licence <b>GNU GPL</b> (v3).</p>
<hr>

<h3>Les quatre modes</h3>
<ul>
<li><b>Projection</b> (F3) — afficher un chant sur le 2ᵉ écran.</li>
<li><b>Paramètres</b> — apparence, régénération, import, <b>export PDF de tout</b>.</li>
<li><b>Édition</b> (F4) — modifier les chants (en blocs).</li>
<li><b>Aide</b> (F1) — cette page.</li>
</ul>

<h3>Projection — retrouver un chant</h3>
<p><b>Par numéro (pavé numérique)</b> :</p>
<ul>
<li>chiffres → <b>R</b> si &lt; 500, <b>E</b> si ≥ 500 (ex. <code>154</code>→R154, <code>524</code>→E524) ;</li>
<li><code>/</code> puis le numéro → recueil <b>H</b> ;</li>
<li><code>*</code> puis <b>une lettre</b> puis le numéro → tout recueil
    (<code>*N12</code>→N12, <code>*J123</code>→J123) ;</li>
<li><b>Entrée</b> valide ; à 3 chiffres, c'est automatique.</li>
</ul>
<p><b>Par mots (clavier)</b> : tapez quelques mots du <b>titre ou des paroles</b>
→ liste de résultats → <b>↑/↓</b> puis <b>Entrée</b>.</p>
<p><b>Touches</b> :
<b>← / →</b> chant précédent / suivant ·
<b>Espace</b> page suivante · <b>↑ / ↓</b> pages ·
<b>−</b> écran noir · <b>+</b> réafficher · <b>. / Suppr</b> effacer ·
<b>Échap</b> noir · <b>F2</b> changer d'écran.<br>
<i>NumLock désactivé par erreur ? Le pavé saisit quand même les chiffres.</i></p>

<h3>Éditer un chant (F4)</h3>
<ul>
<li>Choisir le chant ; modifier <b>titre / recueil / numéro</b> et les <b>blocs</b>
    (couplet, refrain, pont, libre, <b>suite</b>). Les couplets sont numérotés
    automatiquement ; une <b>suite</b> continue un couplet (même retrait, sans
    numéro, collée au précédent).</li>
<li>Par bloc : type, <b>× n</b> (répétition, marquée d'une <b>accolade</b> à droite),
    <b>saut de page</b>, <b>✂</b> scinder au curseur, <b>↑ ↓</b> déplacer, <b>🗑</b> supprimer.</li>
<li>Répéter une partie d'un couplet : <b>✂</b> isoler les lignes, passer ce sous-bloc
    en <b>suite</b> avec <b>× 2</b> → l'accolade ne couvre que ces lignes.</li>
<li><b>Renommer</b> = changer recueil/numéro puis <b>Enregistrer</b>.
    <b>Dupliquer</b> = copie sous un nouveau code (l'original reste).</li>
<li><b>Enregistrer le chant</b> (→ chants.json) ·
    <b>Rendre ce chant</b> (met à jour la projection).</li>
</ul>

<h3>Exporter en PDF</h3>
<ul>
<li><b>Un chant</b> : mode <b>Édition</b> → bouton <b>« Exporter (PDF) »</b>.</li>
<li><b>Tous les chants</b> : mode <b>Paramètres</b> → bouton
    <b>« Exporter tout (PDF) »</b> (un signet par chant).</li>
</ul>

<hr>
<p><small>© 2026 ACTR &amp; Pierre-Yves Rochat. Logiciel libre distribué sous licence
GNU General Public License (GPL v3). Fourni sans aucune garantie.
Source de vérité : <code>chants.json</code> ; <code>ACTR.pptm</code> ne sert qu'à l'import.</small></p>
"""


# --------------------------------------------------------------------------- #
#  Logique de saisie (pure, testable sans Qt)
# --------------------------------------------------------------------------- #
class Resolver:
    def __init__(self):
        self.digits = ""
        self.prefix = None
        self.await_prefix = False  # apres '*' : on attend une lettre de recueil

    def reset(self):
        self.digits = ""
        self.prefix = None
        self.await_prefix = False

    def start_escape(self):
        """'*' : echappement, la prochaine lettre devient le recueil."""
        self.reset()
        self.await_prefix = True
        return ("preview", None)

    def _default_prefix(self):
        if self.prefix:
            return self.prefix
        if self.digits and int(self.digits) >= SEUIL_E:
            return "E"
        return "R"

    def current_key(self):
        if not self.digits:
            return None
        return f"{self._default_prefix()}{int(self.digits)}"

    def feed(self, ch):
        if not ch:
            return ("noop", None)
        if self.await_prefix:
            if ch.isalpha():
                self.prefix = ch.upper()
                self.await_prefix = False
                return ("preview", None)
            self.await_prefix = False  # caractere inattendu : on annule l'echappement
        if ch.isdigit():
            if len(self.digits) >= 3:
                self.reset()
            self.digits += ch
            if len(self.digits) == 3:
                key = self.current_key()
                self.reset()
                return ("commit", key)
            return ("preview", self.current_key())
        up = ch.upper()
        if up in PREFIXES:
            if not self.digits:
                self.prefix = up
                return ("preview", None)
            self.prefix = up
            key = self.current_key()
            self.reset()
            return ("commit", key)
        return ("noop", None)

    def enter(self):
        if not self.digits:
            return ("noop", None)
        key = self.current_key()
        self.reset()
        return ("commit", key)

    def backspace(self):
        if self.digits:
            self.digits = self.digits[:-1]
        elif self.prefix:
            self.prefix = None
        return ("preview", self.current_key())

    def escape(self):
        self.reset()
        return ("blackout", None)


def run_selftest():
    def play(seq):
        r, last = Resolver(), None
        for ch in seq:
            if ch == "\n":
                last = r.enter()
            elif ch == "*":
                last = r.start_escape()
            else:
                last = r.feed(ch)
        return last
    cases = {
        "7\n": ("commit", "R7"), "40\n": ("commit", "R40"),
        "154": ("commit", "R154"), "524": ("commit", "E524"),
        "H33\n": ("commit", "H33"), "33H": ("commit", "H33"),
        "H156": ("commit", "H156"), "504": ("commit", "E504"),
        "*N12\n": ("commit", "N12"),       # echappement -> N
        "*J123": ("commit", "J123"),       # autre recueil, 3 chiffres -> auto
        "*A4\n": ("commit", "A4"),         # autre recueil, Entree
    }
    ok = True
    for seq, exp in cases.items():
        got = play(seq)
        ok = ok and got == exp
        print(f"  {'OK ' if got == exp else 'XX '} {seq!r:10} -> {got}")
    print("Selftest:", "REUSSI" if ok else "ECHEC")
    return ok


# --------------------------------------------------------------------------- #
#  Recherche plein-texte (pure, testable sans Qt)
# --------------------------------------------------------------------------- #
def normalize(s):
    """minuscules, sans accents ni ligatures, ponctuation -> espaces."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = s.replace("œ", "oe").replace("æ", "ae")
    s = "".join(c if c.isalnum() else " " for c in s)
    return " ".join(s.split())


class SearchIndex:
    """Texte normalise par chant + scan lineaire classe. 667 chants -> instantane."""

    def __init__(self, library):
        self.rebuild(library)

    def rebuild(self, library):
        self.docs = []
        for key, s in library.items():
            raw = [ln.strip() for b in s["corps"] for ln in b["lignes"]
                   if ln.strip()]
            lines = [(t, normalize(t)) for t in raw]  # (brut, normalise)
            tnorm = normalize(s["titre"])
            full = normalize(s["titre"] + " " + " ".join(raw))
            self.docs.append((key, s["titre"], tnorm, full, lines))

    def search(self, query, limit=20):
        qn = normalize(query)
        if not qn:
            return []
        words = qn.split()
        res = []
        for key, title, tnorm, full, lines in self.docs:
            if not all(w in full for w in words):
                continue
            score = 0
            for w in words:
                if w in tnorm:
                    score += 100 + (25 if tnorm.startswith(w) else 0)
                else:
                    score += 10
            if qn in tnorm:
                score += 120
            elif qn in full:
                score += 30
            res.append((score, key, title, self._snippet(lines, words, tnorm)))
        res.sort(key=lambda x: (-x[0], x[1]))
        return res[:limit]

    @staticmethod
    def _snippet(lines, words, tnorm):
        if all(w in tnorm for w in words):  # tout est dans le titre
            return ""
        best, bestc = None, 0
        for raw, n in lines:
            c = sum(1 for w in words if w in n)
            if c > bestc:
                best, bestc = raw, c
        return best[:72] if best else ""


# --------------------------------------------------------------------------- #
#  Liste des parametres editables (mode Parametres)
# --------------------------------------------------------------------------- #
PARAMS = [
    ("section", "Couleurs"),
    ("fond", "Fond", "color"),
    ("couleur_titre", "Titre", "color"),
    ("couleur_code", "Code (numero)", "color"),
    ("couleur_verset", "Versets", "color"),
    ("couleur_refrain", "Refrain", "color"),
    ("section", "Polices et tailles"),
    ("police", "Police corps", "text"),
    ("police_grasse", "Police grasse", "text"),
    ("titre_gras", "Titre en gras", "bool"),
    ("corps_gras", "Corps en gras", "bool"),
    ("taille_titre", "Taille titre/code", "int"),
    ("taille_corps_max", "Taille corps max", "int"),
    ("taille_corps_min", "Taille corps min", "int"),
    ("interligne", "Interligne", "float"),
    ("espace_paragraphe", "Espace paragraphe", "float"),
    ("section", "Mise en page"),
    ("marge_x", "Marge gauche/droite", "int"),
    ("marge_haut", "Marge haut", "int"),
    ("marge_bas", "Marge bas", "int"),
    ("retrait_suspendu", "Retrait suspendu (debordement)", "int"),
    ("retrait_tab", "Retrait par tabulation", "int"),
    ("retrait_refrain", "Retrait du refrain", "int"),
    ("alignement_vertical", "Alignement vertical", "choice", ["centre", "haut"]),
    ("coupure_ligne", "Coupure de ligne autorisee", "bool"),
    ("afficher_titre", "Afficher le titre", "bool"),
    ("afficher_code", "Afficher le code", "bool"),
    ("section", "Image"),
    ("largeur", "Largeur (px)", "int"),
    ("hauteur", "Hauteur (px)", "int"),
]


# --------------------------------------------------------------------------- #
#  Interface Qt
# --------------------------------------------------------------------------- #
def build_app(build_dir, pptm_path, style_path, library_path):
    from PySide6 import QtCore, QtGui, QtWidgets

    style = core.load_style(style_path)
    refrain = set(h.upper() for h in style.get("refrain_hex", ["A3B68D"]))

    # bibliotheque = source de verite (chants.json). Import depuis pptm si absente.
    library = {}
    if Path(library_path).exists():
        library = core.load_library(library_path)
    elif Path(pptm_path).exists():
        print("chants.json absent — import depuis le .pptm…")
        library = core.import_library(pptm_path, refrain)
        core.save_library(library_path, library)
    songs_src = library  # modele en blocs

    search_index = SearchIndex(songs_src)

    # index rendu (pour la projection)
    state = {"songs": {}, "index_ok": False}
    if (build_dir / "index.json").exists():
        state["songs"] = json.loads(
            (build_dir / "index.json").read_text(encoding="utf-8"))["songs"]
        state["index_ok"] = True
    pages_dir = build_dir / "pages"
    pixcache = {}

    def pixmap(fname):
        pm = pixcache.get(fname)
        if pm is None:
            pm = QtGui.QPixmap(str(pages_dir / fname))
            pixcache[fname] = pm
        return pm

    def pil_to_pixmap(img):
        img = img.convert("RGBA")
        qimg = QtGui.QImage(img.tobytes("raw", "RGBA"), img.width, img.height,
                            QtGui.QImage.Format_RGBA8888)
        return QtGui.QPixmap.fromImage(qimg.copy())

    # ----- cadre d'apercu verrouille au ratio du projecteur -----
    class AspectFrame(QtWidgets.QWidget):
        def __init__(self, ratio=4 / 3):
            super().__init__()
            self.ratio = ratio
            self._src = None
            self.label = QtWidgets.QLabel(self)
            self.label.setAlignment(QtCore.Qt.AlignCenter)
            self.label.setStyleSheet("background:#000;border:1px solid #556;")

        def set_ratio(self, r):
            if r and abs(r - self.ratio) > 1e-6:
                self.ratio = r
            self._layout()
            self._update()

        def setSourcePixmap(self, pm):
            self._src = pm
            if pm is None:
                self.label.clear()
            else:
                self._update()

        def pixmap(self):
            return self.label.pixmap()

        def resizeEvent(self, e):
            self._layout()
            self._update()

        def _layout(self):
            W, H = self.width(), self.height()
            if W <= 0 or H <= 0:
                return
            if W / H > self.ratio:
                h = H; w = int(h * self.ratio)
            else:
                w = W; h = int(w / self.ratio)
            self.label.setGeometry((W - w) // 2, (H - h) // 2, w, h)

        def _update(self):
            if self._src and self.label.width() > 0:
                self.label.setPixmap(self._src.scaled(
                    self.label.size(), QtCore.Qt.KeepAspectRatio,
                    QtCore.Qt.SmoothTransformation))

    # ----- fenetre de projection (2e ecran) -----
    class Projection(QtWidgets.QWidget):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("ACTR — Projection")
            self.setStyleSheet("background:#000;")
            self.label = QtWidgets.QLabel(self)
            self.label.setAlignment(QtCore.Qt.AlignCenter)
            self.label.setStyleSheet("background:#000;")
            lay = QtWidgets.QVBoxLayout(self)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(self.label)
            self._pm = None

        def show_pixmap(self, pm):
            self._pm = pm
            self._rescale()

        def blackout(self):
            self._pm = None
            self.label.clear()

        def _rescale(self):
            if self._pm:
                self.label.setPixmap(self._pm.scaled(
                    self.label.size(), QtCore.Qt.KeepAspectRatio,
                    QtCore.Qt.SmoothTransformation))

        def resizeEvent(self, e):
            self._rescale()

    # ----- mode PROJECTION (panneau de controle) -----
    class ProjectionPanel(QtWidgets.QWidget):
        def __init__(self, projection, search_index):
            super().__init__()
            self.projection = projection
            self.search_index = search_index
            self.resolver = Resolver()
            self.query = ""
            self.song = None
            self.cur_key = None
            self.page = 0
            self.last_shown = None  # (cur_key, page) pour la touche +
            self.setStyleSheet("background:#10141c;color:#e6e6e6;")
            self.saisie = QtWidgets.QLabel("_")
            self.saisie.setStyleSheet("font-size:54px;font-weight:bold;color:#9cc;")
            self.saisie.setAlignment(QtCore.Qt.AlignCenter)
            self.info = QtWidgets.QLabel()
            self.info.setStyleSheet("font-size:19px;color:#aab;")
            self.info.setAlignment(QtCore.Qt.AlignCenter)
            self.info.setWordWrap(True)
            # miroir : toujours identique au projecteur (mis a jour a la validation)
            self.mirror = AspectFrame(style["largeur"] / style["hauteur"])
            self.mirror.setMinimumHeight(240)
            self.results = QtWidgets.QListWidget()
            self.results.setStyleSheet(
                "background:#0b0e15;color:#dde;font-size:16px;"
                "QListWidget::item:selected{background:#2a3550;}")
            self.results.itemClicked.connect(
                lambda it: self.project_key(it.data(QtCore.Qt.UserRole)))
            self.results.currentRowChanged.connect(self._preview_selected)
            self.results.hide()
            self.etat = QtWidgets.QLabel("")
            self.etat.setStyleSheet("font-size:12px;color:#667;")
            self.etat.setAlignment(QtCore.Qt.AlignCenter)
            lay = QtWidgets.QVBoxLayout(self)
            lay.addWidget(self.saisie)
            lay.addWidget(self.results)
            lay.addWidget(self.mirror, 1)
            lay.addWidget(self.info)
            lay.addWidget(self.etat)
            self.refresh()

        def reload_index(self):
            if (build_dir / "index.json").exists():
                state["songs"] = json.loads(
                    (build_dir / "index.json").read_text(encoding="utf-8"))["songs"]
                state["index_ok"] = True
            pixcache.clear()

        # --- affichage ---
        def refresh(self):
            songs = state["songs"]
            r = self.resolver
            if self.query:
                self.saisie.setText(self.query + "▏")
            elif r.await_prefix:
                self.saisie.setText("✲")
            else:
                self.saisie.setText((r.prefix or "") + r.digits or "_")
            if self.song:
                pass  # info gere par show_page
            elif r.await_prefix:
                self.info.setText("✲ tapez la lettre du recueil (ex. N, J…)")
            elif self.query:
                self.info.setText(f"Recherche : {self.results.count()} resultat(s)")
            elif self.resolver.current_key():
                k = self.resolver.current_key()
                if k in songs:
                    s = songs[k]
                    self.info.setText(f"▸ {s['display']} — {s['title']} "
                                      f"— Entrée pour projeter")
                else:
                    self.info.setText(f"{k} — introuvable")
            else:
                self.info.setText("Numero (pave) · *lettre (autre recueil) · "
                                  "mots (recherche) · ←/→ chant · Espace pages")
            scr = QtWidgets.QApplication.screens()
            w = self.projection.screen().name() if self.projection.screen() else "?"
            self.etat.setText(f"Projection: {w} | {len(scr)} ecran(s) | "
                              + ("index OK" if state["index_ok"]
                                 else "AUCUN rendu — Parametres > Tout regenerer"))

        # --- recherche ---
        def set_query(self, q):
            self.resolver.reset()
            self.query = q
            self.results.clear()
            if q:
                for sc, key, title, snip in self.search_index.search(q):
                    label = f"{key:5}  {title}"
                    if snip:
                        label += f"      « {snip} »"
                    it = QtWidgets.QListWidgetItem(label)
                    it.setData(QtCore.Qt.UserRole, key)
                    self.results.addItem(it)
                if self.results.count():
                    self.results.setCurrentRow(0)
                self.results.show()
            else:
                self.results.hide()
            self.refresh()

        def clear_query(self):
            if self.query:
                self.query = ""
                self.results.clear()
                self.results.hide()

        def _preview_selected(self, row):
            if row < 0:
                return
            key = self.results.item(row).data(QtCore.Qt.UserRole)
            s = state["songs"].get(key)
            if s:
                # le mur ne change qu'a la validation (Entree) ; ici juste l'info
                self.info.setText(f"▸ {s['display']} — {s['title']} "
                                  f"— Entrée pour projeter")

        # --- projection ---
        def project_key(self, key):
            songs = state["songs"]
            if key not in songs:
                self.info.setText(f"{key} — introuvable")
                return
            self.resolver.reset()
            self.clear_query()
            self.song = songs[key]
            self.cur_key = key
            self.page = 0
            self.show_page()
            self.refresh()

        def project(self, key):
            self.project_key(key)

        def show_page(self):
            if not self.song:
                return
            pages = self.song["pages"]
            self.page = max(0, min(self.page, len(pages) - 1))
            pm = pixmap(pages[self.page])
            self.projection.show_pixmap(pm)
            self.mirror.setSourcePixmap(pm)        # miroir identique au mur
            self.last_shown = (self.cur_key, self.page)
            self.info.setText(f"▶ {self.song['display']} — {self.song['title']} "
                              f"(page {self.page + 1}/{len(pages)})")

        def restore_last(self):
            if not self.last_shown:
                return
            key, page = self.last_shown
            s = state["songs"].get(key)
            if s:
                self.song = s
                self.cur_key = key
                self.page = page
                self.show_page()

        # --- navigation ---
        def nav_song(self, delta):
            keys = [k for k, _ in sorted(
                state["songs"].items(),
                key=lambda kv: (kv[1]["prefix"], kv[1]["num"]))]
            if not keys:
                return
            if self.cur_key in keys:
                i = keys.index(self.cur_key) + delta
            else:
                i = 0 if delta > 0 else len(keys) - 1
            i = max(0, min(i, len(keys) - 1))
            self.project_key(keys[i])

        def nav_page(self, delta):
            if self.song:
                self.page += delta
                self.show_page()

        def move_sel(self, delta):
            n = self.results.count()
            if n:
                self.results.setCurrentRow(
                    max(0, min(self.results.currentRow() + delta, n - 1)))

        # --- clavier ---
        def _code_digit(self, d):
            self.clear_query()
            self._do(self.resolver.feed(d))

        def _erase_one(self, searching):
            if searching:
                self.set_query(self.query[:-1])
            else:
                self._do(self.resolver.backspace())

        def handle_key(self, e):
            Q = QtCore.Qt
            k = e.key()
            keypad = bool(e.modifiers() & Q.KeypadModifier)
            # 1) Pave numerique avec NumLock DESACTIVE -> on force les chiffres
            nav2digit = {
                Q.Key_Home: "7", Q.Key_Up: "8", Q.Key_PageUp: "9",
                Q.Key_Left: "4", Q.Key_Clear: "5", Q.Key_Right: "6",
                Q.Key_End: "1", Q.Key_Down: "2", Q.Key_PageDown: "3",
                Q.Key_Insert: "0",
            }
            if keypad and k in nav2digit:
                self._code_digit(nav2digit[k])
                self.refresh()
                return
            searching = bool(self.query)
            # 2) Touches dediees (independantes de NumLock)
            if k == Q.Key_Minus:                       # - -> ecran noir
                self.clear_query()
                self._do(self.resolver.escape())
            elif k == Q.Key_Plus:                      # + -> re-afficher
                self.restore_last()
            elif k in (Q.Key_Period, Q.Key_Delete):    # . / Suppr -> effacer
                self._erase_one(searching)
            elif k == Q.Key_Slash:                     # / -> recueil H
                self.clear_query()
                self._do(self.resolver.feed("H"))
            elif k == Q.Key_Asterisk:                  # * -> echappement recueil
                self.clear_query()
                self.resolver.start_escape()
            # 3) Navigation / saisie
            elif k == Q.Key_Left:
                self.nav_song(-1)
            elif k == Q.Key_Right:
                self.nav_song(+1)
            elif k == Q.Key_Up:
                self.move_sel(-1) if searching else self.nav_page(-1)
            elif k == Q.Key_Down:
                self.move_sel(+1) if searching else self.nav_page(+1)
            elif k in (Q.Key_Return, Q.Key_Enter):
                if searching and self.results.currentItem():
                    self.project_key(self.results.currentItem().data(Q.UserRole))
                else:
                    self._do(self.resolver.enter())
            elif k == Q.Key_Escape:
                self.clear_query()
                self._do(self.resolver.escape())
            elif k == Q.Key_Backspace:
                self._erase_one(searching)
            elif k == Q.Key_Space:
                if searching:
                    self.set_query(self.query + " ")
                else:
                    self.nav_page(+1)
            else:
                t = e.text()
                if self.resolver.await_prefix and t and t.isalpha():
                    self._do(self.resolver.feed(t))     # lettre de recueil apres *
                elif t and t.isdigit() and keypad:      # pave -> code
                    self._code_digit(t)
                elif t and t.isalnum():                 # clavier -> recherche
                    self.set_query(self.query + t.lower())
            self.refresh()

        def _do(self, action):
            kind, key = action
            if kind == "commit" and key:
                self.project_key(key)
            elif kind == "blackout":
                self.song = None
                self.cur_key = None
                self.projection.blackout()
                self.mirror.setSourcePixmap(None)

    # ----- mode PARAMETRES -----
    class SettingsPanel(QtWidgets.QWidget):
        def __init__(self, projection, on_rendered):
            super().__init__()
            self.projection = projection
            self.on_rendered = on_rendered
            self.widgets = {}
            self.cur_song = None
            self.cur_page = 0
            self.worker = None

            form = QtWidgets.QWidget()
            fl = QtWidgets.QFormLayout(form)
            fl.setLabelAlignment(QtCore.Qt.AlignRight)
            for item in PARAMS:
                self._add_field(fl, item)
            scroll = QtWidgets.QScrollArea()
            scroll.setWidget(form)
            scroll.setWidgetResizable(True)
            scroll.setMinimumWidth(360)

            # colonne droite : selecteur + apercu + boutons
            self.picker = QtWidgets.QComboBox()
            self.picker.setEditable(True)
            for k, s in core.library_sorted(songs_src).items():
                self.picker.addItem(f"{k} — {s['titre']}", k)
            self.picker.currentIndexChanged.connect(self._pick)

            self.pagebox = QtWidgets.QSpinBox()
            self.pagebox.setMinimum(1)
            self.pagebox.valueChanged.connect(lambda v: self._set_page(v - 1))

            self.preview = QtWidgets.QLabel()
            self.preview.setAlignment(QtCore.Qt.AlignCenter)
            self.preview.setStyleSheet("background:#000;")
            self.preview.setMinimumSize(480, 360)

            btn_song = QtWidgets.QPushButton("Rendre ce chant")
            btn_song.clicked.connect(self._render_song)
            btn_all = QtWidgets.QPushButton("Tout regenerer")
            btn_all.clicked.connect(self._render_all)
            btn_save = QtWidgets.QPushButton("Enregistrer le style")
            btn_save.clicked.connect(self._save)
            btn_import = QtWidgets.QPushButton("Importer depuis pptm")
            btn_import.clicked.connect(self._import_pptm)
            btn_pdf = QtWidgets.QPushButton("Exporter tout (PDF)")
            btn_pdf.clicked.connect(self._export_pdf)
            self.progress = QtWidgets.QLabel("")
            self.progress.setStyleSheet("color:#9b9;")

            btn_prev = QtWidgets.QPushButton("◀")
            btn_prev.setFixedWidth(32)
            btn_prev.clicked.connect(lambda: self.select_relative(-1))
            btn_next = QtWidgets.QPushButton("▶")
            btn_next.setFixedWidth(32)
            btn_next.clicked.connect(lambda: self.select_relative(+1))
            top = QtWidgets.QHBoxLayout()
            top.addWidget(QtWidgets.QLabel("Chant :"))
            top.addWidget(btn_prev)
            top.addWidget(self.picker, 1)
            top.addWidget(btn_next)
            top.addWidget(QtWidgets.QLabel("Page :"))
            top.addWidget(self.pagebox)
            btns = QtWidgets.QHBoxLayout()
            btns.addWidget(btn_song)
            btns.addWidget(btn_all)
            btns.addWidget(btn_save)
            btns.addWidget(btn_import)
            btns.addWidget(btn_pdf)
            right = QtWidgets.QVBoxLayout()
            right.addLayout(top)
            right.addWidget(self.preview, 1)
            right.addLayout(btns)
            right.addWidget(self.progress)
            rightw = QtWidgets.QWidget()
            rightw.setLayout(right)

            split = QtWidgets.QHBoxLayout(self)
            split.addWidget(scroll)
            split.addWidget(rightw, 1)

            self._timer = QtCore.QTimer(self)
            self._timer.setSingleShot(True)
            self._timer.setInterval(180)
            self._timer.timeout.connect(self._update_preview)

            self._load_into_widgets(style)
            if songs_src:
                self._pick(0)

        # --- construction des champs ---
        def _add_field(self, fl, item):
            kind = item[2] if len(item) > 2 else item[0]
            if item[0] == "section":
                lab = QtWidgets.QLabel(item[1])
                lab.setStyleSheet("font-weight:bold;margin-top:8px;color:#79a;")
                fl.addRow(lab)
                return
            key, label = item[0], item[1]
            if kind == "color":
                w = QtWidgets.QPushButton()
                w.setFixedHeight(24)
                w.clicked.connect(lambda _, k=key: self._pick_color(k))
            elif kind == "int":
                w = QtWidgets.QSpinBox()
                w.setRange(0, 4000)
                w.valueChanged.connect(self._changed)
            elif kind == "float":
                w = QtWidgets.QDoubleSpinBox()
                w.setRange(0, 10)
                w.setSingleStep(0.02)
                w.valueChanged.connect(self._changed)
            elif kind == "bool":
                w = QtWidgets.QCheckBox()
                w.stateChanged.connect(self._changed)
            elif kind == "choice":
                w = QtWidgets.QComboBox()
                w.addItems(item[3])
                w.currentIndexChanged.connect(self._changed)
            else:  # text
                w = QtWidgets.QLineEdit()
                w.textChanged.connect(self._changed)
            self.widgets[key] = (w, kind)
            fl.addRow(label, w)

        def _load_into_widgets(self, st):
            for key, (w, kind) in self.widgets.items():
                v = st.get(key, core.DEFAULT_STYLE.get(key))
                if kind == "color":
                    self._set_color_btn(w, v)
                elif kind == "int":
                    w.setValue(int(v))
                elif kind == "float":
                    w.setValue(float(v))
                elif kind == "bool":
                    w.setChecked(bool(v))
                elif kind == "choice":
                    w.setCurrentText(str(v))
                else:
                    w.setText(str(v))

        def _set_color_btn(self, w, hexv):
            w.setText(str(hexv))
            w.setStyleSheet(f"background:{hexv};color:#fff;border:1px solid #555;")
            w.setProperty("hexv", str(hexv))

        def _pick_color(self, key):
            w, _ = self.widgets[key]
            cur = w.property("hexv") or "#000000"
            c = QtWidgets.QColorDialog.getColor(QtGui.QColor(cur), self)
            if c.isValid():
                self._set_color_btn(w, c.name())
                self._changed()

        def _collect(self):
            st = dict(style)
            for key, (w, kind) in self.widgets.items():
                if kind == "color":
                    st[key] = w.property("hexv")
                elif kind == "int":
                    st[key] = w.value()
                elif kind == "float":
                    st[key] = round(w.value(), 3)
                elif kind == "bool":
                    st[key] = w.isChecked()
                elif kind == "choice":
                    st[key] = w.currentText()
                else:
                    st[key] = w.text()
            return st

        def _changed(self, *a):
            self._timer.start()

        # --- apercu / selection ---
        def _pick(self, idx):
            key = self.picker.itemData(idx) if idx is not None else None
            if key is None:
                key = self.picker.currentData()
            self.cur_song = songs_src.get(key)
            if self.cur_song:
                self.pagebox.setMaximum(len(core.paginate(self.cur_song)))
                self.pagebox.setValue(1)
                self.cur_page = 0
                self._update_preview()

        def _set_page(self, p):
            self.cur_page = p
            self._update_preview()

        def select_relative(self, delta):
            n = self.picker.count()
            if n:
                self.picker.setCurrentIndex(
                    max(0, min(self.picker.currentIndex() + delta, n - 1)))

        def _update_preview(self):
            if not self.cur_song:
                return
            st = self._collect()
            try:
                r = core.Renderer(st)
                size = r.fit_song(self.cur_song)
                npages = len(core.paginate(self.cur_song))
                img = r.render(self.cur_song, min(self.cur_page, npages - 1),
                               size=size)
            except Exception as ex:  # noqa
                self.progress.setText(f"Erreur rendu: {ex}")
                return
            pm = pil_to_pixmap(img)
            self.preview.setPixmap(pm.scaled(
                self.preview.size(), QtCore.Qt.KeepAspectRatio,
                QtCore.Qt.SmoothTransformation))

        def resizeEvent(self, e):
            self._update_preview()

        # --- actions ---
        def _save(self):
            core.save_style(style_path, self._collect())
            self.progress.setText(f"Style enregistre dans {Path(style_path).name}")

        def _render_song(self):
            if not self.cur_song:
                return
            st = self._collect()
            style.update(st)
            r = core.Renderer(st)
            size = r.fit_song(self.cur_song)
            key = self.picker.currentData()
            npages = len(core.paginate(self.cur_song))
            pages_dir.mkdir(parents=True, exist_ok=True)
            for i in range(npages):
                r.render(self.cur_song, i, size=size).save(
                    pages_dir / f"{key}_{i + 1}.png")
            self.progress.setText(f"{key} rendu ({npages} page(s))")
            self.on_rendered()

        def _import_pptm(self):
            refrain = set(h.upper() for h in style.get("refrain_hex", ["A3B68D"]))
            lib = core.import_library(pptm_path, refrain)
            core.save_library(library_path, lib)
            self.progress.setText(
                f"Importe : {len(lib)} chants -> {Path(library_path).name}. "
                f"Relancez l'application pour le prendre en compte.")

        def _export_pdf(self):
            if self.worker:
                return
            path, _ = QtWidgets.QFileDialog.getSaveFileName(
                self, "Exporter toute la bibliothèque en PDF",
                str(HERE / "ACTR_chants.pdf"), "PDF (*.pdf)")
            if not path:
                return
            st = self._collect()
            style.update(st)
            lib = songs_src

            class Worker(QtCore.QThread):
                tick = QtCore.Signal(int, int, str)
                fini = QtCore.Signal(int, bool)

                def run(self):
                    n, bm = core.export_pdf(
                        lib, st, path,
                        progress=lambda a, b, k: self.tick.emit(a, b, k))
                    self.fini.emit(n, bm)

            self.worker = Worker()
            self.worker.tick.connect(
                lambda a, b, k: self.progress.setText(f"PDF {a}/{b}  ({k})"))

            def done(n, bm):
                self.progress.setText(
                    f"PDF exporté : {n} pages"
                    + (" (avec signets)." if bm else ".") + f"  → {Path(path).name}")
                self.worker = None
            self.worker.fini.connect(done)
            self.progress.setText("Export PDF en cours…")
            self.worker.start()

        def _render_all(self):
            if self.worker:
                return
            st = self._collect()
            style.update(st)
            core.save_style(style_path, st)
            lib = songs_src

            class Worker(QtCore.QThread):
                tick = QtCore.Signal(int, int, str)
                fini = QtCore.Signal()

                def run(self):
                    core.render_all(lib, st, build_dir,
                                    progress=lambda n, t, k: self.tick.emit(n, t, k))
                    self.fini.emit()

            self.worker = Worker()
            self.worker.tick.connect(
                lambda n, t, k: self.progress.setText(f"Rendu {n}/{t}  ({k})"))

            def done():
                self.progress.setText("Regeneration terminee.")
                self.worker = None
                self.on_rendered()
            self.worker.fini.connect(done)
            self.progress.setText("Regeneration en cours…")
            self.worker.start()

    # ----- mode EDITION : un bloc -----
    class BlockWidget(QtWidgets.QFrame):
        def __init__(self, block, panel):
            super().__init__()
            self.panel = panel
            self.setFrameShape(QtWidgets.QFrame.StyledPanel)
            self.setStyleSheet("QFrame{background:#141a24;border:1px solid #28303f;"
                               "border-radius:4px;margin:2px;}")
            self.type = QtWidgets.QComboBox()
            self.type.addItems(["couplet", "refrain", "pont", "libre", "suite"])
            self.type.setToolTip("'suite' = continuation d'un couplet : même "
                                 "retrait, sans numéro, collée au bloc précédent")
            self.type.setCurrentText(block.get("role", "libre"))
            self.rep = QtWidgets.QSpinBox()
            self.rep.setRange(1, 9)
            self.rep.setValue(block.get("rep", 1))
            self.rep.setPrefix("× ")
            self.brk = QtWidgets.QCheckBox("saut de page avant")
            sp = QtWidgets.QToolButton(); sp.setText("✂")
            sp.setToolTip("Scinder au curseur")
            sp.clicked.connect(lambda: panel.split_block(self))
            up = QtWidgets.QToolButton(); up.setText("↑")
            up.clicked.connect(lambda: panel.move_block(self, -1))
            dn = QtWidgets.QToolButton(); dn.setText("↓")
            dn.clicked.connect(lambda: panel.move_block(self, +1))
            dl = QtWidgets.QToolButton(); dl.setText("🗑")
            dl.clicked.connect(lambda: panel.delete_block(self))
            head = QtWidgets.QHBoxLayout()
            head.addWidget(self.type)
            head.addWidget(self.rep)
            head.addWidget(self.brk)
            head.addStretch(1)
            head.addWidget(sp); head.addWidget(up); head.addWidget(dn); head.addWidget(dl)
            self.text = QtWidgets.QPlainTextEdit("\n".join(block.get("lignes", [])))
            self.text.setStyleSheet("background:#0b0e15;border:none;")
            self.text.setMinimumHeight(66)
            lay = QtWidgets.QVBoxLayout(self)
            lay.setContentsMargins(6, 4, 6, 6)
            lay.addLayout(head)
            lay.addWidget(self.text)
            self.type.currentIndexChanged.connect(panel.on_change)
            self.rep.valueChanged.connect(panel.on_change)
            self.brk.stateChanged.connect(panel.on_change)
            self.text.textChanged.connect(panel.on_change)

        def to_block(self):
            lignes = [ln.rstrip() for ln in self.text.toPlainText().split("\n")]
            while lignes and not lignes[-1]:
                lignes.pop()
            return {"role": self.type.currentText(), "rep": self.rep.value(),
                    "lignes": lignes}

    # ----- mode EDITION : panneau -----
    class EditorPanel(QtWidgets.QWidget):
        def __init__(self, on_saved):
            super().__init__()
            self.on_saved = on_saved
            self.cur_key = None
            self.cur_page = 0
            self.bwidgets = []
            self.setStyleSheet("background:#10141c;color:#e6e6e6;")

            self.picker = QtWidgets.QComboBox()
            self.picker.setEditable(True)
            self.picker.currentIndexChanged.connect(self._pick)
            self.titre = QtWidgets.QLineEdit()
            self.titre.textChanged.connect(self.on_change)
            self.recueil = QtWidgets.QComboBox()
            self.recueil.setEditable(True)
            self.recueil.setToolTip("Lettre du recueil (R/H/E/N, ou une autre "
                                    "lettre pour un autre recueil)")
            others = sorted({s["recueil"] for s in songs_src.values()}
                            - {"R", "H", "E", "N"})
            self.recueil.addItems(["R", "H", "E", "N"] + others)
            self.numero = QtWidgets.QSpinBox()
            self.numero.setRange(0, 9999)

            self.blocks_box = QtWidgets.QVBoxLayout()
            self.blocks_box.addStretch(1)
            inner = QtWidgets.QWidget()
            inner.setLayout(self.blocks_box)
            scroll = QtWidgets.QScrollArea()
            scroll.setWidget(inner)
            scroll.setWidgetResizable(True)

            add = QtWidgets.QPushButton("+ Ajouter un bloc")
            add.clicked.connect(self.add_block)
            self.preview = AspectFrame(style["largeur"] / style["hauteur"])
            self.preview.setMinimumSize(380, 285)
            self.pagebox = QtWidgets.QSpinBox()
            self.pagebox.setMinimum(1)
            self.pagebox.valueChanged.connect(lambda v: self._set_page(v - 1))

            bsave = QtWidgets.QPushButton("Enregistrer le chant")
            bsave.clicked.connect(self._save)
            brender = QtWidgets.QPushButton("Rendre ce chant")
            brender.clicked.connect(self._render)
            bnew = QtWidgets.QPushButton("Nouveau")
            bnew.clicked.connect(self._new)
            bdup = QtWidgets.QPushButton("Dupliquer")
            bdup.clicked.connect(self._duplicate)
            bdel = QtWidgets.QPushButton("Supprimer")
            bdel.clicked.connect(self._delete)
            bpdf = QtWidgets.QPushButton("Exporter (PDF)")
            bpdf.clicked.connect(self._export_pdf)
            self.status = QtWidgets.QLabel("")
            self.status.setStyleSheet("color:#9b9;")

            ident = QtWidgets.QHBoxLayout()
            ident.addWidget(QtWidgets.QLabel("Recueil")); ident.addWidget(self.recueil)
            ident.addWidget(QtWidgets.QLabel("N°")); ident.addWidget(self.numero)
            left = QtWidgets.QVBoxLayout()
            left.addWidget(self.picker)
            left.addWidget(QtWidgets.QLabel("Titre"))
            left.addWidget(self.titre)
            left.addLayout(ident)
            left.addWidget(QtWidgets.QLabel("Corps (blocs)"))
            left.addWidget(scroll, 1)
            left.addWidget(add)
            row = QtWidgets.QHBoxLayout()
            row.addWidget(bsave); row.addWidget(brender)
            row.addWidget(bnew); row.addWidget(bdup); row.addWidget(bdel)
            row.addWidget(bpdf)
            left.addLayout(row)
            left.addWidget(self.status)
            leftw = QtWidgets.QWidget(); leftw.setLayout(left)

            right = QtWidgets.QVBoxLayout()
            ptop = QtWidgets.QHBoxLayout()
            ptop.addWidget(QtWidgets.QLabel("Aperçu — page")); ptop.addWidget(self.pagebox)
            ptop.addStretch(1)
            right.addLayout(ptop)
            right.addWidget(self.preview, 1)
            rightw = QtWidgets.QWidget(); rightw.setLayout(right)

            split = QtWidgets.QHBoxLayout(self)
            split.addWidget(leftw, 1)
            split.addWidget(rightw, 1)

            self._timer = QtCore.QTimer(self)
            self._timer.setSingleShot(True)
            self._timer.setInterval(180)
            self._timer.timeout.connect(self._preview)
            self.populate_picker()
            if songs_src:
                self._pick(0)

        def populate_picker(self):
            blocked = self.picker.blockSignals(True)
            cur = self.cur_key
            self.picker.clear()
            for k, s in core.library_sorted(songs_src).items():
                self.picker.addItem(f"{k} — {s['titre']}", k)
            if cur:
                i = self.picker.findData(cur)
                if i >= 0:
                    self.picker.setCurrentIndex(i)
            self.picker.blockSignals(blocked)

        # --- construction des widgets de blocs ---
        def _clear_blocks(self):
            for w in self.bwidgets:
                w.setParent(None)
            self.bwidgets = []

        def _build_blocks(self, blocks, breaks):
            self._clear_blocks()
            for i, b in enumerate(blocks):
                bw = BlockWidget(b, self)
                if i in breaks:
                    bw.brk.setChecked(True)
                self.bwidgets.append(bw)
                self.blocks_box.insertWidget(self.blocks_box.count() - 1, bw)

        def _recueil(self):
            r = "".join(c for c in self.recueil.currentText().upper()
                        if c.isalpha())[:3]
            return r or "N"

        def _model(self):
            corps = [w.to_block() for w in self.bwidgets]
            breaks = [i for i, w in enumerate(self.bwidgets)
                      if i > 0 and w.brk.isChecked()]
            return {"recueil": self._recueil(),
                    "numero": self.numero.value(), "titre": self.titre.text(),
                    "corps": corps, "sauts_page": breaks}

        # --- selection / chargement ---
        def _pick(self, idx):
            key = self.picker.itemData(idx)
            if key is None:
                key = self.picker.currentData()
            song = songs_src.get(key)
            if not song:
                return
            self.cur_key = key
            self.titre.setText(song["titre"])
            self.recueil.setCurrentText(song["recueil"])
            self.numero.setValue(song["numero"])
            self._build_blocks(song["corps"], set(song.get("sauts_page") or []))
            self.cur_page = 0
            self._preview()

        def _set_page(self, p):
            self.cur_page = p
            self._preview()

        def on_change(self, *a):
            self._timer.start()

        # --- structure ---
        def _snapshot(self):
            return [w.to_block() for w in self.bwidgets], \
                   set(i for i, w in enumerate(self.bwidgets) if w.brk.isChecked())

        def add_block(self):
            blocks, breaks = self._snapshot()
            blocks.append({"role": "couplet", "rep": 1, "lignes": [""]})
            self._build_blocks(blocks, breaks)
            self._preview()

        def delete_block(self, bw):
            i = self.bwidgets.index(bw)
            blocks, breaks = self._snapshot()
            del blocks[i]
            breaks = {j - (1 if j > i else 0) for j in breaks if j != i}
            self._build_blocks(blocks, breaks)
            self._preview()

        def move_block(self, bw, delta):
            i = self.bwidgets.index(bw)
            j = i + delta
            if not (0 <= j < len(self.bwidgets)):
                return
            blocks, breaks = self._snapshot()
            blocks[i], blocks[j] = blocks[j], blocks[i]
            self._build_blocks(blocks, breaks)
            self._preview()

        def split_block(self, bw):
            """Coupe au curseur : ce qui suit part dans un nouveau bloc (meme type)."""
            pos = bw.text.textCursor().position()
            full = bw.text.toPlainText()
            after = full[pos:]
            if not after.strip():
                self.status.setText("Rien à scinder après le curseur.")
                return
            before = full[:pos]
            i = self.bwidgets.index(bw)
            blocks, breaks = self._snapshot()

            def lines(txt):
                ls = [ln.rstrip() for ln in txt.split("\n")]
                while ls and not ls[0]:
                    ls.pop(0)
                while ls and not ls[-1]:
                    ls.pop()
                return ls
            blocks[i]["lignes"] = lines(before)
            blocks.insert(i + 1, {"role": blocks[i]["role"], "rep": 1,
                                  "lignes": lines(after)})
            breaks = {j + (1 if j > i else 0) for j in breaks}
            self._build_blocks(blocks, breaks)
            self._preview()

        # --- apercu ---
        def _preview(self):
            model = self._model()
            try:
                r = core.Renderer(style)
                npages = len(core.paginate(model))
                self.pagebox.setMaximum(npages)
                size = r.fit_song(model)
                img = r.render(model, min(self.cur_page, npages - 1), size=size)
            except Exception as ex:  # noqa
                self.status.setText(f"Erreur: {ex}")
                return
            self.preview.set_ratio(style["largeur"] / style["hauteur"])
            self.preview.setSourcePixmap(pil_to_pixmap(img))

        def resizeEvent(self, e):
            self._preview()

        # --- actions ---
        def _save(self):
            model = self._model()
            newkey = f"{model['recueil']}{model['numero']}"
            # protection : ne pas ecraser un AUTRE chant existant
            if newkey in songs_src and newkey != self.cur_key:
                self.status.setText(
                    f"⚠ Le code {newkey} existe déjà — changez le numéro "
                    f"(ou supprimez l'autre chant d'abord).")
                return
            if self.cur_key and self.cur_key != newkey and self.cur_key in songs_src:
                del songs_src[self.cur_key]      # renommage
                msg = f"Renommé en {newkey}"
            else:
                msg = f"{newkey} enregistré"
            songs_src[newkey] = model
            self.cur_key = newkey
            core.save_library(library_path, songs_src)
            search_index.rebuild(songs_src)
            self.populate_picker()
            self.status.setText(msg + f" ({Path(library_path).name})")
            return True

        def _duplicate(self):
            # detache l'identite : le contenu reste, mais Enregistrer creera un
            # NOUVEAU chant (l'original est conserve tant qu'on ne le supprime pas)
            self.cur_key = None
            self.numero.setValue(self.numero.value() + 1)
            self.status.setText("Doublon : réglez le code (recueil/numéro) puis "
                                "Enregistrer. L'original est conservé.")

        def _export_pdf(self):
            model = self._model()
            key = f"{model['recueil']}{model['numero']}"
            path, _ = QtWidgets.QFileDialog.getSaveFileName(
                self, "Exporter ce chant en PDF",
                str(HERE / f"{key}.pdf"), "PDF (*.pdf)")
            if not path:
                return
            n, _bm = core.export_pdf({key: model}, style, path, keys=[key])
            self.status.setText(f"PDF exporté : {key} ({n} page(s)) → {Path(path).name}")

        def _render(self):
            self._save()
            model = songs_src[self.cur_key]
            r = core.Renderer(style)
            size = r.fit_song(model)
            pages_dir.mkdir(parents=True, exist_ok=True)
            for i in range(len(core.paginate(model))):
                r.render(model, i, size=size).save(
                    pages_dir / f"{self.cur_key}_{i + 1}.png")
            self.on_saved()
            self.status.setText(f"{self.cur_key} enregistré et rendu.")

        def _new(self):
            self.cur_key = None
            self.titre.setText("Nouveau chant")
            self.recueil.setCurrentText("N")
            self.numero.setValue(0)
            self._build_blocks([{"role": "couplet", "rep": 1, "lignes": [""]}], set())
            self.cur_page = 0
            self._preview()
            self.status.setText("Nouveau chant — réglez recueil/numéro puis Enregistrer.")

        def _delete(self):
            if not self.cur_key or self.cur_key not in songs_src:
                return
            del songs_src[self.cur_key]
            core.save_library(library_path, songs_src)
            search_index.rebuild(songs_src)
            self.cur_key = None
            self.populate_picker()
            self.on_saved()
            if songs_src:
                self._pick(0)
            self.status.setText("Chant supprimé.")

    # ----- mode AIDE -----
    class HelpPanel(QtWidgets.QWidget):
        def __init__(self):
            super().__init__()
            view = QtWidgets.QTextBrowser()
            view.setOpenExternalLinks(True)
            view.setStyleSheet("background:#10141c;color:#e6e6e6;"
                               "padding:14px;font-size:15px;")
            view.setHtml(HELP_HTML)
            lay = QtWidgets.QVBoxLayout(self)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(view)

    # ----- fenetre principale (4 modes) -----
    class Main(QtWidgets.QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("Projecteur ACTR")
            self.resize(900, 640)
            self.projection = Projection()
            self.proj_panel = ProjectionPanel(self.projection, search_index)
            self.set_panel = SettingsPanel(
                self.projection, on_rendered=self.proj_panel.reload_index)
            self.edit_panel = EditorPanel(on_saved=self.proj_panel.reload_index)
            self.help_panel = HelpPanel()
            self.stack = QtWidgets.QStackedWidget()
            self.stack.addWidget(self.proj_panel)
            self.stack.addWidget(self.set_panel)
            self.stack.addWidget(self.edit_panel)
            self.stack.addWidget(self.help_panel)
            self.setCentralWidget(self.stack)

            tb = self.addToolBar("Modes")
            tb.setMovable(False)
            tb.addAction("Projection (F3)").triggered.connect(lambda: self._mode(0))
            tb.addAction("Parametres").triggered.connect(lambda: self._mode(1))
            tb.addAction("Edition (F4)").triggered.connect(lambda: self._mode(2))
            tb.addAction("Aide (F1)").triggered.connect(lambda: self._mode(3))
            tb.addSeparator()
            tb.addAction("Changer d'ecran (F2)").triggered.connect(self._cycle_screen)
            self._mode(0)

        def _mode(self, i):
            self.stack.setCurrentIndex(i)
            if i == 0:
                self.proj_panel.reload_index()
                self.proj_panel.refresh()
                self.proj_panel.setFocus()
            elif i == 2:
                self.edit_panel.populate_picker()

        def closeEvent(self, e):
            # fermer la projection en meme temps que la fenetre de controle
            self.projection.close()
            super().closeEvent(e)

        def _cycle_screen(self):
            scr = QtWidgets.QApplication.screens()
            if len(scr) < 2:
                return
            cur = self.projection.screen()
            i = scr.index(cur) if cur in scr else 0
            t = scr[(i + 1) % len(scr)]
            self.projection.setScreen(t)
            self.projection.setGeometry(t.geometry())
            self.projection.showFullScreen()

        def keyPressEvent(self, e):
            Q = QtCore.Qt
            if e.key() == Q.Key_F2:
                self._cycle_screen()
                return
            if e.key() == Q.Key_F3:
                self._mode(0)
                return
            if e.key() == Q.Key_F4:
                self._mode(2)
                return
            if e.key() == Q.Key_F1:
                self._mode(3)
                return
            if e.key() == Q.Key_Q and (e.modifiers() & Q.ControlModifier):
                QtWidgets.QApplication.quit()
                return
            if self.stack.currentIndex() == 0:
                self.proj_panel.handle_key(e)
            elif self.stack.currentIndex() == 1 and e.key() == Q.Key_Left:
                self.set_panel.select_relative(-1)
            elif self.stack.currentIndex() == 1 and e.key() == Q.Key_Right:
                self.set_panel.select_relative(+1)
            else:
                super().keyPressEvent(e)

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    screens = app.screens()
    main = Main()
    target = screens[1] if len(screens) > 1 else screens[0]
    main.projection.setScreen(target)
    main.projection.setGeometry(target.geometry())
    main.projection.showFullScreen()
    main.projection.blackout()
    return app, main


def run_gui(build_dir, pptm_path, style_path, library_path):
    app, main = build_app(build_dir, pptm_path, style_path, library_path)
    main.show()
    main.raise_()
    main.activateWindow()
    main.proj_panel.setFocus()
    return app.exec()


def run_smoke(build_dir, pptm_path, style_path, library_path):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app, main = build_app(build_dir, pptm_path, style_path, library_path)
    p = main.proj_panel
    for ch in "504":
        p._do(p.resolver.feed(ch))
    assert main.projection._pm is not None, "rien projete (code)"
    # navigation chant suivant/precedent
    k0 = p.cur_key
    p.nav_song(+1)
    assert p.cur_key != k0, "nav_song sans effet"
    # recherche -> projeter le 1er resultat
    p.set_query("reviens")
    assert p.results.count() > 0, "recherche vide"
    p.project_key(p.results.item(0).data(__import__("PySide6").QtCore.Qt.UserRole))
    assert p.song is not None, "projection depuis recherche KO"
    # touches pave : NumLock OFF (Home->7), - (noir), + (re-afficher), . (effacer)
    from PySide6 import QtGui, QtCore as QC

    def keyev(key, keypad=False, text=""):
        mod = QC.Qt.KeypadModifier if keypad else QC.Qt.NoModifier
        p.handle_key(QtGui.QKeyEvent(QC.QEvent.Type.KeyPress, key, mod, text))
    p.clear_query()
    p.resolver.reset()
    keyev(QC.Qt.Key_Home, keypad=True)
    assert p.resolver.digits == "7", f"remap Home->7 KO ({p.resolver.digits})"
    p.resolver.reset()
    p.project_key("E504")
    keyev(QC.Qt.Key_Minus)
    assert main.projection._pm is None, "- (ecran noir) KO"
    keyev(QC.Qt.Key_Plus)
    assert main.projection._pm is not None, "+ (re-afficher) KO"
    p.set_query("ab")
    keyev(QC.Qt.Key_Period)
    assert p.query == "a", f". (effacer) KO ({p.query})"
    # echappement * + lettre de recueil quelconque
    p.clear_query(); p.resolver.reset()
    keyev(QC.Qt.Key_Asterisk, text="*")
    assert p.resolver.await_prefix, "echappement * KO"
    keyev(QC.Qt.Key_J, text="j")
    assert p.resolver.prefix == "J" and not p.resolver.await_prefix, "*lettre KO"
    main.set_panel._update_preview()
    assert main.set_panel.preview.pixmap() is not None, "apercu vide"
    # editeur : selection, ajout/deplacement/scission de bloc, apercu (sans ecrire)
    main.resize(1000, 650)
    main.show()
    main._mode(2)
    app.processEvents()
    ed = main.edit_panel
    ed._pick(0)
    n0 = len(ed.bwidgets)
    ed.add_block()
    assert len(ed.bwidgets) == n0 + 1, "ajout bloc KO"
    ed.move_block(ed.bwidgets[-1], -1)
    # scission au curseur (apres la 1ere ligne du 1er bloc)
    ed._pick(0)
    bw = ed.bwidgets[0]
    nl = bw.text.toPlainText().find("\n")
    if nl > 0:
        c = bw.text.textCursor(); c.setPosition(nl); bw.text.setTextCursor(c)
        n1 = len(ed.bwidgets)
        ed.split_block(bw)
        assert len(ed.bwidgets) == n1 + 1, "split KO"
    m = ed._model()
    assert m["corps"] and "titre" in m, "modele editeur KO"
    app.processEvents()
    ed._preview()
    assert ed.preview.pixmap() is not None, "apercu editeur vide"
    # fermeture : la projection doit se fermer avec la fenetre de controle
    main.close()
    app.processEvents()
    assert not main.projection.isVisible(), "la projection reste ouverte"
    print("Smoke GUI: REUSSI (projection + recherche + pave + parametres + editeur + split + fermeture)")
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", default=str(HERE / "build"))
    ap.add_argument("--pptm", default=str(HERE.parent / "ACTR.pptm"))
    ap.add_argument("--style", default=str(HERE / "style.json"))
    ap.add_argument("--library", default=str(HERE / "chants.json"))
    ap.add_argument("--render-all", action="store_true")
    ap.add_argument("--import-pptm", action="store_true")
    ap.add_argument("--export-pdf", nargs="?", const=str(HERE / "ACTR_chants.pdf"))
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--smoke", action="store_true")
    args = ap.parse_args()
    build = Path(args.build)

    if args.selftest:
        sys.exit(0 if run_selftest() else 1)
    if args.export_pdf:
        style = core.load_style(args.style)
        if Path(args.library).exists():
            lib = core.load_library(args.library)
        else:
            refrain = set(h.upper() for h in style.get("refrain_hex", ["A3B68D"]))
            lib = core.import_library(args.pptm, refrain)

        def prog(i, t, k):
            if i % 50 == 0 or i == t:
                print(f"  {i}/{t}  ({k})")
        n, bm = core.export_pdf(lib, style, args.export_pdf, progress=prog)
        print(f"PDF : {n} pages -> {args.export_pdf}"
              + (" (avec signets)" if bm else ""))
        sys.exit(0)
    if args.import_pptm:
        style = core.load_style(args.style)
        refrain = set(h.upper() for h in style.get("refrain_hex", ["A3B68D"]))
        lib = core.import_library(args.pptm, refrain)
        core.save_library(args.library, lib)
        print(f"Importe : {len(lib)} chants -> {args.library}")
        sys.exit(0)
    if args.render_all:
        style = core.load_style(args.style)
        if Path(args.library).exists():
            lib = core.load_library(args.library)
        else:
            refrain = set(h.upper() for h in style.get("refrain_hex", ["A3B68D"]))
            lib = core.import_library(args.pptm, refrain)
            core.save_library(args.library, lib)

        def prog(i, t, k):
            if i % 50 == 0 or i == t:
                print(f"  {i}/{t}  ({k})")
        library, index = core.render_all(lib, style, build, progress=prog)
        print(f"Termine : {len(library)} chants, "
              f"{sum(len(s['pages']) for s in index['songs'].values())} pages.")
        sys.exit(0)
    if args.smoke:
        sys.exit(0 if run_smoke(build, args.pptm, args.style, args.library) else 1)
    sys.exit(run_gui(build, args.pptm, args.style, args.library))


if __name__ == "__main__":
    main()
