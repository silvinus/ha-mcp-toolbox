"""Search in plain French, on the Pi itself. The PC has described each photo with 512 numbers; here the words get theirs, and the closest photos win.

The model takes about 300 MB: it lives in its own process, started by the first search and stopped after a few minutes without any.
"""
import asyncio
import hashlib
import json
import logging
import os
import re
import sqlite3
import sys
import time
import unicodedata
from contextlib import closing
from pathlib import Path

log = logging.getLogger("phototheque")

SOURCE = "https://huggingface.co/sentence-transformers/clip-ViT-B-32-multilingual-v1/resolve/main/"
FILES = {
    "text.onnx": ("onnx/model_quint8_avx2.onnx", "fbc8fbeaa5237d96bd1bf430057c70d34de8334a463e933a5faa305f6caeed9c"),
    "tokenizer.json": ("tokenizer.json", "5b4e1a8171c81dfd666ae40265b9530c6e0b3d53923fe8ac493dcc84229adf81"),
    "dense.safetensors": ("2_Dense/model.safetensors", "d12568dc7300970a4d3dbb49068ad16cd89b99840b74b026f8e48071e9414f74"),
}
SIZE = 512
ROW = 20 + 2 * SIZE  # sha1 of the photo, then its numbers as float16
IDLE_S = 300
MIN_FREE_KB = 600 * 1024  # Home Assistant comes first
MODEL_FREE_KB = 1200 * 1024  # to load the model: with 800 MB available, it once froze the whole Pi
START_S = 60
LIKE = 61  # similar photos, with the photo itself
SPREAD, LEAST, MOST = 0.05, 30, 300  # how far below the best photo the results go
MONTHS = "janvier fevrier mars avril mai juin juillet aout septembre octobre novembre decembre".split()
EMPTY = set("a au aux avec ce cet cette dans de des du elle en ensemble est et il ils image images je la le les leur ma mes moi mon nos notre on ou par photo photos pour quand sa ses son sont sur tous tout un une video videos d l".split())


class Unavailable(Exception):
    pass


def free_kb():
    """Memory the Pi can still give, or None where the system does not say."""
    meminfo = Path("/proc/meminfo")
    return int(re.search(r"MemAvailable:\s+(\d+)", meminfo.read_text())[1]) if meminfo.exists() else None


def fold(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.replace("œ", "oe")) if not unicodedata.combining(c)).lower()


def understand(text, names):
    """Names of known people, years and months are exact: they are taken out of the sentence and used as filters."""
    marks = [fold(c)[:1] or " " for c in text]  # same length as the text, to cut both at the same places
    plain, people, years, months = "".join(marks), [], [], []

    def cut(match):
        nonlocal plain
        plain = plain[:match.start()] + " " * (match.end() - match.start()) + plain[match.end():]
    for name in sorted(names, key=len, reverse=True):
        found = re.search(rf"(?<!\w){re.escape(fold(name))}(?!\w)", plain)
        if found:
            people.append(name)
            cut(found)
    while found := re.search(r"(?<!\w)(?:en |de |annee )?((?:19|20)\d\d)(?!\w)", plain):
        years.append(int(found[1]))
        cut(found)
    # "mars" or "mai" alone may be something else: a month follows "en", "de"... or comes with a year.
    before = "" if years else r"(?:en |de |d'|d’|mois de |mois d')"
    while found := re.search(rf"(?<!\w){before}(?:en |de |d'|d’)?({'|'.join(MONTHS)})(?!\w)", plain):
        months.append(MONTHS.index(found[1]) + 1)
        cut(found)
    rest = "".join(c if p != " " else " " for c, p in zip(text, plain))
    words = rest.split()
    while words and fold(words[0]).strip("',.’") in EMPTY - {"un", "une", "des", "la", "le", "les"}:
        words.pop(0)
    while words and fold(words[-1]).strip("',.’") in EMPTY:
        words.pop()
    if all(fold(w).strip("',.?!’") in EMPTY for w in words):
        words = []
    return " ".join(words).strip(" ,.;:?!"), people, years, months


def allowed(file, people, years, months):
    """{sha1: date} of the photos that pass the filters."""
    where, values = ["1"], []
    for name in people:
        where.append("sha1 IN (SELECT presence.sha1 FROM presence JOIN people ON people.id=person WHERE name=?)")
        values.append(name)
    for column, wanted in (("substr(taken_at, 1, 4)", years), ("substr(taken_at, 6, 2)", months)):
        if wanted:
            where.append(f"{column} IN ({','.join('?' * len(wanted))})")
            values += [f"{w:02d}" for w in wanted]
    if months:
        where.append("sure=1")
    with closing(sqlite3.connect(f"file:{file.as_posix()}?mode=ro", uri=True)) as db:
        return dict(db.execute(f"SELECT sha1, taken_at FROM photos WHERE {' AND '.join(where)}", values))


