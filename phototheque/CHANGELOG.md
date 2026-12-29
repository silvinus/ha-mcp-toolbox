# Journal

## 0.12.0

- Cadre photo : chaque mois, le Pi choisit les plus belles photos du mois passé et remplace celles d'un album Google Photos, que le PC soit allumé ou non. Les papiers, les vues presque identiques et les photos qui semblent intimes sont écartés, et on peut retirer une photo dans « Ajouter ».

## 0.11.0

- Onglet « Derniers ajouts » : les photos par jour d'arrivée, avec les personnes, le lieu et l'album où elles sont rangées. L'onglet indique combien sont nouvelles depuis ta dernière visite.
- La notification « Photos prêtes » dit où sont les photos et qui est dessus.

## 0.10.0

- Copie de sécurité du tri (noms, réponses, albums, animaux) envoyée par le PC une fois par jour : les 7 dernières et une par semaine pendant un mois restent sur le Pi.
- « À trier » demande quoi faire des photos récentes que tu as supprimées de OneDrive. Rien ne part à la corbeille sans réponse.
- Animaux : tes corrections servent d'exemples, et le PC demande quand il hésite. On peut ajouter ou retirer un animal dans « Personnes ».

## 0.9.5

- Le clavier du téléphone ne s'ouvre plus tout seul en choisissant où ranger une photo.

## 0.9.4

- La croix d'une photo propose tout de suite où la ranger : une autre personne, un autre album (ou un nouveau), un autre lieu, ou plus tard. « Aucun groupe » la sort pour de bon : elle n'est plus proposée.
- En plein écran, le crayon peut aussi ajouter une personne, un album ou un lieu.
- Les photos sorties d'un groupe se retrouvent dans « À trier », pour les ranger plus tard.

## 0.9.3

- Une petite croix sur chaque photo des groupes (personnes, une photo par an, albums, lieux, dates, favoris) la sort du groupe, avec « Annuler ».
- « C'est… » : range la photo chez la bonne personne, son visage compris.
- En plein écran, le crayon corrige une photo d'où qu'elle vienne : personne, album, lieu ou date.
- « Ce n'est pas cette personne » enlève vraiment la photo, même quand le PC avait reconnu son visage.

## 0.9.2

- L'onglet « Souvenirs » et l'ajout de photos à un album marchent de nouveau (cassés par la 0.9.1).

## 0.9.1

- Tri : une photo jetée ou gardée ne revient plus pendant que le PC enregistre les réponses. La liste garde sa place au lieu de repartir du haut.
- « Corbeille » et « Je garde » sont toujours visibles, en bas de l'écran, et aussi sur une photo ouverte en grand : elle laisse alors la place à la suivante.
- Les photos presque noires se trient comme les autres groupes, corbeille comprise.
- Une image qui n'est pas arrivée est redemandée toute seule, au lieu d'un lien cassé. Un bandeau signale une connexion perdue.
- Moins de travail pour le Pi : les réponses sont envoyées au PC après une courte pause, et la bibliothèque se prépare sans bloquer les images.

## 0.9.0

- L'app dit à Home Assistant si le NAS a du travail (photos à copier, contrôle à faire) : une automatisation peut alors l'allumer, puis l'éteindre. Rien n'est demandé quand le PC est éteint.
- Date et résultat du dernier contrôle du NAS, fait par le PC : noms et tailles de tous les fichiers, et une partie relue en entier.

## 0.8.6

- La recherche avec des mots ne se charge plus s'il reste moins de 1,2 Go de mémoire : avec 800 Mo, elle pouvait figer tout le Pi. Les prénoms, les mois, les années et les photos semblables marchent toujours.

## 0.8.5

- Arrêt du NAS avec `dlink-park` : la réponse `pret` signale que ses disques sont libérés et que sa prise peut être coupée. Il redémarre alors tout seul quand le courant revient.

## 0.8.4

- Arrêt propre du NAS depuis Home Assistant : publier sur `phototheque/nas/eteindre`, la réponse `eteint` arrive sur `phototheque/nas/arret` quand son courant peut être coupé. À autoriser sur le NAS (voir la documentation).

## 0.8.3

- Onglet « Souvenirs » plus clair : la date en titre avec des flèches pour changer de jour, une carte par année (prénoms, lieu, nombre de photos), puis les 3 jours avant et après.
- « +1 » sur une photo devient « 2 semblables ».

