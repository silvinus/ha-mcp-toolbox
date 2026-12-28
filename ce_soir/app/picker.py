"""Chooses the titles: what our subscriptions offer, sorted by what was liked or refused."""
import asyncio
import random

from tmdb import TmdbError

COUNT = 12
ALIKE = 3  # titles of the same main genre in one answer
DISCOVER = 3  # titles of genres that we know nothing about
SHORT = {"movie": 100, "tv": 35}
FAMILY_FR = {"U", "TP", "10"}
FAMILY_US = {"G", "PG", "TV-Y", "TV-Y7", "TV-Y7-FV", "TV-G", "TV-PG"}
SAME = {10759: (28, 12), 10765: (878, 14), 10768: (10752,)}  # series genres that films split in two
WEIGHT = {"like": 1.0, "later": 0.3, "no": -0.6, "seen": 0.0}
DECLARED = 4  # an answer of the questionnaire is worth this many titles
GENRES = {28: "Action", 12: "Aventure", 16: "Animation", 35: "Comédie", 80: "Policier", 99: "Documentaire", 18: "Drame", 10751: "Familial",
          14: "Fantastique", 878: "Science-fiction", 36: "Histoire", 10752: "Guerre", 27: "Horreur", 10402: "Musique", 9648: "Mystère",
          10749: "Romance", 53: "Thriller", 37: "Western"}
TV_ONLY = {10764: "Téléréalité"}
TV_IDS = {28: 10759, 12: 10759, 14: 10765, 878: 10765, 10752: 10768} | {g: g for g in (16, 35, 80, 99, 18, 10751, 9648, 37, 10764)}
CHOICES = {"movie": GENRES, "tv": {10759: "Action et aventure", 10765: "Science-fiction et fantastique", 10768: "Guerre et politique"}
           | {g: (GENRES | TV_ONLY)[g] for g in (16, 35, 80, 99, 18, 10751, 9648, 37, 10764)}}
EXTRAS = {"old": "Films d’avant 2000", "french": "Films et séries français", "asia": "Films et séries d’Asie"}
ASIA = {"ja", "ko", "zh", "cn", "th", "hi", "ta", "te"}


def genres(ids):
    return {g for i in ids for g in SAME.get(i, (i,))}


def counted(opinions, profile):
    """The opinions that guide the choice: those given before a fresh start are kept but no longer count."""
    return {k: o for k, o in opinions.items() if o["at"] >= profile.get("since", 0)}


def evidence(opinions):
    """Genre: [sum of the opinions, number of opinions]. A title with three genres says a third about each."""
    total = {}
    for o in opinions.values():
        mine = genres(o["genres"])
        for g in mine:
            row = total.setdefault(g, [0, 0])
            row[0] += WEIGHT[o["verdict"]] / len(mine)
            row[1] += (o["verdict"] != "seen") / len(mine)
    return total


def tastes(opinions, profile):
    """Genre: from -1 (refused) to 1 (liked). A few titles move it a little, never to the end."""
    said, seen = {int(g): v for g, v in profile.get("genres", {}).items()}, evidence(counted(opinions, profile))
    return {g: (DECLARED * said.get(g, 0) + seen.get(g, [0, 0])[0]) / (DECLARED + seen.get(g, [0, 0])[1]) for g in {*said, *seen}}


def unknown(kind, opinions, profile):
    """Genres of this kind neither refused nor liked, with hardly any opinion."""
    said, seen = profile.get("genres", {}), evidence(counted(opinions, profile))
    return [i for i in CHOICES[kind] if all(not said.get(str(g)) and seen.get(g, [0, 0])[1] < 1 for g in genres([i]))]


def extras(row):
    date, language = row.get("release_date") or "", row.get("original_language")
    return [name for name, true in (("old", "" < date < "2000"), ("french", language == "fr"), ("asia", language in ASIA)) if true]


def certificate(kind, d):
    """Age rating as (country, value), the French one first."""
    if kind == "movie":
        rows = {r["iso_3166_1"]: next((x["certification"] for x in r["release_dates"] if x.get("certification")), "")
                for r in d.get("release_dates", {}).get("results", [])}
    else:
        rows = {r["iso_3166_1"]: r.get("rating") or "" for r in d.get("content_ratings", {}).get("results", [])}
    return next(((c, rows[c].strip()) for c in ("FR", "US") if rows.get(c, "").strip() not in ("", "NR")), None)  # not rated


def for_family(kind, d):
    rating = certificate(kind, d)
    return bool(rating) and not d.get("adult") and rating[1] in (FAMILY_FR if rating[0] == "FR" else FAMILY_US)


def minutes(kind, d):
    if kind == "movie":
        return d.get("runtime") or 0
    return next(iter(d.get("episode_run_time") or []), 0) or (d.get("last_episode_to_air") or {}).get("runtime") or 0


