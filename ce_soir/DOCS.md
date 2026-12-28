# Ce soir

Propose des films et des séries compris dans tes abonnements en France : Netflix, Prime Video, Disney+, HBO Max.

## Mise en route

1. Créer un compte gratuit sur [TMDB](https://www.themoviedb.org) et demander une clé développeur (usage personnel).
2. La coller dans l'onglet **Configuration** de l'app, champ `tmdb_key`. La « clé d'API » et le « jeton d'accès en lecture » marchent tous les deux.
3. Enregistrer, puis redémarrer l'app.

## Ouvrir sur la TV

Avec l'intégration « Android TV Remote », mettre l'entité `remote.…` de la TV dans `tv_remote`. Le bouton allume la TV si besoin et ouvre l'application. Le titre reste à chercher dedans : ces applications ignorent l'adresse d'un titre reçue par cette télécommande.

## Être prévenu quand un titre arrive

Un titre mis dans « À voir » alors qu'aucun abonnement ne le propose est revérifié une fois par jour, à partir de 18 h. Le jour où il arrive, l'app envoie à Home Assistant l'événement `ce_soir_disponible`, à utiliser dans une automatisation :

- `message` : la phrase à afficher, `count` : le nombre de titres, `image` : une affiche ;
- `titles` : la liste, avec `title`, `on` (les abonnements), `key` et `poster`.

Un titre déjà disponible quand il est ajouté n'est pas annoncé.

## Comment les titres sont choisis

- Seuls les titres **inclus dans l'abonnement** sont proposés, jamais ceux en location ou à l'achat. La disponibilité est revérifiée pour chaque titre.
- Le **questionnaire** (« Mes goûts ») donne le point de départ : une réponse sur un genre pèse autant que quatre titres notés.
- Jusqu'à trois propositions sur douze viennent de genres sur lesquels l'app ne sait encore rien.
- « J'ai aimé », « Pas pour moi » et « À voir » orientent les propositions suivantes. « Déjà vu » retire seulement le titre.
- **En famille** ne garde que les titres classés tous publics ou 10 ans en France, à défaut l'équivalent américain. Un titre sans classement connu est écarté.
- **Court** : film de 1 h 40 au plus, ou épisodes de 35 minutes au plus.
- Un titre proposé ne revient pas avant trois jours, sauf s'il n'y a plus assez de choix.

Les avis restent dans l'app, sur le Pi. TMDB ne reçoit que des recherches de titres.

Ce produit utilise l'API TMDB mais n'est ni approuvé ni certifié par TMDB. Les disponibilités viennent de JustWatch.
