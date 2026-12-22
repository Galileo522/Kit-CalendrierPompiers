"""Suivi de la tournée des calendriers d'une caserne de sapeurs-pompiers : carte des adresses,
passages aux portes, ventes, chemins à pied, statistiques, bilans de chaque jour, bordereau
de remise de caisse et export pour la comptabilité.

Version « kit » : rien n'est propre à une caserne dans le code. Au premier lancement, un
assistant demande la caserne, ses communes, ses pompiers et les accès ; les adresses sont
téléchargées depuis la Base Adresse Nationale.

Copyright (C) 2026 Galileo522

Ce programme est un logiciel libre : vous pouvez le redistribuer et/ou le modifier selon
les termes de la GNU Affero General Public License publiée par la Free Software
Foundation, version 3 ou (à votre choix) toute version ultérieure. Il est distribué dans
l'espoir qu'il sera utile, mais SANS AUCUNE GARANTIE, sans même la garantie implicite de
QUALITÉ MARCHANDE ou d'ADÉQUATION À UN USAGE PARTICULIER. Voir le fichier LICENSE.
SPDX-License-Identifier: AGPL-3.0-or-later"""
import base64
import csv
import gzip
import hashlib
import hmac
import io
import ipaddress
import json
import os
import re
import secrets
import smtplib
import sqlite3
import ssl
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from functools import wraps
from html import escape as echapper_html

from cryptography.fernet import Fernet, InvalidToken
from flask import (Flask, g, jsonify, redirect, render_template, request,
                   send_file, send_from_directory, session, url_for)
from itsdangerous import BadData, URLSafeTimedSerializer
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

# Adresse du dépôt public du code source (licence AGPL : les utilisateurs d'une version
# en ligne doivent pouvoir obtenir son code). Affichée dans ⚙️ Réglages et sur la page de
# connexion. Une caserne qui MODIFIE le logiciel met ici l'adresse de SA version.
CODE_SOURCE = os.environ.get("CAL_CODE_SOURCE", "https://github.com/Galileo522/Kit-CalendrierPompiers")
VERSION = "0.1.0"
STATUTS = ["pas fait", "vendu", "repasser", "ne veux pas"]
COULEURS = {"pas fait": "#757575", "vendu": "#2e7d32",
            "repasser": "#ef6c00", "ne veux pas": "#c62828"}
PAIEMENTS_PROPOSES = ["espèces", "carte", "chèque"]
TYPES = ["maison", "immeuble"]
# Entreprises : pas de « pas fait » (on note seulement les entreprises visitées)
STATUTS_ENTREPRISE = ["vendu", "repasser", "ne veux pas"]
# Pour un immeuble, la couleur de l'adresse suit ce qui reste à faire en priorité
PRIORITE_IMMEUBLE = ["repasser", "vendu", "ne veux pas"]
CENTRE_FRANCE = [46.6, 2.4]
LONGUEUR_MIN_SECRET = 10        # mot de passe d'un compte
ROLES = ("pompier", "admin")
# Plusieurs casernes sur la même machine : un nom différent par instance (ex. « caserne1 »), pour
# que leurs cookies de connexion ne se mélangent pas (les cookies ne sont pas séparés par port).
INSTANCE = re.sub(r"[^a-z0-9-]", "", os.environ.get("CAL_INSTANCE", "").lower())[:30]

# URL exacte du site, port compris, ex. https://calendrier.exemple.fr (facultatif)
ORIGINE = os.environ.get("CAL_ORIGINE", "").rstrip("/")
GEOCODEUR = "https://data.geopf.fr/geocodage/search"
# Services publics : communes (API Géo) et adresses d'une commune (Base Adresse Nationale)
API_GEO = "https://geo.api.gouv.fr/communes"
API_GEO_DEPARTEMENT = "https://geo.api.gouv.fr/departements/{code}/communes"
BAN_COMMUNE = ("https://plateforme.adresse.data.gouv.fr/ban/communes/{code}"
               "/download/csv-legacy/adresses")
AGENT = "Calendrier-pompiers"
CODE_INSEE_VALIDE = re.compile(r"\d[\dAB]\d{3}")       # 2A/2B : Corse
# Plan des rues pour les vrais chemins à pied : serveurs Overpass (OpenStreetMap), essayés dans l'ordre
# (le serveur principal est souvent saturé : on passe au suivant s'il ne répond pas)
OVERPASS = os.environ.get("CAL_OVERPASS", "https://overpass-api.de/api/interpreter "
                          "https://overpass.private.coffee/api/interpreter").split()
# Plan de secours : réseau routier de la BD TOPO de l'IGN (rues, chemins, sentiers, escaliers),
# sur la Géoplateforme, comme la recherche d'adresses. Licence Ouverte Etalab.
WFS_IGN = os.environ.get("CAL_WFS_IGN", "https://data.geopf.fr/wfs/ows")
PAGE_IGN = int(os.environ.get("CAL_IGN_PAGE", "5000"))     # tronçons par requête

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("CAL_DATA") or os.path.join(BASE, "data")
os.makedirs(DATA, mode=0o700, exist_ok=True)
DB = os.path.join(DATA, "calendrier.db")
RESEAU = os.path.join(DATA, "reseau_pieton.json")     # plan des rues (voir « Plan des rues »)
CLE = os.path.join(DATA, "secret.key")
CODE_INSTALLATION = os.path.join(DATA, "code_installation.txt")

