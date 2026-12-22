"""Checks the folders of the Media panel on a snapshot.db: python dev/test_media_source.py <folder holding snapshot.db>"""
import importlib.util
import sys
from datetime import date
from pathlib import Path

source = Path(__file__).parents[1] / "custom_components/phototheque/library.py"
spec = importlib.util.spec_from_file_location("library", source)
library = sys.modules["library"] = importlib.util.module_from_spec(spec)
spec.loader.exec_module(library)

failures = 0


def check(name, good, detail=""):
    global failures
    failures += not good
    print("OK   " if good else "ECHEC", name, "" if good else detail)


lib = library.Library(Path(sys.argv[1]).resolve())
opened, photos = 0, {}


def walk(key, today=None):
    """Opens every folder below, as someone would by clicking."""
    global opened
    node, found = lib.browse(key, today), set()
    opened += 1
    for child in node.children:
        found |= {child.photo} if child.photo else walk(child.key, today)
    assert node.children, key
    assert len(node.children) <= max(library.BIG, 2000), (key, len(node.children))
    return found


for section in ("people", "albums", "dates", "places"):
    photos[section] = walk(section)
check(f"{opened} dossiers ouverts", opened > 20)
everything = {p[0] for p in lib.photos}
check("dates : toutes les photos datées", photos["dates"] == {p[0] for p in lib.photos if p[2]})
check("albums : toutes les photos rangées", photos["albums"] == {p[0] for p in lib.photos if p[3]})
check("personnes : toutes les présences", photos["people"] == set().union(*lib.presence.values()) & everything)
with_memories = sum(bool(lib.browse("memories", date(2026, m, d)).children) for m in range(1, 13) for d in (1, 15, 28))
check("souvenirs trouvés", with_memories > 0, with_memories)
check("souvenirs : ouverture", walk("memories", date(2026, 7, 15)) <= everything)
for bad in ("x", "people/999999", "albums/..", "dates/20x1", "dates/2020/1", "people/1/2/3/4", "../../etc"):
    try:
        lib.browse(bad)
        check(f"refusé : {bad}", False)
    except library.LibraryError:
        check(f"refusé : {bad}", True)
check("chemin piégé", lib.picture("view", "../" * 5 + "etc/passwd") is None and lib.picture("..", "a" * 40) is None)
try:
    library.Library(source.parent).browse("people")
    check("bibliothèque absente", False)
except library.LibraryError as error:
    check("bibliothèque absente", "premier tri" in str(error))
print("échecs :", failures)
sys.exit(bool(failures))
