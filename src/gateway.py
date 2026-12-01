"""Release selection and write/read routing for the synthetic service."""
from dataclasses import dataclass
import json
from pathlib import Path
import zlib

from .events import Event, Receipt
from .projection import PROCESSORS, Projection, ResponseCache

ROOT = Path(__file__).resolve().parents[1]

@dataclass(frozen=True)
class Lane:
    name: str
    version: str
    sha: str
    processor: str

class Gateway:
    def __init__(self, releases, cache=None):
        self.releases = releases
        self.lanes = {
            name: Lane(name, config["version"], config["sha"], config["processor"])
            for name, config in releases["lanes"].items()
        }
        self.cache = cache if cache is not None else ResponseCache()
        self.projection = Projection()

    @classmethod
    def load(cls, release_file=None, cache=None):
        file = Path(release_file) if release_file else ROOT / "registry" / "release-map.json"
        return cls(json.loads(file.read_text()), cache)

    def choose_lane(self, key):
        raw = (key[0] + "/" + key[1]).encode("utf-8")
        bucket = zlib.crc32(raw) % self.releases["buckets"]
        name = "canary" if bucket < self.releases["canary_below"] else "stable"
        return self.lanes[name]

    def ingest(self, payload):
        event = Event.parse(payload)
        lane = self.choose_lane(event.key)
        processor = PROCESSORS[lane.processor]
        disposition, state = self.projection.accept(event, processor)
        return Receipt(lane.name, lane.sha, disposition, state)

    def status(self, account, shipment, *, cached=False):
        key = account, shipment
        if cached:
            item = self.cache.read(key)
            if item is not None:
                return item, "cache-hit"
        return self.projection.records.get(key), "origin"
