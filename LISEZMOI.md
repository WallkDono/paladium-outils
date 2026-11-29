# Paladium Outils

Petite application Windows. Au lancement, un **menu principal** liste les outils :

- **Traqueur de chunks** : enregistre les chunks où tu es passé pendant que tu cherches des bases à piller, avec une **mini-carte par-dessus le jeu** pour ne pas refouiller les mêmes zones.
- **Valeur d'inventaire** : calcule ce que vaut un coffre ou ton inventaire aux **prix de l'admin shop**.
- **Trésorerie de faction** : entrées et sorties d'argent, ce que chaque membre a donné (total et par semaine) et ce qu'il lui reste à donner.

D'autres modules pourront être ajoutés ensuite. Une seule fenêtre à la fois : l'outil ouvert prend la place du menu, et le menu revient quand tu le fermes. Les petites fenêtres (réglages, historique…) restent attachées à l'outil.

## Jouer en équipe : données communes

Bouton **« Équipe / partage… »** dans le menu principal. Mets d'abord ton **pseudo** (il apparaît sur la carte : « visité par … », « marqué par … »), puis choisis un mode :

### Synchro en ligne (recommandé)
Tout passe par une petite base de données gratuite **Supabase**. Le chef d'équipe la crée **une seule fois** :
1. https://supabase.com → **Start your project** → connexion GitHub ou e-mail.
2. **New project** : nom `paladium-outils`, mot de passe généré (à garder), région Europe (Paris ou Frankfurt), plan **Free**.
3. **SQL Editor** → **New query** → colle le contenu du fichier **`supabase.sql`** (fourni avec l'app) → **Run**.
4. **Project Settings → API / API Keys** : note le **Project URL** et la clé **anon public** (ou *publishable*). ⚠️ Jamais la clé *service_role* / *secret*.

Ensuite **chaque joueur** : Équipe / partage → **Synchro en ligne** → colle l'URL, la clé et le **code d'équipe** (le même pour tous, invente-le) → **Tester la connexion** → **Enregistrer**.

L'app envoie tes changements et récupère ceux de l'équipe toutes les 5 secondes. Sans Internet, elle continue en local et renvoie tout au retour de la connexion. Sur un nouveau PC, il suffit de remettre le même pseudo et le même code : tes données reviennent.

### Comptes et rôles : seuls les membres peuvent se connecter
Pour que personne d'autre ne puisse lire ou modifier les données, le chef d'équipe fait une seule fois :
1. **Authentication → Sign In / Providers** : décoche **Allow new users to sign up** (personne ne peut se créer un compte tout seul) → **Save**.
2. **Authentication → Users → Add user → Create new user** : e-mail du joueur, mot de passe, coche **Auto Confirm User**. Un compte par joueur.
3. **SQL Editor** → colle le contenu de **`supabase_securite.sql`**. En bas du fichier, complète la liste des joueurs (e-mail, pseudo **exactement** comme dans l'app, rôle `chef`, `admin` ou `membre`), enlève les `--` devant ces lignes → **Run**.

Dès lors, l'URL et la clé ne suffisent plus : il faut un compte qui figure dans la liste. Chacun ne peut écrire que les données de **son** pseudo.

**Rôles dans la trésorerie** : le chef et les admins peuvent tout faire (importer la banque, ajouter / supprimer des lignes, commentaires, montants dus, membres, repartir à zéro). Les membres voient tout mais en **lecture seule** : leurs boutons sont grisés, et même un fichier trafiqué par un membre est ignoré par les autres. Pour changer un rôle : relance la ligne `insert … on conflict …` avec le nouveau rôle (pris en compte en moins d'une minute).

Chaque joueur, dans Équipe / partage : entre son **e-mail** et son **mot de passe** → **Se connecter** → **Enregistrer**. Le mot de passe n'est jamais enregistré sur le PC (seule la session l'est) ; il peut le changer avec **Changer mon mot de passe**. Pour retirer un joueur : supprime son compte dans Authentication → Users et sa ligne dans `paladium_roles`.

### Dossier partagé
Un même dossier Google Drive, OneDrive ou Dropbox, partagé entre vous et synchronisé sur chaque PC. Plus lent (le temps que le Drive synchronise) mais sans compte à créer.

### Dans tous les cas
Chaque joueur n'écrit que **ses propres données** et l'app fusionne celles de toute l'équipe : chunks visités, marques, prix, icônes et chiffres appris. Personne ne peut écraser les données d'un autre. Coche « Copier mes données actuelles » la première fois pour ne rien perdre.

- Sur la mini-carte : **vert** = chunks où tu es passé, **bleu** = chunks visités seulement par un coéquipier.
- Marques et prix : c'est la modification **la plus récente** qui gagne, quel que soit le joueur.
- « Vider ce profil » n'efface que **tes** données.

## Sauvegardes

Chaque jour, l'app fait toute seule une sauvegarde des données (les tiennes et celles de l'équipe), gardée 30 jours dans `donnees/sauvegardes/`. Bouton **« Sauvegardes… »** du menu : liste des sauvegardes, **Sauvegarder maintenant**, et **Restaurer**.

Restaurer remet **tes** données comme elles étaient ce jour-là et les renvoie à l'équipe : c'est ce qui permet d'annuler une remise à zéro ou une importation ratée (fais-le depuis le PC de celui qui a fait l'erreur). Les données des coéquipiers ne sont pas écrasées. Une sauvegarde de l'état actuel est faite juste avant, au cas où. Ferme les outils ouverts avant de restaurer.