# Clé créée lisible par le seul compte de l'application.
if not os.path.exists(CLE):
    fd = os.open(CLE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(secrets.token_hex(32))

app = Flask(__name__)


class ProxyLocal:
    """Derrière un relais installé sur la même machine (Tailscale, Caddy, nginx…),
    l'IP du visiteur et le protocole sont lus dans les en-têtes X-Forwarded-* ajoutés
    par le relais. On ne les croit que si la connexion vient de la machine elle-même :
    un visiteur qui atteindrait l'application directement ne peut pas s'inventer une IP
    (pour contourner la limite d'essais ou fausser le journal)."""
    LOCALES = ("127.0.0.1", "::1")

    def __init__(self, wsgi):
        self.direct = wsgi
        self.relais = ProxyFix(wsgi, x_for=1, x_proto=1, x_host=1, x_port=1)

    def __call__(self, environ, start_response):
        if environ.get("REMOTE_ADDR") in self.LOCALES:
            return self.relais(environ, start_response)
        return self.direct(environ, start_response)


# Sans relais, rien à régler : on utilise l'IP réelle de la connexion.
DERRIERE_PROXY = os.environ.get("CAL_DERRIERE_PROXY", "") == "1"
if DERRIERE_PROXY:
    app.wsgi_app = ProxyLocal(app.wsgi_app)
with open(CLE) as f:
    app.secret_key = f.read().strip()
app.config.update(
    MAX_CONTENT_LENGTH=2 * 1024 * 1024,           # 2 Mo, sauf pour l'import
    PERMANENT_SESSION_LIFETIME=30 * 24 * 3600,    # 30 jours au lieu de 90
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_HTTPONLY=True,
    # Cookie envoyé uniquement en HTTPS. CAL_HTTP_LOCAL=1 pour tester en http://127.0.0.1
    SESSION_COOKIE_SECURE=os.environ.get("CAL_HTTP_LOCAL") != "1",
)
# Préfixe __Host- : cookie limité à ce site exact (pas de Domain, Path=/, HTTPS
# obligatoire). Un nom par instance : deux casernes sur le même Pi ne se déconnectent plus.
app.config["SESSION_COOKIE_NAME"] = (("__Host-" if app.config["SESSION_COOKIE_SECURE"] else "")
                                     + "calendrier" + (f"-{INSTANCE}" if INSTANCE else ""))

try:                                    # compression gzip (pip install flask-compress)
    from flask_compress import Compress
    Compress(app)
except ImportError:
    pass

ORDRE = "ORDER BY commune, voie, CAST(numero AS INTEGER), numero, rep"
CHAMPS = ("id, numero, rep, voie, commune, lat, lon, statut, calendriers, montant, "
          "commentaire, maj, "
          "type, conviviale, (SELECT COUNT(*) FROM logements l WHERE l.adresse_id = adresses.id) "
          "AS nb_logements, "
          "(SELECT COUNT(*) FROM passages p WHERE p.adresse_id = adresses.id "
          "AND p.logement_id IS NULL AND p.statut = 'repasser') AS nb_repasser, "
          "(SELECT group_concat((SELECT COUNT(*) FROM passages p WHERE p.logement_id = l.id "
          "AND p.statut = 'repasser')) FROM logements l WHERE l.adresse_id = adresses.id "
          "AND l.statut = 'repasser') AS repasser_logements")
CHAMPS_LOGEMENT = ("id, batiment, etage, appartement, statut, calendriers, montant, "
                   "commentaire, maj, (SELECT COUNT(*) FROM passages p WHERE "
                   "p.logement_id = logements.id AND p.statut = 'repasser') AS nb_repasser")
# « Dernier passage » = le plus récent par l'heure de saisie : un passage enregistré
# hors ligne et envoyé plus tard ne passe pas devant un passage plus récent.
ORDRE_PASSAGE = "ORDER BY date DESC, id DESC"
ORDRE_LOGEMENT = ("ORDER BY batiment, CAST(etage AS INTEGER), etage, "
                  "CAST(appartement AS INTEGER), appartement")
# Statut du reçu par e-mail d'une vente (vide s'il n'y en a pas)
STATUT_RECU_EXTERNE = ("(SELECT statut FROM recus WHERE origine='externe' "
                       "AND ref_id=ventes_externes.id) AS recu")
CHAMPS_EXTERNE = ("id, date, nom, prenom, telephone, email, adresse, calendriers, montant, "
                  "paiement, vendeur, recu_le")
CHAMPS_ENTREPRISE = ("id, date, adresse_id, adresse, nom, cle_nom, statut, calendriers, "
                     "montant, paiement, commentaire, vendeur, contact_nom, contact_prenom, "
                     "contact_email, contact_tel, recu_le, "
                     "(SELECT statut FROM recus WHERE origine='entreprise' "
                     "AND ref_id=entreprises.id) AS recu")
# Passages aux portes + passages en entreprise + ventes hors secteur, pour les totaux par
# jour, pompier, paiement.
# porte = 1 pour un passage (habitant ou entreprise), 0 pour une vente hors secteur ;
# ent = 1 pour un passage en entreprise.
TOUTES_VENTES = ("(SELECT date, statut, calendriers, montant, paiement, vendeur, 1 AS porte, "
                 "0 AS ent FROM passages UNION ALL SELECT date, statut, calendriers, montant, "
                 "paiement, vendeur, 1, 1 FROM entreprises UNION ALL SELECT date, 'vendu', "
                 "calendriers, montant, paiement, vendeur, 0, 0 FROM ventes_externes)")
# Tout ce qui compte pour l'état d'une adresse du secteur : les passages des habitants, et
# les passages en entreprise rattachés à cette adresse (comptés comme « immeuble entier »
# pour un immeuble). Leur commentaire est précédé du nom de l'entreprise.
PASSAGES_ADRESSE = (
    "(SELECT id, adresse_id, logement_id, date, statut, calendriers, montant, commentaire "
    "FROM passages UNION ALL SELECT id, adresse_id, NULL, date, statut, calendriers, montant, "
    "CASE WHEN nom = '' AND commentaire = '' THEN 'Entreprise' "
    "WHEN nom = '' THEN 'Entreprise : ' || commentaire WHEN commentaire = '' THEN 'Entreprise ' || nom "
    "ELSE 'Entreprise ' || nom || ' : ' || commentaire END "
    "FROM entreprises WHERE adresse_id IS NOT NULL)")
# Valeur mise à la place du nom d'une personne dont les données ont été effacées (RGPD)
EFFACE = "(effacé)"


def cle_nom(nom):
    """Nom d'entreprise comparable : sans accents, minuscules, espaces simples.
    « Boulangerie  MARTIN » et « boulangerie martin » sont la même entreprise."""
    t = unicodedata.normalize("NFD", nom or "")
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return " ".join(t.lower().split())


# ---------- Base de données ----------
# AUTOINCREMENT : un numéro (id) n'est jamais réutilisé, même après « Tout effacer ». Les copies de
# la base gardent les mêmes numéros : un effacement RGPD y vise toujours la bonne personne.
def init_db():
    con = sqlite3.connect(DB)
    con.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS adresses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        numero TEXT NOT NULL DEFAULT '',
        rep TEXT NOT NULL DEFAULT '',
        voie TEXT NOT NULL,
        code_postal TEXT NOT NULL DEFAULT '',
        commune TEXT NOT NULL DEFAULT '',
        lat REAL, lon REAL,
        statut TEXT NOT NULL DEFAULT 'pas fait',
        calendriers INTEGER NOT NULL DEFAULT 0,
        montant REAL NOT NULL DEFAULT 0,
        commentaire TEXT NOT NULL DEFAULT '',
        maj TEXT,
        type TEXT NOT NULL DEFAULT 'maison',
        conviviale INTEGER NOT NULL DEFAULT 0      -- on peut y boire un coup : visible de tous
    );
    CREATE UNIQUE INDEX IF NOT EXISTS idx_adresse
        ON adresses(numero, rep, voie, commune);
    -- Logements d'un immeuble (bâtiment / étage / appartement), créés au premier passage
    CREATE TABLE IF NOT EXISTS logements (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        adresse_id INTEGER NOT NULL REFERENCES adresses(id) ON DELETE CASCADE,
        batiment TEXT NOT NULL DEFAULT '' COLLATE NOCASE,
        etage TEXT NOT NULL DEFAULT '' COLLATE NOCASE,
        appartement TEXT NOT NULL DEFAULT '' COLLATE NOCASE,
        statut TEXT NOT NULL DEFAULT 'pas fait',
        calendriers INTEGER NOT NULL DEFAULT 0,
        montant REAL NOT NULL DEFAULT 0,
        commentaire TEXT NOT NULL DEFAULT '',
        maj TEXT
    );
    CREATE UNIQUE INDEX IF NOT EXISTS idx_logement
        ON logements(adresse_id, batiment, etage, appartement);
    -- Passages aux portes. logement_id vide = maison, ou immeuble entier.
    -- uid : identifiant créé par le téléphone ; une saisie renvoyée après une coupure réseau
    -- n'est jamais enregistrée deux fois. recu_le : heure de réception par le serveur (l'heure
    -- de saisie vient du téléphone), pour le délai d'annulation par son auteur.
    CREATE TABLE IF NOT EXISTS passages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        adresse_id INTEGER NOT NULL REFERENCES adresses(id) ON DELETE CASCADE,
        logement_id INTEGER REFERENCES logements(id) ON DELETE CASCADE,
        date TEXT NOT NULL,
        statut TEXT NOT NULL,
        calendriers INTEGER NOT NULL DEFAULT 0,
        montant REAL NOT NULL DEFAULT 0,
        paiement TEXT NOT NULL DEFAULT '',
        commentaire TEXT NOT NULL DEFAULT '',
        vendeur TEXT NOT NULL DEFAULT '',
        email TEXT NOT NULL DEFAULT '',
        uid TEXT UNIQUE,
        recu_le TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS idx_passages ON passages(adresse_id);
    CREATE INDEX IF NOT EXISTS idx_passages_logement ON passages(logement_id);
    -- Ventes à des personnes qui n'habitent pas le secteur (famille, collègues...)
    CREATE TABLE IF NOT EXISTS ventes_externes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL,
        nom TEXT NOT NULL,
        prenom TEXT NOT NULL,
        telephone TEXT NOT NULL DEFAULT '',
        email TEXT NOT NULL DEFAULT '',
        adresse TEXT NOT NULL DEFAULT '',
        calendriers INTEGER NOT NULL,
        montant REAL NOT NULL,
        paiement TEXT NOT NULL,
        vendeur TEXT NOT NULL,
        uid TEXT UNIQUE,
        recu_le TEXT NOT NULL DEFAULT ''
    );
    -- Passages en entreprise. adresse_id : adresse du secteur choisie dans la liste (son
    -- point se colorie sur la carte) ; vide si l'adresse a été tapée à la main.
    -- adresse : libellé de l'adresse dans les deux cas. Contact : facultatif.
    CREATE TABLE IF NOT EXISTS entreprises (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL,
        adresse_id INTEGER REFERENCES adresses(id) ON DELETE SET NULL,
        adresse TEXT NOT NULL DEFAULT '',
        nom TEXT NOT NULL DEFAULT '',
        cle_nom TEXT NOT NULL DEFAULT '',
        statut TEXT NOT NULL,
        calendriers INTEGER NOT NULL DEFAULT 0,
        montant REAL NOT NULL DEFAULT 0,
        paiement TEXT NOT NULL DEFAULT '',
        commentaire TEXT NOT NULL DEFAULT '',
        vendeur TEXT NOT NULL DEFAULT '',
        contact_nom TEXT NOT NULL DEFAULT '',
        contact_prenom TEXT NOT NULL DEFAULT '',
        contact_email TEXT NOT NULL DEFAULT '',
        contact_tel TEXT NOT NULL DEFAULT '',
        uid TEXT UNIQUE,
        recu_le TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS idx_entreprises_adresse ON entreprises(adresse_id);
    -- Reçus par e-mail : un par vente
    CREATE TABLE IF NOT EXISTS recus (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL,
        origine TEXT NOT NULL,                 -- 'passage', 'externe' ou 'entreprise'
        ref_id INTEGER NOT NULL,               -- id du passage ou de la vente
        email TEXT NOT NULL,
        numero TEXT NOT NULL DEFAULT '',
        statut TEXT NOT NULL DEFAULT 'en attente',   -- en attente / envoyé / échec
        erreur TEXT NOT NULL DEFAULT '',
        envoye TEXT NOT NULL DEFAULT '',
        essais INTEGER NOT NULL DEFAULT 0
    );
    CREATE UNIQUE INDEX IF NOT EXISTS idx_recus ON recus(origine, ref_id);
    -- Trace des actions sensibles (suppressions, réglages…) et de leur auteur
    CREATE TABLE IF NOT EXISTS journal (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL,
        action TEXT NOT NULL,
        detail TEXT NOT NULL,
        ip TEXT NOT NULL DEFAULT '',
        utilisateur TEXT NOT NULL DEFAULT ''
    );
    -- Réglages de la caserne, remplis par l'assistant d'installation (valeurs en JSON)
    CREATE TABLE IF NOT EXISTS parametres (
        cle TEXT PRIMARY KEY,
        valeur TEXT NOT NULL
    );
    -- Comptes nominatifs. role : 'pompier' ou 'admin'. doit_changer : mot de passe
    -- provisoire donné par l'administrateur, à remplacer à la première connexion.
    -- Un compte n'est jamais supprimé (ses ventes gardent son nom) : il est désactivé.
    CREATE TABLE IF NOT EXISTS utilisateurs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nom TEXT NOT NULL UNIQUE COLLATE NOCASE,
        identifiant TEXT NOT NULL UNIQUE COLLATE NOCASE,
        role TEXT NOT NULL DEFAULT 'pompier',
        mdp TEXT NOT NULL,
        doit_changer INTEGER NOT NULL DEFAULT 1,
        actif INTEGER NOT NULL DEFAULT 1,
        cree TEXT NOT NULL,
        derniere_connexion TEXT NOT NULL DEFAULT ''
    );
    -- Sessions gardées sur le serveur : on peut couper l'accès d'un téléphone précis.
    -- Le cookie contient un jeton aléatoire ; la base n'en garde que l'empreinte SHA-256.
    CREATE TABLE IF NOT EXISTS sessions (
        id INTEGER PRIMARY KEY,
        jeton TEXT NOT NULL UNIQUE,
        utilisateur_id INTEGER NOT NULL REFERENCES utilisateurs(id) ON DELETE CASCADE,
        cree TEXT NOT NULL,
        vu TEXT NOT NULL,
        expire REAL NOT NULL,
        appareil TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS idx_sessions_utilisateur ON sessions(utilisateur_id);
    -- Tournées : une tournée = des rues entières et/ou des adresses précises. Une rue
    -- (repérée par sa commune ET son nom : deux communes peuvent avoir une « rue de la
    -- Mairie ») appartient à une seule tournée au plus ; ses adresses suivent, y compris
    -- celles ajoutées plus tard. Les tournées survivent à « Tout effacer » : on les
    -- retrouve l'année suivante. date_prevue : AAAA-MM-JJ, facultative.
    CREATE TABLE IF NOT EXISTS tournees (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nom TEXT NOT NULL UNIQUE COLLATE NOCASE,
        date_prevue TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS tournee_voies (
        commune TEXT NOT NULL,
        voie TEXT NOT NULL,
        tournee_id INTEGER NOT NULL REFERENCES tournees(id) ON DELETE CASCADE,
        PRIMARY KEY (commune, voie)
    );
    -- Adresses précises ajoutées à une tournée, en plus des rues entières. Elles passent
    -- avant la rue : « Rue X » dans la tournée 1 mais le 12 dans la tournée 2 → le 12 est
    -- dans la tournée 2. Toujours une seule tournée par adresse (clé primaire).
    CREATE TABLE IF NOT EXISTS tournee_adresses (
        adresse_id INTEGER PRIMARY KEY REFERENCES adresses(id) ON DELETE CASCADE,
        tournee_id INTEGER NOT NULL REFERENCES tournees(id) ON DELETE CASCADE
    );
    -- Pompiers affectés à une tournée (binômes, équipes)
    CREATE TABLE IF NOT EXISTS tournee_membres (
        tournee_id INTEGER NOT NULL REFERENCES tournees(id) ON DELETE CASCADE,
        utilisateur_id INTEGER NOT NULL REFERENCES utilisateurs(id) ON DELETE CASCADE,
        PRIMARY KEY (tournee_id, utilisateur_id)
    );
    -- Téléphones abonnés aux notifications (Web Push). Le contenu des notifications est
    -- chiffré de bout en bout : le service de notification du téléphone ne peut pas le lire.
    CREATE TABLE IF NOT EXISTS abonnements_push (
        id INTEGER PRIMARY KEY,
        utilisateur_id INTEGER NOT NULL REFERENCES utilisateurs(id) ON DELETE CASCADE,
        endpoint TEXT NOT NULL UNIQUE,
        p256dh TEXT NOT NULL,
        auth TEXT NOT NULL,
        cree TEXT NOT NULL
    );
    """)
    # Un reçu « en attente » au démarrage a été interrompu (redémarrage) : à renvoyer
    con.execute("UPDATE recus SET statut='échec', erreur='Envoi interrompu (redémarrage du "
                "serveur) : utilisez « Renvoyer »' WHERE statut='en attente'")
    con.commit()
    con.close()


init_db()


class Connexion(sqlite3.Connection):
    """Chronomètre l'écriture sur le disque (commit) pour le diagnostic des lenteurs."""
    def commit(self):
        t = time.perf_counter()
        super().commit()
        g.ecriture = g.get("ecriture", 0) + time.perf_counter() - t


def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB, timeout=30, factory=Connexion)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def fermer_db(_exc):
    con = g.pop("db", None)
    if con is not None:
        con.close()


# ---------- Réglages de la caserne (remplis par l'assistant d'installation) ----------
DEFAUTS = {"caserne": "", "titre": "", "communes": [],
           "paiements": PAIEMENTS_PROPOSES, "perimetre": None,
           "seuil_remerciement": None, "contact_rgpd": "", "conservation_mois": 3}


def lire_reglages(con):
    r = dict(DEFAUTS)
    for cle, valeur in con.execute("SELECT cle, valeur FROM parametres"):
        try:
            r[cle] = json.loads(valeur)
        except ValueError:
            pass
    return r


def reglages():
    """Relus à chaque requête (une toute petite requête SQL) : une modification est prise
    en compte tout de suite, même avec plusieurs processus gunicorn."""
    if "reglages" not in g:
        g.reglages = lire_reglages(db())
    return g.reglages


def ecrire_reglages(con, **valeurs):
    con.executemany("INSERT INTO parametres(cle, valeur) VALUES (?, ?) "
                    "ON CONFLICT(cle) DO UPDATE SET valeur=excluded.valeur",
                    [(k, json.dumps(v, ensure_ascii=False)) for k, v in valeurs.items()])
    g.pop("reglages", None)


def verrouiller_reglages(con):
    """Avant de lire puis réécrire un réglage (ex. ajouter une commune à la liste) :
    prend le verrou d'écriture de la base et relit les réglages. Deux administrateurs qui
    modifient en même temps ne s'écrasent plus : le second attend et part du résultat du
    premier."""
    if con.in_transaction:
        con.commit()
    con.execute("BEGIN IMMEDIATE")
    g.pop("reglages", None)
    return reglages()


def nb_admins(con):
    return con.execute("SELECT COUNT(*) FROM utilisateurs WHERE role='admin' AND actif=1").fetchone()[0]


def est_installe(r=None):
    """Installé = des communes et au moins un administrateur."""
    if "installe" not in g:
        g.installe = bool((r or reglages())["communes"]) and nb_admins(db()) > 0
    return g.installe


VOYELLES = tuple("AEIOUYÂÉÈÊÎÔÛaeiouyâéèêîôû")


def de(nom):
    """« de Brest », « d'Angers », « du Mans », « des Sables-d'Olonne »."""
    for article, contraction in (("Le ", "du "), ("Les ", "des ")):
        if nom.startswith(article):
            return contraction + nom[len(article):]
    if nom.startswith(("La ", "L'", "L’")):
        return "de " + nom
    return ("d'" if nom.startswith(VOYELLES) else "de ") + nom


def a(nom):
    """« à Brest », « au Mans », « aux Sables-d'Olonne »."""
    for article, contraction in (("Le ", "au "), ("Les ", "aux ")):
        if nom.startswith(article):
            return contraction + nom[len(article):]
    return "à " + nom


def textes(r=None):
    """Libellés de la page qui dépendent du secteur (une ou plusieurs communes)."""
    r = r or reglages()
    communes = r["communes"]
    seule = communes[0]["nom"] if len(communes) == 1 else ""
    return {"ici": seule or "Secteur",                       # bouton « 📍 Brest »
            "hors": "hors " + de(seule) if seule else "hors secteur",
            "dans": a(seule) if seule else "dans le secteur"}


def centre_carte(r=None):
    r = r or reglages()
    pts = [(c["lat"], c["lon"]) for c in r["communes"]
           if c.get("lat") is not None and c.get("lon") is not None]
    if not pts:
        return CENTRE_FRANCE
    return [round(sum(p[0] for p in pts) / len(pts), 5),
            round(sum(p[1] for p in pts) / len(pts), 5)]


def code_installation():
    """Code demandé par l'assistant : seule la personne qui a lancé le logiciel le voit
    (dans le terminal et dans data/code_installation.txt). Sans lui, un inconnu qui
    trouverait le site avant la caserne pourrait le configurer à sa place."""
    try:
        with open(CODE_INSTALLATION) as f:
            return f.read().strip()
    except FileNotFoundError:
        pass
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"        # sans 0/O ni 1/I
    code = "-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3))
    try:
        fd = os.open(CODE_INSTALLATION, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:                               # créé au même moment par un autre processus
        return code_installation()
    with os.fdopen(fd, "w") as f:
        f.write(code)
    return code


def annoncer_installation():
    con = sqlite3.connect(DB)
    try:
        r = lire_reglages(con)
        installe = bool(r["communes"]) and nb_admins(con) > 0
    finally:
        con.close()
    if not installe:
        print(f"\n  ===> Première installation : ouvrez le site et saisissez le code "
              f"{code_installation()}\n       (il est aussi dans {CODE_INSTALLATION})\n",
              flush=True)


annoncer_installation()


def une_adresse(con, aid):
    r = con.execute(f"SELECT {CHAMPS} FROM adresses WHERE id=?", (aid,)).fetchone()
    return dict(r) if r else None


def libelle_logement(batiment, etage, appartement):
    """Ex. « Bât A · Ét. 3 · Apt 12 » ; chaîne vide pour une maison ou l'immeuble entier."""
    morceaux = [("Bât " + batiment) if batiment else "", ("Ét. " + etage) if etage else "",
                ("Apt " + appartement) if appartement else ""]
    return " · ".join(m for m in morceaux if m)


def recalculer_logement(con, lid):
    """Statut du logement = son dernier passage. Un logement sans passage est supprimé."""
    dernier = con.execute(
        "SELECT statut, date, commentaire FROM passages WHERE logement_id=? "
        f"{ORDRE_PASSAGE} LIMIT 1", (lid,)).fetchone()
    if not dernier:
        con.execute("DELETE FROM logements WHERE id=?", (lid,))
        return
    cal, total = con.execute(
        "SELECT COALESCE(SUM(calendriers), 0), COALESCE(SUM(montant), 0) "
        "FROM passages WHERE logement_id=?", (lid,)).fetchone()
    con.execute("UPDATE logements SET statut=?, calendriers=?, montant=?, commentaire=?, "
                "maj=? WHERE id=?", (dernier["statut"], cal, total, dernier["commentaire"],
                                     dernier["date"], lid))


def etats_entreprises(con, aid):
    """Statut de chaque entreprise de l'adresse (= son dernier passage), si l'adresse en
    compte au moins deux ; liste vide sinon (une seule entreprise = un passage normal)."""
    if con.execute("SELECT COUNT(DISTINCT cle_nom) FROM entreprises WHERE adresse_id=?",
                   (aid,)).fetchone()[0] < 2:
        return []
    return [r[0] for r in con.execute(
        "SELECT e.statut FROM entreprises e WHERE e.adresse_id=? AND e.id = ("
        "SELECT e2.id FROM entreprises e2 WHERE e2.adresse_id = e.adresse_id "
        "AND e2.cle_nom = e.cle_nom ORDER BY e2.date DESC, e2.id DESC LIMIT 1)", (aid,))]


def recalculer(con, aid):
    """Calendriers et montant = totaux de tous les passages de l'adresse.
    Plusieurs entreprises à l'adresse : comme un immeuble, orange tant qu'une entreprise
    (ou un logement) est à repasser, sinon vert s'il y a eu une vente, rouge sinon.
    Maison : statut = dernier passage.
    Immeuble : orange tant qu'un logement est à repasser, sinon vert s'il y a eu une
    vente, rouge si tous ont refusé. Le dernier passage « immeuble entier » compte
    aussi, sauf un « repasser » (porte fermée) suivi de passages dans les logements."""
    dernier = con.execute(
        "SELECT p.statut, p.date, p.commentaire, l.batiment, l.etage, l.appartement "
        f"FROM {PASSAGES_ADRESSE} p LEFT JOIN logements l ON l.id = p.logement_id "
        "WHERE p.adresse_id=? ORDER BY p.date DESC, p.id DESC LIMIT 1", (aid,)).fetchone()
    if not dernier:
        con.execute("UPDATE adresses SET statut='pas fait', calendriers=0, "
                    "montant=0, commentaire='', maj=NULL WHERE id=?", (aid,))
        return
    cal, total = con.execute(
        "SELECT COALESCE(SUM(calendriers), 0), COALESCE(SUM(montant), 0) "
        f"FROM {PASSAGES_ADRESSE} WHERE adresse_id=?", (aid,)).fetchone()
    statut, commentaire = dernier["statut"], dernier["commentaire"]
    ents = etats_entreprises(con, aid)
    # Avec plusieurs entreprises, elles comptent à part (ents) et non comme « immeuble entier »
    source = "passages" if ents else PASSAGES_ADRESSE
    immeuble = con.execute("SELECT type FROM adresses WHERE id=?", (aid,)).fetchone()[0] == "immeuble"
    if ents and not immeuble:
        habitant = con.execute(f"SELECT statut FROM passages WHERE adresse_id=? {ORDRE_PASSAGE} "
                               "LIMIT 1", (aid,)).fetchone()
        etats = ents + ([habitant[0]] if habitant else [])
        statut = next((s for s in PRIORITE_IMMEUBLE if s in etats), "pas fait")
    if immeuble:
        etats = ents + [r[0] for r in con.execute(
            "SELECT statut FROM logements WHERE adresse_id=?", (aid,))]
        entier = con.execute(
            f"SELECT id, date, statut FROM {source} WHERE adresse_id=? "
            "AND logement_id IS NULL "
            f"{ORDRE_PASSAGE} LIMIT 1", (aid,)).fetchone()
        dernier_logement = con.execute(
            "SELECT id, date FROM passages WHERE adresse_id=? AND logement_id IS NOT NULL "
            f"{ORDRE_PASSAGE} LIMIT 1", (aid,)).fetchone()
        # « Repasser » sur l'immeuble entier (porte fermée) s'efface dès qu'on a pu entrer
        # dans les logements ; une vente ou un refus de l'immeuble entier compte toujours.
        if entier and (entier["statut"] != "repasser" or dernier_logement is None
                       or (entier["date"], entier["id"])
                       > (dernier_logement["date"], dernier_logement["id"])):
            etats.append(entier["statut"])
        statut = next((s for s in PRIORITE_IMMEUBLE if s in etats), "pas fait")
        lib = libelle_logement(dernier["batiment"], dernier["etage"], dernier["appartement"])
        if commentaire and not commentaire.startswith("Entreprise"):   # pas pour une entreprise
            commentaire = f"{lib or 'Immeuble entier'} : {commentaire}"
    con.execute("UPDATE adresses SET statut=?, calendriers=?, montant=?, "
                "commentaire=?, maj=? WHERE id=?",
                (statut, cal, total, commentaire, dernier["date"], aid))


# Le journal garde la trace d'une suppression (date, montant, pompier) sans les
# coordonnées des personnes : une demande d'effacement (RGPD) n'a pas à fouiller le journal.
CHAMPS_PERSONNELS = {"nom", "prenom", "telephone", "email", "adresse", "commentaire",
                     "contact_nom", "contact_prenom", "contact_email", "contact_tel", "uid"}


def sans_donnees_personnelles(d, garder=()):
    return {k: v for k, v in dict(d).items() if k not in CHAMPS_PERSONNELS or k in garder}


def journaliser(con, action, detail):
    """Garde une trace de ce qui est supprimé, quand et depuis quelle IP
    (l'IP est effacée au bout de 6 mois, voir entretien())."""
    u = g.get("utilisateur")
    con.execute("INSERT INTO journal(date, action, detail, ip, utilisateur) VALUES (?,?,?,?,?)",
                (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), action,
                 json.dumps(detail, ensure_ascii=False, default=str),
                 request.remote_addr or "", u["nom"] if u else ""))


# Limitation des essais ratés (mot de passe, code d'effacement), par adresse IP.
# Vérifier un mot de passe (scrypt) coûte volontairement cher en mémoire et en temps.
# Sans limite, une rafale de tentatives simultanées pourrait saturer un petit serveur
# (Raspberry Pi) : on n'en fait jamais plus de 2 à la fois.
CALCULS_MDP = threading.BoundedSemaphore(2)


class ServeurOccupe(Exception):
    pass


def verifier_secret(empreinte_stockee, saisi):
    """check_password_hash, limité en parallèle et en longueur de saisie."""
    if not CALCULS_MDP.acquire(timeout=10):
        raise ServeurOccupe()
    try:
        return check_password_hash(empreinte_stockee, str(saisi or "")[:200])
    finally:
        CALCULS_MDP.release()


ECHECS = OrderedDict()     # clé -> heures des échecs, de la plus ancienne clé à la plus récente
VERROU = threading.Lock()
FENETRE = 15 * 60          # secondes
MAX_CLES_ECHECS = 10_000


def bloque(cle, maximum, fenetre=FENETRE):
    maintenant = time.time()
    with VERROU:
        essais = [t for t in ECHECS.get(cle, []) if maintenant - t < fenetre]
        if essais:
            ECHECS[cle] = essais
        else:
            ECHECS.pop(cle, None)
        return len(essais) >= maximum


def noter_echec(cle):
    with VERROU:
        # Mémoire bornée : on oublie les clés les plus anciennes, jamais toutes d'un
        # coup (un attaquant ne peut plus remettre les compteurs à zéro avec 10 000 IP).
        while len(ECHECS) >= MAX_CLES_ECHECS and cle not in ECHECS:
            ECHECS.popitem(last=False)
        ECHECS.setdefault(cle, []).append(time.time())
        ECHECS.move_to_end(cle)


def cle_ip():
    """IP du visiteur ; en IPv6, le préfixe /64 (un abonné dispose de milliards d'adresses
    dans son /64 : compter adresse par adresse ne limiterait rien)."""
    ip = request.remote_addr or "?"
    if ":" in ip:
        try:
            return str(ipaddress.ip_network(ip + "/64", strict=False))
        except ValueError:
            pass
    return ip


# Politique de sécurité du contenu (CSP) : le navigateur n'exécute que les scripts du
# site lui-même (static/) et les blocs <script> qui portent le « nonce » tiré au hasard pour
# cette page. Un script injecté (XSS) n'a pas ce nonce : il est bloqué. Les seules images
# extérieures autorisées sont les tuiles du Plan IGN.
TUILES_HOTE = "https://data.geopf.fr"


@app.before_request
def tirer_nonce():
    g.nonce = secrets.token_urlsafe(16)


@app.context_processor
def nonce_pour_les_pages():
    return {"nonce": g.get("nonce", ""), "code_source": CODE_SOURCE, "version": VERSION}


def politique_contenu():
    return ("default-src 'self'; "
            f"script-src 'self' 'nonce-{g.get('nonce', '')}'; "
            "style-src 'self' 'unsafe-inline'; "
            f"img-src 'self' data: {TUILES_HOTE}; "
            "connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; "
            "form-action 'self'; frame-ancestors 'none'")


# En-têtes de sécurité sur toutes les réponses
@app.after_request
def entetes(r):
    h = r.headers
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("X-Frame-Options", "DENY")
    if r.mimetype == "text/html":
        h.setdefault("Content-Security-Policy", politique_contenu())
    # Les autres sites (IGN pour les tuiles) ne reçoivent pas l'adresse du site
    h.setdefault("Referrer-Policy", "same-origin")
    h.setdefault("Permissions-Policy", "geolocation=(self), camera=(), microphone=()")
    h.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    if request.is_secure:
        h.setdefault("Strict-Transport-Security", "max-age=31536000")
    if request.path == "/export.xlsx":
        h["Cache-Control"] = "no-store"
    elif request.path.startswith("/api/"):
        h.setdefault("Cache-Control", "private, no-cache")
    return r


# Diagnostic des lenteurs : durée de traitement dans l'en-tête Server-Timing (lu par la page)
# et dans le journal (sudo journalctl -u calendrier) au-delà d'une seconde.
@app.before_request
def demarrer_chrono():
    g.debut = time.perf_counter()


@app.after_request
def arreter_chrono(r):
    debut = g.get("debut")
    if debut is None:
        return r
    total = (time.perf_counter() - debut) * 1000
    ecriture = g.get("ecriture", 0) * 1000
    r.headers["Server-Timing"] = f"app;dur={total:.0f}, disque;dur={ecriture:.0f}"
    if total > 1000:
        app.logger.warning("Requête lente : %s %s en %.0f ms (dont écriture disque %.0f ms)",
                           request.method, request.path, total, ecriture)
    return r


# Refuse toute requête qui modifie des données si elle ne vient pas du site
# lui-même (attaque « CSRF » : un autre site qui ferait agir le navigateur d'un pompier
# connecté). Sans réglage : l'origine doit correspondre à l'adresse du site.
# CAL_ORIGINE permet d'imposer l'adresse exacte (ex. https://calendrier.exemple.fr).
def origine_de(url):
    p = urllib.parse.urlsplit(url or "")
    return f"{p.scheme}://{p.netloc}".lower() if p.scheme and p.netloc else ""


@app.before_request
def verifier_origine():
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return None
    origine = request.headers.get("Origin", "")
    if not origine or origine == "null":           # repli : en-tête Referer
        origine = origine_de(request.headers.get("Referer"))
    else:
        origine = origine_de(origine)
    if ORIGINE:
        accepte = origine == ORIGINE.lower()
    else:
        accepte = bool(origine) and urllib.parse.urlsplit(origine).netloc == request.host.lower()
    if not accepte:
        app.logger.warning("Requête refusée : %s %s, origine « %s », site « %s »",
                           request.method, request.path, origine or "absente",
                           ORIGINE or request.host)
        if request.path.startswith("/api/"):
            return jsonify(erreur="Requête refusée : elle ne vient pas de ce site"), 403
        return "Requête refusée : elle ne vient pas de ce site", 403
    return None


# Erreurs renvoyées en JSON pour l'API, sans détail technique
@app.errorhandler(ServeurOccupe)
def serveur_occupe(_e):
    if request.path.startswith("/api/"):
        return jsonify(erreur="Serveur occupé : réessayez dans quelques secondes"), 503
    return "Serveur occupé : réessayez dans quelques secondes", 503


@app.errorhandler(Exception)
def gerer_erreur(e):
    if isinstance(e, HTTPException):
        if not request.path.startswith("/api/"):
            return e
        message = ("Fichier trop volumineux" if e.code == 413 else e.description)
        return jsonify(erreur=message), e.code
    app.logger.exception("Erreur non gérée sur %s", request.path)
    if request.path.startswith("/api/"):
        return jsonify(erreur="Erreur interne du serveur"), 500
    return "Erreur interne du serveur", 500


def corps_json():
    """Le corps JSON de la requête ; vide s'il est absent, illisible ou d'une autre forme."""
    d = request.get_json(silent=True)
    return d if isinstance(d, dict) else {}


@app.errorhandler(OverflowError)
def nombre_trop_grand(_e):
    """Nombre infini, ou trop grand pour la base (montant, identifiant…)."""
    return jsonify(erreur="Valeur invalide"), 400


# Tant que l'assistant n'a pas été rempli, seules ses pages sont accessibles
OUVERT_AVANT_INSTALLATION = ("/installation", "/api/installation/", "/api/communes", "/static/")


@app.before_request
def exiger_installation():
    if request.path.startswith(OUVERT_AVANT_INSTALLATION) or est_installe():
        return None
    if request.path.startswith("/api/"):
        return jsonify(erreur="Le logiciel n'est pas encore installé"), 409
    return redirect(url_for("installation"))


# ---------- Comptes nominatifs, sessions côté serveur, droits ----------
# Chaque pompier a son compte (identifiant + mot de passe). L'administrateur crée les comptes
# avec un mot de passe provisoire, que le pompier remplace à sa première connexion.
# Deux rôles : « pompier » (saisit dans ses tournées, voit les statistiques générales) et
# « admin » (tout : comptes, tournées, réglages, export, bilans, RGPD).
DUREE_SESSION = 30 * 24 * 3600            # 30 jours
ALPHABET_PROVISOIRE = "abcdefghjkmnpqrstuvwxyz23456789"     # sans l/1 ni o/0
# Refusés tels quels (minuscules, sans espaces) : les premiers essayés par un attaquant
MOTS_DE_PASSE_COURANTS = {
    "motdepasse", "motdepasse1", "motdepasse123", "azertyuiop", "azertyuiop1", "1234567890",
    "0123456789", "123456789a", "qwertyuiop", "password12", "password123", "pompiers123",
    "pompier123", "calendrier", "calendrier1", "calendrier2026", "calendrier2027",
    "sapeurpompier", "sapeurspompiers", "pompierpompier", "aaaaaaaaaa", "soleil1234",
    "bonjour1234", "doudou1234", "loulou1234", "chouchou12", "marseille13", "jetaime123",
}
# Empreinte d'un mot de passe que personne ne connaît : un identifiant inconnu coûte le même
# temps de calcul qu'un vrai (on ne peut pas deviner les identifiants au chronomètre).
LEURRE = generate_password_hash(secrets.token_hex(16))


def horodatage_serveur():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def empreinte_jeton(jeton):
    return hashlib.sha256(jeton.encode()).hexdigest()


def mot_de_passe_provisoire():
    """Ex. « kf7p-3wqa-m9tz » : 12 caractères tirés au hasard (environ 59 bits)."""
    return "-".join("".join(secrets.choice(ALPHABET_PROVISOIRE) for _ in range(4))
                    for _ in range(3))


def identifiant_libre(con, nom):
    """« DUPONT Jean » -> « dupont.jean » (« dupont.jean2 » s'il est déjà pris)."""
    base = re.sub(r"[^a-z0-9]+", ".", sans_accents(nom)).strip(".")[:30] or "pompier"
    ident, n = base, 1
    while con.execute("SELECT 1 FROM utilisateurs WHERE identifiant=?", (ident,)).fetchone():
        n += 1
        ident = f"{base}{n}"
    return ident


def valider_mot_de_passe(mdp, nom="", identifiant=""):
    """Mot de passe choisi par une personne (ValueError s'il ne convient pas)."""
    mdp = str(mdp or "")
    if len(mdp) < LONGUEUR_MIN_SECRET:
        raise ValueError(f"Mot de passe : {LONGUEUR_MIN_SECRET} caractères minimum")
    if len(mdp) > 200:
        raise ValueError("Mot de passe : 200 caractères maximum")
    plat = re.sub(r"\s+", "", mdp.lower())
    if plat in MOTS_DE_PASSE_COURANTS or len(set(plat)) < 4:
        raise ValueError("Mot de passe trop courant : choisissez une petite phrase")
    for x in (nom, identifiant):
        x = re.sub(r"[^a-z0-9]", "", sans_accents(x))
        if len(x) >= 4 and x in re.sub(r"[^a-z0-9]", "", sans_accents(mdp)):
            raise ValueError("Le mot de passe ne doit pas contenir votre nom ni votre identifiant")
    return mdp


def creer_utilisateur(con, nom, role="pompier", identifiant=None, mdp=None):
    """Crée un compte. Sans mdp : mot de passe provisoire (renvoyé, à remettre à la personne).
    Renvoie (id, identifiant, mot de passe provisoire ou None). ValueError si le nom est pris."""
    nom = texte(nom, 40)
    if not nom:
        raise ValueError("Indiquez le nom")
    if role not in ROLES:
        raise ValueError("Rôle inconnu")
    if con.execute("SELECT 1 FROM utilisateurs WHERE nom=?", (nom,)).fetchone():
        raise ValueError(f"Il existe déjà un compte « {nom} »")
    if identifiant:
        identifiant = texte(identifiant, 40).lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{1,39}", identifiant):
            raise ValueError("Identifiant : lettres sans accents, chiffres, points ou tirets")
        if con.execute("SELECT 1 FROM utilisateurs WHERE identifiant=?", (identifiant,)).fetchone():
            raise ValueError("Cet identifiant est déjà pris")
    else:
        identifiant = identifiant_libre(con, nom)
    provisoire = None if mdp else mot_de_passe_provisoire()
    cur = con.execute("INSERT INTO utilisateurs(nom, identifiant, role, mdp, doit_changer, cree) "
                      "VALUES (?,?,?,?,?,?)",
                      (nom, identifiant, role, generate_password_hash(mdp or provisoire),
                       0 if mdp else 1, horodatage_serveur()))
    return cur.lastrowid, identifiant, provisoire


def ouvrir_session(con, uid):
    """Nouvelle session pour ce compte : jeton aléatoire dans le cookie (signé), empreinte en base."""
    jeton = secrets.token_urlsafe(32)
    maintenant = horodatage_serveur()
    con.execute("INSERT INTO sessions(jeton, utilisateur_id, cree, vu, expire, appareil) "
                "VALUES (?,?,?,?,?,?)", (empreinte_jeton(jeton), uid, maintenant, maintenant,
                                         time.time() + DUREE_SESSION,
                                         texte(request.headers.get("User-Agent"), 120)))
    con.execute("DELETE FROM sessions WHERE expire < ?", (time.time(),))
    session.clear()
    session.permanent = True
    session["sid"] = jeton
    g.pop("utilisateur", None)


def fermer_sessions(con, uid, sauf_courante=False):
    """Déconnecte tous les téléphones de ce compte (sauf, au choix, celui qui fait la demande)."""
    courant = session.get("sid") if sauf_courante else None
    if courant:
        con.execute("DELETE FROM sessions WHERE utilisateur_id=? AND jeton<>?",
                    (uid, empreinte_jeton(courant)))
    else:
        con.execute("DELETE FROM sessions WHERE utilisateur_id=?", (uid,))


def utilisateur_courant():
    """Le compte connecté (dict, sans l'empreinte du mot de passe), ou None."""
    if "utilisateur" in g:
        return g.utilisateur
    g.utilisateur = None
    jeton = session.get("sid")
    if not isinstance(jeton, str) or not jeton:
        return None
    con = db()
    r = con.execute("SELECT s.id AS session_id, s.vu, s.expire, u.id, u.nom, u.identifiant, "
                    "u.role, u.doit_changer FROM sessions s JOIN utilisateurs u "
                    "ON u.id = s.utilisateur_id WHERE s.jeton=? AND u.actif=1",
                    (empreinte_jeton(jeton),)).fetchone()
    if not r or r["expire"] < time.time():
        return None
    if r["vu"] < (datetime.now() - timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S"):
        con.execute("UPDATE sessions SET vu=? WHERE id=?", (horodatage_serveur(), r["session_id"]))
        con.commit()
    g.utilisateur = {k: r[k] for k in ("id", "nom", "identifiant", "role", "doit_changer")}
    return g.utilisateur


def est_admin():
    return (utilisateur_courant() or {}).get("role") == "admin"


# Pages et API permises avec un mot de passe provisoire (tout le reste attend le changement)
PERMIS_MOT_DE_PASSE_PROVISOIRE = {"page_mot_de_passe", "logout", "moi"}


def connecte(f):
    @wraps(f)
    def verif(*a, **k):
        u = utilisateur_courant()
        if not u:
            if request.path.startswith("/api/"):
                return jsonify(erreur="Session expirée, reconnectez-vous"), 401
            return redirect(url_for("login"))
        if u["doit_changer"] and f.__name__ not in PERMIS_MOT_DE_PASSE_PROVISOIRE:
            if request.path.startswith("/api/"):
                return jsonify(erreur="Choisissez d'abord votre mot de passe", changer=True), 403
            return redirect(url_for("page_mot_de_passe"))
        return f(*a, **k)
    return verif


def admin(f):
    """À placer sous @connecte : réservé au rôle administrateur."""
    @wraps(f)
    def verif(*a, **k):
        if not est_admin():
            return jsonify(erreur="Réservé à l'administrateur", admin=True), 403
        return f(*a, **k)
    return verif


def installateur_ou_connecte(f):
    """Pendant l'installation (code saisi) ou, ensuite, pour une personne connectée."""
    @wraps(f)
    def verif(*a, **k):
        if est_installe():
            u = utilisateur_courant()
            if u and not u["doit_changer"]:
                return f(*a, **k)
        elif session.get("installation"):
            return f(*a, **k)
        return jsonify(erreur="Session expirée, reconnectez-vous"), 401
    return verif


def noms_pompiers(con=None):
    """Noms des comptes actifs, par ordre alphabétique."""
    return [r[0] for r in (con or db()).execute(
        "SELECT nom FROM utilisateurs WHERE actif=1 ORDER BY nom COLLATE NOCASE")]


# ---------- Ce qu'un pompier peut faire : saisir dans SES tournées ----------
# Une adresse sans tournée, ou dont la tournée n'a encore aucun membre, reste ouverte à tous.
def tournee_de_adresse(con, aid):
    r = con.execute("SELECT COALESCE((SELECT tournee_id FROM tournee_adresses WHERE adresse_id=a.id), "
                    "(SELECT tournee_id FROM tournee_voies v WHERE v.commune=a.commune "
                    "AND v.voie=a.voie)) FROM adresses a WHERE a.id=?", (aid,)).fetchone()
    return r[0] if r else None


def refus_saisie(con, aid):
    """None si le compte connecté peut saisir à cette adresse, sinon la réponse d'erreur."""
    u = utilisateur_courant()
    if u["role"] == "admin" or aid is None:
        return None
    tid = tournee_de_adresse(con, aid)
    if tid is None:
        return None
    membres = {r[0] for r in con.execute(
        "SELECT utilisateur_id FROM tournee_membres WHERE tournee_id=?", (tid,))}
    if not membres or u["id"] in membres:
        return None
    nom = con.execute("SELECT nom FROM tournees WHERE id=?", (tid,)).fetchone()[0]
    return jsonify(erreur=f"Adresse de la tournée « {nom} » : vous pouvez la consulter, pas y "
                          "saisir (demandez à l'administrateur de vous y ajouter)"), 403


DELAI_ANNULATION = timedelta(minutes=15)


def refus_suppression(ligne):
    """Un pompier annule SA saisie dans les 15 minutes ; au-delà, seul l'administrateur
    supprime (la remise de caisse a pu être faite). None = autorisé."""
    u = utilisateur_courant()
    if u["role"] == "admin":
        return None
    try:
        recu = datetime.strptime(ligne["recu_le"] or "", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        recu = None
    if ligne["vendeur"] == u["nom"] and recu and datetime.now() - recu <= DELAI_ANNULATION:
        return None
    return jsonify(erreur="Seul l'administrateur peut supprimer cette saisie (vous pouvez "
                          "annuler les vôtres pendant 15 minutes)"), 403


COLLEGUE = "un collègue"


def masquer_vendeur(lignes):
    """Un pompier voit les ventes des autres (totaux, historique), mais pas qui les a faites :
    sinon il pourrait refaire les totaux de chacun. Le nom reste sur les passages sans vente."""
    if not est_admin():
        for x in lignes:
            if x.get("statut", "vendu") == "vendu" and x["vendeur"] != g.utilisateur["nom"]:
                x["vendeur"] = COLLEGUE
    return lignes


def refus_rejeu(ligne):
    """Saisie déjà reçue (même uid) : seuls son auteur et l'administrateur peuvent la relire."""
    if est_admin() or ligne["vendeur"] == g.utilisateur["nom"]:
        return None
    return jsonify(erreur="Saisie déjà enregistrée par une autre personne"), 409


# ---------- Connexion, déconnexion, mot de passe ----------
# Appareil reconnu : après une connexion réussie, le navigateur garde un cookie signé propre à ce
# compte. Trop d'erreurs venues d'ailleurs ferment la connexion aux appareils inconnus, mais pas à
# celui-ci : un inconnu ne peut pas empêcher un pompier d'utiliser son téléphone habituel.
# Ce cookie ne connecte pas : le mot de passe reste demandé.
COOKIE_APPAREIL = app.config["SESSION_COOKIE_NAME"] + "-appareil"
DUREE_APPAREIL = 365 * 24 * 3600
SIGNATURE_APPAREIL = URLSafeTimedSerializer(app.secret_key, salt="appareil-reconnu")


def appareil_reconnu(uid):
    """Numéro de cet appareil s'il s'est déjà connecté à ce compte, sinon None."""
    try:
        compte, numero = SIGNATURE_APPAREIL.loads(request.cookies.get(COOKIE_APPAREIL, ""),
                                                  max_age=DUREE_APPAREIL)
    except (BadData, TypeError, ValueError):
        return None
    return numero if compte == uid else None


def retenir_appareil(reponse, uid):
    reponse.set_cookie(COOKIE_APPAREIL, SIGNATURE_APPAREIL.dumps([uid, secrets.token_hex(8)]),
                       max_age=DUREE_APPAREIL, secure=app.config["SESSION_COOKIE_SECURE"],
                       httponly=True, samesite="Lax", path="/")
    return reponse


@app.route("/login", methods=["GET", "POST"])
def login():
    r = reglages()
    erreur, identifiant = None, ""
    if request.method == "POST":
        identifiant = texte(request.form.get("identifiant"), 40).lower()
        ip = cle_ip()
        con = db()
        u = con.execute("SELECT id, mdp FROM utilisateurs WHERE identifiant=? AND actif=1",
                        (identifiant,)).fetchone()
        appareil = appareil_reconnu(u["id"]) if u else None
        # Appareil reconnu : son propre compteur, 5 essais. Sinon : par IP (ou /64 en IPv6), par
        # compte depuis cette IP, et par compte depuis toutes les IP. Un pompier qui se trompe ne
        # bloque pas la caserne ; des essais venus d'ailleurs ne bloquent pas son téléphone.
        if appareil:
            cles = ((f"login-appareil:{appareil}", 5, FENETRE),)
        else:
            cles = (("login-ip:" + ip, 30, FENETRE), (f"login:{identifiant}|{ip}", 5, FENETRE),
                    ("login-compte:" + identifiant, 20, 3600))
        if any(bloque(c, n, f) for c, n, f in cles):
            return render_template("login.html", titre=r["titre"], caserne=r["caserne"],
                                   identifiant=identifiant,
                                   erreur="Trop d'essais : réessayez plus tard"), 429
        ok = verifier_secret(u["mdp"] if u else LEURRE, request.form.get("mdp", ""))
        if u and ok:
            con.execute("UPDATE utilisateurs SET derniere_connexion=? WHERE id=?",
                        (horodatage_serveur(), u["id"]))
            ouvrir_session(con, u["id"])
            con.commit()
            return retenir_appareil(redirect(url_for("index")), u["id"])
        for c, _, _ in cles:
            noter_echec(c)
        erreur = "Identifiant ou mot de passe incorrect"
    return render_template("login.html", titre=r["titre"], caserne=r["caserne"],
                           identifiant=identifiant, erreur=erreur)


@app.post("/logout")
def logout():
    """En POST (un lien piégé ne peut plus déconnecter) ; la session est détruite sur
    le serveur : le cookie, même copié, ne sert plus à rien."""
    jeton = session.get("sid")
    if isinstance(jeton, str):
        con = db()
        con.execute("DELETE FROM sessions WHERE jeton=?", (empreinte_jeton(jeton),))
        con.commit()
    session.clear()
    return redirect(url_for("login"))


def changer_mdp(con, u, ancien, nouveau, confirmation, exiger_ancien=True):
    """Change le mot de passe du compte u (dict). ValueError avec un message sinon."""
    if exiger_ancien:
        cle = f"mdp:{u['id']}|{cle_ip()}"
        if bloque(cle, 5):
            raise ValueError("Trop d'essais : réessayez dans 15 minutes")
        actuel = con.execute("SELECT mdp FROM utilisateurs WHERE id=?", (u["id"],)).fetchone()[0]
        if not verifier_secret(actuel, ancien):
            noter_echec(cle)
            raise ValueError("Mot de passe actuel incorrect")
    nouveau = valider_mot_de_passe(nouveau, u["nom"], u["identifiant"])
    if nouveau != str(confirmation or ""):
        raise ValueError("Les deux mots de passe ne sont pas identiques")
    actuel = con.execute("SELECT mdp FROM utilisateurs WHERE id=?", (u["id"],)).fetchone()[0]
    if check_password_hash(actuel, nouveau):
        raise ValueError("Choisissez un mot de passe différent de l'actuel")
    con.execute("UPDATE utilisateurs SET mdp=?, doit_changer=0 WHERE id=?",
                (generate_password_hash(nouveau), u["id"]))
    fermer_sessions(con, u["id"], sauf_courante=True)     # les autres téléphones sont déconnectés
    journaliser(con, "mot de passe changé", {"compte": u["nom"]})
    con.commit()
    g.pop("utilisateur", None)


@app.route("/mot-de-passe", methods=["GET", "POST"])
@connecte
def page_mot_de_passe():
    """Choix du mot de passe (obligatoire après un mot de passe provisoire)."""
    u, r = g.utilisateur, reglages()
    erreur = None
    if request.method == "POST":
        try:
            changer_mdp(db(), u, request.form.get("ancien", ""), request.form.get("nouveau", ""),
                        request.form.get("confirmation", ""), exiger_ancien=not u["doit_changer"])
            return redirect(url_for("index"))
        except ValueError as e:
            erreur = str(e)
    return render_template("mot_de_passe.html", titre=r["titre"], caserne=r["caserne"],
                           utilisateur=u, erreur=erreur, longueur_min=LONGUEUR_MIN_SECRET)


def mes_tournees(con, uid):
    """Tournées de ce compte, avec leur date prévue et les coéquipiers."""
    rows = con.execute("SELECT t.id, t.nom, t.date_prevue FROM tournees t JOIN tournee_membres m "
                       "ON m.tournee_id = t.id WHERE m.utilisateur_id=? "
                       "ORDER BY t.date_prevue = '', t.date_prevue, t.nom", (uid,)).fetchall()
    res = []
    for t in rows:
        avec = [r[0] for r in con.execute(
            "SELECT u.nom FROM tournee_membres m JOIN utilisateurs u ON u.id = m.utilisateur_id "
            "WHERE m.tournee_id=? AND m.utilisateur_id<>? ORDER BY u.nom COLLATE NOCASE",
            (t["id"], uid))]
        res.append({"id": t["id"], "nom": t["nom"], "date_prevue": t["date_prevue"], "avec": avec})
    return res


@app.get("/api/moi")
@connecte
def moi():
    con, u = db(), g.utilisateur
    return jsonify(**u, tournees=mes_tournees(con, u["id"]),
                   notifications=con.execute("SELECT COUNT(*) FROM abonnements_push WHERE "
                                             "utilisateur_id=?", (u["id"],)).fetchone()[0])


@app.post("/api/moi/mot-de-passe")
@connecte
def changer_mon_mot_de_passe():
    d = corps_json()
    try:
        changer_mdp(db(), g.utilisateur, d.get("ancien", ""), d.get("nouveau", ""),
                    d.get("confirmation", ""))
    except ValueError as e:
        return jsonify(erreur=str(e)), 400
    return jsonify(ok=True)


@app.post("/api/moi/deconnecter-partout")
@connecte
def deconnecter_partout():
    con = db()
    fermer_sessions(con, g.utilisateur["id"], sauf_courante=True)
    con.commit()
    return jsonify(ok=True)


@app.get("/")
@connecte
def index():
    r, u = reglages(), g.utilisateur
    return render_template("index.html", titre=r["titre"], caserne=r["caserne"],
                           statuts=STATUTS, couleurs=COULEURS, centre=centre_carte(r),
                           communes=[{"code": c["code"], "nom": c["nom"]} for c in r["communes"]],
                           textes=textes(r), paiements=r["paiements"],
                           recus_actifs=recus_actifs(r), moi=u,
                           perimetre=(r.get("perimetre") or {}).get("points"))


#  API adresses / passages
@app.get("/api/adresses")
@connecte
def adresses():
    rows = db().execute(f"SELECT {CHAMPS} FROM adresses {ORDRE}").fetchall()
    r = jsonify([dict(x) for x in rows])
    r.add_etag()                          # réponse 304 vide si rien n'a changé
    return r.make_conditional(request)


def liste_passages(con, aid):
    """Passages de l'adresse, y compris en entreprise (ent = 1, nom_entreprise).
    recu : statut du reçu par e-mail de ce passage (vide s'il n'y en a pas)."""
    rows = con.execute("SELECT * FROM (SELECT p.id, p.date, p.statut, p.calendriers, "
                       "p.montant, p.paiement, p.commentaire, p.vendeur, p.recu_le, p.logement_id, "
                       "l.batiment, l.etage, l.appartement, 0 AS ent, '' AS nom_entreprise, "
                       "(SELECT statut FROM recus WHERE origine='passage' AND ref_id=p.id) "
                       "AS recu FROM passages p LEFT JOIN logements l ON l.id = p.logement_id "
                       "WHERE p.adresse_id=? UNION ALL SELECT e.id, e.date, e.statut, "
                       "e.calendriers, e.montant, e.paiement, e.commentaire, e.vendeur, e.recu_le, NULL, "
                       "NULL, NULL, NULL, 1, e.nom, (SELECT statut FROM recus WHERE "
                       "origine='entreprise' AND ref_id=e.id) FROM entreprises e "
                       "WHERE e.adresse_id=?) ORDER BY date DESC, id DESC",
                       (aid, aid)).fetchall()
    return masquer_vendeur([dict(r) for r in rows])


def liste_logements(con, aid):
    rows = con.execute(f"SELECT {CHAMPS_LOGEMENT} FROM logements WHERE adresse_id=? "
                       f"{ORDRE_LOGEMENT}", (aid,)).fetchall()
    return [dict(r) for r in rows]


@app.get("/api/adresse/<int:aid>/passages")
@connecte
def passages_adresse(aid):
    return jsonify(liste_passages(db(), aid))


@app.get("/api/adresse/<int:aid>/logements")
@connecte
def logements_adresse(aid):
    return jsonify(liste_logements(db(), aid))


# Saisies faites hors ligne : identifiant unique et heure de saisie fournis par le téléphone
UID_VALIDE = re.compile(r"[0-9A-Za-z-]{8,64}")
FORMAT_DATE = "%Y-%m-%d %H:%M"


def identifiant(d):
    uid = str(d.get("uid") or "")
    return uid if UID_VALIDE.fullmatch(uid) else None


def horodatage(d):
    """Heure de la saisie sur le téléphone si elle est plausible (48 dernières heures : une
    saisie gardée hors ligne pendant un week-end), sinon heure du serveur. Au-delà, une
    vente pourrait être antidatée dans un bilan déjà signé. L'heure de réception par le serveur
    est gardée à part (colonne recu_le)."""
    maintenant = datetime.now()
    try:
        t = datetime.strptime(str(d.get("date") or ""), FORMAT_DATE)
    except ValueError:
        return maintenant.strftime(FORMAT_DATE)
    if maintenant - timedelta(hours=48) <= t <= maintenant + timedelta(minutes=5):
        return t.strftime(FORMAT_DATE)
    return maintenant.strftime(FORMAT_DATE)


def reponse_passage(con, aid, lid, deja=False):
    """Tout ce dont la page a besoin après un passage, en un seul aller-retour."""
    return jsonify(adresse=une_adresse(con, aid), logement_id=lid, deja=deja,
                   passages=liste_passages(con, aid), logements=liste_logements(con, aid))


@app.post("/api/adresse/<int:aid>/type")
@connecte
def changer_type(aid):
    d = corps_json()
    nouveau = d.get("type")
    if nouveau not in TYPES:
        return jsonify(erreur="Type inconnu"), 400
    con = db()
    a = une_adresse(con, aid)
    if not a:
        return jsonify(erreur="Adresse introuvable"), 404
    if (refus := refus_saisie(con, aid)):
        return refus
    if nouveau == "maison" and a["nb_logements"]:
        return jsonify(erreur="Cet immeuble a des logements enregistrés : supprimez d'abord "
                              "leurs passages pour le repasser en maison"), 409
    con.execute("UPDATE adresses SET type=? WHERE id=?", (nouveau, aid))
    recalculer(con, aid)
    con.commit()
    return jsonify(adresse=une_adresse(con, aid))


def champ_logement(v):
    return " ".join(str(v or "").split())[:20]


def texte(v, longueur):
    """Texte d'une ligne, espaces superflus retirés, longueur limitée."""
    return " ".join(str(v or "").split())[:longueur]


# ---------- Reçus par e-mail ----------
# L'administrateur règle dans ⚙️ Réglages la boîte mail d'envoi (celle de la caserne ou de
# l'amicale : Gmail, Outlook, Orange…, via SMTP). Quand une vente porte une adresse e-mail,
# un reçu part en arrière-plan : la saisie du pompier n'attend jamais l'envoi.
# Ce n'est PAS un reçu fiscal : un calendrier est une contrepartie, l'achat n'ouvre pas
# droit à réduction d'impôt (le reçu le dit).
EMAIL_VALIDE = re.compile(r"[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,}")
HOTE_VALIDE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")
LIMITE_RECUS_24H = 400        # sous la limite de Gmail (500/jour) : protège la boîte d'envoi
COURRIEL_DEFAUT = {"actif": False, "serveur": "", "port": 587, "securite": "starttls",
                   "identifiant": "", "expediteur": "", "nom_expediteur": "", "message": "",
                   "mdp_chiffre": ""}
# Clé propre au chiffrement du mot de passe de la boîte mail, tirée de la clé secrète.
# Il n'est jamais stocké en clair dans la base (ni dans ses sauvegardes) ni réaffiché.
CLE_COURRIEL = hmac.new(app.secret_key.encode(), b"courriel", hashlib.sha256).digest()


# Chiffrement standard Fernet (AES-128-CBC + HMAC-SHA256, bibliothèque cryptography).
FERNET_COURRIEL = Fernet(base64.urlsafe_b64encode(CLE_COURRIEL))


def chiffrer(t):
    return FERNET_COURRIEL.encrypt(t.encode()).decode()


def dechiffrer(t):
    """ValueError si le texte a été modifié ou si la clé secrète a changé."""
    try:
        return FERNET_COURRIEL.decrypt((t or "").encode()).decode()
    except InvalidToken:
        raise ValueError("Mot de passe de la boîte mail illisible : saisissez-le à nouveau") from None


def config_courriel(r=None):
    return {**COURRIEL_DEFAUT, **((r or reglages()).get("courriel") or {})}


def recus_actifs(r=None):
    c = config_courriel(r)
    return bool(c["actif"] and c["serveur"] and c["expediteur"])


def email_vente(v):
    """Adresse e-mail facultative d'une vente : vide, ou valide (sinon ValueError)."""
    e = texte(v, 100)
    if e and not EMAIL_VALIDE.fullmatch(e):
        raise ValueError("Adresse e-mail invalide")
    return e


RECUS_PAR_HEURE = 30           # par compte : au-delà, la vente est gardée sans reçu


def creer_recu(con, origine, ref_id, email):
    """Enregistre un reçu à envoyer (avant le commit de la vente). Renvoie son id, ou None si
    ce compte a déjà demandé RECUS_PAR_HEURE reçus dans l'heure (boîte mail protégée)."""
    u = g.get("utilisateur")
    if u:
        cle = f"recus:{u['id']}"
        if bloque(cle, RECUS_PAR_HEURE, 3600):
            app.logger.warning("Reçu non créé : limite horaire atteinte pour un compte")
            return None
        noter_echec(cle)                       # (compteur générique : ici, un reçu demandé)
    cur = con.execute("INSERT OR IGNORE INTO recus(date, origine, ref_id, email) "
                      "VALUES (?,?,?,?)", (datetime.now().strftime(FORMAT_DATE), origine,
                                           ref_id, email))
    if not cur.rowcount:
        return None
    rid = cur.lastrowid
    con.execute("UPDATE recus SET numero=? WHERE id=?", (f"R{datetime.now():%Y}-{rid:05d}", rid))
    return rid


EXECUTEUR, EXEC_VERROU = None, threading.Lock()


def programmer_recu(rid):
    """Envoi en arrière-plan (un seul envoi à la fois). En test : envoi immédiat."""
    global EXECUTEUR
    if not rid:
        return
    if app.config.get("RECUS_SYNCHRONES"):
        return traiter_recu(rid)
    with EXEC_VERROU:                         # créé dans le processus qui sert les requêtes
        if EXECUTEUR is None:
            EXECUTEUR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="recus")
    EXECUTEUR.submit(traiter_recu, rid)


def message_erreur_smtp(e):
    if isinstance(e, smtplib.SMTPAuthenticationError):
        return ("Identifiant ou mot de passe refusé par le serveur d'e-mail (Gmail, Outlook : "
                "il faut un « mot de passe d'application »)")
    if isinstance(e, smtplib.SMTPRecipientsRefused):
        return "Adresse du destinataire refusée par le serveur d'e-mail"
    if isinstance(e, smtplib.SMTPSenderRefused):
        return "Adresse d'expéditeur refusée par le serveur d'e-mail"
    if isinstance(e, ValueError):
        return str(e)
    if isinstance(e, (OSError, smtplib.SMTPException)):
        return f"Serveur d'e-mail injoignable ou en erreur ({e.__class__.__name__})"
    return "Erreur inattendue pendant l'envoi"


def envoyer_courriel(conf, caserne, destinataire, sujet, texte_brut, html=None):
    """Envoie un e-mail avec la boîte réglée par l'administrateur (TLS obligatoire)."""
    msg = EmailMessage()
    msg["Subject"] = sujet
    msg["From"] = formataddr((conf["nom_expediteur"] or caserne, conf["expediteur"]))
    msg["To"] = destinataire
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=conf["expediteur"].rsplit("@", 1)[-1])
    msg.set_content(texte_brut)
    if html:
        msg.add_alternative(html, subtype="html")
    mdp = dechiffrer(conf["mdp_chiffre"]) if conf["mdp_chiffre"] else ""
    contexte = ssl.create_default_context()
    if conf["securite"] == "ssl":
        smtp = smtplib.SMTP_SSL(conf["serveur"], int(conf["port"]), timeout=20, context=contexte)
    else:
        smtp = smtplib.SMTP(conf["serveur"], int(conf["port"]), timeout=20)
    with smtp:
        if conf["securite"] != "ssl":
            smtp.starttls(context=contexte)
        if conf["identifiant"]:
            smtp.login(conf["identifiant"], mdp)
        smtp.send_message(msg)


def contenu_recu(r, recu, vente):
    """Sujet, texte et HTML du reçu. vente : date, calendriers, montant, paiement, prenom."""
    conf = config_courriel(r)
    caserne = r["caserne"]
    date = vente["date"]
    try:
        date = datetime.strptime(date, FORMAT_DATE).strftime("%d/%m/%Y à %H:%M")
    except ValueError:
        pass
    montant = f"{vente['montant']:,.2f} €".replace(",", " ").replace(".", ",")
    lignes = [("Reçu n°", recu["numero"]), ("Date", date),
              ("Calendrier(s)", str(vente["calendriers"])), ("Montant", montant),
              ("Moyen de paiement", vente["paiement"])]
    bonjour = f"Bonjour {vente['prenom']}," if vente.get("prenom") else "Bonjour,"
    merci = f"Merci pour votre soutien aux {caserne} !" if caserne.lower().startswith(
        ("sapeurs", "pompiers")) else f"Merci pour votre soutien ({caserne}) !"
    fiscal = ("Ce reçu atteste du paiement de votre calendrier. Ce n'est pas un reçu fiscal : "
              "un calendrier étant une contrepartie, son achat n'ouvre pas droit à une "
              "réduction d'impôt.")
    rgpd = "Votre adresse e-mail est utilisée uniquement pour l'envoi de ce reçu."
    if r.get("contact_rgpd"):            # où exercer ses droits (accès, effacement…)
        rgpd += f" Pour toute question sur vos données : {r['contact_rgpd']}."
    texte_brut = "\n".join([bonjour, "", merci] + ([conf["message"], ""] if conf["message"] else [""])
                           + [f"{k} : {v}" for k, v in lignes] + ["", fiscal, rgpd, "", caserne])
    e = echapper_html
    html = ("<!doctype html><html><body style=\"font-family:sans-serif;color:#222\">"
            f"<p>{e(bonjour)}</p><p><b>{e(merci)}</b></p>"
            + (f"<p>{e(conf['message']).replace(chr(10), '<br>')}</p>" if conf["message"] else "")
            + "<table style=\"border-collapse:collapse\">"
            + "".join(f"<tr><td style=\"padding:4px 12px 4px 0;color:#666\">{e(k)}</td>"
                      f"<td style=\"padding:4px 0\"><b>{e(v)}</b></td></tr>" for k, v in lignes)
            + f"</table><p style=\"color:#666;font-size:.9em\">{e(fiscal)}<br>{e(rgpd)}</p>"
            f"<p>{e(caserne)}</p></body></html>")
    sujet = f"Votre reçu {recu['numero']} — {r['titre']} — {caserne}"
    return sujet, texte_brut, html


def traiter_recu(rid):
    """Envoie le reçu rid et note le résultat (fonctionne hors requête : connexion à part)."""
    con = sqlite3.connect(DB, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        recu = con.execute("SELECT * FROM recus WHERE id=?", (rid,)).fetchone()
        if not recu:
            return
        r = lire_reglages(con)
        try:
            if not recus_actifs(r):
                raise ValueError("Envoi des reçus désactivé dans les réglages")
            depuis = (datetime.now() - timedelta(hours=24)).strftime(FORMAT_DATE)
            if con.execute("SELECT COUNT(*) FROM recus WHERE statut='envoyé' AND envoye>=?",
                           (depuis,)).fetchone()[0] >= LIMITE_RECUS_24H:
                raise ValueError(f"Limite de {LIMITE_RECUS_24H} reçus par 24 h atteinte : "
                                 "réessayez plus tard")
            if recu["origine"] == "passage":
                v = con.execute("SELECT date, calendriers, montant, paiement, '' AS prenom "
                                "FROM passages WHERE id=?", (recu["ref_id"],)).fetchone()
            elif recu["origine"] == "entreprise":
                v = con.execute("SELECT date, calendriers, montant, paiement, "
                                "contact_prenom AS prenom FROM entreprises WHERE id=? "
                                "AND statut='vendu'", (recu["ref_id"],)).fetchone()
            else:
                v = con.execute("SELECT date, calendriers, montant, paiement, prenom "
                                "FROM ventes_externes WHERE id=?", (recu["ref_id"],)).fetchone()
            if not v:
                raise ValueError("La vente a été supprimée")
            sujet, texte_brut, html = contenu_recu(r, recu, dict(v))
            envoyer_courriel(config_courriel(r), r["caserne"], recu["email"], sujet,
                             texte_brut, html)
            con.execute("UPDATE recus SET statut='envoyé', erreur='', envoye=?, "
                        "essais=essais+1 WHERE id=?", (datetime.now().strftime(FORMAT_DATE), rid))
        except Exception as e:                      # noqa: BLE001 (tout est noté, rien ne plante)
            # Le type d'erreur seulement : le message pourrait contenir l'adresse e-mail
            app.logger.warning("Reçu %s non envoyé : %s", rid, e.__class__.__name__)
            con.execute("UPDATE recus SET statut='échec', erreur=?, essais=essais+1 "
                        "WHERE id=?", (message_erreur_smtp(e)[:300], rid))
        con.commit()
    finally:
        con.close()


# Ventes hors secteur : nom, prénom, téléphone ou e-mail obligatoires ; adresse facultative
@app.get("/api/externes")
@connecte
def ventes_externes():
    """Toutes les ventes (pour les totaux), mais un pompier ne voit l'acheteur et ses
    coordonnées que pour SES ventes ; l'administrateur voit tout."""
    rows = [dict(r) for r in db().execute(f"SELECT {CHAMPS_EXTERNE}, {STATUT_RECU_EXTERNE} "
                                          "FROM ventes_externes ORDER BY date DESC, id DESC")]
    if not est_admin():
        for v in rows:
            if v["vendeur"] != g.utilisateur["nom"]:
                v.update(nom="", prenom="", telephone="", email="", adresse="", masque=True)
    return jsonify(masquer_vendeur(rows))


@app.post("/api/externe")
@connecte
def nouvelle_vente_externe():
    d = corps_json()
    uid = identifiant(d)                                  # déjà reçue ?
    con = db()
    if uid:
        v = con.execute(f"SELECT {CHAMPS_EXTERNE}, {STATUT_RECU_EXTERNE} FROM ventes_externes "
                        "WHERE uid=?", (uid,)).fetchone()
        if v:
            return refus_rejeu(v) or jsonify(vente=dict(v), deja=True)
    nom, prenom = texte(d.get("nom"), 60), texte(d.get("prenom"), 60)
    telephone, email = texte(d.get("telephone"), 25), texte(d.get("email"), 100)
    adresse = texte(d.get("adresse"), 200)
    if not nom or not prenom:
        return jsonify(erreur="Indiquez le nom et le prénom de l'acheteur"), 400
    if telephone and not re.fullmatch(r"\+?[0-9 .()-]{6,25}", telephone):
        return jsonify(erreur="Numéro de téléphone invalide"), 400
    if email and not EMAIL_VALIDE.fullmatch(email):
        return jsonify(erreur="Adresse e-mail invalide"), 400
    try:
        calendriers = int(d.get("calendriers") or 0)
        brut = "" if d.get("montant") is None else str(d.get("montant")).strip()
        montant = round(float(brut.replace(",", ".")), 2) if brut else None
    except (TypeError, ValueError):
        return jsonify(erreur="Valeur invalide"), 400
    if not 1 <= calendriers <= 100:
        return jsonify(erreur="Indiquez le nombre de calendriers vendus (1 à 100)"), 400
    if montant is None or not 0 <= montant <= 10000:
        return jsonify(erreur="Indiquez la somme récoltée"), 400
    paiement = d.get("paiement") or ""
    if paiement not in reglages()["paiements"]:
        return jsonify(erreur="Choisissez le moyen de paiement"), 400
    vendeur = g.utilisateur["nom"]          # toujours la personne connectée
    try:
        cur = con.execute("INSERT INTO ventes_externes(date, nom, prenom, telephone, email, "
                          "adresse, calendriers, montant, paiement, vendeur, uid, recu_le) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                          (horodatage(d), nom, prenom, telephone, email, adresse,
                           calendriers, montant, paiement, vendeur, uid, horodatage_serveur()))
    except sqlite3.IntegrityError:        # même saisie reçue deux fois en même temps
        con.rollback()
        if not uid:
            raise
        v = con.execute(f"SELECT {CHAMPS_EXTERNE}, {STATUT_RECU_EXTERNE} FROM ventes_externes "
                        "WHERE uid=?", (uid,)).fetchone()
        return refus_rejeu(v) or jsonify(vente=dict(v), deja=True)
    rid = None
    if email and d.get("envoyer_recu") and recus_actifs():
        rid = creer_recu(con, "externe", cur.lastrowid, email)
    con.commit()
    programmer_recu(rid)
    v = con.execute(f"SELECT {CHAMPS_EXTERNE}, {STATUT_RECU_EXTERNE} FROM ventes_externes "
                    "WHERE id=?", (cur.lastrowid,)).fetchone()
    return jsonify(vente=dict(v), deja=False)


@app.delete("/api/externe/<int:vid>")
@connecte
def supprimer_vente_externe(vid):
    con = db()
    v = con.execute(f"SELECT {CHAMPS_EXTERNE} FROM ventes_externes WHERE id=?",
                    (vid,)).fetchone()
    if not v:
        return jsonify(erreur="Vente introuvable"), 404
    if (refus := refus_suppression(v)):
        return refus
    journaliser(con, "suppression vente hors secteur", sans_donnees_personnelles(v))
    con.execute("DELETE FROM ventes_externes WHERE id=?", (vid,))
    con.commit()
    return jsonify(ok=True)


# ---------- Passages en entreprise (commerce, artisan, société…) ----------
# Plusieurs entreprises peuvent partager une adresse (zone d'activité, centre commercial) :
# elles se distinguent par leur nom, comme les logements d'un immeuble. Le contact est
# facultatif. Une entreprise choisie dans les adresses du secteur colorie son point sur la
# carte ; une adresse tapée à la main reste à part (hors carte).
TELEPHONE_VALIDE = re.compile(r"\+?[0-9 .()-]{6,25}")


@app.get("/api/entreprises")
@connecte
def liste_entreprises():
    """Tous les passages en entreprise (pour la carte) ; un pompier ne voit les coordonnées
    du contact que pour SES passages. """
    rows = [dict(r) for r in db().execute(f"SELECT {CHAMPS_ENTREPRISE} FROM entreprises "
                                          "ORDER BY date DESC, id DESC")]
    if not est_admin():
        for e in rows:
            if e["vendeur"] != g.utilisateur["nom"]:
                e.update(contact_nom="", contact_prenom="", contact_email="", contact_tel="")
    return jsonify(masquer_vendeur(rows))


def reponse_entreprise(con, eid, deja=False):
    """Le passage en entreprise enregistré, et l'adresse du secteur mise à jour s'il y en a une."""
    e = dict(con.execute(f"SELECT {CHAMPS_ENTREPRISE} FROM entreprises WHERE id=?",
                         (eid,)).fetchone())
    return jsonify(entreprise=e, deja=deja,
                   adresse=une_adresse(con, e["adresse_id"]) if e["adresse_id"] else None)


@app.post("/api/entreprise")
@connecte
def nouvelle_entreprise():
    d = corps_json()
    uid = identifiant(d)                                  # déjà reçu ?
    con = db()
    if uid:
        e = con.execute("SELECT id, vendeur FROM entreprises WHERE uid=?", (uid,)).fetchone()
        if e:
            return refus_rejeu(e) or reponse_entreprise(con, e["id"], deja=True)
    statut = d.get("statut")
    if statut not in STATUTS_ENTREPRISE:
        return jsonify(erreur="Choisissez un statut"), 400
    nom = texte(d.get("nom"), 100)
    contact = {k: texte(d.get(k), n) for k, n in (("contact_nom", 60), ("contact_prenom", 60),
                                                    ("contact_email", 100), ("contact_tel", 25))}
    if contact["contact_tel"] and not TELEPHONE_VALIDE.fullmatch(contact["contact_tel"]):
        return jsonify(erreur="Numéro de téléphone du contact invalide"), 400
    if contact["contact_email"] and not EMAIL_VALIDE.fullmatch(contact["contact_email"]):
        return jsonify(erreur="Adresse e-mail du contact invalide"), 400
    try:
        calendriers = int(d.get("calendriers") or 0)
        brut = "" if d.get("montant") is None else str(d.get("montant")).strip()
        montant = round(float(brut.replace(",", ".")), 2) if brut else None
    except (TypeError, ValueError):
        return jsonify(erreur="Valeur invalide"), 400
    paiement = d.get("paiement") or ""
    vendeur = g.utilisateur["nom"]          # toujours la personne connectée
    if statut == "vendu":
        if not 1 <= calendriers <= 100:
            return jsonify(erreur="Indiquez le nombre de calendriers vendus (1 à 100)"), 400
        if montant is None or not 0 <= montant <= 10000:
            return jsonify(erreur="Indiquez la somme récoltée"), 400
        if paiement not in reglages()["paiements"]:
            return jsonify(erreur="Choisissez le moyen de paiement"), 400
    else:
        calendriers, montant, paiement = 0, 0, ""
    # Adresse : choisie dans la liste du secteur (adresse_id), ou tapée à la main
    aid = None
    if d.get("adresse_id") not in (None, ""):
        try:
            aid = int(d.get("adresse_id"))
        except (TypeError, ValueError):
            return jsonify(erreur="Adresse invalide"), 400
        a = une_adresse(con, aid)
        if not a:
            return jsonify(erreur="Adresse introuvable"), 404
        if (refus := refus_saisie(con, aid)):
            return refus
        adresse = " ".join(filter(None, [a["numero"], a["rep"], a["voie"]]))
        if len(reglages()["communes"]) > 1:
            adresse += f", {a['commune']}"
    else:
        adresse = texte(d.get("adresse"), 200)
        if not adresse:
            return jsonify(erreur="Indiquez l'adresse de l'entreprise"), 400
    # « Plusieurs entreprises à cette adresse » : le nom sert à les distinguer
    if d.get("plusieurs") and not nom:
        return jsonify(erreur="Plusieurs entreprises à cette adresse : indiquez le nom "
                              "de l'entreprise"), 400
    try:
        cur = con.execute(
            "INSERT INTO entreprises(date, adresse_id, adresse, nom, cle_nom, statut, "
            "calendriers, montant, paiement, commentaire, vendeur, contact_nom, contact_prenom, "
            "contact_email, contact_tel, uid, recu_le) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (horodatage(d), aid, adresse, nom, cle_nom(nom), statut, calendriers, montant, paiement,
             str(d.get("commentaire") or "").strip()[:500], vendeur, contact["contact_nom"],
             contact["contact_prenom"], contact["contact_email"], contact["contact_tel"], uid,
             horodatage_serveur()))
    except sqlite3.IntegrityError:        # même saisie reçue deux fois en même temps
        con.rollback()
        if not uid:
            raise
        e = con.execute("SELECT id, vendeur FROM entreprises WHERE uid=?", (uid,)).fetchone()
        return refus_rejeu(e) or reponse_entreprise(con, e["id"], deja=True)
    if aid:
        recalculer(con, aid)
    # Reçu par e-mail à l'adresse du contact, si demandé
    rid = None
    if (statut == "vendu" and contact["contact_email"] and d.get("envoyer_recu")
            and recus_actifs()):
        rid = creer_recu(con, "entreprise", cur.lastrowid, contact["contact_email"])
    con.commit()
    programmer_recu(rid)
    return reponse_entreprise(con, cur.lastrowid)