## 0.8.2

- Onglet « Films » : les films de l’année ne sont plus cachés en bas des suggestions.

## 0.8.1

- Quiz plus varié : jamais deux questions sur le même jour, et des photos avec quelqu’un de connu pour les lieux.

## 0.8.0

- À la voix : publier une phrase sur `phototheque/tv/commande` lance la recherche, les souvenirs, les favoris, un film ou le quiz sur la TV. La réponse à dire revient sur `phototheque/tv/reponse`.
- « Grandir » : une photo par an de chaque personne, avec son âge, sur le téléphone ou la TV.
- Carte des photos qui ont une position GPS, dans l'onglet « Lieux ».
- Bouton ≈ : trouver les photos qui ressemblent à celle affichée.
- Bouton ♡ et onglet « Favoris ».
- Film de l'année en musique, demandé depuis l'onglet « Suggestions » et fabriqué par le PC.
- Quiz : dix questions sur les photos, sur le téléphone ou la TV.

## 0.7.0

- Onglet « Recherche » : décrire la photo en français, avec si besoin un prénom, un mois ou une année (« Zélie à la plage en 2018 »). Le Pi répond seul, PC éteint.
- Le modèle de texte est téléchargé une fois (135 Mo). Il n'occupe la mémoire (environ 300 Mo) que pendant les recherches, et s'arrête après 5 minutes.

## 0.6.0

- Souvenirs du jour dans Home Assistant : un capteur avec le nombre de photos et les années, et une image du jour. De quoi faire une notification, même PC éteint.
- Souvenirs du jour sur la TV depuis Home Assistant : publier le nom de l'écran sur `phototheque/tv/souvenirs`.
- L'onglet « Souvenirs » ne montre plus les captures d'écran ni les photos presque noires.

## 0.5.0

- L'agent de tri raconte ce qu'il fait : nouvelles photos, copie, tri, problèmes. L'app en fait des capteurs, un journal et un événement Home Assistant.
- Les photos copiées par l'agent sont triées tout de suite, sans attendre la prochaine lecture du NAS.

## 0.4.1

- Les captures d'écran où l'on voit quelqu'un ont leur propre groupe.

## 0.4.0

- « À trier » : rubrique « Sans intérêt ? » avec les captures d'écran, blagues, images reçues, étiquettes et papiers, par groupe.
- Mettre à la corbeille une image, une sélection ou tout un groupe. Rien n'est effacé du NAS, et la corbeille permet de reprendre.

## 0.3.2

- Diaporama : les vidéos suivantes sont préparées d'avance, pour attendre moins longtemps.

## 0.3.1

- Albums sur un sujet, demandés au PC : ils réunissent photos et vidéos de plusieurs années et se complètent avec les nouvelles.
- Les vidéos passent dans le diaporama d'un album, avec le son, 30 secondes au plus chacune.

## 0.3.0

- Onglet « Suggestions » : des albums préparés par le PC avec les meilleures photos d'un voyage, d'une journée ou d'une personne.
- Diaporama avec fondus, titres par journée et textes que tu peux changer.
- Remplacer, retirer ou ajouter des photos, et choisir leur nombre. Ce que tu as modifié n'est jamais défait par le PC.

## 0.2.0

- Onglet « À trier » : dire si une personne est sur une photo, avec de gros boutons, et garder les photos presque noires.
- Nommer un groupe de visages, le réunir avec une personne déjà connue, renommer un album (le dossier du NAS garde son nom).
- Les réponses sont gardées sur le Pi et appliquées par le PC dès qu'il est allumé. Elles peuvent être annulées.

## 0.1.3

- Diaporama TV : montre aussi les vidéos mp4 quand le NAS est allumé (3 minutes au plus chacune).
- Capteur « Attente la plus longue » des photos gardées sur le Pi, en jours.

## 0.1.2

- Capteurs : annoncés seulement une fois la connexion établie, et de nouveau après une coupure.

## 0.1.1

- Capteurs : compatible avec la version de paho-mqtt d'Alpine. L'état du NAS est relu dès la minute suivante après un échec.

## 0.1.0

- Première version : dépôt, synchro NAS, tri par le PC, visionneuse, diaporama TV, entités MQTT.