def names_of(file):
    with closing(sqlite3.connect(f"file:{file.as_posix()}?mode=ro", uri=True)) as db:
        return [r[0] for r in db.execute("SELECT DISTINCT name FROM people WHERE name IS NOT NULL AND name<>''")]


class Search:
    def __init__(self, root):
        self.models, self.vectors, self.library = root / "models", root / "vectors", root / "snapshot.db"
        self.process, self.used, self.lock, self.error = None, 0.0, asyncio.Lock(), None
        self.loaded = False  # whether the running process already holds the model

    def tag(self):
        """What the agent compares with its own numbers, to send them only when they change."""
        mark = self.vectors.with_suffix(".sha1")
        return mark.read_text() if mark.exists() and self.vectors.exists() else None

    def store(self, partial, digest):
        size = partial.stat().st_size
        if not size or size % ROW:
            partial.unlink()
            raise ValueError("vectors")
        partial.replace(self.vectors)
        self.vectors.with_suffix(".sha1").write_text(digest)

    async def download(self, session):
        """Once, from the public page of the model. Nothing about the photos leaves the house."""
        self.models.mkdir(exist_ok=True)
        for name, (path, wanted) in FILES.items():
            if (self.models / name).exists():
                continue
            partial, digest = self.models / f"{name}.partial", hashlib.sha256()
            async with session.get(SOURCE + path) as answer:
                answer.raise_for_status()
                with partial.open("wb") as out:
                    async for block in answer.content.iter_chunked(1 << 18):
                        out.write(block)
                        digest.update(block)
            if digest.hexdigest() != wanted:
                partial.unlink()
                raise ValueError(f"{name} : contenu inattendu")
            partial.replace(self.models / name)

    async def keep_ready(self, session):
        """Gets the model, then stops the process when nobody searches any more."""
        while True:
            try:
                await self.download(session)
                self.error = None
                break
            except asyncio.CancelledError:
                raise
            except Exception as error:
                self.error = str(error) or type(error).__name__
                log.warning("Modèle de recherche non téléchargé : %s", self.error)
                await asyncio.sleep(1800)
        while True:
            await asyncio.sleep(30)
            if self.process and time.time() - self.used > IDLE_S:
                async with self.lock:
                    await self.stop()

    async def stop(self):
        if self.process:
            process, self.process = self.process, None
            if process.returncode is None:
                process.kill()
            await process.wait()

    async def start(self, model=True):
        """`model`: the question has words, so the process will load the model if it has not yet."""
        running = self.process and self.process.returncode is None
        if running and (self.loaded or not model):
            return
        if not running:
            self.process, self.loaded = None, False
        if not self.vectors.exists():
            raise Unavailable("Le PC n'a pas encore envoyé la description des photos : allume-le quelques minutes.")
        if not all((self.models / name).exists() for name in FILES):
            raise Unavailable("La recherche se prépare : réessaie dans quelques minutes.")
        free = free_kb()
        if free is not None and free < (MODEL_FREE_KB if model else MIN_FREE_KB):
            log.info("Recherche refusée : %d Mo de mémoire libre", free // 1024)
            raise Unavailable("Le Pi n'a pas assez de mémoire libre pour chercher avec des mots. Un prénom, un mois ou une année marche toujours."
                              if model else "Le Pi manque de mémoire en ce moment : réessaie plus tard.")
        if running:
            return
        self.process = await asyncio.create_subprocess_exec(
            os.environ.get("SEARCH_PYTHON", sys.executable), "-X", "utf8", __file__, str(self.models), str(self.vectors),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, limit=1 << 24)
        begin = time.time()
        if await self.line() != {"ready": True}:
            raise Unavailable("La recherche n'a pas démarré.")
        log.info("Recherche prête en %.1f s", time.time() - begin)

    async def line(self):
        try:
            answer = await asyncio.wait_for(self.process.stdout.readline(), START_S)
            return json.loads(answer)
        except (asyncio.TimeoutError, ValueError) as error:
            await self.stop()
            raise Unavailable("La recherche s'est arrêtée : réessaie.") from error

    async def warm(self):
        async with self.lock:
            self.used = time.time()
            await self.start()
            try:
                self.process.stdin.write(b'{"text": "photo", "only": []}\n')
                await self.process.stdin.drain()
            except OSError as error:
                await self.stop()
                raise Unavailable("La recherche s'est arrêtée : réessaie.") from error
            await self.line()
            self.loaded = True

    async def find(self, text):
        """{"photos": [sha1, best first], "text", "people", "years", "months"}"""
        if not self.library.exists():
            raise Unavailable("Aucune photo triée pour l'instant.")
        words, people, years, months = await asyncio.to_thread(lambda: understand(text, names_of(self.library)))
        found = {"text": words, "people": people, "years": years, "months": months}
        dates = await asyncio.to_thread(allowed, self.library, people, years, months)
        if not words:  # only names or dates: no need for the model
            return {**found, "photos": sorted(dates, key=dates.get, reverse=True) if people or years or months else []}
        filtered = bool(people or years or months)
        async with self.lock:
            self.used = time.time()
            await self.start()
            try:
                self.process.stdin.write(json.dumps({"text": words, "only": list(dates) if filtered else None}).encode() + b"\n")
                await self.process.stdin.drain()
            except OSError as error:
                await self.stop()
                raise Unavailable("La recherche s'est arrêtée : réessaie.") from error
            answer = await self.line()
            self.used, self.loaded = time.time(), True
        return {**found, "photos": [s for s in answer["photos"] if s in dates]}

    async def similar(self, sha1):
        """The photos that look the most like this one, best first."""
        dates = await asyncio.to_thread(allowed, self.library, [], [], [])
        async with self.lock:
            self.used = time.time()
            await self.start(model=False)
            try:
                self.process.stdin.write(json.dumps({"like": sha1}).encode() + b"\n")
                await self.process.stdin.drain()
            except OSError as error:
                await self.stop()
                raise Unavailable("La recherche s'est arrêtée : réessaie.") from error
            answer = await self.line()
        return [s for s in answer["photos"] if s in dates and s != sha1]


def worker(models, vectors):
    """The process that holds the model: one question per line, one answer per line."""
    try:
        Path("/proc/self/oom_score_adj").write_text("1000")  # stopped before anything else if memory runs out
    except OSError:
        pass
    import numpy as np

    def load():
        """Only for words: finding similar photos does without the model."""
        import onnxruntime as ort
        from tokenizers import Tokenizer

        options = ort.SessionOptions()
        options.intra_op_num_threads, options.enable_cpu_mem_arena, options.log_severity_level = 2, False, 3
        token = Tokenizer.from_file(str(models / "tokenizer.json"))
        session = ort.InferenceSession(str(models / "text.onnx"), options, providers=["CPUExecutionProvider"])
        inputs = {i.name for i in session.get_inputs()}
        raw = (models / "dense.safetensors").read_bytes()
        head = 8 + int.from_bytes(raw[:8], "little")
        weights = {name: np.frombuffer(raw[head + info["data_offsets"][0]:head + info["data_offsets"][1]], np.float32).reshape(info["shape"])
                   for name, info in json.loads(raw[8:head]).items() if name != "__metadata__"}
        return token, session, inputs, weights
    model, rows, stamp, place = None, None, None, {}

    def embed(text):
        nonlocal model
        model = model or load()
        token, session, inputs, weights = model
        code = token.encode(text)
        ids = np.array([code.ids[:min(sum(code.attention_mask), 120)]], np.int64)
        feed = {"input_ids": ids, "attention_mask": np.ones_like(ids), "token_type_ids": np.zeros_like(ids)}
        vector = session.run(None, {k: v for k, v in feed.items() if k in inputs})[0][0].mean(0) @ weights["linear.weight"].T + weights.get("linear.bias", 0)
        return (vector / np.linalg.norm(vector)).astype(np.float32)
    print(json.dumps({"ready": True}), flush=True)
    for line in sys.stdin:
        ask = json.loads(line)
        now = vectors.stat().st_mtime_ns
        if now != stamp:
            rows, stamp = np.fromfile(vectors, np.dtype([("sha1", "V20"), ("v", "<f2", (SIZE,))])), now
            place = {}
        chosen = np.arange(len(rows))
        place = place or {bytes(s).hex(): i for i, s in enumerate(rows["sha1"])}
        if "like" in ask:
            words = rows["v"][place[ask["like"]]].astype(np.float32) if ask["like"] in place else None
        else:
            words = embed(ask["text"])
        if words is None:
            print(json.dumps({"photos": []}), flush=True)
            continue
        if ask.get("only") is not None:
            chosen = np.array([place[s] for s in ask["only"] if s in place], np.int64)
        score = np.concatenate([rows["v"][chosen[i:i + 2000]].astype(np.float32) @ words for i in range(0, len(chosen), 2000)] or [np.zeros(0, np.float32)])
        order = np.argsort(-score)[:MOST]
        if "like" in ask:
            keep = LIKE
        else:
            keep = max(LEAST, int((score[order] >= score[order[0]] - SPREAD).sum())) if len(order) else 0
        print(json.dumps({"photos": [bytes(rows["sha1"][chosen[i]]).hex() for i in order[:keep]]}), flush=True)


if __name__ == "__main__":
    worker(Path(sys.argv[1]), Path(sys.argv[2]))