@app.delete("/api/entreprise/<int:eid>")
@connecte
def supprimer_entreprise(eid):
    con = db()
    e = con.execute("SELECT * FROM entreprises WHERE id=?", (eid,)).fetchone()
    if not e:
        return jsonify(erreur="Passage introuvable"), 404
    if (refus := refus_suppression(e)):
        return refus
    journaliser(con, "suppression passage entreprise",
                sans_donnees_personnelles(e, garder=("nom", "adresse")))
    con.execute("DELETE FROM entreprises WHERE id=?", (eid,))
    if e["adresse_id"]:
        recalculer(con, e["adresse_id"])
    con.commit()
    return jsonify(adresse=une_adresse(con, e["adresse_id"]) if e["adresse_id"] else None)


# ---------- Tournées (gérées par l'administrateur) ----------
# Une tournée = des rues entières et/ou des adresses précises. Chaque pompier choisit sa
# tournée en haut de l'écran : la carte, la recherche et le tableau n'affichent qu'elle.
def liste_tournees(con):
    tournees = [dict(r, voies=[], adresses=[], membres=[])
                for r in con.execute("SELECT id, nom, date_prevue FROM tournees ORDER BY nom")]
    parid = {t["id"]: t for t in tournees}
    for tid, uid, nom in con.execute(
            "SELECT m.tournee_id, u.id, u.nom FROM tournee_membres m JOIN utilisateurs u "
            "ON u.id = m.utilisateur_id ORDER BY u.nom COLLATE NOCASE"):
        parid[tid]["membres"].append({"id": uid, "nom": nom})
    for commune, voie, tid in con.execute(
            "SELECT commune, voie, tournee_id FROM tournee_voies ORDER BY commune, voie"):
        parid[tid]["voies"].append({"commune": commune, "voie": voie})
    for aid, tid in con.execute("SELECT adresse_id, tournee_id FROM tournee_adresses"):
        parid[tid]["adresses"].append(aid)
    return tournees