## Uniquement sur Paladium

L'app ne fait rien tant que **la fenêtre de Paladium n'est pas au premier plan** : pas de capture d'écran, mini-carte cachée, et les raccourcis (F6, F7, Ctrl+F6…) gardent leur fonction normale dans les autres applis (Discord, navigateur…). Dès que tu reviens dans le jeu, tout se réactive.

La fenêtre du jeu est reconnue par son titre, qui commence par **« Paladium - »** suivi de ton pseudo. Le **Paladium Games Launcher** n'est jamais pris pour le jeu. Si la mini-carte ne s'affiche jamais en jeu, ouvre **Traqueur de chunks → Réglages → « Détecter (3 s) »** et clique dans le jeu pendant le compte à rebours : l'app note le vrai titre de la fenêtre. Tu peux aussi décocher l'option pour que l'app marche partout.

## Comment ça marche (et pourquoi c'est « propre »)

- L'app fait des **captures d'écran** d'une petite zone (là où s'affichent tes coordonnées, F3) et lit le texte avec un OCR.
- Elle **ne touche pas au jeu** : pas d'injection, pas de mod, pas de lecture de la mémoire, pas de hook clavier. C'est l'équivalent d'un logiciel d'enregistrement vidéo.
- La mini-carte est une fenêtre transparente posée au-dessus du jeu, qui laisse passer les clics.

> ⚠️ **Vérifie quand même le règlement de Paladium** avant de l'utiliser (règles sur les logiciels tiers). Je ne peux pas garantir ce que le staff ou l'anti-cheat en pensent.

## Mises à jour automatiques

Une fois l'app publiée sur GitHub, chaque lancement vérifie s'il existe une nouvelle version. Si oui, elle propose de l'installer : téléchargement, remplacement des fichiers et redémarrage automatiques. **Tes données (`donnees\`) et tes réglages (`config.json`) ne sont jamais touchés.**

Pour publier une nouvelle version (le développeur) : lancer l'action **Release** du dépôt GitHub avec le numéro de version (ou pousser un tag `v1.2.3`). GitHub fabrique le .exe Windows (Tesseract inclus) et le publie dans « Releases » ; toutes les apps installées le récupèrent.

## Installation (une seule fois)

**Le plus simple :** télécharge `PaladiumOutils-windows.zip` dans la page **Releases** du dépôt GitHub, dézippe-le où tu veux et lance `PaladiumOutils.exe`. Rien d'autre à installer.

**Depuis le code source (pour développer) :**

1. **Python 3.10 ou plus** : https://www.python.org/downloads/ — coche **« Add python.exe to PATH »**.
2. **Tesseract OCR** (recommandé, lit beaucoup mieux la police de Minecraft) : installateur Windows sur https://github.com/UB-Mannheim/tesseract/wiki — garde le dossier proposé (`C:\Program Files\Tesseract-OCR`).
   Sans Tesseract, l'app essaie l'OCR intégré à Windows (moins fiable).
3. Double-clique sur **`installer.bat`**.
4. Lance l'app avec **`lancer.bat`**.

### Avoir un vrai `.exe`

Après l'installation, double-clique sur **`creer_exe.bat`**. Le programme apparaît dans `dist\PaladiumOutils\PaladiumOutils.exe` (Tesseract est copié à côté s'il est installé, donc le dossier est portable).

## Premier réglage (2 minutes)

1. Lance Minecraft en **mode fenêtré** ou **plein écran fenêtré** (en plein écran exclusif, Windows cache la mini-carte).
2. Ouvre le **F3**.
3. Dans l'app : **Menu → Traqueur de chunks → « Choisir la zone des coordonnées »**, puis trace un rectangle autour des lignes `x:` / `y:` / `z:`. Garde la zone **petite** : c'est plus rapide et plus fiable.
4. Clique sur **« Tester la lecture »** : tu dois voir « ✔ Position X … Z … → chunk … ».
5. Choisis ton **serveur / monde** (un fichier par profil : crée un nouveau profil quand la map reset).