def on(d, providers):
    """Our subscriptions that include this title now. Rentals and sales are left out."""
    rows = d.get("watch/providers", {}).get("results", {}).get("FR", {}).get("flatrate", [])
    return sorted({providers[r["provider_id"]] for r in rows if r["provider_id"] in providers})


def card(kind, d, providers, why=None):
    rating, length = certificate(kind, d), minutes(kind, d)
    return {
        "key": f"{kind}:{d['id']}", "kind": kind, "title": d.get("title") or d.get("name") or "",
        "year": (d.get("release_date") or d.get("first_air_date") or "")[:4], "minutes": length,
        "seasons": d.get("number_of_seasons") if kind == "tv" else None, "note": round(d.get("vote_average") or 0, 1),
        "genres": [g["name"] for g in d.get("genres", [])][:3], "genre_ids": [g["id"] for g in d.get("genres", [])],
        "age": rating[1] if rating and rating[0] == "FR" else "", "text": d.get("overview") or "", "poster": d.get("poster_path") or "",
        "on": on(d, providers), "why": why}


async def pool(tmdb, kind, family, short, liked, providers, genre, new):
    """Rough list {number: [row, titles it was recommended for, genre to discover]}."""
    ask = {"language": "fr-FR", "watch_region": "FR", "with_watch_providers": "|".join(map(str, providers)),
           "with_watch_monetization_types": "flatrate", "include_adult": "false", "vote_average.gte": 6,
           "vote_count.gte": 200 if kind == "movie" else 100}
    if short:
        ask["with_runtime.lte"] = SHORT[kind]
    if kind == "movie":
        ask["with_runtime.gte"] = 60
    if family and kind == "movie":
        ask |= {"certification_country": "FR", "certification.lte": "10", "without_genres": 27}
    elif family:
        ask["with_genres"] = "10751|16|10762"
    if genre:
        ask["with_genres"] = genre

    async def discover(sort, page, **more):
        return await tmdb.get(f"/discover/{kind}", **ask | more, sort_by=sort, page=page)
    first = await discover("popularity.desc", 1)
    pages = min(first.get("total_pages", 1), 15)
    asked = [discover("popularity.desc", p) for p in random.sample(range(2, pages + 1), min(3, pages - 1))]
    asked.append(discover("vote_average.desc", random.randint(1, max(1, min(pages, 8)))))
    sources = random.sample(liked, min(8, len(liked)))
    more = [tmdb.get(f"/{kind}/{number}/recommendations", language="fr-FR") for number, _ in sources]
    others = [discover("popularity.desc", random.randint(1, 2), with_genres=g) for g in new]
    answers = await asyncio.gather(*asked, *more, *others, return_exceptions=True)
    for a in answers:
        if isinstance(a, BaseException) and not isinstance(a, TmdbError):
            raise a
    rows = {}
    for answer in [first, *answers[:len(asked)]]:
        for r in [] if isinstance(answer, TmdbError) else answer["results"]:
            rows.setdefault(r["id"], [r, [], None])
    for (_, title), answer in zip(sources, answers[len(asked):]):
        for r in [] if isinstance(answer, TmdbError) else answer["results"]:
            if (r.get("vote_average") or 0) >= 6 and (r.get("vote_count") or 0) >= 50:
                rows.setdefault(r["id"], [r, [], None])[1].append(title)
    for g, answer in zip(new, answers[len(asked) + len(more):]):
        for r in [] if isinstance(answer, TmdbError) else answer["results"]:
            rows.setdefault(r["id"], [r, [], None])[2] = g
    return rows


def ranked(kind, rows, opinions, profile, shown, genre):
    """Best first, with a genre to discover in every fourth place. Titles shown lately only come when nothing else is left."""
    taste, said = tastes(opinions, profile), profile.get("extras", {})

    def score(number):
        row, why, _ = rows[number]
        mine = genres(row.get("genre_ids") or [])
        refused = not genre and any(profile.get("genres", {}).get(str(g)) == -1 for g in mine)
        return (1.2 * min(len(why), 2) + sum(taste.get(g, 0) for g in mine) / max(len(mine), 1) * 2 - 1.5 * refused
                + sum({1: .6, -1: -1.5}.get(said.get(x), 0) for x in extras(row))
                + ((row.get("vote_average") or 6) - 6) * .35 + random.random() * .9)
    order = sorted((n for n in rows if f"{kind}:{n}" not in opinions), key=score, reverse=True)
    fresh, again = ([n for n in order if (f"{kind}:{n}" in shown) == late] for late in (False, True))
    found, turn = {}, {}
    for n in fresh:
        if rows[n][2] and not rows[n][1]:
            found.setdefault(rows[n][2], []).append(n)
    for some in found.values():
        turn |= {n: at for at, n in enumerate(some)}
    new = sorted(turn, key=turn.get)  # one of each genre, then a second one of each
    mixed = [n for n in fresh if n not in new]
    for place, n in enumerate(new):
        mixed.insert(4 * place + 3, n)
    return (mixed + again)[:120]