@app.get("/api/tournees")
@connecte
def tournees():
    return jsonify(liste_tournees(db()))


@app.post("/api/tournees")
@connecte
@admin
def creer_tournee():
    d = corps_json()
    nom = texte(d.get("nom"), 60)
    if not nom:
        return jsonify(erreur="Donnez un nom à la tournée"), 400
    con = db()
    if con.execute("SELECT COUNT(*) FROM tournees").fetchone()[0] >= 200:
        return jsonify(erreur="200 tournées au maximum"), 400
    try:
        cur = con.execute("INSERT INTO tournees(nom) VALUES (?)", (nom,))
    except sqlite3.IntegrityError:
        return jsonify(erreur="Une tournée porte déjà ce nom"), 409
    journaliser(con, "tournée créée", {"nom": nom})
    con.commit()
    return jsonify(id=cur.lastrowid, tournees=liste_tournees(con))


@app.post("/api/tournees/<int:tid>")
@connecte
@admin
def modifier_tournee(tid):
    """Renommer (nom), fixer ses rues (voies : [{commune, voie}]), ses adresses précises
    (adresses : ids), ses membres (membres : ids des comptes) et sa date prévue (date_prevue :
    AAAA-MM-JJ ou vide). Une rue ou une adresse ajoutée ici quitte la tournée où elle était.
    Les membres ajoutés, et tous les membres si la date change, reçoivent une notification."""
    d = corps_json()
    con = db()
    t = con.execute("SELECT nom, date_prevue FROM tournees WHERE id=?", (tid,)).fetchone()
    if not t:
        return jsonify(erreur="Tournée introuvable"), 404
    detail = {"tournée": t["nom"]}
    if "nom" in d:
        nom = texte(d.get("nom"), 60)
        if not nom:
            return jsonify(erreur="Donnez un nom à la tournée"), 400
        try:
            con.execute("UPDATE tournees SET nom=? WHERE id=?", (nom, tid))
        except sqlite3.IntegrityError:
            return jsonify(erreur="Une tournée porte déjà ce nom"), 409
        detail["nouveau nom"] = nom
    if "voies" in d:
        if not isinstance(d["voies"], list) or len(d["voies"]) > 5000:
            return jsonify(erreur="Liste de rues invalide"), 400
        connues = set(con.execute("SELECT DISTINCT commune, voie FROM adresses").fetchall())
        voies = sorted({(v.get("commune"), v.get("voie")) for v in d["voies"]
                        if isinstance(v, dict)} & {tuple(r) for r in connues})
        avant = {tuple(r) for r in con.execute(
            "SELECT commune, voie FROM tournee_voies WHERE tournee_id=?", (tid,))}
        con.execute("DELETE FROM tournee_voies WHERE tournee_id=?", (tid,))
        con.executemany("INSERT OR REPLACE INTO tournee_voies(commune, voie, tournee_id) "
                        "VALUES (?,?,?)", [(c, v, tid) for c, v in voies])
        detail["rues ajoutées"] = [f"{v} ({c})" for c, v in sorted(set(voies) - avant)]
        detail["rues retirées"] = [f"{v} ({c})" for c, v in sorted(avant - set(voies))]
    if "adresses" in d:
        if not isinstance(d["adresses"], list) or len(d["adresses"]) > 20000:
            return jsonify(erreur="Liste d'adresses invalide"), 400
        ids = {int(x) for x in d["adresses"]
               if (isinstance(x, int) and not isinstance(x, bool))
               or (isinstance(x, str) and x.isdecimal())}
        libelles = {r["id"]: " ".join(filter(None, [r["numero"], r["rep"], r["voie"]]))
                    for r in con.execute("SELECT id, numero, rep, voie FROM adresses")}
        ids &= set(libelles)                                  # adresses inconnues ignorées
        avant = {r[0] for r in con.execute(
            "SELECT adresse_id FROM tournee_adresses WHERE tournee_id=?", (tid,))}
        con.execute("DELETE FROM tournee_adresses WHERE tournee_id=?", (tid,))
        con.executemany("INSERT OR REPLACE INTO tournee_adresses(adresse_id, tournee_id) "
                        "VALUES (?,?)", [(i, tid) for i in sorted(ids)])
        detail["adresses ajoutées"] = sorted(libelles[i] for i in ids - avant)
        detail["adresses retirées"] = sorted(libelles[i] for i in avant - ids if i in libelles)
    a_prevenir = set()
    if "date_prevue" in d:
        date_prevue = str(d.get("date_prevue") or "")
        if date_prevue:
            try:
                datetime.strptime(date_prevue, "%Y-%m-%d")
            except ValueError:
                return jsonify(erreur="Date prévue invalide"), 400
        if date_prevue != t["date_prevue"]:
            con.execute("UPDATE tournees SET date_prevue=? WHERE id=?", (date_prevue, tid))
            detail["date prévue"] = date_prevue or "(aucune)"
            a_prevenir |= {r[0] for r in con.execute(
                "SELECT utilisateur_id FROM tournee_membres WHERE tournee_id=?", (tid,))}
    if "membres" in d:
        if not isinstance(d["membres"], list) or len(d["membres"]) > 300:
            return jsonify(erreur="Liste de membres invalide"), 400
        voulus = {int(x) for x in d["membres"]
                  if (isinstance(x, int) and not isinstance(x, bool))
                  or (isinstance(x, str) and x.isdecimal())}
        noms = dict(con.execute("SELECT id, nom FROM utilisateurs WHERE actif=1"))
        voulus &= set(noms)                                   # comptes inconnus ignorés
        avant = {r[0] for r in con.execute(
            "SELECT utilisateur_id FROM tournee_membres WHERE tournee_id=?", (tid,))}
        con.execute("DELETE FROM tournee_membres WHERE tournee_id=?", (tid,))
        con.executemany("INSERT INTO tournee_membres(tournee_id, utilisateur_id) VALUES (?,?)",
                        [(tid, u) for u in sorted(voulus)])
        detail["membres ajoutés"] = sorted(noms[u] for u in voulus - avant)
        detail["membres retirés"] = sorted(noms.get(u, "?") for u in avant - voulus)
        a_prevenir = (a_prevenir & voulus) | (voulus - avant)
    journaliser(con, "tournée modifiée", detail)
    con.commit()
    if a_prevenir:
        prevenir_membres(con, tid, a_prevenir)
    return jsonify(tournees=liste_tournees(con))


def date_lisible(date_prevue):
    """« 2026-12-27 » -> « samedi 27/12 »."""
    try:
        d = datetime.strptime(date_prevue, "%Y-%m-%d")
    except (TypeError, ValueError):
        return ""
    jours = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
    return f"{jours[d.weekday()]} {d:%d/%m}"


def prevenir_membres(con, tid, uids, rappel=False):
    """Notification « votre tournée » aux comptes uids (s'ils l'ont activée)."""
    t = con.execute("SELECT nom, date_prevue FROM tournees WHERE id=?", (tid,)).fetchone()
    if not t:
        return 0
    membres = dict(con.execute("SELECT u.id, u.nom FROM tournee_membres m JOIN utilisateurs u "
                               "ON u.id = m.utilisateur_id WHERE m.tournee_id=?", (tid,)))
    n = 0
    for uid in uids:
        avec = sorted((nom for i, nom in membres.items() if i != uid), key=str.lower)
        quand = date_lisible(t["date_prevue"])
        corps = " · ".join(filter(None, [quand and f"Prévue {quand}",
                                         avec and "avec " + ", ".join(avec)])) or "Ouvrez l'appli pour la voir"
        n += notifier(con, uid, ("Rappel : " if rappel else "Votre tournée : ") + t["nom"], corps,
                      f"/?tournee={tid}")
    return n


@app.post("/api/tournees/<int:tid>/notifier")
@connecte
@admin
def notifier_tournee(tid):
    """Bouton « Prévenir l'équipe » : rappel à tous les membres de la tournée."""
    con = db()
    uids = [r[0] for r in con.execute("SELECT utilisateur_id FROM tournee_membres WHERE tournee_id=?",
                                      (tid,))]
    if not uids:
        return jsonify(erreur="Aucun pompier dans cette tournée"), 400
    abonnes = con.execute(f"SELECT COUNT(DISTINCT utilisateur_id) FROM abonnements_push WHERE "
                          f"utilisateur_id IN ({','.join('?' * len(uids))})", uids).fetchone()[0]
    prevenir_membres(con, tid, uids, rappel=True)
    return jsonify(membres=len(uids), abonnes=abonnes)


@app.delete("/api/tournees/<int:tid>")
@connecte
@admin
def supprimer_tournee(tid):
    con = db()
    t = con.execute("SELECT nom FROM tournees WHERE id=?", (tid,)).fetchone()
    if not t:
        return jsonify(erreur="Tournée introuvable"), 404
    voies = [f"{v} ({c})" for c, v in con.execute(
        "SELECT commune, voie FROM tournee_voies WHERE tournee_id=?", (tid,))]
    n_adr = con.execute("SELECT COUNT(*) FROM tournee_adresses WHERE tournee_id=?", (tid,)).fetchone()[0]
    journaliser(con, "tournée supprimée", {"nom": t["nom"], "rues": voies, "adresses à part": n_adr})
    con.execute("DELETE FROM tournee_voies WHERE tournee_id=?", (tid,))
    con.execute("DELETE FROM tournee_adresses WHERE tournee_id=?", (tid,))
    con.execute("DELETE FROM tournees WHERE id=?", (tid,))
    con.commit()
    return jsonify(tournees=liste_tournees(con))


# ---------- Remerciements ----------
# L'administrateur fixe un seuil (en €). Sont « à remercier » (courrier de remerciement) :
#  - une maison dont le total de tous les passages atteint le seuil ;
#  - dans un immeuble, chaque appartement qui l'atteint (pas l'immeuble entier : si A a
#    donné 45 € et B 10 € avec un seuil de 30 €, seul A est à remercier) ;
#  - une entreprise (total de ses passages) ;
#  - une personne hors secteur (total de ses achats, même nom et prénom).
def seuil_remerciement(r=None):
    return (r or reglages()).get("seuil_remerciement")


def a_remercier(con, seuil):
    """Liste des personnes, logements et entreprises dont le don total atteint le seuil."""
    lignes = []
    lib = lambda n, r, v: " ".join(x for x in (n, r, v) if x)  # noqa: E731
    vide = {"nom": "", "contact": "", "telephone": "", "email": ""}
    # Maisons : tous les passages des habitants
    for a in con.execute(
            "SELECT a.id, a.numero, a.rep, a.voie, a.code_postal, a.commune, "
            "SUM(p.montant) AS m, SUM(p.calendriers) AS c FROM adresses a "
            "JOIN passages p ON p.adresse_id = a.id WHERE COALESCE(a.type, 'maison') <> 'immeuble' "
            "GROUP BY a.id HAVING m >= ?", (seuil,)):
        lignes.append({**vide, "type": "Habitant", "adresse_id": a["id"], "logement_id": None,
                       "adresse": lib(a["numero"], a["rep"], a["voie"]), "complement": "",
                       "code_postal": a["code_postal"], "commune": a["commune"],
                       "montant": a["m"], "calendriers": a["c"]})
    # Immeubles : chaque appartement, et les passages « immeuble entier » à part
    for a in con.execute(
            "SELECT a.id, a.numero, a.rep, a.voie, a.code_postal, a.commune, l.id AS lid, "
            "l.batiment, l.etage, l.appartement, SUM(p.montant) AS m, SUM(p.calendriers) AS c "
            "FROM adresses a JOIN passages p ON p.adresse_id = a.id "
            "LEFT JOIN logements l ON l.id = p.logement_id WHERE a.type = 'immeuble' "
            "GROUP BY a.id, p.logement_id HAVING m >= ?", (seuil,)):
        comp = (libelle_logement(a["batiment"], a["etage"], a["appartement"]) if a["lid"]
                else "immeuble (appartement non précisé)")
        lignes.append({**vide, "type": "Habitant", "adresse_id": a["id"], "logement_id": a["lid"],
                       "adresse": lib(a["numero"], a["rep"], a["voie"]), "complement": comp,
                       "code_postal": a["code_postal"], "commune": a["commune"],
                       "montant": a["m"], "calendriers": a["c"]})
    # Entreprises : regroupées par adresse et par nom
    groupes = {}
    for e in con.execute("SELECT * FROM entreprises ORDER BY date DESC, id DESC"):
        cle = (e["adresse_id"] or cle_nom(e["adresse"]), e["cle_nom"])
        g_ = groupes.setdefault(cle, {**vide, "type": "Entreprise", "nom": e["nom"],
                                      "adresse_id": e["adresse_id"], "logement_id": None,
                                      "adresse": e["adresse"], "complement": "", "code_postal": "",
                                      "commune": "", "montant": 0, "calendriers": 0})
        g_["montant"] += e["montant"] or 0
        g_["calendriers"] += e["calendriers"] or 0
        if not g_["contact"]:
            g_["contact"] = " ".join(x for x in (e["contact_prenom"], e["contact_nom"]) if x)
        g_["telephone"] = g_["telephone"] or e["contact_tel"]
        g_["email"] = g_["email"] or e["contact_email"]
    # Adresse du secteur : code postal et commune pour le courrier
    for g_ in groupes.values():
        if g_["adresse_id"]:
            a = con.execute("SELECT numero, rep, voie, code_postal, commune FROM adresses "
                            "WHERE id=?", (g_["adresse_id"],)).fetchone()
            if a:
                g_["adresse"] = lib(a["numero"], a["rep"], a["voie"])
                g_["code_postal"], g_["commune"] = a["code_postal"], a["commune"]
    lignes += [g_ for g_ in groupes.values() if g_["montant"] >= seuil]
    # Hors secteur : connaissances personnelles, regroupées par nom et prénom. Les personnes
    # dont les données ont été effacées (RGPD) ne sont plus à remercier.
    groupes = {}
    for v in con.execute("SELECT * FROM ventes_externes WHERE nom <> ? ORDER BY date DESC, id DESC",
                         (EFFACE,)):
        g_ = groupes.setdefault((cle_nom(v["nom"]), cle_nom(v["prenom"])), {
            **vide, "type": "Hors secteur", "nom": " ".join(x for x in (v["prenom"], v["nom"]) if x),
            "adresse_id": None, "logement_id": None, "adresse": "", "complement": "",
            "code_postal": "", "commune": "", "montant": 0, "calendriers": 0})
        g_["montant"] += v["montant"] or 0
        g_["calendriers"] += v["calendriers"] or 0
        g_["adresse"] = g_["adresse"] or v["adresse"]
        g_["telephone"] = g_["telephone"] or v["telephone"]
        g_["email"] = g_["email"] or v["email"]
    lignes += [g_ for g_ in groupes.values() if g_["montant"] >= seuil]
    ordre = {"Habitant": 0, "Entreprise": 1, "Hors secteur": 2}
    return sorted(lignes, key=lambda x: (ordre[x["type"]], x["commune"], x["adresse"],
                                         x["complement"], x["nom"]))


@app.get("/api/remerciements")
@connecte
def remerciements():
    """Seuil et liste « à remercier » (?liste=0 : seulement le seuil). La liste (noms,
    téléphones, montants) est réservée à l'administrateur. """
    seuil = seuil_remerciement()
    if request.args.get("liste") == "0" or seuil is None or not est_admin():
        return jsonify(seuil=seuil, lignes=[])
    return jsonify(seuil=seuil, lignes=a_remercier(db(), seuil))


@app.post("/api/remerciements/seuil")
@connecte
@admin
def regler_seuil():
    brut = str(corps_json().get("seuil", "")).strip().replace(",", ".")
    if brut == "":
        seuil = None                     # pas de seuil : le filtre « À remercier » est vide
    else:
        try:
            seuil = round(float(brut), 2)
        except ValueError:
            return jsonify(erreur="Seuil invalide"), 400
        if not 1 <= seuil <= 10000:
            return jsonify(erreur="Le seuil doit être entre 1 et 10 000 €"), 400
    con = db()
    avant = seuil_remerciement(verrouiller_reglages(con))
    ecrire_reglages(con, seuil_remerciement=seuil)
    journaliser(con, "seuil de remerciement", {"avant": avant, "après": seuil})
    con.commit()
    return jsonify(seuil=seuil)


