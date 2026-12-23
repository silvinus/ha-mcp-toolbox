"""Chooses the titles: what our subscriptions offer, sorted by what was liked or refused."""
import asyncio
import random

from tmdb import TmdbError

COUNT = 5
SHORT = {"movie": 100, "tv": 35}
FAMILY_FR = {"U", "TP", "10"}
FAMILY_US = {"G", "PG", "TV-Y", "TV-Y7", "TV-Y7-FV", "TV-G", "TV-PG"}
SAME = {10759: (28, 12), 10765: (878, 14), 10768: (10752,)}  # series genres that films split in two
WEIGHT = {"like": 1.0, "later": 0.3, "no": -0.8, "seen": 0.0}


def genres(ids):
    return {g for i in ids for g in SAME.get(i, (i,))}


def tastes(opinions):
    """Genre: from -1 (refused) to 1 (liked)."""
    total = {}
    for o in opinions.values():
        for g in genres(o["genres"]):
            total[g] = total.get(g, 0) + WEIGHT[o["verdict"]]
    top = max((abs(v) for v in total.values()), default=0)
    return {g: v / top for g, v in total.items()} if top else {}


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


async def pool(tmdb, kind, family, short, liked, providers):
    """Rough list {number: [row, titles it was recommended for]}."""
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

    async def discover(sort, page):
        return await tmdb.get(f"/discover/{kind}", **ask, sort_by=sort, page=page)
    first = await discover("popularity.desc", 1)
    pages = min(first.get("total_pages", 1), 15)
    asked = [discover("popularity.desc", p) for p in random.sample(range(2, pages + 1), min(3, pages - 1))]
    asked.append(discover("vote_average.desc", random.randint(1, max(1, min(pages, 8)))))
    sources = random.sample(liked, min(5, len(liked)))
    more = [tmdb.get(f"/{kind}/{number}/recommendations", language="fr-FR") for number, _ in sources]
    answers = await asyncio.gather(*asked, *more, return_exceptions=True)
    for a in answers:
        if isinstance(a, BaseException) and not isinstance(a, TmdbError):
            raise a
    rows = {}
    for answer in [first, *answers[:len(asked)]]:
        for r in [] if isinstance(answer, TmdbError) else answer["results"]:
            rows.setdefault(r["id"], [r, []])
    for (_, title), answer in zip(sources, answers[len(asked):]):
        for r in [] if isinstance(answer, TmdbError) else answer["results"]:
            if (r.get("vote_average") or 0) >= 6 and (r.get("vote_count") or 0) >= 50:
                rows.setdefault(r["id"], [r, []])[1].append(title)
    return rows


async def pick(tmdb, kind, family, short, opinions, shown):
    providers = await tmdb.providers(kind)
    liked = [(k.split(":")[1], o["title"]) for k, o in opinions.items() if o["verdict"] == "like" and k.startswith(kind)]
    rows, taste = await pool(tmdb, kind, family, short, liked, providers), tastes(opinions)

    def score(item):
        row, why = item[1]
        mine = genres(row.get("genre_ids") or [])
        return (1.2 * min(len(why), 2) + sum(taste.get(g, 0) for g in mine) / max(len(mine), 1) * 1.5
                + ((row.get("vote_average") or 6) - 6) * .35 + random.random() * .9)
    order = [n for n, _ in sorted(rows.items(), key=score, reverse=True) if f"{kind}:{n}" not in opinions]
    fresh = [n for n in order if f"{kind}:{n}" not in shown]
    order = (fresh + [n for n in order if f"{kind}:{n}" in shown])[:64]  # shown lately: only if nothing else is left
    kept, families = [], {}
    for at in range(0, len(order), 8):
        some = order[at:at + 8]
        answers = await asyncio.gather(*(tmdb.details(kind, n) for n in some), return_exceptions=True)
        for number, d in zip(some, answers):
            if isinstance(d, TmdbError):
                continue
            if isinstance(d, BaseException):
                raise d
            length = minutes(kind, d)
            if not on(d, providers) or (family and not for_family(kind, d)) or (short and not 0 < length <= SHORT[kind]):
                continue
            main = next((g["id"] for g in d.get("genres", [])), None)
            if families.get(main, 0) >= 2 and len(order) > 20:  # not five times the same kind of story
                continue
            families[main] = families.get(main, 0) + 1
            why = rows[number][1]
            kept.append(card(kind, d, providers, why[0] if why else None))
            if len(kept) == COUNT:
                return kept
    return kept
