# Échéances SWGOH

Application web personnelle pour *Star Wars: Galaxy of Heroes* : frise des échéances, cases à cocher et notifications ntfy.
Elle lit les données publiques du jeu avec [Comlink](https://github.com/swgoh-utils/swgoh-comlink) et n'agit jamais dans le jeu.

## Installation

1. Sur le NAS, créer le dossier de données :

   ```sh
   mkdir -p /volume1/docker/swgoh/data && sudo chown -R 1000:10 /volume1/docker/swgoh/data
   ```

2. Vérifier que le port 8097 est libre : `sudo ss -tlnp | grep ':8097\b'` ne doit rien afficher.
3. Dans Dockhand, créer une stack `swgoh` avec le contenu de `compose.yaml` et la variable `ALLY_CODE` (code allié).
4. Ouvrir `http://<IP Tailscale du NAS>:8097`.
5. Dans Réglages, copier le sujet, s'y abonner dans l'application ntfy, puis toucher « Envoyer un test ».
6. Pour l'installer sur un téléphone, un ordinateur ou une tablette, la servir en HTTPS sur le tailnet :

   ```sh
   sudo docker exec tailscale tailscale serve --bg --https=8098 http://127.0.0.1:8097
   ```

   Puis ouvrir `https://<nom du NAS>.<tailnet>.ts.net:8098`.

L'application n'a pas de mot de passe : ne pas exposer ce port sur Internet.

## Origine des échéances

| Élément | Source |
| --- | --- |
| Quêtes, magasins, énergies, arènes | Calculés depuis l'heure de reset ([wiki](https://swgoh.wiki/wiki/Basic_Information)) |
| Tickets de raid, reset de guilde, événements | Comlink, toutes les 15 minutes |
| Événements d'un nouveau personnage | Comlink, découpés par jour : leurs paliers se refont après chaque reset |
| Phases de Grande Arène | Calculées chaque semaine : inscription 24 h, puis 3 manches de 24 h de défense et 24 h d'attaque |
| Raids | Saisis dans l'application |
| Guerres et batailles de territoire | Phase en cours saisie une fois, suivantes calculées : 24, 23 et 24 h, 6 × 24 h ou 4 × 36 h (Geonosis) |

## Modules

La page Modules analyse les modules **équipés** : le jeu ne transmet ni ceux de l'inventaire, ni les matériaux. L'application retient en revanche chaque module vu équipé puis retiré (`loose`, dans `roster.json`), avec son dernier état connu : il reste dans la réserve jusqu'à ce qu'il soit remonté ou signalé comme vendu. Un échange coché « fait » est noté tout de suite ; la lecture suivante du jeu fait toujours foi.

- **Mon équipe** : favoris du joueur, dans l'ordre de priorité. Chaque fiche donne un seul conseil par emplacement : échanger, améliorer, à remplacer ou garder. Comme dans Mods Optimizer, le premier choisit parmi tous les modules, y compris ceux des favoris suivants, puis le deuxième parmi ce qui reste. Un ensemble peut changer ou rester incomplet si les modules rapportent plus que son bonus ; une option impose des ensembles complets.
- **Personnage terminé** : quand la lecture du jeu ne laisse plus d'échange à un personnage ni à ceux qui le précèdent, ses modules sont gardés (`kept`). Il ne se rouvre que si un module nouveau ou amélioré lui rapporte au moins 3 (`NEWS`). La relecture hebdomadaire des meilleurs joueurs ne le touche plus. Changer l'ordre, son objectif ou l'option des ensembles, ou toucher « Tout recalculer » dans Options, relance le calcul.
- **Matériaux** : tous les modules de l'équipe à améliorer, le meilleur en premier, y compris ceux qui arrivent par échange. Une stat ne peut recevoir que 5 tirages : un module dont la vitesse est au maximum passe en dernier, car l'améliorer ne sert qu'à ses autres stats. « À trouver » liste les emplacements encore faibles après les échanges, ce qu'il faut chercher, et le module de la réserve à tenter.
- **J'ai un module** : vendre, garder ou améliorer un module saisi à la main (Type V ou VI), et personnages sur qui le mettre.

Chaque personnage peut avoir un objectif (vitesse, dégâts, résistance, pouvoir). Sans objectif, le calcul suit les meilleurs joueurs. Les poids sont dans `GOALS` (`app/swaps.py`).

### Classement conseillé

Ordre par défaut des favoris, que le joueur peut réorganiser à sa guise ; son ordre est alors conservé.

1. Légendes galactiques.
2. Vitesse moyenne que les meilleurs joueurs donnent au personnage par ses modules : stats secondaires, flèche à vitesse (30) et ensemble Vitesse (15). La vitesse de base ne compte pas.
3. Personnages avec moins de 10 exemples.

Relique et équipement ne font que départager. Le calcul (`demand` et `order`, `app/swaps.py`) suit la lecture hebdomadaire des meilleurs joueurs : un nouveau personnage se classe donc seul.

### Vignettes des personnages

L'application n'en fournit aucune et affiche les initiales. Dans Modules, Options, « Importer » accepte un fichier .zip ou plusieurs images PNG, WebP ou JPEG.

- Nom de chaque fichier : nom français, nom anglais ou identifiant du personnage. Majuscules, accents, espaces et tirets sont ignorés. « Liste des noms » télécharge les noms attendus.
- Format conseillé : carré, 256 × 256 pixels, visage au centre (affichage en rond). Les images plus grandes sont recadrées au centre et réduites par le navigateur.
- Stockage : `/volume1/docker/swgoh/data/portraits`, jamais dans ce dépôt.

### Usages des meilleurs joueurs

Une fois par semaine, l'application lit par Comlink les 50 premiers joueurs de chacune des cinq divisions Kyber, un profil par seconde. Si ce classement est vide, elle prend les membres des cinq guildes les plus puissantes. Elle ne garde que des totaux par personnage (`usage.json`) : ensembles, stats principales et secondaires, vitesse. Chaque fiche compare vos modules à ces usages et dit pourquoi l'ensemble le plus utilisé n'est pas proposé. Les échanges sont calculés dans `app/swaps.py`, et ses poids en tête du fichier.

### Note des modules

La note et la lettre approchent celles de swgoh.gg : les poids ont été déduits de 78 modules notés sur le site (`WEIGHTS` et `LETTERS`, `app/mods.py`). Écart médian : 2 points ; lettre exacte pour 64 modules sur 78.

Les seuils de vitesse sont dans `LIMITS` (`app/mods.py`). Ce sont des conventions de joueurs, pas des règles du jeu.

## Zêtas et omicrons

La page Zêtas donne le prochain zêta et le prochain omicron à poser, puis les suivants. L'équipe et son ordre sont ceux de la page Modules. Ce qui est posé dans le jeu disparaît à la lecture suivante.

Ordre, calculé dans `app/skills.py` (poids en tête du fichier) :

1. Note de la capacité, de Kyber (5) à Carbonite (0), dans [The Ultimate SWGoH Resource](https://docs.google.com/spreadsheets/d/1DIM_122R5blIYnqzJkfb9PYVvNvD1Y52trDnjhTYz6o/edit), un document de la communauté lu chaque semaine par le NAS. Une capacité absente est estimée par l'usage seul.
2. Place du personnage dans l'équipe : jusqu'à 2 niveaux de note.
3. Part des meilleurs joueurs qui l'ont posée : jusqu'à 1 niveau.

Un personnage sous l'équipement 12 perd 1,5 niveau ; une capacité dont le niveau de personnage requis n'est pas atteint passe en dernier. Les noms du document sont rapprochés des noms anglais du jeu, fautes de frappe comprises. Le jeu ne transmet ni les stocks de zêtas ni ceux d'omicrons.

Les capacités viennent de Comlink (`/data`), relues seulement quand le jeu change. Tout est dans `skills.json`, dans le dossier de données. Si le document disparaît, les dernières notes connues restent.

## Mise à jour

Redéployer la stack : `pull_policy: build` reconstruit l'image avec le dernier code. Les réglages restent dans `/volume1/docker/swgoh/data/state.json`.

## Tests

```sh
python3 -m unittest tests/test_app.py
```

## Illustrations

La planète et le ciel sont des images originales, calculées pour ce projet. Police Barlow (OFL) et icônes Lucide (ISC) : voir `LICENCES`.
Une image de fond personnelle peut être choisie dans Réglages ; elle reste dans le dossier de données du NAS.