@app.post("/api/passage")
@connecte
def nouveau_passage():
    d = corps_json()
    uid = identifiant(d)                                  # déjà reçu ?
    if uid:
        p = db().execute("SELECT adresse_id, logement_id FROM passages WHERE uid=?",
                         (uid,)).fetchone()
        if p:
            return reponse_passage(db(), p["adresse_id"], p["logement_id"], deja=True)
    statut = d.get("statut")
    if statut not in STATUTS:
        return jsonify(erreur="Choisissez un statut"), 400
    try:
        aid = int(d.get("adresse_id"))
        calendriers = int(d.get("calendriers") or 0)
        brut = "" if d.get("montant") is None else str(d.get("montant")).strip()
        montant = round(float(brut.replace(",", ".")), 2) if brut else None
    except (TypeError, ValueError):
        return jsonify(erreur="Valeur invalide"), 400
    paiement = d.get("paiement") or ""
    vendeur = g.utilisateur["nom"]          # toujours la personne connectée
    try:
        email = email_vente(d.get("email")) if statut == "vendu" else ""
    except ValueError as e:
        return jsonify(erreur=str(e)), 400
    if statut == "vendu":
        if not 1 <= calendriers <= 100:
            return jsonify(erreur="Indiquez le nombre de calendriers vendus (1 à 100)"), 400
        if montant is None or not 0 <= montant <= 10000:
            return jsonify(erreur="Indiquez le montant total reçu"), 400
        if paiement not in reglages()["paiements"]:
            return jsonify(erreur="Choisissez le moyen de paiement"), 400
    else:
        calendriers, montant, paiement = 0, 0, ""
    con = db()
    a = une_adresse(con, aid)
    if not a:
        return jsonify(erreur="Adresse introuvable"), 404
    if (refus := refus_saisie(con, aid)):
        return refus
    # Immeuble : logement existant (logement_id), nouveau logement (logement = {...}),
    # ou rien = immeuble entier. Maison : jamais de logement.
    lid, nouveau_logement = None, None
    if a["type"] == "immeuble":
        if d.get("logement_id") not in (None, ""):
            try:
                lid = int(d.get("logement_id"))
            except (TypeError, ValueError):
                return jsonify(erreur="Logement invalide"), 400
            if not con.execute("SELECT 1 FROM logements WHERE id=? AND adresse_id=?",
                               (lid, aid)).fetchone():
                return jsonify(erreur="Logement introuvable dans cet immeuble"), 404
        elif isinstance(d.get("logement"), dict):
            nouveau_logement = tuple(champ_logement(d["logement"].get(k))
                                     for k in ("batiment", "etage", "appartement"))
            if not any(nouveau_logement):
                return jsonify(erreur="Indiquez au moins le bâtiment, l'étage "
                                      "ou l'appartement"), 400
    elif d.get("logement_id") or d.get("logement"):
        return jsonify(erreur="Cette adresse est une maison : pas de logement à choisir"), 400
    if nouveau_logement:
        # Si ce logement existe déjà (même bâtiment/étage/appart), on le réutilise
        con.execute("INSERT OR IGNORE INTO logements(adresse_id, batiment, etage, appartement) "
                    "VALUES (?,?,?,?)", (aid, *nouveau_logement))
        lid = con.execute("SELECT id FROM logements WHERE adresse_id=? AND batiment=? "
                          "AND etage=? AND appartement=?", (aid, *nouveau_logement)).fetchone()[0]
    try:
        cur = con.execute("INSERT INTO passages(adresse_id, date, statut, calendriers, montant, "
                          "paiement, commentaire, vendeur, logement_id, uid, email, recu_le) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                          (aid, horodatage(d), statut, calendriers, montant, paiement,
                           str(d.get("commentaire") or "").strip()[:500], vendeur, lid, uid, email,
                           horodatage_serveur()))
    except sqlite3.IntegrityError:        # même saisie reçue deux fois en même temps
        con.rollback()
        if not uid:
            raise
        p = con.execute("SELECT adresse_id, logement_id FROM passages WHERE uid=?",
                        (uid,)).fetchone()
        return reponse_passage(con, p["adresse_id"], p["logement_id"], deja=True)
    if "conviviale" in d and a["type"] != "immeuble":   # case « maison conviviale »
        con.execute("UPDATE adresses SET conviviale=? WHERE id=?", (1 if d["conviviale"] else 0, aid))
    if lid:
        recalculer_logement(con, lid)
    recalculer(con, aid)
    rid = creer_recu(con, "passage", cur.lastrowid, email) if email and recus_actifs() else None
    con.commit()
    programmer_recu(rid)
    return reponse_passage(con, aid, lid)


@app.delete("/api/passage/<int:pid>")
@connecte
def supprimer_passage(pid):
    con = db()
    p = con.execute("SELECT * FROM passages WHERE id=?", (pid,)).fetchone()
    if not p:
        return jsonify(erreur="Passage introuvable"), 404
    if (refus := refus_suppression(p)):
        return refus
    a = une_adresse(con, p["adresse_id"])
    lg = con.execute("SELECT batiment, etage, appartement FROM logements WHERE id=?",
                     (p["logement_id"],)).fetchone() if p["logement_id"] else None
    journaliser(con, "suppression passage",
                {**sans_donnees_personnelles(p), "adresse": " ".join(filter(None, [a["numero"], a["rep"], a["voie"]])),
                 "logement": libelle_logement(*lg) if lg else ""})
    con.execute("DELETE FROM passages WHERE id=?", (pid,))
    if p["logement_id"]:
        recalculer_logement(con, p["logement_id"])
    recalculer(con, p["adresse_id"])
    con.commit()
    return jsonify(adresse=une_adresse(con, p["adresse_id"]))


@app.post("/api/adresse")
@connecte
def ajouter_adresse():
    d = corps_json()
    voie = " ".join(str(d.get("voie") or "").split())[:150]
    if not voie:
        return jsonify(erreur="Le nom de la rue est obligatoire"), 400
    numero = str(d.get("numero") or "").strip()[:10]
    rep = str(d.get("rep") or "").strip().lower()[:10]
    lat, lon = coord(d.get("lat"), 90), coord(d.get("lon"), 180)
    if lat is None or lon is None:
        lat = lon = None
    communes = reglages()["communes"]
    commune = next((c for c in communes if c["code"] == d.get("commune")), None)
    if commune is None:
        if len(communes) > 1:
            return jsonify(erreur="Choisissez la commune"), 400
        commune = communes[0]
    # Code postal : celui de la recherche s'il appartient à la commune, sinon le premier
    code_postal = str(d.get("code_postal") or "")
    if code_postal not in commune["codes_postaux"]:
        code_postal = (commune["codes_postaux"] or [""])[0]
    con = db()
    if lat is not None and not position_plausible(con, lat, lon, commune):
        return jsonify(erreur="Position trop loin du secteur : vérifiez l'adresse choisie"), 400
    # Réutilise l'orthographe d'une rue déjà connue dans cette commune (majuscules, accents)
    for (v,) in con.execute("SELECT DISTINCT voie FROM adresses WHERE commune=?",
                            (commune["nom"],)):
        if normaliser(v) == normaliser(voie):
            voie = v
            break
    existe = con.execute("SELECT id FROM adresses WHERE numero=? AND rep=? AND voie=? "
                         "AND commune=?", (numero, rep, voie, commune["nom"])).fetchone()
    if existe:
        return jsonify(erreur="Cette adresse existe déjà"), 409
    try:
        cur = con.execute("INSERT INTO adresses(numero, rep, voie, code_postal, commune, "
                          "lat, lon) VALUES (?,?,?,?,?,?,?)",
                          (numero, rep, voie, code_postal, commune["nom"], lat, lon))
    except sqlite3.IntegrityError:        # ajout simultané de la même adresse
        return jsonify(erreur="Cette adresse existe déjà"), 409
    con.commit()
    return jsonify(adresse=une_adresse(con, cur.lastrowid))


MARGE_POSITION = 0.02          # environ 2 km autour des adresses déjà connues


def position_plausible(con, lat, lon, commune):
    """Une adresse ajoutée à la main doit être dans le secteur (ou juste à côté) : une
    position lointaine fausserait la carte et bloquerait le plan des rues."""
    s, o, n, e = con.execute("SELECT MIN(lat), MIN(lon), MAX(lat), MAX(lon) FROM adresses "
                             "WHERE lat IS NOT NULL AND lon IS NOT NULL").fetchone()
    if s is None:
        if commune.get("lat") is None:
            return True
        s = n = commune["lat"]
        o = e = commune["lon"]
        marge = 0.1
    else:
        marge = MARGE_POSITION
    return s - marge <= lat <= n + marge and o - marge <= lon <= e + marge


@app.delete("/api/adresse/<int:aid>")
@connecte
@admin                          # son historique (refus, à repasser) disparaîtrait avec elle
def supprimer_adresse(aid):
    con = db()
    a = une_adresse(con, aid)
    if not a:
        return jsonify(erreur="Adresse introuvable"), 404
    # Une adresse avec des ventes ne peut pas disparaître d'un clic
    if con.execute("SELECT 1 FROM passages WHERE adresse_id=? AND statut='vendu' UNION ALL "
                   "SELECT 1 FROM entreprises WHERE adresse_id=? AND statut='vendu' LIMIT 1",
                   (aid, aid)).fetchone():
        return jsonify(erreur="Cette adresse a des ventes : supprimez d'abord ses passages "
                              "(ils seront tracés dans le journal)"), 403
    journaliser(con, "suppression adresse", sans_donnees_personnelles(a))
    con.execute("DELETE FROM adresses WHERE id=?", (aid,))
    con.commit()
    return jsonify(ok=True)


@app.get("/api/geocoder")
@connecte
def geocoder():
    q = request.args.get("q", "").strip()
    if len(q) < 3:
        return jsonify([])
    r = reglages()
    codes = [c["code"] for c in r["communes"]]
    params = {"q": q, "index": "address", "limit": 8}
    if len(codes) == 1:
        params["citycode"] = codes[0]
    else:                    # plusieurs communes : résultats proches, filtrés ensuite
        params["limit"] = 20
        params["lat"], params["lon"] = centre_carte(r)
    req = urllib.request.Request(f"{GEOCODEUR}?{urllib.parse.urlencode(params)}",
                                 headers={"User-Agent": AGENT})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            donnees = json.load(r)
    except Exception:
        return jsonify(erreur="Service de recherche d'adresses injoignable "
                              "(connexion internet ?)"), 502
    resultats = []
    for f in donnees.get("features", []):
        p = f.get("properties", {})
        if p.get("citycode") not in codes:
            continue
        lon, lat = (f.get("geometry", {}).get("coordinates") or [None, None])[:2]
        hn = str(p.get("housenumber") or "")
        m = re.match(r"^(\d+)\s*(.*)$", hn)
        numero, rep = (m.group(1), m.group(2).strip().lower()) if m else (hn, "")
        resultats.append({"label": p.get("label", ""), "numero": numero, "rep": rep,
                          "voie": p.get("street") or p.get("name") or "",
                          "commune": p.get("citycode", ""), "code_postal": p.get("postcode", ""),
                          "lat": lat, "lon": lon})
    return jsonify(resultats[:8])


# ---------- Plan des rues (vrais chemins à pied) ----------
# Pour la tournée des « à repasser » : le plan des rues et chemins piétons de la zone est
# téléchargé une fois depuis OpenStreetMap (ou, s'il ne répond pas, depuis l'IGN), puis gardé
# sur le Pi. C'est le téléphone qui calcule ensuite les chemins à pied, même sans réseau. Seul le
# rectangle qui entoure les adresses est envoyé : jamais une adresse ni un statut.
# Exclus : autoroutes, voies express (motorroad), voies interdites aux piétons, chantiers.
REQUETE_RESEAU = (
    '[out:json][timeout:90];'
    'way["highway"]["highway"!~"^(motorway|motorway_link|construction|proposed|abandoned|raceway|'
    'bus_guideway|platform|services|rest_area|elevator|escape)$"]'
    '["foot"!~"^(no|private)$"]["access"!~"^no$"]["motorroad"!="yes"]["area"!="yes"]({s},{o},{n},{e});'
    'out geom qt;')
MARGE_RESEAU = 0.004            # environ 400 m autour des adresses
VERROU_RESEAU = threading.Lock()
DERNIER_RESEAU = [0.0]          # heure du dernier téléchargement réussi (pas plus d'un toutes les 5 minutes)
# Le téléchargement se fait en arrière-plan (il peut dépasser la minute quand OpenStreetMap est
# chargé) ; son état est gardé dans ce fichier, lu par la page.
ETAT_RESEAU = os.path.join(DATA, "reseau_etat.json")


def zone_reseau(con):
    """Rectangle (sud, ouest, nord, est) des adresses placées sur la carte, plus une marge."""
    s, o, n, e = con.execute("SELECT MIN(lat), MIN(lon), MAX(lat), MAX(lon) FROM adresses "
                             "WHERE lat IS NOT NULL AND lon IS NOT NULL").fetchone()
    if s is None:
        (s, o) = (n, e) = centre_carte(lire_reglages(con))        # hors requête aussi
    return (round(s - MARGE_RESEAU, 5), round(o - MARGE_RESEAU, 5),
            round(n + MARGE_RESEAU, 5), round(e + MARGE_RESEAU, 5))


def construire_reseau(donnees, zone):
    """Réponse d'Overpass (OpenStreetMap, « out geom ») → plan compact."""
    lignes = []
    for w in donnees.get("elements", []):
        if w.get("type") == "way":
            pts = [(g["lat"], g["lon"]) for g in (w.get("geometry") or []) if g and g.get("lat") is not None]
            if len(pts) >= 2:
                lignes.append(pts)
    return reseau_depuis_lignes(lignes, zone, "OpenStreetMap (ODbL)")


def reseau_depuis_lignes(lignes, zone, source):
    """Lignes [[(lat, lon), …], …] → plan compact. Deux lignes qui ont un point en commun (même
    position au dixième de mètre) sont reliées : c'est ainsi que se raccordent les tronçons de l'IGN."""
    numeros, noeuds, aretes = {}, [], set()
    for ligne in lignes:
        prec = None
        for la, lo in ligne:
            cle = (round(la, 6), round(lo, 6))
            i = numeros.get(cle)
            if i is None:
                i = numeros[cle] = len(noeuds)
                noeuds.append(list(cle))
            if prec is not None and prec != i:
                aretes.add((min(prec, i), max(prec, i)))
            prec = i
    return {"version": 1, "source": source, "zone": list(zone),
            "cree": datetime.now().strftime("%Y-%m-%d %H:%M"), "noeuds": noeuds,
            "aretes": sorted(aretes)}


def sans_accents(t):
    return "".join(c for c in unicodedata.normalize("NFD", str(t or "")) if unicodedata.category(c) != "Mn").lower()


def lignes_ign(donnees):
    """Tronçons de la BD TOPO (GeoJSON) → lignes [(lat, lon), …], sans les autoroutes, les bacs ni
    les routes en projet. L'ordre des coordonnées (lat/lon ou lon/lat) est reconnu tout seul :
    en France, la latitude est entre 41 et 52, la longitude entre -6 et 10."""
    lignes = []
    for f in donnees.get("features") or []:
        p = f.get("properties") or {}
        nature, etat = sans_accents(p.get("nature")), sans_accents(p.get("etat_de_l_objet"))
        if "autoroutier" in nature or "bac" in nature or etat.startswith(("en projet", "en construction")):
            continue
        g = f.get("geometry") or {}
        parties = [g.get("coordinates") or []] if g.get("type") == "LineString" else g.get("coordinates") or []
        for partie in parties:
            pts = []
            for c in partie:
                if len(c) < 2:
                    continue
                a, b = c[0], c[1]
                pts.append((a, b) if 40 < a < 52 and -6 < b < 10 else (b, a))
            if len(pts) >= 2:
                lignes.append(pts)
    return lignes


def lire_json_reseau(req, timeout):
    """Une requête vers OpenStreetMap ou l'IGN (remplacée par une imitation dans les tests)."""
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def telecharger_ign(zone):
    """Réseau routier de la BD TOPO dans la zone, par pages. Lève RuntimeError en cas d'échec."""
    s, o, n, e = zone
    # Deux façons d'écrire le rectangle selon le serveur (latitude d'abord, ou longitude d'abord)
    rectangles = (f"{s},{o},{n},{e},urn:ogc:def:crs:EPSG::4326", f"{o},{s},{e},{n},urn:ogc:def:crs:OGC:1.3:CRS84")
    for rectangle in rectangles:
        lignes, debut = [], 0
        for _ in range(40):                            # au plus 40 pages
            params = {"SERVICE": "WFS", "VERSION": "2.0.0", "REQUEST": "GetFeature",
                      "TYPENAMES": "BDTOPO_V3:troncon_de_route", "OUTPUTFORMAT": "application/json",
                      "SRSNAME": "EPSG:4326", "BBOX": rectangle, "COUNT": PAGE_IGN, "STARTINDEX": debut}
            req = urllib.request.Request(f"{WFS_IGN}?{urllib.parse.urlencode(params)}",
                                         headers={"User-Agent": AGENT})
            try:
                donnees = lire_json_reseau(req, 60)
            except urllib.error.HTTPError as exc:
                raise RuntimeError(f"erreur {exc.code}")
            except Exception as exc:
                raise RuntimeError(f"{type(exc).__name__} {str(exc)[:80]}")
            page = donnees.get("features") or []
            lignes += lignes_ign(donnees)
            if len(page) < PAGE_IGN:
                break
            debut += PAGE_IGN
        if lignes:
            return lignes
    raise RuntimeError("aucun tronçon reçu pour cette zone")


def info_reseau():
    if not os.path.exists(RESEAU):
        return {"present": False}
    try:
        with open(RESEAU, encoding="utf-8") as f:
            r = json.load(f)
        return {"present": True, "cree": r.get("cree"), "noeuds": len(r["noeuds"]),
                "aretes": len(r["aretes"]), "source": r.get("source", "")}
    except (OSError, ValueError, KeyError):
        return {"present": False}


def telecharger_reseau(con):
    """Télécharge le plan des rues de la zone et l'enregistre. Lève RuntimeError en cas d'échec."""
    zone = zone_reseau(con)
    if zone[2] - zone[0] > 0.3 or zone[3] - zone[1] > 0.4:
        raise RuntimeError("Zone trop grande : vérifiez qu'aucune adresse n'est placée loin du secteur")
    requete = REQUETE_RESEAU.format(s=zone[0], o=zone[1], n=zone[2], e=zone[3])
    erreurs, reseau = [], None
    for url in OVERPASS:
        serveur = urllib.parse.urlparse(url).hostname or url
        req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": requete}).encode(),
                                     headers={"User-Agent": AGENT})
        try:
            donnees = lire_json_reseau(req, 45)
        except urllib.error.HTTPError as exc:          # 429 = trop de monde, 504 = serveur débordé
            erreurs.append(f"{serveur} : erreur {exc.code}")
            continue
        except Exception as exc:                       # délai dépassé, pas de connexion…
            erreurs.append(f"{serveur} : {type(exc).__name__} {str(exc)[:80]}")
            continue
        reseau = construire_reseau(donnees, zone)
        if len(reseau["aretes"]) >= 10:
            break
        erreurs.append(f"{serveur} : réponse vide ({str(donnees.get('remark', ''))[:80]})")
        reseau = None                                  # requête interrompue côté serveur
    if reseau is None:                                 # OpenStreetMap indisponible : plan de l'IGN
        try:
            reseau = reseau_depuis_lignes(telecharger_ign(zone), zone, "IGN BD TOPO (Licence Ouverte)")
            if len(reseau["aretes"]) < 10:
                raise RuntimeError("réponse presque vide")
        except RuntimeError as exc:
            erreurs.append(f"IGN : {exc}")
            reseau = None
    if reseau is None:
        app.logger.warning("Plan des rues : échec sur tous les serveurs : %s", " ; ".join(erreurs))
        raise RuntimeError("Ni OpenStreetMap ni l'IGN n'ont répondu : réessayez dans quelques minutes. "
                           "Détail : " + " ; ".join(erreurs))
    if erreurs:
        app.logger.warning("Plan des rues : obtenu malgré des échecs : %s", " ; ".join(erreurs))
    provisoire = RESEAU + ".tmp"
    with open(provisoire, "w", encoding="utf-8") as f:
        json.dump(reseau, f, separators=(",", ":"))
    os.replace(provisoire, RESEAU)                     # jamais de fichier à moitié écrit
    return info_reseau()


def ecrire_etat_reseau(**etat):
    provisoire = ETAT_RESEAU + ".tmp"
    with open(provisoire, "w", encoding="utf-8") as f:
        json.dump(etat, f, ensure_ascii=False)
    os.replace(provisoire, ETAT_RESEAU)


def lire_etat_reseau():
    try:
        with open(ETAT_RESEAU, encoding="utf-8") as f:
            etat = json.load(f)
    except (OSError, ValueError):
        return {}
    # Téléchargement « en cours » depuis plus de 6 minutes : l'appli a redémarré entre-temps
    if etat.get("etat") == "en cours" and time.time() - etat.get("debut", 0) > 360:
        return {"etat": "erreur", "message": "Téléchargement interrompu (appli redémarrée ?) : relancez-le"}
    return etat


def tache_reseau():
    """Téléchargement en arrière-plan ; le résultat est écrit dans ETAT_RESEAU. Le verrou est
    libéré avant d'annoncer la fin : une nouvelle demande est alors acceptée aussitôt."""
    con = sqlite3.connect(DB, timeout=30)
    fin = {"etat": "ok"}
    try:
        info = telecharger_reseau(con)
        DERNIER_RESEAU[0] = time.time()
        con.execute("INSERT INTO journal(date, action, detail, ip) VALUES (?,?,?,?)",
                    (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "plan des rues téléchargé",
                     json.dumps({"points": info["noeuds"], "tronçons": info["aretes"]}, ensure_ascii=False), ""))
        con.commit()
    except Exception as exc:
        fin = {"etat": "erreur", "message": str(exc)[:600]}
    finally:
        con.close()
        VERROU_RESEAU.release()
        ecrire_etat_reseau(**fin, fin=time.time())


@app.get("/api/reseau/info")
@connecte
def etat_reseau():
    return jsonify({**info_reseau(), "telechargement": lire_etat_reseau()})


@app.get("/api/reseau")
@connecte
def plan_reseau():
    if not os.path.exists(RESEAU):
        return jsonify(erreur="Plan des rues pas encore téléchargé"), 404
    r = send_file(RESEAU, mimetype="application/json", conditional=True, max_age=0)
    r.headers["Cache-Control"] = "private, no-cache"
    return r


@app.post("/api/reseau")
@connecte
def mettre_a_jour_reseau():
    """Lance le téléchargement en arrière-plan ; la page suit son état avec /api/reseau/info."""
    attente = 300 - (time.time() - DERNIER_RESEAU[0])
    if attente > 0:
        return jsonify(erreur=f"Plan déjà téléchargé il y a peu : réessayez dans {int(attente // 60) + 1} min"), 429
    if lire_etat_reseau().get("etat") == "en cours" or not VERROU_RESEAU.acquire(blocking=False):
        return jsonify(etat="en cours"), 202
    ecrire_etat_reseau(etat="en cours", debut=time.time())
    threading.Thread(target=tache_reseau, daemon=True).start()   # libère le verrou à la fin
    return jsonify(etat="en cours"), 202


# ---------- Bilan de chaque jour ----------
# Pour le calendrier des bilans et le bordereau de remise de caisse : ce qui a été fait et
# encaissé chaque jour, en tout, par tournée et par pompier, détaillé par moyen de paiement.
# Une vente en entreprise compte dans la tournée de son adresse ; les achats hors secteur et
# les entreprises dont l'adresse a été tapée à la main sont « hors tournée ».
BILAN_VENTES = ("(SELECT date, adresse_id, statut, calendriers, montant, paiement, vendeur, "
                "'porte' AS genre FROM passages UNION ALL SELECT date, adresse_id, statut, "
                "calendriers, montant, paiement, vendeur, 'entreprise' FROM entreprises "
                "UNION ALL SELECT date, NULL, 'vendu', calendriers, montant, paiement, vendeur, "
                "'externe' FROM ventes_externes)")
HORS_TOURNEE = "Hors tournée"           # achats hors secteur, entreprises hors liste


def bilans(con):
    """Liste des jours (du plus récent au plus ancien) avec leur bilan complet."""
    noms = dict(con.execute("SELECT id, nom FROM tournees"))
    sans = "Sans tournée" if noms else "Porte-à-porte"
    par_voie = {(c, v): t for c, v, t in con.execute("SELECT commune, voie, tournee_id FROM tournee_voies")}
    par_adresse = dict(con.execute("SELECT adresse_id, tournee_id FROM tournee_adresses"))
    voies = {i: (c, v) for i, c, v in con.execute("SELECT id, commune, voie FROM adresses")}

    def tournee(aid):
        if aid is None:
            return HORS_TOURNEE
        return noms.get(par_adresse.get(aid) or par_voie.get(voies.get(aid)), sans)

    def cumul():
        return {"passages": 0, "ventes": 0, "calendriers": 0, "montant": 0.0,
                "paiements": {}, "statuts": {}, "noms": set(), "montants": {}}

    jours = {}
    for v in con.execute(f"SELECT substr(date, 1, 10) AS jour, * FROM {BILAN_VENTES} "
                         "ORDER BY date"):
        j = jours.setdefault(v["jour"], {"total": cumul(), "tournees": {}, "pompiers": {}})
        t, p = tournee(v["adresse_id"]), v["vendeur"] or "(non renseigné)"
        for c, autre in ((j["total"], None), (j["tournees"].setdefault(t, cumul()), p),
                         (j["pompiers"].setdefault(p, cumul()), t)):
            if v["genre"] != "externe":            # un achat hors secteur n'est pas un passage
                c["passages"] += 1
                c["statuts"][v["statut"]] = c["statuts"].get(v["statut"], 0) + 1
            if v["statut"] == "vendu":
                mode = v["paiement"] or "(non précisé)"
                c["ventes"] += 1
                c["calendriers"] += v["calendriers"] or 0
                c["montant"] += v["montant"] or 0
                c["paiements"][mode] = c["paiements"].get(mode, 0) + (v["montant"] or 0)
                # Chaque somme encaissée, dans l'ordre : pour le bordereau imprimé (5 par 5)
                c["montants"].setdefault(mode, []).append(round(v["montant"] or 0, 2))
            if autre:
                c["noms"].add(autre)

    def fini(nom, c, detail=False):
        return {**({"montants": c["montants"]} if detail else {}), "nom": nom, "passages": c["passages"], "ventes": c["ventes"],
                "calendriers": c["calendriers"], "montant": round(c["montant"], 2),
                "paiements": {k: round(x, 2) for k, x in c["paiements"].items()},
                "statuts": c["statuts"], "noms": sorted(c["noms"], key=str.lower)}

    def ordre_tournee(nom):
        return (nom == HORS_TOURNEE, nom == sans, nom.lower())

    return [{"jour": jour,
             "total": fini("Total du jour", j["total"]),
             "tournees": [fini(n, c, True) for n, c in sorted(j["tournees"].items(),
                                                        key=lambda x: ordre_tournee(x[0]))],
             "pompiers": [fini(n, c) for n, c in sorted(j["pompiers"].items(),
                                                        key=lambda x: x[0].lower())]}
            for jour, j in sorted(jours.items(), reverse=True)]


def modes_paiement(liste):
    """Colonnes de paiement : celles de l'appli, puis les autres rencontrées."""
    vus = {m for j in liste for m in j["total"]["paiements"]}
    ordre = reglages()["paiements"]
    return [m for m in ordre if m in vus] + sorted(vus - set(ordre))


@app.get("/api/bilan")
@connecte
@admin                          # remise de caisse par pompier : pour l'administrateur
def bilan():
    liste = bilans(db())
    return jsonify(jours=liste, paiements=modes_paiement(liste))