async def pick(tmdb, kind, family, short, opinions, shown, profile, genre=None):
    providers = await tmdb.providers(kind)
    liked = [(k.split(":")[1], o["title"]) for k, o in counted(opinions, profile).items() if o["verdict"] == "like" and k.startswith(kind)]
    new = [] if genre or family else unknown(kind, opinions, profile)
    new = random.sample(new, min(DISCOVER, len(new)))
    rows = await pool(tmdb, kind, family, short, [] if genre else liked, providers, genre, new)
    order = ranked(kind, rows, opinions, profile, shown, genre)
    refused = {int(g) for g, v in profile.get("genres", {}).items() if v == -1}
    kept, spare, last, alike = [], [], [], {}
    for at in range(0, len(order), 12):
        some = order[at:at + 12]
        answers = await asyncio.gather(*(tmdb.details(kind, n) for n in some), return_exceptions=True)
        for number, d in zip(some, answers):
            if isinstance(d, TmdbError):
                continue
            if isinstance(d, BaseException):
                raise d
            length = minutes(kind, d)
            if not on(d, providers) or (family and not for_family(kind, d)) or (short and not 0 < length <= SHORT[kind]):
                continue
            _, why, found = rows[number]
            c = card(kind, d, providers, why[0] if why else None) | {"discover": CHOICES[kind][found] if found and not why else None}
            main = next(iter(c["genre_ids"]), None)
            if not genre and genres([main]) & refused:
                last.append(c)
                continue
            if not genre and alike.get(main, 0) >= ALIKE:  # not twelve times the same kind of story
                spare.append(c)
                continue
            alike[main] = alike.get(main, 0) + 1
            kept.append(c)
            if len(kept) == COUNT:
                return kept
    return (kept + spare + last)[:COUNT]


async def famous(tmdb, opinions, profile, page):
    """Well-known titles of every genre that was not refused, to say what we liked. Subscriptions do not matter here."""
    said, known = profile.get("genres", {}), counted(opinions, profile)
    asks = [(kind, {"with_genres": g}) for kind in ("movie", "tv") for g in CHOICES[kind] if all(said.get(str(x)) != -1 for x in genres([g]))]
    if profile.get("extras", {}).get("french") != -1:
        asks += [("movie", {"with_original_language": "fr"}), ("tv", {"with_original_language": "fr"})]
    answers = await asyncio.gather(*(tmdb.get(f"/discover/{kind}", language="fr-FR", include_adult="false", sort_by="vote_count.desc", page=page, **more)
                                     for kind, more in asks))
    found, films, series = {}, [], []
    for (kind, _), answer in zip(asks, answers):
        mine = [r for r in answer["results"][:12] if f"{kind}:{r['id']}" not in known and f"{kind}:{r['id']}" not in found]
        for r in random.sample(mine, min(1 if kind == "tv" else 2, len(mine))):
            key = f"{kind}:{r['id']}"
            found[key] = {"key": key, "kind": kind, "title": r.get("title") or r.get("name") or "", "poster": r.get("poster_path") or "",
                          "year": (r.get("release_date") or r.get("first_air_date") or "")[:4]}
            (series if kind == "tv" else films).append(found[key])
    random.shuffle(films)
    random.shuffle(series)
    return films[:20] + series[:10]


async def search(tmdb, text):
    """Titles by name; for the name of an actor or a director, their best known titles."""
    rows = (await tmdb.get("/search/multi", query=text, language="fr-FR", include_adult="false"))["results"]
    if rows and rows[0]["media_type"] == "person":
        d = await tmdb.get(f"/person/{rows[0]['id']}/combined_credits", language="fr-FR")
        theirs = d.get("cast", []) + [r for r in d.get("crew", []) if r.get("job") == "Director"]
        rows = sorted(theirs, key=lambda r: -(r.get("vote_count") or 0)) + rows
    keys = dict.fromkeys((r["media_type"], r["id"]) for r in rows if r.get("media_type") in ("movie", "tv") and not r.get("adult"))
    keys = list(keys)[:24]
    answers = await asyncio.gather(*(tmdb.details(*k) for k in keys), return_exceptions=True)
    cards = []
    for (kind, _), d in zip(keys, answers):
        if isinstance(d, TmdbError):
            continue
        if isinstance(d, BaseException):
            raise d
        cards.append(card(kind, d, await tmdb.providers(kind)))
    return sorted(cards, key=lambda c: not c["on"])  # ours first, otherwise in TMDB's order
