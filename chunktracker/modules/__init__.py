"""Liste des modules affichés dans le menu principal.

Pour ajouter une fonctionnalité plus tard :
  1. créer un fichier dans ce dossier (copier `_modele.py`) ;
  2. l'ajouter à la liste MODULES ci-dessous.
Chaque module expose : ID, NAME, DESCRIPTION, ICON, READY (bool) et open(app) -> fenêtre.
"""
from . import chunk_tracker, inventory_value, tresorerie, _a_venir

MODULES = [
    chunk_tracker,
    inventory_value,
    tresorerie,
    _a_venir,
]