# ---------- Statistiques ----------
@app.get("/api/stats")
@connecte
def statistiques():
    con = db()

    def lignes(sql):
        return [dict(r) for r in con.execute(sql)]

    # Un pompier voit les chiffres généraux et les siens, pas ceux de chaque collègue
    par_pompier = lignes(
        "SELECT CASE WHEN vendeur='' THEN '(non renseigné)' ELSE vendeur END "
        "AS pompier, SUM(porte) AS passages, SUM(statut='vendu') AS ventes, "
        "SUM(calendriers) AS calendriers, SUM(montant) AS montant "
        f"FROM {TOUTES_VENTES} GROUP BY pompier ORDER BY montant DESC")
    if not est_admin():
        par_pompier = [x for x in par_pompier if x["pompier"] == g.utilisateur["nom"]]

    # Les ventes hors secteur comptent dans les ventes par jour, par pompier et par
    # paiement, mais pas dans les passages aux portes, l'heure de passage ni les rues.
    # Les passages en entreprise comptent partout, sauf dans les rues (déjà comptés dans
    # leur adresse quand elle a été choisie dans la liste).
    return jsonify(
        par_jour=lignes(
            "SELECT substr(date, 1, 10) AS jour, SUM(porte) AS passages, "
            "SUM(statut='vendu') AS ventes, SUM(calendriers) AS calendriers, "
            f"SUM(montant) AS montant FROM {TOUTES_VENTES} GROUP BY jour ORDER BY jour"),
        par_heure=lignes(
            "SELECT CAST(substr(date, 12, 2) AS INTEGER) AS heure, COUNT(*) AS passages, "
            "SUM(statut='vendu') AS ventes, SUM(calendriers) AS calendriers "
            f"FROM {TOUTES_VENTES} WHERE porte=1 GROUP BY heure ORDER BY heure"),
        # Meilleurs créneaux : jour de la semaine (0 = dimanche) × heure, passages aux portes
        par_creneau=lignes(
            "SELECT CAST(strftime('%w', substr(date, 1, 10)) AS INTEGER) AS jour_semaine, "
            "CAST(substr(date, 12, 2) AS INTEGER) AS heure, COUNT(*) AS passages, "
            "SUM(statut='vendu') AS ventes, SUM(montant) AS montant "
            f"FROM {TOUTES_VENTES} WHERE porte=1 GROUP BY jour_semaine, heure"),
        par_pompier=par_pompier,
        par_paiement=lignes(
            "SELECT paiement, COUNT(*) AS ventes, SUM(calendriers) AS calendriers, "
            f"SUM(montant) AS montant FROM {TOUTES_VENTES} WHERE statut='vendu' "
            "GROUP BY paiement ORDER BY montant DESC"),
        par_rue=lignes(
            "SELECT voie, commune, COUNT(*) AS adresses, SUM(statut!='pas fait') AS visitees, "
            "SUM(statut='vendu') AS ventes, SUM(calendriers) AS calendriers, "
            "SUM(montant) AS montant FROM adresses GROUP BY commune, voie "
            "ORDER BY commune, voie"),
    )


# ---------- Import des adresses (Base Adresse Nationale, ou fichier CSV) ----------
COLONNES = {
    "numero": ["numero", "num", "no", "n", "numero_voie", "num_voie", "numero_rue"],
    "rep": ["rep", "indice", "indice_repetition", "suffixe", "complement",
            "annotation", "btq", "ind_rep"],
    "voie": ["nom_voie", "voie_nom", "voie", "rue", "nom_rue", "rue_nom",
             "libelle_voie", "nom_de_la_voie", "adresse"],
    "lieu_dit": ["lieu_dit_complement_nom", "nom_ld", "lieu_dit"],
    "code_postal": ["code_postal", "cp", "codepostal"],
    "commune": ["nom_commune", "commune", "ville", "localite"],
    "code_insee": ["code_insee", "code_commune", "insee", "code_insee_commune"],
    "lat": ["lat", "latitude", "y_wgs84"],
    "lon": ["lon", "lng", "long", "longitude", "x_wgs84"],
}


def normaliser(s):
    s = unicodedata.normalize("NFD", s or "").encode("ascii", "ignore").decode()
    return s.strip().lower().replace(" ", "_").replace("-", "_")


def cle_colonne(s):
    """'nomVoie', 'nom_voie', 'Nom voie' deviennent tous 'nomvoie'."""
    return re.sub(r"[^a-z0-9]", "", normaliser(s))


def coord(v, limite):
    try:
        x = float(str(v).replace(",", ".").strip())
    except ValueError:
        return None
    return x if -limite <= x <= limite else None


def detecter_encodage(chemin):
    with open(chemin, "rb") as f:
        debut = f.read(200_000)
    try:
        debut[:-4].decode("utf-8")  # les derniers octets peuvent couper un caractère
        return "utf-8-sig"
    except UnicodeDecodeError:
        return "cp1252"


def noter_import(reponse, action, source):
    """Note un import au journal (combien d'adresses ajoutées, d'où)."""
    if isinstance(reponse, tuple):          # erreur (réponse, code) : rien à noter
        return reponse
    stats = reponse.get_json(silent=True) or {}
    con = db()
    journaliser(con, action, {"source": source, **{k: stats.get(k) for k in
                                                   ("lues", "ajoutees", "doublons")}})
    con.commit()
    return reponse


@app.post("/api/import")
@connecte
@admin
def importer():
    request.max_content_length = 100 * 1024 * 1024    # 100 Mo pour l'import seulement
    f = request.files.get("fichier")
    if not f:
        return jsonify(erreur="Aucun fichier reçu"), 400
    chemin = os.path.join(DATA, f"import_{secrets.token_hex(4)}.csv")
    f.save(chemin)
    try:
        return noter_import(importer_fichier(chemin, reglages()["communes"]),
                            "fichier d'adresses importé", texte(f.filename, 100))
    except csv.Error as e:
        return jsonify(erreur=f"Fichier CSV illisible : {e}"), 400
    finally:
        os.remove(chemin)


def importer_fichier(chemin, communes, polygone=None):
    """Importe les adresses des communes données ; les lignes d'autres communes sont
    ignorées quand le fichier indique le code INSEE. polygone : si donné, seules les
    adresses à l'intérieur du périmètre tracé sont gardées."""
    noms = {c["code"]: c["nom"] for c in communes}
    defaut = communes[0]
    with open(chemin, encoding=detecter_encodage(chemin), errors="replace",
              newline="") as fic:
        entete = fic.readline()
        if not entete.strip():
            return jsonify(erreur="Fichier vide"), 400
        delim = max([";", ",", "\t", "|"], key=entete.count)
        fic.seek(0)
        lecteur = csv.DictReader(fic, delimiter=delim)
        champs = lecteur.fieldnames or []
        entetes = {cle_colonne(h): h for h in champs if h}
        cols = {}
        for cle, alias in COLONNES.items():
            for a in alias:
                if cle_colonne(a) in entetes:
                    cols[cle] = entetes[cle_colonne(a)]
                    break
        # Dernier recours : une colonne dont le nom contient « voie » ou « rue »
        if "voie" not in cols:
            for k, h in entetes.items():
                if ("voie" in k or "rue" in k) and not any(
                        x in k for x in ("code", "id", "alt", "type")):
                    cols["voie"] = h
                    break
        if "voie" not in cols and "lieu_dit" not in cols:
            return jsonify(erreur="Colonne du nom de rue introuvable. Colonnes lues : "
                           + ", ".join(champs)), 400

        def val(r, k):
            return (r.get(cols[k]) or "").strip() if k in cols else ""

        filtrer = "code_insee" in cols
        sql = ("INSERT OR IGNORE INTO adresses(numero, rep, voie, code_postal, "
               "commune, lat, lon) VALUES (?,?,?,?,?,?,?)")
        con = db()
        avant = con.total_changes
        lues = sans_coord = autres = sans_numero = hors = 0
        paquet = []
        for r in lecteur:
            code = val(r, "code_insee").upper()
            if filtrer and code not in noms:
                autres += 1
                continue
            numero = val(r, "numero")
            if numero == "99999":      # lieu-dit ou voie sans numéro : pas une porte
                sans_numero += 1
                continue
            voie = val(r, "voie") or val(r, "lieu_dit")
            if not voie:
                continue
            lat, lon = coord(val(r, "lat"), 90), coord(val(r, "lon"), 180)
            if polygone and (lat is None or lon is None or not dans_polygone(lat, lon, polygone)):
                hors += 1                  # hors du périmètre tracé (ou position inconnue)
                continue
            if lat is None or lon is None:
                lat = lon = None
                sans_coord += 1
            lues += 1
            # Nom de commune des réglages (même orthographe partout), sinon celui du fichier
            paquet.append((numero, val(r, "rep").lower(), voie,
                           val(r, "code_postal") or (defaut["codes_postaux"] or [""])[0],
                           noms.get(code) or val(r, "commune") or defaut["nom"], lat, lon))
            if len(paquet) >= 5000:
                con.executemany(sql, paquet)
                paquet.clear()
        if paquet:
            con.executemany(sql, paquet)
        con.commit()
    ajoutees = con.total_changes - avant
    return jsonify(lues=lues, ajoutees=ajoutees, doublons=lues - ajoutees,
                   sans_coordonnees=sans_coord, autres_communes=autres,
                   sans_numero=sans_numero, hors_perimetre=hors)


def confirmer_mot_de_passe(d, action):
    """Action lourde : l'administrateur retape son mot de passe (champ « mot_de_passe »).
    Renvoie None si c'est bon, sinon la réponse d'erreur. 3 erreurs / 15 min."""
    cle = f"{action}:{g.utilisateur['id']}|{cle_ip()}"
    if bloque(cle, 3):
        return jsonify(erreur="Trop d'essais : réessayez dans 15 minutes"), 429
    empreinte_mdp = db().execute("SELECT mdp FROM utilisateurs WHERE id=?",
                                 (g.utilisateur["id"],)).fetchone()[0]
    if not verifier_secret(empreinte_mdp, str(d.get("mot_de_passe", ""))):
        noter_echec(cle)
        return jsonify(erreur="Mot de passe incorrect : rien n'a été effacé"), 403
    return None


@app.post("/api/vider")
@connecte
@admin
def vider():
    d = corps_json()
    if (refus := confirmer_mot_de_passe(d, "vider")):
        return refus
    con = db()
    # Copie complète de la base avant d'effacer, dans data/
    copie = os.path.join(DATA, f"avant_effacement_{datetime.now():%Y%m%d_%H%M%S}.db")
    con.execute("VACUUM INTO ?", (copie,))
    journaliser(con, "effacement total", {"copie": os.path.basename(copie)})
    con.execute("DELETE FROM passages")
    con.execute("DELETE FROM logements")
    con.execute("DELETE FROM adresses")
    con.execute("DELETE FROM ventes_externes")
    con.execute("DELETE FROM entreprises")
    con.execute("DELETE FROM recus")
    con.commit()
    return jsonify(ok=True)