C'est tout : pendant que tu joues avec le F3 ouvert, chaque chunk où tu passes devient **vert** sur la mini-carte.

## Raccourcis en jeu (modifiables dans Réglages ou config.json)

| Touche | Action |
|---|---|
| **F6** | Marquer le chunk actuel : *Base trouvée* (rouge) → *À revoir* (orange) → *Rien ici* (bleu) → aucune marque |
| **F7** | Afficher / cacher la mini-carte |
| **F9** | Pause / reprise de l'enregistrement |
| **F10** | Zoom de la mini-carte (11 / 21 / 41 chunks) |
| **Ctrl+F6** | Scanner le coffre ouvert (module Valeur d'inventaire) |
| **Ctrl+F7** | Activer / couper la lecture des prix dans le shop |

Ces touches sont « réservées » par Windows tant que l'app tourne : si un mod Paladium les utilise déjà, change-les dans **Réglages** (ex. `Ctrl+F6`).

## La carte complète

Bouton **« Carte complète »** : glisser pour te déplacer, molette pour zoomer, **clic droit** sur un chunk pour le marquer, ajouter une note, ou le passer en visité / non visité. Le survol affiche les coordonnées de blocs du chunk.

## Réglages utiles

- **Rayon marqué autour de toi** : `0` = seulement le chunk où tu marches. Mets `1` ou `2` si tu considères que tu as « vu » les chunks voisins (ils apparaissent en vert foncé).
- **Lectures identiques avant d'enregistrer** : évite d'enregistrer un faux chunk à cause d'une erreur de lecture (2 par défaut, une de plus après un grand saut comme un /home).
- **Filtre du texte** : `auto` repère le texte de Minecraft grâce à son ombre (marche même sur la neige). Si ton HUD de coordonnées n'a pas d'ombre, essaie `blanc`.

## Où sont mes données ?

Dans `donnees\<serveur>\<monde>\<pseudo>.json` à côté de l'app, ou dans le dossier partagé s'il est configuré (bouton « Ouvrir le dossier des données »). **Exporter (CSV)** donne un fichier lisible dans Excel avec les coordonnées de chaque chunk et ses marques.

## Formats de coordonnées reconnus

- F3 de Minecraft 1.7.10 : `x: -1234.56789 (-1235) // c: -78 (13)`
- F3 récent : `XYZ: … / … / …`, `Block: x y z`
- HUD de coordonnées : `X: 123 Y: 64 Z: -45`, `X 123 | Y 64 | Z -45`

## Valeur d'inventaire

### Les prix
Onglet **« Prix de l'admin shop »** : ta liste est déjà remplie (prix **à l'unité**). Double-clic pour changer un prix, « Nouvel item » pour en ajouter. Les items sans prix (Ficelle, Tête de wither, Bâton de blaze, Perle du néant) affichent « ? » et ne sont pas comptés tant que tu n'as pas mis de prix.

### Mettre les prix à jour depuis le shop (automatique)
Onglet **« Prix depuis le shop »** :
1. Clique sur **« Activer la lecture »** (ou **Ctrl+F7** en jeu).
2. Ouvre l'admin shop et **clique sur les items** : juste après chaque clic, l'app lit l'écran de l'item (nom + prix) et met ta liste à jour toute seule. Par défaut elle lit le centre de l'écran ; si besoin, « Choisir la zone… » pour viser l'endroit exact où s'affichent le nom et le prix. (Autres modes : infobulle au survol, ou zone fixe lue en continu.) Chaque changement apparaît dans l'historique (ancien prix → nouveau prix) et la colonne « Mis à jour » de l'onglet Prix indique la date.
3. Choisis si tu veux garder le **prix de vente** (ce que le shop te donne, par défaut) ou le **prix d'achat**. Si le shop affiche un prix pour un stack (ex. « x64 »), il est ramené à l'unité.

Sécurités : un prix n'est enregistré que s'il est lu deux fois de suite à l'identique, et un prix 5 fois plus haut ou plus bas que l'ancien est ignoré (probable erreur de lecture) et signalé dans l'historique. Les nouveaux items sont ajoutés à ta liste (décochable).

Si rien n'est lu, ouvre l'écran d'un item et clique sur **« Tester (3 s) »** : la fenêtre montre ce que l'app voit et le texte lu.