# ---------- Communes (API Géo) et adresses (Base Adresse Nationale) ----------
def appeler_json(url, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def commune_depuis_api(c):
    lon, lat = ((c.get("centre") or {}).get("coordinates") or [None, None])[:2]
    return {"code": c["code"], "nom": c["nom"], "codes_postaux": c.get("codesPostaux") or [],
            "departement": (c.get("departement") or {}).get("code", ""), "lat": lat, "lon": lon}


CHAMPS_GEO = "nom,code,codesPostaux,centre,departement"


def chercher_communes(q):
    """Par nom (« brest ») ou par code postal (« 29200 »)."""
    if re.fullmatch(r"\d{5}", q):
        params = {"codePostal": q}
    else:
        params = {"nom": q, "boost": "population"}
    params.update(fields=CHAMPS_GEO, limit=10)
    return [commune_depuis_api(c)
            for c in appeler_json(f"{API_GEO}?{urllib.parse.urlencode(params)}")]


def commune_par_code(code):
    """Détails officiels d'une commune ; ValueError si le code n'existe pas,
    ConnectionError si le service est injoignable."""
    if not CODE_INSEE_VALIDE.fullmatch(code):
        raise ValueError(f"Code de commune invalide : {code}")
    try:
        return commune_depuis_api(appeler_json(f"{API_GEO}/{code}?fields={CHAMPS_GEO}"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ValueError(f"Commune inconnue : {code}") from e
        raise ConnectionError from e
    except (OSError, ValueError, KeyError) as e:
        raise ConnectionError from e


MSG_GEO_INJOIGNABLE = ("Service des communes injoignable (geo.api.gouv.fr) : "
                       "vérifiez la connexion internet")


@app.get("/api/communes")
@installateur_ou_connecte
def rechercher_communes():
    q = " ".join(request.args.get("q", "").split())[:60]
    if len(q) < 2:
        return jsonify([])
    try:
        return jsonify(chercher_communes(q))
    except Exception:
        return jsonify(erreur=MSG_GEO_INJOIGNABLE), 502


TAILLE_MAX_TELECHARGEMENT = 200 * 1024 * 1024


def telecharger(url, chemin):
    """Télécharge un fichier (décompressé s'il arrive en .gz), taille limitée."""
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    total = 0
    with urllib.request.urlopen(req, timeout=60) as r, open(chemin, "wb") as f:
        while bloc := r.read(1 << 16):
            total += len(bloc)
            if total > TAILLE_MAX_TELECHARGEMENT:
                raise ValueError("Fichier trop volumineux")
            f.write(bloc)
    with open(chemin, "rb") as f:
        compresse = f.read(2) == b"\x1f\x8b"
    if compresse:
        brut = chemin + ".gz"
        os.replace(chemin, brut)
        try:
            with gzip.open(brut, "rb") as src, open(chemin, "wb") as dst:
                total = 0
                while bloc := src.read(1 << 16):
                    total += len(bloc)
                    if total > TAILLE_MAX_TELECHARGEMENT:
                        raise ValueError("Fichier trop volumineux")
                    dst.write(bloc)
        finally:
            os.remove(brut)


@app.post("/api/communes/<code>/importer")
@connecte
@admin
def importer_commune(code):
    """Télécharge les adresses d'une commune du secteur depuis la Base Adresse Nationale."""
    commune = next((c for c in reglages()["communes"] if c["code"] == code), None)
    if not commune:
        return jsonify(erreur="Cette commune n'est pas dans les réglages"), 404
    chemin = os.path.join(DATA, f"ban_{code}_{secrets.token_hex(4)}.csv")
    try:
        try:
            telecharger(BAN_COMMUNE.format(code=code), chemin)
        except Exception as e:
            app.logger.warning("Téléchargement BAN impossible pour %s : %s", code, e)
            return jsonify(erreur="Téléchargement impossible depuis la Base Adresse Nationale "
                                  "(connexion internet ?). Vous pouvez télécharger le fichier "
                                  "de la commune sur adresse.data.gouv.fr et l'importer à la "
                                  "main dans l'onglet Adresses."), 502
        perimetre = reglages().get("perimetre") or {}
        polygone = perimetre.get("points") if code in perimetre.get("communes", []) else None
        try:
            reponse = noter_import(importer_fichier(chemin, [commune], polygone),
                                   "adresses téléchargées", commune["nom"])
        except csv.Error as e:
            return jsonify(erreur=f"Fichier reçu illisible : {e}"), 502
        # Périmètre tracé : une commune juste effleurée, sans aucune adresse dedans, est
        # retirée du secteur (elle n'apparaîtrait nulle part).
        j = reponse.get_json(silent=True) if hasattr(reponse, "get_json") else None
        if polygone and j and not j.get("ajoutees"):
            con = db()
            communes = verrouiller_reglages(con)["communes"]
            n = con.execute("SELECT COUNT(*) FROM adresses WHERE commune=?",
                            (commune["nom"],)).fetchone()[0]
            if not n and len(communes) > 1:
                ecrire_reglages(con, communes=[c for c in communes if c["code"] != code])
                journaliser(con, "commune retirée", {"code": code, "nom": commune["nom"],
                                                     "raison": "aucune adresse dans le périmètre"})
                con.commit()
                return jsonify(**j, retiree=True)
        return reponse
    finally:
        if os.path.exists(chemin):
            os.remove(chemin)


# ---------- Périmètre tracé sur la carte ----------
# L'installateur peut tracer le contour exact de son secteur au lieu de choisir des communes
# entières. Le logiciel trouve les communes touchées, télécharge leurs adresses (Base
# Adresse Nationale) et ne garde que celles À L'INTÉRIEUR du tracé.
# Coordonnées : [latitude, longitude]. Sur quelques kilomètres, on peut calculer comme sur
# un plan (x = longitude, y = latitude) sans erreur sensible.
PERIMETRE_POINTS_MAX = 80
PERIMETRE_ETENDUE_MAX = 0.6          # degrés (≈ 45 à 65 km) : au-delà, trop d'adresses


def points_perimetre(v):
    """Liste de points [lat, lon] validée (ValueError sinon)."""
    if not isinstance(v, list) or not 3 <= len(v) <= PERIMETRE_POINTS_MAX:
        raise ValueError(f"Le périmètre doit avoir entre 3 et {PERIMETRE_POINTS_MAX} points")
    pts = []
    for p in v:
        try:
            lat, lon = float(p[0]), float(p[1])
        except (TypeError, ValueError, IndexError, KeyError):
            raise ValueError("Point du périmètre invalide") from None
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("Point du périmètre invalide")
        pts.append([round(lat, 6), round(lon, 6)])
    lats, lons = [p[0] for p in pts], [p[1] for p in pts]
    if max(lats) - min(lats) > PERIMETRE_ETENDUE_MAX or max(lons) - min(lons) > PERIMETRE_ETENDUE_MAX:
        raise ValueError("Périmètre trop grand : limitez-le à quelques dizaines de kilomètres")
    if aire(pts) < 1e-8:              # moins d'environ 100 m² : points presque alignés
        raise ValueError("Périmètre plat : tracez une vraie zone")
    return pts


def aire(pts):
    return abs(sum(a[1] * b[0] - b[1] * a[0] for a, b in zip(pts, pts[1:] + pts[:1]))) / 2


def dans_polygone(lat, lon, pts):
    """Le point est-il à l'intérieur du polygone ? (méthode du rayon)"""
    dedans = False
    for (y1, x1), (y2, x2) in zip(pts, pts[1:] + pts[:1]):
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            dedans = not dedans
    return dedans


def _segments_croises(p1, p2, p3, p4):
    def orient(a, b, c):
        v = (b[1] - a[1]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[1] - a[1])
        return (v > 0) - (v < 0)
    return orient(p1, p2, p3) != orient(p1, p2, p4) and orient(p3, p4, p1) != orient(p3, p4, p2)


def rectangle_touche(r, pts):
    """Le rectangle r = (lat_min, lon_min, lat_max, lon_max) touche-t-il le polygone ?"""
    s_, w, n, e = r
    if any(s_ <= p[0] <= n and w <= p[1] <= e for p in pts):
        return True
    coins = [[s_, w], [s_, e], [n, e], [n, w]]
    if any(dans_polygone(c[0], c[1], pts) for c in coins):
        return True
    cotes = list(zip(coins, coins[1:] + coins[:1]))
    return any(_segments_croises(a, b, c, d)
               for a, b in zip(pts, pts[1:] + pts[:1]) for c, d in cotes)


def etendue(geometrie):
    """Rectangle englobant (lat_min, lon_min, lat_max, lon_max) d'une géométrie GeoJSON."""
    nombres = []

    def parcourir(x):
        if isinstance(x, (int, float)):
            nombres.append(x)
        elif isinstance(x, list):
            for y in x:
                parcourir(y)
    parcourir((geometrie or {}).get("coordinates"))
    lons, lats = nombres[0::2], nombres[1::2]
    if not lons:
        return None
    return min(lats), min(lons), max(lats), max(lons)


def communes_du_perimetre(pts):
    """Communes dont l'étendue touche le périmètre. Passe par l'API Géo : 1) les
    départements, d'après des points du tracé ; 2) l'étendue (bbox) de leurs communes."""
    echantillon = pts + [[(a[0] + b[0]) / 2, (a[1] + b[1]) / 2] for a, b in zip(pts, pts[1:] + pts[:1])]
    echantillon.append([sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)])
    if len(echantillon) > 30:                        # au plus 30 appels, répartis sur le tracé
        pas = len(echantillon) / 30
        echantillon = [echantillon[int(i * pas)] for i in range(30)]
    departements = set()
    for lat, lon in echantillon:
        q = urllib.parse.urlencode({"lat": f"{lat:.6f}", "lon": f"{lon:.6f}",
                                    "fields": "code,codeDepartement"})
        for c in appeler_json(f"{API_GEO}?{q}"):
            if c.get("codeDepartement"):
                departements.add(c["codeDepartement"])
    trouvees = {}
    for d in sorted(departements):
        if not re.fullmatch(r"\d[\dAB]\d?", d):
            continue
        q = urllib.parse.urlencode({"fields": "nom,code,codesPostaux,codeDepartement",
                                    "format": "geojson", "geometry": "bbox"})
        for f in appeler_json(f"{API_GEO_DEPARTEMENT.format(code=d)}?{q}", timeout=20).get("features", []):
            p, r = f.get("properties") or {}, etendue(f.get("geometry"))
            if r and p.get("code") and rectangle_touche(r, pts):
                trouvees[p["code"]] = {"code": p["code"], "nom": p.get("nom", ""),
                                       "codes_postaux": p.get("codesPostaux") or [],
                                       "departement": p.get("codeDepartement", d),
                                       "lat": (r[0] + r[2]) / 2, "lon": (r[1] + r[3]) / 2}
    return sorted(trouvees.values(), key=lambda c: c["nom"])


@app.post("/api/installation/perimetre")
def trouver_communes_perimetre():
    if est_installe():
        return jsonify(erreur="Le logiciel est déjà installé"), 409
    if not session.get("installation"):
        return jsonify(erreur="Saisissez d'abord le code d'installation"), 401
    try:
        pts = points_perimetre(corps_json().get("points"))
        communes = communes_du_perimetre(pts)
    except ValueError as e:
        return jsonify(erreur=str(e)), 400
    except Exception:                                   # noqa: BLE001 service injoignable
        return jsonify(erreur=MSG_GEO_INJOIGNABLE), 502
    if not communes:
        return jsonify(erreur="Aucune commune trouvée dans ce périmètre"), 400
    if len(communes) > 30:
        return jsonify(erreur=f"Périmètre trop grand : {len(communes)} communes touchées "
                              "(30 au maximum)"), 400
    return jsonify(communes=communes)


# ---------- Assistant de première installation ----------
def titre_par_defaut():
    """La tournée de novembre-décembre vend le calendrier de l'année suivante."""
    maintenant = datetime.now()
    return f"Calendrier {maintenant.year + (1 if maintenant.month >= 9 else 0)}"


def liste_pompiers(v):
    if isinstance(v, str):
        v = v.splitlines()
    noms, vus = [], set()
    for n in v if isinstance(v, list) else []:
        n = texte(n, 40)
        if n and n.casefold() not in vus:
            vus.add(n.casefold())
            noms.append(n)
    if not noms:
        raise ValueError("Indiquez au moins un pompier")
    if len(noms) > 300:
        raise ValueError("300 pompiers au maximum")
    return noms


def liste_paiements(v):
    choix, vus = [], set()
    for p in v if isinstance(v, list) else []:
        p = texte(p, 20)
        if p and p.casefold() not in vus:
            vus.add(p.casefold())
            choix.append(p)
    if not choix:
        raise ValueError("Choisissez au moins un moyen de paiement")
    if len(choix) > 8:
        raise ValueError("8 moyens de paiement au maximum")
    return choix


def communes_choisies(codes):
    codes = list(dict.fromkeys(str(c).strip().upper() for c in (codes or [])))
    if not codes:
        raise ValueError("Choisissez au moins une commune")
    if len(codes) > 30:
        raise ValueError("30 communes au maximum")
    return [commune_par_code(c) for c in codes]


@app.get("/installation")
def installation():
    if est_installe():
        return redirect(url_for("login"))
    code_installation()
    n = db().execute("SELECT COUNT(*) FROM adresses").fetchone()[0]
    return render_template("installation.html", paiements=PAIEMENTS_PROPOSES,
                           titre=titre_par_defaut(), adresses_existantes=n,
                           longueur_min=LONGUEUR_MIN_SECRET)


@app.post("/api/installation/code")
def verifier_code_installation():
    if est_installe():
        return jsonify(erreur="Le logiciel est déjà installé"), 409
    cle = "installation:" + (request.remote_addr or "?")
    if bloque(cle, 5):                                   # 5 erreurs / 15 min
        return jsonify(erreur="Trop d'essais : réessayez dans 15 minutes"), 429
    d = corps_json()
    saisi = re.sub(r"[^A-Z0-9]", "", str(d.get("code", "")).upper())
    if not secrets.compare_digest(saisi.encode(), code_installation().replace("-", "").encode()):
        noter_echec(cle)
        return jsonify(erreur="Code d'installation incorrect"), 403
    session.clear()
    session["installation"] = True
    return jsonify(ok=True)


def commencer(con):
    """Transaction avec le verrou d'écriture pris tout de suite (lire puis écrire sans
    qu'une autre requête s'intercale)."""
    if con.in_transaction:
        con.commit()
    con.execute("BEGIN IMMEDIATE")


def creer_comptes_equipe(con, noms, admin_nom):
    """Crée un compte pompier (mot de passe provisoire) pour chaque nom de la liste, sauf
    l'administrateur et les noms qui ont déjà un compte. Renvoie la liste à remettre."""
    comptes = []
    for nom in noms:
        if nom.casefold() == admin_nom.casefold() or con.execute(
                "SELECT 1 FROM utilisateurs WHERE nom=?", (nom,)).fetchone():
            continue
        _, ident, provisoire = creer_utilisateur(con, nom)
        comptes.append({"nom": nom, "identifiant": ident, "mot_de_passe": provisoire})
    return comptes


def admin_demande(d):
    """Compte administrateur saisi dans l'assistant :
    (nom, identifiant ou None, mot de passe). ValueError sinon."""
    a = d.get("admin") if isinstance(d.get("admin"), dict) else {}
    nom = texte(a.get("nom"), 40)
    if not nom:
        raise ValueError("Indiquez votre nom (compte administrateur)")
    ident = texte(a.get("identifiant"), 40).lower() or None
    mdp = valider_mot_de_passe(a.get("mot_de_passe"), nom, ident or "")
    return nom, ident, mdp


@app.post("/api/installation/terminer")
def terminer_installation():
    if est_installe():
        return jsonify(erreur="Le logiciel est déjà installé"), 409
    if not session.get("installation"):
        return jsonify(erreur="Saisissez d'abord le code d'installation"), 401
    d = corps_json()
    try:
        caserne = texte(d.get("caserne"), 80)
        if not caserne:
            raise ValueError("Indiquez le nom de la caserne")
        titre = texte(d.get("titre"), 60) or titre_par_defaut()
        pompiers = liste_pompiers(d.get("pompiers"))
        paiements = liste_paiements(d.get("paiements"))
        admin_nom, admin_ident, admin_mdp = admin_demande(d)
        communes = communes_choisies(d.get("communes"))
        perimetre = None
        if d.get("perimetre"):
            perimetre = {"points": points_perimetre(d["perimetre"]),
                         "communes": [c["code"] for c in communes]}
    except ValueError as e:
        return jsonify(erreur=str(e)), 400
    except ConnectionError:
        return jsonify(erreur=MSG_GEO_INJOIGNABLE), 502
    con = db()
    try:
        commencer(con)
        uid, _, _ = creer_utilisateur(con, admin_nom, "admin", admin_ident, admin_mdp)
        comptes = creer_comptes_equipe(con, pompiers, admin_nom)
    except ValueError as e:
        con.rollback()
        return jsonify(erreur=str(e)), 400
    ecrire_reglages(con, caserne=caserne, titre=titre, communes=communes,
                    paiements=paiements, perimetre=perimetre)
    ouvrir_session(con, uid)
    g.pop("installe", None)
    journaliser(con, "installation", {"caserne": caserne, "communes": [c["nom"] for c in communes],
                                      "périmètre tracé": bool(perimetre), "comptes": len(comptes) + 1})
    con.commit()
    try:
        os.remove(CODE_INSTALLATION)                      # ne sert plus
    except FileNotFoundError:
        pass
    return jsonify(ok=True, communes=communes, comptes=comptes)


# ---------- Gestion des comptes (administrateur) ----------
def liste_comptes(con):
    return [dict(r) for r in con.execute(
        "SELECT u.id, u.nom, u.identifiant, u.role, u.actif, u.doit_changer, u.cree, "
        "u.derniere_connexion, (SELECT COUNT(*) FROM sessions s WHERE s.utilisateur_id = u.id "
        "AND s.expire > ?) AS sessions, (SELECT COUNT(*) FROM abonnements_push a "
        "WHERE a.utilisateur_id = u.id) AS notifications, (SELECT group_concat(t.nom, ', ') "
        "FROM tournee_membres m JOIN tournees t ON t.id = m.tournee_id "
        "WHERE m.utilisateur_id = u.id) AS tournees FROM utilisateurs u "
        "ORDER BY u.actif DESC, u.nom COLLATE NOCASE", (time.time(),))]


@app.get("/api/comptes")
@connecte
@admin
def comptes():
    return jsonify(liste_comptes(db()))


@app.post("/api/comptes")
@connecte
@admin
def creer_compte():
    d = corps_json()
    con = db()
    if con.execute("SELECT COUNT(*) FROM utilisateurs").fetchone()[0] >= 300:
        return jsonify(erreur="300 comptes au maximum"), 400
    try:
        uid, ident, provisoire = creer_utilisateur(con, d.get("nom"), d.get("role") or "pompier")
    except ValueError as e:
        return jsonify(erreur=str(e)), 400
    journaliser(con, "compte créé", {"compte": texte(d.get("nom"), 40), "rôle": d.get("role") or "pompier"})
    con.commit()
    return jsonify(compte={"id": uid, "nom": texte(d.get("nom"), 40), "identifiant": ident,
                           "mot_de_passe": provisoire}, comptes=liste_comptes(con))


def compte_ou_404(con, uid):
    return con.execute("SELECT * FROM utilisateurs WHERE id=?", (uid,)).fetchone()


@app.post("/api/comptes/<int:uid>")
@connecte
@admin
def modifier_compte(uid):
    """Changer le rôle (role) ou désactiver / réactiver (actif). Il reste toujours au moins un
    administrateur actif."""
    d = corps_json()
    con = db()
    u = compte_ou_404(con, uid)
    if not u:
        return jsonify(erreur="Compte introuvable"), 404
    role = d.get("role", u["role"])
    actif = (1 if d.get("actif") else 0) if "actif" in d else u["actif"]
    if role not in ROLES:
        return jsonify(erreur="Rôle inconnu"), 400
    commencer(con)
    con.execute("UPDATE utilisateurs SET role=?, actif=? WHERE id=?", (role, actif, uid))
    if not nb_admins(con):
        con.rollback()
        return jsonify(erreur="Il faut garder au moins un administrateur actif"), 409
    if not actif:
        fermer_sessions(con, uid)
        con.execute("DELETE FROM abonnements_push WHERE utilisateur_id=?", (uid,))
    journaliser(con, "compte modifié", {"compte": u["nom"], "rôle": role, "actif": bool(actif)})
    con.commit()
    return jsonify(comptes=liste_comptes(con))


@app.post("/api/comptes/<int:uid>/provisoire")
@connecte
@admin
def nouveau_provisoire(uid):
    """Mot de passe oublié : nouveau mot de passe provisoire, tous ses téléphones déconnectés."""
    con = db()
    u = compte_ou_404(con, uid)
    if not u:
        return jsonify(erreur="Compte introuvable"), 404
    provisoire = mot_de_passe_provisoire()
    con.execute("UPDATE utilisateurs SET mdp=?, doit_changer=1 WHERE id=?",
                (generate_password_hash(provisoire), uid))
    fermer_sessions(con, uid)
    journaliser(con, "mot de passe provisoire donné", {"compte": u["nom"]})
    con.commit()
    if uid == g.utilisateur["id"]:
        session.clear()
    return jsonify(compte={"id": uid, "nom": u["nom"], "identifiant": u["identifiant"],
                           "mot_de_passe": provisoire}, comptes=liste_comptes(con))


@app.post("/api/comptes/<int:uid>/deconnecter")
@connecte
@admin
def deconnecter_compte(uid):
    con = db()
    u = compte_ou_404(con, uid)
    if not u:
        return jsonify(erreur="Compte introuvable"), 404
    fermer_sessions(con, uid, sauf_courante=uid == g.utilisateur["id"])
    journaliser(con, "compte déconnecté de ses téléphones", {"compte": u["nom"]})
    con.commit()
    return jsonify(comptes=liste_comptes(con))


@app.get("/api/reglages")
@connecte
def lire_reglages_api():
    r = reglages()
    n = dict(db().execute("SELECT commune, COUNT(*) FROM adresses GROUP BY commune").fetchall())
    return jsonify(caserne=r["caserne"], titre=r["titre"], pompiers=noms_pompiers(),
                   contact_rgpd=r.get("contact_rgpd") or "", conservation_mois=conservation_mois(r),
                   paiements=r["paiements"], paiements_proposes=PAIEMENTS_PROPOSES,
                   courriel=courriel_public(r) if est_admin() else None,
                   communes=[{**c, "adresses": n.get(c["nom"], 0)} for c in r["communes"]])


@app.post("/api/reglages")
@connecte
@admin
def modifier_reglages():
    d = corps_json()
    valeurs = {}
    try:
        for cle, longueur, erreur in (("caserne", 80, "Indiquez le nom de la caserne"),
                                      ("titre", 60, "Indiquez le titre")):
            if cle in d:
                valeurs[cle] = texte(d[cle], longueur)
                if not valeurs[cle]:
                    raise ValueError(erreur)
        if "contact_rgpd" in d:          # e-mail ou adresse pour exercer ses droits
            valeurs["contact_rgpd"] = texte(d["contact_rgpd"], 200)
        if "conservation_mois" in d:
            try:
                mois = int(d["conservation_mois"])
            except (TypeError, ValueError):
                raise ValueError("Durée de conservation invalide") from None
            if not 1 <= mois <= 24:
                raise ValueError("Durée de conservation : entre 1 et 24 mois")
            valeurs["conservation_mois"] = mois
        if "paiements" in d:
            valeurs["paiements"] = liste_paiements(d["paiements"])
    except ValueError as e:
        return jsonify(erreur=str(e)), 400
    con = db()
    r = verrouiller_reglages(con)
    changements = {k: {"avant": r[k], "apres": v} for k, v in valeurs.items() if r[k] != v}
    if changements:
        ecrire_reglages(con, **valeurs)
        journaliser(con, "réglages modifiés", changements)
        con.commit()
    return lire_reglages_api()


@app.post("/api/reglages/communes")
@connecte
@admin
def ajouter_commune():
    code = str(corps_json().get("code", "")).strip().upper()
    con = db()
    communes = verrouiller_reglages(con)["communes"]
    if any(c["code"] == code for c in communes):
        return jsonify(erreur="Cette commune est déjà dans le secteur"), 409
    if len(communes) >= 30:
        return jsonify(erreur="30 communes au maximum"), 400
    try:
        commune = commune_par_code(code)
    except ValueError as e:
        return jsonify(erreur=str(e)), 400
    except ConnectionError:
        return jsonify(erreur=MSG_GEO_INJOIGNABLE), 502
    communes = verrouiller_reglages(con)["communes"]     # relu après l'appel à l'API Géo
    if any(c["code"] == code for c in communes):
        return jsonify(erreur="Cette commune est déjà dans le secteur"), 409
    ecrire_reglages(con, communes=communes + [commune])
    journaliser(con, "commune ajoutée", {"code": commune["code"], "nom": commune["nom"]})
    con.commit()
    return jsonify(commune=commune)


@app.delete("/api/reglages/communes/<code>")
@connecte
@admin
def retirer_commune(code):
    con = db()
    communes = verrouiller_reglages(con)["communes"]
    commune = next((c for c in communes if c["code"] == code), None)
    if not commune:
        return jsonify(erreur="Commune introuvable"), 404
    if len(communes) == 1:
        return jsonify(erreur="Le secteur doit garder au moins une commune"), 409
    n = con.execute("SELECT COUNT(*) FROM adresses WHERE commune=?",
                    (commune["nom"],)).fetchone()[0]
    if n:
        return jsonify(erreur=f"{commune['nom']} a encore {n} adresse(s) : la commune ne peut "
                              "pas être retirée"), 409
    ecrire_reglages(con, communes=[c for c in communes if c["code"] != code])
    journaliser(con, "commune retirée", {"code": commune["code"], "nom": commune["nom"]})
    con.commit()
    return jsonify(ok=True)


# ---------- Reçus par e-mail : réglage de la boîte d'envoi, test, suivi ----------
def courriel_public(r=None):
    """Réglages de la boîte mail, SANS le mot de passe (jamais renvoyé au navigateur)."""
    c = config_courriel(r)
    return {**{k: v for k, v in c.items() if k != "mdp_chiffre"},
            "mdp_enregistre": bool(c["mdp_chiffre"])}


@app.post("/api/reglages/courriel")
@connecte
@admin
def regler_courriel():
    d = corps_json()
    con = db()
    c = config_courriel(verrouiller_reglages(con))
    try:
        serveur = texte(d.get("serveur"), 253)
        if serveur and not HOTE_VALIDE.fullmatch(serveur):
            raise ValueError("Serveur d'e-mail invalide (ex : smtp.gmail.com)")
        try:
            port = int(d.get("port") or 587)
        except (TypeError, ValueError):
            raise ValueError("Port invalide") from None
        if not 1 <= port <= 65535:
            raise ValueError("Port invalide")
        securite = d.get("securite") if d.get("securite") in ("starttls", "ssl") else "starttls"
        expediteur = texte(d.get("expediteur"), 100)
        if expediteur and not EMAIL_VALIDE.fullmatch(expediteur):
            raise ValueError("Adresse d'expéditeur invalide")
        nouveau = {"actif": bool(d.get("actif")), "serveur": serveur, "port": port,
                   "securite": securite, "identifiant": texte(d.get("identifiant"), 200),
                   "expediteur": expediteur, "nom_expediteur": texte(d.get("nom_expediteur"), 80),
                   "message": "\n".join(texte(ligne, 300) for ligne in str(d.get("message") or "")
                                         .splitlines()[:10]).strip()[:1000],
                   "mdp_chiffre": c["mdp_chiffre"]}
        mdp = str(d.get("mot_de_passe") or "")
        if len(mdp) > 200 or "\n" in mdp:
            raise ValueError("Mot de passe invalide")
        if mdp:                                     # vide = on garde celui enregistré
            nouveau["mdp_chiffre"] = chiffrer(mdp)
        if d.get("effacer_mot_de_passe"):
            nouveau["mdp_chiffre"] = ""
        if nouveau["actif"] and not (serveur and expediteur):
            raise ValueError("Pour activer les reçus, indiquez au moins le serveur et "
                             "l'adresse d'expéditeur")
    except ValueError as e:
        return jsonify(erreur=str(e)), 400
    ecrire_reglages(con, courriel=nouveau)
    journaliser(con, "réglage des reçus par e-mail",
                {k: v for k, v in nouveau.items() if k not in ("mdp_chiffre", "message")}
                | {"mot de passe changé": bool(mdp or d.get("effacer_mot_de_passe"))})
    con.commit()
    return jsonify(courriel=courriel_public())


@app.post("/api/reglages/courriel/test")
@connecte
@admin
def tester_courriel():
    """Envoie tout de suite un e-mail d'essai (pour vérifier les réglages)."""
    cle = "test-courriel:" + (request.remote_addr or "?")
    if bloque(cle, 10):                                  # pas de rafale d'essais
        return jsonify(erreur="Trop d'essais : réessayez dans 15 minutes"), 429
    noter_echec(cle)                                     # chaque essai compte
    try:
        dest = email_vente(corps_json().get("email"))
    except ValueError as e:
        return jsonify(erreur=str(e)), 400
    if not dest:
        return jsonify(erreur="Indiquez l'adresse qui recevra l'e-mail d'essai"), 400
    r = reglages()
    conf = config_courriel(r)
    if not (conf["serveur"] and conf["expediteur"]):
        return jsonify(erreur="Enregistrez d'abord le serveur et l'adresse d'expéditeur"), 400
    exemple = {"numero": "R0000-00000"}
    vente = {"date": datetime.now().strftime(FORMAT_DATE), "calendriers": 1, "montant": 10.0,
             "paiement": (r["paiements"] or ["espèces"])[0], "prenom": ""}
    try:
        sujet, texte_brut, html = contenu_recu(r, exemple, vente)
        envoyer_courriel(conf, r["caserne"], dest, "[ESSAI] " + sujet,
                         "Ceci est un e-mail d'essai : voici à quoi ressemblera un reçu.\n\n"
                         + texte_brut, html)
    except Exception as e:                               # noqa: BLE001
        app.logger.warning("Essai d'envoi d'e-mail en échec : %s", e.__class__.__name__)
        return jsonify(erreur=message_erreur_smtp(e)), 502
    return jsonify(ok=True)


@app.get("/api/recus")
@connecte
@admin
def liste_recus():
    rows = db().execute("SELECT id, date, origine, email, numero, statut, erreur, envoye, essais "
                        "FROM recus ORDER BY id DESC LIMIT 200").fetchall()
    return jsonify([dict(r) for r in rows])


@app.post("/api/recus/<int:rid>/renvoyer")
@connecte
@admin
def renvoyer_recu(rid):
    """Renvoie un reçu (après une erreur), éventuellement à une adresse corrigée."""
    con = db()
    recu = con.execute("SELECT * FROM recus WHERE id=?", (rid,)).fetchone()
    if not recu:
        return jsonify(erreur="Reçu introuvable"), 404
    if recu["statut"] == "en attente":
        return jsonify(erreur="Ce reçu est déjà en cours d'envoi"), 409
    if not recus_actifs():
        return jsonify(erreur="L'envoi des reçus est désactivé dans les réglages"), 409
    try:
        email = email_vente(corps_json().get("email")) or recu["email"]
    except ValueError as e:
        return jsonify(erreur=str(e)), 400
    con.execute("UPDATE recus SET statut='en attente', erreur='', email=? WHERE id=?",
                (email, rid))
    journaliser(con, "reçu renvoyé", {"numero": recu["numero"], "email changé": email != recu["email"]})
    con.commit()
    programmer_recu(rid)
    return jsonify(recu=dict(con.execute("SELECT id, date, origine, email, numero, statut, erreur, "
                                         "envoye, essais FROM recus WHERE id=?", (rid,)).fetchone()))


# ---------- Notifications sur le téléphone (Web Push) et version installable ----------
# Le téléphone s'abonne auprès du service de notification de son navigateur (Google pour
# Chrome/Android, Apple pour Safari/iPhone, Mozilla pour Firefox) ; le Pi y dépose des messages
# chiffrés de bout en bout (seul le téléphone peut les lire). Gratuit, sans compte à créer.
# Sur iPhone (iOS 16.4 ou plus récent) : seulement une fois l'appli ajoutée à l'écran d'accueil.
# La clé VAPID (qui prouve que les messages viennent de ce Pi) est créée au premier démarrage.
CLE_VAPID = os.path.join(DATA, "vapid.pem")
EXECUTEUR_PUSH = None       # créé au premier envoi, dans le processus qui sert les requêtes


def cle_vapid():
    """Clé privée VAPID (créée au premier appel, lisible par le seul compte de l'application)."""
    if not os.path.exists(CLE_VAPID):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        pem = ec.generate_private_key(ec.SECP256R1()).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption())
        try:
            fd = os.open(CLE_VAPID, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(pem)
        except FileExistsError:                       # créée au même moment ailleurs
            pass
    with open(CLE_VAPID, "rb") as f:
        return f.read()


def cle_publique_vapid():
    """Clé publique au format attendu par le navigateur (point non compressé, base64url)."""
    from cryptography.hazmat.primitives import serialization
    cle = serialization.load_pem_private_key(cle_vapid(), password=None)
    brut = cle.public_key().public_bytes(serialization.Encoding.X962,
                                          serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(brut).rstrip(b"=").decode()


def contact_vapid(r):
    """Adresse de contact exigée par les services de notification (« sub »)."""
    c = (r.get("contact_rgpd") or "").strip()
    if EMAIL_VALIDE.fullmatch(c):
        return "mailto:" + c
    if CODE_SOURCE.startswith("https://"):
        return CODE_SOURCE
    return "mailto:calendrier-pompiers@example.org"


def envoyer_push(abonnement, donnees, contact):
    """Envoie un message à un abonnement. Renvoie le code HTTP du service de notification
    (201 = remis ; 404/410 = abonnement expiré). Remplacée par une imitation dans les tests."""
    from py_vapid import Vapid02
    from pywebpush import WebPushException, webpush
    try:
        r = webpush(subscription_info=abonnement, data=json.dumps(donnees, ensure_ascii=False),
                    vapid_private_key=Vapid02.from_pem(cle_vapid()),
                    vapid_claims={"sub": contact}, ttl=24 * 3600, timeout=15)
        return r.status_code
    except WebPushException as e:
        return e.response.status_code if e.response is not None else 0


def tache_push(uid, donnees):
    """Envoi à tous les téléphones abonnés de ce compte (hors requête : connexion à part)."""
    con = sqlite3.connect(DB, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        contact = contact_vapid(lire_reglages(con))
        for a in con.execute("SELECT id, endpoint, p256dh, auth FROM abonnements_push "
                             "WHERE utilisateur_id=?", (uid,)).fetchall():
            try:
                code = envoyer_push({"endpoint": a["endpoint"],
                                     "keys": {"p256dh": a["p256dh"], "auth": a["auth"]}},
                                    donnees, contact)
            except Exception as e:                    # noqa: BLE001 réseau coupé…
                app.logger.warning("Notification non envoyée : %s", type(e).__name__)
                continue
            if code in (404, 410):                    # téléphone désabonné ou appli désinstallée
                con.execute("DELETE FROM abonnements_push WHERE id=?", (a["id"],))
            elif code not in (200, 201, 202):
                app.logger.warning("Notification refusée par le service (code %s)", code)
        con.commit()
    finally:
        con.close()


def notifier(con, uid, titre, corps, url="/"):
    """Programme une notification pour un compte. Renvoie 1 s'il a au moins un téléphone abonné."""
    if not con.execute("SELECT 1 FROM abonnements_push WHERE utilisateur_id=?", (uid,)).fetchone():
        return 0
    donnees = {"titre": titre[:80], "corps": corps[:200], "url": url}
    global EXECUTEUR_PUSH
    if app.config.get("PUSH_SYNCHRONE"):
        tache_push(uid, donnees)
        return 1
    with EXEC_VERROU:
        if EXECUTEUR_PUSH is None:
            EXECUTEUR_PUSH = ThreadPoolExecutor(max_workers=1, thread_name_prefix="push")
    EXECUTEUR_PUSH.submit(tache_push, uid, donnees)
    return 1


ENDPOINT_VALIDE = re.compile(r"https://([a-z0-9.-]+)/[!-~]{1,1500}")
# Seuls services de notification acceptés : le Pi n'envoie rien vers une autre adresse (ni vers
# un appareil du réseau local). Un point au début = tous les sous-domaines.
SERVICES_PUSH = ("fcm.googleapis.com", "android.googleapis.com", ".push.services.mozilla.com",
                 ".push.apple.com", ".notify.windows.com")


def endpoint_accepte(url):
    m = ENDPOINT_VALIDE.fullmatch(url)
    return bool(m) and any(m[1].endswith(h) if h[0] == "." else m[1] == h for h in SERVICES_PUSH)


B64URL = re.compile(r"[A-Za-z0-9_-]{16,200}={0,2}")


@app.get("/api/push/cle")
@connecte
def push_cle():
    return jsonify(cle=cle_publique_vapid())


@app.post("/api/push/abonnement")
@connecte
def push_abonner():
    """Enregistre l'abonnement de ce téléphone (envoyé par le navigateur)."""
    d = corps_json()
    endpoint = str(d.get("endpoint") or "")
    cles = d.get("keys") if isinstance(d.get("keys"), dict) else {}
    p256dh, auth = str(cles.get("p256dh") or ""), str(cles.get("auth") or "")
    if not (endpoint_accepte(endpoint) and B64URL.fullmatch(p256dh) and B64URL.fullmatch(auth)):
        return jsonify(erreur="Abonnement invalide"), 400
    con = db()
    if con.execute("SELECT COUNT(*) FROM abonnements_push WHERE utilisateur_id=?",
                   (g.utilisateur["id"],)).fetchone()[0] >= 10:
        con.execute("DELETE FROM abonnements_push WHERE id = (SELECT MIN(id) FROM abonnements_push "
                    "WHERE utilisateur_id=?)", (g.utilisateur["id"],))
    con.execute("INSERT INTO abonnements_push(utilisateur_id, endpoint, p256dh, auth, cree) "
                "VALUES (?,?,?,?,?) ON CONFLICT(endpoint) DO UPDATE SET "
                "utilisateur_id=excluded.utilisateur_id, p256dh=excluded.p256dh, auth=excluded.auth",
                (g.utilisateur["id"], endpoint, p256dh, auth, horodatage_serveur()))
    con.commit()
    return jsonify(ok=True)


@app.delete("/api/push/abonnement")
@connecte
def push_desabonner():
    d = corps_json()
    con = db()
    con.execute("DELETE FROM abonnements_push WHERE endpoint=? AND utilisateur_id=?",
                (str(d.get("endpoint") or ""), g.utilisateur["id"]))
    con.commit()
    return jsonify(ok=True)


@app.post("/api/push/essai")
@connecte
def push_essai():
    cle = "push-essai:" + str(g.utilisateur["id"])
    if bloque(cle, 5):
        return jsonify(erreur="Trop d'essais : réessayez dans 15 minutes"), 429
    noter_echec(cle)
    if not notifier(db(), g.utilisateur["id"], "Notifications activées",
                    "Vous serez prévenu ici quand on vous affecte une tournée."):
        return jsonify(erreur="Aucun téléphone abonné : activez d'abord les notifications"), 400
    return jsonify(ok=True)


@app.get("/manifest.webmanifest")
def manifeste():
    """Version installable : « Ajouter à l'écran d'accueil » donne une vraie icône d'appli."""
    r = reglages()
    titre = r["titre"] or "Calendrier"
    icones = [{"src": f"/static/icones/icone-{t}.png", "sizes": f"{t}x{t}", "type": "image/png",
               "purpose": "any"} for t in (192, 512)]
    icones.append({"src": "/static/icones/icone-masque-512.png", "sizes": "512x512",
                   "type": "image/png", "purpose": "maskable"})
    rep = jsonify(name=f"{titre} — {r['caserne']}" if r["caserne"] else titre, short_name=titre[:12],
                  start_url="/", scope="/", display="standalone", orientation="portrait",
                  background_color="#fbf6ee", theme_color="#c62828", lang="fr", icons=icones)
    rep.mimetype = "application/manifest+json"
    return rep


@app.get("/sw.js")
def service_worker():
    """Service worker à la racine du site (il ne contrôle que les pages sous son dossier)."""
    rep = send_from_directory(os.path.join(BASE, "static"), "sw.js", mimetype="text/javascript",
                              max_age=0)
    rep.headers["Cache-Control"] = "no-cache"
    return rep


# ---------- Données personnelles (RGPD) ----------
# Le logiciel ne garde que ce qui sert à la tournée et à la trésorerie, et donne à
# l'administrateur de quoi respecter le RGPD :
#  une page publique /confidentialite (mentions d'information à montrer aux acheteurs) ;
#  chercher, exporter et effacer les données d'une personne (droits d'accès et
#       d'effacement), et effacer toutes les coordonnées en fin de campagne ;
#  un journal sans coordonnées, des messages d'erreur sans adresse e-mail ;
#  un entretien automatique : IP du journal effacées après 6 mois, copies
#       « avant effacement » supprimées après 30 jours.
DUREE_IP_JOURNAL = 183            # jours
DUREE_COPIES = 30                 # jours
CONSERVATION_DEFAUT = 3           # mois après la campagne (proposé dans la page publique)
DERNIER_ENTRETIEN = [0.0]
SAUVEGARDES_DEPLOIEMENT = os.path.join(BASE, "sauvegardes")     # copies faites par pi/deployer.sh


def copies_locales():
    """Copies complètes de la base gardées sur la machine : avant « Tout effacer »
    (data/) et avant chaque mise à jour (sauvegardes/)."""
    res = []
    for dossier, prefixe in ((DATA, "avant_effacement_"), (SAUVEGARDES_DEPLOIEMENT, "avant_deploiement_")):
        try:
            noms = os.listdir(dossier)
        except OSError:
            continue
        res += [os.path.join(dossier, n) for n in noms if n.startswith(prefixe) and n.endswith(".db")]
    return res


def entretien(con):
    """Nettoyage automatique, au démarrage puis au plus une fois par jour."""
    limite = (datetime.now() - timedelta(days=DUREE_IP_JOURNAL)).strftime("%Y-%m-%d %H:%M:%S")
    con.execute("UPDATE journal SET ip='' WHERE ip<>'' AND date<?", (limite,))
    con.execute("DELETE FROM sessions WHERE expire < ?", (time.time(),))
    con.commit()
    for chemin in copies_locales():
        try:
            if time.time() - os.path.getmtime(chemin) > DUREE_COPIES * 86400:
                os.remove(chemin)
        except OSError:
            pass
    DERNIER_ENTRETIEN[0] = time.time()


_con = sqlite3.connect(DB)
try:
    entretien(_con)
finally:
    _con.close()


@app.before_request
def entretien_quotidien():
    if time.time() - DERNIER_ENTRETIEN[0] > 86400 and est_installe():
        entretien(db())


def conservation_mois(r=None):
    v = (r or reglages()).get("conservation_mois")
    return v if isinstance(v, int) and 1 <= v <= 24 else CONSERVATION_DEFAUT


@app.get("/confidentialite")
def confidentialite():
    """Mentions d'information, lisibles sans mot de passe (pour les acheteurs)."""
    r = reglages()
    return render_template("confidentialite.html", titre=r["titre"], caserne=r["caserne"],
                           contact=r.get("contact_rgpd") or "", mois=conservation_mois(r),
                           recus=recus_actifs(r), seuil=seuil_remerciement(r) is not None)


def _plat(s):
    t = unicodedata.normalize("NFD", str(s or ""))
    return "".join(c for c in t if unicodedata.category(c) != "Mn").lower()


def _chiffres(s):
    return re.sub(r"\D", "", str(s or ""))


def recherche_personne(con, q):
    """Tout ce qui correspond à q (nom et/ou prénom, téléphone, e-mail, mot d'un
    commentaire). Chaque mot de q doit apparaître ; un numéro de téléphone est comparé
    chiffres seuls (« 06 12 34 56 78 » = « 0612345678 »)."""
    mots = _plat(q).split()
    tel = _chiffres(q) if len(_chiffres(q)) >= 6 else ""

    def trouve(*champs, telephones=()):
        if tel and any(tel in _chiffres(t) for t in telephones if t):
            return True
        texte_ = _plat(" ".join(str(c or "") for c in champs))
        return bool(mots) and all(m in texte_ for m in mots)

    res = []
    for v in con.execute("SELECT * FROM ventes_externes WHERE nom<>?", (EFFACE,)):
        if trouve(v["nom"], v["prenom"], v["email"], v["adresse"], v["telephone"],
                  telephones=[v["telephone"]]):
            res.append({"type": "externe", "id": v["id"], "date": v["date"],
                        "resume": f"Achat {textes()['hors']} : {v['prenom']} {v['nom']}",
                        "donnees": {k: v[k] for k in ("nom", "prenom", "telephone", "email",
                                                      "adresse", "calendriers", "montant",
                                                      "paiement", "vendeur")}})
    for e in con.execute("SELECT * FROM entreprises"):
        if trouve(e["contact_nom"], e["contact_prenom"], e["contact_email"], e["contact_tel"],
                  e["commentaire"], telephones=[e["contact_tel"]]):
            res.append({"type": "entreprise", "id": e["id"], "date": e["date"],
                        "resume": f"Contact de l'entreprise {e['nom'] or e['adresse']}",
                        "donnees": {k: e[k] for k in ("nom", "adresse", "contact_nom",
                                                      "contact_prenom", "contact_tel",
                                                      "contact_email", "commentaire",
                                                      "statut", "montant")}})
    for p in con.execute("SELECT p.*, a.numero, a.rep, a.voie, a.commune FROM passages p "
                         "JOIN adresses a ON a.id = p.adresse_id "
                         "WHERE p.email<>'' OR p.commentaire<>''"):
        if trouve(p["email"], p["commentaire"]):
            res.append({"type": "passage", "id": p["id"], "date": p["date"],
                        "resume": "Passage au " + " ".join(filter(None, [p["numero"], p["rep"],
                                                                         p["voie"], p["commune"]])),
                        "donnees": {"email": p["email"], "commentaire": p["commentaire"],
                                    "statut": p["statut"], "montant": p["montant"]}})
    deja = {(x["type"], x["id"]) for x in res}
    for r_ in con.execute("SELECT * FROM recus WHERE email<>''"):
        if trouve(r_["email"]) and (r_["origine"], r_["ref_id"]) not in deja:
            res.append({"type": "recu", "id": r_["id"], "date": r_["date"],
                        "resume": f"Reçu {r_['numero']}",
                        "donnees": {"email": r_["email"], "numero": r_["numero"]}})
    for j in con.execute("SELECT id, date, action, detail FROM journal"):
        if trouve(j["detail"]):        # texte seul : les chiffres d'un journal (dates, montants)
            #                         ne doivent pas passer pour un numéro de téléphone
            res.append({"type": "journal", "id": j["id"], "date": j["date"],
                        "resume": f"Journal : {j['action']}", "donnees": {"detail": j["detail"]}})
    return sorted(res, key=lambda x: x["date"] or "", reverse=True)


def requete_rgpd():
    # En POST : le nom recherché ne s'écrit ni dans l'adresse de la page, ni dans
    # l'historique du navigateur, ni dans les journaux d'un relais.
    q = texte(corps_json().get("q"), 100)
    if len(q.replace(" ", "")) < 3:
        raise ValueError("Tapez au moins 3 caractères (nom, téléphone ou e-mail)")
    return q


@app.post("/api/rgpd/recherche")
@connecte
@admin
def rgpd_recherche():
    try:
        q = requete_rgpd()
    except ValueError as e:
        return jsonify(erreur=str(e)), 400
    return jsonify(resultats=recherche_partout(db(), q))


@app.post("/api/rgpd/export")
@connecte
@admin
def rgpd_export():
    """Droit d'accès : toutes les données trouvées, dans un fichier à remettre à la personne."""
    try:
        q = requete_rgpd()
    except ValueError as e:
        return jsonify(erreur=str(e)), 400
    con = db()
    res = recherche_partout(con, q)
    journaliser(con, "export RGPD (droit d'accès)", {"éléments": len(res)})
    con.commit()
    contenu = {"responsable_du_traitement": reglages()["caserne"],
               "contact": reglages().get("contact_rgpd") or "",
               "exporte_le": datetime.now().strftime("%d/%m/%Y %H:%M"),
               "donnees": [{"date": x["date"], "nature": x["resume"], **x["donnees"]}
                           for x in res if x["type"] != "journal"]}
    tampon = io.BytesIO(json.dumps(contenu, ensure_ascii=False, indent=2).encode())
    return send_file(tampon, as_attachment=True, mimetype="application/json",
                     download_name=f"donnees_personnelles_{datetime.now():%Y-%m-%d}.json")


def effacer_element(con, type_, id_):
    """Efface les données personnelles d'un élément ; garde les montants (comptabilité)."""
    if type_ == "externe":
        n = con.execute("UPDATE ventes_externes SET nom=?, prenom='', telephone='', email='', "
                        "adresse='' WHERE id=?", (EFFACE, id_)).rowcount
        con.execute("UPDATE recus SET email='' WHERE origine='externe' AND ref_id=?", (id_,))
    elif type_ == "entreprise":
        e = con.execute("SELECT adresse_id FROM entreprises WHERE id=?", (id_,)).fetchone()
        n = con.execute("UPDATE entreprises SET contact_nom='', contact_prenom='', "
                        "contact_email='', contact_tel='', commentaire='' WHERE id=?",
                        (id_,)).rowcount
        con.execute("UPDATE recus SET email='' WHERE origine='entreprise' AND ref_id=?", (id_,))
        if e and e["adresse_id"]:
            recalculer(con, e["adresse_id"])
    elif type_ == "passage":
        p = con.execute("SELECT adresse_id, logement_id FROM passages WHERE id=?", (id_,)).fetchone()
        n = con.execute("UPDATE passages SET email='', commentaire='' WHERE id=?", (id_,)).rowcount
        con.execute("UPDATE recus SET email='' WHERE origine='passage' AND ref_id=?", (id_,))
        if p:
            if p["logement_id"]:
                recalculer_logement(con, p["logement_id"])
            recalculer(con, p["adresse_id"])
    elif type_ == "recu":
        n = con.execute("UPDATE recus SET email='' WHERE id=?", (id_,)).rowcount
    elif type_ == "journal":
        n = con.execute("UPDATE journal SET detail=? WHERE id=?",
                        (json.dumps({"effacé": "données personnelles retirées"}), id_)).rowcount
    else:
        n = 0
    return n


def recherche_partout(con, q):
    """recherche_personne dans la base, puis dans ses copies locales : une personne d'avant
    « Tout effacer » n'est plus dans la base, mais encore dans la copie pendant 30 jours."""
    res = recherche_personne(con, q)
    vus = {(x["type"], x["id"]) for x in res}
    for chemin in copies_locales():
        try:
            cp = sqlite3.connect(chemin, timeout=10)
            cp.row_factory = sqlite3.Row
            try:
                trouves = recherche_personne(cp, q)
            finally:
                cp.close()
        except sqlite3.Error as e:
            app.logger.warning("Recherche RGPD impossible dans une copie : %s", type(e).__name__)
            continue
        for x in trouves:
            if (x["type"], x["id"]) not in vus:
                vus.add((x["type"], x["id"]))
                res.append({**x, "resume": x["resume"] + " (copie de sauvegarde)"})
    return res


def effacer_dans_copies(elements):
    """Applique un effacement RGPD aux copies locales : les identifiants y sont les mêmes que
    dans la base (jamais réutilisés). Les sauvegardes sur clé USB s'effacent seules (14 jours).
    Renvoie les éléments effacés dans au moins une copie."""
    faits = set()
    for chemin in copies_locales():
        try:
            cp = sqlite3.connect(chemin, timeout=10)
            cp.row_factory = sqlite3.Row
            try:
                for type_, id_ in elements:
                    if effacer_element(cp, type_, id_):
                        faits.add((type_, id_))
                cp.commit()
                cp.execute("VACUUM")
            finally:
                cp.close()
        except sqlite3.Error as e:
            app.logger.warning("Effacement RGPD impossible dans une copie : %s", type(e).__name__)
    return faits


def compacter(con):
    """Réécrit la base pour que les données effacées disparaissent aussi du fichier
    (SQLite garde sinon les anciennes valeurs dans des pages libres)."""
    con.commit()
    con.execute("VACUUM")
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")


@app.post("/api/rgpd/effacer")
@connecte
@admin
def rgpd_effacer():
    """Droit à l'effacement : efface les éléments choisis parmi les résultats de recherche."""
    elements = corps_json().get("elements")
    if not isinstance(elements, list) or not 1 <= len(elements) <= 1000:
        return jsonify(erreur="Aucun élément à effacer"), 400
    con = db()
    demandes, faits = [], set()
    for x in elements:
        if not isinstance(x, dict):
            continue
        try:
            type_, id_ = str(x.get("type")), int(x.get("id"))
        except (TypeError, ValueError):
            continue
        demandes.append((type_, id_))
        if effacer_element(con, type_, id_):
            faits.add((type_, id_))
    con.commit()
    faits |= effacer_dans_copies(demandes)
    n = len(faits)
    # Le journal garde la trace de l'effacement, sans dire de qui il s'agit
    journaliser(con, "effacement RGPD (droit à l'effacement)", {"éléments effacés": n})
    compacter(con)
    return jsonify(effaces=n)


@app.post("/api/rgpd/fin-campagne")
@connecte
@admin
def rgpd_fin_campagne():
    """Efface toutes les coordonnées (et, au choix, les commentaires) en gardant les
    adresses, les statuts et les montants. Demande le mot de passe de l'administrateur."""
    d = corps_json()
    if (refus := confirmer_mot_de_passe(d, "fin-campagne")):
        return refus
    con = db()
    n = {"achats hors secteur": con.execute(
            "UPDATE ventes_externes SET nom=?, prenom='', telephone='', email='', adresse='' "
            "WHERE nom<>? OR prenom<>'' OR telephone<>'' OR email<>'' OR adresse<>''",
            (EFFACE, EFFACE)).rowcount,
         "contacts d'entreprise": con.execute(
            "UPDATE entreprises SET contact_nom='', contact_prenom='', contact_email='', "
            "contact_tel='' WHERE contact_nom<>'' OR contact_prenom<>'' OR contact_email<>'' "
            "OR contact_tel<>''").rowcount,
         "e-mails de reçus": con.execute("UPDATE recus SET email='' WHERE email<>''").rowcount
         + con.execute("UPDATE passages SET email='' WHERE email<>''").rowcount}
    if d.get("commentaires"):
        n["commentaires"] = sum(con.execute(f"UPDATE {t} SET commentaire='' WHERE commentaire<>''").rowcount
                                for t in ("passages", "entreprises", "logements", "adresses"))
        n["maisons conviviales"] = con.execute(
            "UPDATE adresses SET conviviale=0 WHERE conviviale<>0").rowcount
    con.execute("UPDATE journal SET ip=''")
    for chemin in copies_locales():                  # copies complètes (avant effacement, avant mise à jour)
        try:
            os.remove(chemin)
        except OSError:
            pass
    journaliser(con, "fin de campagne : données personnelles effacées", n)
    compacter(con)
    return jsonify(effaces=n)


# ---------- Export Excel récapitulatif ----------
REMPLISSAGE = {s: PatternFill("solid", fgColor=c)
               for s, c in {"vendu": "C8E6C9", "pas fait": "EEEEEE",
                            "repasser": "FFE0B2", "ne veux pas": "FFCDD2"}.items()}
ENTETE_FOND = PatternFill("solid", fgColor="C62828")
FORMAT_EUROS = '#,##0.00 "€"'


def nom_fichier(s):
    """« Calendrier 2027 » -> « calendrier_2027 » (sans accents ni caractères spéciaux)."""
    return re.sub(r"[^a-z0-9]+", "_", normaliser(s)).strip("_")[:40] or "calendrier"


def num(v):
    return int(v) if v and v.isdecimal() else v       # isdigit() acceptait « ² »


def neutraliser_formules(wb):
    """Aucune cellule de l'export n'est une formule : un texte qui commence par
    « = » (nom de caserne, rue, commentaire, acheteur…) reste du texte. Passe finale sur
    toutes les feuilles, pour couvrir aussi les lignes ajoutées après les tableaux."""
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if c.data_type == "f":
                    c.data_type = "s"


def feuille(wb, titre, entetes, lignes, largeurs, premiere=False):
    ws = wb.active if premiere else wb.create_sheet()
    ws.title = titre
    ws.append(entetes)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = ENTETE_FOND
    for ligne in lignes:
        ws.append(list(ligne))
    for i, w in enumerate(largeurs, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    return ws


def formater(ws, montant=None, statut=None):
    for row in ws.iter_rows(min_row=2):
        if montant:
            row[montant - 1].number_format = FORMAT_EUROS
        if statut:
            f = REMPLISSAGE.get(row[statut - 1].value)
            if f:
                row[statut - 1].fill = f


@app.get("/export.xlsx")
@connecte
@admin                          # l'export contient les coordonnées des acheteurs
def export():
    con = db()
    wb = Workbook()

    ws = feuille(wb, "Adresses",
                 ["Numéro", "Annotation", "Rue", "Code postal", "Commune", "Type", "Statut",
                  "Calendriers", "Montant (€)", "Commentaire", "Dernier passage",
                  "Latitude", "Longitude"],
                 ([num(r[0])] + list(r[1:]) for r in con.execute(
                     "SELECT numero, rep, voie, code_postal, commune, type, statut, "
                     f"calendriers, montant, commentaire, maj, lat, lon FROM adresses {ORDRE}")),
                 [9, 11, 34, 11, 14, 10, 13, 12, 12, 30, 17, 11, 11], premiere=True)
    formater(ws, montant=9, statut=7)

    # Pour un passage dans un immeuble sans logement : « immeuble entier »
    ws = feuille(wb, "Passages",
                 ["Date", "Numéro", "Annotation", "Rue", "Bâtiment", "Étage", "Appartement",
                  "Statut", "Calendriers", "Montant (€)", "Paiement", "Commentaire", "Pompier"],
                 ([r[0], num(r[1])] + list(r[2:]) for r in con.execute(
                     "SELECT p.date, a.numero, a.rep, a.voie, "
                     "CASE WHEN p.logement_id IS NULL AND a.type='immeuble' "
                     "THEN '(immeuble entier)' ELSE COALESCE(l.batiment, '') END, "
                     "COALESCE(l.etage, ''), COALESCE(l.appartement, ''), p.statut, "
                     "p.calendriers, p.montant, p.paiement, p.commentaire, p.vendeur "
                     "FROM passages p JOIN adresses a ON a.id = p.adresse_id "
                     "LEFT JOIN logements l ON l.id = p.logement_id ORDER BY p.date, p.id")),
                 [17, 9, 11, 34, 17, 8, 12, 13, 12, 12, 11, 30, 16])
    formater(ws, montant=10, statut=8)

    ws = feuille(wb, "Logements",
                 ["Numéro", "Annotation", "Rue", "Bâtiment", "Étage", "Appartement", "Statut",
                  "Calendriers", "Montant (€)", "Commentaire", "Dernier passage"],
                 ([num(r[0])] + list(r[1:]) for r in con.execute(
                     "SELECT a.numero, a.rep, a.voie, l.batiment, l.etage, l.appartement, "
                     "l.statut, l.calendriers, l.montant, l.commentaire, l.maj "
                     "FROM logements l JOIN adresses a ON a.id = l.adresse_id "
                     "ORDER BY a.voie, CAST(a.numero AS INTEGER), a.numero, a.rep, "
                     "l.batiment, CAST(l.etage AS INTEGER), l.etage, "
                     "CAST(l.appartement AS INTEGER), l.appartement")),
                 [9, 11, 34, 10, 8, 12, 13, 12, 12, 30, 17])
    formater(ws, montant=9, statut=7)

    ws = feuille(wb, "Par rue",
                 ["Rue", "Commune", "Adresses", "Visitées", "Vendu", "Pas fait", "Repasser",
                  "Ne veux pas", "Calendriers", "Montant (€)"],
                 con.execute("SELECT voie, commune, COUNT(*), SUM(statut!='pas fait'), "
                             "SUM(statut='vendu'), SUM(statut='pas fait'), "
                             "SUM(statut='repasser'), SUM(statut='ne veux pas'), "
                             "SUM(calendriers), SUM(montant) FROM adresses "
                             "GROUP BY commune, voie ORDER BY commune, voie"),
                 [34, 16, 10, 10, 9, 9, 10, 12, 12, 13])
    formater(ws, montant=10)

    # Ventes hors secteur : coordonnées des acheteurs
    ws = feuille(wb, "Hors secteur",
                 ["Date", "Nom", "Prénom", "Téléphone", "E-mail", "Adresse", "Calendriers",
                  "Montant (€)", "Paiement", "Pompier"],
                 con.execute("SELECT date, nom, prenom, telephone, email, adresse, "
                             "calendriers, montant, paiement, vendeur FROM ventes_externes "
                             "ORDER BY date, id"),
                 [17, 18, 16, 16, 28, 34, 12, 12, 11, 16])
    formater(ws, montant=8)

    # Reçus envoyés par e-mail
    ws = feuille(wb, "Reçus",
                 ["Date", "Numéro", "Vente", "E-mail", "Statut", "Envoyé le", "Erreur"],
                 con.execute("SELECT date, numero, CASE origine WHEN 'passage' THEN 'porte' "
                             "WHEN 'entreprise' THEN 'entreprise' "
                             "ELSE 'hors secteur' END, email, statut, envoye, erreur "
                             "FROM recus ORDER BY id"),
                 [17, 14, 13, 30, 11, 17, 40])

    # Remerciements : prête pour un publipostage (courriers de remerciement)
    seuil = seuil_remerciement()
    ws = feuille(wb, f"Remerciements (≥ {seuil:g} €)" if seuil is not None else "Remerciements",
                 ["Type", "Nom / entreprise", "Contact", "Adresse", "Complément", "Code postal",
                  "Commune", "Montant total (€)", "Calendriers", "Téléphone", "E-mail"],
                 [(x["type"], x["nom"], x["contact"], x["adresse"], x["complement"],
                   x["code_postal"], x["commune"], x["montant"], x["calendriers"],
                   x["telephone"], x["email"]) for x in (a_remercier(con, seuil) if seuil is not None else [])],
                 [13, 24, 20, 32, 26, 11, 14, 14, 11, 16, 28])
    formater(ws, montant=8)

    # Par tournée : avancement et ventes des adresses de chaque tournée
    ws = feuille(wb, "Par tournée",
                 ["Tournée", "Rues", "Adresses", "Visitées", "Ventes", "Calendriers",
                  "Montant (€)"],
                 con.execute("SELECT COALESCE(t.nom, '(sans tournée)') AS n, "
                             "COUNT(DISTINCT a.commune || '|' || a.voie), COUNT(*), "
                             "SUM(a.statut <> 'pas fait'), "
                             "SUM(a.statut = 'vendu'), SUM(a.calendriers), SUM(a.montant) "
                             "FROM adresses a LEFT JOIN tournee_voies v ON v.voie = a.voie "
                             "AND v.commune = a.commune "
                             "LEFT JOIN tournee_adresses ta ON ta.adresse_id = a.id "
                             "LEFT JOIN tournees t ON t.id = COALESCE(ta.tournee_id, v.tournee_id) "
                             "GROUP BY n ORDER BY t.nom IS NULL, n"),
                 [22, 8, 10, 10, 9, 12, 13])
    formater(ws, montant=7)

    # Entreprises : tous les passages, avec le contact s'il a été noté
    ws = feuille(wb, "Entreprises",
                 ["Date", "Entreprise", "Adresse", "Adresse de la liste", "Statut",
                  "Calendriers", "Montant (€)", "Paiement", "Commentaire", "Contact nom",
                  "Contact prénom", "Contact téléphone", "Contact e-mail", "Pompier"],
                 con.execute("SELECT date, nom, adresse, CASE WHEN adresse_id IS NULL "
                             "THEN 'non' ELSE 'oui' END, statut, calendriers, montant, "
                             "paiement, commentaire, contact_nom, contact_prenom, "
                             "contact_tel, contact_email, vendeur FROM entreprises "
                             "ORDER BY date, id"),
                 [17, 26, 34, 10, 13, 12, 12, 11, 30, 16, 16, 16, 28, 16])
    formater(ws, montant=7, statut=5)

    # Par pompier et par paiement : ventes aux portes, en entreprise et hors secteur
    ws = feuille(wb, "Par pompier",
                 ["Pompier", "Passages", "Ventes", "dont entreprises", "dont hors secteur",
                  "Calendriers", "Montant (€)"],
                 con.execute("SELECT CASE WHEN vendeur='' THEN '(non renseigné)' "
                             "ELSE vendeur END AS v, SUM(porte), SUM(statut='vendu'), "
                             "SUM(ent AND statut='vendu'), SUM(1 - porte), SUM(calendriers), "
                             f"SUM(montant) FROM {TOUTES_VENTES} GROUP BY v "
                             "ORDER BY SUM(montant) DESC"),
                 [20, 10, 9, 16, 17, 12, 13])
    formater(ws, montant=7)

    ws = feuille(wb, "Par paiement", ["Paiement", "Ventes", "Calendriers", "Montant (€)"],
                 con.execute("SELECT CASE WHEN paiement='' THEN '(non précisé)' "
                             "ELSE paiement END AS p, COUNT(*), SUM(calendriers), "
                             f"SUM(montant) FROM {TOUTES_VENTES} WHERE statut='vendu' "
                             "GROUP BY p ORDER BY SUM(montant) DESC"),
                 [16, 10, 12, 13])
    formater(ws, montant=4)

    # Journal des suppressions, pour le trésorier
    feuille(wb, "Journal", ["Date", "Action", "Par", "Détail", "IP"],
            con.execute("SELECT date, action, utilisateur, detail, ip FROM journal ORDER BY id"),
            [19, 22, 18, 100, 16])

    lignes = []
    for s in STATUTS:
        lignes.append([s] + list(con.execute(
            "SELECT COUNT(*), COALESCE(SUM(calendriers), 0), COALESCE(SUM(montant), 0) "
            "FROM adresses WHERE statut=?", (s,)).fetchone()))
    n, cal, total = con.execute(
        "SELECT COUNT(*), COALESCE(SUM(calendriers), 0), COALESCE(SUM(montant), 0) "
        "FROM adresses").fetchone()
    n_ext, cal_ext, total_ext = con.execute(
        "SELECT COUNT(*), COALESCE(SUM(calendriers), 0), COALESCE(SUM(montant), 0) "
        "FROM ventes_externes").fetchone()
    lignes.append([f"Ventes {textes()['hors']}", n_ext, cal_ext, total_ext])
    # Entreprises dont l'adresse a été tapée à la main. Celles choisies dans la liste sont
    # déjà comptées dans leur adresse du secteur ci-dessus.
    n_ent, cal_ent, total_ent = con.execute(
        "SELECT COUNT(*), COALESCE(SUM(calendriers), 0), COALESCE(SUM(montant), 0) "
        "FROM entreprises WHERE adresse_id IS NULL AND statut='vendu'").fetchone()
    lignes.append(["Entreprises hors liste (nb de ventes)", n_ent, cal_ent, total_ent])
    # Le total compte les adresses du secteur, et tous les calendriers et montants
    cal, total = cal + cal_ext + cal_ent, total + total_ext + total_ent
    lignes.append(["TOTAL", n, cal, total])
    ws = feuille(wb, "Résumé", ["Statut", "Adresses", "Calendriers", "Montant (€)"],
                 lignes, [26, 12, 12, 14])
    formater(ws, montant=4, statut=1)
    for c in ws[ws.max_row]:
        c.font = Font(bold=True)
    ws.append([])
    ws.append(["Prix moyen par calendrier", round(total / cal, 2) if cal else 0])
    ws.cell(ws.max_row, 2).number_format = FORMAT_EUROS
    tout_ent = con.execute(
        "SELECT COUNT(*), COALESCE(SUM(calendriers), 0), COALESCE(SUM(montant), 0) "
        "FROM entreprises WHERE statut='vendu'").fetchone()
    ws.append(["Toutes les entreprises (ventes, calendriers, montant)", *tout_ent])
    ws.cell(ws.max_row, 4).number_format = FORMAT_EUROS
    ws.append(["Caserne", reglages()["caserne"]])
    ws.append(["Exporté le", datetime.now().strftime("%d/%m/%Y %H:%M")])
    # Licence Ouverte 2.0 de la Base Adresse Nationale : citer la source et la date
    maj = con.execute("SELECT MAX(date) FROM journal WHERE action='adresses téléchargées'").fetchone()[0]
    ws.append(["Source des adresses", "Base Adresse Nationale (adresse.data.gouv.fr), Licence Ouverte 2.0"
               + (f", téléchargées le {maj[8:10]}/{maj[5:7]}/{maj[:4]}" if maj else "")])
    wb.move_sheet(ws, offset=-(len(wb.sheetnames) - 1))
    wb.active = 0

    neutraliser_formules(wb)
    # Pas de copie gardée sur la machine : l'export contient les coordonnées des
    # acheteurs, il n'existe que chez la personne qui l'a téléchargé.
    tampon = io.BytesIO()
    wb.save(tampon)
    tampon.seek(0)
    return send_file(
        tampon, as_attachment=True,
        download_name=f"{nom_fichier(reglages()['titre'] or 'calendrier')}_"
                      f"{datetime.now():%Y-%m-%d_%Hh%M}.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


if __name__ == "__main__":
    import sys
    if sys.argv[1:2] == ["provisoire"] and len(sys.argv) == 3:
        # Secours : mot de passe oublié par le dernier administrateur. Depuis le terminal du Pi
        # (avec le compte du logiciel) :   venv/bin/python app.py provisoire <identifiant>
        con = sqlite3.connect(DB)
        provisoire = mot_de_passe_provisoire()
        n = con.execute("UPDATE utilisateurs SET mdp=?, doit_changer=1, actif=1 WHERE identifiant=?",
                        (generate_password_hash(provisoire), sys.argv[2].lower())).rowcount
        if not n:
            raise SystemExit("Identifiant inconnu. Comptes : " + ", ".join(
                f"{i} ({r})" for i, r in con.execute("SELECT identifiant, role FROM utilisateurs")))
        con.execute("DELETE FROM sessions WHERE utilisateur_id = (SELECT id FROM utilisateurs "
                    "WHERE identifiant=?)", (sys.argv[2].lower(),))
        con.execute("INSERT INTO journal(date, action, detail, ip, utilisateur) VALUES (?,?,?,?,?)",
                    (horodatage_serveur(), "mot de passe provisoire (terminal du serveur)",
                     json.dumps({"identifiant": sys.argv[2].lower()}), "", "terminal"))
        con.commit()
        print(f"Mot de passe provisoire de {sys.argv[2].lower()} : {provisoire}")
    elif sys.argv[1:] == ["reseau"]:
        # Téléchargement du plan des rues depuis le terminal du Pi :  python3 app.py reseau
        try:
            print(telecharger_reseau(sqlite3.connect(DB)))
        except RuntimeError as exc:
            raise SystemExit(f"Échec : {exc}")
    else:
        # Pour un essai local uniquement. En production : gunicorn (calendrier.service).
        app.run(host="127.0.0.1", port=8000, debug=False)