> Pour lire les accents des noms, installe la langue **French** avec Tesseract (case à cocher dans l'installateur, « Additional language data »). Sans elle, les noms sont quand même retrouvés dans ta liste malgré les accents.

### Scanner un coffre
1. En jeu, ouvre le coffre (ou ton inventaire).
2. Dans l'app, choisis la zone (**Coffre**, **Grand coffre**, **Inventaire**…) puis **« Choisir les cases… »** et trace le rectangle **exactement** autour des cases : du coin haut-gauche de la première case au coin bas-droit de la dernière. Pour l'inventaire, tu peux inclure la barre rapide.
3. Clique sur **« Scanner dans 3 s »** et remets Minecraft au premier plan, **souris en dehors des cases**. Ou appuie sur **Ctrl+F6** directement en jeu.

### Apprentissage (seulement les premières fois)
L'app ne connaît pas les icônes au départ. Après le premier scan, la fenêtre **« Voir le scan »** montre chaque case : clique sur une case en **rouge** et choisis l'item. L'app retient son icône et reconnaît ensuite tous les items identiques, dans ce scan comme dans les suivants.

Pour les quantités, c'est pareil : un nombre marqué **~** a été lu par l'OCR, vérifie-le. Chaque quantité que tu valides ou corriges apprend les chiffres de Minecraft, et après quelques scans la lecture devient exacte.

Tu peux aussi tout faire à la main : choisis un item, tape une quantité, **Ajouter**. Double-clic sur une ligne du calcul pour changer la quantité.

> Si tu changes l'échelle de l'interface Minecraft ou la résolution, refais « Choisir les cases… ». Les icônes apprises restent valables.

## Trésorerie de faction

Partagée avec toute l'équipe comme le reste (synchro en ligne ou dossier partagé).

- **+ Entrée d'argent** : qui a donné, combien, quand. Un nouveau donneur est ajouté automatiquement à la liste des membres. Double-clic sur un membre du tableau = ajouter un don pour lui.
- **− Sortie d'argent** : montant et motif (achat, paiement…). Les sorties baissent le **solde de la faction**. Si un membre retire de l'argent, son retrait est **déduit de ce qu'il a donné**.
- **Montant dû par semaine** : bouton **« Modifier »** à côté de la semaine affichée. Ce montant vaut pour **chaque membre**. L'app propose de le recopier sur les semaines suivantes.
- Le tableau : **Membre | Total déposé | Retiré cette semaine | Donné cette semaine (dépôts seulement) | Reste à donner**. Au-dessus : le solde, le total des entrées et le total des sorties / dépenses. Les semaines vont du lundi au dimanche ; ◀ ▶ pour changer de semaine.
- **Reste à donner** = tous les montants dus depuis la semaine d'arrivée du membre jusqu'à la semaine affichée, moins tout ce qu'il a donné jusque-là (un don en avance compte pour les semaines suivantes). Change la date d'arrivée dans **« Membres… »**.
- **Import depuis la banque de faction** : une fois, « Choisir la zone… » autour des **lignes de l'historique des transactions** (de Personne à Montant, sans l'en-tête). Ensuite, **« Importer depuis la banque… »** : ouvre la banque en jeu **en haut de la liste** (les plus récentes) et descends d'un cran de molette toutes les 2 secondes. Les lignes s'affichent une par une. L'import **s'arrête tout seul à la dernière ligne déjà enregistrée** ; la première fois, descends jusqu'en bas. Les **doublons possibles** (même membre, même montant, même jour) sont en jaune et décochés : coche-les seulement si ce sont bien des transactions différentes, puis « Ajouter les lignes cochées ». « Tester (3 s) » montre ce que l'app lit. **« Repartir à zéro »** : « Oui » efface toute la trésorerie pour toute l'équipe ; « Non » oublie seulement l'historique importé depuis la banque.
- **Commentaires** : double-clic sur une ligne du tableau « ligne par ligne » pour lui choisir un commentaire dans la liste (ou en taper un nouveau). Un retrait commenté **« Amélioration faction »** ne compte pas contre le membre qui l'a fait : il n'apparaît ni dans « Cette semaine, par membre » ni dans le récap total, mais il baisse toujours le solde.
- **Historique** (avec suppression d'une ligne erronée), **Détail par semaine** (8 dernières semaines) et **Exporter (CSV)** pour Excel.

## Ajouter un module plus tard

Copie `chunktracker\modules\_modele.py`, renomme-le, puis ajoute-le dans la liste `MODULES` de `chunktracker\modules\__init__.py`. Il apparaît automatiquement dans le menu.

## Problèmes fréquents

- **L'app se bloque ou plante** : envoie le fichier `donnees\journal.txt` (à côté de l'app). Il note les erreurs et ce que faisait l'app si elle a arrêté de répondre.

- **« coordonnées non visibles »** : F3 fermé, zone mal placée, ou jeu sur un autre écran. Refais « Choisir la zone » puis « Tester la lecture ».
- **Mini-carte invisible** : passe le jeu en fenêtré / plein écran fenêtré.
- **Mauvaise zone après changement de résolution ou d'échelle d'interface** : refais « Choisir la zone ».
